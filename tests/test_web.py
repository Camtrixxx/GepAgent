"""Workbench API: views, trial, and the human edit path end to end."""

import pytest
from fastapi.testclient import TestClient

import gep_web.app as web
from gep_core.service import GepService

R = {"region": "海淀", "year": 2025}
ROW = "北京市园林绿化局 2025年森林资源情况 一、林地和湿地面积 (一)森林面积 公顷 1 873601.15 282.25 15320.35"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "svc", GepService(tmp_path))
    return TestClient(web.app)


def fill(client, value=15320.35, snippet="(一)森林面积 公顷 1 873601.15 282.25 15320.35", reason="", text=ROW):
    snap = client.post("/api/source/text", json={"text": text, "title": "森林资源情况", "actor": "张三"}).json()
    body = {"code": "RS-3", **R, "param_key": "RS-3.S[森林]", "value": value, "unit": "hm²",
            "source": "北京市园林绿化局《2025年森林资源情况》", "snippet": snippet, "snapshot": snap["snapshot"],
            "data_year": 2025, "scope": "海淀", "reason": reason, "actor": "张三"}
    return client.post("/api/change", json=body).json()


def test_overview_lists_all_subjects(client):
    d = client.get("/api/overview", params=R).json()
    assert len(d["subjects"]) == 23 and d["total"]["computed"] == 0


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
