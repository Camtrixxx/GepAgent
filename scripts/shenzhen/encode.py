"""Run the released XuanNv 5m model on Shenzhen. See docs/shenzhen.md."""

import json
import sys
from contextlib import ExitStack
from pathlib import Path

import numpy as np
import rasterio
from coord_convert.transform import gcj2wgs
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.windows import from_bounds
from shapely.geometry import shape
from shapely.ops import transform

BANDS = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12", "SCL"]
CRS = "EPSG:32649"
project = Transformer.from_crs(4326, CRS, always_xy=True)


def districts():
    path = Path(__file__).resolve().parents[2] / "shenzhen/static/districts.json"
    for n, f in enumerate(json.loads(path.read_text())["features"], 1):
        yield transform(project.transform, transform(gcj2wgs, shape(f["geometry"]))), n


def patches(root, year):
    dest = root / str(year)
    out = dest / "inputs"
    out.mkdir(exist_ok=True, parents=True)
    shapes = list(districts())
    with ExitStack() as files:

        def load(pattern):
            return files.enter_context(rasterio.open(next(root.glob(pattern))))

        scenes = {
            tile: [load(f"*49Q{tile}_{year}*_{b}.tif") for b in BANDS]
            for tile in ["GE", "GF", "HE", "HF"]
        }
        count = 0
        for row in range(1933, 1983):
            for col in range(609, 684):
                x, y = col * 1280, (row + 1) * 1280
                grid = from_origin(x, y, 20, 20)
                district = rasterize(
                    shapes, out_shape=(64, 64), transform=grid, dtype="uint8"
                )
                if not district.any():
                    continue
                tile = ("G" if x < 803000 else "H") + ("E" if y < 2495000 else "F")
                a = []
                for src in scenes[tile]:
                    window = from_bounds(
                        x, y - 1280, x + 1280, y, transform=src.transform
                    )
                    a.append(src.read(1, window=window, out_shape=(128, 128)))
                scl = a[-1]
                valid = np.isin(scl, [4, 5, 6, 7]) & (np.min(a[:-1], axis=0) > 0)
                s2 = np.maximum(np.stack(a[:-1]).astype("int32") - 1000, 0).astype(
                    "uint16"
                )
                if not valid.any():
                    continue
                key = f"parent_32649:{col}:{row}"
                folder = out / key
                folder.mkdir(exist_ok=True)
                for suffix, array in [("", s2), ("_mask", valid[None].astype("uint8"))]:
                    with rasterio.open(
                        folder / f"s2_{year}-12{suffix}.tif",
                        "w",
                        driver="GTiff",
                        height=128,
                        width=128,
                        count=len(array),
                        dtype=array.dtype,
                        crs=CRS,
                        transform=from_origin(x, y, 10, 10),
                    ) as dst:
                        dst.write(array)
                np.savez(
                    dest / (key + ".npz"),
                    district=district,
                    scl=scl[::2, ::2],
                    valid=valid[::2, ::2],
                )
                count += 1
        print(year, count, flush=True)


def encode(root, year, model):
    sys.path.insert(0, str(model / "inference"))
    import embed

    # Keep the reference encoder and its normalization, only pool before writing.
    def write(folder, arrays, formats):
        data = (
            arrays["embedding"].astype("float32").reshape(64, 64, 4, 64, 4).mean((2, 4))
        )
        np.save(folder / (str(arrays["patch_id"]) + ".npy"), data.astype("float16"))

    embed.write_outputs = write
    dest = root / str(year)
    embed.main(
        [
            "--model-dir",
            str(model),
            "--input",
            str(dest / "inputs"),
            "--output",
            str(dest / "embeddings"),
            "--batch-size",
            "6",
            "--no-highres",
            "--num-workers",
            "2",
        ]
    )


if __name__ == "__main__":
    root, year, model = sys.argv[1:]
    if not (Path(root) / year / "prepared").exists():
        patches(Path(root), year)
        (Path(root) / year / "prepared").touch()
    encode(Path(root), year, Path(model))
