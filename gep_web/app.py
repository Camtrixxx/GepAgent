"""GEP workbench backend.

The accounting views call gep_core.service directly (fast, deterministic, no LLM). The chat
panel is relayed to nanobot's OpenAI-compatible API (`nanobot serve`, 127.0.0.1:8900), whose
agent reaches the same data directory through the gep MCP server.

Run: uvicorn gep_web.app:app --host 127.0.0.1 --port 8780
"""

from __future__ import annotations

import functools
import os
import re
import sys
import threading
from pathlib import Path

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gep_core.service import GepService, _headline, norm_region  # noqa: E402
from gep_core.store import Evidence  # noqa: E402

STATIC = Path(__file__).parent / "static"
AGENT_API = os.environ.get("GEP_AGENT_API", "http://127.0.0.1:8900")

app = FastAPI(title="GEP 核算工作台")
svc = GepService()
LOCK = threading.Lock()  # one sqlite connection shared by the thread pool


def locked(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        with LOCK:
            return fn(*a, **kw)
    return wrapper


def _best_compute(s: GepService, code: str, region: str, year: int) -> dict:
    """Default method, unless another method of the subject has more accepted parameters."""
    best = s.compute(code, region, year)
    done = int(best["done"].split("/")[0])
    for mid in s.kb.methods[code]:
        if mid == best["method"]:
            continue
        r = s.compute(code, region, year, mid)
        d = int(r["done"].split("/")[0])
        if d > done:
            best, done = r, d
    return best


# -- views -----------------------------------------------------------------
@app.get("/api/overview")
@locked
def overview(region: str = "海淀", year: int = 2025):
    s = svc
    region = norm_region(region)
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
            "total": {"computed": total, "partial": partial,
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
    return {"compute": {k: v for k, v in res.items() if k != "parts"}, "plan": plan,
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
        flat = re.sub(r"[\s\x00-\x1f\x7f]+", " ", text)
        probe = re.sub(r"[\s\x00-\x1f\x7f]+", " ", ev["snippet"]).strip()[:40]
        i = flat.find(probe)
        ctx = {"source_line": head[:120], "snapshot_file": snap.name, "before": flat[max(0, i - 300):i] if i >= 0 else "",
               "match": ev["snippet"], "after": flat[i + len(probe):i + len(probe) + 300] if i >= 0 else "",
               "found": i >= 0}
    return {**ev, "context": ctx}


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
    if st["state"] == "S0" and not st["evidence_id"]:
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
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "文件超过 20MB")
    with LOCK:
        return svc.snapshot_file(data, file.filename or "upload.txt", f"user:{actor}")


# -- chat relay ------------------------------------------------------------
class Chat(BaseModel):
    message: str
    session_id: str = "workbench"


@app.post("/api/chat")
async def chat(body: Chat):
    payload = {"messages": [{"role": "user", "content": body.message}], "session_id": body.session_id,
               "stream": True}

    async def relay():
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream("POST", f"{AGENT_API}/v1/chat/completions", json=payload) as r:
                    if r.status_code != 200:
                        yield f'data: {{"error": "智能体服务返回 {r.status_code}"}}\n\n'
                        return
                    async for line in r.aiter_lines():
                        if line:
                            yield line + "\n\n"
        except httpx.ConnectError:
            yield 'data: {"error": "智能体服务未启动（nanobot serve）"}\n\n'

    return StreamingResponse(relay(), media_type="text/event-stream")


@app.get("/api/health")
async def health():
    agent = False
    try:
        async with httpx.AsyncClient(timeout=2) as client:
            agent = (await client.get(f"{AGENT_API}/health")).status_code == 200
    except httpx.HTTPError:
        pass
    return {"core": True, "agent": agent}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
