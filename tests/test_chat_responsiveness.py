"""Slow document/storage work must not stop other visitors' event loops."""
import asyncio
import json
import threading
from types import SimpleNamespace

import pytest

from gep_core.service import GepService
from gep_web import product
from gep_web.workspace import Workspace
from gep_web.agent import AgentRuntime


@pytest.mark.parametrize("slow_operation", ["save_analysis", "render_docx"])
def test_chat_completion_keeps_other_requests_responsive(tmp_path, monkeypatch, slow_operation):
    ws = Workspace(tmp_path)
    owner = "a" * 32
    request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="test"))
    body = SimpleNamespace(message="给我一份简报", region="海淀", year=2025, session_id="responsive")
    entered, release = threading.Event(), threading.Event()
    target = ws if slow_operation == "save_analysis" else product
    original = getattr(target, slow_operation)

    def delayed(*args, **kwargs):
        entered.set()
        # A bounded watchdog also lets the old blocking implementation fail
        # cleanly instead of hanging the test process.
        assert release.wait(2), "Document/storage work blocked the event loop"
        return original(*args, **kwargs)

    monkeypatch.setattr(target, slow_operation, delayed)

    async def events(*args, **kwargs):
        if slow_operation == "render_docx":
            yield {"type": "activity", "id": "brief", "state": "done", "report_request": {
                "title": "响应性回归简报", "result_ids": ["haidian-2025-report-v1:RS-3"], "format": "docx"}}
        yield {"type": "done", "text": "已核对固碳成果。"}

    async def check():
        response = await product.chat_response(body, request, SimpleNamespace(events=events), GepService(tmp_path))

        async def consume():
            return [part async for part in response.body_iterator]

        task = asyncio.create_task(consume())
        try:
            async with asyncio.timeout(3):
                while not entered.is_set():
                    await asyncio.sleep(.005)
                # This task represents another visitor's health/query request.
                # It must run while the document operation is still waiting.
                assert not task.done(), "The event loop did not run until blocking work ended"
                release.set()
                chunks = await task
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        done = json.loads(chunks[-1].removeprefix("data: "))
        assert done["type"] == "done"
        assert ws.get_analysis(owner, done["analysis_id"])["status"] == "complete"
        if slow_operation == "render_docx":
            assert "report_error" not in done
            assert ws.get_export(owner, done["report"]["id"])[1].read_bytes().startswith(b"PK")

    asyncio.run(check())


def test_disconnect_keeps_partial_answer_and_tool_record(tmp_path):
    ws = Workspace(tmp_path)
    owner = "b" * 32
    request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="stop"))
    body = SimpleNamespace(message="查一下固碳", region="海淀", year=2025, session_id="stop")
    closed = []

    async def events(*args, **kwargs):
        try:
            yield {"type": "activity", "id": "lookup", "state": "running", "label": "查询成果"}
            yield {"type": "delta", "text": "目前已查到"}
            await asyncio.Event().wait()
        finally:
            closed.append(True)

    async def check():
        response = await product.chat_response(body, request, SimpleNamespace(events=events))
        stream = response.body_iterator
        await anext(stream)
        await anext(stream)
        pending = asyncio.create_task(anext(stream))
        await asyncio.sleep(.01)
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
        assert closed
        records = ws.list_analyses(owner, "海淀", 2025)
        assert len(records) == 1
        record = ws.get_analysis(owner, records[0]["id"])
        assert record["status"] == "interrupted"
        assert record["answer"] == "目前已查到"
        assert record["events"][0]["state"] == "interrupted"

    asyncio.run(check())


def test_public_retry_record_is_preserved_without_provider_payload(tmp_path):
    ws = Workspace(tmp_path)
    owner = "c" * 32
    request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="retry"))
    body = SimpleNamespace(message="继续查询", region="海淀", year=2025, session_id="retry")

    async def events(*args, **kwargs):
        yield {"type": "status", "stage": "retry", "state": "waiting", "attempt": 2,
               "max_attempts": 4, "category": "server", "text": "模型服务繁忙，正在重试。"}
        yield {"type": "error", "category": "server", "retryable": True, "message": "模型服务当前繁忙，请稍后重试。"}

    async def check():
        response = await product.chat_response(body, request, SimpleNamespace(events=events))
        chunks = [part async for part in response.body_iterator]
        done = json.loads(chunks[-1].removeprefix("data: "))
        trace = ws.get_analysis(owner, done["analysis_id"])
        assert trace["status"] == "error"
        assert trace["runtime_events"][0]["category"] == "server"
        assert trace["runtime_events"][0]["attempt"] == 2
        assert trace["tool_calls"] == []
        assert done["retryable"] is True

    asyncio.run(check())


def test_cancelling_during_database_save_cannot_duplicate_analysis(tmp_path, monkeypatch):
    ws = Workspace(tmp_path)
    owner = "d" * 32
    request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="save-cancel"))
    body = SimpleNamespace(message="计算完成后断线", region="海淀", year=2025, session_id="save-cancel")
    entered, release = threading.Event(), threading.Event()
    original = ws.save_analysis
    writes = []

    def delayed(*args, **kwargs):
        writes.append(1)
        entered.set()
        assert release.wait(2)
        return original(*args, **kwargs)

    monkeypatch.setattr(ws, "save_analysis", delayed)

    async def events(*args, **kwargs):
        yield {"type": "done", "text": "已完成计算。"}

    async def check():
        response = await product.chat_response(body, request, SimpleNamespace(events=events))
        pending = asyncio.create_task(anext(response.body_iterator))
        while not entered.is_set():
            await asyncio.sleep(.005)
        pending.cancel()
        await asyncio.sleep(.03)
        release.set()
        await asyncio.gather(pending, return_exceptions=True)
        assert len(writes) == 1, "A cancelled save started a second persistence operation"
        records = ws.list_analyses(owner, "海淀", 2025)
        assert len(records) == 1
        assert ws.get_analysis(owner, records[0]["id"])["answer"] == "已完成计算。"

    asyncio.run(check())


def test_stop_during_asset_handling_stops_model_before_waiting_for_storage(tmp_path, monkeypatch):
    ws = Workspace(tmp_path)
    owner = "e" * 32
    request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="asset-stop"))
    body = SimpleNamespace(message="停止地图分析", region="海淀", year=2025, session_id="asset-stop")
    asset_entered, asset_release, save_entered, save_release = (threading.Event() for _ in range(4))
    real_save = ws.save_analysis

    def slow_asset(*args):
        asset_entered.set()
        assert asset_release.wait(2)

    def slow_save(*args, **kwargs):
        save_entered.set()
        assert save_release.wait(2)
        return real_save(*args, **kwargs)

    monkeypatch.setattr(product, "capture_assets", slow_asset)
    monkeypatch.setattr(ws, "save_analysis", slow_save)

    async def check():
        stopped = asyncio.Event()

        class Loop:
            async def process_direct(self, **kw):
                try:
                    await kw["on_progress"]("", tool_events=[{
                        "name": "mcp_gep_analyze_xuannv", "phase": "end", "call_id": "map", "arguments": {},
                        "result": {"coverage": {"scope": "用户框选范围"}, "record_url": "/api/xuannv/assets/test"}}])
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        runtime = AgentRuntime()
        runtime.loop = Loop()
        stream = (await product.chat_response(body, request, runtime)).body_iterator
        await anext(stream)
        pending = asyncio.create_task(anext(stream))
        try:
            async with asyncio.timeout(3):
                while not asset_entered.is_set():
                    await asyncio.sleep(.002)
                pending.cancel()
                while not save_entered.is_set():
                    await asyncio.sleep(.002)
                assert stopped.is_set(), "Cancelled model work continued while storage was blocked"
        finally:
            asset_release.set()
            save_release.set()
            await asyncio.gather(pending, return_exceptions=True)
            await stream.aclose()
        assert len(ws.list_analyses(owner, "海淀", 2025)) == 1

    asyncio.run(check())
