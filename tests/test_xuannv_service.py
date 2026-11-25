"""Worker isolation, immutable analysis records and public API integration."""
import json
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from gep_core.service import GepService
from gep_web.agent import activity
import gep_web.app as web


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("GEP_XUANNV_PYTHON", sys.executable)
    monkeypatch.setenv("GEP_XUANNV_ROOT", str(tmp_path/"assets"))
    return GepService(tmp_path)


def test_worker_is_bounded_does_not_receive_credentials_and_preserves_record(service, monkeypatch):
    monkeypatch.setenv("TEST_SECRET_API_KEY", "must-not-reach-worker")
    def run(command, **kw):
        assert command[1:3] == ["-I", "-B"] and kw["timeout"] == 110
        assert "TEST_SECRET_API_KEY" not in kw["env"]
        request = json.loads(kw["input"])
        assert request["operation"] == "area" and request["root"] == str(service.root/"assets")
        Path(request["output"], "map.png").write_bytes(b"image")
        return subprocess.CompletedProcess(command, 0, json.dumps({
            "areas": [{"name": "森林", "horizontal_area_hm2": 1.2, "calculation_input": {"basis": "像元统计"}}],
            "image": {"file": "map.png"}, "formal": False}), "")
    monkeypatch.setattr(subprocess, "run", run)
    result = service.analyze_xuannv("北京市海淀区", 2025)
    record = service.root/"remote_sensing"/result["record_id"]/"record.json"
    assert json.loads(record.read_text()) == result
    assert result["record_id"] in result["areas"][0]["calculation_input"]["basis"]
    assert result["image"]["url"].endswith("/map.png") and "file" not in result["image"]
    assert service.store.db.execute("select count(*) from evidence").fetchone()[0] == 0


@pytest.mark.parametrize("failure", ["timeout", "invalid-json", "structured"])
def test_worker_failure_has_no_success_record_and_cleans_own_outputs(service, monkeypatch, failure):
    def run(command, **kw):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 110)
        return subprocess.CompletedProcess(command, 0,
            "invalid" if failure == "invalid-json" else '{"error":"E_XUANNV_NODATA","message":"缺测"}', "")
    monkeypatch.setattr(subprocess, "run", run)
    result = service.analyze_xuannv("海淀", 2025)
    assert result.get("error") and "record_id" not in result
    assert not list((service.root/"remote_sensing").glob("*/record.json"))


def test_wrong_region_and_year_do_not_start_worker(service, monkeypatch):
    def unexpected(*a, **kw):
        raise AssertionError("worker must not run")
    monkeypatch.setattr(subprocess, "run", unexpected)
    assert service.analyze_xuannv("朝阳", 2025)["error"] == "E_XUANNV_REGION"
    assert service.analyze_xuannv("海淀", True)["error"] == "E_XUANNV_YEAR"


def test_api_records_cannot_serve_arbitrary_files(service, monkeypatch, tmp_path):
    monkeypatch.setattr(web, "svc", service)
    client = TestClient(web.app)
    record_id = "a"*24
    directory = tmp_path/"remote_sensing"/record_id
    directory.mkdir(parents=True)
    (directory/"record.json").write_text('{"formal":false}')
    (directory/"worker.log").write_text("private diagnostic")
    prefix = f"/api/xuannv/records/{record_id}/"
    assert client.get(prefix+"record.json").status_code == 404
    from gep_web.product import workspace
    ws = workspace(str(service.root.resolve()))
    owner = ws.verify(client.cookies.get("gep_visitor"), "visitor", 30 * 86400)
    ws.grant_asset(owner, record_id)
    assert client.get(prefix+"record.json").json() == {"formal": False}
    assert client.get(prefix+"worker.log").status_code == 404
    assert client.get(prefix.replace(record_id, "invalid")+"record.json").status_code == 404
    (directory/"map.png").symlink_to(tmp_path/"gep.sqlite")
    assert client.get(prefix+"map.png").status_code == 404
    result = client.post("/api/xuannv/analyze", json={"region": "朝阳", "year": 2025}).json()
    assert result["error"] == "E_XUANNV_REGION"
    assert client.post("/api/xuannv/analyze", json={"top_k": 500}).status_code == 422


def test_public_activity_keeps_map_calculation_and_scope_without_private_paths():
    result = {"mode": "released_products", "image": {"url": "/api/xuannv/records/"+"a"*24+"/map.png"},
              "coverage": {"scope": "所选地块"}, "notice": "跨年度，未审核", "source_url": "https://example.org/release",
              "record_url": "/api/xuannv/records/"+"a"*24+"/record.json",
              "areas": [{"name": "森林", "horizontal_area_hm2": 12, "calculation_input": {"basis": "b"}}],
              "private_path": "/private/file"}
    event = activity({"name": "mcp_gep_analyze_xuannv", "phase": "end", "call_id": "map",
                      "arguments": {"operation": "area"}, "result": result})
    assert event["state"] == "done" and event["remote_sensing"]["coverage"]["scope"] == "所选地块"
    assert event["links"][0]["url"] == "https://example.org/release"
    assert "private_path" not in str(event) and "calculation_input" not in str(event)
    event = activity({"name": "mcp_gep_analyze_xuannv", "phase": "end", "call_id": "map",
                      "arguments": {}, "result": {"error": "E_XUANNV_NODATA", "message": "数据缺失"}})
    assert event["state"] == "error" and "remote_sensing" not in event
