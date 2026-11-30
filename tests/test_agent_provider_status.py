"""Native provider retries are visible, classified and never replay whole turns."""
import asyncio
from types import SimpleNamespace

import pytest

from gep_web.agent import AgentRuntime, _install_provider_notifications, _provider_failure, _provider_observer
from nanobot.events import EventSink
from nanobot.providers.base import LLMProvider, LLMResponse, ProviderCallContext


@pytest.mark.parametrize("metadata,category,retryable", [
    ({"error_status_code": 503, "error_type": "engine_overloaded_error"}, "server", True),
    ({"error_status_code": 400, "error_type": "engine_overloaded_error"}, "server", True),
    ({"error_status_code": 429}, "rate_limit", True),
    ({"error_kind": "timeout"}, "timeout", True),
    ({"error_kind": "connection"}, "connection", True),
    ({"error_status_code": 401}, "authentication", False),
    ({"error_status_code": 403, "error_code": "invalid_api_key"}, "authentication", False),
    ({"error_status_code": 403}, "request", False),
    ({"error_status_code": 429, "error_code": "insufficient_quota"}, "billing", False),
    ({"error_kind": "context_window_exceeded"}, "request", False),
    ({}, "unknown", True),
])
def test_error_classification_uses_metadata_without_exposing_provider_details(metadata, category, retryable):
    error = LLMResponse(content="private request payload and credential-value", finish_reason="error", **metadata)
    public = _provider_failure(error)
    assert public["category"] == category and public["retryable"] is retryable
    assert "private" not in str(public) and "credential-value" not in str(public)
    if category == "server":
        assert "繁忙" in public["message"] and "配置" not in public["message"]
    if metadata.get("error_kind") == "context_window_exceeded":
        assert "新建对话" in public["message"]


class StubProvider(LLMProvider):
    """Use the actual pinned retry state machine with deterministic responses."""

    def __init__(self, responses):
        super().__init__(provider_name="deterministic-test")
        self.responses = responses
        self.calls = 0
        self._CHAT_RETRY_DELAYS = (.001, .001, .001)

    async def chat(self, *args, **kwargs):
        self.calls += 1
        return self.responses[min(self.calls - 1, len(self.responses) - 1)]

    def get_default_model(self):
        return "test-model"

    async def request(self, context):
        waiting, exhausted, status = await self._retry_notifications(context, None, None, None)
        return await self._run_with_retry(
            self.chat, {}, [], retry_mode="standard", on_retry_wait=waiting,
            on_retry_exhausted=exhausted, on_retry_status=status,
        )


def busy():
    return LLMResponse(content="Error: engine_overloaded_error credential-value", finish_reason="error",
                       error_status_code=503, error_type="engine_overloaded_error")


class ProviderLoop:
    def __init__(self, providers, *, completed_tool=False):
        self.providers = providers
        self.direct_calls = 0
        self.completed_tool = completed_tool
        self.passthrough = []

        async def original_event(event):
            self.passthrough.append(type(event).__name__)

        async def prepare(*args, **kwargs):
            return [], ProviderCallContext(events=EventSink(original_event, lambda kind: False))

        self.runner = SimpleNamespace(context_governor=SimpleNamespace(prepare_request=prepare))
        _install_provider_notifications(self)

    async def process_direct(self, **kw):
        self.direct_calls += 1
        if self.completed_tool:
            await kw["on_progress"]("", tool_events=[{
                "name": "mcp_gep_prepare_report", "call_id": "prepare-once", "phase": "end", "arguments": {},
                "result": {"kind": "report_request", "result_ids": [], "title": "测试简报", "format": "docx"},
            }])
        _, context = await self.runner.context_governor.prepare_request()
        response = await self.providers[kw["chat_id"]].request(context)
        for hook in kw["hooks"]:
            await hook.after_iteration(SimpleNamespace(response=response))
        return SimpleNamespace(content=response.content)


def runtime_for(loop):
    runtime = AgentRuntime()
    async def start():
        return loop
    runtime.start = start
    return runtime


def test_exhausted_native_retry_reports_busy_and_does_not_repeat_completed_tools():
    provider = StubProvider([busy()])
    loop = ProviderLoop({"busy": provider}, completed_tool=True)

    async def check():
        records = []
        async def audit(event):
            records.append(event)
        events = [e async for e in runtime_for(loop).events("生成简报", "busy", "海淀", 2025, on_tool_event=audit)]
        retry = [e for e in events if e.get("stage") == "retry"]
        assert [e["state"] for e in retry] == ["waiting", "waiting", "waiting", "exhausted"]
        assert [e["attempt"] for e in retry] == [1, 2, 3, 4]
        assert all(e["max_attempts"] == 4 and e["category"] == "server" for e in retry)
        assert "第2/4次请求" in retry[0]["text"]
        assert events[-1]["type"] == "error" and events[-1]["category"] == "server"
        assert "繁忙" in events[-1]["message"] and "下方" in events[-1]["message"]
        assert len(records) == loop.direct_calls == 1
        assert provider.calls == 4  # Native attempts, never four complete turns.
        assert "credential-value" not in str(events)
        assert _provider_observer.get() is None

    asyncio.run(check())


def test_recovery_is_announced_only_after_a_real_successful_attempt():
    provider = StubProvider([busy(), LLMResponse(content="查询结果正确。")])
    loop = ProviderLoop({"recover": provider})

    async def check():
        events = [e async for e in runtime_for(loop).events("查成果", "recover", "海淀", 2025)]
        retry = [e for e in events if e.get("stage") == "retry"]
        assert [e["state"] for e in retry] == ["waiting", "recovered"]
        assert events[-1] == {"type": "done", "text": "查询结果正确。"}
        assert provider.calls == 2
        assert "RetryStatusEvent" in loop.passthrough

    asyncio.run(check())


def test_concurrent_provider_failures_do_not_mix_retry_events_or_error_categories():
    busy_provider = StubProvider([busy()])
    auth_provider = StubProvider([LLMResponse(content="Error: private", finish_reason="error", error_status_code=401)])
    loop = ProviderLoop({"busy": busy_provider, "auth": auth_provider})
    runtime = runtime_for(loop)

    async def check():
        async def collect(sid):
            return [e async for e in runtime.events("问题", sid, "海淀", 2025)]
        left, right = await asyncio.gather(collect("busy"), collect("auth"))
        assert left[-1]["category"] == "server" and right[-1]["category"] == "authentication"
        assert any(e.get("stage") == "retry" for e in left)
        assert not any(e.get("stage") == "retry" for e in right)
        assert auth_provider.calls == 1 and busy_provider.calls == 4
        assert _provider_observer.get() is None

    asyncio.run(check())


def test_disconnect_during_retry_wait_cancels_without_another_provider_attempt():
    provider = StubProvider([busy()])
    provider._CHAT_RETRY_DELAYS = (30, 30, 30)
    loop = ProviderLoop({"cancel": provider})

    async def check():
        stream = runtime_for(loop).events("问题", "cancel", "海淀", 2025)
        async with asyncio.timeout(1):
            while (event := await anext(stream)).get("stage") != "retry":
                pass
            assert event["state"] == "waiting"
            await stream.aclose()
        assert provider.calls == 1
        assert _provider_observer.get() is None

    asyncio.run(check())


def test_successful_answer_can_quote_error_text_without_becoming_a_failed_turn():
    provider = StubProvider([LLMResponse(content="Error: 是英文错误提示前缀。")])
    loop = ProviderLoop({"example": provider})

    async def check():
        events = [e async for e in runtime_for(loop).events("Error是什么意思", "example", "海淀", 2025)]
        assert events[-1] == {"type": "done", "text": "Error: 是英文错误提示前缀。"}
        assert not any(e.get("stage") == "retry" for e in events)

    asyncio.run(check())
