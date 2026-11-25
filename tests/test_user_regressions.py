"""Failures found by strict user testing: recoverable errors and stable evidence."""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from gep_core.service import GepService
import gep_web.app as web


FOREST = {"RS-3.S[森林]": 1000, "RS-3.ECSR[森林]": .758,
          "RS-3.SCSR[森林]": .448, "RS-3.CCO2": 111}


@pytest.fixture
def service(tmp_path):
    return GepService(tmp_path)


@pytest.mark.parametrize("patch,error", [
    ({"code": "unknown"}, "ENOT_SUPPORTED"),
    ({"method_id": "unknown"}, "ENOT_SUPPORTED"),
    ({"overrides": {**FOREST, "RS-3.S[森木]": 2000}}, "E_PARAM"),
    ({"overrides": {**FOREST, "RS-3.S[森林]": -1000}}, "E_VALUE"),
    ({"overrides": {**FOREST, "RS-3.CCO2": float("nan")}}, "E_VALUE"),
    ({"overrides": {**FOREST, "RS-3.CCO2": float("inf")}}, "E_VALUE"),
    ({"overrides": {**FOREST, "RS-3.CCO2": True}}, "E_VALUE"),
    ({"overrides": {**FOREST, "RS-3.CCO2": 10**400}}, "E_VALUE"),
])
def test_trial_rejects_bad_input_without_a_plausible_result_or_writes(service, patch, error):
    args = dict(code="RS-3", region="海淀", year=2025, overrides=FOREST, method_id="db11_m2")
    out = service.what_if(**(args | patch))
    assert out.get("error") == error
    assert "result" not in out
    json.dumps(out, allow_nan=False)
    for table in ("evidence", "param_state", "audit"):
        assert service.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    # A corrected request must still work in the same session/service.
    good = service.what_if(**args)
    assert good["result"]["value"] == pytest.approx(490842)


def test_signed_ecological_changes_are_still_allowed(service):
    out = service.what_if("RS-3", "海淀", 2025,
                         {"RS-3.NPP": 10, "RS-3.RS": 20, "RS-3.CCO2": 111}, "db11_m3")
    assert not out.get("error")
    assert out["result"]["value"] == pytest.approx(-4070)


@pytest.mark.parametrize("patch", [
    {"code": "unknown"}, {"method": "unknown"},
    {"overrides": {"RS-3.S[森木]": 1000}},
    {"overrides": {"RS-3.CCO2": "NaN"}},
    {"overrides": {"RS-3.CCO2": "Infinity"}},
])
def test_trial_api_returns_an_actionable_error_not_500(service, monkeypatch, patch):
    monkeypatch.setattr(web, "svc", service)
    client = TestClient(web.app, raise_server_exceptions=False)
    body = {"code": "RS-3", "region": "海淀", "year": 2025, "method": "db11_m2", "overrides": FOREST}
    response = client.post("/api/what_if", json=body | patch)
    assert response.status_code < 500
    out = response.json()
    assert out.get("error") and out.get("message")


def test_trial_api_keeps_method_scope_and_calculation_trace(service, monkeypatch):
    monkeypatch.setattr(web, "svc", service)
    out = TestClient(web.app).post("/api/what_if", json={
        "code": "RS-3", "region": "北京市海淀区", "year": 2024,
        "method": "db11_m2", "overrides": FOREST}).json()
    assert out["region"] == "海淀" and out["year"] == 2024
    assert out["method"] == "db11_m2" and out["trace_text"]
    assert out["result"]["covers"] == ["森林"]


def test_refetching_updated_webpage_keeps_previous_snapshot_readable(service, monkeypatch):
    from gep_core import network
    current = ["2024年海淀森林面积1000公顷，此处为足够长的来源正文。" * 8]
    def fetch(request):
        assert request.url.host == "93.184.216.34"
        assert request.headers["host"] == "example.org"
        return httpx.Response(200, request=request,
                              headers={"content-type": "text/html"},
                              text=f"<html><body><article><p>{current[0]}</p></article></body></html>")
    monkeypatch.setattr(network, "_resolve", lambda *a: ["93.184.216.34"])
    monkeypatch.setattr(network, "_client", lambda **kw: httpx.Client(transport=httpx.MockTransport(fetch)))
    first = service.snapshot_url("https://example.org/annual-report")
    original = Path(first["snapshot"]).read_text()
    same = service.snapshot_url("https://example.org/annual-report")
    assert same["snapshot"] == first["snapshot"]
    current[0] = current[0].replace("1000", "2000")
    updated = service.snapshot_url("https://example.org/annual-report")
    assert updated["snapshot"] != first["snapshot"]
    assert Path(first["snapshot"]).read_text() == original
    assert "2000公顷" in service.read_snapshot(updated["snapshot"])["text"]


def test_reupload_same_text_with_new_author_keeps_original_provenance(service):
    first = service.snapshot_text("实测森林面积1000公顷，测试来源正文。", "初次测量", "user:甲")
    original = Path(first["snapshot"]).read_text()
    second = service.snapshot_text("实测森林面积1000公顷，测试来源正文。", "复核报告", "user:乙")
    assert second["snapshot"] != first["snapshot"]
    assert Path(first["snapshot"]).read_text() == original
    assert "user:甲" in original and "user:乙" in Path(second["snapshot"]).read_text()


@pytest.mark.parametrize("filename,data", [
    ("report.pdf", b"not a PDF"), ("report.docx", b"not a Word file"),
    ("report.exe", b"this is not a supported source format"),
    ("report.txt", "森林面积1000公顷，来源说明文字。".encode("gbk")),
])
def test_invalid_upload_is_recoverable_and_does_not_save_garbage(service, monkeypatch, filename, data):
    monkeypatch.setattr(web, "svc", service)
    monkeypatch.setenv("GEP_ADMIN_TOKEN", "upload-test-maintainer")
    client = TestClient(web.app, raise_server_exceptions=False)
    assert client.post("/api/access/login", json={"token": "upload-test-maintainer"}).status_code == 200
    response = client.post("/api/source/file", files={"file": (filename, data)})
    assert response.status_code < 500
    assert response.json()["error"] == "E_SOURCE"
    assert not list((service.root / "snapshots").iterdir())
    good = client.post("/api/source/file", files={"file": (
        "corrected.txt", "森林面积1000公顷，来源说明文字。".encode("utf-8"))})
    assert good.status_code == 200 and "snapshot" in good.json()


def test_word_table_values_are_available_for_evidence(service):
    import io
    import docx
    document = docx.Document()
    document.add_paragraph("2025年海淀区森林资源统计，以下为森林面积明细。")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "森林面积（公顷）"
    table.cell(0, 1).text = "年度"
    table.cell(1, 0).text = "1000.25"
    table.cell(1, 1).text = "2025"
    data = io.BytesIO()
    document.save(data)
    snapshot = service.snapshot_file(data.getvalue(), "统计表.docx")
    assert not snapshot.get("error")
    text = service.read_snapshot(snapshot["snapshot"])["text"]
    assert "森林面积" in text and "1000.25" in text and "2025" in text


def test_negative_area_cannot_replace_an_accepted_measurement(service):
    from gep_core.store import Evidence
    def candidate(value):
        text = f"2025年海淀区森林面积为 {value} 公顷，来源记录说明。"
        snapshot = service.snapshot_text(text, "测量记录")["snapshot"]
        return Evidence(region="海淀", year=2025, param_key="RS-3.S[森林]", value=value,
                        unit="hm²", channel="lookup", source="北京市园林绿化局",
                        snippet=text, snapshot=snapshot, data_year=2025, scope="海淀")
    assert service.submit(candidate(1000), "RS-3")["accepted"]
    out = service.change_param(candidate(-1000), "RS-3", "输入修正", "user:测试")
    assert out["changed"] is False and out["check_state"] == "V2"
    assert any("面积不能为负" in f["detail"] for f in out["failures"])
    assert service.store.accepted_value("海淀", 2025, "RS-3.S[森林]")["value"] == 1000


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 10**400])
def test_nonfinite_candidate_never_reaches_evidence_store(service, value):
    from gep_core.store import Evidence
    ev = Evidence(region="海淀", year=2025, param_key="RS-3.CCO2", value=value,
                  unit="元/t", channel="lookup", source="用户录入", data_year=2025, scope="海淀")
    assert service.check_candidate(ev, "RS-3")["error"] == "E_VALUE"
    assert service.submit(ev, "RS-3")["error"] == "E_VALUE"
    assert service.store.db.execute("SELECT count(*) FROM evidence").fetchone()[0] == 0
