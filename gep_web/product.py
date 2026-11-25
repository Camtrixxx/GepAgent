"""HTTP contract for versioned public results and browser-owned analyses."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
import secrets
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from gep_core.reporting import build_brief, render_docx, render_html
from gep_core.service import norm_region
from gep_web.workspace import Workspace

log = logging.getLogger(__name__)


@lru_cache(maxsize=32)
def workspace(root: str):
    return Workspace(Path(root))


def catalog(svc):
    from gep_core.results import ResultCatalog
    return ResultCatalog(svc.root)


def export_analyses(ws, owner, identifiers):
    """Follow server-owned references, never IDs supplied by a different browser."""
    found = {}
    pending = list(identifiers)
    while pending and len(found) < 40:
        identifier = pending.pop(0)
        if identifier in found:
            continue
        record = ws.get_analysis(owner, identifier)
        found[identifier] = record
        pending.extend(key for key in record.get("related_analysis_ids", []) if key not in found)
    return sorted(found.values(), key=lambda r: r["created_at"])


class Login(BaseModel):
    token: str = Field(min_length=1, max_length=512)


class Recalculation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    overrides: dict = Field(default_factory=dict, max_length=10)


class Comparison(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_id: str = Field(min_length=1, max_length=160)
    right_id: str = Field(min_length=1, max_length=160)


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result_ids: list[str] = Field(default_factory=list, max_length=40)
    analysis_ids: list[str] = Field(default_factory=list, max_length=10)
    title: str = Field(default="生态价值简报", min_length=1, max_length=160)
    format: Literal["html", "docx"] = "docx"


def install_product_routes(app, get_service):
    @app.middleware("http")
    async def identity(request: Request, call_next):
        ws = workspace(str(get_service().root.resolve()))
        owner = ws.verify(request.cookies.get("gep_visitor"), "visitor", 30 * 86400)
        new_owner = owner is None
        owner = owner or secrets.token_hex(16)
        admin = ws.verify(request.cookies.get("gep_maintainer"), "maintainer", 12 * 3600) == owner
        authorization = request.headers.get("authorization", "")
        if authorization.startswith("Bearer ") and ws.token_matches(authorization[7:]):
            admin = True
        request.state.workspace = ws
        request.state.owner = owner
        request.state.role = "maintainer" if admin else "visitor"
        request.state.request_id = secrets.token_hex(16)
        origin = request.headers.get("origin")
        denied_headers = {"X-Request-ID": request.state.request_id, "Cache-Control": "no-store"}
        try:
            foreign_origin = bool(origin and urlsplit(origin).netloc != request.headers.get("host"))
        except ValueError:
            foreign_origin = True
        if request.method not in {"GET", "HEAD", "OPTIONS"} and foreign_origin:
            return JSONResponse({"error": "E_ORIGIN", "message": "请从本工作台提交请求。"}, status_code=403, headers=denied_headers)
        if request.method == "POST" and request.url.path in {"/api/change", "/api/source/text", "/api/source/file"} and not admin:
            return JSONResponse({"error": "E_PERMISSION", "message": "修改共享核算资料需要维护者权限；公开查询与试算仍可使用。"}, status_code=403, headers=denied_headers)
        response = await call_next(request)
        if new_owner:
            response.set_cookie("gep_visitor", ws.sign("visitor", owner), httponly=True, samesite="lax",
                                secure=request.url.scheme == "https", max_age=30 * 86400)
        response.headers["X-Request-ID"] = request.state.request_id
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/access", tags=["access"])
    def access(request: Request):
        return {"role": request.state.role, "can_edit": request.state.role == "maintainer",
                "public_access": True, "analysis_scope": "current_browser",
                "notice": "公开查询无需登录。分析记录仅当前浏览器可访问；清除浏览器身份后不能自动找回。"}

    @app.post("/api/access/login", tags=["access"])
    def login(body: Login, request: Request, response: Response):
        ws = request.state.workspace
        if not ws.token_matches(body.token):
            raise HTTPException(401, "维护令牌不正确")
        response.set_cookie("gep_maintainer", ws.sign("maintainer", request.state.owner), httponly=True,
                            samesite="strict", secure=request.url.scheme == "https", max_age=12 * 3600)
        return {"role": "maintainer", "can_edit": True}

    @app.post("/api/access/logout", tags=["access"])
    def logout(response: Response):
        response.delete_cookie("gep_maintainer")
        return {"role": "visitor", "can_edit": False}

    @app.get("/api/results", tags=["results"])
    def results(request: Request, region: str = "海淀", year: int = 2025, query: str = ""):
        if not 1900 <= year <= 2100 or len(region) > 80 or len(query) > 200:
            raise HTTPException(422, "地区、核算年或查询条件无效")
        region = norm_region(region)
        c = catalog(get_service())
        data = c.query(region, year, query)
        return {**data, "region": region, "year": year, "datasets": c.list_datasets(region, year)["datasets"],
                "analyses": request.state.workspace.list_analyses(request.state.owner, region, year)}

    @app.get("/api/datasets/{dataset_id}", tags=["results"])
    def dataset(dataset_id: str):
        try:
            return catalog(get_service()).get_dataset(dataset_id)
        except KeyError:
            raise HTTPException(404, "成果版本不存在")

    @app.get("/api/results/{result_id}", tags=["results"])
    def result(result_id: str):
        try:
            return catalog(get_service()).get_result(result_id)
        except KeyError:
            raise HTTPException(404, "成果不存在")

    @app.post("/api/results/{result_id}/recalculate", tags=["results"])
    def recalculate(result_id: str, body: Recalculation, request: Request):
        c = catalog(get_service())
        try:
            base = c.get_result(result_id)
            calculation = c.recalculate(result_id, body.overrides or None)
        except KeyError:
            raise HTTPException(404, "成果不存在")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        if calculation.get("error"):
            raise HTTPException(422, calculation.get("message", "当前结果缺少完整的复算输入"))
        record = request.state.workspace.save_analysis(request.state.owner, {
            "title": base["name"] + (" · 情景试算" if body.overrides else " · 报告复核"),
            "region": base["region"], "year": base["year"], "kind": calculation["kind"], "status": "complete",
            "question": "按所选报告参数复算" + (f"，碳价情景：{body.overrides['carbon_price']} 元/吨二氧化碳，其他参数保持不变。" if body.overrides else ""),
            "answer": "计算结果与原报告分别保留；本次计算不代表业务审定。", "events": [],
            "calculations": [calculation], "limitations": calculation.get("limitations", []),
            "source_refs": calculation.get("source_refs", []), "result_ids": [result_id],
            "request_id": request.state.request_id,
            "tool_calls": [{"name": "recalculate_result", "phase": "end", "arguments": {"result_id": result_id, "overrides": body.overrides},
                            "result": calculation, "recorded_at": datetime.now(timezone.utc).isoformat()}],
        })
        return {**calculation, "analysis_id": record["id"], "analysis_url": f"/api/analyses/{record['id']}"}

    @app.post("/api/compare", tags=["results"])
    def compare(body: Comparison, request: Request):
        try:
            data = catalog(get_service()).compare(body.left_id, body.right_id)
        except KeyError:
            raise HTTPException(404, "对比所需成果不存在；请先补充对应年份资料")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        left = data["left"]
        record = request.state.workspace.save_analysis(request.state.owner, {
            "title": left["name"] + " · 对比", "region": left["region"], "year": data["right"]["year"],
            "kind": "comparison", "status": "complete", "question": "比较两项指定版本的成果", "answer": data.get("notice", ""),
            "events": [{"type": "activity", "kind": "compare", "label": "比较成果", "state": "done", "comparison": data}],
            "calculations": [], "comparison": data, "limitations": data.get("reasons", []),
            "source_refs": data.get("source_refs", []), "result_ids": [body.left_id, body.right_id],
            "request_id": request.state.request_id,
            "tool_calls": [{"name": "compare_results", "phase": "end", "arguments": body.model_dump(), "result": data,
                            "recorded_at": datetime.now(timezone.utc).isoformat()}],
        })
        return {**data, "analysis_id": record["id"]}

    @app.get("/api/analyses/{analysis_id}", tags=["analyses"])
    def analysis(analysis_id: str, request: Request):
        try:
            return request.state.workspace.get_analysis(request.state.owner, analysis_id)
        except KeyError:
            raise HTTPException(404, "当前浏览器没有这条分析记录")

    @app.get("/api/analyses/{analysis_id}/trace", tags=["analyses"])
    def analysis_trace(analysis_id: str, request: Request):
        record = analysis(analysis_id, request)
        return JSONResponse(record, headers={"Content-Disposition": f'attachment; filename="gep-trace-{analysis_id}.json"'})

    @app.post("/api/reports", tags=["reports"])
    def report(body: Brief, request: Request):
        if not body.result_ids and not body.analysis_ids:
            raise HTTPException(422, "请至少选择一项成果或分析")
        try:
            c = catalog(get_service())
            rows = [c.get_result(key) for key in dict.fromkeys(body.result_ids)]
            analyses = export_analyses(request.state.workspace, request.state.owner, list(dict.fromkeys(body.analysis_ids)))
        except KeyError:
            raise HTTPException(404, "所选成果或当前浏览器的分析记录不存在")
        payload = build_brief(body.title.strip() or "生态价值简报", rows, analyses)
        data = render_docx(payload) if body.format == "docx" else render_html(payload)
        return request.state.workspace.save_export(request.state.owner, body.format, payload, data)

    @app.get("/api/reports/{report_id}/download", tags=["reports"])
    def download(report_id: str, request: Request):
        try:
            record, path = request.state.workspace.get_export(request.state.owner, report_id)
        except KeyError:
            raise HTTPException(404, "当前浏览器没有这份简报")
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if record["format"] == "docx" else "text/html"
        return FileResponse(path, media_type=media, filename=f"GEP简报-{report_id[:8]}.{record['format']}")

    @app.get("/api/reports/{report_id}/manifest", tags=["reports"])
    def report_manifest(report_id: str, request: Request):
        try:
            record, _ = request.state.workspace.get_export(request.state.owner, report_id)
            return json.loads(record["payload"])
        except KeyError:
            raise HTTPException(404, "当前浏览器没有这份简报")


def capture_assets(request, event):
    remote = event.get("remote_sensing") or {}
    for url in (remote.get("record_url", ""), (remote.get("image") or {}).get("url", "")):
        match = re.fullmatch(r"/api/xuannv/records/([a-f0-9]{24})/(?:record.json|map.png)", url)
        if match:
            request.state.workspace.grant_asset(request.state.owner, match[1])


async def chat_response(body, request, runtime, service=None):
    ws, owner = request.state.workspace, request.state.owner
    session = ws.session_key(owner, f"{norm_region(body.region)}:{body.year}:{body.session_id}")

    async def stream():
        events, calls, answer, saved = {}, [], "", False

        async def capture(event):
            calls.append({**event, "recorded_at": datetime.now(timezone.utc).isoformat()})

        def finish(status, error=""):
            nonlocal saved
            if saved:
                return None
            activity = list(events.values())
            for event in activity:
                if event.get("state") == "running":
                    event["state"] = "interrupted"
            calculations = [e["recalculation"] if e.get("recalculation") else e["calculation"] for e in activity
                            if e.get("state") == "done" and (e.get("recalculation") or e.get("calculation"))]
            refs, result_ids = [], []
            previous = ws.conversation_history(owner, session, norm_region(body.region), body.year)
            for e in activity:
                referenced = list((e.get("query_result") or {}).get("results", []))
                calculation = e.get("recalculation") or {}
                if calculation.get("baseline"):
                    referenced.append(calculation["baseline"])
                comparison = e.get("comparison") or {}
                referenced.extend(x for x in (comparison.get("left"), comparison.get("right")) if x)
                refs.extend(calculation.get("source_refs") or [])
                refs.extend(comparison.get("source_refs") or [])
                for result in referenced:
                    if result.get("id"):
                        result_ids.append(result["id"])
                    refs.extend(result.get("source_refs") or [])
            refs = list({json.dumps(r, ensure_ascii=False, sort_keys=True): r for r in refs}.values())
            record = ws.save_analysis(owner, {"title": body.message[:80], "question": body.message, "answer": answer,
                "region": norm_region(body.region), "year": body.year, "kind": "conversation", "status": status,
                "events": activity, "tool_calls": calls, "calculations": calculations, "source_refs": refs,
                "result_ids": list(dict.fromkeys(result_ids)), "error": error, "request_id": request.state.request_id,
                "session_id": session, "related_analysis_ids": [a["id"] for a in previous],
                "limitations": ["对话分析不自动覆盖区域成果；引用与计算尚不代表业务审定。"] + ([error] if error else [])})
            saved = True
            return record

        iterator = None
        try:
            options = {"on_tool_event": capture} if "on_tool_event" in inspect.signature(runtime.events).parameters else {}
            iterator = runtime.events(body.message, session, norm_region(body.region), body.year, **options)
            async for event in iterator:
                if event["type"] == "activity":
                    events[event.get("id", str(len(events)))] = {**events.get(event.get("id"), {}), **event}
                    capture_assets(request, event)
                elif event["type"] == "delta":
                    answer += event.get("text", "")
                elif event["type"] in {"done", "error"}:
                    if event.get("text"):
                        answer = event["text"]
                    record = finish("complete" if event["type"] == "done" else "error", event.get("message", ""))
                    event = {**event, "analysis_id": record["id"], "analysis_url": f"/api/analyses/{record['id']}"}
                    prepared = [e["report_request"] for e in events.values() if e.get("state") == "done" and e.get("report_request")]
                    if event["type"] == "done" and prepared and service is not None:
                        try:
                            spec = prepared[-1]
                            chosen = [catalog(service).get_result(key) for key in dict.fromkeys(spec.get("result_ids", []))]
                            related = export_analyses(ws, owner, [record["id"]])
                            manifest = build_brief(spec.get("title") or "生态价值简报", chosen, related)
                            format_ = "html" if spec.get("format") == "html" else "docx"
                            document = render_html(manifest) if format_ == "html" else render_docx(manifest)
                            event["report"] = ws.save_export(owner, format_, manifest, document)
                        except Exception:
                            # The analysis is safe even if a document renderer fails.
                            log.exception("Brief rendering failed; analysis %s remains available", record["id"])
                            event["report_error"] = "简报文件生成失败；分析已保存，可从分析记录重试下载。"
                yield f"data: {json.dumps(event, ensure_ascii=False, allow_nan=False)}\n\n"
        except asyncio.CancelledError:
            finish("interrupted", "用户停止或连接中断，已完成的步骤保留。")
            raise
        finally:
            try:
                if iterator is not None and hasattr(iterator, "aclose"):
                    await iterator.aclose()
            finally:
                if not saved:
                    finish("interrupted", "回答未完整结束，已完成的步骤保留。")

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
