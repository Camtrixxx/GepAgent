"""Opt-in tests against the authenticated, pinned data and actual RF outputs.

GEP_RUN_REAL_XUANNV=1 <inference-python> -m pytest tests/test_xuannv_real.py -q
Requires the complete runtime assets and scripts/prepare_xuannv.py --classify.
"""
import csv
import json
import os
from pathlib import Path

import pytest
np = pytest.importorskip("numpy")
pytest.importorskip("rasterio")
pytest.importorskip("scipy")
from pyproj import Transformer

from gep_core import xuannv
from gep_core.xuannv_spatial import Assets, LAYERS, spatial_parameters, soil_retention, similar_places
from gep_core.xuannv_inference import cache_root, context_grids, predict, full_grid_prediction

pytestmark = pytest.mark.skipif(os.environ.get("GEP_RUN_REAL_XUANNV") != "1", reason="real assets are opt-in")


@pytest.fixture(scope="module")
def assets():
    root = Path(os.environ.get("GEP_XUANNV_ROOT", "data/external/xuannv_haidian_gep")).resolve()
    return Assets(root)


def test_real_area_counts_layers_and_no_data(assets):
    result = spatial_parameters(assets.root, 2025)
    assert not result.get("error") and not result["formal"]
    expected = {"U": 6110.55, "F": 9471, "O": 1628.51, "C": 1490.41, "W": 794.63, "B": 23556.74}
    assert {a["class_code"]: a["horizontal_area_hm2"] for a in result["areas"]} == expected
    assert sum(expected.values()) == pytest.approx(43051.84)
    forest = next(a for a in result["areas"] if a["class_code"] == "F")
    assert forest["slope_corrected_area_hm2"] > forest["horizontal_area_hm2"]
    assert forest["layers"]["fvc"]["missing_pixels"] == 0
    assert result["requires_temporal_assumption"] and result["capabilities"]["polygon_query"]


def test_embedding_valid_mask_norms_and_missing_coverage(assets):
    valid = assets.array("embedding/valid.npy").astype(bool)
    aoi = assets.array("aux/aoi.npy").astype(bool)
    assert np.count_nonzero(aoi & ~valid.all(0)) == 2929
    # All valid vectors, not arbitrary uninitialised storage outside the mask.
    for m, month in enumerate(xuannv.MONTHS):
        array = assets.array(f"embedding/emb_f16_{month}.npy")
        assert array.shape == (64, 3072, 3072) and array.dtype == np.float16
        for row in range(0, 3072, 64):
            selected = array[:, row:row+64, :][:, valid[m, row:row+64, :]].astype(np.float32)
            assert np.isfinite(selected).all()
            norm = np.linalg.norm(selected, axis=0)
            np.testing.assert_allclose(norm, 1, atol=.001, rtol=0)


def test_published_600_point_accuracy_recomputed_from_real_map(assets):
    with assets.file("labels/check600.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 600
    labels = list(xuannv.CLASSES)
    truth = np.array([labels.index(r["label"])+1 for r in rows])
    cls = assets.array("products/final_class.npy")
    pred = cls[[int(r["row"]) for r in rows], [int(r["col"]) for r in rows]]
    strata = np.array([int(r["stratum"][3:]) for r in rows])
    design = json.loads(assets.file("labels/check600_design.json").read_text())["stratum_px_aoi"]
    total = sum(design.values())
    weighted = sum(n/total * np.mean(pred[strata == int(k)] == truth[strata == int(k)]) for k,n in design.items())
    assert weighted == pytest.approx(.7727143242876342, abs=1e-12)
    assert np.count_nonzero(np.array([r["conf"] for r in rows]) != "l") == 314


def test_full_rf_reproduction_matches_every_published_pixel(assets):
    meta = json.loads((cache_root(assets)/"full_grid/receipt.json").read_text())
    assert meta["published_class_mismatches"] == 0
    assert meta["published_low_conf_mismatches"] == 0
    output = full_grid_prediction(assets, (0, 3072, 0, 3072))
    np.testing.assert_array_equal(output["classes"], assets.array("products/final_class.npy"))
    assert output["no_embedding_pixels_full_grid"] == 2929
    current = spatial_parameters(assets.root, 2025, predicted=output)
    published = spatial_parameters(assets.root, 2025)
    assert [a["low_confidence_pixels"] for a in current["areas"]] == [a["low_confidence_pixels"] for a in published["areas"]]
    assert current["inference"]["filled_without_embedding_pixels"] == 2929
    assert "quality" not in current and "published_product_quality" in current


def test_live_roi_rf_matches_its_saved_full_grid_raw_prediction(assets):
    window = (1200, 1232, 1200, 1232)
    output = predict(assets, window, context=context_grids(assets))
    raw = np.load(cache_root(assets)/"full_grid/raw.npy", allow_pickle=False)
    r0,r1,c0,c1 = window
    inside = assets.array("aux/aoi.npy", window).astype(bool) & output["valid"]
    assert inside.any()
    np.testing.assert_array_equal(output["classes"][inside], raw[r0:r1,c0:c1][inside])


def test_real_soil_value_agrees_with_independent_pixel_product(assets):
    r = {"value": 1200, "unit": "MJ·mm/(hm²·h·a)", "origin": "user", "basis": "验收测试情景"}
    k = {"value": .02, "unit": "t·hm²·h/(hm²·MJ·mm)", "origin": "user", "basis": "验收测试情景"}
    result = soil_retention(assets.root, 2025, None, r, k, ["F"])
    forest = assets.array("aux/aoi.npy").astype(bool) & (assets.array("products/final_class.npy") == 2)
    window = (0,3072,0,3072)
    c = assets.raster(LAYERS["c_log"], window)[0]
    ls = assets.raster(LAYERS["ls"], window)[0]
    expected = np.sum(1200 * .02 * ls[forest] * (1-c[forest]) * .01, dtype=np.float64)
    assert result["result"]["value"] == pytest.approx(expected, rel=1e-12)
    assert expected == pytest.approx(2908420.085485177, rel=1e-12)
    assert result["calculation"]["result"]["value"] == pytest.approx(expected, rel=1e-12)
    assert not result["formal"]


def test_real_similarity_returns_spatially_distinct_valid_places(assets):
    cls = assets.array("products/final_class.npy")
    valid = assets.array("embedding/valid.npy").all(0)
    rows, cols = np.where((cls == 2) & valid)
    r,c = int(rows[len(rows)//2]), int(cols[len(cols)//2])
    x,y = assets.transform*(c+.5,r+.5)
    lon,lat = Transformer.from_crs("EPSG:32650", "EPSG:4326", always_xy=True).transform(x,y)
    result, scores = similar_places(assets, [[lon,lat]], top_k=5)
    assert len(result["matches"]) == 5
    assert all(-1 <= h["cosine_similarity"] <= 1 for h in result["matches"])
    assert all((h["row"]-r)**2+(h["col"]-c)**2 >= 100 for h in result["matches"])
    assert all(valid[h["row"],h["col"]] for h in result["matches"])
    assert not result["formal"]
