"""The model sees callable, bounded results while audit/UI retain full arithmetic."""
import asyncio
import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from gep_core.results import ResultCatalog
from gep_web.agent import AgentRuntime, _install_model_result_projection, _model_tool_result
from nanobot.agent.context_governance import ContextGovernor


def governor_at(path):
    loop = SimpleNamespace(runner=SimpleNamespace(context_governor=ContextGovernor()))
    _install_model_result_projection(loop)
    config = SimpleNamespace(workspace=path, session_key="api:projection-test", max_tool_result_chars=16000)
    return loop.runner.context_governor, config


@pytest.mark.parametrize("code", [f"RS-{n}" for n in range(1, 11)] + ["REGULATION", "GEP"])
def test_all_report_calculations_fit_model_context_without_file_offload(tmp_path, code):
    raw = ResultCatalog(tmp_path).recalculate("haidian-2025-report-v1:" + code)
    payload = json.dumps(raw, ensure_ascii=False, indent=2)
    governor, config = governor_at(tmp_path / "workspace")
    compact = governor.normalize_tool_result(config, "calculation", "mcp_gep_recalculate_result", payload)
    view = json.loads(compact)  # An offloaded file preview is not complete JSON.
    assert len(compact) <= 16000
    assert view["result"] == raw["result"]
    assert view["baseline"] == raw["baseline"]
    assert view["inputs"] == raw["inputs"] and view["steps"] == raw["steps"]
    assert view["source_refs"] == raw["source_refs"]
    assert view["interpretations"] == raw["interpretations"]
    assert view["limitations"] == raw["limitations"]
    assert not (tmp_path / "workspace").exists()
    # Context governance reapplies budgets to history before every model call.
    assert governor.normalize_tool_result(config, "again", "mcp_gep_recalculate_result", compact) == compact
    if raw.get("components"):
        assert len(view["components"]) == 10
        assert len(compact) < len(payload) / 8
        for original, summary in zip(raw["components"], view["components"]):
            assert summary["result_id"] == original["result_id"]
            assert summary["result"] == original["result"]
            assert summary["report_value"] == original["baseline"]["value"]
            assert summary["verification"] == original["verification"]
            assert summary["limitations"] == original["limitations"]
            assert summary["interpretations"] == original["interpretations"]
            for ref in original["source_refs"]:
                assert any(r["source_id"] == ref["source_id"] and ref["location"] in r["locations"]
                           and r.get("url") == ref.get("url") for r in summary["source_refs"])
        assert "recalculate_result" in view["component_detail_notice"]


@pytest.mark.parametrize("code", ["RS-3", "REGULATION", "GEP"])
def test_scenario_projection_preserves_unrounded_baseline_and_changes(tmp_path, code):
    raw = ResultCatalog(tmp_path).recalculate("haidian-2025-report-v1:" + code, {"carbon_price": 120})
    compact = _model_tool_result("mcp_gep_recalculate_result", json.dumps(raw, ensure_ascii=False, indent=2))
    assert len(compact) <= 16000
    view = json.loads(compact)
    assert view["comparison"] == raw["comparison"]
    assert view["overrides"] == {"carbon_price": 120}
    assert view["baseline"]["value"] == raw["baseline"]["value"]
    carbon = view if code == "RS-3" else next(c for c in view["components"] if c["result_id"].endswith(":RS-3"))
    assert carbon["result"]["value"] == pytest.approx(6946567.32)
    assert carbon["comparison"]["baseline_recalculated_value"] == pytest.approx(6136134.466)
    assert carbon["comparison"]["absolute"] == pytest.approx(810432.854)


def test_real_mcp_catalog_retains_every_row_and_original_quote_in_model_context(tmp_path):
    # Importing mcp_server creates its service; isolate that side effect as well.
    program = """
import json
from gep_core.mcp_server import query_results
print(json.dumps(query_results('海淀', 2025), ensure_ascii=False, indent=2))
"""
    payload = subprocess.run([sys.executable, "-c", program], check=True, capture_output=True, text=True,
                             env={**os.environ, "GEP_DATA": str(tmp_path / "data")}).stdout
    original = json.loads(payload)
    governor, config = governor_at(tmp_path / "workspace")
    projected = _model_tool_result("mcp_gep_query_results", payload)
    compact = governor.normalize_tool_result(config, "catalog", "mcp_gep_query_results", projected)
    assert len(payload) > 16000 and len(compact) < 16000
    view = json.loads(compact)
    assert len(view["results"]) == len(original["results"]) == 26
    for raw, row in zip(original["results"], view["results"]):
        for key in ("id", "dataset_id", "region", "year", "kind", "value", "unit", "source_refs", "can_recalculate"):
            if key in raw:
                assert row[key] == raw[key]
        if raw.get("supplementary_results"):
            assert row["supplementary_result_ids"] == [item["id"] for item in raw["supplementary_results"]]
    assert "get_result" in view["detail_notice"]
    total = next(r for r in view["results"] if r["indicator_id"] == "GEP")
    assert total["value"] == 20594000000
    assert total["source_refs"] and total["source_refs"][0]["quote"]
    assert not (tmp_path / "workspace").exists()


def test_projection_never_reinterprets_errors_or_unstructured_results():
    from nanobot.agent.tools.base import ToolResult
    error = ToolResult.error('{"error":"SOURCE_MISSING"}', error_code="SOURCE_MISSING")
    assert _model_tool_result("mcp_gep_get_result", error) is error
    for name, payload in [("mcp_gep_get_result", "not JSON"), ("web_search", "{\"text\": \"as found\"}"),
                          ("mcp_gep_calculate", '{"error": "E_CALCULATE", "message": "缺输入"}')]:
        assert _model_tool_result(name, payload) == payload
    structured = {"trace_text": "Only trace; no structured arithmetic", "steps": []}
    assert json.loads(_model_tool_result("mcp_gep_calculate", json.dumps(structured))) == structured


def test_full_tool_event_reaches_ui_and_private_audit_before_model_projection(tmp_path):
    raw = ResultCatalog(tmp_path).recalculate("haidian-2025-report-v1:GEP")
    payload = json.dumps(raw, ensure_ascii=False, indent=2)
    governor, config = governor_at(tmp_path / "workspace")
    audited, model_messages = [], []

    class Loop:
        async def process_direct(self, **kw):
            # Same boundary ordering as the pinned runner: publish raw event,
            # then normalize the tool message for the next provider call.
            await kw["on_progress"]("", tool_events=[{
                "name": "mcp_gep_recalculate_result", "call_id": "full-gep", "phase": "end",
                "arguments": {"result_id": raw["result_id"]}, "result": payload,
            }])
            model_messages.append(governor.normalize_tool_result(
                config, "full-gep", "mcp_gep_recalculate_result", payload))
            return SimpleNamespace(content="已经完成算术复核；原值与复算值分别保留。")

    async def check():
        runtime = AgentRuntime()
        async def start():
            return Loop()
        async def audit(event):
            audited.append(event)
        runtime.start = start
        return [e async for e in runtime.events("复核整个GEP", "projection", "海淀", 2025, on_tool_event=audit)]

    events = asyncio.run(check())
    assert audited[0]["result"] == payload
    visible = next(e["recalculation"] for e in events if e.get("recalculation"))
    assert len(visible["components"]) == 10
    for original, shown in zip(raw["components"], visible["components"]):
        assert shown["inputs"] and shown["steps"]
        assert shown["result"] == original["result"]
        assert len(shown["steps"]) == len(original["steps"])
    assert len(model_messages[0]) < 16000
    assert "component_detail_notice" in json.loads(model_messages[0])
