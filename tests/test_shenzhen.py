"""Use the Shenzhen virtualenv. The legacy test suite pins an older nanobot."""

import csv
import io
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path

import pytest
from docx import Document
from fastapi.testclient import TestClient

if not version("nanobot-ai").startswith("0.5."):
    pytest.skip("use requirements-shenzhen.txt", allow_module_level=True)

from shenzhen.accounting import COLUMNS, calculate, grid, parse_csv
from shenzhen.app import create_app
from shenzhen.reports import REFERENCE_SHA, extract

ROOT = Path(__file__).resolve().parents[1]
TEXT = "2023年GEP为80亿元。2024年GEP总值为100亿元。物质产品价值100000万元，其中农林牧渔产品8亿元、水资源2亿元。调节服务价值50亿元。文化服务价值40亿元。"
REPORT = next(ROOT.glob("正式-深圳市*2025*请示.pdf"), None)


def data():
    return extract(TEXT.encode(), ".txt", "示例市", 2024)


def records():
    return [
        [
            "示例市",
            "2024",
            "报告范围",
            name,
            "U1",
            "114.05",
            "22.56",
            n,
            unit,
            p,
            "试验清单",
        ]
        for name, n, unit, p in [
            ("农林牧渔产品", "500000", "吨", "2000"),
            ("水资源", "200000000", "立方米", "1.06"),
        ]
    ]


def encoded(rows):
    f = io.StringIO()
    csv.writer(f).writerows([COLUMNS, *rows])
    return f.getvalue().encode("utf-8-sig")


def test_multiyear_units_and_missing():
    report = data()
    assert [r["value"] for r in report["rows"]] == ["100", "10", "8", "2", "50", "40"]
    assert not calculate(report)["available"]
    incomplete = extract(
        "GEP为5000万元。文化服务0亿元。".encode(), ".txt", "甲区", 2023
    )
    assert incomplete["rows"][0]["value"] == "0.5"
    assert incomplete["rows"][1]["value"] == "0"
    assert "调节服务" in incomplete["warnings"][0]
    assert not calculate(incomplete)["available"]
    with pytest.raises(ValueError):
        extract(b"garbage", ".pdf", "甲", 2024)
    with pytest.raises(ValueError):
        extract("2021年GEP 10亿元".encode(), ".txt", "甲", 2025)


def test_docx_and_delimited():
    doc = Document()
    doc.add_paragraph(TEXT)
    out = io.BytesIO()
    doc.save(out)
    rows = extract(out.getvalue(), ".docx", "示例市", 2024)["rows"]
    assert [dict(r, source="正文") for r in rows] == data()["rows"]
    tab = "大类|指标名称|功能量|价值量（亿元）|同比|占比\n调节服务|生物防控|9公顷|2.01|-1%|3%\n总计|GEP|—|67|2|100"
    report = extract(tab.encode(), ".txt", "甲区", 2025)
    assert report["rows"][1]["physical"] == "9公顷"
    assert report["rows"][1]["growth"] == "-1"


def test_quantity_price_and_conservation():
    report = data()
    ledger = parse_csv(encoded(records()), report)
    r = calculate(report, ledger=ledger, spatial=True)
    assert r["rows"][-1]["value"] == "102.1200"
    assert r["rows"][-1]["delta"] == "2.1200"
    assert r["retained"] == {"调节服务": "50", "文化旅游服务": "40"}
    assert sum(p[2] + p[3] for p in r["points"]) == pytest.approx(12.12)
    report["rows"][0]["value"] = "99"
    assert not calculate(report, ledger=ledger)["available"]


@pytest.mark.parametrize(
    "index,invalid",
    [
        (0, "错市"),
        (1, "2026"),
        (2, "其他范围"),
        (3, "调节服务"),
        (5, "181"),
        (7, "NaN"),
        (8, "吨"),
        (9, "-1"),
        (10, ""),
    ],
)
def test_bad_ledger(index, invalid):
    rows = records()
    rows[1][index] = invalid
    with pytest.raises(ValueError):
        parse_csv(encoded(rows), data())


def test_duplicate_and_partial_ledgers():
    for rows in [records()[:1], records() + records()]:
        with pytest.raises(ValueError):
            parse_csv(encoded(rows), data())


def test_api_privacy_word_and_nanobot(tmp_path):
    app = create_app(tmp_path)
    c = TestClient(app)
    stranger = TestClient(app)
    assert not c.get("/api/reports").json()["reports"]
    report = c.post(
        "/api/reports",
        data={"region": "示例市", "year": "2024"},
        files={"file": ("report.txt", TEXT.encode())},
    ).json()
    url = "/api/reports/" + report["id"]
    assert stranger.get(url).status_code == 404
    assert stranger.delete(url).status_code == 404
    assert c.get(url).json()["year"] == 2024
    assert not c.post(url + "/estimate", json={}).json()["available"]
    assert (
        c.post(
            url + "/ledger", files={"file": ("data.csv", encoded(records()))}
        ).status_code
        == 200
    )
    assert not stranger.get("/api/reports").json()["reports"]
    assert (
        c.post(
            url + "/ledger", files={"file": ("data.csv", encoded(records()[:1]))}
        ).status_code
        == 422
    )
    for q, tool, expected in [
        ("三类价值构成", "report", "100 亿元"),
        ("推算差异", "estimate", "102.1200"),
        ("价值地图", "distribution", "1 个空间记录"),
    ]:
        r = c.post(url + "/ask", json={"question": q, "use_ledger": True}).json()
        assert r["tools"] == [tool] and expected in r["answer"]
    response = c.post(url + "/brief", json={"use_ledger": True})
    assert "102.1200" in "\n".join(
        p.text for p in Document(io.BytesIO(response.content)).paragraphs
    )
    assert c.post(url + "/estimate", json={"price": -1}).status_code == 422
    assert c.delete(url + "/ledger").status_code == 200
    assert c.post(url + "/estimate", json={"use_ledger": True}).status_code == 422
    assert c.delete(url).status_code == 200
    assert c.get(url).status_code == 404


def test_real_grid():
    meta, areas, cells = grid()
    assert meta["dates"] == ["2024-12-19", "2025-12-09"]
    assert meta["tiles"] == 1472 and meta["valid"] < meta["footprint"]
    assert areas == list(map(Decimal, ["16.8188", "17.3208", "39.706", "40.7776"]))
    assert len({tuple(c[:2]) for c in cells}) == len(cells)
    assert all(0 <= n <= 256 for c in cells for n in c[2:])


@pytest.mark.skipif(REPORT is None, reason="source PDF is intentionally local")
def test_reference_pdf(tmp_path):
    d = extract(REPORT.read_bytes(), ".pdf", "深圳市", 2025)
    assert d["sha256"] == REFERENCE_SHA
    assert len(d["rows"]) == 34
    assert len(d["districts"]) == 11 and [
        a["name"] for a in d["districts"] if a["excluded"]
    ] == ["深汕特别合作区"]
    assert len([r for r in d["rows"] if r["parent"]]) == 15
    assert {r["parent"] for r in d["rows"] if r["name"] == "总氮"} == {
        "减少面源污染",
        "净化水体",
    }
    assert "0.0045" in d["warnings"][0]
    r = calculate(d, spatial=True)
    assert r["rows"][-1]["value"] == "1447.0792"
    assert len(r["points"]) == 5604
    for i in range(2):
        assert sum(p[i + 2] for p in r["points"]) == pytest.approx(
            float(r["rows"][i]["value"]), abs=0.00005
        )
    assert calculate(d, price=Decimal(2))["rows"][0] == r["rows"][0]
    assert (
        calculate(d, sensitivity=Decimal(0))["rows"][1]["value"]
        != r["rows"][1]["value"]
    )
    with pytest.raises(ValueError):
        extract(REPORT.read_bytes(), ".pdf", "深圳市", 2024)
    c = TestClient(create_app(tmp_path, REPORT))
    assert c.delete("/api/reports/reference").status_code == 422
    answer = c.post("/api/reports/reference/ask", json={"question": "各区排名"}).json()[
        "answer"
    ]
    assert "深汕" not in answer and "宝安区" in answer


def test_prose_detail_and_parameter():
    report = extract(
        (TEXT + "其中水源涵养价值3.01亿元。原水单价按1.2元/立方米。").encode(),
        ".txt",
        "示例市",
        2024,
    )
    assert (
        next(r for r in report["rows"] if r["name"] == "水源涵养")["group"]
        == "调节服务"
    )
    assert report["extra"]["原水单价"][0] == "1.2元/立方米"


@pytest.mark.parametrize("file_mode", [False, True])
def test_hosted_mode_with_isolated_transport(monkeypatch, tmp_path, file_mode):
    """Exercise the actual nanobot OpenAI-compatible path on invented data only."""
    import json

    from openai import _base_client

    httpx = getattr(_base_client, "httpx2", None) or _base_client.httpx
    calls = []

    async def simulate(self, request, **kwargs):
        body = json.loads(request.content)
        calls.append(body)
        assert request.url.host == "api.moonshot.cn"
        expected = (
            {"attachments"}
            if file_mode
            else {
                "estimate",
                "report",
                "distribution",
            }
        )
        assert {t["function"]["name"] for t in body["tools"]} == expected
        if file_mode:
            assert "示例市" not in str(body["messages"])
        if len(calls) == 1:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "q1",
                        "type": "function",
                        "function": {
                            "name": "attachments" if file_mode else "report",
                            "arguments": "{}",
                        },
                    }
                ],
            }
        else:
            assert ("附件测试" if file_mode else "100 亿元") in body["messages"][-1][
                "content"
            ]
            message = {
                "role": "assistant",
                "content": "附件测试"
                if file_mode
                else "示例市 2024 年报告 GEP 为 100 亿元。",
            }
        response = {
            "id": "msg1",
            "object": "chat.completion",
            "model": "kimi-k3.1-pro",
            "created": 1,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls" if len(calls) == 1 else "stop",
                    "message": message,
                }
            ],
        }
        if body.get("stream"):
            response["object"] = "chat.completion.chunk"
            if "tool_calls" in message:
                message["tool_calls"][0]["index"] = 0
            choice = response["choices"][0]
            choice["delta"] = choice.pop("message")
            return httpx.Response(
                200,
                content="data: " + json.dumps(response) + "\n\ndata: [DONE]\n\n",
                headers={"Content-Type": "text/event-stream"},
                request=request,
            )
        return httpx.Response(200, json=response, request=request)

    monkeypatch.setenv("MOONSHOT_API_KEY", "synthetic")
    monkeypatch.setenv("GEP_SZ_MODEL", "kimi-k3.1-pro")
    monkeypatch.setattr(httpx.AsyncClient, "send", simulate)
    client = TestClient(create_app(tmp_path))
    ident = client.post(
        "/api/reports",
        data={"year": 2024, "region": "示例市"},
        files={"file": ("test.txt", TEXT.encode())},
    ).json()["id"]
    if file_mode:
        response = client.post(
            "/api/chat/attachments",
            files={"files": ("note.txt", "附件测试".encode())},
            data={"query": json.dumps({"question": "概括文件", "online": True})},
        ).json()
        assert response["tools"] == ["attachments"] and "附件测试" in response["answer"]
    else:
        response = client.post(
            "/api/reports/" + ident + "/ask",
            json={"question": "报告总值", "online": True},
        ).json()
        assert response["tools"] == ["report"] and "100 亿元" in response["answer"]
    assert len(calls) == 2


@pytest.fixture
def forecast_client(tmp_path):
    if not REPORT:
        pytest.skip("private 2025 reference not available")
    return TestClient(create_app(tmp_path, REPORT))


PREDICT = "/api/reports/reference/forecast"


def observation(month=1, previous="1000", current="1070"):
    return {
        "indicator": "水资源",
        "month": month,
        "previous": previous,
        "current": current,
        "source": "测试台账",
    }


def test_forecast_grid_conservation_and_conditions(forecast_client):
    c = forecast_client
    f = c.post(PREDICT, json={}).json()
    assert f["satellite"]["dates"] == ["2025-12-09", "2026-12-14"]
    assert f["satellite"]["valid"] <= f["satellite"]["footprint"]
    assert [r["kind"] for r in f["items"]] == ["玄女", "玄女", "气象", "持平"]
    assert f["weather"]["monthly"]["2026-11"] == "96.12"
    assert f["coverage"]["observed"] == "0.0"
    assert len([w for w in f["warnings"] if "方向相反" in w]) == 2
    for case in ["base", "now", "central", "low", "high"]:
        total = sum(Decimal(r[case]) for r in f["items"]) + Decimal(f["fixed"])
        assert abs(total - Decimal(f[case])) <= Decimal(".0002")
    assert Decimal(f["low"]) < Decimal(f["central"]) < Decimal(f["high"])
    spatial = c.post(PREDICT + "?spatial=true", json=f["plan"]).json()
    for j in range(2):
        assert sum(r[2 + j] for r in spatial["points"]) == pytest.approx(
            float(f["items"][j]["central"])
        )
    assert c.post(PREDICT + "?spatial=true", json={"cutoff": 11}).status_code == 422
    other = c.post(
        "/api/reports",
        data={"region": "示例市", "year": "2024"},
        files={"file": ("hi.txt", TEXT.encode())},
    ).json()
    assert c.post(PREDICT.replace("reference", other["id"]), json={}).status_code == 422


def test_months_exclude_future_and_reprice(forecast_client):
    c = forecast_client
    p = {
        "observations": [observation(), observation(10, "100", "450")],
        "cutoff": 3,
        "price": "1.2",
        "persistence": 0,
        "electricity": ".71",
    }
    f = c.post(PREDICT, json=p).json()
    assert f["satellite"] is None
    assert f["central"] == f["now"]
    farm, water, climate, tour = f["items"]
    assert farm["kind"] == tour["kind"] == "持平"
    assert water["kind"] == "观测"
    assert Decimal(water["quantities"]["now"]) == Decimal("17966.84")
    assert Decimal(water["now"]) == Decimal("2.1560")
    assert (
        len(f["weather"]["monthly"]) == 6 and "2026-04" not in f["weather"]["monthly"]
    )
    assert "1–3 月" in climate["detail"] and "A.67" in climate["formula"]
    assert any("排除 1 条" in note for note in f["warnings"])
    p["observations"].pop()
    assert c.post(PREDICT, json=p).json()["central"] == f["central"]
    p["cutoff"] = 12
    p["observations"] = [observation(0, "17896.84", "20000")]
    annual = c.post(PREDICT, json=p).json()
    assert annual["items"][1]["central"] == "2.4000"
    p["observations"] = [observation(i, "1000", "1000") for i in range(1, 12)] + [
        observation(12, "6896.84", "9000")
    ]
    assert c.post(PREDICT, json=p).json()["central"] == annual["central"]


@pytest.mark.parametrize(
    "bad",
    [
        {"observations": [observation(), observation()]},
        {"observations": [observation(), observation(0)]},
        {"observations": [observation(0)]},
        {"observations": [observation(13)]},
        {"observations": [observation(current="-1")]},
        {"observations": [observation(previous="18000")]},
        {"observations": [observation() | {"source": "   "}]},
        {"cutoff": 0},
        {"spread": -1},
        {"response": 101},
        {"version": "../invalid"},
        {"persistence": "NaN"},
        {"electricity": -1},
    ],
)
def test_invalid_forecast(forecast_client, bad):
    assert forecast_client.post(PREDICT, json=bad).status_code == 422


def test_forecast_csv(forecast_client):
    c = forecast_client
    template = c.get("/api/forecast/template").content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(template)))
    rows[2][4:6] = ["17896.84", "19300"]
    rows[2][-1] = "台账"

    def upload():
        buf = io.StringIO()
        csv.writer(buf).writerows(rows)
        return c.post(
            "/api/forecast/import",
            files={"file": ("a.csv", buf.getvalue().encode("utf-8-sig"))},
        )

    r = upload()
    assert r.status_code == 200 and r.json()[0]["month"] == 0
    assert c.post(PREDICT, json={"observations": r.json()}).status_code == 200
    for col, v in [(0, "深圳全市"), (1, "2025"), (6, "吨"), (4, "-1"), (3, "0")]:
        old = rows[2][col]
        rows[2][col] = v
        assert upload().status_code == 422
        rows[2][col] = old


def test_chat_followup_and_years(forecast_client):
    c = forecast_client
    url = "/api/reports/reference/ask"
    first = c.post(url, json={"question": "预测2027年，先用前3个月"}).json()
    assert first["tools"] == ["forecast"]
    f = first["forecast"]
    assert f["plan"]["cutoff"] == 3
    history = [
        {"tool": "forecast", "question": "预测2027年", "answer": first["answer"]}
    ]
    follow = c.post(
        url,
        json={"question": "如果水价调到1.2呢", "plan": f["plan"], "history": history},
    ).json()
    assert follow["forecast"]["plan"]["price"] == "1.2"
    assert follow["forecast"]["plan"]["cutoff"] == 3
    assert Decimal(follow["forecast"]["central"]) > Decimal(f["central"])
    assert c.post(url, json={"question": "预测2028年"}).status_code == 422
    assert (
        c.post(url, json={"question": "预测2027年", "history": history * 7}).status_code
        == 422
    )


def test_weather_validation_and_offline_fallback(tmp_path, monkeypatch):
    from datetime import date, timedelta

    from shenzhen import weather

    d0 = date(2025, 1, 1)
    n = (date(2026, 12, 1) - d0).days
    data = {
        "latitude": 22.5,
        "longitude": 114.0,
        "timezone": "Asia/Shanghai",
        "daily_units": {weather.FIELD: "mm"},
        "daily": {
            "time": [str(d0 + timedelta(days=i)) for i in range(n)],
            weather.FIELD: [1] * n,
        },
    }
    assert weather.aggregate(data)["monthly"]["2026-02"] == "28"
    data["daily"][weather.FIELD][-1] = None
    with pytest.raises(ValueError):
        weather.aggregate(data)

    def offline(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(weather, "urlopen", offline)
    with pytest.raises(ValueError):
        weather.refresh(tmp_path)
    assert weather.read(tmp_path, "")["point"] == [22.5, 114.0]


def test_chat_files_without_report(tmp_path):
    import pymupdf
    from openpyxl import Workbook
    from pptx import Presentation

    client = TestClient(create_app(tmp_path))

    def send(*files):
        return client.post(
            "/api/chat/attachments",
            files=[("files", f) for f in files],
            data={"query": '{"question":"文件里有什么"}'},
        )

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 50), "Shenzhen bay")
        data = pdf.tobytes()
    word = Document()
    word.add_paragraph("深圳湾会议")
    doc = io.BytesIO()
    word.save(doc)
    sheet = Workbook()
    sheet.active.append(["地区", "数量"])
    sheet.active.append(["南山", 52])
    xlsx = io.BytesIO()
    sheet.save(xlsx)
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "会议日程"
    pptx = io.BytesIO()
    deck.save(pptx)
    for name, blob, expected in [
        ("note.txt", "会议时间".encode(), "会议时间"),
        ("list.csv", b"one,two", "one,two"),
        ("plan.md", b"# Schedule", "Schedule"),
        ("data.json", b'{"n":3}', '"n":3'),
        ("slides.pptx", pptx.getvalue(), "会议日程"),
        ("table.xlsx", xlsx.getvalue(), "南山"),
        ("intro.docx", doc.getvalue(), "深圳湾会议"),
        ("bay.pdf", data, "Shenzhen bay"),
    ]:
        r = send((name, blob))
        assert r.status_code == 200, (name, r.text)
        assert r.json()["tools"] == ["attachments"]
        assert expected in r.json()["answer"] and name in r.json()["answer"]
    r = send(("a.txt", b"AA"), ("b.txt", b"BB"))
    assert "AA" in r.text and "BB" in r.text
    for bad in [
        [("a.pdf", b"not pdf")],
        [("a.txt", b"")],
        [("a.exe", b"unsupported")],
        [("b.md", b"\xff")],
        [("a.txt", b"hello")] * 4,
        [("a.txt", b"x" * (10 * 1024 * 1024 + 1))],
    ]:
        assert send(*bad).status_code == 422
    assert not client.get("/api/reports").json()["reports"]
    assert not list(tmp_path.glob("*.txt"))
