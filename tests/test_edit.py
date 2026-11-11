"""User edits: checked replacement, unlock audit, what-if and change propagation."""

import pytest

from gep_core.service import GepService
from gep_core.store import Evidence

R, Y = "海淀", 2025
FOREST_ROW = "一、林地和湿地面积 (一)森林面积 公顷 1 873601.15 282.25 152.02 11394.71 9410.18 2858.04 15320.35"


@pytest.fixture
def svc(tmp_path):
    s = GepService(tmp_path)
    src = s.snapshot_text(FOREST_ROW + " 补充测量 森林面积 16000.00 公顷", "海淀林地补测报告")["snapshot"]
    s._src = src
    for key, val, snip in [("RS-3.ECSR[森林]", 0.758, "森林植被固碳速率 0.758 t C/(hm²·a)"),
                           ("RS-3.SCSR[森林]", 0.448, "森林土壤固碳速率 0.448 t C/(hm²·a)"),
                           ("RS-3.CCO2", 62.36, "全国碳市场全年交易均价为62.36元/吨")]:
        path = s.snapshot_text(snip + " 来源说明文字", "测试来源")["snapshot"]
        s.submit(ev(key, val, "t C/(hm²·a)" if "CSR" in key else "元/t", snip, path,
                    "北京市园林绿化局" if "CSR" in key else "生态环境部"), "RS-3")
    s.submit(ev("RS-3.S[森林]", 15320.35, "hm²", FOREST_ROW, src), "RS-3")
    return s


def ev(key, value, unit, snippet, snapshot, source="北京市园林绿化局《2025年森林资源情况》"):
    return Evidence(region=R, year=Y, param_key=key, value=value, unit=unit, channel="lookup", source=source,
                    snippet=snippet, snapshot=snapshot, data_year=2025, scope="海淀")


def test_setup_is_accepted_and_locked(svc):
    st = svc.store.state(R, Y, "RS-3.S[森林]")
    assert st["state"] == "S2" and st["locked"] == 1


def test_plain_resubmit_of_locked_value_is_refused(svc):
    out = svc.submit(ev("RS-3.S[森林]", 16000.0, "hm²", "补充测量 森林面积 16000.00 公顷", svc._src), "RS-3")
    assert out["error"] == "E_LOCKED"


def test_change_requires_reason(svc):
    out = svc.change_param(ev("RS-3.S[森林]", 16000.0, "hm²", "补充测量 森林面积 16000.00 公顷", svc._src),
                           "RS-3", "", "user:张三")
    assert out["error"] == "E_REASON"


def test_valid_change_replaces_value_and_reports_impact(svc):
    out = svc.change_param(ev("RS-3.S[森林]", 16000.0, "hm²", "补充测量 森林面积 16000.00 公顷", svc._src),
                           "RS-3", "采用 2025 年补测数据", "user:张三")
    assert out["changed"] and out["before"] == 15320.35 and out["after"] == 16000.0
    assert svc.store.accepted_value(R, Y, "RS-3.S[森林]")["value"] == 16000.0
    imp = next(i for i in out["impact"] if i["subject"] == "RS-3")
    expected = 44 / 12 * (0.758 + 0.448) * (16000 - 15320.35) * 62.36
    assert imp["delta"]["abs"] == pytest.approx(expected, rel=1e-6)
    actions = [(a["action"], a["actor"]) for a in svc.audit_log(R, Y, "RS-3.S[森林]")]
    assert ("解锁", "user:张三") in actions


def test_failing_change_keeps_old_value_and_lock(svc):
    out = svc.change_param(ev("RS-3.S[森林]", 99999.0, "hm²", "编造的森林面积 99999 公顷", svc._src),
                           "RS-3", "试试", "user:张三")
    assert out["changed"] is False and any(f["rule"] == "V-04" for f in out["failures"])
    st = svc.store.state(R, Y, "RS-3.S[森林]")
    assert st["state"] == "S2" and st["locked"] == 1
    assert svc.store.accepted_value(R, Y, "RS-3.S[森林]")["value"] == 15320.35


def test_what_if_writes_nothing(svc):
    n_before = svc.store.db.execute("select count(*) from audit").fetchone()[0]
    out = svc.what_if("RS-3", R, Y, {"RS-3.S[森林]": 20000.0}, "db11_m2")
    assert out["trial"] and out["result"]["kind"] == "partial"
    assert out["result"]["value"] > out["baseline"]["value"]
    assert svc.store.db.execute("select count(*) from audit").fetchone()[0] == n_before
    assert svc.store.accepted_value(R, Y, "RS-3.S[森林]")["value"] == 15320.35


def test_trial_values_are_labelled_in_trace(svc):
    steps = svc.what_if("RS-3", R, Y, {"RS-3.S[灌丛]": 500.0}, "db11_m2")["steps"]
    shrub = next(i for i in steps[0]["inputs"] if i.get("param_key") == "RS-3.S[灌丛]")
    assert shrub["grade"] == "试算"


def test_user_source_snapshot_is_audited(svc):
    assert any(a["action"] == "上传来源" for a in
               [dict(r) for r in svc.store.db.execute("select * from audit")])
