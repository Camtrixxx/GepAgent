"""Knowledge base loader, expression expansion and consistency checker.

Format: see kb/SCHEMA.md. Run `python -m gep_core.kb check` to validate every file.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import sympy as sp
import yaml

KB_DIR = Path(__file__).parent / "kb"
FUNCS = {"log": sp.log, "log10": lambda x: sp.log(x, 10), "exp": sp.exp, "sqrt": sp.sqrt,
         "Min": sp.Min, "Max": sp.Max, "Abs": sp.Abs, "Piecewise": sp.Piecewise, "pi": sp.pi}
SUBJECT_KEYS = {"code", "name", "group", "spec_code", "standards", "definition", "applicable_types",
                "notes", "methods"}
METHOD_KEYS = {"id", "name", "standard", "default_for", "priority_note", "index_sets", "params", "calc",
               "physical", "value", "notes"}
PARAM_KEYS = {"name", "symbol", "unit", "category", "index", "shared_key", "source_hint", "refs", "table",
              "derive", "note"}


@dataclass
class Method:
    subject: str
    id: str
    raw: dict
    index_sets: dict[str, list[str] | str]
    params: dict[str, dict]
    calc: list[dict]
    exprs: dict[str, sp.Expr] = field(default_factory=dict)  # calc id → fully substituted expression
    open_index: list[str] = field(default_factory=list)
    # per-step view for calculation traces: earlier calc ids stay as symbols
    local_text: dict[str, str] = field(default_factory=dict)  # calc id → expanded expr text
    local_exprs: dict[str, sp.Expr] = field(default_factory=dict)
    terms: dict[str, list[tuple[str, str, sp.Expr]]] = field(default_factory=dict)  # top-level sum split

    @property
    def computable(self) -> bool:
        return not self.open_index and bool(self.raw.get("value"))

    def members(self, idx) -> list[str]:
        idx = [idx] if isinstance(idx, str) else list(idx)
        out = [[]]
        for i in idx:
            vals = self.index_sets[i]
            out = [o + [v] for o in out for v in (vals if isinstance(vals, list) else ["*"])]
        return [",".join(o) for o in out]

    def param_key(self, name: str, member: str | None = None) -> str:
        spec = self.params[name]
        base = spec.get("shared_key") or f"{self.subject}.{name}"
        return f"{base}[{member}]" if member else base

    def keys(self) -> dict[str, tuple[str, dict, str | None]]:
        """Concrete parameter keys used by calc → (param name, spec, member)."""
        used = {s.name for e in self.exprs.values() for s in e.free_symbols}
        out = {}
        for name, spec in self.params.items():
            if spec.get("index"):
                for m in self.members(spec["index"]):
                    if _sym_name(name, m) in used:
                        out[self.param_key(name, m)] = (name, spec, m)
            elif name in used:
                out[self.param_key(name)] = (name, spec, None)
        return out

    def auxiliary(self) -> list[str]:
        """Declared params that do not enter calc directly (used to derive other params)."""
        used = {n for n, _, _ in self.keys().values()}
        return [n for n in self.params if n not in used]

    def symbol_of(self, key: str) -> sp.Symbol:
        name, _, m = self.keys()[key]
        return sp.Symbol(_sym_name(name, m))


def _sym_name(name: str, member: str | None) -> str:
    if member is None:
        return name
    return f"{name}__{member.replace(',', '__').replace('*', 'ALL')}"


def _match_paren(s: str, start: int) -> int:
    depth = 0
    for k in range(start, len(s)):
        depth += {"(": 1, ")": -1}.get(s[k], 0)
        if depth == 0:
            return k
    raise ValueError(f"括号不匹配：{s}")


def expand(expr: str, index_sets: dict, bound: dict[str, str] | None = None) -> str:
    """Expand sum_x(...) over index set members and X[i] → X__member."""
    bound = dict(bound or {})
    m = re.search(r"sum_([a-zA-Z])\(", expr)
    if m:
        var = m.group(1)
        if var not in index_sets:
            raise ValueError(f"sum_{var} 未在 index_sets 中定义")
        open_ = m.end() - 1
        close = _match_paren(expr, open_)
        body = expr[open_ + 1:close]
        # open index set (described, not enumerated): keep one series term, member "*"
        vals = index_sets[var] if isinstance(index_sets[var], list) else ["*"]
        terms = [f"({expand(body, index_sets, {**bound, var: v})})" for v in vals]
        return expand(expr[:m.start()] + "(" + " + ".join(terms) + ")" + expr[close + 1:], index_sets, bound)

    def sub(mm):
        name, idx = mm.group(1), [x.strip() for x in mm.group(2).split(",")]
        mem = []
        for x in idx:
            if x in bound:
                mem.append(bound[x])
            elif isinstance(index_sets.get(x), list) or x in index_sets:
                raise ValueError(f"下标 {x} 未被 sum_{x} 绑定：{mm.group(0)}")
            else:
                mem.append(x)  # literal member, e.g. N[氮]
        return _sym_name(name, ",".join(mem))
    return re.sub(r"([A-Za-z_]\w*)\[([^\[\]]+)\]", sub, expr)


def parse(expr: str, index_sets: dict, bound: dict[str, str] | None = None) -> sp.Expr:
    return parse_text(expand(expr, index_sets, bound))


def parse_text(text: str) -> sp.Expr:
    names = set(re.findall(r"[A-Za-z_一-鿿…][\w一-鿿…]*", text))
    local = {n: sp.Symbol(n) for n in names if n not in FUNCS}
    # Replace CJK-containing names with ASCII aliases for the parser, then map back.
    alias, back = {}, {}
    for k, n in enumerate(sorted(local, key=len, reverse=True)):
        if not n.isascii():
            a = f"_cjk{k}_"
            alias[n], back[a] = a, n
    for n, a in alias.items():
        text = re.sub(rf"(?<![\w一-鿿…]){re.escape(n)}(?![\w一-鿿…])", a, text)
    ns = {**FUNCS, **{alias.get(n, n): sp.Symbol(n) for n in local}}
    return sp.sympify(text, locals=ns)


def build_method(code: str, m: dict, members: dict[str, list[str]] | None = None) -> Method:
    """Parse a method; `members` binds open index sets to concrete lists for one region/year."""
    index_sets = {**(m.get("index_sets") or {}), **(members or {})}
    meth = Method(code, m["id"], m, index_sets, m.get("params") or {}, m.get("calc") or [])
    # only open index sets that a calc actually sums over block numeric evaluation
    meth.open_index = [k for k, v in index_sets.items() if not isinstance(v, list)
                       and any(f"sum_{k}(" in c["expr"] or f"[{k}]" in c["expr"] for c in meth.calc)]
    local = {}
    for c in meth.calc:
        text = expand(c["expr"], index_sets)
        e_local = parse_text(text)
        e = e_local.subs({sp.Symbol(k): v for k, v in local.items()})
        local[c["id"]] = e
        meth.exprs[c["id"]] = e
        meth.local_text[c["id"]], meth.local_exprs[c["id"]] = text, e_local
        split = _top_level_sum(c["expr"])
        if split:
            var, body = split
            vals = index_sets[var] if isinstance(index_sets[var], list) else ["*"]
            meth.terms[c["id"]] = [(v, t := expand(body, index_sets, {var: v}), parse_text(t)) for v in vals]
    return meth


def _top_level_sum(expr: str) -> tuple[str, str] | None:
    """'sum_i(body)' spanning the whole expression → (i, body)."""
    m = re.match(r"\s*sum_([a-zA-Z])\(", expr)
    if not m:
        return None
    close = _match_paren(expr, m.end() - 1)
    if expr[close + 1:].strip():
        return None
    return m.group(1), expr[m.end():close]


@lru_cache(maxsize=1)
def load(kb_dir: Path = KB_DIR) -> "KB":
    return KB(kb_dir)


class KB:
    def __init__(self, kb_dir: Path = KB_DIR):
        self.dir = kb_dir
        self.meta = yaml.safe_load((kb_dir / "meta.yaml").read_text())
        self.subjects: dict[str, dict] = {}
        self.methods: dict[str, dict[str, Method]] = {}
        self.tables: dict[str, dict] = {}
        self.errors: list[str] = []
        for f in sorted((kb_dir / "tables").glob("*.yaml")):
            try:
                t = yaml.safe_load(f.read_text())
                self.tables[t["id"]] = t
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"{f.name}: {e}")
        for f in sorted((kb_dir / "subjects").glob("*.yaml")):
            try:
                self._load_subject(yaml.safe_load(f.read_text()), f.name)
            except Exception as e:  # noqa: BLE001
                self.errors.append(f"{f.name}: {type(e).__name__}: {e}")

    def _load_subject(self, s: dict, fname: str):
        code = s["code"]
        self.subjects[code] = s
        self.methods[code] = {}
        for m in s.get("methods") or []:
            self.methods[code][m["id"]] = build_method(code, m)

    # -- queries ---------------------------------------------------------
    def region_chain(self, region: str) -> list[str]:
        return [region, *self.meta.get("region_parents", {}).get(region, [])]

    def method_for(self, code: str, region: str, method_id: str | None = None) -> Method | None:
        ms = self.methods.get(code) or {}
        if method_id:
            return ms.get(method_id)
        chain = self.region_chain(region)
        for scope in [*chain, "全国"]:
            for m in ms.values():
                if scope in (m.raw.get("default_for") or []):
                    return m
        return next(iter(ms.values()), None)

    def spec_for_key(self, code: str, key: str) -> tuple[Method, str, dict, str | None] | None:
        for m in (self.methods.get(code) or {}).values():
            k = m.keys()
            if key in k:
                return (m, *k[key])
        return None

    def subjects_using(self, key: str) -> list[str]:
        return [c for c, ms in self.methods.items() if any(key in m.keys() for m in ms.values())]

    # -- checks ----------------------------------------------------------
    def check(self) -> list[str]:
        errs = list(self.errors)
        cats = self.meta["categories"]
        shared = self.meta.get("shared_keys", {})
        for code in self.meta["subjects"]:
            if code not in self.subjects and code != "CS-3":
                errs.append(f"{code}: 缺少 subjects/{code}.yaml")
        for code, s in self.subjects.items():
            p = f"{code}"
            if code not in self.meta["subjects"]:
                errs.append(f"{p}: 未在 meta.yaml subjects 登记")
            for k in set(s) - SUBJECT_KEYS:
                errs.append(f"{p}: 未知字段 {k}")
            for m in s.get("methods") or []:
                mp = f"{p}/{m.get('id')}"
                for k in set(m) - METHOD_KEYS:
                    errs.append(f"{mp}: 未知字段 {k}")
                meth = self.methods[code].get(m.get("id"))
                if meth is None:
                    continue
                ids = {c["id"] for c in meth.calc}
                for name, spec in meth.params.items():
                    pp = f"{mp}.{name}"
                    for k in set(spec) - PARAM_KEYS:
                        errs.append(f"{pp}: 未知字段 {k}")
                    for k in ("name", "unit", "category"):
                        if k not in spec:
                            errs.append(f"{pp}: 缺 {k}")
                    if spec.get("category") not in cats:
                        errs.append(f"{pp}: 未知类别 {spec.get('category')}")
                    idx = spec.get("index")
                    for i in ([idx] if isinstance(idx, str) else idx or []):
                        if i not in meth.index_sets:
                            errs.append(f"{pp}: 下标 {i} 未在 index_sets 定义")
                    sk = spec.get("shared_key")
                    if sk and sk not in shared:
                        errs.append(f"{pp}: shared_key {sk} 未在 meta.yaml 定义")
                    if sk and shared[sk]["unit"] != spec.get("unit"):
                        errs.append(f"{pp}: 单位 {spec.get('unit')} 与共享键 {sk} 的 {shared[sk]['unit']} 不一致")
                    if spec.get("table") and spec["table"] not in self.tables:
                        errs.append(f"{pp}: 表 {spec['table']} 不存在于 tables/")
                    for name2 in ids & set(meth.params):
                        errs.append(f"{mp}: calc id {name2} 与参数同名")
                declared = {sp.Symbol(_sym_name(n, mem)).name for n, s2 in meth.params.items()
                            for mem in (meth.members(s2["index"]) if s2.get("index") else [None])}
                for c in meth.calc:
                    for sym in meth.exprs[c["id"]].free_symbols:
                        if sym.name not in declared:
                            errs.append(f"{mp}: calc {c['id']} 使用了未声明的量 {sym.name}")
                    for k in ("id", "expr", "unit"):
                        if k not in c:
                            errs.append(f"{mp}: calc 缺 {k}")
                for k in ("physical", "value"):
                    v = m.get(k)
                    if v and v not in ids:
                        errs.append(f"{mp}: {k}={v} 不是 calc id")
        for tid, t in self.tables.items():
            for k in ("id", "title", "source", "page", "columns", "rows"):
                if k not in t:
                    errs.append(f"table {tid}: 缺 {k}")
            n = len(t.get("columns") or [])
            for r, row in enumerate(t.get("rows") or []):
                if len(row) != n:
                    errs.append(f"table {tid}: 第 {r + 1} 行 {len(row)} 列，表头 {n} 列")
        return errs


def main(argv: list[str]) -> int:
    kb = KB()
    if argv[:1] == ["check"]:
        errs = kb.check()
        for e in errs:
            print("ERROR", e)
        n_m = sum(len(v) for v in kb.methods.values())
        print(f"{len(kb.subjects)} subjects, {n_m} methods, {len(kb.tables)} tables, {len(errs)} errors")
        return 1 if errs else 0
    if argv[:1] == ["show"] and len(argv) >= 2:
        for m in kb.methods.get(argv[1], {}).values():
            print(f"== {argv[1]} / {m.id}  computable={m.computable}  open_index={m.open_index}")
            for cid, e in m.exprs.items():
                print(f"  {cid} = {e}")
            print("  keys:", list(m.keys()))
            print("  auxiliary:", m.auxiliary())
        return 0
    print("usage: python -m gep_core.kb check | show <CODE>")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
