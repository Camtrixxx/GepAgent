"""Repeated maintenance reads stay fast without hiding edits from other tools."""
import pytest

import gep_web.app as web
from gep_core.service import GepService
from gep_core.store import Evidence


def add_forest_area(service, region="海淀", year=2025):
    quote = "2025年海淀区森林面积为15320.35公顷。"
    source = service.snapshot_text(quote, "森林资源测试资料")
    result = service.submit(Evidence(region=region, year=year, param_key="RS-3.S[森林]",
        value=15320.35, unit="hm²", channel="lookup", source="北京市园林绿化局",
        snippet=quote, snapshot=source["snapshot"], data_year=year, scope=region), "RS-3")
    assert result["state"] == "S2", result


@pytest.mark.parametrize("writer_connection", ["same", "separate"])
def test_unchanged_overview_reuses_work_but_committed_data_is_fresh(tmp_path, monkeypatch, writer_connection):
    service = GepService(tmp_path)
    monkeypatch.setattr(web, "svc", service)
    web._overview.cache_clear()
    calls = []
    original = web._best_compute

    def measured(*args):
        calls.append(args[1])
        return original(*args)

    monkeypatch.setattr(web, "_best_compute", measured)
    before = web.overview("海淀", 2025)
    count = len(calls)
    assert count > 0
    assert web.overview("北京市海淀区", 2025) == before
    assert len(calls) == count, "Unchanged formal data was unnecessarily recomputed"
    writer = service if writer_connection == "same" else GepService(tmp_path)
    add_forest_area(writer)
    after = web.overview("海淀", 2025)
    old = next(r for r in before["subjects"] if r["code"] == "RS-3")
    new = next(r for r in after["subjects"] if r["code"] == "RS-3")
    assert new["done"] == old["done"] + 1
    assert len(calls) > count
    assert next(r for r in web.overview("海淀", 2024)["subjects"] if r["code"] == "RS-3")["done"] == 0
    assert next(r for r in web.overview("朝阳", 2025)["subjects"] if r["code"] == "RS-3")["done"] == 0
    # A caller cannot accidentally corrupt a subsequent response.
    after["subjects"][0]["name"] = "not a stored name"
    assert web.overview("海淀", 2025)["subjects"][0]["name"] != "not a stored name"
    web._overview.cache_clear()
