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


def test_water_runoff_coefficients_are_traceable_to_named_original_appendix_row(catalog):
    expected_quote = "α | 径流系数（绿地/森林/园草/耕地/水域） | 0.192 0/0.013 3/0.095 4/0.469 6/0 | —"
    source = catalog.source_excerpt("haidian-report-2025", 347, 4)
    assert len(source["excerpts"]) == 1
    ref = source["excerpts"][0]
    assert ref["quote"] == expected_quote
    assert ref["sha256"] == "e9e566f9a47d70155272ee11b45d9ed7822712503505a25e78ac07d906d413a5"
    assert ref in catalog.get_result(rid("RS-1"))["source_refs"]
    calculation = catalog.recalculate(rid("RS-1"))
    assert ref in calculation["source_refs"]
    expected = {"urban": ("城市绿地", .192), "forest": ("森林", .0133),
                "garden": ("园地与草地", .0954), "crop": ("耕地", .4696), "water": ("湿地与水域", 0)}
    inputs = {i["name"]: i for i in calculation["inputs"]}
    for key, (name, value) in expected.items():
        item = inputs["runoff_" + key]
        assert item["value"] == value
        assert f"{name}={value}" in item["basis"]
        assert "附录B" in item["basis"] and "Word正文块347，行4" in item["basis"]
    assert calculation["result"]["value"] == pytest.approx(810415061.985, rel=0, abs=.001)


@pytest.mark.skipif(not REPORT.exists(), reason="原始报告未提供")
def test_added_excerpt_preserves_old_import_and_checks_new_row_on_reimport(tmp_path):
    old_dir = tmp_path / "old_catalog"
    shutil.copytree(CATALOG, old_dir)
    manifest = old_dir / "haidian_2025.json"
    data = json.loads(manifest.read_text())
    water = next(r for r in data["results"] if r["indicator_id"] == "RS-1")
    water["source_refs"] = [r for r in water["source_refs"] if r["locator"] != {"block": 347, "row": 4}]
    manifest.write_text(json.dumps(data, ensure_ascii=False))
    root = tmp_path / "data"
    old = ResultCatalog(root, old_dir)
    receipt = old.import_report(REPORT)
    assert receipt["checked_locations"] == 64
    before = {p.name: p.read_bytes() for p in (root / "catalog/sources").iterdir()}
    current = ResultCatalog(root)
    assert current.get_source("haidian-report-2025")["original_available"] is True
    assert before == {p.name: p.read_bytes() for p in (root / "catalog/sources").iterdir()}
    new_receipt = current.import_report(REPORT)
    assert new_receipt["checked_locations"] == 65
    assert new_receipt["source_sha256"] == receipt["source_sha256"]
    assert new_receipt["snapshot_sha256"] == receipt["snapshot_sha256"]


@pytest.mark.skipif(not REPORT.exists(), reason="原始报告未提供")
def test_runoff_excerpt_is_verified_against_actual_word_and_rejects_misattribution(tmp_path):
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with ZipFile(REPORT) as archive:
        body = ET.fromstring(archive.read("word/document.xml")).find("w:body", ns)
    row = list(body)[347].findall("w:tr", ns)[4]
    original = " | ".join("".join(t.text or "" for t in cell.findall(".//w:t", ns)) for cell in row.findall("w:tc", ns))
    directory = tmp_path / "edited_catalog"
    shutil.copytree(CATALOG, directory)
    manifest = directory / "haidian_2025.json"
    data = json.loads(manifest.read_text())
    water = next(r for r in data["results"] if r["indicator_id"] == "RS-1")
    excerpt = next(r for r in water["source_refs"] if r["locator"] == {"block": 347, "row": 4})
    assert excerpt["quote"] == original
    excerpt["quote"] = original.replace("0.192 0/0.013 3", "0.013 3/0.192 0")
    manifest.write_text(json.dumps(data, ensure_ascii=False))
    with pytest.raises(ValueError, match="摘录与原报告不一致"):
        ResultCatalog(tmp_path / "data", directory).import_report(REPORT)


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
    assert result["result"]["value"] == pytest.approx(expected, rel=0, abs=.001)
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


def test_execution_summary_separates_calculated_and_carried_components(catalog):
    original = catalog.get_dataset(REPORT_DATASET)
    carbon = catalog.recalculate(rid("RS-3"))
    summary = carbon["calculation_summary"]
    assert carbon["title"] == "固碳 · 本次计算"
    assert (summary["label"], summary["computed_count"], summary["referenced_count"]) == ("本次计算", 1, 0)
    assert summary["referenced_items"] == []
    assert summary["computed_items"] == [{"result_id": rid("RS-3"), "name": "固碳", "region": "海淀", "year": 2025,
                                           "value": pytest.approx(6136134.466), "unit": "元/年"}]
    regulation = catalog.recalculate(rid("REGULATION"))
    r_summary = regulation["calculation_summary"]
    assert (r_summary["computed_count"], r_summary["referenced_count"]) == (10, 0)
    assert {i["result_id"] for i in r_summary["computed_items"]} == {rid(f"RS-{n}") for n in range(1, 11)}
    assert sum(i["value"] for i in r_summary["computed_items"]) == pytest.approx(regulation["result"]["value"])
    gep = catalog.recalculate(rid("GEP"))
    g_summary = gep["calculation_summary"]
    assert (g_summary["label"], g_summary["computed_count"], g_summary["referenced_count"]) == ("组合计算", 10, 2)
    assert g_summary["computed_items"] == r_summary["computed_items"]
    assert [i["result_id"] for i in g_summary["referenced_items"]] == [rid("SUPPLY"), rid("CULTURE")]
    assert [i["value"] for i in g_summary["referenced_items"]] == [1420000000, 7880000000]
    assert all(i["kind"] == "report_reference" and i["source_refs"] for i in g_summary["referenced_items"])
    assert "未独立重算" in g_summary["notice"]
    assert gep["kind"] == "system_calculation" and gep["verification"]["arithmetic"] == "partial_reconstruction"
    assert sum(i["value"] for i in g_summary["computed_items"] + g_summary["referenced_items"]) == pytest.approx(gep["result"]["value"])
    g_summary["referenced_items"][0]["source_refs"][0]["quote"] = "edited response"
    assert catalog.get_dataset(REPORT_DATASET) == original
    assert "calculation_summary" not in catalog.get_result(rid("RS-3"))


def test_scenario_execution_coverage_does_not_turn_carried_values_into_calculations(catalog):
    base = catalog.recalculate(rid("GEP"))
    scenario = catalog.recalculate(rid("GEP"), {"carbon_price": 120})
    summary = scenario["calculation_summary"]
    assert scenario["kind"] == "scenario"
    assert summary["label"] == "情景计算" and scenario["title"].endswith(" · 情景计算")
    assert (summary["computed_count"], summary["referenced_count"]) == (10, 2)
    assert summary["referenced_items"] == base["calculation_summary"]["referenced_items"]
    carbon = next(i for i in summary["computed_items"] if i["result_id"] == rid("RS-3"))
    assert carbon["value"] == pytest.approx(6946567.32)
    assert scenario["comparison"]["absolute"] == pytest.approx(810432.854)
    assert scenario["verification"]["business"] == "pending"


def test_failed_calculation_does_not_return_execution_claim(catalog, monkeypatch):
    monkeypatch.setattr("gep_core.results.calculate", lambda *a, **kw: {"error": "E_TEST", "message": "未执行成功"})
    with pytest.raises(ValueError, match="未执行成功"):
        catalog.recalculate(rid("RS-3"))
    assert "calculation_summary" not in catalog.get_result(rid("RS-3"))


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


@pytest.mark.parametrize("query,expected", [
    ("RS-1", ["RS-1"]), ("rs-10", ["RS-10"]), ("ＲＳ－１", ["RS-1"]),
    ("RS-11", []), ("RS-100", []), ("只查 RS-1 的计算方法", ["RS-1"]),
    ("RS-1和RS-10有什么区别", ["RS-1", "RS-10"]),
    ("RS-1和固碳", ["RS-1", "RS-3"]),
])
def test_indicator_codes_match_whole_codes_not_numeric_prefixes(catalog, query, expected):
    assert [r["indicator_id"] for r in catalog.query("海淀", 2025, query)["results"]] == expected


@pytest.mark.parametrize("region", ["北京海淀区", "北京市海淀", "北京 海淀", "海淀区"])
def test_explicit_haidian_aliases_find_same_reference_without_relaxing_scope(catalog, region):
    from gep_core.service import norm_region
    assert norm_region(region) == "海淀"
    assert [r["id"] for r in catalog.query(region, 2025, "固碳")["results"]] == [rid("RS-3")]
    assert catalog.query(region, 2024, "固碳")["results"] == []
    assert catalog.query("北京朝阳区", 2025, "固碳")["results"] == []


@pytest.mark.parametrize("query,expected,value", [
    ("供给产品总值", "SUPPLY", 1420000000),
    ("供给服务总值", "SUPPLY", 1420000000),
    ("调节服务总值", "REGULATION", 11294000000),
    ("文化服务总值", "CULTURE", 7880000000),
    ("调节总值", "REGULATION", 11294000000),
    ("文化总值", "CULTURE", 7880000000),
    ("生态产品总值", "GEP", 20594000000),
    ("总值", "GEP", 20594000000),
])
def test_category_name_does_not_silently_return_whole_gep(catalog, query, expected, value):
    results = catalog.query("海淀", 2025, query)["results"]
    assert [(r["indicator_id"], r["value"]) for r in results] == [(expected, value)]


@pytest.mark.parametrize("query,expected", [
    ("GEP和调节服务分别多少", ["REGULATION", "GEP"]),
    ("调节服务、供给服务、文化服务分别多少", ["SUPPLY", "REGULATION", "CULTURE"]),
    ("供给产品合计和GEP", ["SUPPLY", "GEP"]),
    ("GEP与RS-1和RS-10", ["RS-1", "RS-10", "GEP"]),
    ("固碳和碳汇说的是一个指标吗", ["RS-3"]),
])
def test_multi_indicator_queries_keep_all_named_indicators(catalog, query, expected):
    assert [r["indicator_id"] for r in catalog.query("海淀", 2025, query)["results"]] == expected


def test_natural_supply_query_returns_four_missing_components_in_one_call(catalog):
    rows = catalog.query("海淀", 2025, "农业、林业、畜牧、渔业各值多少钱？")["results"]
    assert [(r["indicator_id"], r["value"]) for r in rows] == [
        ("MP-1", None), ("MP-2", None), ("MP-3", None), ("MP-4", None)]
    assert all(r["included_in"] == rid("SUPPLY") for r in rows)
    # Forest ecological services are not forestry material products.
    assert [r["indicator_id"] for r in catalog.query("海淀", 2025, "森林固碳价值")["results"]] == ["RS-3"]
    assert [r["indicator_id"] for r in catalog.query("海淀", 2025, "林业和森林固碳各是多少")["results"]] == ["MP-2", "RS-3"]


@pytest.mark.parametrize("price", [0, 0.01, 106, 120, 127.2, 100000])
def test_price_scenarios_preserve_noncarbon_components_and_precise_aggregate_delta(catalog, price):
    from decimal import Decimal
    # Independent source values: 57,888.061 t CO2/year; do not call the
    # production calculator to construct the expected scenario or difference.
    amount = Decimal("57888.061") * Decimal(str(price))
    difference = amount - Decimal("6136134.466")
    result = catalog.recalculate(rid("GEP"), {"carbon_price": price})
    carbon = next(c for c in result["components"] if c["result_id"] == rid("RS-3"))
    assert carbon["result"]["value"] == pytest.approx(float(amount), rel=0, abs=0.00001)
    assert result["comparison"]["absolute"] == pytest.approx(float(difference), rel=0, abs=0.00001)
    for component in result["components"]:
        if component is not carbon:
            assert component["kind"] == "system_calculation"
            assert component["overrides"] == {}
    assert result["baseline"]["value"] == 20594000000
