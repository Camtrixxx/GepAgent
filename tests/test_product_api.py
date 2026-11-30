"""Product contracts: real catalog, independent amounts, private workspaces and exports."""
import io
import asyncio
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

import gep_web.app as web
from gep_core.service import GepService
from gep_web.product import workspace

BASE = "haidian-2025-report-v1:"


@pytest.fixture
def visitors(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "svc", GepService(tmp_path))
    monkeypatch.setenv("GEP_ADMIN_TOKEN", "product-api-test-only-maintainer")
    return TestClient(web.app), TestClient(web.app)


def completed(response):
    assert response.status_code == 200, response.text
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")][-1]


def test_public_reference_catalog_has_no_fabricated_supply_split(visitors):
    a, _ = visitors
    response = a.get("/api/results", params={"region": "北京市海淀区", "year": 2025})
    assert response.status_code == 200
    assert response.headers["x-request-id"] and response.headers["cache-control"] == "no-store"
    rows = {r["indicator_id"]: r for r in response.json()["results"] if r["dataset_id"] == "haidian-2025-report-v1"}
    assert rows["GEP"]["value"] == 20_594_000_000
    assert rows["GEP"]["verification"]["business"] == "pending"
    for key in ("MP-1", "MP-2", "MP-3", "MP-4"):
        assert rows[key]["value"] is None and rows[key]["included_in"]
        supplement = rows[key]["supplementary_results"][0]
        assert supplement["kind"] == "statistical_reference"
        assert supplement["year"] == 2025 and supplement["supplements_result_id"] == rows[key]["id"]
    assert rows["RS-3"]["value"] == 6_000_000
    assert a.get("/api/results", params={"region": "朝阳", "year": 2025}).json()["results"] == []
    assert a.get("/api/results", params={"region": "海淀", "year": 2024}).json()["results"] == []


def test_recalculate_and_scenario_are_owned_and_do_not_replace_reference(visitors):
    a, b = visitors
    out = a.post(f"/api/results/{BASE}RS-3/recalculate", json={}).json()
    assert out["result"]["value"] == pytest.approx(6_136_134.466)
    assert out["steps"] and out["source_refs"]
    assert out["interpretations"] and all(s.startswith("系统复核说明（非报告原文）：") for s in out["interpretations"])
    detail = a.get(out["analysis_url"]).json()
    assert detail["calculations"][0]["result"]["value"] == out["result"]["value"]
    assert b.get(out["analysis_url"]).status_code == 404
    assert a.get(f"/api/results/{BASE}RS-3").json()["value"] == 6_000_000
    scenario = a.post(f"/api/results/{BASE}RS-3/recalculate", json={"overrides": {"carbon_price": 120}}).json()
    assert scenario["kind"] == "scenario"
    assert scenario["result"]["value"] == pytest.approx(6_946_567.32)
    assert len(a.get("/api/results").json()["analyses"]) == 2
    assert b.get("/api/results").json()["analyses"] == []
    for table in ("evidence", "param_state", "audit"):
        assert web.svc.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize("overrides", [{"carbon_price": True}, {"carbon_price": -1}, {"carbon_price": "NaN"}, {"unknown": 123}])
def test_invalid_scenario_cannot_save_plausible_result(visitors, overrides):
    a, _ = visitors
    response = a.post(f"/api/results/{BASE}RS-3/recalculate", json={"overrides": overrides})
    assert response.status_code == 422
    assert a.get("/api/results").json()["analyses"] == []


def test_no_input_means_no_fake_recalculation(visitors):
    a, _ = visitors
    assert a.post(f"/api/results/{BASE}CULTURE/recalculate", json={}).status_code == 422
    assert a.post("/api/results/nonexistent/recalculate", json={}).status_code == 404


def test_comparable_real_prices_and_incompatible_gep(visitors):
    a, _ = visitors
    left = a.get("/api/results", params={"region": "北京", "year": 2024}).json()["results"][0]
    right = a.get("/api/results", params={"region": "北京", "year": 2025}).json()["results"][0]
    out = a.post("/api/compare", json={"left_id": left["id"], "right_id": right["id"]}).json()
    assert out["comparable"] is True
    assert out["delta"]["absolute"] == -5
    assert out["delta"]["relative_percent"] == pytest.approx(-5 / 111 * 100)
    assert "不代表GEP" in out["notice"]
    mixed = a.post("/api/compare", json={"left_id": left["id"], "right_id": BASE+"GEP"}).json()
    assert not mixed["comparable"] and mixed["delta"] is None and mixed["reasons"]


def test_guest_writes_denied_and_maintainer_login_logout(visitors):
    a, b = visitors
    for path in ("/api/source/text", "/api/source/file", "/api/change"):
        assert a.post(path, json={}).status_code == 403
    assert a.get("/api/access").json()["role"] == "visitor"
    assert a.post("/api/access/login", json={"token": "wrong"}).status_code == 401
    assert a.post("/api/access/login", json={"token": "product-api-test-only-maintainer"}).status_code == 200
    assert a.get("/api/access").json()["role"] == "maintainer"
    assert b.get("/api/access").json()["role"] == "visitor"
    a.post("/api/access/logout")
    assert a.post("/api/source/text", json={}).status_code == 403


def test_cookie_tamper_rotation_and_cross_origin(visitors, monkeypatch):
    a, b = visitors
    logged_in = a.post("/api/access/login", json={"token": "product-api-test-only-maintainer"})
    assert all("httponly" in x.lower() for x in logged_in.headers.get_list("set-cookie"))
    admin = a.cookies.get("gep_maintainer")
    b.cookies.set("gep_maintainer", admin)
    assert b.get("/api/access").json()["role"] == "visitor"
    cookie = a.cookies.get("gep_visitor")
    ws = workspace(str(web.svc.root.resolve()))
    assert ws.verify(cookie[:-1] + ("a" if cookie[-1] != "a" else "b"), "visitor", 30*86400) is None
    monkeypatch.setenv("GEP_ADMIN_TOKEN", "rotated-product-test-token")
    assert a.get("/api/access").json()["role"] == "visitor"
    assert a.post("/api/reports", json={"result_ids": [BASE+"GEP"]}, headers={"Origin": "https://unrelated.example"}).status_code == 403
    rejected = a.post("/api/reports", json={"result_ids": [BASE+"GEP"]}, headers={"Origin": "http://["})
    assert rejected.status_code == 403 and rejected.headers["x-request-id"]


def test_same_requested_session_id_is_private_and_trace_is_persisted(visitors, monkeypatch):
    a, b = visitors
    history = {}
    async def events(message, session_id, region, year, *, on_tool_event=None):
        history.setdefault(session_id, []).append(message)
        if on_tool_event:
            await on_tool_event({"name": "query_results", "phase": "end", "arguments": {"region": region, "year": year}, "result": {"value": 123}})
        yield {"type": "activity", "id": "call1", "state": "done", "label": "查阅成果"}
        yield {"type": "done", "text": "、".join(history[session_id])}
    monkeypatch.setattr(web.agent, "events", events)
    first = completed(a.post("/api/chat", json={"message": "甲的问题", "session_id": "same-name"}))
    other = completed(b.post("/api/chat", json={"message": "乙的问题", "session_id": "same-name"}))
    assert first["text"] == "甲的问题" and other["text"] == "乙的问题"
    follow = completed(a.post("/api/chat", json={"message": "甲的追问", "session_id": "same-name"}))
    assert follow["text"] == "甲的问题、甲的追问"
    trace = a.get(first["analysis_url"] + "/trace")
    assert trace.status_code == 200 and trace.json()["tool_calls"][0]["arguments"]["year"] == 2025
    assert b.get(first["analysis_url"] + "/trace").status_code == 404


@pytest.mark.parametrize("format_", ["html", "docx"])
def test_real_download_freezes_results_citations_and_calculation(visitors, format_):
    a, b = visitors
    calc = a.post(f"/api/results/{BASE}RS-3/recalculate", json={}).json()
    response = a.post("/api/reports", json={"result_ids": [BASE+"RS-3"], "analysis_ids": [calc["analysis_id"]], "title": "海淀固碳复核简报", "format": format_})
    assert response.status_code == 200, response.text
    report = response.json()
    doc = a.get(report["download_url"])
    assert doc.status_code == 200 and "attachment" in doc.headers["content-disposition"]
    if format_ == "docx":
        with ZipFile(io.BytesIO(doc.content)) as z:
            text = z.read("word/document.xml").decode()
    else:
        text = doc.text
    for term in ("海淀固碳复核简报", "固碳", "613.6134", "SHA256", "来源", "审定", "式5-6"):
        assert term in text
    assert b.get(report["download_url"]).status_code == 404
    assert b.get(f"/api/reports/{report['id']}/manifest").status_code == 404
    frozen = a.get(f"/api/reports/{report['id']}/manifest").json()
    assert frozen["results"][0]["value"] == 6_000_000
    assert frozen["analyses"][0]["calculations"][0]["result"]["value"] == pytest.approx(6_136_134.466)
    assert b.post("/api/reports", json={"analysis_ids": [calc["analysis_id"]]}).status_code == 404


def test_export_escapes_user_content_and_rejects_empty_selection(visitors):
    a, _ = visitors
    assert a.post("/api/reports", json={}).status_code == 422
    out = a.post("/api/reports", json={"result_ids": [BASE+"GEP"], "title": '<script>alert("x")</script>', "format": "html"}).json()
    doc = a.get(out["download_url"]).text
    assert "<script>" not in doc and "&lt;script&gt;" in doc


def test_comparison_export_contains_actual_two_years_and_delta(visitors):
    a, _ = visitors
    left = a.get("/api/results", params={"region": "北京", "year": 2024}).json()["results"][0]
    right = a.get("/api/results", params={"region": "北京", "year": 2025}).json()["results"][0]
    compared = a.post("/api/compare", json={"left_id": left["id"], "right_id": right["id"]}).json()
    out = a.post("/api/reports", json={"analysis_ids": [compared["analysis_id"]], "format": "html"}).json()
    text = a.get(out["download_url"]).text
    for term in ("2024", "2025", "111", "106", "-5", "-4.5045", "不代表GEP", "引用片段 SHA256"):
        assert term in text


def test_cancel_closes_underlying_runtime_and_archives_partial_activity(visitors):
    from gep_web.product import chat_response
    a, _ = visitors
    a.get("/api/access")
    ws = workspace(str(web.svc.root.resolve()))
    owner = ws.verify(a.cookies.get("gep_visitor"), "visitor", 30*86400)
    closed = []
    async def events(*args):
        try:
            yield {"type": "activity", "id": "pending", "state": "running", "label": "查询成果"}
            await asyncio.sleep(60)
        finally:
            closed.append(True)
    async def check():
        request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="cancel-test"))
        response = await chat_response(web.Chat(message="中断测试"), request, SimpleNamespace(events=events))
        await anext(response.body_iterator)
        await response.body_iterator.aclose()
    asyncio.run(check())
    assert closed == [True]
    record = ws.get_analysis(owner, ws.list_analyses(owner, "海淀", 2025)[0]["id"])
    assert record["status"] == "interrupted" and record["events"][0]["state"] == "interrupted"


def test_direct_recalculation_turn_keeps_sources_without_query(visitors, monkeypatch):
    from gep_core.results import ResultCatalog
    a, _ = visitors
    calculation = ResultCatalog(web.svc.root).recalculate(BASE+"RS-3")
    async def events(*args):
        yield {"type": "activity", "id": "recalc-only", "state": "done", "recalculation": calculation}
        yield {"type": "done", "text": "已按报告参数复算"}
    monkeypatch.setattr(web.agent, "events", events)
    done = completed(a.post("/api/chat", json={"message": "再算一遍"}))
    record = a.get(done["analysis_url"]).json()
    assert BASE+"RS-3" in record["result_ids"]
    assert record["source_refs"] and record["calculations"][0]["baseline"]["value"] == 6_000_000


def test_report_partial_quantity_is_not_replaced_with_missing_text():
    from gep_core.reporting import calculation_blocks
    values = list(calculation_blocks({"steps": [{"value": None, "unit": "元/年", "partial": {"value": 123, "substituted": "100+23", "covers": ["森林"]}}]}))
    assert any("123 元/年" in str(value) for _, value in values)
    assert not any("未提供分项值" in str(value) for _, value in values)


def test_brief_indexes_repeated_sources_once_without_losing_exact_calculation():
    from gep_core.reporting import build_brief, render_html
    from gep_core.results import ResultCatalog
    catalog = ResultCatalog(web.svc.root)
    result = catalog.get_result(BASE+"RS-3")
    calculation = catalog.recalculate(BASE+"RS-3")
    analysis = {"id": "test-source-index", "title": "固碳复核", "region": "海淀", "year": 2025,
                "question": "复核固碳", "calculations": [calculation], "source_refs": result["source_refs"]}
    payload = build_brief("固碳简报", [result], [analysis])
    text = render_html(payload).decode()
    import html
    for ref in result["source_refs"]:
        assert text.count("<blockquote>" + html.escape(ref["quote"], quote=True) + "</blockquote>") == 1
    for value in ("来源定位", "来源索引与原文摘录", "本次计算摘要", "613.6134", "式5-6"):
        assert value in text
    assert payload["analyses"][0]["calculations"][0]["result"]["value"] == pytest.approx(6_136_134.466)


def test_report_request_generates_private_download_with_prior_turn_evidence(visitors, monkeypatch):
    from gep_core.results import ResultCatalog
    a, b = visitors
    calculation = ResultCatalog(web.svc.root).recalculate(BASE+"RS-3")
    async def events(message, *args):
        if message == "先复算":
            yield {"type": "activity", "id": "calc", "state": "done", "recalculation": calculation}
        else:
            yield {"type": "activity", "id": "prepare", "state": "done", "report_request": {
                "result_ids": [BASE+"RS-3"], "title": "两轮固碳简报", "format": "docx"}}
        yield {"type": "done", "text": "完成当前分析"}
    monkeypatch.setattr(web.agent, "events", events)
    first = completed(a.post("/api/chat", json={"message": "先复算", "session_id": "report-flow"}))
    second = completed(a.post("/api/chat", json={"message": "生成简报", "session_id": "report-flow"}))
    assert second["report"]["download_url"]
    assert a.get(second["report"]["download_url"]).content.startswith(b"PK")
    assert b.get(second["report"]["download_url"]).status_code == 404
    record = a.get(second["analysis_url"]).json()
    assert record["related_analysis_ids"] == [first["analysis_id"]]
    assert record["reports"][0]["download_url"] == second["report"]["download_url"]
    assert a.get(first["analysis_url"]).json()["reports"][0]["id"] == second["report"]["id"]
    manifest = a.get(f"/api/reports/{second['report']['id']}/manifest").json()
    assert len(manifest["analyses"]) == 2
    assert manifest["analyses"][0]["calculations"][0]["result"]["value"] == pytest.approx(6_136_134.466)


def test_report_render_failure_keeps_analysis_and_does_not_claim_download(visitors, monkeypatch):
    import gep_web.product as product
    a, _ = visitors
    async def events(*args):
        yield {"type": "activity", "id": "prepare", "state": "done", "report_request": {"result_ids": [BASE+"GEP"], "title": "简报", "format": "docx"}}
        yield {"type": "done", "text": "已整理资料"}
    def fail(_):
        raise RuntimeError("test renderer failure")
    monkeypatch.setattr(web.agent, "events", events)
    monkeypatch.setattr(product, "render_docx", fail)
    out = completed(a.post("/api/chat", json={"message": "做一份简报"}))
    assert "report" not in out and out["report_error"]
    assert a.get(out["analysis_url"]).status_code == 200


def test_scope_change_with_same_client_session_does_not_reuse_context(visitors, monkeypatch):
    a, _ = visitors
    seen = {}
    async def events(message, session_id, region, year):
        seen.setdefault(session_id, []).append((region, year))
        yield {"type": "done", "text": "已有上下文数：" + str(len(seen[session_id]))}
    monkeypatch.setattr(web.agent, "events", events)
    for region, year in (("海淀", 2025), ("海淀", 2024), ("朝阳", 2025)):
        out = completed(a.post("/api/chat", json={"message": "查看结果", "session_id": "same", "region": region, "year": year}))
        assert out["text"] == "已有上下文数：1"
    assert len(seen) == 3


def test_restored_workspace_permissions_are_private(tmp_path):
    from gep_web.workspace import Workspace
    directory = tmp_path / "workbench"
    directory.mkdir(mode=0o755)
    for name in ("cookie.key", "maintainer.token"):
        (directory / name).write_text("restored-test-secret")
        (directory / name).chmod(0o644)
    ws = Workspace(tmp_path)
    assert directory.stat().st_mode & 0o777 == 0o700
    for path in (directory / "cookie.key", directory / "maintainer.token", ws.db_path):
        assert path.stat().st_mode & 0o777 == 0o600


def test_close_failure_still_preserves_interrupted_analysis(visitors):
    from gep_web.product import chat_response
    a, _ = visitors
    a.get("/api/access")
    ws = workspace(str(web.svc.root.resolve()))
    owner = ws.verify(a.cookies.get("gep_visitor"), "visitor", 30*86400)
    async def events(*args):
        try:
            yield {"type": "activity", "id": "pending", "state": "running", "label": "查阅成果"}
        finally:
            raise RuntimeError("test close failure")
    async def check():
        request = SimpleNamespace(state=SimpleNamespace(workspace=ws, owner=owner, request_id="close-test"))
        response = await chat_response(web.Chat(message="停止时关闭异常"), request, SimpleNamespace(events=events))
        await anext(response.body_iterator)
        with pytest.raises(RuntimeError, match="test close failure"):
            await response.body_iterator.aclose()
    asyncio.run(check())
    record = ws.get_analysis(owner, ws.list_analyses(owner, "海淀", 2025)[0]["id"])
    assert record["status"] == "interrupted" and record["events"][0]["state"] == "interrupted"
