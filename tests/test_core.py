"""Acceptance-style tests for the deterministic core (需求说明书 §8.1 cases 8, 9, 11 etc.)."""

import sqlite3

import pytest

from gep_core import engine
from gep_core.service import DOCS, GepService
from gep_core.store import Evidence

REGION, YEAR = "海淀", 2025
BJ = str(DOCS / "DB11-T2059-2022.txt")


@pytest.fixture
def svc(tmp_path):
    return GepService(tmp_path)


def lookup(key, value, unit, **kw):
    base = dict(region=REGION, year=YEAR, param_key=key, value=value, unit=unit, channel="lookup",
                source="DB11/T 2059-2022 E.8", snapshot=BJ, data_year=2025, scope="北京",
                snippet="加湿器将1 m3水转化为蒸汽的耗电量为120 kWh")
    base.update(kw)
    return Evidence(**base)


def test_statutory_lookup_is_accepted_and_locked(svc):
    out = svc.submit(lookup("RS-5.y", 120, "kWh/m³"), "RS-5")
    assert out["state"] == "S2" and out["grade"] == "A" and out["check_state"] == "V1" and out["locked"]


def test_wrong_unit_fails_v02_and_rolls_back(svc):  # 验收用例 8
    out = svc.submit(lookup("RS-5.y", 120, "kWh/t"), "RS-5")
    assert out["check_state"] == "V2" and out["state"] == "S3"
    assert {"rule": "V-02", "code": "E-05"}.items() <= next(f for f in out["failures"] if f["rule"] == "V-02").items()


def test_fabricated_snippet_fails_v04(svc):
    out = svc.submit(lookup("RS-5.y", 150, "kWh/m³", snippet="加湿器耗电量为150 kWh"), "RS-5")
    assert out["check_state"] == "V2"
    assert any(f["rule"] == "V-04" for f in out["failures"])


def test_value_not_in_snippet_fails_v05(svc):
    out = svc.submit(lookup("RS-5.y", 200, "kWh/m³"), "RS-5")
    assert any(f["rule"] == "V-05" for f in out["failures"])


def test_three_failures_escalate_to_s8(svc):
    for _ in range(3):
        out = svc.submit(lookup("RS-5.y", 120, "kWh/t"), "RS-5")
    assert out["state"] == "S8"


def test_price_cannot_be_inverted(svc):  # 验收用例 10
    ev = lookup("RS-5.Pe", 0.5, "元/kWh", channel="inversion",
                extra={"n_samples": 30, "similarity": 0.9, "cv_error": 0.1, "model": "x"})
    out = svc.submit(ev, "RS-5")
    assert any(f["rule"] == "V-01" and "不可反演" in f["detail"] for f in out["failures"])


def test_out_of_period_fails_v03(svc):
    out = svc.submit(lookup("RS-5.y", 120, "kWh/m³", data_year=2015), "RS-5")
    assert any(f["rule"] == "V-03" for f in out["failures"])


def test_kb_has_no_errors(svc):
    assert svc.kb.check() == []


def test_beijing_uses_db11_method(svc):
    assert svc.kb.method_for("RS-5", "海淀").id == "db11"
    assert svc.kb.method_for("RS-5", "浙江").id == "gb_m2"


def test_area_is_shared_key(svc):
    assert "area_km2[森林]" in svc.kb.method_for("RS-5", "海淀").keys()


def test_missing_params_give_symbolic_expression(svc):  # FR-05 / 验收用例 11
    svc.submit(lookup("RS-5.y", 120, "kWh/m³"), "RS-5")
    res = svc.compute("RS-5", REGION, YEAR)
    assert res["state"] == "symbolic" and "RS-5.Pe" in res["missing"]
    assert isinstance(res["value_yuan"], str) and "Pe" in res["value_yuan"]
    assert res["method"] == "db11"


def test_v2_param_never_enters_result(svc):  # 验收用例 9
    svc.submit(lookup("RS-5.y", 120, "kWh/t"), "RS-5")
    assert "RS-5.y" in svc.compute("RS-5", REGION, YEAR)["missing"]


def test_c_factor_formula():
    assert engine.c_from_cover(0) == 1.0 and engine.c_from_cover(80) == 0.0
    assert engine.c_from_cover(50) == pytest.approx(0.6508 - 0.3436 * 1.69897, rel=1e-4)


def test_rs5_numeric_when_all_known(svc):
    m = svc.kb.method_for("RS-5", "海淀")
    res = engine.compute(svc.kb, m, {k: 1.0 for k in m.keys()})
    assert res["state"] == "computed" and isinstance(res["value_yuan"], float)


def test_audit_is_append_only(svc):
    svc.submit(lookup("RS-5.y", 120, "kWh/m³"), "RS-5")
    assert svc.audit_log(REGION, YEAR)
    with pytest.raises(sqlite3.DatabaseError):
        svc.store.db.execute("delete from audit")


def test_region_suffix_is_normalized(svc):
    out = svc.submit(lookup("RS-5.y", 120, "kWh/m³", region="海淀区"), "RS-5")
    assert out["state"] == "S2"
    assert svc.store.state("海淀", YEAR, "RS-5.y")["state"] == "S2"
    assert svc.plan("RS-5", "海淀区", YEAR)["region"] == "海淀"


def test_open_index_becomes_computable_after_members_registered(svc):
    plan = svc.plan("RS-10", REGION, YEAR)
    assert plan["open_index"] == ["i"]
    plan = svc.set_index_members("RS-10", REGION, YEAR, "i", ["苹果", "梨"])
    assert "open_index" not in plan
    keys = {p["param_key"] for p in plan["params"]}
    assert {"RS-10.Y[苹果]", "RS-10.D[梨]", "RS-10.P[苹果]"} <= keys
    res = svc.compute("RS-10", REGION, YEAR)
    assert res["state"] == "symbolic" and "RS-10.Y[苹果]" in res["missing"]


def test_index_members_are_audited_and_validated(svc):
    assert svc.set_index_members("RS-10", REGION, YEAR, "x", ["a"])["error"] == "E_INDEX"
    assert svc.set_index_members("RS-10", REGION, YEAR, "i", ["a", "a"])["error"] == "E_INDEX"
    svc.set_index_members("RS-10", REGION, YEAR, "i", ["苹果"])
    assert any(a["action"] == "明细登记" for a in svc.audit_log(REGION, YEAR))


@pytest.mark.parametrize("raw,expected", [
    ("北京市海淀区", "海淀"), ("海淀区", "海淀"), ("海淀", "海淀"), ("北京市", "北京"),
    ("浙江省", "浙江"), ("浙江省杭州市西湖区", "西湖"), ("内蒙古自治区", "内蒙古"),
])
def test_norm_region(raw, expected):
    from gep_core.service import norm_region
    assert norm_region(raw) == expected


def test_full_region_name_shares_state_with_short_name(svc):
    svc.submit(lookup("RS-5.y", 120, "kWh/m³", region="北京市海淀区"), "RS-5")
    assert svc.store.state("海淀", YEAR, "RS-5.y")["state"] == "S2"


@pytest.mark.parametrize("source,statutory", [
    ("生态环境部《2025年全国碳市场平稳有序运行》", True),
    ("北京市发展和改革委员会 电价表", True),
    ("北京市统计局《北京统计年鉴2025》", True),
    ("北京市园林绿化局 森林资源公报", True),
    ("某咨询公司研究报告", False),
    ("某能源集团有限公司官网", False),
])
def test_statutory_source(source, statutory):
    from gep_core.rules import STATUTORY
    assert bool(STATUTORY.search(source)) is statutory


def test_numbers_in_table_row_are_not_merged():
    from gep_core.rules import _numbers
    assert 15320.35 in _numbers("海淀区 2858.04 15320.35")
    assert 873601.15 in _numbers("北京市 873,601.15")


def test_statutory_source_with_agreeing_second_source_is_grade_a(svc):
    out = svc.submit(lookup("RS-5.y", 120, "kWh/m³", scope="海淀", extra={"second_value": 121}), "RS-5")
    assert out["grade"] == "A"


def test_non_statutory_two_sources_is_grade_b(svc):
    out = svc.submit(lookup("RS-5.y", 120, "kWh/m³", scope="海淀", source="某研究报告",
                            extra={"second_value": 121}), "RS-5")
    assert out["grade"] == "B"


def test_bare_number_snippet_fails_v04(svc):
    out = svc.submit(lookup("RS-5.y", 120, "kWh/m³", snippet="120"), "RS-5")
    assert any(f["rule"] == "V-04" and "上下文" in f["detail"] for f in out["failures"])


def test_snippet_matches_across_pdf_control_chars(svc):
    snippet = "表E.7 固定二氧化碳速率相关参数 参数名称 参考值 单位 0.758 (t·C/(hm2·a))"
    out = svc.submit(lookup("RS-3.ECSR[森林]", 0.758, "t C/(hm²·a)", snippet=snippet,
                            source="DB11/T 2059-2022 表E.7", data_year=2022), "RS-3")
    assert not any(f["rule"] == "V-04" for f in out.get("failures", [])), out.get("failures")


def test_first_submission_is_downgraded_for_coarser_scope(tmp_path):
    from gep_core import rules
    rules.REGION_PARENTS.clear()
    svc = GepService(tmp_path)
    out = svc.submit(lookup("RS-3.SCSR[森林]", 0.448, "t C/(hm²·a)", scope="北京", data_year=2022,
                            snippet="表E.7 固定二氧化碳速率相关参数 参数名称 参考值 单位 0.758 (t·C/(hm2·a)) 0.448"),
                     "RS-3")
    assert out["grade"] == "B"
