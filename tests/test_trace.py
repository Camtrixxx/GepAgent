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


def test_inputs_carry_provenance():
    q = carbon(FOREST)["steps"][0]
    s = next(i for i in q["inputs"] if i.get("param_key") == "RS-3.S[森林]")
    assert s["value"] == 15320.35 and s["grade"] == "A" and s["source"] == "测试" and not s["missing"]


def test_full_inputs_give_numeric_steps():
    m = kb.method_for("RS-3", "海淀", "db11_m2")
    res = engine.compute(kb, m, {k: 1.0 for k in m.keys()})
    assert all(s["value"] is not None for s in res["steps"])
    assert res["steps"][-1]["value"] == pytest.approx(res["value_yuan"])


@pytest.mark.parametrize("code,mid", [(c, m.id) for c, ms in kb.methods.items() for m in ms.values()])
def test_every_method_traces(code, mid):
    m = kb.methods[code][mid]
    steps = engine.compute(kb, m, {k: 1.5 for k in m.keys()})["steps"]
    assert len(steps) == len(m.calc)
    text = engine.trace_text(steps)
    assert text and all(s["ref"] in text for s in steps if s["ref"])
