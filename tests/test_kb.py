"""Knowledge-base integrity: every file loads, checks clean, and every computable method
evaluates to a finite number when all inputs are known."""

import math
import random

import pytest

from gep_core import engine
from gep_core.kb import KB

kb = KB()
METHODS = [(c, m) for c, ms in kb.methods.items() for m in ms.values()]


def test_kb_check_clean():
    assert kb.check() == []


def test_every_registered_subject_except_cs3_has_methods():
    missing = [c for c in kb.meta["subjects"] if c != "CS-3" and not kb.methods.get(c)]
    assert missing == []


@pytest.mark.parametrize("code,meth", METHODS, ids=[f"{c}/{m.id}" for c, m in METHODS])
def test_method_evaluates(code, meth):
    rnd = random.Random(hash((code, meth.id)) & 0xFFFF)
    vals = {k: rnd.uniform(1.0, 2.0) for k in meth.keys()}
    res = engine.compute(kb, meth, vals)
    if not meth.open_index and meth.raw.get("value"):
        assert res["state"] == "computed", res["parts"]
        assert math.isfinite(res["value_yuan"])
    for cid, v in res["parts"].items():
        if isinstance(v, float):
            assert math.isfinite(v), (cid, v)


@pytest.mark.parametrize("code", sorted(kb.subjects))
def test_formula_refs_present(code):
    for m in kb.methods[code].values():
        for c in m.calc:
            assert c.get("ref"), f"{code}/{m.id}/{c['id']} 缺公式编号"


def test_beijing_defaults_to_db11_where_available():
    for code, reg in kb.meta["subjects"].items():
        if reg.get("DB11") and kb.methods.get(code):
            assert kb.method_for(code, "海淀").id.startswith("db11"), code
