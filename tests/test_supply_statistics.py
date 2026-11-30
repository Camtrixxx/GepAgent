"""Independent data/method boundaries for the official supply-statistics supplement.

Numbers and cell locations were verified against the government XLSX, not inferred
from the report's 14.20亿元 aggregate or implementation output.
"""
from decimal import Decimal
import json
import shutil

import pytest

from gep_core.results import CATALOG, REPORT_DATASET, ResultCatalog


DATASET = "haidian-2025-supply-statistics-v1"
MANIFEST = "haidian_2025_supply_statistics.json"
SOURCE = "haidian-agriculture-statistics-2025-q4"
XLSX_SHA = "0369c0ca8700866d35a246011f67576eeeba3a58c140c64b814afa4a2eab7116"
# Independently read E6/E7/E8/E9/E5, respectively; original unit: 万元.
EXPECTED = {"MP-1": 275360000, "MP-2": 177343000, "MP-3": 0,
            "MP-4": 0, "SUPPLY": 452703000}
CELLS = {"MP-1": "E6", "MP-2": "E7", "MP-3": "E8", "MP-4": "E9", "SUPPLY": "E5"}


@pytest.fixture
def catalog(tmp_path):
    return ResultCatalog(tmp_path)


def sid(code):
    return f"{DATASET}:{code}"


def rid(code):
    return f"{REPORT_DATASET}:{code}"


def test_supplement_is_a_separate_five_record_statistical_version(catalog):
    data = catalog.get_dataset(DATASET)
    assert data["kind"] == "statistical_reference"
    assert data["is_supplement"] is True
    assert data["year"] == 2025 and data["region"] == "海淀"
    assert "现价" in data["price_basis"]
    assert {r["indicator_id"] for r in data["results"]} == set(EXPECTED)
    for row in data["results"]:
        code = row["indicator_id"]
        assert row["id"] == sid(code)
        assert row["role"] == "supplement" and row["is_supplement"] is True
        assert row["kind"] == "statistical_reference"
        assert row["supplements_result_id"] == rid(code)
        assert row["value"] == EXPECTED[code]
        assert row["unit"] == "元/年"
        assert row["verification"]["business"] != "approved"


@pytest.mark.parametrize("code", EXPECTED)
def test_each_amount_retains_period_unit_and_specific_original_cell(catalog, code):
    row = catalog.get_result(sid(code))
    refs = [r for r in row["source_refs"] if r["source_id"] == SOURCE]
    numeric = next(r for r in refs if CELLS[code] in r.get("locator", {}).get("cells", []))
    assert numeric["locator"]["sheet"] == "季度数据1农林牧渔总产值"
    assert {"E3", "E4"}.issubset(numeric["locator"]["cells"])
    assert "2025" in numeric["quote"] and "万元" in numeric["quote"]
    assert numeric["sha256"] == XLSX_SHA and numeric["hash_scope"] == "full_file"
    assert numeric["url"].endswith("P020260126582799066559.xlsx")
    assert any("C13" in r.get("locator", {}).get("cells", []) for r in refs)


@pytest.mark.parametrize("code", ["MP-3", "MP-4"])
def test_published_zero_is_distinct_from_old_report_missing_breakdown(catalog, code):
    old, new = catalog.get_result(rid(code)), catalog.get_result(sid(code))
    assert old["value"] is None
    assert old["value_status"] == "included_without_breakdown"
    assert new["value"] == 0 and type(new["value"]) in (int, float)
    assert new["value_status"] != old["value_status"]
    assert old["supplementary_results"][0]["id"] == new["id"]
    assert old["supplementary_results"][0]["value"] == 0


def test_original_query_surfaces_supplement_without_overwriting_original(catalog):
    for code in EXPECTED:
        rows = catalog.query("北京市海淀区", 2025, code)["results"]
        old = next(r for r in rows if r["id"] == rid(code))
        new = next(r for r in old["supplementary_results"] if r["id"] == sid(code))
        assert new["value"] == EXPECTED[code]
        assert old["value"] == (1420000000 if code == "SUPPLY" else None)
    assert not any(r["dataset_id"] == DATASET for r in catalog.query("海淀", 2024)["results"])
    assert not any(r["dataset_id"] == DATASET for r in catalog.query("朝阳", 2025)["results"])


def test_statistical_sum_is_real_but_zero_independently_valued_indicators(catalog):
    before = catalog.get_dataset(REPORT_DATASET)
    result = catalog.recalculate(sid("SUPPLY"))
    expected = sum(Decimal(str(EXPECTED[k])) for k in ["MP-1", "MP-2", "MP-3", "MP-4"])
    assert expected == Decimal("452703000")
    assert result["result"]["value"] == float(expected)
    assert result["result"]["unit"] == "元/年"
    assert result["kind"] == "statistical_aggregation" and result["formal"] is False
    assert len(result["inputs"]) == 4 and result["steps"]
    assert sorted(i["value"] for i in result["inputs"]) == sorted(EXPECTED[k] for k in ["MP-1", "MP-2", "MP-3", "MP-4"])
    assert all(i["origin"] == "source" and i["basis"] for i in result["inputs"])
    assert all(s["expression"] and s["substituted"] and s["label"] for s in result["steps"])
    summary = result["calculation_summary"]
    assert summary["computed_count"] == 0 and summary["computed_items"] == []
    assert summary["referenced_count"] == 4
    assert {r["result_id"] for r in summary["referenced_items"]} == {sid(f"MP-{i}") for i in range(1, 5)}
    assert all(r["kind"] == "statistical_reference" and r["source_refs"] for r in summary["referenced_items"])
    assert result["comparison"]["absolute"] == 0
    assert catalog.get_dataset(REPORT_DATASET) == before


@pytest.mark.parametrize("code", ["MP-1", "MP-2", "MP-3", "MP-4"])
def test_individual_statistical_reference_cannot_be_presented_as_recalculation(catalog, code):
    assert catalog.get_result(sid(code))["can_recalculate"] is False
    with pytest.raises(ValueError):
        catalog.recalculate(sid(code))
    with pytest.raises(ValueError):
        catalog.recalculate(rid(code))


def test_statistical_sum_cannot_accept_unrelated_price_scenarios(catalog):
    with pytest.raises(ValueError):
        catalog.recalculate(sid("SUPPLY"), {"carbon_price": 120})


@pytest.mark.parametrize("bad_field,bad_value", [("value", None), ("year", 2024), ("region", "朝阳"), ("unit", "万元/年")])
def test_statistical_sum_rejects_missing_or_incompatible_sector(tmp_path, bad_field, bad_value):
    copied = tmp_path / "catalog"
    shutil.copytree(CATALOG, copied)
    path = copied / MANIFEST
    data = json.loads(path.read_text())
    next(r for r in data["results"] if r["indicator_id"] == "MP-4")[bad_field] = bad_value
    path.write_text(json.dumps(data, ensure_ascii=False))
    with pytest.raises(ValueError):
        ResultCatalog(tmp_path / "store", copied).recalculate(sid("SUPPLY"))


def test_gep_aggregate_keeps_original_supply_and_culture_instead_of_new_statistics(catalog):
    old = catalog.get_result(rid("GEP"))
    computed = catalog.recalculate(rid("GEP"))
    assert old["value"] == 20594000000
    assert computed["result"]["value"] == pytest.approx(20594005966.819767, rel=0, abs=.001)
    summary = computed["calculation_summary"]
    assert summary["computed_count"] == 10 and summary["referenced_count"] == 2
    referenced = {r["result_id"]: r for r in summary["referenced_items"]}
    assert referenced[rid("SUPPLY")]["value"] == 1420000000
    assert referenced[rid("CULTURE")]["value"] == 7880000000
    assert not any(r["result_id"].startswith(DATASET) for r in summary["referenced_items"])
    assert catalog.get_result(rid("GEP")) == old


def test_vegetable_and_fungi_quantity_is_not_claimed_as_all_agriculture(catalog):
    row = catalog.get_result(sid("MP-1"))
    physical = next(p for p in row["physical"] if "蔬菜" in p["name"])
    assert physical["value"] == 26651 and physical["unit"] == "吨/年"
    assert "部分" in physical["coverage"]
    assert any("E12" in r.get("locator", {}).get("cells", []) for r in physical["source_refs"])


def test_source_keeps_publication_year_separate_and_full_file_hash_scope(catalog):
    source = catalog.get_source(SOURCE)
    assert source["data_year"] == 2025 and source["published_at"] == "2026-01-26"
    assert source["sha256"] == XLSX_SHA and source["hash_scope"] == "full_file"
    assert source["attachment_url"].endswith("P020260126582799066559.xlsx")
    # Deep-copy protection: editing a retrieved reference must not change provenance.
    source["sha256"] = "changed"
    assert catalog.get_source(SOURCE)["sha256"] == XLSX_SHA


def test_original_report_four_missing_values_and_three_category_sum_are_unchanged(catalog):
    data = catalog.get_dataset(REPORT_DATASET)
    assert len([r for r in data["results"] if r["role"] == "indicator"]) == 17
    category_values = [catalog.get_result(r)["value"] for r in data["summary"]["category_ids"]]
    assert sum(category_values) == 20594000000
    assert all(catalog.get_result(rid(f"MP-{i}"))["value"] is None for i in range(1, 5))
