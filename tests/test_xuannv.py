"""Artifact integrity, raster-area semantics, and isolation of external candidates."""
import json
from pathlib import Path

import numpy as np
import pytest

from gep_core import xuannv
from gep_core.service import GepService
from gep_web.agent import activity


def repin(root, monkeypatch):
    files = [{"path": n, "size": (root / n).stat().st_size, "sha256": xuannv.sha256(root / n)}
             for n in xuannv.FILES]
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps({"repo": xuannv.DATASET, "files": files}))
    monkeypatch.setattr(xuannv, "MANIFEST_SHA256", xuannv.sha256(manifest))


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    root = tmp_path / "bundle"
    for n in xuannv.FILES:
        (root / n).parent.mkdir(parents=True, exist_ok=True)
    # Small classified area in the actual release grid; uint8 AOI is deliberate.
    cls = np.zeros((3072, 3072), dtype=np.uint8)
    cursor = 0
    for i in range(1, 7):
        cls[0, cursor:cursor + i] = i
        cursor += i
    np.save(root / "products/final_class.npy", cls)
    np.save(root / "aux/aoi.npy", (cls > 0).astype(np.uint8))
    (root / "embedding/grid.json").write_text(json.dumps({
        "height": 3072, "width": 3072, "crs": "EPSG:32650", "transform": [10, 0, 418374, 0, -10, 4446003],
        "months": ["202512", "202601", "202602", "202603", "202604", "202605"]}))
    (root / "products/area_details.json").write_text(json.dumps({
        "final_hm2_horizontal": {c: i / 100 for i, c in enumerate(xuannv.CLASSES, 1)},
        "final_hm2_slope_corrected": {c: i / 90 for i, c in enumerate(xuannv.CLASSES, 1)},
        "aoi_hm2_horizontal": 0.21, "low_conf_frac": 0.26, "no_embedding_px": 1}))
    (root / "products/check600_scores_all_methods.json").write_text(json.dumps({"v4_current": {
        "OA_weighted": 0.773, "OA_weighted_conf": 0.898,
        "UA": dict.fromkeys(xuannv.CLASSES, 0.8), "PA": dict.fromkeys(xuannv.CLASSES, 0.7)}}))
    (root / "products/numbers.json").write_text(json.dumps({"Qtot": 975.7, "R": 2200, "K": 0.032}))
    (root / "models/model_card.json").write_text(json.dumps({"test_blocks": {"OA": 0.965}}))
    repin(root, monkeypatch)
    return root


def change_json(root, name, fn, monkeypatch):
    p = root / name
    d = json.loads(p.read_text())
    fn(d)
    p.write_text(json.dumps(d))
    repin(root, monkeypatch)


def test_horizontal_area_recomputed_and_distinguished_from_slope(bundle):
    result = xuannv.parameters(bundle, "海淀", 2025, "F")
    forest = result["areas"][0]
    assert forest["pixel_count"] == 2
    assert forest["horizontal_area_hm2"] == 0.02
    assert forest["horizontal_area_km2"] == 0.0002
    assert forest["slope_corrected_area_hm2"] > forest["horizontal_area_hm2"]
    assert result["aoi_horizontal_hm2"] == 0.21
    assert result["quality"]["area_weighted_accuracy_600"] == 0.773
    assert "Qtot" not in result and "R" not in result and "cv_error" not in result["quality"]


def test_mixed_classes_have_no_silent_mapping_or_missing_shrub_zero(bundle):
    rows = {r["class_code"]: r for r in xuannv.parameters(bundle, "海淀", 2025)["areas"]}
    assert rows["U"]["mapping"]["trial_keys"] == {"RS-6.S_veg[城市绿地]": "km²"}
    for code in "OCWB":
        assert rows[code]["mapping"]["trial_keys"] == {}
    assert "灌丛" not in [r["name"] for r in rows.values()]


@pytest.mark.parametrize("year", [2024, 2025, 2026])
def test_cross_year_period_remains_explicit_even_in_2025_or_2026(bundle, year):
    out = xuannv.parameters(bundle, "海淀", year, "F")
    assert out["requested_year"] == year
    assert out["observation_period"]["start"] == "2025-12"
    assert out["requires_temporal_assumption"] and not out["same_year_measurement"]
    assert not out["formal"] and not out["capabilities"]["new_model_inference"]


def test_tampered_file_and_unknown_manifest_fail_closed(bundle):
    (bundle / "products/area_details.json").write_text("{}")
    assert xuannv.parameters(bundle, "海淀", 2025)["error"] == "E_XUANNV_INTEGRITY"
    (bundle / "manifest.json").write_text("{}")
    assert xuannv.parameters(bundle, "海淀", 2025)["error"] == "E_XUANNV_INTEGRITY"


def test_mismatched_reported_area_rejected_despite_matching_file_hash(bundle, monkeypatch):
    change_json(bundle, "products/area_details.json",
                lambda d: d["final_hm2_horizontal"].update(F=0.03), monkeypatch)
    assert xuannv.parameters(bundle, "海淀", 2025)["error"] == "E_XUANNV_AREA"


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), -1])
def test_invalid_numeric_values_not_returned_as_candidates(bundle, monkeypatch, value):
    change_json(bundle, "products/area_details.json",
                lambda d: d["final_hm2_horizontal"].update(F=value), monkeypatch)
    assert xuannv.parameters(bundle, "海淀", 2025)["error"] == "E_XUANNV_SCHEMA"


@pytest.mark.parametrize("bad_class", [0, 7])
def test_unknown_classified_pixel_not_zero_filled(bundle, monkeypatch, bad_class):
    p = bundle / "products/final_class.npy"
    a = np.load(p, allow_pickle=False); a[0, 0] = bad_class; np.save(p, a)
    repin(bundle, monkeypatch)
    assert xuannv.parameters(bundle, "海淀", 2025)["error"] == "E_XUANNV_SCHEMA"


def test_foreign_scope_missing_bundle_and_invalid_class_are_explicit(tmp_path):
    foreign = xuannv.parameters(tmp_path, "朝阳", 2025)
    assert foreign["error"] == "E_XUANNV_REGION"
    shown = activity({"name": "mcp_gep_get_xuannv_parameters", "phase": "end", "result": foreign})
    assert shown["state"] == "error" and "仅覆盖海淀" in shown["detail"]
    assert shown["links"] == []
    assert xuannv.parameters(tmp_path, "海淀", 2025)["error"] == "E_XUANNV_MISSING"
    assert xuannv.parameters(tmp_path, "海淀", 2025, "../../file")["error"] == "E_XUANNV_CLASS"


def test_external_symlink_rejected(bundle, tmp_path):
    p = bundle / "products/numbers.json"
    outside = tmp_path / "outside.json"; outside.write_bytes(p.read_bytes())
    p.unlink(); p.symlink_to(outside)
    assert xuannv.parameters(bundle, "海淀", 2025)["error"] == "E_XUANNV_FILE"


def test_service_record_to_calculation_retains_provenance_without_formal_writes(bundle, tmp_path, monkeypatch):
    monkeypatch.setenv("GEP_XUANNV_ROOT", str(bundle))
    svc = GepService(tmp_path / "instance")
    before = svc.store.db.total_changes
    out = svc.xuannv_parameters("北京市海淀区", 2025, "F")
    assert "record_id" in out
    assert (svc.root / "remote_sensing" / (out["record_id"] + ".json")).is_file()
    inp = out["areas"][0]["calculation_input"]
    calc = svc.calculate({"area": inp}, [{"name": "km2", "label": "换算平方公里",
                          "expression": "area/100", "unit": "平方公里"}], "面积换算", out["notice"])
    assert calc["result"]["value"] == 0.0002
    assert out["record_id"] in calc["inputs"]["area"]["basis"]
    assert svc.store.db.total_changes == before
    public = activity({"name": "mcp_gep_get_xuannv_parameters", "phase": "end", "result": out})
    assert public["label"] == "读取玄女遥感成果" and "水平面积" in public["detail"]
    assert public["links"][0]["url"] == xuannv.SOURCE_URL
    shown = activity({"name": "mcp_gep_calculate", "phase": "end", "result": calc})
    assert shown["links"][0]["url"] == xuannv.SOURCE_URL
    assert "record_id" not in public and "manifest_sha256" not in public
