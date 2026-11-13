"""Deterministic grading (需求说明书 §5) and validation rules V-01～V-06 (§3.4).

Same input → same verdict. RULE_VERSION is stored with every verdict.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

RULE_VERSION = "2026.11.13-r3"

# 法定源：标准、统计年鉴、政府公报与价格文件。命中且时空匹配 → A。
# 法定源：标准、统计年鉴与公报、各级政府及其部门（部、委、局、厅）的发布物
STATUTORY = re.compile(
    r"(GB/?T?\s*\d|DB\d{2}/?T?\s*\d|HJ\s*\d|LY/?T\s*\d|SL\s*\d|统计年鉴|统计公报|公报|年鉴|"
    r"人民政府|国务院|[\u4e00-\u9fff]{1,12}(?:部|委员会|委|局|厅|办公室)(?![\u4e00-\u9fff]*(?:公司|集团))|"
    r"发改委|价格)")
DOWNGRADE = {"A": "B", "B": "C", "C": "C", "D": "D"}
CITY_LEVEL_OK = {"price", "method_constant"}
# a bare number like "15320.35" occurs somewhere in almost any long snapshot; demand its label too
MIN_SNIPPET_CONTEXT = 6
# 空间层级：区 ⊂ 市 ⊂ 华北 ⊂ 全国
REGION_PARENTS: dict[str, list[str]] = {}  # filled from kb meta.yaml region_parents by GepService

UNIT_ALIASES = {"km2": "km²", "m3/a": "m³/a", "t/m3": "t/m³", "元/m3": "元/m³", "kwh/m³": "kWh/m³",
                "kwh/m3": "kWh/m³", "元/kwh": "元/kWh", "kj/(m2·d)": "kJ/(m²·d)", "g/cm3": "g/cm³"}


def norm_unit(u: str) -> str:
    u = unicodedata.normalize("NFKC", (u or "").strip()).replace(" ", "")
    u = u.replace("²", "2").replace("³", "3")
    for k, v in UNIT_ALIASES.items():
        if u.lower() == k.lower():
            return unicodedata.normalize("NFKC", v).replace("²", "2").replace("³", "3")
    return u


def _norm_text(s: str) -> str:
    # drop whitespace and control chars (PDF extraction leaves NULs where symbols were)
    return re.sub(r"[\s\x00-\x1f\x7f]+", "", unicodedata.normalize("NFKC", s or ""))


def _numbers(s: str) -> list[float]:
    # keep whitespace: table rows like "2858.04 15320.35" must stay two numbers
    text = unicodedata.normalize("NFKC", s or "").replace(",", "")
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]


def scope_relation(region: str, scope: str | None) -> str:
    """same | coarser | foreign | unknown"""
    if not scope:
        return "unknown"
    if region in scope:
        return "same"
    if any(p in scope for p in REGION_PARENTS.get(region, [])):
        return "coarser"
    return "foreign"


def grade(ev, spec: dict, region: str) -> tuple[str | None, str, list[str]]:
    """Return (grade, target_state, notes) from channel thresholds (§5.1, §5.3)."""
    notes: list[str] = []
    x = ev.extra or {}
    if ev.channel == "lookup":
        # §5.3: 法定源 → A；否则两源独立且差异 ≤10% → B；两源冲突或单一非法定源 → C
        second = x.get("second_value")
        if second is not None and ev.value:
            diff = abs(second - ev.value) / abs(ev.value)
            if diff > 0.10:
                return "C", "S3", [f"两源差异 {diff:.1%} >10%"]
        if STATUTORY.search(ev.source or ""):
            g = "A"
        elif second is not None:
            g = "B"
        else:
            return "C", "S3", ["单一非法定来源"]
        # 价格与方法常数由市级定价部门 / 标准统一给出，市级即法定尺度，不降级（待与业务确认）
        if scope_relation(region, ev.scope) == "coarser" and spec.get("category") not in CITY_LEVEL_OK:
            g = DOWNGRADE[g]
            notes.append(f"上级尺度来源（{ev.scope}）降一级 E-04")
        return g, ("S2" if g in "AB" else "S3"), notes
    if ev.channel == "inversion":
        limit = 0.30 if spec.get("category") in ("vegetation", "area", "hydromet") else 0.40
        ok = (x.get("n_samples", 0) >= 15 and x.get("similarity", 0) >= 0.80
              and x.get("cv_error", 9) <= limit)
        if not ok:
            return None, "S6", [f"反演不达标：n={x.get('n_samples')} sim={x.get('similarity')} "
                                f"cv={x.get('cv_error')} 门槛 n≥15 sim≥0.80 cv≤{limit:.0%}"]
        return "B", "S5", notes
    if ev.channel == "estimation":
        refs = x.get("refs") or []
        if (len(refs) >= 3 or x.get("analog_region")) and ev.value_low is not None and ev.value_high is not None:
            return "D", "S7", notes
        return None, "S8", ["评估需类比区或 ≥3 篇文献，且须给区间"]
    return None, "S3", [f"未知通道 {ev.channel}"]


def validate(ev, spec: dict, kb, region: str, year: int, store, replacing: bool = False) -> dict:
    """Run V-01～V-06; all rules run even after a failure (§4.6 step 2)."""
    res, fails = [], []

    def rule(rid, ok, code=None, msg=""):
        res.append({"rule": rid, "pass": ok, "code": None if ok else code, "detail": msg})
        if not ok:
            fails.append({"rule": rid, "code": code, "detail": msg})

    cat = kb.meta["categories"][spec["category"]]
    t = re.search(r"\[(.+)\]$", ev.param_key)
    t = t.group(1) if t else None
    # V-01 口径
    msgs = []
    if spec.get("category") == "area" and ev.value is not None and ev.value < 0:
        msgs.append("面积不能为负数")
    if spec.get("index") and not t:
        msgs.append("须按下标（生态类型、污染物等）分列")
    if ev.channel == "inversion" and not cat["invertible"]:
        msgs.append("该类别不可反演（ENOT_INVERTIBLE）")
    if ev.channel not in cat["channels"]:
        msgs.append(f"通道 {ev.channel} 不在允许通道 {cat['channels']}")
    rule("V-01", not msgs, "E-02", "；".join(msgs))
    # V-02 量纲
    rule("V-02", norm_unit(ev.unit) == norm_unit(spec["unit"]), "E-05",
         f"单位 {ev.unit} ≠ 公式要求 {spec['unit']}")
    # V-03 时空
    msgs = []
    if ev.data_year is None or abs(ev.data_year - year) > 3:
        msgs.append(f"数据年份 {ev.data_year} 超出核算年 {year}±3（EOUT_OF_PERIOD）")
    rel = scope_relation(region, ev.scope)
    if rel in ("foreign", "unknown"):
        msgs.append(f"空间范围 {ev.scope!r} 与 {region} 不匹配（E_REGION_MISMATCH）")
    rule("V-03", not msgs, "E-03" if ev.data_year is None or abs(ev.data_year - year) > 3 else "E-04",
         "；".join(msgs))
    # V-04 来源
    msgs = []
    if not ev.source:
        msgs.append("缺来源")
    if ev.channel == "lookup":
        snap = Path(ev.snapshot) if ev.snapshot else None
        context = re.findall(r"[\u4e00-\u9fffA-Za-z]", unicodedata.normalize("NFKC", ev.snippet or ""))
        if not ev.snippet:
            msgs.append("缺原文片段")
        elif len(context) < MIN_SNIPPET_CONTEXT:
            msgs.append(f"原文片段须包含指标名称等上下文（至少 {MIN_SNIPPET_CONTEXT} 个文字），不能只有数字")
        elif not (snap and snap.is_file()):
            msgs.append("快照不存在")
        elif _norm_text(ev.snippet) not in _norm_text(snap.read_text(errors="ignore")):
            msgs.append("原文片段无法在快照中定位")
    if ev.channel == "inversion":
        for k in ("n_samples", "similarity", "cv_error", "model"):
            if k not in (ev.extra or {}):
                msgs.append(f"反演证据缺 {k}")
    rule("V-04", not msgs, "E-01", "；".join(msgs))
    # V-05 复算：查证值须能从原文片段独立读出（偏差 ≤5%）
    ok, msg = True, ""
    if ev.channel == "lookup" and ev.value is not None:
        nums = _numbers(ev.snippet or "")
        ok = any(abs(n - ev.value) <= 0.05 * abs(ev.value) for n in nums) if ev.value else 0.0 in nums
        msg = "" if ok else f"原文片段中找不到与 {ev.value} 偏差 ≤5% 的数值"
    if ev.channel == "inversion":
        rc = (ev.extra or {}).get("recompute")
        if rc is not None and ev.value:
            ok = abs(rc - ev.value) <= 0.05 * abs(ev.value)
            msg = "" if ok else f"独立复算 {rc} 与记录值 {ev.value} 偏差 >5%"
    rule("V-05", ok, "E-06" if ev.channel == "inversion" else "E-02", msg)
    # V-06 一致：区间包含值；同参数已有锁定值时须一致
    msgs = []
    if ev.value is not None and ev.value_low is not None and ev.value_high is not None:
        if not (ev.value_low <= ev.value <= ev.value_high):
            msgs.append("值不在区间内")
    prev = None if replacing else store.accepted_value(region, year, ev.param_key)
    if prev and prev["value"] is not None and ev.value is not None and \
            abs(prev["value"] - ev.value) > 1e-9 * max(1, abs(prev["value"])):
        msgs.append(f"同参数已有锁定值 {prev['value']}（证据 #{prev['id']}）")
    rule("V-06", not msgs, "E-07", "；".join(msgs))
    return {"rule_version": RULE_VERSION, "results": res, "failures": fails,
            "check_state": "V1" if not fails else "V2"}
