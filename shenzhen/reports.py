"""Read local reports. A value is recorded with its location and original precision."""

from __future__ import annotations

import hashlib
import io
import re
import unicodedata
import zipfile
from decimal import Decimal as D
from threading import Lock

from docx import Document

PDF_LOCK = Lock()
GROUPS = ("物质产品", "调节服务", "文化旅游服务")
FARM, WATER = "农林牧渔产品", "水资源"
TOTAL = "GEP"
ALIASES = {
    TOTAL: r"生态系统生产总值(?:\(GEP\))?|生态产品总值(?:\(GEP\))?|GEP(?:总值|总量)?",
    GROUPS[0]: r"物质产品(?:服务)?|供给产品|产品供给(?:服务)?|物质供给(?:服务)?",
    GROUPS[1]: r"调节服务",
    GROUPS[2]: r"文化(?:旅游)?服务|文化旅游",
    FARM: r"农林牧渔(?:业)?产品",
    WATER: r"水资源(?:供给)?",
}
CHILDREN = {
    "减少面源污染": ["总磷", "总氮"],
    "削减洪涝": ["植被调蓄", "水库调蓄"],
    "净化空气": ["二氧化硫", "氮氧化物", "粉尘"],
    "净化水体": ["化学需氧量", "总磷", "总氮"],
    "景观增值": ["住房景观溢价", "酒店景观溢价"],
    "康养服务": ["减少门诊费用", "减少住院费用", "减少死亡成本"],
}
NUM = r"[+-]?\d{1,14}(?:\.\d{1,10})?"
KEYS = (TOTAL, *GROUPS)
REFERENCE_SHA = "1f0ae86cadb99d5ecfef1f97ae3a6920d826166c768d089a4daab21d928c1d47"


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).replace("−", "-")


def row(name, value, source, group="", parent="", physical="", growth=None, share=None):
    return {
        "name": name,
        "value": value,
        "source": source,
        "group": group,
        "parent": parent,
        "physical": physical.strip("—-"),
        "growth": growth,
        "share": share,
    }


def read_docx(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if (
            sum(m.file_size for m in z.infolist()) > 80_000_000
            or len(z.infolist()) > 2500
        ):
            raise ValueError("Word 解压后过大")
    doc = Document(io.BytesIO(raw))
    blocks = [
        (f"段落 {i}", p.text) for i, p in enumerate(doc.paragraphs, 1) if p.text.strip()
    ]
    rows = []
    for i, table in enumerate(doc.tables, 1):
        cells = [[compact(c.text) for c in r.cells] for r in table.rows]
        if not cells:
            continue
        head = cells[0]
        for j, line in enumerate(cells[1:], 2):
            loc = f"表 {i} · 行 {j}"
            blocks.append((loc, " ".join(line)))
            fields = dict(zip(head, line))
            amount = next((k for k in fields if "价值" in k and "亿元" in k), None)
            if not amount:
                continue
            name = fields.get("科目") or fields.get("指标名称") or fields.get("指标")
            group = fields.get("大类", fields.get("类别", ""))
            group = next((k for k in GROUPS if re.fullmatch(ALIASES[k], group)), None)
            if not name or not group:
                continue
            raw_value = fields[amount]
            value = raw_value if re.fullmatch(NUM, raw_value) else None
            if not value and not ("合计" in raw_value or "含于" in raw_value):
                continue
            physical = fields.get("实物量", fields.get("功能量", ""))
            if not value:
                physical += "（共用大类合计）"
            rows.append(
                row(
                    name,
                    value,
                    loc,
                    group,
                    physical=physical,
                    share=fields.get("占比", "").rstrip("%") if value else None,
                )
            )
    return blocks, rows


def read_blocks(raw, suffix):
    if suffix == ".pdf":
        import pymupdf

        with PDF_LOCK, pymupdf.open(stream=raw, filetype="pdf") as doc:
            if doc.needs_pass or len(doc) > 200:
                raise ValueError("仅支持未加密、200 页以内的 PDF")
            return [
                (f"第 {i + 1} 页", page.get_text()) for i, page in enumerate(doc)
            ], []
    if suffix == ".docx":
        return read_docx(raw)
    if suffix == ".txt":
        return [("正文", raw.decode("utf-8-sig"))], []
    raise ValueError("请选择 PDF、DOCX 或 UTF-8 文本")


def tables(blocks):
    rows = []
    districts = []
    for loc, text in blocks:
        lines = [compact(s) for s in text.splitlines() if compact(s)]
        body = "".join(lines)
        # Word/text exports often keep the category column and tab separators.
        header = None
        for line_no, line in enumerate(text.splitlines(), 1):
            cols = [compact(c) for c in re.split(r"[\t|]", line)]
            if "指标名称" in cols and "价值量(亿元)" in cols:
                header = cols
                continue
            if not header or len(header) != len(cols):
                continue
            fields = dict(zip(header, cols))
            name = fields["指标名称"]
            price = fields["价值量(亿元)"]
            if not re.fullmatch(NUM, price):
                continue
            primary = next(
                (k for k, v in ALIASES.items() if re.fullmatch(v, name)), None
            )
            if name in ["总计", "合计"]:
                primary = TOTAL
            category = fields.get("大类", "")
            group = next(
                (k for k in GROUPS if re.fullmatch(ALIASES[k], category)), None
            )
            if not group and not primary:
                continue
            group = group or (GROUPS[0] if primary in (FARM, WATER) else primary)

            def rate(k, fields=fields):
                val = fields.get(k, "").rstrip("%")
                return val if re.fullmatch(NUM, val) else None

            rows.append(
                row(
                    primary or name,
                    price,
                    f"{loc} · 行 {line_no}",
                    group,
                    physical=fields.get("功能量", ""),
                    growth=rate("同比"),
                    share=rate("占比"),
                )
            )
        if "各区生态产品总值及变化" in body and "价值量(亿元)" in body:
            data = re.sub(r"特别合作\n区", "特别合作区", "\n".join(lines))
            for match in re.finditer(
                r"^([\u4e00-\u9fff]{2,12}区)" + (r"\n(" + NUM + r")") * 8 + r"$",
                data,
                re.MULTILINE,
            ):
                name, *values = match.groups()
                districts.append(
                    {
                        "name": name,
                        "source": loc,
                        "values": values[::2],
                        "growth": values[1::2],
                        "excluded": "不含" + name in body or "不包含" + name in body,
                    }
                )
        if (
            not all(
                s in body
                for s in ["指标名称", "功能量", "价值量(亿元)", "比上年增长", "比重"]
            )
            or "总计" not in lines
        ):
            continue
        group = parent = ""
        start = lines.index("总计")
        for i in range(start, len(lines) - 4, 5):
            name, physical, value, growth, share = lines[i : i + 5]
            if not all(re.fullmatch(NUM, s) for s in [value, growth, share]):
                break
            name = name.removeprefix("其中:")
            if name == "总计":
                name = TOTAL
            if name in GROUPS:
                group = name
            if name not in CHILDREN.get(parent, []):
                parent = ""
            rows.append(row(name, value, loc, group, parent, physical, growth, share))
            if name in CHILDREN:
                parent = name
    return rows, districts


def prose(blocks, year, items, warnings, *, has_detail):
    """Prefer current-year statements. Never silently choose a conflicting amount."""
    candidates = {}
    # Aggregate tables take precedence. Use named items when only prose is available.
    indicators = {
        n: g
        for g, names in zip(
            GROUPS,
            [
                ("农业产品", "林业产品", "畜牧业产品", "渔业产品"),
                (
                    "涵养水源",
                    "水源涵养",
                    "土壤保持",
                    "调节气候",
                    "气候调节",
                    "洪水调蓄",
                    "削减洪涝",
                    "净化水体",
                    "净化空气",
                    "空气净化",
                    "水质净化",
                    "固定二氧化碳",
                    "固碳",
                    "释氧",
                    "授粉",
                    "减少泥沙淤积",
                    "减少面源污染",
                    "削减交通噪声",
                    "防护海岸带",
                ),
                ("旅游休闲", "景观增值", "康养服务", "休闲游憩", "科研与自然教育"),
            ],
        )
        for n in names
    }
    patterns = (
        ALIASES
        if has_detail
        else {**ALIASES, **{n: n + "(?:服务)?" for n in indicators}}
    )
    units = {"元": 10**8, "万元": 10**4, "亿元": 1}
    for loc, t in blocks:
        for sentence in re.split("[。；;\n]", compact(t)):
            years = set(re.findall(r"((?:19|20)\d{2})年度?", sentence))
            if years and str(year) not in years:
                continue
            for name, pattern in patterns.items():
                if name in items:
                    continue
                for m in re.finditer(
                    "(?:"
                    + pattern
                    + r")(?:总价值|价值量?|小计|合计)?(?:约为|达到|为|达|:|=|共计|约)?([0-9,]{1,18}(?:\.\d{1,10})?)(亿元|万元|元)(?![/每])",
                    sentence,
                    re.IGNORECASE,
                ):
                    text = m[1].replace(",", "")
                    if not re.fullmatch(NUM, text):
                        continue
                    prefix = sentence[: m.start()]
                    if re.search(
                        r"(地均|人均|单位面积|增加|增长|减少|下降|同比|与|及|和|\+)$",
                        prefix,
                    ):
                        continue
                    latest = re.findall(r"((?:19|20)\d{2})年", prefix)
                    if latest and latest[-1] != str(year):
                        continue
                    score = 1 if latest else 0
                    amount = D(text) / units[m[2]]
                    candidates.setdefault(name, {}).setdefault(score, {})[amount] = loc
    for name, by_score in candidates.items():
        choices = by_score[max(by_score)]
        if len(choices) > 1:
            warnings.append(f"{name}出现多个金额，请核对原件。")
            continue
        money, source = next(iter(choices.items()))
        items[name] = row(
            name,
            format(money, "f"),
            source,
            GROUPS[0] if name in (FARM, WATER) else indicators.get(name, name),
        )


def series(blocks, items):
    """Use the five comparable totals in the submission, never mix report scopes."""
    for loc, t in blocks:
        found = re.search(
            r"十四五”期间,深圳市GEP分别为([^。]+)。与2021年相比", compact(t)
        )
        if not found:
            continue
        numbers = re.findall(r"([0-9]+\.[0-9]+)亿元", found[1])
        if (
            len(numbers) == 5
            and all(D(v) > 0 for v in numbers)
            and D(numbers[-1]) == D(items[TOTAL]["value"])
        ):
            return [
                {"year": year, "value": value, "source": loc}
                for year, value in enumerate(numbers, 2021)
            ]
    return []


def extract(raw, suffix, region, year):
    try:
        blocks, doc_rows = read_blocks(raw, suffix)
    except Exception as exc:
        raise ValueError("无法读取文档，请检查文件格式、大小和加密状态") from exc
    if sum(len(b) for _, b in blocks) > 2_000_000:
        raise ValueError("报告文本超过 200 万字")
    blocks = [
        (loc, re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t)) for loc, t in blocks
    ]
    if not any(t.strip() for _, t in blocks):
        raise ValueError("未找到文本层，请先进行 OCR")
    sha = hashlib.sha256(raw).hexdigest()
    if sha == REFERENCE_SHA and (region not in ("深圳", "深圳市") or year != 2025):
        raise ValueError("此原件为深圳市 2025 年度报告，请核对地区和年度")
    if region == "深圳":
        region = "深圳市"
    if region.startswith("-") or not re.fullmatch(
        r"[\w\u4e00-\u9fff·（）() -]{1,40}", region
    ):
        raise ValueError("请填写有效的地区名称")
    rows, districts = tables(blocks)
    items = {r["name"]: r for r in rows if r["name"] in ALIASES}
    if any(
        r["name"] in items and items[r["name"]]["value"] != r["value"] for r in rows
    ):
        raise ValueError("多个表格包含不同的汇总金额，请按地区和年度拆分后导入")
    extra = {}
    warnings = []
    prose(blocks, year, items, warnings, has_detail=bool(doc_rows or rows))
    for source, t in blocks:
        text = compact(t)
        for name, pat in [
            ("陆地面积", r"陆地面积([\d.]+平方公里)"),
            ("单位面积GEP", r"(?:单位面积|地均)GEP为?([\d.]+亿元/平方公里)"),
            ("上年GEP", rf"与{year - 1}年([\d.]+亿元)相比"),
            ("特色生态旅游区接待量", r"特色生态旅游区接待游客数([0-9.]+万人次)"),
            ("公园休闲游憩量", r"自然公园和城市公园提供约([0-9.]+万人次)"),
            ("原水单价", r"原水(?:单价|价格)(?:为|按|取|:)?([0-9.]+元/立方米)"),
            ("碳价", r"碳(?:交易)?价格?(?:为|按|取|:)?([0-9.]+元/吨)"),
            ("年度增量", r"与\d+年[\d.]+亿元相比,增长了([\d.]+亿元)"),
        ]:
            if name not in extra and (m := re.search(pat, text)):
                extra[name] = [m[1], source]
    rows = (
        [items[k] for k in KEYS if k in items]
        + [r for r in rows if r["name"] not in KEYS]
        + doc_rows
    )
    for candidate in items.values():
        if candidate not in rows:
            rows.append(candidate)
    if len(rows) > 1000 or len(districts) > 1000:
        raise ValueError("提取结果超过 1000 行，请拆分文件")
    if not any(k in items for k in ALIASES):
        raise ValueError(
            "没有识别出 GEP 价值量。请检查文本层，或使用示例中的指标和金额格式。"
        )
    missing = [k for k in KEYS if k not in items]
    if missing:
        warnings.append("未识别：" + "、".join(missing) + "。缺项未按零计。")
    elif gap := sum(D(items[k]["value"]) for k in GROUPS) - D(items[TOTAL]["value"]):
        warnings.append(f"三类合计与报告总值相差 {gap:+f} 亿元，请复核。")
    for group in GROUPS:
        children = [
            r
            for r in rows
            if r["group"] == group and not r["parent"] and r["name"] != group
        ]
        if group in items and children and all(r["value"] for r in children):
            diff = sum(D(r["value"]) for r in children) - D(items[group]["value"])
            if diff:
                warnings.append(
                    f"{group}已识别分项合计与小计相差 {diff:+f} 亿元，保留原值。"
                )
    if sha != REFERENCE_SHA:
        warnings.append(
            "地区、年度由导入者填写。自动提取受表格版式影响，请对照原文复核。"
        )
    if sha == REFERENCE_SHA:
        extra["核算依据"] = ["深圳市核算技术规范 · 2025 年度统计报表制度", "第 16 页"]
        extra["核算范围"] = ["仅含可核算部分，不含深汕特别合作区", "第 16 页"]
    rows.sort(
        key=lambda r: (
            -1
            if r["name"] == TOTAL
            else GROUPS.index(r["group"])
            if r["group"] in GROUPS
            else 3
        )
    )
    return {
        "history": series(blocks, items) if sha == REFERENCE_SHA else [],
        "sha256": sha,
        "region": region,
        "year": year,
        "edition": "送审稿"
        if any("送审稿" in compact(t) for _, t in blocks[:10])
        else "导入版",
        "rows": rows,
        "districts": districts,
        "extra": extra,
        "warnings": warnings,
    }
