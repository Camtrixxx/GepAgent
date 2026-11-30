"""Versioned, cited results alongside the existing deterministic accounting core.

The supplied report is a reference, not a migration into accepted parameters.
This module never changes gep.sqlite or the Xuannv assets. Bundled manifests
contain attributed excerpts; original documents are imported separately.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile
import unicodedata
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from .calculator import calculate


CATALOG = Path(__file__).with_name("catalog")
REPORT_DATASET = "haidian-2025-report-v1"
REPORT_SOURCE = "haidian-report-2025"
SUPPLY_STATISTICS = "haidian-2025-supply-statistics-v1"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
AREAS = {"urban": ("城市绿地", 6132), "forest": ("森林", 10199),
         "garden": ("园地与草地", 1633), "crop": ("耕地", 1492),
         "water": ("湿地与水域", 796)}
INTERPRETATIONS = {
    "RS-1": ["式5-3正文将输出标为元，但按万立方米×元/立方米÷10000所得为亿元；这里显式换算到元。"],
    "RS-3": ["固碳速率按§5.4具名类型对应，不按参数台账的通用数组顺序套用。"],
    "RS-4": ["式5-7中的Qc按碳量理解：碳量×32/12，等价于二氧化碳量×32/44；不将tCO₂直接乘32/12。"],
    "RS-9": ["将公顷面积乘10000转为平方米后再求绿带长度，显式补入正文省略的面积换算。"],
    "RS-10": ["单产依§5.11取15000千克/公顷；另一处写作元/公顷，单位不一致，未采用。"],
}


def _region(value: str) -> str:
    value = re.sub(r"\s+", "", unicodedata.normalize("NFKC", value or ""))
    return {"北京市海淀区": "海淀", "北京海淀区": "海淀", "北京市海淀": "海淀",
            "北京海淀": "海淀", "海淀区": "海淀", "北京市": "北京"}.get(value, value)


def _result_names(item: dict) -> list[str]:
    names = [item["name"], *item.get("aliases", [])]
    supply_names = {"农业产品": ["农业"], "林业产品": ["林业"],
                    "畜牧业产品": ["畜牧业", "畜牧"], "渔业产品": ["渔业"]}
    names.extend(supply_names.get(item["name"], []))
    if item.get("role") == "aggregate":
        base = item["name"].removesuffix("合计")
        names.extend([base, base + "总值"])
        if item["indicator_id"] == "SUPPLY":
            names.extend(["供给服务", "供给服务总值"])
    return names


def _matches_result(term: str, item: dict) -> bool:
    """Match names freely, but never treat RS-1 as a prefix of RS-10/RS-11."""
    if not term:
        return True
    indicator = item["indicator_id"].casefold()
    if re.search(r"(?<![a-z0-9_])" + re.escape(indicator) + r"(?![a-z0-9_])", term):
        return True
    names = _result_names(item)
    return any(term in name.casefold() or name.casefold() in term
               for name in names if name.casefold() != indicator)


def _atomic(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".import-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def extract_document(path: Path) -> dict:
    """Extract stable Word body-block and table-row locations, not guessed pages."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 30_000_000:
        raise ValueError("原报告不存在或超过30MB")
    try:
        with ZipFile(path) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > 20_000_000 or sum(i.file_size for i in archive.infolist()) > 100_000_000:
                raise ValueError("文档解压体积超过限制")
            root = ET.fromstring(archive.read(info))
    except (BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError("无法读取Word正文") from exc
    body = root.find(f"{W}body")
    if body is None:
        raise ValueError("Word缺少正文")

    def text(element):
        return "".join(n.text or "" for n in element.iter(f"{W}t")).strip()

    blocks = []
    for index, element in enumerate(body):
        if element.tag == f"{W}tbl":
            rows = [" | ".join(text(cell) for cell in row.findall(f"{W}tc"))
                    for row in element.findall(f"{W}tr")]
            blocks.append({"block": index, "kind": "table", "text": "\n".join(rows), "rows": rows})
        else:
            blocks.append({"block": index, "kind": "paragraph", "text": text(element)})
    return {"blocks": blocks, "location_format": "Word正文块序号从0开始；表格行序号0为表头，不推测页码"}


def _all_refs(value):
    if isinstance(value, dict):
        if "source_id" in value and "quote" in value:
            yield value
        else:
            for item in value.values():
                yield from _all_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _all_refs(item)


class ResultCatalog:
    """Small immutable reference catalog; result and source IDs are allowlisted."""

    def __init__(self, root: Path, catalog_dir: Path | None = None):
        self.root = Path(root)
        self.catalog_dir = Path(catalog_dir or CATALOG)
        self._datasets = {}
        self._results = {}
        self._sources = {}
        for path in sorted(self.catalog_dir.glob("*.json")):
            data = json.loads(path.read_text())
            if data.get("schema_version") != 1 or not isinstance(data.get("results"), list):
                raise ValueError(f"成果目录格式错误：{path.name}")
            if data["id"] in self._datasets:
                raise ValueError("成果版本编号重复")
            self._datasets[data["id"]] = data
            for source in data.get("sources", []):
                if source["id"] in self._sources and self._sources[source["id"]] != source:
                    raise ValueError("来源编号冲突")
                self._sources[source["id"]] = source
            for result in data["results"]:
                if result["id"] in self._results or result["dataset_id"] != data["id"]:
                    raise ValueError("结果编号重复或版本不匹配")
                if result.get("value") is not None and (type(result["value"]) not in (int, float) or
                                                       not math.isfinite(result["value"])):
                    raise ValueError("结果必须为有限数值或空值")
                self._results[result["id"]] = result
        self._supplements = {}
        for result in self._results.values():
            target = result.get("supplements_result_id")
            if not target:
                continue
            original = self._results.get(target)
            if (original is None or original.get("supplements_result_id")
                    or any(result.get(k) != original.get(k) for k in ("region", "year", "indicator_id"))):
                raise ValueError("补充资料须关联同地区、同年度、同指标的原成果，不支持循环关联")
            self._supplements.setdefault(target, []).append(result["id"])

    def get_source(self, source_id: str) -> dict:
        if source_id not in self._sources:
            raise KeyError("来源不存在")
        source = deepcopy(self._sources[source_id])
        source["original_available"] = False
        if source.get("original_required"):
            digest = source["sha256"]
            receipt = self.root / "catalog" / "sources" / f"{digest}.receipt.json"
            original = self.root / "catalog" / "sources" / f"{digest}.docx"
            snapshot = self.root / "catalog" / "sources" / f"{digest}.json"
            if receipt.is_file() and original.is_file() and snapshot.is_file():
                try:
                    metadata = json.loads(receipt.read_text())
                    source["original_available"] = (
                        metadata.get("source_sha256") == digest and
                        metadata.get("snapshot_sha256") == hashlib.sha256(snapshot.read_bytes()).hexdigest() and
                        hashlib.sha256(original.read_bytes()).hexdigest() == digest)
                    if source["original_available"]:
                        source["imported_at"] = metadata["imported_at"]
                except (OSError, ValueError, KeyError):
                    pass
            source["availability"] = "original_and_excerpt" if source["original_available"] else "excerpt_only"
        else:
            source["availability"] = "verified_excerpt_and_link"
        return source

    def source_excerpt(self, source_id: str, block: int | None = None, row: int | None = None) -> dict:
        source = self.get_source(source_id)
        excerpts = []
        seen = set()
        for data in self._datasets.values():
            for ref in _all_refs(data):
                loc = ref.get("locator", {})
                if ref["source_id"] != source_id or (block is not None and loc.get("block") != block):
                    continue
                if row is not None and loc.get("row") != row:
                    continue
                key = json.dumps(loc, sort_keys=True) + ref["quote"]
                if key not in seen:
                    seen.add(key)
                    excerpts.append(deepcopy(ref))
        if block is not None and not excerpts:
            raise KeyError("该位置没有已核对的摘录")
        return {"source": source, "excerpts": excerpts}

    def _brief(self, dataset: dict) -> dict:
        fields = ("id", "title", "region", "region_label", "year", "version", "kind", "verification",
                  "coverage", "limitations", "summary", "price_basis", "is_supplement")
        return {key: deepcopy(dataset[key]) for key in fields if key in dataset}

    def list_datasets(self, region: str | None = None, year: int | None = None) -> dict:
        region = _region(region) if region else None
        items = [self._brief(d) for d in self._datasets.values()
                 if (region is None or d["region"] == region) and (year is None or d["year"] == year)]
        return {"datasets": items}

    def get_dataset(self, dataset_id: str) -> dict:
        if dataset_id not in self._datasets:
            raise KeyError("成果版本不存在")
        data = deepcopy(self._datasets[dataset_id])
        data["sources"] = [self.get_source(s["id"]) for s in data.get("sources", [])]
        for result in data["results"]:
            if result["id"] in self._supplements:
                result["supplementary_results"] = [self.get_result(key) for key in self._supplements[result["id"]]]
        return data

    def get_result(self, result_id: str) -> dict:
        if result_id not in self._results:
            raise KeyError("结果不存在")
        result = deepcopy(self._results[result_id])
        sources = {ref["source_id"] for ref in result.get("source_refs", [])}
        result["sources"] = [self.get_source(key) for key in sorted(sources)]
        if result_id in self._supplements:
            result["supplementary_results"] = [self.get_result(key) for key in self._supplements[result_id]]
        return result

    def query(self, region: str, year: int, query: str = "") -> dict:
        region = _region(region)
        term = unicodedata.normalize("NFKC", query or "").strip().casefold()
        datasets = [d for d in self._datasets.values() if d["region"] == region and d["year"] == year]
        exact_ids = {item["id"] for data in datasets for item in data["results"]
                     if term and term in [name.casefold() for name in [item["indicator_id"], *_result_names(item)]]}
        results = []
        for data in datasets:
            for item in data["results"]:
                if term in {"碳价", "碳价格", "碳交易价格", "配额价格", "carbon_price"} and item["indicator_id"] != "carbon_price":
                    continue
                if (exact_ids and item["id"] not in exact_ids) or not _matches_result(term, item):
                    continue
                result = deepcopy(item)
                # Listing is concise; get_result retains all formula and source excerpts.
                result["source_refs"] = result.get("source_refs", [])[:1]
                result["limitations"] = [x for x in result.get("limitations", [])
                                         if x not in data.get("limitations", [])]
                result["details_available"] = True
                if item["id"] in self._supplements:
                    result["supplementary_results"] = [self.get_result(key) for key in self._supplements[item["id"]]]
                results.append(result)
        spatial = [d["spatial_reference"] for d in datasets if term and "spatial_reference" in d and
                   any(v["name"] in term or term in v["name"] for v in d["spatial_reference"]["values"])]
        return {"region": region, "year": year, "results": results,
                "datasets": [self._brief(d) for d in datasets], "spatial_references": deepcopy(spatial),
                "notice": ("报告引用和系统计算须分别标注；未提供数值不等于零。" if datasets else
                           "当前没有该地区与年份的成果资料；不能沿用其他地区或年份的结果。")}

    def import_report(self, path: Path, dataset_id: str = REPORT_DATASET) -> dict:
        """Idempotent fixed-version import. Reject edits instead of relabeling them."""
        dataset = self.get_dataset(dataset_id)
        sources = [s for s in dataset["sources"] if s.get("original_required")]
        if len(sources) != 1:
            raise ValueError("该成果版本不支持原报告导入")
        source = sources[0]
        path = Path(path)
        if not path.is_file() or path.stat().st_size > 30_000_000:
            raise ValueError("原报告不存在或超过30MB")
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != source["sha256"]:
            raise ValueError("原文件SHA256与已核对成果版本不一致；请建立新版本，不能覆盖已有摘录")
        snapshot = extract_document(path)
        checked = set()
        for ref in _all_refs(dataset):
            if ref["source_id"] != source["id"]:
                continue
            loc = ref.get("locator", {})
            try:
                found = snapshot["blocks"][loc["block"]]
                quote = found["rows"][loc["row"]] if "row" in loc else found["text"]
            except (KeyError, IndexError, TypeError) as exc:
                raise ValueError("摘录位置无法在原报告定位") from exc
            if quote != ref["quote"]:
                raise ValueError("摘录与原报告不一致")
            checked.add((loc["block"], loc.get("row")))
        snapshot_bytes = _json_bytes(snapshot)
        base = self.root / "catalog" / "sources"
        receipt = {"source_id": source["id"], "dataset_id": dataset_id, "source_sha256": digest,
                   "snapshot_sha256": hashlib.sha256(snapshot_bytes).hexdigest(),
                   "checked_locations": len(checked), "imported_at": datetime.now(timezone.utc).isoformat(),
                   "notice": "只核对文件版本与摘录，不代表确认报告计算方法或业务发布状态。"}
        _atomic(base / f"{digest}.docx", content)
        _atomic(base / f"{digest}.json", snapshot_bytes)
        _atomic(base / f"{digest}.receipt.json", _json_bytes(receipt))
        return receipt

    def compare(self, left_id: str, right_id: str) -> dict:
        left, right = self.get_result(left_id), self.get_result(right_id)
        reasons = []
        if left_id == right_id:
            reasons.append("选中的是同一条结果，不能作为两期变化。")
        for field, label in (("indicator_id", "指标"), ("region", "地区"), ("unit", "单位"),
                             ("boundary_version", "边界或市场范围"), ("price_basis", "价格口径"),
                             ("price_base_year", "价格基期")):
            if left.get(field) != right.get(field):
                reasons.append(f"两项{label}不同，不能直接计算同比。")
        for field in ("scope", "ecosystems", "complete"):
            if left.get("coverage", {}).get(field) != right.get("coverage", {}).get(field):
                reasons.append("两项覆盖范围或完整性不同。")
        for field in ("id", "version"):
            if left.get("method", {}).get(field) != right.get("method", {}).get(field):
                reasons.append("核算或统计方法版本不同。")
                break
        if left["value"] is None or right["value"] is None:
            reasons.append("至少一项未提供数值，不能按零计算。")
        if not left.get("coverage", {}).get("complete") or not right.get("coverage", {}).get("complete"):
            reasons.append("至少一项覆盖不完整，不能作为完整指标同比。")
        delta = None
        if not reasons:
            a, b = Decimal(str(left["value"])), Decimal(str(right["value"]))
            difference = b - a
            delta = {"absolute": float(difference), "relative_percent": float(difference / a * 100) if a else None,
                     "unit": left["unit"], "from_year": left["year"], "to_year": right["year"]}
        notice = ("仅比较北京地方碳市场年度价格，不代表GEP或生态实物量发生相同比例变化。"
                  if left["indicator_id"] == right["indicator_id"] == "carbon_price" else
                  "数值变化不自动等于生态改善；须结合价格、方法、范围及数据变化解释。")
        if delta and delta["relative_percent"] is None:
            notice += "基期为零，仅给差值，不计算增长率。"
        return {"kind": "comparison", "comparable": not reasons, "reasons": list(dict.fromkeys(reasons)),
                "left": left, "right": right, "delta": delta, "notice": notice,
                "source_refs": left.get("source_refs", []) + right.get("source_refs", [])}

    def recalculate(self, result_id: str, overrides: dict | None = None) -> dict:
        baseline = self.get_result(result_id)
        code = baseline["indicator_id"]
        if baseline["dataset_id"] == SUPPLY_STATISTICS and code == "SUPPLY" and baseline.get("can_recalculate"):
            if overrides is not None and (not isinstance(overrides, dict) or overrides):
                raise ValueError("统计汇总仅核对已公布的四行业产值，不支持修改统计原值或套用碳价")
            return self._aggregate_supply_statistics(baseline)
        if baseline["dataset_id"] != REPORT_DATASET or not baseline.get("can_recalculate"):
            raise ValueError("该成果只支持报告引用，尚缺完整计算输入或已实现的方法")
        if overrides is None:
            overrides = {}
        if not isinstance(overrides, dict) or set(overrides) - {"carbon_price"}:
            raise ValueError("当前只支持显式修改carbon_price（二氧化碳价格）")
        if overrides and code not in {"RS-3", "REGULATION", "GEP"}:
            raise ValueError("碳价不属于该指标的输入参数")
        if "carbon_price" in overrides:
            value = overrides["carbon_price"]
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100000:
                raise ValueError("碳价须为0至100000之间的有限数值，单位为元/吨二氧化碳")
        if code in {"REGULATION", "GEP"}:
            output = self._aggregate(baseline, overrides)
        else:
            output = self._calculate_subject(baseline, overrides)
        if overrides:
            default = self.recalculate(result_id)
            value, previous = output["result"]["value"], default["result"]["value"]
            output["comparison"] = {"baseline_recalculated_value": previous, "absolute": value - previous,
                                    "relative_percent": (value - previous) / previous * 100 if previous else None,
                                    "unit": "元/年", "notice": "与同方法未修改参数的复算值比较，不与报告舍入值混比。"}
        return output

    def _aggregate_supply_statistics(self, baseline):
        """Reconcile published sector totals, without claiming ecosystem valuation."""
        items = [self.get_result(f"{SUPPLY_STATISTICS}:MP-{n}") for n in range(1, 5)]
        inputs = {}
        for n, item in enumerate(items, 1):
            if (item["kind"] != "statistical_reference" or item["value"] is None
                    or any(item[k] != baseline[k] for k in ("region", "year", "unit"))):
                raise ValueError("统计分项缺失或口径不一致，不能按零补齐或跨口径相加")
            inputs[f"sector_{n}"] = {"label": item["name"], "value": item["value"], "unit": item["unit"],
                                     "origin": "source", "basis": item["source_refs"][0]["location"] + "；已公布行业产值，非独立生态贡献计算。"}
        computation = calculate(inputs, [{"name": "statistical_total", "label": "四行业统计产值之和",
                                 "expression": "+".join(inputs), "unit": baseline["unit"]}],
                                "核对已公布四行业产值合计", "海淀区 · 2025年1—4季度 · 现价行业产值统计范围")
        if computation.get("error"):
            raise ValueError(computation["message"])
        refs = []
        for item in [baseline, *items]:
            for ref in item["source_refs"]:
                if ref not in refs:
                    refs.append(deepcopy(ref))
        delta = float(Decimal(str(computation["result"]["value"])) - Decimal(str(baseline["value"])))
        return {"kind": "statistical_aggregation", "formal": False, "result_id": baseline["id"],
                "baseline": baseline, "title": "供给相关行业产值 · 统计汇总",
                "purpose": computation["purpose"], "scope": computation["scope"],
                "region": baseline["region"], "year": baseline["year"], "method": baseline["method"],
                "inputs": [dict(name=k, **v) for k, v in computation["inputs"].items()],
                "steps": computation["steps"], "result": computation["result"], "source_refs": refs,
                "overrides": {}, "interpretations": [], "limitations": deepcopy(baseline["limitations"]),
                "verification": {"source": "official_statistics", "arithmetic": "reproduced",
                                 "business": "not_gep_valuation", "label": "统计求和已核对 · 非GEP净贡献"},
                "comparison": {"published_statistical_value": baseline["value"], "absolute": delta,
                               "unit": baseline["unit"], "notice": "只与同表已公布合计核对，不与原GEP供给14.20亿元作同口径差额。"},
                "calculation_summary": {"label": "统计汇总", "computed_count": 0, "referenced_count": 4,
                    "computed_items": [], "referenced_items": [self._calculation_item(item) for item in items],
                    "notice": "已将四项公开行业产值求和核对；未重新测算各行业产值，未扣人工等投入，不是GEP生态贡献价值。"},
                "notice": "统计参考与原GEP报告分别保留，不互相替换或累加。", "trace_text": computation["trace_text"]}

    def _finish(self, baseline, computation, overrides, interpretations, refs=None):
        if computation.get("error"):
            raise ValueError(computation["message"])
        fields = [dict(name=name, **value) for name, value in computation["inputs"].items()]
        steps = computation["steps"]
        for step in steps:
            step["ref"] = baseline["method"].get("reference", "本报告分项计算与汇总")
        prefix = "系统复核说明（非报告原文）："
        interpretations = [text if text.startswith(prefix) else prefix + text for text in dict.fromkeys(interpretations)]
        label = "情景计算" if overrides else "本次计算"
        summary = {
            "label": label, "computed_count": 1, "referenced_count": 0,
            "computed_items": [self._calculation_item(baseline, computation["result"])],
            "referenced_items": [],
            "notice": "已执行输入代入与逐步计算；参数来源和适用范围见计算依据。",
        }
        return {"kind": "scenario" if overrides else "system_calculation", "formal": False,
                "result_id": baseline["id"], "baseline": baseline, "title": baseline["name"] + " · " + label,
                "purpose": computation["purpose"], "scope": computation["scope"],
                "region": baseline["region"], "year": baseline["year"], "method": baseline["method"],
                "inputs": fields, "steps": steps, "result": computation["result"],
                "source_refs": refs or baseline["source_refs"], "overrides": deepcopy(overrides),
                "limitations": baseline["limitations"], "interpretations": interpretations,
                "verification": {"source": "report_inputs", "arithmetic": "reproduced_with_interpretations" if interpretations else "reproduced",
                                 "business": "pending", "label": "情景估算 · 未业务确认" if overrides else "算术复核 · 未业务确认"},
                "calculation_summary": summary,
                "notice": "结果基于本次输入与所列方法计算，待业务确认；已有成果保持不变。",
                "trace_text": computation["trace_text"]}

    @staticmethod
    def _calculation_item(baseline, result=None):
        """Describe an executed component or an explicitly carried source value."""
        value = baseline if result is None else result
        item = {"result_id": baseline["id"], "name": baseline["name"],
                "region": baseline["region"], "year": baseline["year"],
                "value": value["value"], "unit": value["unit"]}
        if result is None:
            item.update(kind=baseline["kind"], source_refs=deepcopy(baseline["source_refs"]))
        return item

    def _calculate_subject(self, baseline, overrides):
        code = baseline["indicator_id"]
        inputs, steps = {}, []
        reference = baseline["method"].get("reference", "报告")

        def inp(key, label, value, unit, basis=None):
            inputs[key] = {"label": label, "value": value, "unit": unit,
                           "origin": "user" if key in overrides else "source",
                           "basis": basis or ("用户指定价格情景，不作为市场观测。" if key in overrides else reference + "，报告给定参数，适用性待核对。")}

        def step(name, label, expression, unit):
            steps.append({"name": name, "label": label, "expression": expression, "unit": unit})

        def areas(keys):
            for key in keys:
                name, value = AREAS[key]
                inp("area_" + key, name + "面积", value, "公顷", "报告表3-1地表面积；不是当前遥感生产资产的水平面积。")

        def carbon():
            areas(AREAS)
            for (key, (name, _)), rate in zip(AREAS.items(), [.35, 1.206, .523, .30, .05]):
                inp("rate_" + key, name + "固碳速率", rate, "吨碳/(公顷·年)")
                step("carbon_" + key, name + "固定碳量", f"area_{key} * rate_{key}", "吨碳/年")
            step("carbon_total", "五类生态系统固定碳量合计", "+".join("carbon_" + k for k in AREAS), "吨碳/年")

        if code == "RS-1":
            areas(AREAS)
            inp("rain", "年降水量", 917, "毫米/年")
            inp("evaporation", "年蒸散量", 580, "毫米/年")
            for (key, (name, _)), runoff, irrigation in zip(AREAS.items(), [.1920, .0133, .0954, .4696, 0], [91, 0, 0, 147, 0]):
                inp("runoff_" + key, name + "地表径流系数", runoff, "无量纲",
                    f"报告附录B复算参数表，径流系数行（Word正文块347，行4）：{name}={runoff}；"
                    "原文依次列绿地/森林/园草/耕地/水域，适用性待核对。")
                inp("irrigation_" + key, name + "灌溉补水", irrigation, "毫米/年")
                step("water_" + key, name + "水源涵养量", f"((rain+irrigation_{key})*(1-runoff_{key})-evaporation)*area_{key}*10", "立方米/年")
            step("water_total", "水源涵养量合计（保留耕地负项）", "+".join("water_" + k for k in AREAS), "立方米/年")
            inp("storage_price", "单位库容造价", 15, "元/立方米")
            step("value", "水源涵养价值", "water_total*storage_price", "元/年")
        elif code == "RS-2":
            areas(list(AREAS)[:4])
            inp("rain_erosivity", "降雨侵蚀力", 2200, "MJ·mm/(hm²·h·a)")
            inp("soil_erodibility", "土壤可蚀性", .032, "t·hm²·h/(hm²·MJ·mm)")
            for key, ls, cover in zip(list(AREAS)[:4], [.77, 13.55, 1.64, .44], [.085, .051, .080, .138]):
                inp("terrain_" + key, AREAS[key][0] + "坡长坡度因子", ls, "无量纲")
                inp("cover_" + key, AREAS[key][0] + "覆盖管理因子", cover, "无量纲")
                step("soil_" + key, AREAS[key][0] + "土壤保持量", f"rain_erosivity*soil_erodibility*terrain_{key}*(1-cover_{key})*area_{key}", "吨/年")
            step("soil_total", "土壤保持量合计", "+".join("soil_" + k for k in list(AREAS)[:4]), "吨/年")
            for key, label, value, unit in [("land_yield","土地年产出",30000,"元/(公顷·年)"),("density","土壤容重",1.3163,"吨/立方米"),("thickness","表土厚度",.3,"米"),("sediment_ratio","泥沙淤积系数",.24,"无量纲"),("storage_price","单位库容造价",15,"元/立方米"),("nitrogen_share","氮含量",.001,"吨/吨"),("phosphorus_share","磷含量",.0005,"吨/吨"),("nitrogen_price","氮肥价格",4500,"元/吨"),("phosphorus_price","磷肥价格",5500,"元/吨")]:
                inp(key,label,value,unit)
            step("soil_price", "保土、减淤与保肥的合计单价", "land_yield/(density*thickness*10000)+sediment_ratio/density*storage_price+nitrogen_share*nitrogen_price+phosphorus_share*phosphorus_price", "元/吨")
            step("value", "土壤保持价值", "soil_total*soil_price", "元/年")
        elif code in {"RS-3", "RS-4"}:
            carbon()
            if code == "RS-3":
                step("carbon_dioxide", "将碳量换算为二氧化碳量", "carbon_total*44/12", "吨二氧化碳/年")
                inp("carbon_price", "二氧化碳价格", overrides.get("carbon_price",106), "元/吨二氧化碳")
                step("value", "固碳年度价值", "carbon_dioxide*carbon_price", "元/年")
            else:
                step("oxygen", "将碳量换算为氧气量", "carbon_total*32/12", "吨氧气/年")
                inp("oxygen_price", "制氧成本", 1000, "元/吨氧气")
                step("value", "释氧年度价值", "oxygen*oxygen_price", "元/年")
        elif code == "RS-5":
            keys = list(AREAS)[:4]
            areas(keys)
            for key, rate in zip(keys,[2.1,2.4,2.15,2.0]):
                inp("transpiration_"+key,AREAS[key][0]+"日蒸腾量",rate,"毫米/日")
                step("weighted_"+key,AREAS[key][0]+"面积与日蒸腾量乘积",f"area_{key}*transpiration_{key}","公顷·毫米/日")
            inp("days","生长季天数",180,"日")
            inp("latent_heat","水的汽化潜热",2450,"千焦/千克")
            inp("efficiency","空调能效比",3,"无量纲")
            inp("electricity_price","电价",.4883,"元/千瓦时")
            step("weighted_total","各类型面积与蒸腾量乘积合计","+".join("weighted_"+k for k in keys),"公顷·毫米/日")
            step("energy","等效耗电量","weighted_total*days*10000*latent_heat/3600/efficiency","千瓦时/年")
            step("value","气候调节年度价值","energy*electricity_price","元/年")
        elif code == "RS-6":
            areas(["forest","garden"])
            for key,label,value,unit in [("rain","汛期降水",688,"毫米"),("runoff","汛期径流",8.1,"毫米"),("evaporation","汛期蒸散",319,"毫米"),("reservoir","水库总库容",17000000,"立方米"),("storage_price","单位库容造价",15,"元/立方米")]:
                inp(key,label,value,unit)
            step("vegetation","植被层滞留水量","(rain-runoff-evaporation)*(area_forest+area_garden)*10","立方米/年")
            step("total_storage","合计调蓄量","vegetation+reservoir","立方米/年")
            step("value","洪水调蓄价值","total_storage*storage_price","元/年")
        elif code == "RS-7":
            areas(["forest","urban","crop"])
            for key,label,value,unit in [("forest_so2","森林二氧化硫吸收系数",152,"千克/(公顷·年)"),("crop_so2","耕地二氧化硫吸收系数",45,"千克/(公顷·年)"),("forest_nox","森林氮氧化物吸收系数",95,"千克/(公顷·年)"),("forest_dust","森林滞尘系数",10100,"千克/(公顷·年)"),("urban_dust","城市绿地滞尘系数",1200,"千克/(公顷·年)"),("so2_price","二氧化硫治理价格",4.5,"元/千克"),("nox_price","氮氧化物治理价格",5,"元/千克"),("dust_price","滞尘治理价格",.3,"元/千克")]:
                inp(key,label,value,unit)
            step("so2","吸收二氧化硫","area_forest*forest_so2+area_crop*crop_so2","千克/年")
            step("nox","吸收氮氧化物","area_forest*forest_nox","千克/年")
            step("dust","滞尘量","area_forest*forest_dust+area_urban*urban_dust","千克/年")
            step("value","空气净化价值","so2*so2_price+nox*nox_price+dust*dust_price","元/年")
        elif code == "RS-8":
            areas(["forest","water"])
            for key,label,value,unit in [("wetland_cod","湿地水域COD去除系数",859,"千克/(公顷·年)"),("forest_cod","森林COD去除系数",120,"千克/(公顷·年)"),("wetland_ammonia","湿地水域氨氮去除系数",66.6,"千克/(公顷·年)"),("cod_price","COD处理价格",3,"元/千克"),("ammonia_price","氨氮处理价格",12,"元/千克")]:
                inp(key,label,value,unit)
            step("cod","COD去除量","area_water*wetland_cod+area_forest*forest_cod","千克/年")
            step("ammonia","氨氮去除量","area_water*wetland_ammonia","千克/年")
            step("value","水净化价值","cod*cod_price+ammonia*ammonia_price","元/年")
        elif code == "RS-9":
            areas(["urban","forest"])
            for key,label,value,unit in [("urban_ratio","城市绿地临路比例",.05,"无量纲"),("forest_ratio","森林临路比例",.01,"无量纲"),("width","绿带平均宽度",20,"米"),("height","绿带高度",3,"米"),("barrier_price","声屏障造价",900,"元/平方米")]:
                inp(key,label,value,unit)
            step("length","临路绿带长度","(area_urban*10000*urban_ratio+area_forest*10000*forest_ratio)/width","米")
            step("barrier_area","等效屏障面积","length*height","平方米")
            step("value","噪声削减价值","barrier_area*barrier_price","元/年")
        elif code == "RS-10":
            areas(["garden"])
            for key,label,value,unit in [("insect_ratio","虫媒作物比例",.6,"无量纲"),("yield_per_area","单位面积产量",15000,"千克/公顷"),("crop_price","作物价格",6,"元/千克"),("pollination_share","授粉贡献率",.25,"无量纲")]:
                inp(key,label,value,unit)
            step("crop_area","虫媒作物面积","area_garden*insect_ratio","公顷")
            step("crop_yield","虫媒作物产量","crop_area*yield_per_area","千克/年")
            step("value","授粉价值","crop_yield*crop_price*pollination_share","元/年")
        else:
            raise ValueError("该指标没有可复核的完整计算输入")
        computation = calculate(inputs,steps,"按报告参数复核"+baseline["name"],"海淀区 · 2025年 · 报告原有范围")
        interpretations = INTERPRETATIONS.get(code,[]).copy()
        if code == "RS-4":
            interpretations += INTERPRETATIONS["RS-3"]
        return self._finish(baseline,computation,overrides,interpretations)

    def _aggregate(self, baseline, overrides):
        components = [self.recalculate(REPORT_DATASET+f":RS-{n}",overrides if n==3 else None) for n in range(1,11)]
        inputs = {f"component_{i}": {"label":c["baseline"]["name"],"value":c["result"]["value"],"unit":"元/年","origin":"source",
                                      "basis":"本次按报告参数复算，详细步骤见components中对应result_id："+c["result_id"]}
                  for i,c in enumerate(components,1)}
        steps=[{"name":"regulation_total","label":"调节服务十项复核合计","expression":"+".join(inputs),"unit":"元/年"}]
        referenced = []
        if baseline["indicator_id"] == "GEP":
            for key,code in [("supply","SUPPLY"),("culture","CULTURE")]:
                item=self.get_result(REPORT_DATASET+":"+code)
                referenced.append(self._calculation_item(item))
                inputs[key]={"label":item["name"]+"（直接引用报告，未独立复算）","value":item["value"],"unit":"元/年","origin":"source","basis":item["source_refs"][0]["location"]+"，底层明细未完整提供"}
            steps.append({"name":"total","label":"调节复核值加供给及文化报告引用值","expression":"regulation_total+supply+culture","unit":"元/年"})
        computation=calculate(inputs,steps,"核对报告合计（不混入其他版本或独立情景）","海淀区 · 2025年 · 报告指标清单")
        output=self._finish(baseline,computation,overrides,[x for c in components for x in c["interpretations"]])
        output["components"]=components
        computed = [self._calculation_item(c["baseline"], c["result"]) for c in components]
        label = "情景计算" if overrides else "组合计算" if referenced else "本次计算"
        output["title"] = baseline["name"] + " · " + label
        output["calculation_summary"] = {
            "label": label, "computed_count": len(computed), "referenced_count": len(referenced),
            "computed_items": computed, "referenced_items": referenced,
            "notice": ("已计算10项调节服务；供给、文化两类沿用已有统计值参与汇总，未独立重算。"
                       if referenced else "已逐项计算10项调节服务，并按同一地区、年度与口径汇总。"),
        }
        if baseline["indicator_id"] == "GEP":
            output["verification"]["arithmetic"]="partial_reconstruction"
            output["verification"]["label"]="部分复算与报告引用汇总 · 未业务确认"
        return output
