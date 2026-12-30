"""Standalone Shenzhen service, isolated from the legacy catalogue and environment."""

import csv
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from docx import Document
from docx.oxml.ns import qn
from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import attachments, forecast, weather, workbook
from .accounting import COLUMNS, calculate, parse_csv, scope_for
from .agent import ask, ask_files, brief, configured, interpretation
from .reports import GROUPS, REFERENCE_SHA, TOTAL, extract

HERE = Path(__file__).parent
MAX = 20 * 1024 * 1024


class Options(BaseModel):
    sensitivity: Decimal = Field(default=Decimal(1), ge=0, le=2, decimal_places=3)
    price: Decimal = Field(default=Decimal("1.06"), ge=0, le=100, decimal_places=4)
    use_ledger: bool = False


class Exchange(BaseModel):
    question: str = Field(min_length=1, max_length=800)
    answer: str = Field(max_length=3000)


class FileQuery(BaseModel):
    question: str = Field(min_length=1, max_length=800)
    online: bool = False
    history: list[Exchange] = Field(default_factory=list, max_length=6)


class Turn(Exchange):
    tool: str = Field(pattern="^(?:report|estimate|distribution|forecast)$")


class Query(Options):
    forecast_only: bool = False
    plan: forecast.Plan = Field(default_factory=forecast.Plan)
    history: list[Turn] = Field(default_factory=list, max_length=6)
    question: str = Field(min_length=1, max_length=800)
    online: bool = False


def word(report, result):
    doc = Document()
    doc.styles["Normal"].font.name = "Microsoft YaHei"
    doc.styles["Normal"].element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    doc.add_heading(f"{report['region']} {report['year']} 年生态产品总值简报", 0)
    doc.add_paragraph(brief(report, "结构"))
    if report.get("history"):
        doc.add_paragraph(
            "历年总值（亿元）　"
            + "　".join(f"{r['year']} 年 {r['value']}" for r in report["history"])
        )
    doc.add_heading("推算及差异", 1)
    doc.add_paragraph(interpretation(result))
    if result["available"]:
        m = result["metrics"]
        if "price_url" in m:
            doc.add_paragraph(
                f"两期代理面积变化率 × 响应系数 {m['sensitivity']} 作为功能量变化率。基期按报告同比反推，水价 {m['price']} 元/立方米。"
            )
            doc.add_paragraph("原水单价参考 " + m["price_url"])
            doc.add_paragraph(
                "玄女年度 5 m 模型，Sentinel-2 单景 "
                + " / ".join(m["dates"])
                + "，ESA WorldCover 2021 掩膜。"
            )
        else:
            doc.add_paragraph("清单来源 " + "、".join(m["sources"]))

    def table(headers, lines):
        t = doc.add_table(rows=1, cols=len(headers))
        t.style = "Table Grid"
        for c, value in zip(t.rows[0].cells, headers):
            c.text = value
        for line in lines:
            for c, value in zip(t.add_row().cells, line):
                c.text = value or "—"

    doc.add_heading("报告指标（亿元）", 1)
    table(
        ["指标", "功能量", "价值量", "同比 %", "占比 %", "位置"],
        [
            [
                (r["parent"] + " · " if r["parent"] else "") + r["name"],
                r["physical"],
                r["value"],
                r["growth"],
                r["share"],
                r["source"],
            ]
            for r in report["rows"]
        ],
    )
    if report["districts"]:
        doc.add_heading("分区对比（亿元）", 1)
        table(
            ["地区", *GROUPS, TOTAL, "位置"],
            [
                [
                    a["name"] + ("（不计入）" if a["excluded"] else ""),
                    *a["values"],
                    a["source"],
                ]
                for a in report["districts"]
            ],
        )

    out = io.BytesIO()
    doc.save(out)
    return Response(
        out.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="GEP-{report["year"]}.docx"'
        },
    )


def create_app(directory, reference=None):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def connect():
        return sqlite3.connect(root / "reports.sqlite")

    with connect() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reports (owner TEXT, id TEXT, content TEXT, PRIMARY KEY(owner,id))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS ledgers (owner TEXT, id TEXT, content TEXT, PRIMARY KEY(owner,id))"
        )
    seed = None
    if reference and Path(reference).exists():
        raw = Path(reference).read_bytes()
        if hashlib.sha256(raw).hexdigest() == REFERENCE_SHA:
            seed = dict(
                extract(raw, ".pdf", "深圳市", 2025),
                id="reference",
                title="深圳市年度核算报告",
                reference=True,
            )
    app = FastAPI(title="深圳 GEP 核算工作台")

    @app.middleware("http")
    async def private(request: Request, call_next):
        if request.method == "POST":
            if request.headers.get("sec-fetch-site") == "cross-site":
                return Response(status_code=403)
            length = request.headers.get("content-length", "")
            if not length.isdigit() or int(length) > MAX + 65536:
                return JSONResponse({"detail": "上传上限为 20 MB"}, 413)
        token = request.cookies.get("sz_gep", "")
        if not re.fullmatch("[a-f0-9]{64}", token):
            token = secrets.token_hex(32)
        request.state.owner = hashlib.sha256(token.encode()).hexdigest()
        response = await call_next(request)
        if token != request.cookies.get("sz_gep"):
            response.set_cookie(
                "sz_gep",
                token,
                httponly=True,
                samesite="strict",
                secure=request.url.scheme == "https",
                max_age=31536000,
            )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(ValidationError)
    @app.exception_handler(RequestValidationError)
    async def invalid_fields(request, exc):
        err = exc.errors()[0]
        detail = err["msg"].removeprefix("Value error, ")
        if not any("\u4e00" <= c <= "\u9fff" for c in detail):
            detail = "请检查数值范围、精度、月份、指标与来源字段"
        return JSONResponse({"detail": detail}, 422)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, 422)

    def current(request, ident):
        with connect() as db:
            user = request.state.owner
            if ident == "reference" and seed:
                report = seed
            else:
                record = db.execute(
                    "SELECT content FROM reports WHERE owner=? AND id=?", (user, ident)
                ).fetchone()
                if not record:
                    raise HTTPException(404, "没有找到该报告")
                report = json.loads(record[0])
                if (
                    seed
                    and report["sha256"] == REFERENCE_SHA
                    and "history" not in report
                ):
                    report["history"] = seed["history"]
            entry = db.execute(
                "SELECT content FROM ledgers WHERE owner=? AND id=?", (user, ident)
            ).fetchone()
        return report, json.loads(entry[0]) if entry else None

    def context(request, ident, options):
        report, ledger = current(request, ident)
        if options.use_ledger and not ledger:
            raise ValueError("尚未导入量价清单")
        return report, {
            "ledger": ledger if options.use_ledger else None,
            "price": options.price,
            "sensitivity": options.sensitivity,
        }

    @app.get("/api/reports")
    def catalogue(request: Request):
        with connect() as db:
            reports = [
                json.loads(r[0])
                for r in db.execute(
                    "SELECT content FROM reports WHERE owner=? ORDER BY rowid DESC",
                    (request.state.owner,),
                )
            ]
        if seed:
            reports.append(seed)
        return {
            "reports": [
                {k: r[k] for k in ["id", "region", "year", "title", "edition"]}
                for r in reports
            ],
            "online": configured(),
            "workspace": request.state.owner[:16],
        }

    @app.post("/api/reports")
    def upload(
        request: Request,
        file: UploadFile,
        region: str = Form(min_length=1, max_length=40),
        year: int = Form(ge=1900, le=2100),
    ):
        if not region.strip():
            raise ValueError("请填写地区")
        raw = file.file.read(MAX + 1)
        if len(raw) > MAX:
            raise ValueError("文件不能超过 20 MB")
        path = Path(file.filename or "")
        report = extract(raw, path.suffix.lower(), region.strip(), year)
        ident = uuid4().hex
        report.update(id=ident, title=path.stem[:80], reference=False)
        with connect() as db:
            db.execute(
                "INSERT INTO reports VALUES(?,?,?)",
                (request.state.owner, ident, json.dumps(report, ensure_ascii=False)),
            )
        return report

    @app.get("/api/reports/{ident}")
    def detail(request: Request, ident: str):
        report, ledger = current(request, ident)
        return dict(
            **report,
            scope=scope_for(report),
            has_ledger=ledger is not None,
            can_forecast=report["sha256"] == REFERENCE_SHA,
        )

    @app.delete("/api/reports/{ident}")
    def remove(request: Request, ident: str):
        report, _ = current(request, ident)
        if report["reference"]:
            raise ValueError("内置参考报告不可删除")
        with connect() as db:
            db.execute(
                "DELETE FROM reports WHERE owner=? AND id=?",
                (request.state.owner, ident),
            )
            db.execute(
                "DELETE FROM ledgers WHERE owner=? AND id=?",
                (request.state.owner, ident),
            )
        return {"ok": True}

    @app.get("/api/reports/{ident}/template")
    def template(request: Request, ident: str):
        report, _ = current(request, ident)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(COLUMNS)
        for k in ["农林牧渔产品", "水资源"]:
            writer.writerow(
                [
                    report["region"],
                    report["year"],
                    scope_for(report),
                    k,
                    "",
                    "",
                    "",
                    "",
                    "立方米" if k == "水资源" else "",
                    "",
                    "",
                ]
            )
        return Response(
            buf.getvalue().encode("utf-8-sig"),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=products.csv"},
        )

    @app.post("/api/reports/{ident}/ledger")
    def ledger_upload(request: Request, ident: str, file: UploadFile):
        report, _ = current(request, ident)
        ledger = parse_csv(file.file.read(), report)
        with connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO ledgers VALUES(?,?,?)",
                (request.state.owner, ident, json.dumps(ledger)),
            )
        return {"count": len(ledger["rows"])}

    @app.delete("/api/reports/{ident}/ledger")
    def ledger_delete(request: Request, ident: str):
        with connect() as db:
            db.execute(
                "DELETE FROM ledgers WHERE owner=? AND id=?",
                (request.state.owner, ident),
            )
        return {"ok": True}

    @app.post("/api/reports/{ident}/estimate")
    def estimate(request: Request, ident: str, body: Options):
        report, params = context(request, ident, body)
        return calculate(report, spatial=True, **params)

    @app.post("/api/reports/{ident}/brief")
    def export(request: Request, ident: str, body: Options):
        report, params = context(request, ident, body)
        return word(report, calculate(report, **params))

    @app.get("/api/forecast/template")
    def observation_template(excel: bool = False):
        if excel:
            return Response(
                workbook.template(),
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": "attachment; filename=GEP-2026.xlsx"},
            )
        return Response(
            forecast.template(),
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=observations.csv"},
        )

    @app.post("/api/forecast/import")
    def observations(file: UploadFile):
        if (file.filename or "").lower().endswith(".xlsx"):
            return workbook.parse(file.file.read(1024 * 1024 + 1))
        return forecast.parse_observations(file.file.read(65537))

    @app.post("/api/forecast/weather")
    def query_weather():
        return {"version": weather.refresh(root)}

    @app.post("/api/reports/{ident}/forecast")
    def forecast_gep(
        request: Request,
        ident: str,
        body: forecast.Plan,
        download: bool = False,
        spatial: bool = False,
    ):
        report, _ = current(request, ident)
        data = forecast.project(report, body, root)
        if spatial:
            return forecast.distribution(report, data)
        if download:
            return Response(
                forecast.export_word(data),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": "attachment; filename=GEP-2027.docx"},
            )
        return data

    @app.post("/api/chat/attachments")
    async def chat_files(files: list[UploadFile], query: str = Form(max_length=65536)):
        body = FileQuery.model_validate_json(query)
        question = body.question.strip()
        if not question:
            raise ValueError("请输入文件相关问题")
        content = await run_in_threadpool(
            attachments.excerpts, files, question, body.online
        )
        try:
            return await ask_files(question, body.history, body.online, content)
        except TimeoutError:
            raise HTTPException(504, "模型响应超时，请稍后再试")

    @app.post("/api/reports/{ident}/ask")
    async def chat(request: Request, ident: str, body: Query):
        report, params = context(request, ident, body)
        try:
            return await ask(
                report,
                body.question,
                params,
                body.online,
                body.history,
                body.plan,
                root,
                body.forecast_only,
            )
        except TimeoutError:
            raise HTTPException(504, "模型响应超时，请稍后再试")

    @app.get("/")
    def index():
        return FileResponse(HERE / "static/index.html")

    app.mount("/static", StaticFiles(directory=HERE / "static"))
    return app


app = create_app(
    os.environ.get("GEP_SZ_DATA", HERE.parent / "data/shenzhen"),
    next(HERE.parent.glob("正式-深圳市*2025*请示.pdf"), None),
)
