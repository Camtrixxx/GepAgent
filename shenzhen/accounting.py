"""Decimal accounting, with distinct scenario and quantity × price paths."""

import csv
import hashlib
import io
import json
import re
from decimal import ROUND_HALF_UP, localcontext
from decimal import Decimal as D
from functools import lru_cache
from pathlib import Path

from .reports import FARM, GROUPS, REFERENCE_SHA, TOTAL, WATER

PRICE_URL = "https://swj.sz.gov.cn/zwfw/bmxx/gs/ysf/content/post_12140288.html"
COLUMNS = [
    "地区",
    "年度",
    "范围",
    "产品",
    "单元",
    "经度",
    "纬度",
    "数量",
    "单位",
    "单价元",
    "来源",
]
LIMIT = "两期单景的地表变化仅用于情景分析。耕地植被不能代表全部农林牧渔产量，水面也不等于本地供水量。基期由报告同比反推，不能作为独立核算或审定值。"


def fmt(value, n=4):
    with localcontext() as ctx:
        ctx.prec = max(28, value.adjusted() + n + 3)
        return format(value.quantize(D(1).scaleb(-n), rounding=ROUND_HALF_UP), "f")


def difference(name, value, baseline):
    gap = value - baseline
    return {
        "name": name,
        "value": fmt(value),
        "baseline": str(baseline),
        "delta": fmt(gap),
        "percent": fmt(gap / abs(baseline) * 100, 2) if baseline else None,
    }


@lru_cache
def grid(filename="grid.json"):
    path = Path(__file__).with_name(filename)
    if not path.is_file():
        return None
    payload = path.read_bytes()
    obj = json.loads(payload)
    cells = obj.pop("cells")
    areas = [
        D(sum(col)) * obj["pixel_m"] ** 2 / 1_000_000 for col in list(zip(*cells))[2:]
    ]
    return dict(**obj, sha256=hashlib.sha256(payload).hexdigest()), areas, cells


def parse_csv(raw, report):
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        if reader.fieldnames != COLUMNS:
            raise ValueError("表头不一致，请使用本页模板")
        seen = set()
        records = []
        for n, line in enumerate(reader, 2):
            if n > 20001:
                raise ValueError("最多导入 20000 条量价记录")
            if None in line or any(
                not v or not v.strip() or len(v) > 160 for v in line.values()
            ):
                raise ValueError(f"第 {n} 行有空列、超长列或列数不符")
            region, year, scope, product, cell, x, y, q, unit, price, source = [
                line[k].strip() for k in COLUMNS
            ]
            if (
                region != report["region"]
                or year != str(report["year"])
                or scope != scope_for(report)
            ):
                raise ValueError(f"第 {n} 行与报告地区、年度或范围不符")
            if product not in (FARM, WATER) or (product, cell) in seen:
                raise ValueError(f"第 {n} 行产品名称错误或同一分项单元重复")
            seen.add((product, cell))
            if not all(
                re.fullmatch(r"-?\d{1,12}(?:\.\d{1,8})?", s) for s in (x, y, q, price)
            ):
                raise ValueError(f"第 {n} 行数值格式错误")
            if (
                abs(D(x)) > 180
                or abs(D(y)) > 90
                or D(q) < 0
                or D(price) < 0
                or (product == WATER and unit != "立方米")
            ):
                raise ValueError(f"第 {n} 行坐标、数量、单价或水资源单位无效")
            if region == "深圳市" and not (
                113.73 < float(x) < 114.65 and 22.38 < float(y) < 22.88
            ):
                raise ValueError(f"第 {n} 行超出深圳本部外包范围")
            records.append([product, cell, float(x), float(y), q, unit, price, source])
        if {r[0] for r in records} != {FARM, WATER}:
            raise ValueError("需要同时提供农林牧渔产品、水资源，缺项不能填零")
        return {"rows": records, "sha256": hashlib.sha256(raw).hexdigest()}
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("请使用 UTF-8 编码 CSV") from exc


def scope_for(report):
    return "不含深汕特别合作区" if report["sha256"] == REFERENCE_SHA else "报告范围"


def calculate(report, *, sensitivity=D(1), price=D("1.06"), ledger=None, spatial=False):
    items = {
        r["name"]: r
        for r in report["rows"]
        if r["name"] in [TOTAL, *GROUPS, FARM, WATER]
    }
    base = {"available": False, "scope": scope_for(report)}
    if not all(items.get(k, {}).get("value") for k in [TOTAL, *GROUPS, FARM, WATER]):
        return dict(
            **base,
            notice="需要报告总值、三类小计、农林牧渔产品和水资源两项金额。请核对报告结构与口径。",
        )
    amounts = {k: D(v["value"]) for k, v in items.items()}
    if abs(amounts[FARM] + amounts[WATER] - amounts[GROUPS[0]]) > D(".02") or abs(
        sum(amounts[k] for k in GROUPS) - amounts[TOTAL]
    ) > D(".02"):
        return dict(**base, notice="产品分项或三类小计无法与总额勾稽，已暂停推算。")
    metrics = {}
    points = []
    products = []
    if ledger:
        locations = {}
        mode = "导入量价"
        notice = "逐单元数量乘单价，仅替换物质产品。数据来源、单位匹配和覆盖完整性需由导入者复核。"
        metrics = {
            "sha256": ledger["sha256"],
            "records": len(ledger["rows"]),
            "sources": list(dict.fromkeys(r[-1] for r in ledger["rows"]))[:20],
        }
        for i, name in enumerate((FARM, WATER)):
            value = D(0)
            for product, cell, x, y, q, unit, p, source in ledger["rows"]:
                if product != name:
                    continue
                v = D(q) * D(p) / 100000000
                value += v
                if spatial:
                    location = locations.setdefault((x, y), [x, y, 0.0, 0.0, cell])
                    location[2 + i] += float(v)
                    if location[4] != cell:
                        location[4] = "同坐标合计"
            products.append(value)
        points = list(locations.values())
    else:
        if (
            report["sha256"] != REFERENCE_SHA
            or report["region"] != "深圳市"
            or report["year"] != 2025
            or not grid()
        ):
            return dict(
                **base,
                notice="当前报告没有匹配的玄女网格。可导入同地区、年度及核算范围的量价清单。",
            )
        meta, areas, cells = grid()
        mode = "玄女影像情景"
        notice = LIMIT
        metrics = {
            **meta,
            "sensitivity": str(sensitivity),
            "price": str(price),
            "price_url": PRICE_URL,
            "factors": [],
        }
        for i, name in enumerate((FARM, WATER)):
            before, after = areas[i * 2 : i * 2 + 2]
            growth = D(items[name]["growth"]) / 100
            multiplier = 1 + sensitivity * (after / before - 1)
            if multiplier < 0:
                raise ValueError("响应系数导致负值，请调低")
            unit = "亿元"
            prev = amounts[name] / (1 + growth)
            if name == WATER:
                volume = D(items[name]["physical"].removesuffix("万立方米"))
                metrics["water_check"] = fmt(volume * D("1.06") / 10000, 6)
                # The published growth describes *value*, so infer prior volume at constant price.
                prev = prev * 10000 / D("1.06")
                unit = "万立方米"
            result = prev * multiplier
            products.append(result if i == 0 else result * price / 10000)
            metrics["factors"].append(
                {
                    "name": name,
                    "before": str(before),
                    "after": str(after),
                    "change": fmt((after / before - 1) * 100, 2),
                    "previous": fmt(prev),
                    "unit": unit,
                    "estimate": fmt(result),
                }
            )
        metrics["water_volume"] = difference("水资源功能量（万立方米）", result, volume)
        if spatial:
            points = allocate(products, meta, areas, cells)
    total = sum(products) + amounts[GROUPS[1]] + amounts[GROUPS[2]]
    rows = [
        difference(k, v, amounts[k])
        for k, v in zip(
            (FARM, WATER, GROUPS[0], TOTAL), (*products, sum(products), total)
        )
    ]
    return {
        "available": True,
        "scope": base["scope"],
        "mode": mode,
        "notice": notice,
        "metrics": metrics,
        "rows": rows,
        "points": points,
        "retained": {k: str(amounts[k]) for k in GROUPS[1:]},
    }


def allocate(products, meta, areas, cells):
    """Preserve citywide totals using the second acquisition's support."""
    per_pixel = [
        float(products[i] * meta["pixel_m"] ** 2 / 1000000 / areas[2 * i + 1])
        for i in range(2)
    ]
    return [
        [x, y, a * per_pixel[0], w * per_pixel[1]]
        for x, y, _, a, _, w in cells
        if a + w
    ]
