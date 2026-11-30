"""Regional web search with explicit engines and a short, shared time budget."""
import asyncio
from contextvars import ContextVar
import json
import re
from time import monotonic
from urllib.parse import urlsplit

from nanobot.agent.tools.base import ToolResult
from nanobot.agent.tools.web import WebSearchTool

research_budget: ContextVar[dict | None] = ContextVar("gep_research_budget", default=None)
_search_trace: ContextVar[dict | None] = ContextVar("gep_search_trace", default=None)

# DDGS's ``auto`` can visit many engines; its timeout applies to each engine,
# not the whole search. In particular, disabled ``bing`` silently becomes auto.
SEARCH_TIMEOUT = 10.0
ENGINE_TIMEOUT = 4.0
SEARCH_BACKENDS = ("yahoo", "duckduckgo")


def _valid_results(rows: list[dict], query: str) -> list[dict]:
    """Keep real HTTP URLs and enforce any positive site: restriction locally."""
    domains = [domain.lower().strip('"\'').rstrip(".") for domain in re.findall(
        r"(?<![\w-])site:\s*(?:https?://)?([^\s/]+)", query, flags=re.IGNORECASE,
    )]
    valid = []
    for row in rows:
        try:
            url = urlsplit(str(row.get("href", "")))
            host = (url.hostname or "").lower().rstrip(".")
            if url.scheme not in {"http", "https"} or not host or url.username or url.password:
                continue
            if domains and not any(host == domain or host.endswith("." + domain) for domain in domains):
                continue
        except ValueError:
            continue
        valid.append(row)
    return valid


class RegionalSearchTool(WebSearchTool):
    def __init__(self, original: WebSearchTool, fallback_proxy: str | None = None):
        super().__init__(config=original.config, proxy=original.proxy, user_agent=original.user_agent)
        self.fallback_proxy = fallback_proxy

    async def execute(self, query: str, count: int | None = None, **kwargs):
        budget = research_budget.get()
        started = monotonic()
        trace = {"query": query}
        token = _search_trace.set(trace)
        try:
            # Lifetime is one request's ContextVar, never a shared visitor or
            # cross-turn cache. Preserve exact query semantics and filters.
            key = (query.strip(), count, json.dumps(kwargs, sort_keys=True, ensure_ascii=False, default=str))
            cache = budget.setdefault("search_cache", {}) if budget is not None else {}
            if key in cache:
                trace["reused"] = True
                return str(cache[key]) + "\n\n[复用本轮已取得的检索结果，未重新访问搜索服务。]"
            if budget is not None:
                if budget["used"] >= budget["limit"]:
                    trace["error_code"] = "SEARCH_BUDGET"
                    return ToolResult.error(
                        "本轮检索预算已用完。请停止扩大检索，用已读原文和标准参考值通过 what_if/calculate "
                        "先交付有依据的估算或部分结果，说明未涵盖项。关键数值确无依据时只问一个关键缺口，"
                        "不得编造金额。用户继续追问时可继续检索。", error_code="SEARCH_BUDGET")
                budget["used"] += 1
            # Bound the complete provider call, including remote-provider
            # retries/fallbacks, rather than only the DDGS implementation.
            try:
                async with asyncio.timeout(max(0.0, min(float(self.config.timeout), SEARCH_TIMEOUT))):
                    result = await super().execute(query=query, count=count, **kwargs)
            except TimeoutError:
                result = ToolResult.error(
                    "搜索服务响应超时，已停止等待；这不代表资料不存在。请使用已取得的资料或更短的关键词继续，"
                    "不要把本次失败当作已查到的来源。", error_code="SEARCH_TIMEOUT")
            if getattr(result, "is_error", False):
                trace["error_code"] = getattr(result, "error_code", None)
            else:
                if str(result).strip():
                    cache[key] = result
                if budget is not None and budget["used"] >= 4:
                    result = str(result) + (f"\n\n[核算进度提示：本轮剩余{max(0, budget['limit'] - budget['used'])}次查询。"
                                            "优先补齐一个可算项目的关键输入，随后调用计算工具先给估算；不要等待全部证据入库。]")
            return result
        except asyncio.CancelledError:
            trace["status"] = "cancelled"
            raise
        finally:
            trace["seconds"] = round(monotonic() - started, 1)
            if budget is not None:
                budget.setdefault("search_timings", []).append(trace)
            _search_trace.reset(token)

    async def _search_duckduckgo(self, query: str, n: int):
        from ddgs import DDGS
        from ddgs.engines import ENGINES
        from ddgs.exceptions import TimeoutException as DDGSTimeoutException

        region = "cn-zh" if re.search(r"[\u4e00-\u9fff]", query) else "us-en"
        count = max(1, min(n, 10))
        timeout = max(0.0, min(float(self.config.timeout), SEARCH_TIMEOUT))
        deadline = monotonic() + timeout
        trace = _search_trace.get()
        failures = []
        try:
            async with asyncio.timeout(timeout):
                for attempt, backend in enumerate(SEARCH_BACKENDS):
                    engine = ENGINES.get("text", {}).get(backend)
                    if engine is None or getattr(engine, "disabled", False):
                        failures.append(f"{backend}:unavailable")
                        continue  # Never let a missing backend silently become auto.
                    proxy = self.proxy if attempt == 0 else (self.fallback_proxy or self.proxy)
                    request_timeout = min(ENGINE_TIMEOUT, max(0.001, deadline - monotonic()))
                    attempt_trace = {"backend": backend}
                    attempt_started = monotonic()
                    if trace is not None:
                        trace["backend"] = backend
                        trace.setdefault("attempts", []).append(attempt_trace)
                    try:
                        rows = await asyncio.to_thread(
                            DDGS(timeout=request_timeout, proxy=proxy).text, query, region=region,
                            backend=backend, max_results=count,
                        )
                        valid = _valid_results(rows, query)
                        if valid:
                            attempt_trace["status"] = "success"
                            parts = [f"Results for: {query}\nSearch backend: {backend}"]
                            for i, row in enumerate(valid[:count], 1):
                                parts.append(f"{i}. {row.get('title', '')}\n   {row['href']}\n   {row.get('body', '')}")
                            return "\n\n".join(parts)
                        attempt_trace["status"] = "empty"
                        failures.append(f"{backend}:empty")
                    except (TimeoutError, DDGSTimeoutException):
                        attempt_trace["status"] = "timeout"
                        failures.append(f"{backend}:timeout")
                    except Exception:
                        # DDGS also reports verification pages / blocked responses as
                        # "No results found". Neither proves the source is absent.
                        attempt_trace["status"] = "unavailable"
                        failures.append(f"{backend}:unavailable")
                    finally:
                        attempt_trace["seconds"] = round(monotonic() - attempt_started, 1)
        except TimeoutError:
            failures.append("timeout")
        if any("timeout" in failure for failure in failures):
            code, reason = "SEARCH_TIMEOUT", "搜索服务响应超时，已停止等待"
        elif any("unavailable" in failure for failure in failures):
            code, reason = "SEARCH_UNAVAILABLE", "搜索服务暂未返回可用结果"
        else:
            code, reason = "SEARCH_EMPTY", "未找到符合本次检索范围的可用结果"
        return ToolResult.error(
            reason + "，不代表资料不存在。请保留年份、地区和主题，换用更短的关键词，或读取已知来源；"
            "不要猜网址或一直浏览门户。搜索状态：" + ", ".join(failures), error_code=code,
        )
