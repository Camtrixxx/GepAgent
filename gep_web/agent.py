"""Thin nanobot adapter: one runtime, real tool events, no second HTTP server.

The model still reaches accounting exclusively through the existing GEP MCP tools.
Only public progress and tool activity reach the browser; internal reasoning is omitted.
"""

from __future__ import annotations

import asyncio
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
              "price_base_year", "dataset_version", "can_recalculate", "scenario_parameters"}
    out = {k: v for k, v in result.items() if k in fields}
    out["source_refs"] = _public_sources(result.get("source_refs"))
    return out


def _public_recalculation(result: dict) -> dict:
    out = {k: result[k] for k in ("kind", "formal", "result_id", "region", "year", "name", "title", "purpose",
                                 "scope", "method", "result", "limitations", "interpretations", "verification",
                                 "overrides", "notice", "delta", "comparison") if k in result}
    out["baseline"] = _public_result(result.get("baseline") or {})
    out["source_refs"] = _public_sources(result.get("source_refs"))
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
    return {"kind": "scenario" if scenario else "report_recalculation",
            "title": (baseline.get("name") or "报告结果") + (" · 情景试算" if scenario else " · 报告复核"),
            "purpose": "按已记录的报告参数计算，不覆盖报告原值。",
            "scope": " · ".join(str(x) for x in (baseline.get("region"), baseline.get("year")) if x is not None),
            "method": "报告参数算术复核",
            "notice": "；".join(["算术复核不等于原始数据、方法适用性或业务审定通过。", *(result.get("limitations") or [])]),
            "result": result.get("result"), "inputs": result.get("inputs") or [],
            "steps": result.get("steps") or [], "trace_text": ""}


def accounting_instructions() -> str:
    # Canonical policy for diagnostics; the native always-skill loader injects
    # this once in system context, never into each persisted user message.
    return (PROJECT / "skills/gep-accounting/SKILL.md").read_text().split("---", 2)[-1].strip()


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
        label, kind = "复核报告计算", "calculate"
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
                detail = calculation["title"] + "；未覆盖报告原值。"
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

        async def progress(content, *, tool_events=None, reasoning=False, reasoning_end=False, **kw):
            nonlocal thinking, saw_tools, answering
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
                            break
                if on_tool_event is not None:
                    # Trusted, request-owned audit callback. Raw tool data never
                    # enters SSE; reasoning callbacks return above this block.
                    await on_tool_event({**event, **({"duration_seconds": public["duration_seconds"]}
                                                    if "duration_seconds" in public else {})})
                await queue.put(public)
            if content and not tool_events:
                await queue.put({"type": "status", "text": content[:500]})

        async def delta(text):
            nonlocal answering
            if text and not answering:
                answering = True
                await queue.put({"type": "status", "text": "正在生成回答…"})
            await queue.put({"type": "delta", "text": text})

        async def run():
            from .search import research_budget
            budget_token = research_budget.set({"used": 0, "limit": 8})
            try:
                async with asyncio.timeout(900):
                    loop = await self.start()
                    # Persist only the current scope and actual user input.
                    # The complete policy lives once in native system context;
                    # repeating it here used to add thousands of tokens per turn.
                    prompt = f"当前核算范围：{region}，{year} 年。\n\n用户问题：{message}"
                    response = await loop.process_direct(
                        content=prompt, session_key=f"api:{session_id}", channel="api", chat_id=session_id,
                        on_progress=progress, on_stream=delta,
                    )
                    text = str(getattr(response, "content", response) or "")
                    if text.lstrip().startswith("Error:"):
                        await queue.put({"type": "error", "message": "模型服务暂时不可用，请检查 API 配置后重试。"})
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
                research_budget.reset(budget_token)

        yield {"type": "status", "text": "正在处理你的问题…"}
        task = asyncio.create_task(run())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                except TimeoutError:
                    yield {"type": "heartbeat"}
                    continue
                yield event
                if event["type"] in {"done", "error"}:
                    break
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
