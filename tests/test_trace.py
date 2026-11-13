"""Calculation trace: every step shows formula, substituted numbers, provenance and result."""

import pytest

from gep_core import engine
from gep_core.kb import load

kb = load()
FOREST = {"RS-3.ECSR[森林]": 0.758, "RS-3.SCSR[森林]": 0.448, "RS-3.S[森林]": 15320.35, "RS-3.CCO2": 62.36}


def carbon(values):
    return engine.compute(kb, kb.method_for("RS-3", "海淀", "db11_m2"), values,
                          {k: {"grade": "A", "source": "测试"} for k in values})


def test_steps_follow_calc_order_with_refs():
    steps = carbon(FOREST)["steps"]
    assert [s["id"] for s in steps] == ["QCO2", "VCf"]
    assert [s["ref"] for s in steps] == ["B.16", "B.42"]


def test_known_term_is_computed_and_missing_terms_listed():
    q = carbon(FOREST)["steps"][0]
    forest = next(t for t in q["terms"] if t["member"] == "森林")
    assert forest["value"] == pytest.approx(44 / 12 * (0.758 + 0.448) * 15320.35)
    assert "0.758" in forest["substituted"] and "15,320.35" in forest["substituted"]
    shrub = next(t for t in q["terms"] if t["member"] == "灌丛")
    assert shrub["value"] is None and "RS-3.S[灌丛]" in shrub["missing"]


def test_partial_subtotal_is_labelled_and_never_the_result():
    res = carbon(FOREST)
    q, v = res["steps"]
    assert q["value"] is None and q["partial"]["covers"] == ["森林"]
    assert v["value"] is None
    assert v["partial"]["value"] == pytest.approx(q["partial"]["value"] * 62.36)
    assert res["state"] == "symbolic" and isinstance(res["value_yuan"], str)


@pytest.mark.parametrize("area,co2,value", [(80, 353.76, 39267.36),
                                           (15321.58, 67752.02676, 7520474.97036)])
def test_forest_trial_exposes_precise_partial_substitution_without_filling_unknowns(tmp_path, area, co2, value):
    from gep_core.service import GepService
    svc = GepService(tmp_path)
    result = svc.what_if("RS-3", "海淀", 2024,
                        {**FOREST, "RS-3.S[森林]": area, "RS-3.CCO2": 111}, "db11_m2")
    q, v = result["steps"]
    assert result["result"] == {"kind": "partial", "value": pytest.approx(value), "covers": ["森林"]}
    assert q["value"] is None and v["value"] is None
    assert q["partial"]["value"] == pytest.approx(co2)
    assert q["partial"]["covers"] == v["partial"]["covers"] == ["森林"]
    assert v["partial"]["substituted"] == f"{engine.fmt_num(co2)} × 111"
    assert v["partial"]["value_text"] == engine.fmt_num(value)
    assert "QCO2" in v["substituted"]  # The complete expression remains unresolved.
    assert "RS-3.S[灌丛]" in result["missing"]
    assert next(t for t in q["terms"] if t["member"] == "灌丛")["value"] is None
    text = engine.trace_text(result["steps"])
    assert f"{engine.fmt_num(co2)} × 111 = {engine.fmt_num(value)}" in text
    assert svc.store.db.execute("select count(*) from param_state").fetchone()[0] == 0
    assert svc.store.db.execute("select count(*) from audit").fetchone()[0] == 0


def test_partial_scope_survives_multiple_known_terms():
    values = {**FOREST, "RS-3.S[灌丛]": 120, "RS-3.ECSR[灌丛]": 0.758, "RS-3.SCSR[灌丛]": 0.448}
    q, v = carbon(values)["steps"]
    assert q["partial"]["covers"] == v["partial"]["covers"] == ["森林", "灌丛"]
    assert q["partial"]["substituted"].count("0.758") == 2
    assert q["value"] is None and v["value"] is None


def test_inputs_carry_provenance():
    q = carbon(FOREST)["steps"][0]
    s = next(i for i in q["inputs"] if i.get("param_key") == "RS-3.S[森林]")
    assert s["value"] == 15320.35 and s["grade"] == "A" and s["source"] == "测试" and not s["missing"]


def test_full_inputs_give_numeric_steps():
    m = kb.method_for("RS-3", "海淀", "db11_m2")
    res = engine.compute(kb, m, {k: 1.0 for k in m.keys()})
    assert all(s["value"] is not None for s in res["steps"])
    assert res["steps"][-1]["value"] == pytest.approx(res["value_yuan"])


@pytest.mark.parametrize("npp,respiration", [(1000000000000.01, 1000000000000.),
                                           (1.000000000000001, 1.),
                                           (1000000000000., 1000000000000.01)])
def test_nep_trial_preserves_small_signed_difference_and_matches_headline(tmp_path, npp, respiration):
    from gep_core.calculator import evaluate
    from gep_core.service import GepService
    svc = GepService(tmp_path)
    values = {"RS-3.NPP": npp, "RS-3.RS": respiration, "RS-3.CCO2": 111.}
    result = svc.what_if("RS-3", "海淀", 2025, values, "db11_m3")
    nep, co2, value = result["steps"]
    expected = (npp-respiration)*44/12*111
    assert nep["value"] == npp-respiration
    assert result["result"]["value"] == value["value"]
    assert value["value"] == pytest.approx(expected, rel=1e-12, abs=0)
    assert co2["value"] == pytest.approx((npp-respiration)*44/12, rel=1e-12, abs=0)
    # The visible operands must reproduce the difference rather than both
    # becoming the same rounded number. Negative results remain valid.
    assert evaluate(nep["substituted"].replace(",", ""), {}) == nep["value"]
    assert str(max(npp, respiration)) in result["trace_text"]
    for table in ("evidence", "param_state", "index_members", "audit"):
        assert svc.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_partial_biomass_trace_preserves_difference_without_filling_missing_types():
    from gep_core.calculator import evaluate
    method = kb.method_for("RS-3", "海淀", "db11_m1")
    values = {"RS-3.A[森林]": 100., "RS-3.C_C[森林]": .5,
              "RS-3.VBt[森林]": 1000000000000.01, "RS-3.VBt1[森林]": 1000000000000.,
              "RS-3.beta[森林]": .544, "RS-3.CCO2": 111.}
    result = engine.compute(kb, method, values)
    q, value = result["steps"]
    forest = next(term for term in q["terms"] if term["member"] == "森林")
    replay = evaluate(forest["substituted"].replace(",", "").replace("×", "*"), {})
    assert replay == pytest.approx(forest["value"], rel=1e-12, abs=0)
    assert "1000000000000.01" in q["partial"]["substituted"]
    assert q["partial"]["covers"] == value["partial"]["covers"] == ["森林"]
    assert result["state"] == "symbolic" and q["value"] is None and value["value"] is None


@pytest.mark.parametrize("code,mid", [(c, m.id) for c, ms in kb.methods.items() for m in ms.values()])
def test_every_method_traces(code, mid):
    m = kb.methods[code][mid]
    steps = engine.compute(kb, m, {k: 1.5 for k in m.keys()})["steps"]
    assert len(steps) == len(m.calc)
    text = engine.trace_text(steps)
    assert text and all(s["ref"] in text for s in steps if s["ref"])
