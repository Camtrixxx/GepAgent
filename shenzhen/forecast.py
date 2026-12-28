"""2025 → 2026 matched-period nowcast → conditional 2027 scenarios for Shenzhen."""

import csv
import io
from decimal import Decimal as D
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import weather
from .accounting import PRICE_URL, allocate, fmt, grid
from .reports import FARM, GROUPS, REFERENCE_SHA, TOTAL, WATER

CLIMATE, TOUR = "调节气候", "旅游休闲服务"
UNITS = {FARM: "亿元", WATER: "万立方米", CLIMATE: "亿千瓦时", TOUR: "亿元"}
SCOPE = "深圳市（不含深汕特别合作区）"
HEADERS = [
    "地区范围",
    "年度",
    "指标",
    "月份或全年",
    "2025同期",
    "2026观测",
    "单位",
    "来源",
]
NOTICE = "研究情景，非官方预测。GB/T 46869—2025 仅用于水资源与气候调节计价。延续率、代理响应和上下浮动是可调假设，情景范围不是统计置信区间。"
METHOD = "实测优先。2026 年估计量 = 2025 年量 + 同期增量，缺月按上一年同期持平。代理增速 = 可比期同比 × 响应系数，气象另乘月数 / 12。2027 年量 = 2026 年估计量 × max(0, 1 + 年增速 × 延续率 ± 情景浮动)。浮动只作用于有信号的分项。其余价值按基期总值扣除四项后固定。"


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    indicator: Literal["农林牧渔产品", "水资源", "调节气候", "旅游休闲服务"]
    month: int = Field(ge=0, le=12, strict=True)  # 0 denotes a complete year
    previous: D = Field(ge=0, le=1_000_000, decimal_places=6)
    current: D = Field(ge=0, le=1_000_000, decimal_places=6)
    source: str = Field(min_length=1, max_length=140, pattern=r"^[^\x00-\x1f]+$")


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cutoff: int = Field(default=12, ge=1, le=12)
    persistence: D = Field(default=D(50), ge=0, le=100, decimal_places=2)
    spread: D = Field(default=D(2), ge=0, le=30, decimal_places=2)
    response: D = Field(default=D(25), ge=0, le=100, decimal_places=2)
    price: D = Field(default=D("1.06"), gt=0, le=100, decimal_places=4)
    electricity: D | None = Field(default=None, gt=0, le=10, decimal_places=6)
    satellite: bool = True
    climate: bool = True
    version: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")
    observations: list[Observation] = Field(default_factory=list, max_length=48)

    @model_validator(mode="after")
    def validate_period(self):
        seen = {}
        for item in self.observations:
            months = seen.setdefault(item.indicator, set())
            if item.month in months or 0 in months or (months and not item.month):
                raise ValueError(f"{item.indicator} 月份重复或月度与全年混用")
            months.add(item.month)
        return self


def template():
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(HEADERS)
    for name, unit in UNITS.items():
        writer.writerow([SCOPE, 2026, name, "全年", "", "", unit, ""])
    return buf.getvalue().encode("utf-8-sig")


def parse_observations(raw):
    if len(raw) > 65536:
        raise ValueError("观测 CSV 最大 64 KB")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        if next(reader, None) != HEADERS:
            raise ValueError("请使用年度预测页的 CSV 模板")
        rows = []
        for i, line in enumerate(reader, 2):
            if len(line) != 8:
                raise ValueError(f"第 {i} 行需要 8 列")
            scope, year, name, month, a, b, unit, source = map(str.strip, line)
            if scope != SCOPE or year != "2026" or UNITS.get(name) != unit:
                raise ValueError(f"第 {i} 行范围、年份、指标或单位不符")
            if not (a or b or source):
                continue
            if month != "全年" and month not in [str(m) for m in range(1, 13)]:
                raise ValueError(f"第 {i} 行月份应为 1 至 12 或全年")
            rows.append(
                {
                    "indicator": name,
                    "month": 0 if month == "全年" else int(month),
                    "previous": a,
                    "current": b,
                    "source": source,
                }
            )
        if not rows:
            raise ValueError("请至少填写一组同期数值和来源")
        return Plan(observations=rows).observations
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("请使用 UTF-8 编码 CSV") from exc


def check_directions(rows):
    """Historical proxy diagnostic only. No 2025 value enters a fitted model."""
    historical = grid()
    if not historical:
        return []
    _, areas, _ = historical
    checks = []
    for i, name in enumerate((FARM, WATER)):
        before, after = areas[i * 2 : i * 2 + 2]
        observed = D(rows[name]["growth"])
        proxy = (after / before - 1) * 100
        checks.append(
            f"{name}面积代理同比 {fmt(proxy, 2)}%，报告价值同比 {observed}%"
            + ("，方向相反" if proxy * observed < 0 else "")
        )
    return checks


def project(report, plan, root):
    if (
        report["sha256"] != REFERENCE_SHA
        or report["year"] != 2025
        or report["region"] != "深圳市"
    ):
        raise ValueError("当前预测仅适用于深圳市 2025 年参考报告，请切换报告")
    rows = {r["name"]: r for r in report["rows"]}
    values = {k: D(rows[k]["value"]) for k in UNITS}
    base = D(rows[TOTAL]["value"])
    fixed = base - sum(values.values())
    quantities = {
        k: D(rows[k]["physical"].removesuffix(UNITS[k]))
        if k in (WATER, CLIMATE)
        else values[k]
        for k in UNITS
    }
    power = plan.electricity or values[CLIMATE] / quantities[CLIMATE]
    sat = grid("forecast_grid.json") if plan.satellite and plan.cutoff == 12 else None
    met = weather.read(root, plan.version) if plan.climate else None
    if met:
        met["monthly"] = {
            k: v
            for k, v in met["monthly"].items()
            if int(k[-2:]) <= min(plan.cutoff, 11)
        }
    warnings = []
    if not sat and plan.satellite:
        warnings.append(
            "12 月前不使用年末影像。"
            if plan.cutoff < 12
            else "缺少 2026 影像，未纳入玄女信号。"
        )
    if sat:
        warnings.append(
            "玄女使用两期 12 月单景。耕地植被和内陆水面均为代理，不能直接代表年产值或供水量。"
        )
    if met:
        warnings.append(
            "ERA5 单格点参考蒸散量只作气象代理，不能代表全市实际蒸散量。仅收录至 2026 年 11 月。"
        )
    items = []
    cases = ["low", "central", "high"]
    totals = {key: fixed for key in ["now", *cases]}
    for idx, (name, unit) in enumerate(UNITS.items()):
        old = quantities[name]
        all_obs = [o for o in plan.observations if o.indicator == name]
        obs = [o for o in all_obs if (o.month or 12) <= plan.cutoff]
        if len(obs) < len(all_obs):
            warnings.append(
                f"{name} 截止月之后或全年记录已排除 {len(all_obs) - len(obs)} 条。"
            )
        previous = sum((o.previous for o in all_obs), D(0))
        if previous > old or (
            all_obs and (len(all_obs) == 12 or not all_obs[0].month) and previous != old
        ):
            raise ValueError(
                f"{name} 同期合计不得超过报告全年 {old} {unit}，全年或完整 12 个月须与之相等"
            )
        growth = D(0)
        kind, source, detail = "持平", "2025 报告", "暂无可用变化信号"
        if obs:
            a = sum(o.previous for o in obs)
            b = sum(o.current for o in obs)
            growth = (b - a) / old
            period = (
                "全年"
                if not obs[0].month or len(obs) == 12
                else "、".join(str(o.month) for o in sorted(obs, key=lambda o: o.month))
                + " 月"
            )
            kind = "观测"
            source = "、".join(dict.fromkeys(o.source for o in obs))
            detail = f"{period} · 同期 {a} → {b} {unit}，其余沿用 {old - a} {unit}"
        elif sat and name in (FARM, WATER):
            meta, areas, _ = sat
            a, b = areas[2 * idx : 2 * idx + 2]
            coverage = D(str(meta["coverage"][idx]))
            if a and coverage >= D(".5"):
                growth = (b / a - 1) * plan.response / 100
                kind = "玄女"
                source = "玄女 5 m · Sentinel-2 / WorldCover"
                detail = f"{'耕地植被' if idx == 0 else '内陆水面'} {a} → {b} km²，可比覆盖 {fmt(coverage * 100, 2)}%"
            else:
                warnings.append(f"{name} 可比覆盖不足 50% 或基数为零，停用影像代理。")
        elif met and name == CLIMATE:
            n = min(plan.cutoff, 11)
            a, b = [
                sum(D(met["monthly"][f"{year}-{m:02}"]) for m in range(1, n + 1))
                for year in (2025, 2026)
            ]
            growth = (b / a - 1) * plan.response / 100 * n / 12
            kind = "气象"
            source = "Open-Meteo · ERA5 / FAO ET₀"
            detail = f"1–{n} 月 {a} → {b} mm，月数权重 {n}/12"
        factor = D(1)
        formula = "同口径价值量延续（亿元）"
        if name == WATER:
            factor = plan.price / 10000
            formula = f"A.3 · 本地供水量（万立方米）× {plan.price} 元/m³ ÷ 10000"
        elif name == CLIMATE:
            factor = power
            formula = f"A.67 · 节能量（亿千瓦时）× {fmt(power, 8)} 元/kWh" + (
                "（自定）"
                if plan.electricity
                else "（按基期价值 / 能量反推，并非核定电价）"
            )
        now = old * (1 + growth)
        projected = {"now": now}
        for case, step in zip(cases, (-1, 0, 1)):
            shock = step * plan.spread if kind != "持平" else 0
            projected[case] = now * max(
                0, 1 + (growth * plan.persistence + shock) / 100
            )
        amounts = {key: q * factor for key, q in projected.items()}
        for key, v in amounts.items():
            totals[key] += v
        items.append(
            dict(
                name=name,
                kind=kind,
                source=source,
                detail=detail,
                formula=formula,
                reference=rows[name]["source"],
                base=str(values[name]),
                unit=unit,
                quantity=str(old),
                growth=fmt(growth * 100),
                quantities={k: fmt(v, 6) for k, v in projected.items()},
                **{k: fmt(v) for k, v in amounts.items()},
            )
        )
    if not any(r["kind"] != "持平" for r in items):
        warnings.append("没有可用变化信号，仅展示基期量按所选价格重估。")
    if any(item["kind"] == "玄女" for item in items):
        for check in check_directions(rows):
            warnings.append("2024 至 2025 年对照 · " + check + "。")
    signals = {
        k: sum(D(r["base"]) for r in items if r["kind"] in kinds)
        for k, kinds in [("observed", ["观测"]), ("proxy", ["玄女", "气象"])]
    }
    signals["fixed"] = base - sum(signals.values())
    coverage = {k: fmt(v / base * 100, 1) for k, v in signals.items()}
    return dict(
        coverage=coverage,
        plan=plan.model_dump(mode="json"),
        scope=SCOPE,
        base=str(base),
        fixed=fmt(fixed),
        items=items,
        **{k: fmt(v) for k, v in totals.items()},
        change=fmt((totals["central"] / totals["now"] - 1) * 100, 2),
        satellite=sat[0] if sat else None,
        weather=met,
        warnings=warnings,
        notice=NOTICE,
        method=METHOD,
        price_url=PRICE_URL,
        report_hash=report["sha256"],
    )


def distribution(report, f):
    if not f["satellite"]:
        raise ValueError("2027 年分布需启用玄女并将截止月设为 12 月")
    meta, areas, cells = grid("forecast_grid.json")
    amounts = {r["name"]: D(r["central"]) for r in f["items"]}
    products = [amounts[FARM], amounts[WATER]]
    values = {r["name"]: D(r["value"]) for r in report["rows"] if r["value"]}
    services = {
        name: fmt(values[name] - values[part] + amounts[part], 2)
        for name, part in zip(GROUPS[1:], (CLIMATE, TOUR))
    }
    return {
        "mode": "基准情景 · 按 2026 年末空间权重分配",
        "metrics": meta,
        "points": allocate(products, meta, areas, cells),
        "available": True,
        "rows": [{"value": fmt(v)} for v in [*products, sum(products)]],
        "services": services,
    }


def narrative(f):
    p = f["plan"]
    lines = [
        f"{SCOPE} · 截至 2026 年 {p['cutoff']} 月",
        f"2027 年基准情景 {f['central']} 亿元，相对 2026 年估计值 {f['now']} 亿元变化 {f['change']}%。",
        f"保守 {f['low']} 亿元，积极 {f['high']} 亿元。2025 报告 {f['base']} 亿元。",
        f"延续率 {p['persistence']}%，情景浮动 ±{p['spread']} 个百分点，代理响应 {p['response']}%，水价 {p['price']} 元/m³。",
    ]
    c = f["coverage"]
    lines.append(
        f"按 2025 年价值权重，观测驱动 {c['observed']}%，代理驱动 {c['proxy']}%，无变化信号 {c['fixed']}%。"
    )
    for r in f["items"]:
        lines.append(f"{r['name']} · {r['kind']} · {r['central']} 亿元。{r['detail']}")
    lines.append(f"其他分项固定 {f['fixed']} 亿元。")
    if any("方向相反" in w for w in f["warnings"]):
        lines.append(
            "历史对照中面积与报告价值变化方向有出入，建议补入同口径观测后复核。"
        )
    return "\n".join(lines + [NOTICE])


def export_word(f):
    from docx import Document

    doc = Document()
    doc.add_heading("深圳市 2027 年 GEP 情景预测", 0)
    doc.add_paragraph(narrative(f))
    doc.add_heading("分项对照（亿元）", 1)

    def table(rows):
        t = doc.add_table(rows=0, cols=len(rows[0]))
        t.style = "Table Grid"
        for values in rows:
            for c, v in zip(t.add_row().cells, values):
                c.text = str(v)

    fields = ["base", "now", "low", "central", "high"]
    table(
        [
            ["指标", "2025", "2026", "保守", "基准", "积极"],
            *[[i["name"], *[i[k] for k in fields]] for i in f["items"]],
            ["其他", *[f["fixed"]] * 5],
            ["总值", *[f[k] for k in fields]],
        ]
    )
    doc.add_heading("方法与依据", 1)
    doc.add_paragraph(METHOD)
    for r in f["items"]:
        doc.add_paragraph(
            f"{r['name']} · {r['reference']} · {r['source']}\n{r['formula']}\n2025 原量 {r['quantity']}，2026 年变化 {r['growth']}%，2027 基准量 {r['quantities']['central']} {r['unit']}"
        )
    for note in f["warnings"]:
        doc.add_paragraph(note)
    if obs := f["plan"]["observations"]:
        doc.add_heading("输入观测（超过截止月的记录不参与）", 1)
        table(
            [
                ["指标", "月份", "2025", "2026", "单位", "来源"],
                *[
                    [
                        o["indicator"],
                        o["month"] or "全年",
                        o["previous"],
                        o["current"],
                        UNITS[o["indicator"]],
                        o["source"],
                    ]
                    for o in obs
                ],
            ]
        )
    if m := f["weather"]:
        doc.add_heading("气象快照 · 参考蒸散量（mm）", 1)
        doc.add_paragraph(
            f"Open-Meteo / ERA5 · {m['point']} · {m['url']}\nSHA-256 {m['sha256']}"
        )
        table(
            [
                ["月", "2025", "2026"],
                *[
                    [i, m["monthly"][f"2025-{i:02}"], m["monthly"][f"2026-{i:02}"]]
                    for i in range(1, min(11, f["plan"]["cutoff"]) + 1)
                ],
            ]
        )
    if s := f["satellite"]:
        doc.add_paragraph(
            f"玄女 5 m · {' / '.join(s['dates'])} · 共同有效像元 {s['valid']} / {s['footprint']}\n模型 SHA-256 {s['model_sha256']}\n网格 SHA-256 {s['sha256']}"
        )
    doc.add_paragraph("默认原水单价参考（1.06 元/m³） " + PRICE_URL)
    doc.add_paragraph("深圳市 2025 年送审稿 SHA-256 " + f["report_hash"])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
