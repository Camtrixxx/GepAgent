"""Workbench API: views, trial, and the human edit path end to end."""

import asyncio
import os
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

import gep_web.app as web
from gep_core.service import GepService

R = {"region": "海淀", "year": 2025}
ROW = "北京市园林绿化局 2025年森林资源情况 一、林地和湿地面积 (一)森林面积 公顷 1 873601.15 282.25 15320.35"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "svc", GepService(tmp_path))
    monkeypatch.setenv("GEP_ADMIN_TOKEN", "test-maintainer-token-not-a-production-secret")
    client = TestClient(web.app)
    assert client.post("/api/access/login", json={"token": "test-maintainer-token-not-a-production-secret"}).status_code == 200
    return client


def test_page_and_entire_module_graph_share_a_revalidated_release(client):
    page = client.get("/")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    version = page.headers["x-gep-ui-version"]
    assert re.fullmatch(r"[a-f0-9]{12}", version)
    prefix = f"/static/{version}/"
    assert f'src="{prefix}app.js"' in page.text
    assert f'href="{prefix}style.css"' in page.text
    entry = client.get(prefix + "app.js")
    imports = re.findall(r'from "\./([^"/]+)"', entry.text)
    assert set(imports) == {"stream.mjs", "calculation.mjs", "results.mjs"}
    for filename in ["style.css", "app.js", *imports]:
        response = client.get(prefix + filename)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache, must-revalidate"
        assert client.get("/static/" + filename).content == response.content
        cached = client.get(prefix + filename, headers={"If-None-Match": response.headers["etag"]})
        assert cached.status_code == 304
        assert cached.headers["cache-control"] == "no-cache, must-revalidate"


def test_dependency_update_changes_release_even_with_identical_mtime_and_size(tmp_path):
    (tmp_path / "app.js").write_text('import "./results.mjs";')
    module = tmp_path / "results.mjs"
    module.write_text("export const ready = 0;")
    previous = web.asset_version(tmp_path)
    stamp = module.stat()
    module.write_text("export const ready = 1;")
    os.utime(module, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert web.asset_version(tmp_path) != previous


def test_lifespan_warms_tools_without_blocking_pages_or_calling_model(tmp_path, monkeypatch):
    runtime = web.AgentRuntime()
    runtime.config_path = tmp_path / "config.json"
    runtime.config_path.write_text("{}")
    monkeypatch.setattr(web, "agent", runtime)

    async def check():
        started, release, ready = asyncio.Event(), asyncio.Event(), asyncio.Event()
        model_call = AsyncMock()

        async def start():
            started.set()
            await release.wait()
            runtime.loop = SimpleNamespace(process_direct=model_call)
            ready.set()
            return runtime.loop

        runtime.start = AsyncMock(side_effect=start)
        runtime.aclose = AsyncMock()
        async with web.lifespan(web.app):
            await asyncio.wait_for(started.wait(), 1)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
                assert (await client.get("/")).status_code == 200
                assert (await client.get("/api/health")).json()["agent_status"] == "idle"
                release.set()
                await asyncio.wait_for(ready.wait(), 1)
                assert (await client.get("/api/health")).json()["agent_status"] == "ready"
            runtime.start.assert_awaited_once()
            model_call.assert_not_called()
        runtime.aclose.assert_awaited_once()

    asyncio.run(check())


def test_lifespan_without_configuration_keeps_page_available(tmp_path, monkeypatch):
    runtime = web.AgentRuntime()
    runtime.config_path = tmp_path / "missing.json"
    runtime.start = AsyncMock()
    runtime.aclose = AsyncMock()
    monkeypatch.setattr(web, "agent", runtime)

    async def check():
        async with web.lifespan(web.app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
                assert (await client.get("/")).status_code == 200
                assert (await client.get("/api/health")).json()["agent_status"] == "unconfigured"
            runtime.start.assert_not_called()
        runtime.aclose.assert_awaited_once()

    asyncio.run(check())


def test_failed_warmup_keeps_page_available_and_next_chat_retries(tmp_path, monkeypatch):
    runtime = web.AgentRuntime()
    runtime.config_path = tmp_path / "config.json"
    runtime.config_path.write_text("{}")
    monkeypatch.setattr(web, "agent", runtime)

    async def check():
        attempted = asyncio.Event()
        model_call = AsyncMock(return_value=SimpleNamespace(content="服务已恢复"))
        attempts = 0

        async def start():
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                attempted.set()
                raise RuntimeError("temporary tool connection failure")
            runtime.loop = SimpleNamespace(process_direct=model_call)
            return runtime.loop

        runtime.start = start
        runtime.aclose = AsyncMock()
        async with web.lifespan(web.app):
            await asyncio.wait_for(attempted.wait(), 1)
            model_call.assert_not_called()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
                assert (await client.get("/")).status_code == 200
                assert (await client.get("/api/health")).json()["agent_status"] == "idle"
                response = await client.post("/api/chat", json={"message": "是否恢复"})
                assert response.status_code == 200 and "服务已恢复" in response.text
                assert "temporary tool connection failure" not in response.text
            assert attempts == 2
            model_call.assert_awaited_once()
        runtime.aclose.assert_awaited_once()

    asyncio.run(check())


def test_shutdown_awaits_cancelled_warmup_cleanup_before_closing_runtime(tmp_path, monkeypatch):
    runtime = web.AgentRuntime()
    runtime.config_path = tmp_path / "config.json"
    runtime.config_path.write_text("{}")
    monkeypatch.setattr(web, "agent", runtime)

    async def check():
        started = asyncio.Event()
        lifecycle = []

        async def start():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                lifecycle.append("startup_cleanup")

        async def close():
            lifecycle.append("runtime_closed")

        runtime.start = start
        runtime.aclose = close
        async with web.lifespan(web.app):
            await asyncio.wait_for(started.wait(), 1)
        assert lifecycle == ["startup_cleanup", "runtime_closed"]
        assert asyncio.all_tasks() == {asyncio.current_task()}

    asyncio.run(check())


def fill(client, value=15320.35, snippet="(一)森林面积 公顷 1 873601.15 282.25 15320.35", reason="", text=ROW):
    snap = client.post("/api/source/text", json={"text": text, "title": "森林资源情况", "actor": "张三"}).json()
    body = {"code": "RS-3", **R, "param_key": "RS-3.S[森林]", "value": value, "unit": "hm²",
            "source": "北京市园林绿化局《2025年森林资源情况》", "snippet": snippet, "snapshot": snap["snapshot"],
            "data_year": 2025, "scope": "海淀", "reason": reason, "actor": "张三"}
    return client.post("/api/change", json=body).json()


def test_overview_lists_all_subjects(client):
    d = client.get("/api/overview", params=R).json()
    assert len(d["subjects"]) == 23 and d["total"]["computed"] is None
    assert d["total"]["aggregatable"] is False


def test_subject_view_has_steps_and_params(client):
    d = client.get("/api/subject/RS-3", params={**R, "method": "db11_m2"}).json()
    assert d["compute"]["steps"][0]["ref"] == "B.16"
    assert any(p["param_key"] == "RS-3.S[森林]" for p in d["plan"]["params"])


def test_first_fill_is_validated_and_shown(client):
    out = fill(client)
    assert out["changed"] and out["state"] == "S2" and out["grade"] == "A"
    d = client.get("/api/subject/RS-3", params={**R, "method": "db11_m2"}).json()
    p = next(p for p in d["plan"]["params"] if p["param_key"] == "RS-3.S[森林]")
    assert p["evidence"]["value"] == 15320.35
    ev = client.get(f"/api/evidence/{p['evidence']['id']}").json()
    assert ev["context"]["found"]


def test_edit_of_locked_value_needs_reason_then_replaces(client):
    fill(client)
    text = ROW + " 2025年补测 森林面积 16000.00 公顷"
    assert fill(client, 16000, "2025年补测 森林面积 16000.00 公顷", text=text)["error"] == "E_REASON"
    out = fill(client, 16000, "2025年补测 森林面积 16000.00 公顷", reason="采用补测数据", text=text)
    assert out["changed"] and out["before"] == 15320.35 and out["after"] == 16000
    audit = client.get("/api/audit", params={**R, "key": "RS-3.S[森林]"}).json()
    assert any(a["action"] == "解锁" and a["actor"] == "user:张三" for a in audit)


def test_fabricated_edit_is_rejected_and_old_value_kept(client):
    fill(client)
    out = fill(client, 99999, "森林面积 99999 公顷", reason="试试")
    assert out["changed"] is False
    d = client.get("/api/subject/RS-3", params={**R, "method": "db11_m2"}).json()
    p = next(p for p in d["plan"]["params"] if p["param_key"] == "RS-3.S[森林]")
    assert p["evidence"]["value"] == 15320.35


def test_check_is_dry_run(client):
    snap = client.post("/api/source/text", json={"text": ROW, "title": "t", "actor": "a"}).json()["snapshot"]
    body = {"code": "RS-3", **R, "param_key": "RS-3.S[森林]", "value": 15320.35, "unit": "hm²",
            "source": "北京市园林绿化局", "snippet": "(一)森林面积 公顷 1 873601.15 282.25 15320.35", "snapshot": snap,
            "data_year": 2025, "scope": "海淀"}
    r = client.post("/api/check", json=body).json()
    assert r["check_state"] == "V1"
    assert client.get("/api/subject/RS-3", params={**R, "method": "db11_m2"}).json()["compute"]["done"].startswith("0/")


def test_what_if_endpoint(client):
    fill(client)
    r = client.post("/api/what_if", json={"code": "RS-3", **R, "method": "db11_m2",
                                          "overrides": {"RS-3.S[森林]": 20000, "RS-3.ECSR[森林]": 0.758,
                                                        "RS-3.SCSR[森林]": 0.448, "RS-3.CCO2": 62.36}}).json()
    assert r["trial"] and r["baseline"]["value"] is None
    assert r["result"]["value"] == pytest.approx(44 / 12 * (0.758 + 0.448) * 20000 * 62.36)
    assert client.get("/api/subject/RS-3", params={**R, "method": "db11_m2"}).json()["compute"]["done"] == "1/19"


def test_failed_first_fill_can_retry_without_change_reason(client):
    assert fill(client, snippet="原文里不存在的森林面积15320.35")["error"] == "E_CHECK_FAILED"
    out = fill(client)
    assert out["changed"] and out["accepted"]


def test_chat_sse_preserves_public_activity_and_context(client, monkeypatch):
    async def events(message, session_id, region, year):
        assert (message, region, year) == ("查看来源", "海淀", 2025)
        assert session_id.startswith("w-") and session_id != "test-chat"
        yield {"type": "activity", "id": "1", "state": "running", "label": "搜索网页"}
        yield {"type": "delta", "text": "查到资料"}
        yield {"type": "done", "text": "已完成"}
    monkeypatch.setattr(web.agent, "events", events)
    r = client.post("/api/chat", json={"message": "查看来源", "session_id": "test-chat", **R})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    import json
    events_out = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert [e["type"] for e in events_out] == ["activity", "delta", "done"]


def test_chat_rejects_empty_messages_and_path_like_session_ids(client):
    assert client.post("/api/chat", json={"message": ""}).status_code == 422
    assert client.post("/api/chat", json={"message": "你好", "session_id": "../../other"}).status_code == 422


def test_chat_default_sessions_are_independent_and_explicit_session_continues(client, monkeypatch):
    import json
    histories = {}

    async def events(message, session_id, region, year):
        history = histories.setdefault(session_id, [])
        history.append(message)
        yield {"type": "done", "text": "、".join(history)}

    monkeypatch.setattr(web.agent, "events", events)

    def send(message, **extra):
        response = client.post("/api/chat", json={"message": message, **extra})
        assert response.status_code == 200
        return json.loads(response.text.splitlines()[0][6:])["text"]

    assert send("第一位访客") == "第一位访客"
    assert send("第二位访客") == "第二位访客"
    assert len(histories) == 2
    assert all(key.startswith("w-") for key in histories)
    assert send("第一次提问", session_id="workbench-explicit") == "第一次提问"
    assert send("继续提问", session_id="workbench-explicit") == "第一次提问、继续提问"
    assert len(histories) == 3


def test_best_method_prefers_completed_result(monkeypatch):
    class KB:
        methods = {"RS-3": ["default", "complete"]}
    class Service:
        kb = KB()
        def compute(self, code, region, year, method=None):
            return {"method": method or "default", "state": "computed" if method == "complete" else "symbolic",
                    "done": "3/3" if method == "complete" else "4/19"}
    assert web._best_compute(Service(), "RS-3", "海淀", 2025)["method"] == "complete"


def test_open_index_number_is_not_a_formal_headline():
    from gep_core.service import _headline
    assert _headline({"state": "symbolic", "value_yuan": 100.0, "open_index": ["i"]})["kind"] == "none"
