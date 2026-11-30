"""Live correction metadata, saved history and raw audit use one local contract."""
import asyncio
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from gep_core.service import GepService
from gep_web import product
from gep_web.agent import AgentRuntime, activity
from gep_web.workspace import Workspace


A, B, C = (digit * 32 for digit in "abc")


def tool(identifier, value, target=None):
    result = {"kind": "auxiliary_estimate", "calculation_id": identifier,
              "inputs": {"amount": {"value": value, "unit": "元/人", "basis": "用户输入"}},
              "steps": [{"name": "answer", "expression": "amount", "substituted": str(value),
                         "value": value, "unit": "元/人"}],
              "result": {"value": value, "unit": "元/人"}}
    if target:
        result.update(supersedes_calculation_id=target, correction_reason="修正人均单位换算",
                      review_status="unresolved_correction")
    return {"name": "mcp_gep_calculate", "phase": "end", "call_id": identifier,
            "arguments": {}, "result": result}


@pytest.mark.parametrize("terminal", ["done", "error", "interrupted"])
def test_review_is_live_and_persisted_even_if_answer_fails_or_is_stopped(tmp_path, terminal):
    raw = [tool(A, 10000), tool(B, 1, A)]
    original = deepcopy(raw)
    ws = Workspace(tmp_path)
    owner = "1" * 32
    request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="correction"))
    body = SimpleNamespace(message="重新核对人均值", region="海淀", year=2025, session_id="correction")

    async def events(*args, on_tool_event=None):
        for event in raw:
            await on_tool_event(event)
            yield activity(event)
        if terminal == "interrupted":
            await asyncio.Event().wait()
        elif terminal == "error":
            yield {"type": "error", "message": "模型服务当前繁忙。"}
        else:
            yield {"type": "done", "text": "更正后为1元/人。"}

    async def check():
        response = await product.chat_response(body, request, SimpleNamespace(events=events))
        stream = response.body_iterator
        old = json.loads((await anext(stream)).removeprefix("data: "))
        newer = json.loads((await anext(stream)).removeprefix("data: "))
        assert old["calculation"]["result"]["value"] == 10000
        assert newer["calculation"]["review_status"] == "corrected"
        updates = {row["event_id"]: row for row in newer["calculation_updates"]}
        assert updates[A]["review_status"] == "superseded"
        assert updates[A]["superseded_by"] == B
        assert "result" not in updates[A] and "inputs" not in updates[A]
        if terminal == "interrupted":
            await stream.aclose()
        else:
            rest = [part async for part in stream]
            assert json.loads(rest[-1].removeprefix("data: "))["analysis_id"]
        records = ws.list_analyses(owner, "海淀", 2025)
        assert len(records) == 1
        record = ws.get_analysis(owner, records[0]["id"])
        assert record["status"] == {"done": "complete"}.get(terminal, terminal)
        assert [c["review_status"] for c in record["calculations"]] == ["superseded", "corrected"]
        assert record["events"][0]["calculation"] == record["calculations"][0]
        assert record["events"][1]["calculation"] == record["calculations"][1]
        assert record["tool_calls"][0]["result"].get("review_status") is None
        assert record["tool_calls"][1]["result"]["review_status"] == "unresolved_correction"
        assert "其他分析" in "".join(record["limitations"])
        assert raw == original

    asyncio.run(check())


def test_later_duplicate_sends_explicit_clear_of_previous_live_decision(tmp_path):
    raw = [tool(A, 10), tool(B, 1, A), tool(A, 20)]
    # Call IDs differ even if a faulty tool returned the same calculation ID.
    raw[2]["call_id"] = C
    ws = Workspace(tmp_path)
    req = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner="2" * 32, request_id="duplicate"))
    body = SimpleNamespace(message="测试重复编号", region="海淀", year=2025, session_id="duplicate")

    async def events(*args, **kwargs):
        for event in raw:
            yield activity(event)
        yield {"type": "done", "text": "编号重复，无法确认关联。"}

    async def check():
        response = await product.chat_response(body, req, SimpleNamespace(events=events))
        output = [json.loads(part.removeprefix("data: ")) async for part in response.body_iterator]
        assert output[1]["calculation_updates"][0]["review_status"] == "superseded"
        updates = {row["event_id"]: row for row in output[2]["calculation_updates"]}
        assert updates[A]["review_status"] is None and updates[A]["superseded_by"] is None
        assert updates[B]["review_status"] == "unresolved_correction"

    asyncio.run(check())


def test_prior_or_other_visitors_calculations_cannot_be_marked_by_a_new_turn(tmp_path, monkeypatch):
    import gep_web.app as web
    monkeypatch.setattr(web, "svc", GepService(tmp_path))

    async def events(message, *args, on_tool_event=None):
        raw = tool(A, 10000) if message == "first" else tool(B if message == "other" else C, 1, A)
        await on_tool_event(raw)
        yield activity(raw)
        yield {"type": "done", "text": "本次结果。"}

    monkeypatch.setattr(web.agent, "events", events)
    first, other = TestClient(web.app), TestClient(web.app)

    def submit(client, message):
        response = client.post("/api/chat", json={"message": message, "session_id": "same-visible-session"})
        assert response.status_code == 200
        return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")][-1]

    old = submit(first, "first")
    saved_old = first.get(old["analysis_url"]).json()
    for client, question in ((other, "other"), (first, "same-owner-later-turn")):
        current = submit(client, question)
        record = client.get(current["analysis_url"]).json()
        assert record["calculations"][0]["review_status"] == "unresolved_correction"
        assert first.get(old["analysis_url"]).json() == saved_old
    assert other.get(old["analysis_url"]).status_code == 404
    assert saved_old["calculations"][0].get("review_status") is None
    for table in ("evidence", "param_state", "index_members", "audit"):
        assert web.svc.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize("pending_phase", ["completed", "start", "error", "error_result", "unknown_result"])
@pytest.mark.parametrize("consume_start", [False, True])
def test_disconnect_recovers_only_audited_success_queued_before_public_consumption(tmp_path, pending_phase, consume_start):
    """Use the actual independent AgentRuntime producer and its event queue."""
    ws = Workspace(tmp_path)
    owner = "3" * 32
    req = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="queued"))
    body = SimpleNamespace(message="计算后立即停止", region="海淀", year=2025, session_id="queued")
    original, correction = tool(A, 10000), tool(B, 1, A)
    if pending_phase in {"start", "error"}:
        correction["phase"] = pending_phase
    elif pending_phase == "error_result":
        correction["result"] = {"error": "E_CALCULATE", "message": "计算失败"}
    elif pending_phase == "unknown_result":
        correction["result"] = "工具没有返回可核对结果"

    async def check():
        queued, stopped = asyncio.Event(), asyncio.Event()

        class Loop:
            async def process_direct(self, **kwargs):
                try:
                    await kwargs["on_progress"]("", tool_events=[original])
                    if consume_start:
                        await kwargs["on_progress"]("", tool_events=[{**correction, "phase": "start"}])
                    await kwargs["on_progress"]("", tool_events=[correction])
                    queued.set()
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        runtime = AgentRuntime()
        runtime.loop = Loop()
        stream = (await product.chat_response(body, req, runtime)).body_iterator
        await anext(stream)  # Initial status.
        await anext(stream)  # The original calculation has been displayed.
        if consume_start:
            await anext(stream)  # Correction is displayed only as running.
        await queued.wait()
        await stream.aclose()
        assert stopped.is_set()
        summary = ws.list_analyses(owner, "海淀", 2025)
        assert len(summary) == 1
        record = ws.get_analysis(owner, summary[0]["id"])
        assert record["status"] == "interrupted"
        assert record["tool_calls"][-1]["result"] == correction["result"]
        if pending_phase == "completed":
            assert len(record["calculations"]) == 2
            assert record["calculations"][0]["review_status"] == "superseded"
            assert record["calculations"][1]["review_status"] == "corrected"
            assert record["events"][-1]["state"] == "done"
            assert record["events"][-1]["calculation"] == record["calculations"][1]
        else:
            assert len(record["calculations"]) == 1
            assert record["calculations"][0].get("review_status") is None

    asyncio.run(check())


def test_review_uses_successful_completion_order_instead_of_tool_start_order():
    # A starts first, but completes after B; B cannot claim to fix future A.
    old, newer = tool(A, 10), tool(B, 1, A)
    public = [activity(old), activity(newer)]
    reviewed = product._review_activity_calculations(public, [newer, old])
    assert [c["calculation_id"] for c in reviewed] == [B, A]
    assert reviewed[0]["review_status"] == "unresolved_correction"
    assert reviewed[1].get("review_status") is None
