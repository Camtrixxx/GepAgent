"""Fetch only Shenzhen blocks of two Sentinel-2 L2A acquisitions into sparse COGs."""

import hashlib
import io
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
import tifffile

DATES = ["S2C_49Q{}_20251209_0_L2A", "S2B_49Q{}_20241219_0_L2A"]
FORECAST_DATE = "S2C_49Q{}_20261214_0_L2A"
BANDS = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12", "SCL"]


def read(url, start, end):
    for i in range(6):
        try:
            r = requests.get(
                url, headers={"Range": f"bytes={start}-{end - 1}"}, timeout=90
            )
            r.raise_for_status()
            if (
                r.status_code == 206
                and len(r.content) == end - start
                and r.headers["Content-Range"].startswith(f"bytes {start}-")
            ):
                return r.content
            raise ValueError("Incorrect range")
        except (ValueError, requests.RequestException):
            if i == 5:
                raise
            time.sleep(2**i)


def fetch(job):
    root, date, tile, band = job
    scene = date.format(tile)
    url = f"https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/49/Q/{tile}/{scene[10:14]}/12/{scene}/{band}.tif"
    dest = root / f"{scene}_{band}.tif"
    if dest.exists():
        return
    header = read(url, 0, 16384)
    with tifffile.TiffFile(io.BytesIO(header)) as t:
        p = t.pages[0]
        _, _, _, x, y, _ = p.tags["ModelTiepointTag"].value
        size = p.tags["ModelPixelScaleTag"].value[0] * p.tilewidth
        n = math.ceil(p.shape[0] / p.tilewidth)
        lo = max(0, int((779000 - x) // size))
        hi = min(n, math.ceil((875000 - x) / size))
        tmp = dest.with_suffix(".part")
        with tmp.open("wb") as out:
            out.write(header)
            for row in range(
                max(0, int((y - 2537000) // size)),
                min(n, math.ceil((y - 2475000) / size)),
            ):
                first = row * n + lo
                last = row * n + hi - 1
                start = p.dataoffsets[first]
                end = p.dataoffsets[last] + p.databytecounts[last]
                out.seek(start)
                out.write(read(url, start, end))
            out.truncate(p.dataoffsets[-1] + p.databytecounts[-1])
        tmp.rename(dest)
        print(dest, flush=True)


def worldcover(root):
    for tile, expected in {
        "111": "adeea611f361fc82058e964a0f936b8ccb51136defcfb43c4ef36037165e7fd4",
        "114": "7a67580730d8f8195635f584e7e182e61f4c1b279d71db81e3adb9667812aa3b",
    }.items():
        path = root / f"wc{tile}.tif"
        tmp = path.with_suffix(".part")
        if not path.exists():
            url = f"https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N21E{tile}_Map.tif"
            with (
                requests.get(url, stream=True, timeout=120) as resp,
                tmp.open("wb") as out,
            ):
                resp.raise_for_status()
                for chunk in resp.iter_content(1024 * 1024):
                    out.write(chunk)
        source = path if path.exists() else tmp
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected WorldCover checksum for {tile}")
        if source == tmp:
            tmp.rename(path)


if __name__ == "__main__":
    root = Path(sys.argv[1])
    root.mkdir(parents=True, exist_ok=True)
    worldcover(root)
    with ThreadPoolExecutor(12) as pool:
        list(
            pool.map(
                fetch,
                [
                    (root, d, t, b)
                    for d in (
                        DATES + [FORECAST_DATE] if "--forecast" in sys.argv else DATES
                    )
                    for b in BANDS
                    for t in ("HF", "GF", "HE", "GE")
                ],
            )
        )
