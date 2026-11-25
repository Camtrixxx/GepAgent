"""Independent numeric and provenance checks for the versioned result catalog."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from gep_core.results import CATALOG, REPORT_DATASET, ResultCatalog, extract_document


REPORT = Path(__file__).resolve().parents[1] / "北京市海淀区生态系统生产总值（GEP）核算技术报告（2025年度）3.docx"


@pytest.fixture
def catalog(tmp_path):
    return ResultCatalog(tmp_path)


def rid(code):
    return REPORT_DATASET + ":" + code


def test_report_has_17_indicators_and_nonduplicated_category_total(catalog):
    data = catalog.get_dataset(REPORT_DATASET)
    rows = data["results"]
    assert len([r for r in rows if r["role"] == "indicator"]) == 17
    categories = [catalog.get_result(i) for i in data["summary"]["category_ids"]]
    assert sum(r["value"] for r in categories) == 20594000000
    assert catalog.get_result(data["summary"]["total_id"])["value"] == 20594000000
    for r in rows:
        assert r["verification"]["business"] == "pending"
        assert r["kind"] == "report_reference"
        assert r["source_refs"] and r["source_refs"][0]["sha256"]
        assert r["method"]["version"] and r["limitations"]
    for code in ["MP-1", "MP-2", "MP-3", "MP-4"]:
        result = catalog.get_result(rid(code))
        assert result["value"] is None
        assert result["included_in"] == rid("SUPPLY")
        assert result["value_status"] == "included_without_breakdown"


def test_region_and_year_never_fall_back_to_other_data(catalog):
    assert catalog.query("北京市海淀区", 2025, "固碳")["results"][0]["id"] == rid("RS-3")
    assert catalog.query("海淀", 2024)["results"] == []
    assert catalog.query("朝阳", 2025)["datasets"] == []
    assert catalog.query("海淀", 2025, "碳价")["results"] == []
    assert catalog.query("北京市", 2025, "碳价")["results"][0]["value"] == 106
    assert catalog.query("海淀", 2025, "海淀生态价值")["results"][0]["indicator_id"] == "GEP"


def test_source_excerpt_and_missing_original_are_explicit(catalog):
    result = catalog.get_result(rid("RS-3"))
    source = next(s for s in result["sources"] if s["id"] == "haidian-report-2025")
    assert source["availability"] == "excerpt_only"
    assert source["original_available"] is False
    excerpt = catalog.source_excerpt("haidian-report-2025", 108, 7)
    assert len(excerpt["excerpts"]) == 1
    assert "0.06" in excerpt["excerpts"][0]["quote"]
    assert "5.79" in excerpt["excerpts"][0]["quote"]
    with pytest.raises(KeyError):
        catalog.source_excerpt("haidian-report-2025", 99999)
    with pytest.raises(KeyError):
        catalog.get_source("../../.env")


def test_price_excerpt_hash_is_not_misrepresented_as_entire_webpage(catalog):
    source = catalog.get_source("beijing-carbon-price-source-2024")
    assert source["hash_scope"] == "excerpt"
    assert source["sha256"] == hashlib.sha256(source["excerpt"].encode()).hexdigest()
    assert source["availability"] == "verified_excerpt_and_link"
    assert source["url"].startswith("https://www.beijing.gov.cn/")


@pytest.mark.parametrize("code,expected", [
    ("RS-1", 810415061.985), ("RS-2", 171429575.12710069),
    ("RS-3", 6136134.466), ("RS-4", 42100408), ("RS-5", 8743165111.041667),
    ("RS-6", 895525320), ("RS-7", 45233261), ("RS-8", 6359095.2),
    ("RS-9", 551596500), ("RS-10", 22045500),
])
def test_report_arithmetic_matches_independent_review(catalog, code, expected):
    result = catalog.recalculate(rid(code))
    assert result["result"]["value"] == pytest.approx(expected, abs=.001)
    assert result["result"]["unit"] == "元/年"
    assert result["formal"] is False
    assert result["verification"]["business"] == "pending"
    assert all(s.get("substituted") and s.get("label") and s.get("ref") for s in result["steps"])
    assert all(i.get("label") and i.get("basis") and i.get("unit") for i in result["inputs"])
    assert result["kind"] == "system_calculation"


def test_report_rounding_is_preserved_and_not_silently_replaced(catalog):
    before = catalog.get_result(rid("RS-3"))
    computed = catalog.recalculate(rid("RS-3"))
    after = catalog.get_result(rid("RS-3"))
    assert before == after
    assert after["display_value"] == .06
    assert after["value"] == 6000000
    assert computed["result"]["value"] / 10000 == pytest.approx(613.6134466)
    assert round(computed["result"]["value"] / 1e8, 2) == .06


def test_carbon_and_oxygen_have_correct_carbon_dioxide_basis(catalog):
    carbon = catalog.recalculate(rid("RS-3"))
    oxygen = catalog.recalculate(rid("RS-4"))
    carbon_steps = {s["name"]: s for s in carbon["steps"]}
    oxygen_steps = {s["name"]: s for s in oxygen["steps"]}
    assert carbon_steps["carbon_total"]["value"] == pytest.approx(15787.653)
    assert carbon_steps["carbon_dioxide"]["value"] == pytest.approx(57888.061)
    assert oxygen_steps["oxygen"]["value"] == pytest.approx(42100.408)
    assert oxygen_steps["oxygen"]["value"] != pytest.approx(carbon_steps["carbon_dioxide"]["value"]*32/12)
    assert any("32/44" in explanation for explanation in oxygen["interpretations"])
    rates = {i["name"]: i["value"] for i in carbon["inputs"] if i["name"].startswith("rate_")}
    assert rates == {"rate_urban": .35, "rate_forest": 1.206, "rate_garden": .523, "rate_crop": .30, "rate_water": .05}


def test_negative_water_balance_is_not_clipped(catalog):
    steps = {s["name"]: s for s in catalog.recalculate(rid("RS-1"))["steps"]}
    assert steps["water_crop"]["value"] == pytest.approx(-233563.648)
    assert steps["water_total"]["value"] == pytest.approx(54027670.799)


def test_aggregates_only_reconstruct_supported_components(catalog):
    r = catalog.recalculate(rid("REGULATION"))
    assert len(r["components"]) == 10
    assert r["result"]["value"] == pytest.approx(11294005966.819767)
    full = catalog.recalculate(rid("GEP"))
    assert full["result"]["value"] == pytest.approx(20594005966.819767)
    assert full["verification"]["arithmetic"] == "partial_reconstruction"
    assert any("未独立复算" in i["label"] for i in full["inputs"] if i["name"] == "culture")
    assert all(c["formal"] is False for c in full["components"])
    for code in ["SUPPLY", "CULTURE", "CS-2", "MP-1"]:
        with pytest.raises(ValueError):
            catalog.recalculate(rid(code))


def test_scenario_compares_to_unrounded_baseline_and_does_not_mutate(catalog):
    original = catalog.get_dataset(REPORT_DATASET)
    scenario = catalog.recalculate(rid("RS-3"), {"carbon_price": 127.2})
    assert scenario["kind"] == "scenario"
    assert scenario["result"]["value"] == pytest.approx(7363361.3592)
    assert scenario["comparison"]["relative_percent"] == pytest.approx(20)
    assert scenario["comparison"]["baseline_recalculated_value"] == pytest.approx(6136134.466)
    assert next(x for x in scenario["inputs"] if x["name"] == "carbon_price")["origin"] == "user"
    assert catalog.get_dataset(REPORT_DATASET) == original
    total = catalog.recalculate(rid("GEP"), {"carbon_price": 127.2})
    assert total["comparison"]["absolute"] == pytest.approx(1227226.8932)
    assert catalog.recalculate(rid("RS-3"), {"carbon_price": 0})["result"]["value"] == 0


@pytest.mark.parametrize("override", [{"carbon_price":float("nan")},{"carbon_price":float("inf")},{"carbon_price":True},{"carbon_price":-1},{"carbon_price":100001},{"carbon_price":"111"},{"forest_area":1},[],"bad"])
def test_invalid_scenarios_rejected(catalog,override):
    with pytest.raises(ValueError):
        catalog.recalculate(rid("RS-3"),override)


def test_price_override_not_silently_ignored_on_irrelevant_subject(catalog):
    with pytest.raises(ValueError):
        catalog.recalculate(rid("RS-1"), {"carbon_price": 120})


def test_real_price_time_comparison_is_not_gep_change(catalog):
    compared = catalog.compare("beijing-carbon-price-2024:carbon_price", "beijing-carbon-price-2025:carbon_price")
    assert compared["comparable"] is True
    assert compared["delta"]["absolute"] == -5
    assert compared["delta"]["relative_percent"] == pytest.approx(-4.5045045045)
    assert compared["delta"]["unit"] == "元/吨二氧化碳"
    assert "不代表GEP" in compared["notice"]
    assert len(compared["source_refs"]) == 2


@pytest.mark.parametrize("left,right", [(rid("RS-1"),rid("RS-2")),(rid("MP-1"),rid("MP-2")),(rid("GEP"),"beijing-carbon-price-2025:carbon_price"),(rid("RS-3"),rid("RS-3"))])
def test_noncomparable_values_never_get_growth_rate(catalog,left,right):
    compared = catalog.compare(left,right)
    assert compared["comparable"] is False
    assert compared["delta"] is None
    assert compared["reasons"]


def fixture_catalog(tmp_path, mutate):
    copied = tmp_path / "fixtures"
    shutil.copytree(CATALOG, copied)
    path = copied / "beijing_carbon_price_2024.json"
    data = json.loads(path.read_text())
    mutate(data["results"][0])
    path.write_text(json.dumps(data, ensure_ascii=False))
    return ResultCatalog(tmp_path / "runtime", copied)


@pytest.mark.parametrize("field,value",[("boundary_version","other-boundary"),("price_base_year",2024),("price_basis","不变价"),("unit","元/吨碳")])
def test_incompatible_metadata_blocks_comparison(tmp_path,field,value):
    c=fixture_catalog(tmp_path,lambda r:r.update({field:value}))
    assert c.compare("beijing-carbon-price-2024:carbon_price","beijing-carbon-price-2025:carbon_price")["delta"] is None


def test_zero_base_keeps_difference_but_no_infinite_growth(tmp_path):
    c=fixture_catalog(tmp_path,lambda r:r.update(value=0))
    result=c.compare("beijing-carbon-price-2024:carbon_price","beijing-carbon-price-2025:carbon_price")
    assert result["delta"]["absolute"]==106
    assert result["delta"]["relative_percent"] is None
    assert "基期为零" in result["notice"]


def test_mutating_response_cannot_change_catalog(catalog):
    c=catalog.get_result(rid("RS-3"))
    c["value"]=999
    c["source_refs"][0]["quote"]="fake"
    assert catalog.get_result(rid("RS-3"))["value"]==6000000
    assert "fake" not in catalog.get_result(rid("RS-3"))["source_refs"][0]["quote"]


@pytest.mark.skipif(not REPORT.exists(),reason="原始报告未提供；不影响随程序部署已核对摘录")
def test_actual_report_import_checks_every_cited_cell_and_detects_tampering(catalog):
    receipt=catalog.import_report(REPORT)
    assert receipt["checked_locations"]>=60
    assert catalog.get_source("haidian-report-2025")["original_available"] is True
    assert not (catalog.root/"gep.sqlite").exists()
    snapshot=catalog.root/"catalog/sources"/(receipt["source_sha256"]+".json")
    snapshot.write_text("{}")
    assert catalog.get_source("haidian-report-2025")["original_available"] is False
    catalog.import_report(REPORT)
    assert catalog.get_source("haidian-report-2025")["original_available"] is True


@pytest.mark.skipif(not REPORT.exists(),reason="原始报告未提供")
def test_original_sha_mismatch_is_not_silently_imported(catalog,tmp_path):
    edited=tmp_path/"edited.docx"
    edited.write_bytes(REPORT.read_bytes()+b"changed")
    with pytest.raises(ValueError,match="SHA256"):
        catalog.import_report(edited)
    assert not (catalog.root/"catalog").exists()


def test_invalid_docx_is_rejected(tmp_path):
    bad=tmp_path/"bad.docx";bad.write_text("not a docx")
    with pytest.raises(ValueError):
        extract_document(bad)
