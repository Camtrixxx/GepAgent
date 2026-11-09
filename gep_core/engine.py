"""Deterministic subject computation over the knowledge base (kb.py).

Only accepted parameters (S2/S5 + V1) are substituted. Anything else stays a symbol, so a
subject with missing inputs returns a symbolic expression instead of a number (FR-05).
"""

from __future__ import annotations

import math

import sympy as sp

from .kb import KB, Method


def c_from_cover(f_pct: float) -> float:
    """DB11/T 2059-2022 C.11: vegetation cover factor from cover percentage."""
    if f_pct <= 0:
        return 1.0
    if f_pct > 78.3:
        return 0.0
    return 0.6508 - 0.3436 * math.log10(f_pct)


def _fmt(e):
    if isinstance(e, (int, float)):
        return float(e)
    if not e.free_symbols:
        return float(e)
    return str(e)


def compute(kb: KB, meth: Method, values: dict[str, float]) -> dict:
    """values: accepted param_key → value."""
    keys = meth.keys()
    subs = {meth.symbol_of(k): v for k, v in values.items() if k in keys}
    parts = {cid: _fmt(e.subs(subs)) for cid, e in meth.exprs.items()}
    missing = sorted(k for k in keys if k not in values)
    vid, pid = meth.raw.get("value"), meth.raw.get("physical")
    state = "symbolic" if missing or meth.open_index else "computed"
    if not vid:
        state = "no_valuation"
    return {"subject": meth.subject, "name": kb.subjects[meth.subject]["name"], "method": meth.id,
            "method_name": meth.raw.get("name"), "standard": meth.raw.get("standard"),
            "state": state,
            "physical": {"id": pid, "unit": _unit(meth, pid), "value": parts.get(pid)} if pid else None,
            "value_yuan": parts.get(vid) if vid else None,
            "parts": parts, "missing": missing, "open_index": meth.open_index,
            "done": f"{len(keys) - len(missing)}/{len(keys)}"}


def _unit(meth: Method, cid: str | None) -> str | None:
    return next((c.get("unit") for c in meth.calc if c["id"] == cid), None)
