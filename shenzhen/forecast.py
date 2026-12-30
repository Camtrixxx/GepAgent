"""2025 → 2026 matched-period nowcast → conditional 2027 scenarios for Shenzhen."""

import csv
import io
import re
from decimal import Decimal as D
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import weather
from .accounting import PRICE_URL, allocate, fmt, grid
from .reports import FARM, GROUPS, REFERENCE_SHA, TOTAL, WATER

CLIMATE, TOUR = "调节气候", "旅游休闲服务"
RETENTION = "涵养水源"
UNITS = {
    FARM: "亿元",
    WATER: "万立方米",
    CLIMATE: "亿千瓦时",
    TOUR: "亿元",
    RETENTION: "亿立方米",
}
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
NOTICE = "研究情景，非官方预测。GB/T 46869—2025 用于水资源、调节气候与涵养水源的计价。延续率、代理响应和上下浮动是可调假设，情景范围不是统计置信区间。"
METHOD = "实测优先。2026 年估计量 = 2025 年量 + 同期增量，缺月按上一年同期持平。代理增速 = 可比期同比 × 响应系数，气象另乘月数 / 12。2027 年量 = 2026 年估计量 × max(0, 1 + 年增速 × 延续率 ± 情景浮动)。浮动只作用于有信号的分项。其余价值按基期总值扣除五项后固定。"


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    indicator: Literal["农林牧渔产品", "水资源", "调节气候", "旅游休闲服务", "涵养水源"]
    month: int = Field(ge=0, le=12, strict=True)  # 0 denotes a complete year
    start: int | None = Field(default=None, ge=1, le=12, strict=True)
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
    operation: D | None = Field(default=None, ge=0, le=1000, decimal_places=6)
    construction: D | None = Field(default=None, gt=0, le=100000, decimal_places=6)
    depreciation: D | None = Field(default=None, gt=0, le=100, decimal_places=6)
    tourism_history: bool = False
    satellite: bool = True
    climate: bool = True
    version: str = Field(default="", pattern=r"^(?:[a-f0-9]{64})?$")
    observations: list[Observation] = Field(default_factory=list, max_length=60)

    @model_validator(mode="after")
    def validate_period(self):
        if sum(
            v is not None
            for v in (self.operation, self.construction, self.depreciation)
        ) not in (0, 3):
            raise ValueError("水库运营成本、造价和折旧率请同时填写，或全部留空")
        seen = {}
        for item in self.observations:
            months = seen.setdefault(item.indicator, set())
            if item.start and item.start > item.month:
                raise ValueError(f"{item.indicator} 起始月不能晚于结束月")
            covered = set(period_months(item))
            if covered & months:
                raise ValueError(
                    f"{item.indicator} 记录月份重叠，请勿把累计数、单月数或全年数重复填报"
                )
            months.update(covered)
        return self


def period_months(item):
    return range(item.start or item.month or 1, (item.month or 12) + 1)


def period_label(item):
    if not item.month:
        return "全年"
    return (
        f"{item.start}–{item.month} 月"
        if item.start and item.start != item.month
        else f"{item.month} 月"
    )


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
            start = None
            if match := re.fullmatch(r"(\d{1,2})月?[-—–至](\d{1,2})月?", month):
                start, month = int(match[1]), match[2]
            if month != "全年" and month not in [str(m) for m in range(1, 13)]:
                raise ValueError(f"第 {i} 行请填月份、累计区间（如 1-6）或全年")
            rows.append(
                {
                    "indicator": name,
                    "start": start,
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


def _calculate(report, plan, root):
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
        if k in (WATER, CLIMATE, RETENTION)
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
    applied = 0
    for idx, (name, unit) in enumerate(UNITS.items()):
        old = quantities[name]
        all_obs = [o for o in plan.observations if o.indicator == name]
        obs = [o for o in all_obs if (o.month or 12) <= plan.cutoff]
        applied += len(obs)
        covered = sum(len(period_months(o)) for o in obs)
        if len(obs) < len(all_obs):
            warnings.append(
                f"{name} 截止月之后或全年记录已排除 {len(all_obs) - len(obs)} 条。"
            )
        previous = sum((o.previous for o in all_obs), D(0))
        if previous > old or (
            sum(len(period_months(o)) for o in all_obs) == 12 and previous != old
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
                if covered == 12
                else "、".join(
                    period_label(o) for o in sorted(obs, key=lambda o: o.month)
                )
            )
            kind = "观测"
            source = "、".join(dict.fromkeys(o.source for o in obs))
            detail = f"{period} · 同期 {a} → {b} {unit}，其余沿用 {old - a} {unit}"
        elif name == TOUR and plan.tourism_history:
            growth = D(rows[name]["growth"]) / 100
            kind = "历史"
            source = "2025 年报告 · 旅游休闲服务同比"
            detail = f"暂无本年同口径记录，假设 2026 年延续上年的 {rows[name]['growth']}% 增幅"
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
        elif name == RETENTION:
            if plan.operation is None:
                factor = values[name] / old
                formula = f"A.6 · 涵养水量（亿立方米）× {fmt(factor, 8)} 元/m³（按上年价值和水量反推综合成本，待核实）"
            else:
                factor = plan.operation + plan.construction * plan.depreciation / 100
                formula = f"A.6 · 涵养水量（亿立方米）×（年运营成本 {plan.operation} 元/m³ + 库容造价 {plan.construction} 元/m³ × 年折旧率 {plan.depreciation}%）"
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
                months=covered,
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
        for item, check in zip(items, check_directions(rows)):
            if item["kind"] == "玄女":
                warnings.append("2024 至 2025 年对照 · " + check + "。")
    signals = {
        k: sum(D(r["base"]) for r in items if r["kind"] in kinds)
        for k, kinds in [
            ("observed", ["观测"]),
            ("proxy", ["玄女", "气象"]),
            ("history", ["历史"]),
        ]
    }
    signals["fixed"] = base - sum(signals.values())
    coverage = {k: fmt(v / base * 100, 1) for k, v in signals.items()}
    return dict(
        coverage=coverage,
        applied=applied,
        excluded=len(plan.observations) - applied,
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


def money_change(value):
    if not value:
        return "持平"
    label = "增加" if value > 0 else "减少"
    v = abs(value)
    return (
        label
        + " "
        + (fmt(v, 2) + " 亿元" if v >= D("0.01") else fmt(v * 10000, 1) + " 万元")
    )


def historical_reference(report):
    history = report.get("history", [])
    if len(history) != 5:
        return None
    values = [D(h["value"]) for h in history]

    def compound(index):
        return (values[index] / values[0]) ** (D(1) / index) - 1

    trend = compound(4)
    # Same two-year horizon as 2025 -> 2027. No future leakage.
    checks = []
    for i in (1, 2):
        scenario = values[i] * (1 + compound(i)) ** 2
        checks.append(
            {
                "through": history[i]["year"],
                "year": history[i + 2]["year"],
                "estimated": fmt(scenario, 2),
                "actual": history[i + 2]["value"],
                "difference": fmt(scenario - values[i + 2], 2),
            }
        )
    return {
        "series": history,
        "annual": fmt(trend * 100, 2),
        "target": fmt(values[-1] * (1 + trend) ** 2, 2),
        "checks": checks,
    }


def project(report, plan, root):
    result = _calculate(report, plan, root)
    result["trend"] = historical_reference(report)
    items = result["items"]
    delta = D(result["central"]) - D(result["now"])
    result["movement"] = money_change(delta)
    for r in items:
        r["movement"] = money_change(D(r["central"]) - D(r["now"]))
    lead = max(items, key=lambda r: abs(D(r["central"]) - D(r["now"])))
    result["driver"] = (
        f"{lead['name']}变化最大，较 2026 年估计值{lead['movement']}。"
        if lead["movement"] != "持平"
        else "各分项均沿用 2026 年估计值。"
    )
    # Re-run the SAME calculation changing one assumption at a time.
    comparisons = []

    def contrast(title, patch):
        alt = _calculate(report, plan.model_copy(update=patch), root)
        gap = D(alt["central"]) - D(result["central"])
        comparisons.append(
            {
                "label": title,
                "patch": patch,
                "value": alt["central"],
                "delta": fmt(gap),
                "movement": money_change(gap),
            }
        )

    if (
        plan.cutoff == 12
        and any(r["kind"] != "观测" for r in items[:2])
        and grid("forecast_grid.json")
    ):
        contrast(
            "不采用卫星影像" if plan.satellite else "纳入卫星影像",
            {"satellite": not plan.satellite},
        )
    if next(r for r in items if r["name"] == TOUR)["kind"] != "观测":
        contrast(
            "旅游价值维持上年水平" if plan.tourism_history else "旅游延续上年增幅",
            {"tourism_history": not plan.tourism_history},
        )
    if plan.climate and items[2]["kind"] == "气象":
        contrast("不采用气象资料", {"climate": False})
    if plan.cutoff > 6:
        contrast("只看上半年资料", {"cutoff": 6})
    if plan.persistence:
        contrast("次年增速为零", {"persistence": D(0)})
    else:
        contrast("次年延续一半增速", {"persistence": D(50)})
    comparisons.sort(key=lambda entry: abs(D(entry["delta"])), reverse=True)
    result["comparisons"] = comparisons
    missing = sorted(
        (r for r in items if r["months"] < plan.cutoff),
        key=lambda r: D(r["base"]),
        reverse=True,
    )
    result["missing"] = [r["name"] for r in missing]
    result["priority"] = (
        "优先补充"
        + missing[0]["name"]
        + "的 2026 年"
        + ("剩余月份" if missing[0]["months"] else "")
        + {
            "水资源": "本地供水量",
            "调节气候": "节能量",
            RETENTION: "涵养水量",
            "旅游休闲服务": "价值",
            "农林牧渔产品": "价值",
        }[missing[0]["name"]]
        + f"（{missing[0]['unit']}）。"
        if missing
        else "截至所选月份，五项数据均已录入，请核对来源和范围。"
    )
    if result["excluded"]:
        result["priority"] = (
            f"有 {result['excluded']} 条记录超出截止月，未参与本次计算。"
            + result["priority"]
        )
    result["status"] = (
        f"已采用 {result['applied']} 条填报记录"
        if result["applied"]
        else "尚无可用的业务填报数据"
    )
    if any("方向相反" in m for m in result["warnings"]):
        result["risk"] = (
            "上年卫星面积与报告价值的变化方向相反，建议对照不采用影像的结果。"
        )
    else:
        result["risk"] = ""
    return result


def briefing(f):
    return (
        f"根据截至 2026 年 {f['plan']['cutoff']} 月可用的资料，预计 2027 年深圳市 GEP 为 {fmt(D(f['central']), 2)} 亿元，比 2026 年估计值{f['movement']}。"
        f"保守和积极情景分别为 {fmt(D(f['low']), 2)} 和 {fmt(D(f['high']), 2)} 亿元。{f['driver']}\n"
        f"{f['status']}。{f['risk']}{f['priority']}不含深汕特别合作区，仅供研究，不能作为正式核算结果。"
    )


def explain(f, topic):
    if topic == "drivers":
        return "\n".join(
            [f"2027 年比 2026 年估计值{f['movement']}。{f['driver']}"]
            + [
                f"{r['name']}（{r['kind']}）{r['movement']}。{r['detail']}"
                for r in f["items"]
            ]
            + [
                f"其余分项合计 {fmt(D(f['fixed']), 2)} 亿元，沿用 2025 年报告。",
                f["risk"],
            ]
        ).strip()
    if topic == "gaps":
        return "\n".join(
            [f["status"] + "。" + f["priority"]]
            + [
                f"{r['name']}（{r['unit']}）已覆盖 {r['months']} 个月。"
                + ("缺月沿用上年同期。" if 0 < r["months"] < 12 else r["detail"])
                for r in f["items"]
            ]
            + [
                "同一时段只填一次。可以按月、累计或全年填报，填报值优先于影像和气象估算。"
            ]
        )
    if topic == "alternatives":
        return "\n".join(
            [
                f"当前基准为 {fmt(D(f['central']), 2)} 亿元。以下按影响金额从大到小排列，每次只改变一个条件，差额不能相加。"
            ]
            + [
                f"{a['label']}时为 {fmt(D(a['value']), 2)} 亿元，较本次{a['movement']}。"
                for a in f["comparisons"]
            ]
        )
    if topic == "history":
        t = f["trend"]
        if not t:
            return "缺少可比历史总值，未进行趋势外推。"
        return (
            "、".join(f"{h['year']} 年 {h['value']}" for h in t["series"])
            + f" 亿元（送审稿{t['series'][0]['source']}）。\n"
            f"按首末年算出的年均复合增幅为 {t['annual']}%。单独延续两年得到 {t['target']} 亿元，分项预测为 {f['central']} 亿元。两者不相加。\n"
            + "\n".join(
                f"仅用截至 {c['through']} 年的数据推算 {c['year']} 年，偏差 {c['difference']} 亿元。"
                for c in t["checks"]
            )
            + "仅有两次历史对照，无法据此判断本次预测精度。"
        )
    if topic == "valuation":
        return "\n".join(
            ["GB/T 46869—2025 用于分项计价，次年变化另按情景假设估计。"]
            + [
                f"{r['name']} · {r['formula']}。2027 年 {r['quantities']['central']} {r['unit']}，计 {r['central']} 亿元。"
                for r in f["items"]
            ]
            + [METHOD]
        )
    return briefing(f)


def distribution(report, f):
    if not f["satellite"]:
        raise ValueError("2027 年分布需启用玄女并将截止月设为 12 月")
    meta, areas, cells = grid("forecast_grid.json")
    amounts = {r["name"]: D(r["central"]) for r in f["items"]}
    products = [amounts[FARM], amounts[WATER]]
    values = {r["name"]: D(r["value"]) for r in report["rows"] if r["value"]}
    services = {
        group: fmt(values[group] + sum(amounts[k] - values[k] for k in parts), 2)
        for group, parts in [(GROUPS[1], (CLIMATE, RETENTION)), (GROUPS[2], (TOUR,))]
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
        f"按 2025 年分项价值计算，使用填报数据的分项占 {c['observed']}%，影像或气象估计占 {c['proxy']}%，参考历史增幅占 {c['history']}%，其余占 {c['fixed']}%。"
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
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2)
    section.top_margin = section.bottom_margin = Cm(2)
    section.footer.paragraphs[
        0
    ].text = "深圳市生态产品总值　·　内部情景测算，供工作参考"
    for style, size in [("Title", 21), ("Heading 1", 14)]:
        doc.styles[style].font.color.rgb = RGBColor.from_string("10584E")
        doc.styles[style].font.size = Pt(size)
        doc.styles[style].paragraph_format.space_before = Pt(9)
        doc.styles[style].paragraph_format.space_after = Pt(5)
    doc.add_heading("深圳市 2027 年 GEP 情景预测", 0)

    doc.styles["Normal"].font.name = "Microsoft YaHei"
    doc.styles["Normal"].element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    doc.styles["Normal"].font.size = Pt(10.5)
    doc.add_paragraph(briefing(f))
    doc.add_heading("分项对照（亿元）", 1)

    def table(rows):
        t = doc.add_table(rows=0, cols=len(rows[0]))
        t.style = "Table Grid"
        for index, values in enumerate(rows):
            row = t.add_row()
            tr = row._tr.get_or_add_trPr()
            tr.append(OxmlElement("w:cantSplit"))
            if index == 0:
                tr.append(OxmlElement("w:tblHeader"))
            for c, v in zip(row.cells, values):
                p = c.paragraphs[0]
                p.paragraph_format.space_before = Pt(2)
                p.paragraph_format.space_after = Pt(2)
                run = p.add_run(str(v))
                run.font.size = Pt(9.5)
                if index == 0 or values[0] == "总值":
                    shade = OxmlElement("w:shd")
                    shade.set(qn("w:fill"), "E4F3EE")
                    c._tc.get_or_add_tcPr().append(shade)
                    run.bold = True

    fields = ["base", "now", "low", "central", "high"]
    table(
        [
            ["指标", "2025 报告", "2026 估计", "2027 保守", "2027 基准", "2027 积极"],
            *[[i["name"], *[i[k] for k in fields]] for i in f["items"]],
            ["其他", *[f["fixed"]] * 5],
            ["总值", *[f[k] for k in fields]],
        ]
    )
    doc.add_heading("不同条件对预测结果的影响", 1)
    table(
        [
            ["对照方案", "2027 年（亿元）", "与当前方案相比"],
            *[[a["label"], a["value"], a["movement"]] for a in f["comparisons"]],
        ]
    )
    doc.add_paragraph("各方案仅调整一项条件，差额不能相加。")
    doc.add_page_break()
    doc.add_heading("附录 · 数据来源及计算说明", 1)
    if f["trend"]:
        doc.add_heading("历史参照", 1)
        doc.add_paragraph(explain(f, "history"))
    doc.add_heading("分项依据", 1)
    p = f["plan"]
    doc.add_paragraph(NOTICE)
    doc.add_paragraph(
        f"2026 年变化延续 {p['persistence']}%，上下浮动 {p['spread']} 个百分点，采用面积或气象变化的 {p['response']}%。"
    )

    doc.add_paragraph(METHOD)
    for r in f["items"]:
        doc.add_paragraph(
            f"{r['name']} · {r['reference']} · {r['source']}\n{r['detail']}\n{r['formula']}\n2025 原量 {r['quantity']}，2026 年变化 {r['growth']}%，2027 基准量 {r['quantities']['central']} {r['unit']}"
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
                        period_label(Observation(**o)),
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
        doc.add_paragraph(f"Open-Meteo / ERA5 · {m['point']} · {m['url']}")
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
            f"玄女 5 m · {' / '.join(s['dates'])} · 共同有效像元 {s['valid']} / {s['footprint']}"
        )
    doc.add_paragraph("默认原水单价参考（1.06 元/m³） " + PRICE_URL)
    doc.add_paragraph("历史数据取自深圳市 2025 年度生态产品总值核算报告（送审稿）。")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
