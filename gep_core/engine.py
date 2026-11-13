"""Deterministic subject computation over the knowledge base (kb.py).

Only accepted parameters (S2/S5 + V1) are substituted. Anything else stays a symbol, so a
subject with missing inputs returns a symbolic expression instead of a number (FR-05).
"""

from __future__ import annotations

import math
import re
from decimal import Decimal

import sympy as sp

from .kb import FUNCS, KB, Method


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


_IDENT = re.compile(r"[A-Za-z_\u4e00-\u9fff…][\w\u4e00-\u9fff…]*")


def fmt_num(v: float, *, exact=False) -> str:
    """Readable trace numbers without rounding intermediate results to cents."""
    if v == 0:
        return "0"
    a = abs(v)
    if exact:
        text = repr(float(v))
        if a >= 1e12 or a < 1e-4:
            return text.removesuffix(".0")
        text = format(Decimal(text), ",f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    if a >= 1e12 or a < 1e-4:
        return f"{v:.14g}"
    return f"{v:,.14g}"


def _label(sym_name: str) -> str:
    """S__灌丛 → S[灌丛]; N__氮__COD → N[氮,COD]."""
    name, _, mem = sym_name.partition("__")
    return f"{name}[{mem.replace('__', ',').replace('ALL', '*')}]" if mem else name


def _render(text: str, known: dict[str, float], expr: sp.Expr) -> str:
    """Substitute numbers into an expanded expression string; unknowns keep a readable label."""
    used = {sym: known[sym.name] for sym in expr.free_symbols if sym.name in known}
    rounded = {sym: float(fmt_num(value).replace(",", "")) for sym, value in used.items()}
    exact = False
    if used != rounded:
        actual, shown = expr.subs(used), expr.subs(rounded)
        # Keep missing terms symbolic. If rounding cannot be checked yet, retain
        # the original input precision rather than erase a possible difference.
        exact = bool(actual.free_symbols or shown.free_symbols)
        if not exact:
            try:
                exact = not math.isclose(float(actual), float(shown), rel_tol=1e-12, abs_tol=0)
            except (TypeError, ValueError, OverflowError):
                exact = True
    def rep(m):
        n = m.group(0)
        if n in FUNCS:
            return n
        if n not in known:
            return _label(n)
        value = fmt_num(known[n], exact=exact)
        return f"({value})" if known[n] < 0 else value
    out = _IDENT.sub(rep, text)
    return out.replace("**", "^").replace("*", " × ").replace("/", " / ")


def trace(kb: KB, meth: Method, values: dict[str, float],
          evidence: dict[str, dict] | None = None) -> list[dict]:
    """Step-by-step calculation: formula, substituted inputs with provenance, result per calc step."""
    evidence = evidence or {}
    key_of = {meth.symbol_of(k).name: k for k in meth.keys()}
    known: dict[str, float] = {meth.symbol_of(k).name: v for k, v in values.items() if k in meth.keys()}
    # partial[cid]: subtotal of the terms that are fully known (excludes missing items; display only)
    partial: dict[str, float] = {}
    steps = []
    for c in meth.calc:
        cid, e_local = c["id"], meth.local_exprs[c["id"]]
        inputs = []
        for sym in sorted(e_local.free_symbols, key=lambda x: x.name):
            n = sym.name
            if n in meth.local_exprs:  # an earlier step
                inputs.append({"kind": "step", "id": n, "value": known.get(n)})
                continue
            k = key_of.get(n)
            if k is None:
                continue
            pname, spec, mem = meth.keys()[k]
            ev = evidence.get(k) or {}
            inputs.append({"kind": "param", "param_key": k, "label": _label(n),
                           "name": spec["name"] + (f"（{mem}）" if mem else ""), "unit": spec["unit"],
                           "value": known.get(n), "missing": n not in known,
                           **{f: ev.get(f) for f in ("grade", "state", "source", "evidence_id") if ev.get(f)}})
        val = e_local.subs({sp.Symbol(n): v for n, v in known.items()})
        numeric = not val.free_symbols
        if numeric:
            known[cid] = float(val)
        step = {"id": cid, "ref": c.get("ref"), "unit": c.get("unit"), "formula": c["expr"],
                "substituted": _render(meth.local_text[cid], known if not numeric else
                                       {**known, cid: known[cid]}, e_local),
                "value": float(val) if numeric else None,
                "value_text": fmt_num(float(val)) if numeric else None,
                "missing": sorted({i["param_key"] for i in inputs if i.get("missing")} |
                                  {i["id"] for i in inputs if i["kind"] == "step" and i["value"] is None}),
                "inputs": inputs}
        if cid in meth.terms:
            step["terms"] = []
            for mem, text, e in meth.terms[cid]:
                tv = e.subs({sp.Symbol(n): v for n, v in known.items()})
                step["terms"].append({
                    "member": mem, "substituted": _render(text, known, e),
                    "value": float(tv) if not tv.free_symbols else None,
                    "value_text": fmt_num(float(tv)) if not tv.free_symbols else None,
                    "missing": sorted(key_of[s.name] for s in tv.free_symbols if s.name in key_of)})
            done = [t for t in step["terms"] if t["value"] is not None]
            if not numeric and done:
                partial[cid] = sum(t["value"] for t in done)
                step["partial"] = {"value": partial[cid], "value_text": fmt_num(partial[cid]),
                                   "covers": [t["member"] for t in done],
                                   "substituted": " + ".join(f"({t['substituted']})" for t in done)}
        elif not numeric:
            # later step fed by a partial subtotal: carry it forward, still labelled partial
            pv = e_local.subs({sp.Symbol(n): v for n, v in {**partial, **known}.items()})
            if not pv.free_symbols and any(sp.Symbol(k) in e_local.free_symbols for k in partial):
                partial[cid] = float(pv)
                covers = list(dict.fromkeys(member for st in steps if st.get("partial")
                                            and sp.Symbol(st["id"]) in e_local.free_symbols
                                            for member in st["partial"]["covers"]))
                step["partial"] = {"value": partial[cid], "value_text": fmt_num(partial[cid]),
                                   "covers": covers,
                                   "substituted": _render(meth.local_text[cid], {**partial, **known}, e_local)}
        steps.append(step)
    return steps


def trace_text(steps: list[dict]) -> str:
    """Plain-text rendering of a trace, for chat answers and logs."""
    lines = []
    for n, st in enumerate(steps, 1):
        if st["value"] is not None:
            res = f"= {st['value_text']} {st['unit'] or ''}"
        elif st.get("partial"):
            res = (f"（未能算出；已知部分小计 {st['partial']['value_text']} {st['unit'] or ''}，"
                   f"仅含{'、'.join(st['partial']['covers'])}，不计入正式结果）")
        else:
            res = "（未能算出）"
        lines.append(f"{n}. {st['id']}〔{st['ref'] or ''}〕 = {st['substituted']} {res}".rstrip())
        if st.get("partial", {}).get("substituted"):
            subtotal = st["partial"]
            lines.append(f"   已知部分（仅含{'、'.join(subtotal['covers'])}）："
                         f"{subtotal['substituted']} = {subtotal['value_text']} {st['unit'] or ''}")
        for t in st.get("terms", []):
            tres = f"= {t['value_text']}" if t["value"] is not None else f"缺：{'、'.join(t['missing'])}"
            lines.append(f"   · {t['member']}：{t['substituted']} {tres}")
        for i in st["inputs"]:
            if i["kind"] != "param":
                continue
            v = "缺失" if i["missing"] else f"{fmt_num(i['value'], exact=True)} {i['unit']}"
            tag = "  ".join(x for x in (i.get("grade") and f"{i['grade']}级", i.get("source")) if x)
            lines.append(f"     {i['label']} {i['name']}：{v}  {tag}".rstrip())
    return "\n".join(lines)


def compute(kb: KB, meth: Method, values: dict[str, float],
            evidence: dict[str, dict] | None = None) -> dict:
    """values: accepted param_key → value; evidence: param_key → provenance for the trace."""
    keys = meth.keys()
    subs = {meth.symbol_of(k): v for k, v in values.items() if k in keys}
    parts = {cid: _fmt(e.subs(subs)) for cid, e in meth.exprs.items()}
    steps = trace(kb, meth, values, evidence)
    # Expanded symbolic formulas can cancel large floating-point terms before
    # the displayed intermediate difference is applied. For known results use
    # the same ordered arithmetic as the trace, keeping unresolved expressions.
    parts.update({step["id"]: step["value"] for step in steps if step["value"] is not None})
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
            "done": f"{len(keys) - len(missing)}/{len(keys)}",
            "steps": steps}


def _unit(meth: Method, cid: str | None) -> str | None:
    return next((c.get("unit") for c in meth.calc if c["id"] == cid), None)
