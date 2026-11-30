import asyncio
from threading import Event
from time import monotonic

from nanobot.agent.tools.web import WebSearchTool

import gep_web.search as search
from gep_web.search import RegionalSearchTool, research_budget


def test_chinese_search_uses_explicit_backend_then_recovers_once(monkeypatch):
    import ddgs
    calls = []

    class FakeSearch:
        def __init__(self, **kwargs):
            self.options = kwargs

        def text(self, query, **kwargs):
            calls.append((query, kwargs, self.options))
            if len(calls) == 1:
                raise RuntimeError("temporary failure")
            return [{"title": "资料", "href": "https://example.org/data", "body": "摘要"}]

    monkeypatch.setattr(ddgs, "DDGS", FakeSearch)
    tool = RegionalSearchTool(WebSearchTool(), "http://proxy.test")
    result = asyncio.run(tool._search_duckduckgo("森林面积", 5))
    assert "https://example.org/data" in result
    assert "Search backend: duckduckgo" in result
    assert len(calls) == 2 and calls[0][1]["region"] == "cn-zh"
    assert [call[1]["backend"] for call in calls] == ["yahoo", "duckduckgo"]
    assert all(0 < call[2]["timeout"] <= 4 for call in calls)
    assert calls[1][2]["proxy"] == "http://proxy.test"


def test_site_scope_filters_wrong_hosts_and_invalid_urls(monkeypatch):
    import ddgs

    class Search:
        def __init__(self, **kwargs):
            pass

        def text(self, *args, **kwargs):
            return [{"href": url, "title": "来源"} for url in (
                "https://sthjj.beijing.gov.cn.evil.test/fake",
                "https://other.test/irrelevant",
                "javascript:alert(1)",
                "https://someone@sthjj.beijing.gov.cn/credentials",
                "http://[invalid",
                "https://sthjj.beijing.gov.cn/report",
                "https://sub.sthjj.beijing.gov.cn/detail",
            )]

    monkeypatch.setattr(ddgs, "DDGS", Search)
    result = asyncio.run(RegionalSearchTool(WebSearchTool())._search_duckduckgo(
        "site:sthjj.beijing.gov.cn 2025 北京 碳排放配额", 10,
    ))
    assert "gov.cn/report" in result and "gov.cn/detail" in result
    assert all(value not in result for value in ("evil.test", "other.test", "javascript:", "credentials", "invalid"))


def test_no_results_does_not_claim_sources_do_not_exist(monkeypatch):
    import ddgs
    calls = []

    class EmptySearch:
        def __init__(self, **kwargs):
            pass

        def text(self, query, **kwargs):
            calls.append(kwargs)
            return []

    monkeypatch.setattr(ddgs, "DDGS", EmptySearch)
    result = asyncio.run(RegionalSearchTool(WebSearchTool())._search_duckduckgo("forest", 100))
    assert result.is_error and result.error_code == "SEARCH_EMPTY"
    assert len(calls) == 2 and calls[0]["region"] == "us-en" and calls[0]["max_results"] == 10
    assert "不代表资料不存在" in str(result)


def test_ddgs_error_and_timeout_are_classified_without_exposing_credentials(monkeypatch):
    import ddgs
    from ddgs.exceptions import DDGSException, TimeoutException

    class FailedSearch:
        error = DDGSException("No results found. proxy=http://user:secret@proxy")

        def __init__(self, **kwargs):
            pass

        def text(self, *args, **kwargs):
            raise self.error

    monkeypatch.setattr(ddgs, "DDGS", FailedSearch)
    tool = RegionalSearchTool(WebSearchTool())
    unavailable = asyncio.run(tool._search_duckduckgo("forest", 5))
    assert unavailable.error_code == "SEARCH_UNAVAILABLE"
    assert "secret" not in unavailable and "不代表资料不存在" in unavailable
    FailedSearch.error = TimeoutException("timed out")
    timeout = asyncio.run(tool._search_duckduckgo("forest", 5))
    assert timeout.error_code == "SEARCH_TIMEOUT"


def test_missing_or_disabled_backends_cannot_silently_expand_to_auto(monkeypatch):
    import ddgs
    from ddgs.engines import ENGINES

    class Disabled:
        disabled = True

    def never_construct(**kwargs):
        raise AssertionError("must not delegate unavailable backends to DDGS")

    monkeypatch.setitem(ENGINES, "text", {"yahoo": Disabled})
    monkeypatch.setattr(ddgs, "DDGS", never_construct)
    result = asyncio.run(RegionalSearchTool(WebSearchTool())._search_duckduckgo("forest", 5))
    assert result.is_error and result.error_code == "SEARCH_UNAVAILABLE"


def test_shared_deadline_returns_promptly_without_starting_more_work(monkeypatch):
    import ddgs
    release = Event()
    calls = []

    class SlowSearch:
        def __init__(self, **kwargs):
            self.timeout = kwargs["timeout"]

        def text(self, *args, **kwargs):
            calls.append((self.timeout, kwargs["backend"]))
            release.wait(1)  # Simulate a library request outliving its own timeout.
            return []

    monkeypatch.setattr(ddgs, "DDGS", SlowSearch)
    monkeypatch.setattr(search, "SEARCH_TIMEOUT", .04)

    async def check():
        started = monotonic()
        try:
            result = await RegionalSearchTool(WebSearchTool())._search_duckduckgo("forest", 5)
            assert result.error_code == "SEARCH_TIMEOUT"
            assert monotonic() - started < .3
            assert len(calls) == 1 and calls[0][0] <= .04
        finally:
            release.set()  # A cancelled to_thread await cannot kill its running thread.

    asyncio.run(check())


def test_lower_configured_timeout_is_respected_and_cancellation_propagates(monkeypatch):
    captured = []

    async def pending_thread(function, *args, **kwargs):
        captured.append(function.__self__.timeout)
        await asyncio.sleep(10)

    import ddgs

    class Search:
        def __init__(self, **kwargs):
            self.timeout = kwargs["timeout"]

        def text(self, *args, **kwargs):
            raise AssertionError("thread is patched")

    monkeypatch.setattr(ddgs, "DDGS", Search)
    monkeypatch.setattr(asyncio, "to_thread", pending_thread)
    tool = RegionalSearchTool(WebSearchTool())
    tool.config.timeout = 1
    tool.config.provider = "duckduckgo"

    async def check():
        budget = {"used": 0, "limit": 2}
        token = research_budget.set(budget)
        try:
            task = asyncio.create_task(tool.execute("forest"))
            await asyncio.sleep(.01)
            task.cancel()
            try:
                await task
                raise AssertionError("cancellation was swallowed")
            except asyncio.CancelledError:
                pass
            assert len(captured) == 1 and 0 < captured[0] <= 1
            assert budget["search_timings"][0]["status"] == "cancelled"
        finally:
            research_budget.reset(token)

    asyncio.run(check())


def test_search_budget_is_per_turn_and_timings_cover_full_execute(monkeypatch):
    calls = []

    async def fake_execute(self, query, count=None, **kwargs):
        calls.append(query)
        await asyncio.sleep(.06)
        return "Results for: " + query

    monkeypatch.setattr(WebSearchTool, "execute", fake_execute)
    tool = RegionalSearchTool(WebSearchTool())

    async def turn(query):
        budget = {"used": 0, "limit": 1}
        token = research_budget.set(budget)
        try:
            first = await tool.execute(query)
            second = await tool.execute("should not search")
            return first, second, budget
        finally:
            research_budget.reset(token)

    async def check():
        results = await asyncio.gather(turn("left"), turn("right"))
        assert len(calls) == 2 and set(calls) == {"left", "right"}
        for _, second, budget in results:
            assert second.is_error and second.error_code == "SEARCH_BUDGET" and "不得编造" in second
            first_timing, blocked_timing = budget["search_timings"]
            assert first_timing["query"] in {"left", "right"} and first_timing["seconds"] >= .1
            assert blocked_timing["error_code"] == "SEARCH_BUDGET" and blocked_timing["seconds"] == 0
        assert research_budget.get() is None

    asyncio.run(check())


def test_identical_successful_search_is_reused_only_in_same_turn(monkeypatch):
    calls = []

    async def provider(self, query, count=None, **kwargs):
        calls.append((query, count, kwargs))
        await asyncio.sleep(.03)
        return "Results for: forest\nhttps://example.org/original-source"

    monkeypatch.setattr(WebSearchTool, "execute", provider)
    tool = RegionalSearchTool(WebSearchTool())

    async def turn():
        budget = {"used": 0, "limit": 1}
        token = research_budget.set(budget)
        try:
            first = await tool.execute("forest", 3)
            second = await tool.execute("forest", 3)
            assert "original-source" in first and "original-source" in second
            assert "未重新访问" in second
            assert budget["used"] == 1
            assert budget["search_timings"][1]["reused"] is True
        finally:
            research_budget.reset(token)

    async def check():
        await asyncio.gather(turn(), turn())  # Two visitors each make their own request.
        assert len(calls) == 2
        await turn()  # A later turn must be allowed to observe changed web content.
        assert len(calls) == 3
        assert research_budget.get() is None

    asyncio.run(check())


def test_changed_search_count_or_filters_are_not_replaced_with_cached_results(monkeypatch):
    calls = []

    async def provider(self, query, count=None, **kwargs):
        calls.append((query, count, kwargs))
        return "Results for: " + query

    monkeypatch.setattr(WebSearchTool, "execute", provider)

    async def check():
        budget = {"used": 0, "limit": 5}
        token = research_budget.set(budget)
        try:
            tool = RegionalSearchTool(WebSearchTool())
            await tool.execute('"forest  value"', 3, timeRange="OneYear")
            await tool.execute('"forest  value"', 5, timeRange="OneYear")
            await tool.execute('"forest  value"', 5, timeRange="OneMonth")
            await tool.execute('"forest value"', 5, timeRange="OneMonth")
            assert len(calls) == budget["used"] == 4
        finally:
            research_budget.reset(token)

    asyncio.run(check())


def test_failed_search_is_not_cached_so_transient_failure_can_recover(monkeypatch):
    from nanobot.agent.tools.base import ToolResult
    calls = []

    async def provider(self, query, count=None, **kwargs):
        calls.append(query)
        return ToolResult.error("temporarily unavailable", error_code="SEARCH_UNAVAILABLE") if len(calls) == 1 else "Results for: recovered"

    monkeypatch.setattr(WebSearchTool, "execute", provider)

    async def check():
        token = research_budget.set({"used": 0, "limit": 2})
        try:
            tool = RegionalSearchTool(WebSearchTool())
            assert (await tool.execute("forest")).is_error
            assert "recovered" in await tool.execute("forest")
            assert len(calls) == 2
        finally:
            research_budget.reset(token)

    asyncio.run(check())


def test_entire_search_provider_has_a_deadline_and_cleans_up(monkeypatch):
    stopped = []

    async def provider(self, query, count=None, **kwargs):
        try:
            await asyncio.sleep(10)
        finally:
            stopped.append(True)

    monkeypatch.setattr(WebSearchTool, "execute", provider)
    monkeypatch.setattr(search, "SEARCH_TIMEOUT", .03)

    async def check():
        budget = {"used": 0, "limit": 2}
        token = research_budget.set(budget)
        try:
            started = monotonic()
            result = await RegionalSearchTool(WebSearchTool()).execute("forest")
            assert monotonic() - started < .5
            assert stopped == [True]
            assert result.is_error and result.error_code == "SEARCH_TIMEOUT"
            assert budget["search_timings"][0]["error_code"] == "SEARCH_TIMEOUT"
            assert "不代表资料不存在" in result
            assert not budget["search_cache"]
        finally:
            research_budget.reset(token)

    asyncio.run(check())
