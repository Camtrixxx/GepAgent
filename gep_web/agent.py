"""Thin nanobot adapter: one runtime, real tool events, no second HTTP server.

The model still reaches accounting exclusively through the existing GEP MCP tools.
Only public progress and tool activity reach the browser; internal reasoning is omitted.
"""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import replace
import json
import logging
import os
import re
import shutil
from pathlib import Path
from time import monotonic
from typing import Awaitable, Callable
from urllib.parse import urlsplit

log = logging.getLogger(__name__)
PROJECT = Path(__file__).resolve().parent.parent
_provider_observer: ContextVar[Callable | None] = ContextVar("gep_provider_observer", default=None)

# A browser session can create its own analysis, but cannot change the shared
# accounting baseline. New MCP tools require an explicit review before exposure.
WEB_TOOLS = {"web_search", "web_fetch"} | {
    "mcp_gep_" + name for name in (
        "query_results", "get_result", "recalculate_result", "compare_results", "prepare_report",
        "list_subjects", "get_subject_method", "get_reference_table", "plan_subject",
        "search_standard", "snapshot_url", "read_snapshot", "calculate",
        "get_xuannv_parameters", "analyze_xuannv", "compute_subject", "what_if", "get_graph",
    )
}


def _prepare_public_workspace(root: Path) -> Path:
    """Keep browser personas and skills separate from the operator's CLI home."""
    private_root = root / "workbench"
    private_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    private_root.chmod(0o700)
    workspace = private_root / "agent_workspace"
    skill = workspace / "skills" / "gep-accounting"
    skill.mkdir(parents=True, exist_ok=True)
    # This is a dedicated, application-owned workspace. Never copy USER.md,
    # personal bootstrap instructions, memory journals or prior conversations.
    for source, target in ((PROJECT / "deploy/SOUL.md", workspace / "SOUL.md"),
                           (PROJECT / "skills/gep-accounting/SKILL.md", skill / "SKILL.md")):
        shutil.copyfile(source, target)
    return workspace


def _isolate_public_context(loop) -> None:
    """Allow per-session checkpoints, never a shared visitor memory journal."""
    context = loop.context
    # The pinned framework's loader enumerates bootstrap files explicitly; its
    # BOOTSTRAP_FILES class constant does not control actual loading.
    product_identity = (PROJECT / "deploy/SOUL.md").read_text()
    context._load_bootstrap_files = lambda workspace=None: "## SOUL.md\n\n" + product_identity
    skills = getattr(context, "skills", None)
    if skills is not None and hasattr(skills, "_discover_skills"):
        # The operator can install personal plugins or always-on skills for the
        # CLI. Only the reviewed product policy belongs in public chat context.
        policy = PROJECT / "skills/gep-accounting/SKILL.md"
        skills._discover_skills = lambda: [{"name": "gep-accounting", "path": str(policy), "source": "workspace"}]
    memory = getattr(context, "memory", None)
    if memory is None:
        return
    # Consolidator holds this same MemoryStore instance. Its session summary is
    # still returned to SessionManager, while cross-session journal writes stop.
    memory.read_memory = lambda: ""
    memory._append_history_record = lambda *args, **kwargs: 0

    def no_shared_memory(*args, **kwargs):
        raise RuntimeError("公开工作台不能改写跨会话记忆或产品身份")

    for name in ("write_memory", "write_soul", "write_user"):
        setattr(memory, name, no_shared_memory)


def _public_sources(items) -> list[dict]:
    fields = {"source_id", "title", "location", "locator", "quote", "sha256", "hash_scope", "url"}
    return [{k: v for k, v in item.items() if k in fields} for item in (items or []) if isinstance(item, dict)]


def _public_result(result: dict) -> dict:
    fields = {"id", "dataset_id", "indicator_id", "name", "group", "region", "year", "kind",
              "value", "unit", "display_value", "display_unit", "physical", "method", "limitations",
              "verification", "included_in", "coverage", "version", "price_basis", "boundary_version",
              "price_base_year", "dataset_version", "can_recalculate", "scenario_parameters",
              "metric_label", "supplements_result_id", "role"}
    out = {k: v for k, v in result.items() if k in fields}
    out["source_refs"] = _public_sources(result.get("source_refs"))
    if result.get("supplementary_results"):
        out["supplementary_results"] = [_public_result(item) for item in result["supplementary_results"]]
    return out


def _public_calculation_summary(summary) -> dict:
    if not isinstance(summary, dict):
        return {}
    out = {k: summary[k] for k in ("label", "computed_count", "referenced_count", "notice") if k in summary}
    for key in ("computed_items", "referenced_items"):
        if key not in summary:
            continue
        out[key] = []
        for item in summary[key] or []:
            if not isinstance(item, dict):
                continue
            public = {k: item[k] for k in ("result_id", "name", "region", "year", "value", "unit", "kind") if k in item}
            if item.get("source_refs"):
                public["source_refs"] = _public_sources(item["source_refs"])
            out[key].append(public)
    return out


def _public_recalculation(result: dict) -> dict:
    out = {k: result[k] for k in ("kind", "formal", "result_id", "region", "year", "name", "title", "purpose",
                                 "scope", "method", "result", "limitations", "interpretations", "verification",
                                 "overrides", "notice", "delta", "comparison") if k in result}
    out["baseline"] = _public_result(result.get("baseline") or {})
    out["source_refs"] = _public_sources(result.get("source_refs"))
    if result.get("calculation_summary"):
        out["calculation_summary"] = _public_calculation_summary(result["calculation_summary"])
    fields = {"id", "name", "label", "value", "unit", "origin", "basis", "ref", "formula",
              "expression", "substituted", "scope", "source_refs"}
    for key in ("inputs", "steps"):
        items = result.get(key) or []
        if isinstance(items, dict):
            items = [{"name": name, **item} for name, item in items.items()]
        out[key] = [{k: v for k, v in item.items() if k in fields} for item in items]
    if result.get("components"):
        out["components"] = [_public_recalculation(item) for item in result["components"]]
    return out


def _recalculation_view(result: dict) -> dict:
    baseline = result.get("baseline") or {}
    scenario = result.get("kind") == "scenario"
    statistical = result.get("kind") == "statistical_aggregation"
    summary = _public_calculation_summary(result.get("calculation_summary"))
    label = summary.get("label") or ("情景计算" if scenario else "本次计算")
    return {"kind": "statistical_aggregation" if statistical else "scenario" if scenario else "report_recalculation",
            "title": result.get("title") or (baseline.get("name") or "生态价值") + " · " + label,
            "purpose": "使用已登记输入执行计算，完整步骤与数据依据保留。",
            "scope": result.get("scope") if statistical else " · ".join(str(x) for x in (baseline.get("region"), baseline.get("year")) if x is not None),
            "method": "核对四行业公开统计值之和，非GEP净贡献" if statistical else "按已有参数逐项计算" if not summary.get("referenced_count") else "逐项计算并与已有统计值汇总",
            "notice": "；".join(["计算结果待业务核对。", *(result.get("limitations") or [])]),
            "calculation_summary": summary,
            "result": result.get("result"), "inputs": result.get("inputs") or [],
            "steps": result.get("steps") or [], "trace_text": ""}


def accounting_instructions() -> str:
    # Canonical policy for diagnostics; the native always-skill loader injects
    # this once in system context, never into each persisted user message.
    return (PROJECT / "skills/gep-accounting/SKILL.md").read_text().split("---", 2)[-1].strip()


def _model_tool_result(name: str, result):
    """Project model context only; the original tool event remains the audit record.

    The framework offloads long results to a local file. Public chat cannot read
    arbitrary files, so that fallback made full-GEP calculations inaccessible to
    the model. Keep structured arithmetic and use explicit, callable drill-downs
    for aggregate components instead of an unreadable file reference.
    """
    if not name.startswith("mcp_gep_") or not isinstance(result, str) or getattr(result, "is_error", False):
        return result
    try:
        data = json.loads(result)
    except (ValueError, TypeError):
        return result
    if not isinstance(data, (dict, list)):
        return result
    if isinstance(data, dict) and data.get("error"):
        return result
    if (name == "mcp_gep_query_results" and isinstance(data, dict)
            and len(json.dumps(data, ensure_ascii=False, separators=(",", ":"))) > 15000):
        # Broad catalog discovery must remain usable as datasets grow. Detailed
        # references and restrictions remain available by the actual result ID.
        fields = {"id", "dataset_id", "indicator_id", "name", "kind", "value", "unit",
                  "region", "year", "can_recalculate", "verification", "included_in", "role",
                  "metric_label", "supplements_result_id", "source_refs"}
        rows = data.get("results", [])
        data["results"] = [{k: v for k, v in row.items() if k in fields} for row in data.get("results", [])]
        for compact, row in zip(data["results"], rows):
            if row.get("supplementary_results"):
                compact["supplementary_result_ids"] = [item["id"] for item in row["supplementary_results"]]
        data["datasets"] = [{k: v for k, v in d.items() if k in {
            "id", "title", "region", "year", "kind", "is_supplement", "limitations", "price_basis"}}
            for d in data.get("datasets", [])]
        data["detail_notice"] = "本列表仅定位数值和真实编号；解释来源、适用范围或实物量前用get_result读取完整依据。统计参考不等于GEP净贡献，不能跨版本累加。"
    if name in {"mcp_gep_recalculate_result", "mcp_gep_calculate", "mcp_gep_what_if", "mcp_gep_compute_subject"} and isinstance(data, dict):
        if data.get("steps"):
            data.pop("trace_text", None)  # Same arithmetic is already structured.
        if name == "mcp_gep_recalculate_result" and data.get("kind") == "statistical_aggregation":
            # One set of full source excerpts at the top describes every input.
            # Do not repeat the same files and quotations in each reference item.
            baseline = data.get("baseline") or {}
            baseline.pop("sources", None)
            baseline.pop("source_refs", None)
            for item in (data.get("calculation_summary") or {}).get("referenced_items", []):
                item["source_refs"] = [{k: ref[k] for k in ("source_id", "location", "url") if k in ref}
                                       for ref in item.get("source_refs") or []]
            data["source_detail_notice"] = "顶层source_refs保留本次汇总各项的完整来源原文与文件指纹；分项未独立测算生态贡献。"
        if (name == "mcp_gep_recalculate_result" and data.get("components")
                and all(isinstance(c, dict) and "baseline" in c for c in data["components"])):
            components = []
            for component in data["components"]:
                baseline = component.get("baseline") or {}
                summary = {k: component[k] for k in (
                    "result_id", "kind", "result", "verification", "limitations", "interpretations", "comparison"
                ) if k in component}
                summary.update(name=baseline.get("name"), report_value=baseline.get("value"),
                               report_unit=baseline.get("unit"))
                if component.get("overrides"):
                    summary["overrides"] = component["overrides"]
                # References share a source and URL; group locations without
                # turning a system interpretation into a quotation.
                grouped = {}
                for ref in component.get("source_refs") or []:
                    key = (ref.get("source_id"), ref.get("url"))
                    entry = grouped.setdefault(key, {"source_id": key[0], "locations": []})
                    if key[1]:
                        entry["url"] = key[1]
                    location = ref.get("location")
                    if location and location not in entry["locations"]:
                        entry["locations"].append(location)
                summary["source_refs"] = list(grouped.values())
                components.append(summary)
            data["components"] = components
            summary = data.get("calculation_summary")
            if isinstance(summary, dict):
                # These executed items are already present, with values and
                # provenance, in components. Keep coverage without duplicating
                # the entire list and exceeding the framework's 16K boundary.
                summary.pop("computed_items", None)
                summary["computed_items_location"] = "components"
                for item in summary.get("referenced_items") or []:
                    if isinstance(item, dict) and item.get("source_refs"):
                        item["source_refs"] = [
                            {k: ref[k] for k in ("source_id", "location", "url") if k in ref}
                            for ref in item["source_refs"] if isinstance(ref, dict)
                        ]
            data["component_detail_notice"] = (
                "分项列表保留原值、复算值、核查状态、限制和来源位置。分项完整输入、代入步骤及原文摘录已保存在本次调用记录；"
                "需要在回答中展开某项时，用该result_id调用recalculate_result；原报告详情用get_result。"
                "本对象顶层inputs/steps为完整汇总过程，不能把分项摘要称为已展示完整分项推导。"
            )
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _install_model_result_projection(loop) -> None:
    """Use the pinned runner's model boundary, after raw tool events are emitted."""
    governor = getattr(getattr(loop, "runner", None), "context_governor", None)
    if governor is None:  # Minimal test doubles need no model-context adapter.
        return
    normalize = governor.normalize_tool_result

    def project(config, call_id, name, result):
        return normalize(config, call_id, name, _model_tool_result(name, result))

    governor.normalize_tool_result = project


def _provider_failure(response=None, *, text: str = "") -> dict:
    """Classify provider failures without returning raw errors or credentials."""
    kind = str(getattr(response, "error_kind", "") or "").lower()
    status = getattr(response, "error_status_code", None)
    semantic = " ".join(str(getattr(response, key, "") or "") for key in ("error_type", "error_code")).lower()
    detail = (text or str(getattr(response, "content", "") or "")).lower()[:4000]
    category = "unknown"
    if kind == "billing" or any(x in semantic for x in ("insufficient_quota", "insufficient_balance", "arrearage")) or status == 402:
        category = "billing"
    elif kind in {"authentication", "oauth_auth_required"} or status == 401 or any(
            x in semantic for x in ("invalid_api_key", "invalid_authentication", "authentication_error")):
        category = "authentication"
    elif kind in {"timeout", "connection"}:
        category = kind
    elif status == 429 or kind == "rate_limit" or "rate_limit" in semantic:
        category = "rate_limit"
    elif (kind in {"server", "server_error"} or "engine_overloaded" in semantic
          or (isinstance(status, int) and status >= 500)):
        category = "server"
    elif kind in {"context_window_exceeded", "invalid_request"} or status in {400, 403, 404, 422}:
        category = "request"
    else:
        # Legacy direct-call responses contain only a short provider error string.
        # Prefer structured metadata above; this fallback only classifies it.
        detail = semantic + " " + detail
        if any(x in detail for x in ("engine_overloaded", "overloaded", "server_error", "service unavailable")):
            category = "server"
        elif any(x in detail for x in ("insufficient_quota", "insufficient_balance", "arrearage")):
            category = "billing"
        elif any(x in detail for x in ("invalid_api_key", "invalid_authentication", "authentication_error")):
            category = "authentication"
        elif any(x in detail for x in ("rate_limit", "rate limit", "too many requests")):
            category = "rate_limit"
        elif any(x in detail for x in ("timeout", "timed out")):
            category = "timeout"
        elif any(x in detail for x in ("connection error", "connection refused", "connection_error", "connecterror")):
            category = "connection"
    messages = {
        "server": "模型服务当前繁忙，本次未能完成回答。请稍后重试。",
        "rate_limit": "模型服务当前请求较多，暂时限流。请稍后重试。",
        "timeout": "模型服务响应超时，本次未能完成回答。请稍后重试。",
        "connection": "暂时无法连接模型服务。请稍后重试；如持续出现，请联系维护者检查网络连接。",
        "authentication": "模型服务认证失败，请联系维护者检查访问凭据后重试。",
        "billing": "模型服务额度不足，请联系维护者处理后重试。",
        "request": "模型服务未接受本次请求，请重试或联系维护者检查请求配置。",
        "unknown": "模型服务暂时未能完成回答。请稍后重试；如持续出现，请联系维护者检查服务状态。",
    }
    if kind == "context_window_exceeded":
        messages["request"] = "当前对话内容超过模型可处理的范围，请新建对话后重试。"
    return {"type": "error", "category": category,
            "retryable": category not in {"authentication", "billing", "request"}, "message": messages[category]}


def _provider_outcome_hook():
    from nanobot.agent.hook import AgentHook

    class Outcome(AgentHook):
        failure = None
        observed = False

        async def after_iteration(self, context):
            response = context.response
            self.observed = response is not None
            self.failure = (_provider_failure(response) if response is not None
                            and response.finish_reason == "error" else None)

    return Outcome()


def _install_provider_notifications(loop) -> None:
    """Expose native retry status at this runtime's per-request model boundary."""
    governor = getattr(getattr(loop, "runner", None), "context_governor", None)
    if governor is None:
        return
    prepare = governor.prepare_request

    async def prepare_with_notifications(*args, **kwargs):
        messages, context = await prepare(*args, **kwargs)
        observer = _provider_observer.get()
        if observer is None:
            return messages, context
        from nanobot.events import EventSink, RetryStatusEvent
        from nanobot.providers.base import ProviderCallContext
        context = context or ProviderCallContext()
        original = context.events

        async def publish(event):
            if isinstance(event, RetryStatusEvent):
                await observer(event)
            if original.publish is not None:
                await original.publish(event)

        def accepts(event_type):
            return issubclass(event_type, RetryStatusEvent) or original.accepts(event_type)

        return messages, replace(context, events=EventSink(publish, accepts))

    governor.prepare_request = prepare_with_notifications


def source_links(result, url: str = "") -> list[dict]:
    """Extract actual links from nanobot search results, retaining readable titles."""
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
    links, seen = [], set()
    previous = ""
    for line in [url, *text.splitlines()]:
        for match in re.finditer(r"https?://[^\s<>\"\\]+", line):
            address = match.group().rstrip(".,;，。；)]}")
            if address in seen:
                continue
            seen.add(address)
            host = urlsplit(address).hostname
            if not host:
                continue
            title = re.sub(r"^\d+[.)]\s*", "", previous).strip()[:160]
            links.append({"url": address, "title": title if title and not title.startswith(("http", "{")) else host})
            if len(links) >= 12:
                return links
        previous = line.strip()
    return links


def calculation_view(name: str, args: dict, result: dict) -> dict:
    """Public, per-call arithmetic record; never look up a different database result."""
    auxiliary = name == "mcp_gep_calculate"
    headline = result.get("result" if auxiliary or name.endswith("what_if") else "headline") or {}
    usable = auxiliary or headline.get("kind") in {"computed", "partial"}
    inputs = {}
    if auxiliary:
        for key, item in (result.get("inputs") or {}).items():
            inputs[key] = {"name": key, **{k: item[k] for k in ("label", "value", "unit", "origin", "basis") if k in item}}
    else:
        for step in result.get("steps") or []:
            for item in step.get("inputs") or []:
                if item.get("kind") == "param":
                    inputs[item["param_key"]] = {
                        "name": item.get("label"), "label": item.get("name"),
                        "value": item.get("value"), "unit": item.get("unit"),
                        "basis": item.get("source", ""),
                    }
    fields = ("id", "name", "label", "ref", "unit", "formula", "expression", "substituted", "value")
    steps = []
    for raw in (result.get("steps") or []) if usable else []:
        step = {k: raw[k] for k in fields if k in raw}
        if raw.get("partial"):
            step["partial"] = {k: raw["partial"][k] for k in ("value", "covers", "substituted") if k in raw["partial"]}
        if "terms" in raw:
            step["terms"] = [{k: t[k] for k in ("member", "substituted", "value") if k in t} for t in raw["terms"]]
        steps.append(step)
    title = "辅助计算" if auxiliary else (result.get("name") or "生态价值") + (" · 试算" if name.endswith("what_if") else " · 核算")
    scope = result.get("scope") if auxiliary else " · ".join(str(x) for x in (
        result.get("region") or args.get("region"), result.get("year") or args.get("year")) if x)
    notice = ("辅助计算，输入数据和单位尚未审核。" if auxiliary else
              result.get("notice") or ("试算值，未计入已审核结果。" if name.endswith("what_if") else ""))
    if not usable:
        notice = "资料尚不完整，本次没有可报告的科目金额。缺失数据没有按零处理。"
    elif headline.get("kind") == "partial":
        notice = "仅含" + "、".join(headline.get("covers") or []) + "；这是已知部分的结果。" + notice
    return {"kind": "auxiliary" if auxiliary else "trial" if name.endswith("what_if") else "accounted",
            **{k: result[k] for k in ("calculation_id", "supersedes_calculation_id", "correction_reason",
                                     "applied_correction_reason", "review_status", "superseded_by", "correction_notice")
               if auxiliary and k in result},
            "title": title, "purpose": result.get("purpose") or args.get("purpose") or "",
            "scope": scope or "", "method": result.get("method_name") or result.get("method") or args.get("method_id") or "",
            "notice": notice, "result": headline if usable else None,
            "inputs": list(inputs.values()), "steps": steps,
            "trace_text": str(result.get("trace_text") or "") if usable and not steps else ""}


def activity(event: dict) -> dict:
    name = event.get("name", "")
    args = event.get("arguments") or {}
    label, kind = "处理资料", "tool"
    if name in {"mcp_gep_query_results", "mcp_gep_get_result"}:
        label, kind = ("查阅年度成果" if name.endswith("query_results") else "查看结果依据"), "read"
    elif name == "mcp_gep_recalculate_result":
        label, kind = "计算生态价值", "calculate"
    elif name == "mcp_gep_compare_results":
        label, kind = "比较两个时期", "calculate"
    elif "search" in name and "standard" not in name:
        label, kind = "搜索网页", "search"
    elif "snapshot_url" in name or "read_snapshot" in name or "web_fetch" in name:
        label, kind = "阅读网页", "read"
    elif "search_standard" in name or "reference_table" in name:
        label, kind = "查阅核算依据", "read"
    elif name == "mcp_gep_get_xuannv_parameters":
        label, kind = "读取玄女遥感成果", "read"
    elif name == "mcp_gep_analyze_xuannv":
        label = {"area": "统计所选区域", "predict": "运行玄女地物分类", "similarity": "寻找相似地块",
                 "soil": "逐像元计算土壤保持"}.get(args.get("operation", "area"), "分析玄女遥感数据")
        kind = "read"
    elif "submit_evidence" in name:
        label, kind = "核对数据与来源", "check"
    elif name == "mcp_gep_calculate":
        label, kind = "辅助计算与估算", "calculate"
    elif "compute_subject" in name or "what_if" in name:
        label, kind = "计算生态价值", "calculate"
    elif "plan_subject" in name or "get_subject_method" in name:
        label, kind = "整理计算方法", "plan"
    elif "mark_missing" in name:
        label, kind = "记录待补充资料", "check"
    phase = event.get("phase", "start")
    detail = str(args.get("query") or args.get("url") or "")[:300]
    if not detail and args.get("code"):
        from gep_core.kb import load
        kb = load()
        detail = kb.subjects.get(args["code"], {}).get("name", "整理核算资料")
        if args.get("param_key"):
            spec = kb.spec_for_key(args["code"], args["param_key"])
            if spec:
                detail = spec[2]["name"] + (f"（{spec[3]}）" if spec[3] else "")
    links = source_links(event.get("result") or "", args.get("url", "")) if kind in {"search", "read"} else []
    # Transport success does not mean that accounting accepted the evidence.
    result = event.get("result")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except (ValueError, TypeError):
            pass
    if phase == "end" and isinstance(result, dict) and result.get("error"):
        phase = "error"
    search_note = None
    if kind == "search" and phase == "error":
        # Show the reason without exposing provider exceptions, proxy addresses
        # or credentials. Older saved tool errors may only have plain text.
        error_code = event.get("error_code") or (result.get("error") if isinstance(result, dict) else None)
        error_text = str(event.get("error") or result or "")
        if error_code == "SEARCH_TIMEOUT" or re.search(r"timeout|超时", error_text, re.I):
            search_note = "搜索服务响应超时，本次没有取得结果。"
        elif error_code == "SEARCH_BUDGET" or "检索预算" in error_text:
            search_note = "本轮搜索已达到上限，先整理已取得的资料。"
        elif error_code == "SEARCH_EMPTY":
            search_note = "本次查询没有返回可用网页，可换关键词或来源继续。"
        else:
            search_note = "搜索服务本次未返回可用结果；不代表相关资料不存在。"
        links = []
    calculation = None
    remote_sensing = None
    query_result = None
    recalculation = None
    comparison = None
    report_request = None
    if name in {"mcp_gep_query_results", "mcp_gep_get_result", "mcp_gep_recalculate_result", "mcp_gep_compare_results"}:
        detail = str(args.get("query") or args.get("result_id") or "核对地区、年份与成果版本")[:300]
        if phase == "end" and isinstance(result, dict):
            if name == "mcp_gep_query_results":
                query_result = {k: result[k] for k in ("region", "year", "notice", "spatial_references") if k in result}
                query_result["results"] = [_public_result(r) for r in result.get("results", [])]
                detail = f"找到 {len(query_result['results'])} 项成果；保留原始口径和核查状态。"
                links = source_links([r["source_refs"] for r in query_result["results"]])
            elif name == "mcp_gep_get_result":
                query_result = {"results": [_public_result(result)]}
                detail = str(result.get("name") or "成果") + "；已读取原文位置、方法和限制。"
                links = source_links(query_result["results"][0]["source_refs"])
            elif name == "mcp_gep_recalculate_result":
                recalculation = _public_recalculation(result)
                calculation = _recalculation_view(recalculation)
                if result.get("kind") == "statistical_aggregation":
                    label = "核对统计合计"
                detail = calculation["title"] + "；步骤与依据已保存。"
                links = source_links(recalculation["source_refs"])
            else:
                comparison = {k: result[k] for k in ("comparable", "reasons", "delta", "notice") if k in result}
                comparison.update(left=_public_result(result.get("left") or {}), right=_public_result(result.get("right") or {}),
                                  source_refs=_public_sources(result.get("source_refs")))
                detail = "已核对口径并计算差异。" if comparison.get("comparable") else "两项成果不能直接比较；已记录原因。"
                links = source_links(comparison["source_refs"])
        elif phase == "error":
            detail = str(result.get("message") or "成果查询或计算未完成。")[:400] if isinstance(result, dict) else "成果查询或计算未完成。"
            links = []
    if name == "mcp_gep_prepare_report":
        label, kind = "准备可下载简报", "report"
        detail = str(args.get("title") or "生态价值简报")[:120]
        if phase == "end" and isinstance(result, dict) and result.get("kind") == "report_request":
            report_request = {k: result[k] for k in ("kind", "result_ids", "title", "format", "include_conversation", "notice") if k in result}
            detail = result.get("notice") or "资料已准备，回答完成后由工作台生成文档。"
        elif phase == "error":
            detail = str(result.get("message") or "简报资料未准备完成。")[:400] if isinstance(result, dict) else "简报资料未准备完成。"
    if name == "mcp_gep_analyze_xuannv":
        detail = "读取实际栅格并核对范围、时段和数据版本"
        if phase == "end" and isinstance(result, dict):
            if result.get("inference", {}).get("cache_read"):
                label = "读取模型复算结果"
            coverage = result.get("coverage") or {}
            detail = coverage.get("scope", "海淀遥感分析")
            if result.get("areas"):
                detail += "；" + "、".join(f"{a.get('name')} {a.get('horizontal_area_hm2')} 公顷" for a in result["areas"])
            detail += "；结果未审核。"
            links = source_links(result.get("source_url", ""))
            remote_sensing = {k: result[k] for k in ("mode", "image", "coverage", "notice", "record_url", "matches", "pixel_examples", "pixel_examples_notice") if k in result}
            remote_sensing["areas"] = [{k: a[k] for k in ("name", "horizontal_area_hm2", "pixel_count") if k in a}
                                       for a in result.get("areas", [])]
            if result.get("calculation"):
                calculation = calculation_view("mcp_gep_calculate", {}, result["calculation"])
        elif phase == "error":
            detail = str(result.get("message") or "遥感分析未完成。")[:400] if isinstance(result, dict) else "遥感分析未完成。"
            links = []
    if name == "mcp_gep_get_xuannv_parameters":
        detail = "核对海淀遥感分类成果、观测时段与水平面积"
        if phase == "end" and isinstance(result, dict):
            areas = result.get("areas") or []
            detail = "；".join(f"{a.get('name')} {a.get('horizontal_area_hm2')} 公顷（水平面积）" for a in areas)
            detail += "；影像2025-12至2026-05，仅作未审核试算依据。"
            links = source_links(result.get("source_url", ""))
        elif phase == "error":
            detail = str(result.get("message") or "玄女成果暂时无法读取。")[:400] if isinstance(result, dict) else "玄女成果暂时无法读取。"
            links = []
    if name == "mcp_gep_calculate":
        detail = str(args.get("purpose") or "数值推导与单位换算")[:300]
        if phase == "end" and isinstance(result, dict):
            purpose = str(result.get("purpose") or args.get("purpose") or "数值推导")[:1000]
            detail = f"辅助计算（未审核）：{purpose}"
            links = source_links(result.get("inputs") or {})
    elif name in {"mcp_gep_what_if", "mcp_gep_compute_subject"} and phase == "end" and isinstance(result, dict):
        headline = result.get("result" if name.endswith("what_if") else "headline") or {}
        if headline.get("kind") in {"computed", "partial"}:
            tag = "试算" if name.endswith("what_if") else "核算"
            scope = "；仅含" + "、".join(headline.get("covers") or []) if headline.get("kind") == "partial" else ""
            detail = f"{tag}：{headline.get('value')} 元/年{scope}"
        else:
            detail = "本次没有可报告的科目金额；需要补查资料、选择适用方法或说明估算依据。"
    if name in {"mcp_gep_calculate", "mcp_gep_what_if", "mcp_gep_compute_subject"} and phase == "end" and isinstance(result, dict):
        calculation = calculation_view(name, args, result)
    return {"type": "activity", "id": str(event.get("call_id") or name), "label": label,
            "kind": kind, "state": {"start": "running", "end": "done"}.get(phase, "error"),
            "detail": detail, "links": links, "subject": args.get("code"),
            **({"note": search_note} if search_note else {}),
            **({"query_result": query_result} if query_result is not None else {}),
            **({"recalculation": recalculation} if recalculation else {}),
            **({"comparison": comparison} if comparison else {}),
            **({"report_request": report_request} if report_request else {}),
            **({"remote_sensing": remote_sensing} if remote_sensing else {}),
            **({"calculation": calculation} if calculation else {})}


class AgentRuntime:
    def __init__(self):
        self.config_path = Path(os.environ.get("GEP_CONFIG", PROJECT / ".nanobot-gep/config.json"))
        self.loop = None
        self.mcp = None
        self._lock = asyncio.Lock()

    @property
    def status(self) -> str:
        return "ready" if self.loop else ("idle" if self.config_path.is_file() else "unconfigured")

    async def start(self):
        async with self._lock:
            if self.loop:
                return self.loop
            if not self.config_path.is_file():
                raise RuntimeError("尚未配置智能体，请先运行 scripts/setup_instance.sh。")
            from nanobot.agent.loop import AgentLoop
            from nanobot.agent.tools.mcp import MCPProvider
            from nanobot.agent.tools.registry import ToolRegistry
            from nanobot.config.home import set_home_path
            from nanobot.config.loader import load_config, resolve_config_env_vars, set_config_path
            from nanobot.session.manager import SessionManager

            set_home_path(self.config_path.parent)
            set_config_path(self.config_path)
            config = resolve_config_env_vars(load_config(self.config_path))
            data_root = Path(os.environ.get("GEP_DATA", PROJECT / "data")).resolve()
            config.agents.defaults.workspace = str(_prepare_public_workspace(data_root))
            config.agents.defaults.dream.enabled = False
            config.agents.defaults.unified_session = False
            # The browser assistant needs search, source reading and GEP tools only.
            config.tools.exec.enable = False
            config.tools.file.enable = False
            config.tools.cli_apps.enable = False
            # Both entry points must use exactly the same evidence database.
            if "gep" in config.tools.mcp_servers:
                server = config.tools.mcp_servers["gep"]
                server.env = {**server.env, "GEP_DATA": str(data_root),
                              "GEP_AGENT_READ_ONLY": "1"}
                for key in ("GEP_XUANNV_ROOT", "GEP_XUANNV_PYTHON"):
                    if os.environ.get(key):
                        path = Path(os.environ[key]).expanduser()
                        server.env[key] = str(path.resolve() if key.endswith("ROOT") else path.absolute())
            tools = ToolRegistry()
            loop = AgentLoop.from_config(config, tool_registry=tools, session_manager=SessionManager(
                config.workspace_path, sessions_root=data_root / "workbench" / "sessions"))
            _isolate_public_context(loop)
            _install_model_result_projection(loop)
            _install_provider_notifications(loop)
            search = tools.get("web_search")
            if search is not None:
                from .search import RegionalSearchTool
                tools.register(RegionalSearchTool(search, config.network.proxy or None))
            mcp = MCPProvider.from_config(config, tools)
            try:
                if "gep-accounting" not in loop.context.skills.get_always_skills():
                    raise RuntimeError("未加载核算规则，请运行 scripts/setup_instance.sh 并检查实例工作区。")
                await mcp.connect()
                if "gep" not in mcp.connected_server_names:
                    raise RuntimeError("核算工具暂时未连接，请检查智能体配置后重试。")
                for name in tools.tool_names:
                    if name not in WEB_TOOLS:
                        tools.unregister(name)
            except BaseException:
                try:
                    await loop.aclose()
                finally:
                    await mcp.aclose()
                raise
            self.loop, self.mcp = loop, mcp
            return loop

    async def aclose(self):
        if self.loop:
            try:
                await self.loop.aclose()
            finally:
                await self.mcp.aclose()
                self.loop = self.mcp = None

    async def events(self, message: str, session_id: str, region: str, year: int, *,
                     on_tool_event: Callable[[dict], Awaitable[None]] | None = None):
        """Own each run until completion/disconnect; heartbeat during long searches."""
        queue = asyncio.Queue(maxsize=128)
        thinking = False
        saw_tools = False
        answering = False
        tool_starts = {}
        completed_tools = False

        async def progress(content, *, tool_events=None, reasoning=False, reasoning_end=False, **kw):
            nonlocal thinking, saw_tools, answering, completed_tools
            if reasoning:
                if not thinking:
                    thinking = True
                    await queue.put({"type": "status", "text": "正在分析已取得的资料…" if saw_tools else "正在分析问题…"})
                return
            if reasoning_end:
                thinking = False
                return
            for event in tool_events or []:
                thinking = False
                saw_tools = True
                answering = False
                public = activity(event)
                if public.get("state") == "done":
                    completed_tools = True
                call_id = str(event.get("call_id") or event.get("name", ""))
                if event.get("phase") == "start":
                    tool_starts[call_id] = monotonic()
                elif call_id in tool_starts:
                    public["duration_seconds"] = round(max(0.0, monotonic() - tool_starts.pop(call_id)), 3)
                if event.get("name") == "web_search" and event.get("phase") in {"end", "error"}:
                    from .search import research_budget
                    budget = research_budget.get() or {}
                    timings = budget.get("search_timings", [])
                    query = (event.get("arguments") or {}).get("query")
                    for i, measured in enumerate(timings):
                        if measured.get("query") == query:
                            public["duration_seconds"] = timings.pop(i)["seconds"]
                            if measured.get("reused"):
                                public["reused"] = True
                                public["note"] = "复用本轮已查到的网页，未重复访问搜索服务。"
                            break
                if on_tool_event is not None:
                    # Trusted, request-owned audit callback. Raw tool data never
                    # enters SSE; reasoning callbacks return above this block.
                    await on_tool_event({**event, **{k: public[k] for k in ("duration_seconds", "reused") if k in public}})
                await queue.put(public)
            if content and not tool_events:
                await queue.put({"type": "status", "text": content[:500]})

        async def delta(text):
            nonlocal answering
            if text and not answering:
                answering = True
                await queue.put({"type": "status", "text": "正在生成回答…"})
            await queue.put({"type": "delta", "text": text})

        async def retry_progress(event):
            if event.state == "cleared" and event.attempt <= 1:
                return  # Initial marker for every healthy request, not a retry.
            category = event.error_kind if event.error_kind in {
                "server", "rate_limit", "timeout", "connection", "authentication", "billing", "request"
            } else "unknown"
            reason = {"server": "模型服务暂时繁忙", "rate_limit": "模型服务暂时限流", "timeout": "模型服务响应超时",
                      "connection": "模型服务连接暂时中断"}.get(category, "模型服务暂时未完成请求")
            if event.state == "waiting":
                attempt = event.attempt + 1
                total = f"/{event.max_attempts}" if event.max_attempts else ""
                text = f"{reason}，正在重试（第{attempt}{total}次请求）…"
            elif event.state == "recovered":
                text = "模型服务已恢复，继续整理回答…"
            elif event.state == "exhausted":
                text = f"{reason}，已尝试{event.attempt}次，本次停止等待。"
            else:
                text = "本次模型请求重试已结束。"
            await queue.put({"type": "status", "stage": "retry", "state": event.state,
                             "attempt": event.attempt, "max_attempts": event.max_attempts,
                             "category": category, "text": text})

        async def run():
            from .search import research_budget
            budget_token = research_budget.set({"used": 0, "limit": 8})
            observer_token = _provider_observer.set(retry_progress)
            try:
                async with asyncio.timeout(900):
                    loop = await self.start()
                    outcome = _provider_outcome_hook()
                    # Persist only the current scope and actual user input.
                    # The complete policy lives once in native system context;
                    # repeating it here used to add thousands of tokens per turn.
                    prompt = f"当前核算范围：{region}，{year} 年。\n\n用户问题：{message}"
                    response = await loop.process_direct(
                        content=prompt, session_key=f"api:{session_id}", channel="api", chat_id=session_id,
                        on_progress=progress, on_stream=delta, hooks=[outcome],
                    )
                    text = str(getattr(response, "content", response) or "")
                    if outcome.failure or (not outcome.observed and text.lstrip().startswith(("Error:", "Error calling LLM:"))):
                        failure = dict(outcome.failure or _provider_failure(text=text))
                        if completed_tools:
                            failure["message"] += "已经完成的查询和计算步骤仍保留在下方。"
                        await queue.put(failure)
                    elif not text.strip():
                        await queue.put({"type": "error", "message": "这次没有取得完整回答，请重试；已经完成的查询和计算步骤仍会保留。"})
                    else:
                        await queue.put({"type": "done", "text": text})
            except asyncio.CancelledError:
                raise
            except TimeoutError:
                await queue.put({"type": "error", "message": "这次查找用时较长，已停止。可以缩小问题范围后重试。"})
            except Exception:
                log.exception("GEP agent run failed")
                await queue.put({"type": "error", "message": "智能体暂时无法完成请求，请检查模型和核算工具连接后重试。"})
            finally:
                _provider_observer.reset(observer_token)
                research_budget.reset(budget_token)

        yield {"type": "status", "text": "正在处理你的问题…"}
        task = asyncio.create_task(run())

        def finished(_):
            # An internally cancelled provider/task can exit without placing a
            # terminal event. Wake the consumer instead of heartbeating forever.
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                pass  # The consumer checks task completion after draining it.

        task.add_done_callback(finished)
        try:
            while True:
                if task.done() and queue.empty():
                    yield {"type": "error", "message": "本次回答已中断，请重试；已经完成的步骤仍会保留。"}
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield {"type": "heartbeat"}
                    continue
                if event is None:
                    yield {"type": "error", "message": "本次回答已中断，请重试；已经完成的步骤仍会保留。"}
                    break
                yield event
                if event["type"] in {"done", "error"}:
                    break
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
