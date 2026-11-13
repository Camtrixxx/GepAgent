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
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger(__name__)
PROJECT = Path(__file__).resolve().parent.parent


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
    if "search" in name and "standard" not in name:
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

            set_home_path(self.config_path.parent)
            set_config_path(self.config_path)
            config = resolve_config_env_vars(load_config(self.config_path))
            # The browser assistant needs search, source reading and GEP tools only.
            config.tools.exec.enable = False
            config.tools.file.enable = False
            config.tools.cli_apps.enable = False
            # Both entry points must use exactly the same evidence database.
            if "gep" in config.tools.mcp_servers:
                server = config.tools.mcp_servers["gep"]
                server.env = {**server.env, "GEP_DATA": str(Path(os.environ.get("GEP_DATA", PROJECT / "data")).resolve())}
                for key in ("GEP_XUANNV_ROOT", "GEP_XUANNV_PYTHON"):
                    if os.environ.get(key):
                        path = Path(os.environ[key]).expanduser()
                        server.env[key] = str(path.resolve() if key.endswith("ROOT") else path.absolute())
            tools = ToolRegistry()
            loop = AgentLoop.from_config(config, tool_registry=tools)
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
                    if name not in {"web_search", "web_fetch"} and not name.startswith("mcp_gep_"):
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

    async def events(self, message: str, session_id: str, region: str, year: int):
        """Own each run until completion/disconnect; heartbeat during long searches."""
        queue = asyncio.Queue(maxsize=128)
        thinking = False
        saw_tools = False
        answering = False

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
                if event.get("name") == "web_search" and event.get("phase") in {"end", "error"}:
                    from .search import research_budget
                    budget = research_budget.get() or {}
                    timings = budget.get("search_timings", [])
                    query = (event.get("arguments") or {}).get("query")
                    for i, measured in enumerate(timings):
                        if measured.get("query") == query:
                            public["duration_seconds"] = timings.pop(i)["seconds"]
                            break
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
