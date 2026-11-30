"""GEP workbench backend.

Accounting views call gep_core.service directly. Chat uses nanobot's runtime callbacks;
its agent reaches the same data directory through the existing GEP MCP server.

Run: uvicorn gep_web.app:app --host 0.0.0.0 --port 8780
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import logging
import re
import sys
import threading
from copy import deepcopy
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gep_core.service import GepService, _headline, norm_region  # noqa: E402
from gep_core.store import Evidence  # noqa: E402
from gep_core.rules import _norm_text  # noqa: E402
from gep_web.agent import AgentRuntime  # noqa: E402
from gep_web.product import install_product_routes, chat_response, capture_assets  # noqa: E402

STATIC = Path(__file__).parent / "static"


def asset_version(directory: Path) -> str:
    """Version the complete module graph, including HTML and CSS, as one release."""
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()):
        digest.update(path.relative_to(directory).as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


ASSET_VERSION = asset_version(STATIC)


class WorkbenchStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


agent = AgentRuntime()
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    runtime = agent

    async def warmup():
        try:
            # Connect local tools in advance; start() sends no model request and
            # its existing lock also coordinates any simultaneous first chat.
            await runtime.start()
        except Exception:
            log.exception("Agent warmup failed; the next chat will retry initialization.")

    task = asyncio.create_task(warmup()) if runtime.config_path.is_file() else None
    try:
        yield
    finally:
        if task is not None:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await runtime.aclose()


app = FastAPI(title="GEP 生态价值助手", version="1.0.0", lifespan=lifespan)
svc = GepService()
LOCK = threading.Lock()  # one sqlite connection shared by the thread pool
install_product_routes(app, lambda: svc)


def locked(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        with LOCK:
            return fn(*a, **kw)
    return wrapper


def _best_compute(s: GepService, code: str, region: str, year: int) -> dict:
    """Prefer a complete result, then coverage; keep the regional default on ties."""
    def rank(result):
        done, count = map(int, result["done"].split("/"))
        return (result["state"] == "computed", done / count if count else 0)

    best = s.compute(code, region, year)
    for mid in s.kb.methods[code]:
        if mid == best["method"]:
            continue
        r = s.compute(code, region, year, mid)
        if rank(r) > rank(best):
            best = r
    return best


# -- views -----------------------------------------------------------------
class XuannvAnalysis(BaseModel):
    region: str = "海淀"
    year: int = Field(default=2025, ge=1900, le=2100)
    operation: str = "area"
    geometry: dict | list[float] | None = None
    class_code: str = ""
    points: list[list[float]] | None = None
    months: list[str] | None = None
    soil_inputs: dict | None = None
    class_codes: list[str] | None = None
    top_k: int = Field(default=10, ge=1, le=30)
    post_processed: bool = False


@app.get("/api/xuannv")
def xuannv_status():
    return svc.xuannv_status()


@app.post("/api/xuannv/analyze")
def xuannv_analyze(body: XuannvAnalysis, request: Request):
    # No SQLite access: do not hold the accounting lock during model inference.
    result = svc.analyze_xuannv(**body.model_dump())
    if not result.get("error"):
        capture_assets(request, {"remote_sensing": result})
        record = request.state.workspace.save_analysis(request.state.owner, {
            "title": "遥感空间统计 · " + body.operation, "region": norm_region(body.region), "year": body.year,
            "kind": "spatial", "status": "complete", "question": "按指定范围统计遥感数据", "answer": result.get("notice", ""),
            "events": [{"type": "activity", "state": "done", "label": "空间统计", "remote_sensing": result}],
            "calculations": [result["calculation"]] if result.get("calculation") else [],
            "limitations": [result.get("notice", "遥感分析不代表业务审定。")],
            "tool_calls": [{"name": "analyze_xuannv", "phase": "end", "arguments": body.model_dump(), "result": result}],
        })
        result = {**result, "analysis_id": record["id"]}
    return result


@app.get("/api/xuannv/records/{record_id}/{filename}")
def xuannv_record(record_id: str, filename: str, request: Request):
    if not re.fullmatch(r"[a-f0-9]{24}", record_id) or filename not in {"record.json", "map.png"}:
        raise HTTPException(404, "记录不存在")
    if not request.state.workspace.owns_asset(request.state.owner, record_id):
        raise HTTPException(404, "当前浏览器没有这条空间分析记录")
    base = (svc.root/"remote_sensing").resolve()
    path = (base/record_id/filename).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise HTTPException(404, "记录不存在")
    return FileResponse(path, media_type="image/png" if filename.endswith(".png") else "application/json")


@app.get("/api/overview")
@locked
def overview(region: str = "海淀", year: int = 2025):
    region = norm_region(region)
    db = svc.store.db
    # total_changes catches edits through this connection; data_version catches
    # committed changes from the CLI/MCP or any other database connection.
    revision = (db.total_changes, db.execute("PRAGMA data_version").fetchone()[0])
    return deepcopy(_overview(svc, region, year, revision))


@functools.lru_cache(maxsize=32)
def _overview(s, region, year, revision):
    """Reuse unchanged formal computations, never a visitor's chat or scenario."""
    rows, total, partial = [], 0.0, 0.0
    for code, reg in s.kb.meta["subjects"].items():
        m = s.kb.method_for(code, region)
        if m is None:
            rows.append({"code": code, "name": reg["name"], "group": reg["group"], "in_kb": False})
            continue
        res = _best_compute(s, code, region, year)
        head = _headline(res)
        if head["kind"] == "computed":
            total += head["value"]
        elif head["kind"] == "partial":
            partial += head["value"]
        done, n = (int(x) for x in res["done"].split("/"))
        rows.append({"code": code, "name": reg["name"], "group": reg["group"], "in_kb": True,
                     "method": res["method"], "method_name": res["method_name"], "done": done, "n": n,
                     "default_method": res["method"] == s.kb.method_for(code, region).id,
                     "headline": head, "open_index": res["open_index"]})
    return {"region": region, "year": year, "subjects": rows,
            "total": {"computed": None, "partial": None, "aggregatable": False,
                      "notice": "科目可能来自不同方法或有重复范围，不能直接相加作为GEP。",
                      "n_computed": sum(r.get("headline", {}).get("kind") == "computed" for r in rows),
                      "n_partial": sum(r.get("headline", {}).get("kind") == "partial" for r in rows)}}


@app.get("/api/subject/{code}")
@locked
def subject(code: str, region: str = "海淀", year: int = 2025, method: str | None = None):
    s = svc
    if code not in s.kb.subjects:
        raise HTTPException(404, f"科目 {code} 未录入方法")
    res = s.compute(code, region, year, method)
    if "error" in res:
        raise HTTPException(400, res["message"])
    plan = s.plan(code, region, year, res["method"])
    for p in plan["params"]:
        st = s.store.state(plan["region"], year, p["param_key"])
        ev = s.store.evidence(st["evidence_id"]) if st["evidence_id"] else None
        if ev:
            p["evidence"] = {k: ev[k] for k in ("id", "value", "unit", "grade", "source", "data_year", "scope",
                                                 "channel", "snippet", "snapshot", "created_at")}
    info = s.method(code, region)
    return {"compute": {**{k: v for k, v in res.items() if k != "parts"}, "headline": _headline(res)}, "plan": plan,
            "methods": [{"id": m["id"], "name": m.get("name"), "default_here": m.get("default_here", False),
                         "priority_note": m.get("priority_note")} for m in info["methods"]],
            "subject": {k: info.get(k) for k in ("code", "name", "group", "definition", "notes", "standards")}}


@app.get("/api/evidence/{eid}")
@locked
def evidence(eid: int):
    s = svc
    ev = s.store.evidence(eid)
    if ev is None:
        raise HTTPException(404, "证据不存在")
    ctx = None
    snap = Path(ev["snapshot"]) if ev.get("snapshot") else None
    if snap and snap.is_file() and ev.get("snippet"):
        text = snap.read_text(errors="ignore")
        head = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        # same normalisation as V-04: PDF extraction leaves control chars where symbols were
        flat = _norm_text(text)
        probe = _norm_text(ev["snippet"])
        i = flat.find(probe)
        ctx = {"source_line": head[:120], "snapshot_file": snap.name, "before": flat[max(0, i - 300):i] if i >= 0 else "",
               "match": ev["snippet"], "after": flat[i + len(probe):i + len(probe) + 300] if i >= 0 else "",
               "found": i >= 0}
    source_url = head.removeprefix("URL: ").strip() if ctx and head.startswith("URL: ") else None
    return {**ev, "context": ctx, "source_url": source_url}


@app.get("/api/audit")
@locked
def audit(region: str = "海淀", year: int = 2025, key: str | None = None, limit: int = 100):
    return svc.audit_log(region, year, key, limit)


# -- trial and edits -------------------------------------------------------
class WhatIf(BaseModel):
    code: str
    region: str = "海淀"
    year: int = 2025
    method: str | None = None
    overrides: dict[str, float]


@app.post("/api/what_if")
@locked
def what_if(body: WhatIf):
    s = svc
    out = s.what_if(body.code, body.region, body.year, body.overrides, body.method)
    if out.get("error"):
        return out
    out["impact"] = s.impact(body.region, body.year, body.overrides)
    return out


class Candidate(BaseModel):
    code: str
    region: str = "海淀"
    year: int = 2025
    param_key: str
    value: float
    unit: str
    source: str
    snippet: str
    snapshot: str
    data_year: int
    scope: str
    second_value: float | None = None
    method: str = ""
    reason: str = ""
    actor: str = Field("user", max_length=40)


def _ev(c: Candidate) -> Evidence:
    return Evidence(region=c.region, year=c.year, param_key=c.param_key, value=c.value, unit=c.unit,
                    channel="lookup", source=c.source, snippet=c.snippet, snapshot=c.snapshot,
                    data_year=c.data_year, scope=c.scope, method=c.method or "人工录入",
                    extra={"second_value": c.second_value} if c.second_value is not None else {})


@app.post("/api/check")
@locked
def check(c: Candidate):
    return svc.check_candidate(_ev(c), c.code)


@app.post("/api/change")
@locked
def change(c: Candidate):
    s = svc
    actor = f"user:{c.actor.strip() or '未署名'}"
    st = s.store.state(norm_region(c.region), c.year, c.param_key)
    if not st["evidence_id"] and not st["locked"]:
        out = s.submit(_ev(c), c.code, actor)  # first value for this parameter
        out["impact"] = s.impact(c.region, c.year, {c.param_key: c.value}) if out.get("check_state") == "V1" else []
        out["changed"] = out.get("check_state") == "V1"
        return out
    return s.change_param(_ev(c), c.code, c.reason, actor)


class SourceText(BaseModel):
    text: str
    title: str
    actor: str = "user"


@app.post("/api/source/text")
@locked
def source_text(body: SourceText):
    return svc.snapshot_text(body.text, body.title, f"user:{body.actor}")


@app.post("/api/source/file")
async def source_file(file: UploadFile = File(...), actor: str = Form("user")):
    data = await file.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "文件超过 20MB")
    with LOCK:
        return svc.snapshot_file(data, file.filename or "upload.txt", f"user:{actor}")


# -- chat and public activity stream ---------------------------------------
class Chat(BaseModel):
    message: str = Field(min_length=1, max_length=16000)
    session_id: str = Field(default_factory=lambda: f"workbench-{uuid4()}", pattern=r"^[A-Za-z0-9_-]{1,80}$")
    region: str = Field(default="海淀", min_length=1, max_length=80)
    year: int = Field(default=2025, ge=1900, le=2100)


@app.post("/api/chat")
async def chat(body: Chat, request: Request):
    return await chat_response(body, request, agent, svc)


@app.get("/api/health")
async def health():
    return {"core": True, "agent": agent.status == "ready", "agent_status": agent.status}


@app.get("/")
def index():
    # Relative ES module imports inherit this directory, so cached modules from
    # an older UI cannot be combined with a new page after a deployment.
    content = (STATIC / "index.html").read_text().replace("/static/", f"/static/{ASSET_VERSION}/")
    return HTMLResponse(content, headers={"Cache-Control": "no-store", "X-GEP-UI-Version": ASSET_VERSION})


# Keep the unversioned path for existing links, but require revalidation there too.
app.mount(f"/static/{ASSET_VERSION}", WorkbenchStaticFiles(directory=STATIC), name="release_static")
app.mount("/static", WorkbenchStaticFiles(directory=STATIC), name="static")
