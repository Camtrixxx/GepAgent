"""Reproducible two-date spatial proxies. No money or report parameters here."""

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import rasterio
from coord_convert.transform import wgs2gcj
from pyproj import Transformer
from rasterio.transform import from_origin
from rasterio.warp import reproject
from scipy.ndimage import label
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score


def position(key):
    _, col, row = key.split(":")
    return (1982 - int(row)) * 64, (int(col) - 609) * 64


def window(key):
    y, x = position(key)
    return np.s_[y : y + 64, x : x + 64]


def build(root, model, forecast=False):
    paths = (
        [root / "2025", root / "2026"] if forecast else [root / "2024", root / "2025"]
    )
    keys = sorted(
        set.intersection(*[{f.stem for f in p.glob("parent*.npz")} for p in paths])
    )
    if not keys:
        raise ValueError("No overlapping tiles")
    size = (50 * 64, 75 * 64)
    wc = np.zeros(size, np.uint8)
    masks = []
    districts = []
    scenes = []
    for path in paths:
        valid = np.zeros(size, bool)
        district = np.zeros(size, np.uint8)
        scene = np.zeros(size, np.uint8)
        for key in keys:
            with np.load(path / (key + ".npz")) as a:
                sl = window(key)
                valid[sl] = a["valid"]
                district[sl] = a["district"]
                scene[sl] = a["scl"]
        masks.append(valid)
        scenes.append(scene)
        districts.append(district)
    # A city-only mask would fragment the sea at islands and administrative
    # boundaries. Label connected water on the entire surrounding rectangle.
    for tile in (111, 114):
        with rasterio.open(root / f"wc{tile}.tif") as src:
            reproject(
                rasterio.band(src, 1),
                wc,
                dst_crs="EPSG:32649",
                dst_transform=from_origin(609 * 1280, 1983 * 1280, 20, 20),
                init_dest_nodata=False,
                src_nodata=0,
            )
    # Drop ocean-connected water from the proxy. This is not a reservoir inventory.
    water, _n = label(wc == 80, structure=np.ones((3, 3)))
    inland = (water > 0) & (np.bincount(water.ravel())[water] < 50000)
    use = masks[0] & masks[1] & (districts[0] > 0)
    if not np.all(wc[use] > 0):
        raise ValueError("Missing WorldCover data")
    print("water components", sorted(np.bincount(water.ravel()))[-10:])
    train_x, train_y, test_x, test_y = [], [], [], []
    rng = np.random.default_rng(4403)

    def features(path, key):
        return (
            np.load(path / "embeddings" / (key + ".npy"))
            .transpose(1, 2, 0)
            .astype("float32")
        )

    for i, key in enumerate(keys):
        sl = window(key)
        sample = use[sl] & (rng.random((64, 64)) < 0.025)
        held = i % 5 == 0
        for path, scene in zip(paths, scenes):
            (test_x if held else train_x).append(features(path, key)[sample])
            (test_y if held else train_y).append(scene[sl][sample])
    x = np.concatenate(train_x)
    y = np.concatenate(train_y)
    tx = np.concatenate(test_x)
    ty = np.concatenate(test_y)
    # Same readout for both dates, evaluated on patches outside training.
    support = []
    scores = []
    for code, mask in [(4, wc == 40), (6, inland)]:
        clf = LogisticRegression(C=10, max_iter=400).fit(x, y == code)
        scores.append(round(float(f1_score(ty == code, clf.predict(tx))), 4))
        for path in paths:
            output = np.zeros(size, bool)
            target = use & mask
            for key in keys:
                sl = window(key)
                if target[sl].any():
                    output[sl][target[sl]] = clf.predict(
                        features(path, key)[target[sl]]
                    )
            support.append(output)
    # Sum 16 x 16 analysis pixels into 320 m display cells, keeping both vintages.
    counts = np.stack(
        [a.reshape(200, 16, 300, 16).sum((1, 3)) for a in support], axis=-1
    )
    print("scores", scores, "km²", counts.sum((0, 1)) * 0.0004)
    inv = Transformer.from_crs(32649, 4326, always_xy=True)
    cells = []
    for y, x in zip(*np.where(counts.any(axis=-1))):
        lon, lat = wgs2gcj(
            *inv.transform(
                609 * 1280 + 320 * int(x) + 160, 1983 * 1280 - 320 * int(y) - 160
            )
        )
        cells.append([round(lon, 6), round(lat, 6), *counts[y, x].tolist()])
    manifest = {
        "dates": ["2024-12-19", "2025-12-09"],
        "tiles": len(keys),
        "f1": scores,
        "model_sha256": hashlib.sha256(
            (model / "model.safetensors").read_bytes()
        ).hexdigest(),
        "valid": int(use.sum()),
        "footprint": int((districts[0] > 0).sum()),
        "pixel_m": 20,
        "grid_m": 320,
        "cells": cells,
    }
    out = Path(__file__).resolve().parents[2] / "shenzhen/grid.json"
    if forecast:
        from encode import districts
        from rasterio.features import rasterize

        footprint = (
            rasterize(
                list(districts()),
                out_shape=size,
                transform=from_origin(609 * 1280, 1983 * 1280, 20, 20),
                dtype="uint8",
            )
            > 0
        )
        manifest.update(
            dates=["2025-12-09", "2026-12-14"],
            footprint=int(footprint.sum()),
            coverage=[
                round(float((use & mask).sum() / (footprint & mask).sum()), 5)
                for mask in [wc == 40, inland]
            ],
        )
        out = out.with_name("forecast_grid.json")
    out.write_text(json.dumps(manifest, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:3]), forecast="--forecast" in sys.argv)
