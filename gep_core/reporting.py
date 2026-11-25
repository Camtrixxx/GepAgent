"""Deterministic brief exports from frozen result/analysis records, without an LLM."""
from __future__ import annotations

import hashlib
import html
import io
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit


def value_text(value, unit=""):
    if value is None:
        return "未提供分项值"
    if isinstance(value, (int, float)):
        if "元" in unit and abs(value) >= 100_000_000 and not any(x in unit for x in ("万元", "亿元", "吨", "公顷", "km", "hm")):
            return f"{format(value / 100_000_000, ',.4f').rstrip('0').rstrip('.')} 亿{unit}"
        if "元" in unit and abs(value) >= 10_000 and not any(x in unit for x in ("万元", "亿元", "吨", "公顷", "km", "hm")):
            return f"{format(value / 10_000, ',.4f').rstrip('0').rstrip('.')} 万{unit}"
        return f"{value:,.12g} {unit}".strip()
    return f"{value} {unit}".strip()


def _text(value):
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value or "")


def verification_text(value):
    if isinstance(value, dict):
        return value.get("label") or "未完成业务确认；程序计算和来源核对分别记录。"
    return _text(value)


def method_text(value):
    if isinstance(value, dict):
        return "；".join(_text(value[k]) for k in ("name", "reference", "description", "standard") if value.get(k))
    return _text(value)


def build_brief(title, results, analyses):
    """An export manifest pins every input; no silent recompute or total addition."""
    order = {"GEP": 0, "SUPPLY": 1, "REGULATION": 2, "CULTURE": 3}
    results = sorted(results, key=lambda r: order.get(r.get("indicator_id"), 10))
    payload = {"schema_version": "1.0", "title": title, "generated_at": datetime.now(timezone.utc).isoformat(),
               "results": results, "analyses": analyses,
               "notice": "本简报按所选成果与分析记录生成。引用、复算和情景估算分别列示；不将不同口径的数值相加，也不替代业务审定。"}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False)
    payload["snapshot_sha256"] = hashlib.sha256(raw.encode()).hexdigest()
    return payload


def blocks(payload):
    """Shared semantic content for HTML and Word; their numbers cannot diverge."""
    references = {}

    def cite(refs):
        identifiers = []
        for source in refs:
            # A compact query may omit a hash; later full detail enriches the
            # same reference without printing the same passage several times.
            key = tuple(_text(source.get(k)) for k in ("source_id", "location", "quote"))
            if key not in references:
                references[key] = (len(references) + 1, dict(source))
            number, saved = references[key]
            saved.update({k: v for k, v in source.items() if v is not None and v != ""})
            if number not in identifiers:
                identifiers.append(number)
        if identifiers:
            yield "text", "来源定位：" + "、".join(f"[{n}]" for n in identifiers) + "（见文末原文索引）"

    yield "title", payload["title"]
    yield "text", f"生成时间（UTC）：{payload['generated_at']}"
    yield "text", payload["notice"]
    if payload["results"]:
        yield "heading", "所选区域成果"
        yield "table", (["指标", "地区与核算期", "数值", "结果来源"], [
            [r["name"], f"{r['region']} · {r['year']} 年", value_text(r.get("value"), r.get("unit", "")),
             {"report_reference": "报告引用", "source_observation": "公开来源观测", "system_calculation": "系统复算", "scenario": "情景估算"}.get(r.get("kind"), "来源数据")]
            for r in payload["results"]])
    calculations = [(a, c) for a in payload["analyses"] for c in a.get("calculations") or []]
    if calculations:
        yield "heading", "本次计算摘要"
        yield "table", (["计算", "地区与核算期", "结果", "口径"], [
            [c.get("title") or c.get("purpose") or a.get("title", "计算"),
             f"{a['region']} · {a['year']} 年", value_text((c.get("result") or {}).get("value"), (c.get("result") or {}).get("unit", "")),
             verification_text(c.get("verification")) or "辅助计算，未业务确认"] for a, c in calculations])
    yield "heading", "依据与计算记录"
    for r in payload["results"]:
        yield "heading", r["name"]
        yield "text", f"成果编号：{r['id']}；数据集版本：{r.get('dataset_id', '')}"
        yield "text", "核查情况：" + verification_text(r.get("verification", {}))
        if r.get("display_value") is not None:
            yield "text", "原资料列示：" + value_text(r["display_value"], r.get("display_unit", ""))
        for q in r.get("physical") or []:
            label = "计价基数" if q.get("kind") == "valuation_basis" else "实物量"
            yield "text", f"{label}：{q.get('name', q.get('label', ''))} {value_text(q.get('value'), q.get('unit', ''))}"
        if r.get("method"):
            yield "text", "方法与口径：" + method_text(r["method"])
        for note in r.get("limitations") or []:
            yield "text", "适用限制：" + _text(note)
        if r.get("included_in"):
            yield "text", "已包含在合计中，不重复累加：" + _text(r["included_in"])
        yield from cite(r.get("source_refs") or [])
        for source in r.get("sources") or []:
            if source.get("availability") == "excerpt_only":
                yield "text", "资料可用性：当前提供已核对摘录；本部署尚未导入原始文档。"
    for a in payload["analyses"]:
        yield "heading", a.get("title", "分析记录")
        status = {"complete": "已完成", "interrupted": "已中止", "error": "未完成"}.get(a.get('status'), "待核对")
        yield "text", f"分析编号：{a['id']}；范围：{a['region']} · {a['year']} 年；状态：{status}"
        yield "text", "问题：" + a.get("question", "")
        if a.get("answer"):
            yield "text", "对话回答（保留原文，未经业务审定）：\n" + a["answer"]
        for note in a.get("limitations") or []:
            yield "text", "适用限制：" + _text(note)
        comparisons = [a["comparison"]] if a.get("comparison") else []
        comparisons.extend(e["comparison"] for e in a.get("events") or [] if e.get("comparison") and e["comparison"] not in comparisons)
        for comparison in comparisons:
            yield from comparison_blocks(comparison, cite)
        for c in a.get("calculations") or []:
            yield from calculation_blocks(c, cite)
        yield from cite(a.get("source_refs") or [])
        for e in a.get("events") or []:
            if e.get("remote_sensing"):
                remote = e["remote_sensing"]
                yield "subheading", "空间统计"
                coverage = remote.get("coverage") or {}
                yield "text", "范围与覆盖：" + (coverage.get("scope") or "指定区域")
                yield "text", "资料时段与限制：" + _text(remote.get("notice", ""))
                for key, label in (("geometry", "统计边界"), ("coordinate_system", "坐标系"), ("months", "观测月份"),
                                   ("record_id", "空间记录编号"), ("record_url", "空间记录路径"), ("asset_version", "资产版本")):
                    value = remote.get(key, coverage.get(key))
                    if value is not None:
                        yield "text", f"{label}：{_text(value)}"
                yield "text", "面积口径：水平投影面积，按有效像元统计；分类混合类不等于单一生态类型。"
                if (remote.get("image") or {}).get("url"):
                    yield "text", "地图未嵌入本简报；原地图随分析记录保留：" + remote["image"]["url"]
                if remote.get("areas"):
                    yield "table", (["类别", "水平面积（公顷）", "像元数"], [
                        [_text(x.get("name")), _text(x.get("horizontal_area_hm2")), _text(x.get("pixel_count"))]
                        for x in remote["areas"]])
            for link in e.get("links") or []:
                if urlsplit(link.get("url", "")).scheme in {"http", "https"}:
                    yield "text", f"检索来源：{link.get('title', '')} {link['url']}"
        calls = a.get("tool_calls") or []
        if calls:
            yield "subheading", "调用记录索引"
            yield "text", f"保留 {len(calls)} 条工具事件。完整参数和返回值见该分析的调用记录 JSON。"
            yield "table", (["工具", "阶段", "记录时间"], [
                [_text(c.get("name")), {"start": "开始", "end": "完成", "error": "失败"}.get(c.get("phase"), "记录"), _text(c.get("recorded_at"))] for c in calls])
    if references:
        yield "heading", "来源索引与原文摘录"
        fingerprints = set()
        for number, source in references.values():
            yield "subheading", f"[{number}] " + " · ".join(_text(source.get(k)) for k in ("title", "location") if source.get(k))
            if source.get("quote"):
                yield "quote", _text(source["quote"])
            if source.get("url") and urlsplit(source["url"]).scheme in {"http", "https"}:
                yield "text", source["url"]
            fingerprint = (source.get("hash_scope"), source.get("sha256"))
            if source.get("sha256") and fingerprint not in fingerprints:
                fingerprints.add(fingerprint)
                label = "引用片段 SHA256：" if source.get("hash_scope") == "excerpt" else "来源文件 SHA256（本索引同源文件共用）："
                yield "text", label + source["sha256"]
    yield "heading", "复核与追溯"
    yield "text", "数值引用与计算过程均取自以上固定版本。来源链接可能更新，应同时保留成果引用片段、数据指纹与调用记录。"
    yield "text", "本简报数据快照 SHA256：" + payload["snapshot_sha256"]
    yield "text", "正文金额按显示精度舍入，完整数值、数据版本和输入保存在配套数据快照与调用记录中。"


def comparison_blocks(comparison, cite=None):
    cite = cite or source_blocks
    yield "subheading", "时间与口径对比"
    rows = []
    for side, label in (("left", "基准"), ("right", "对比")):
        r = comparison.get(side) or {}
        rows.append([label, _text(r.get("name")), f"{r.get('region', '')} · {r.get('year', '')}",
                     value_text(r.get("value"), r.get("unit", "")), _text(r.get("id"))])
    yield "table", (["位置", "指标", "地区与年份", "数值", "成果编号"], rows)
    delta = comparison.get("delta")
    if comparison.get("comparable") and delta:
        yield "text", "差值：" + value_text(delta.get("absolute"), delta.get("unit", ""))
        yield "text", "变化率：" + (value_text(delta["relative_percent"], "%") if delta.get("relative_percent") is not None else "基准为零，不能计算百分比")
    else:
        yield "text", "不具备直接比较条件；不生成差值或同比。"
    for reason in comparison.get("reasons") or []:
        yield "text", "不可比原因：" + _text(reason)
    if comparison.get("notice"):
        yield "text", comparison["notice"]
    yield from cite(comparison.get("source_refs") or [])


def calculation_blocks(c, cite=None):
    cite = cite or source_blocks
    yield "subheading", c.get("title") or c.get("purpose") or "计算过程"
    if c.get("notice"):
        yield "text", _text(c["notice"])
    if c.get("verification"):
        yield "text", "核查状态：" + verification_text(c["verification"])
    if c.get("method"):
        yield "text", "计算方法：" + method_text(c["method"])
    baseline = c.get("baseline") or {}
    if baseline:
        yield "text", "报告原值（保持不变）：" + value_text(baseline.get("value"), baseline.get("unit", ""))
    inputs = c.get("inputs") or []
    if isinstance(inputs, dict):
        inputs = [{"name": k, **v} for k, v in inputs.items()]
    if inputs:
        yield "table", (["输入", "数值与单位", "来源／假设"], [
            [_text(i.get("label") or i.get("name")), value_text(i.get("value"), i.get("unit", "")),
             _text(i.get("basis") or i.get("source"))] for i in inputs])
    for n, step in enumerate(c.get("steps") or [], 1):
        partial = step.get("partial") or {}
        label = step.get("label") or step.get("name") or "计算"
        expression = partial.get("substituted") or step.get("substituted") or step.get("expression") or step.get("formula") or ""
        value = step.get("value") if step.get("value") is not None else partial.get("value")
        yield "text", f"{n}. {label}：{expression} = {value_text(value, step.get('unit', ''))}"
        if partial:
            yield "text", "仅含已知部分：" + "、".join(partial.get("covers") or [])
    comparison = c.get("comparison") or {}
    if comparison:
        yield "text", "与未修改参数的复算基准相比：" + value_text(comparison.get("absolute"), comparison.get("unit", ""))
        yield "text", "变化率：" + value_text(comparison.get("relative_percent"), "%")
        yield "text", comparison.get("notice", "")
    # Aggregate interpretations are repeated on the detailed component itself.
    interpretations = [] if c.get("components") else c.get("interpretations") or []
    for note in dict.fromkeys((c.get("limitations") or []) + interpretations):
        yield "text", "计算说明：" + _text(note)
    yield from cite(c.get("source_refs") or [])
    for component in c.get("components") or []:
        yield from calculation_blocks(component, cite)


def source_blocks(refs):
    for source in refs:
        yield "text", "来源：" + " · ".join(_text(source.get(k)) for k in ("title", "location") if source.get(k))
        if source.get("quote"):
            yield "quote", _text(source["quote"])
        if source.get("url") and urlsplit(source["url"]).scheme in {"http", "https"}:
            yield "text", source["url"]
        if source.get("sha256"):
            label = "引用片段 SHA256：" if source.get("hash_scope") == "excerpt" else "来源文件 SHA256："
            yield "text", label + source["sha256"]


def render_html(payload):
    esc = lambda value: html.escape(str(value), quote=True)
    parts = []
    for kind, content in blocks(payload):
        if kind == "table":
            columns, rows = content
            parts.append('<div class="table-wrap"><table><thead><tr>' + ''.join(f"<th>{esc(x)}</th>" for x in columns) + '</tr></thead><tbody>')
            parts.extend('<tr>' + ''.join(f"<td>{esc(x)}</td>" for x in row) + '</tr>' for row in rows)
            parts.append('</tbody></table></div>')
        else:
            tag = {"title": "h1", "heading": "h2", "subheading": "h3", "quote": "blockquote", "text": "p"}[kind]
            parts.append(f"<{tag}>{esc(content)}</{tag}>")
    content = ''.join(parts)
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(payload['title'])}</title>
<style>body{{max-width:960px;margin:40px auto;padding:0 24px;font:15px/1.8 system-ui,sans-serif;color:#25392d;background:#fff}}h1{{font-size:28px}}h2{{font-size:20px;border-bottom:1px solid #d9e2d9;padding-top:18px}}h3{{font-size:16px}}p,blockquote,td{{white-space:pre-wrap;overflow-wrap:anywhere}}blockquote{{margin:12px 0;padding:10px 18px;background:#f3f6f1;border-left:3px solid #78947b}}table{{border-collapse:collapse;width:100%}}td,th{{padding:9px;text-align:left;border-bottom:1px solid #ddd}}th{{background:#edf2e9}}.table-wrap{{overflow-x:auto}}@media print{{body{{margin:0;font-size:11pt}}h2,h3{{break-after:avoid}}tr{{break-inside:avoid}}}}</style></head><body>{content}</body></html>'''.encode()


def render_docx(payload):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn('w:eastAsia'), '等线')
    for kind, content in blocks(payload):
        if kind == "table":
            columns, rows = content
            table = doc.add_table(rows=1, cols=len(columns))
            table.style = "Light Shading Accent 1"
            for cell, value in zip(table.rows[0].cells, columns):
                cell.text = str(value)
            for row in rows:
                for cell, value in zip(table.add_row().cells, row):
                    cell.text = str(value)
        elif kind in {"title", "heading", "subheading"}:
            doc.add_heading(str(content), {"title": 0, "heading": 1, "subheading": 2}[kind])
        else:
            doc.add_paragraph(str(content), style="Quote" if kind == "quote" else None)
    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = "GEP 生态价值助手 · "
    field = OxmlElement('w:fldSimple')
    field.set(qn('w:instr'), 'PAGE')
    footer._p.append(field)
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
