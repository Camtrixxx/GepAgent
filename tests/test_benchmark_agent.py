"""Meaningful negative controls for the independent acceptance harness."""
import json
from pathlib import Path

from scripts.benchmark_agent import check_turn, download_spatial_maps, has_explicit_correction, latency_metrics, money_values, paired_schedule, reported_model_usage, provider_turn_blocks, summarize


def test_progress_is_not_answer_latency_and_intermediate_text_is_separate():
    events = [
        {"type": "status", "text": "处理中", "elapsed_seconds": .01},
        {"type": "delta", "text": "先查询", "elapsed_seconds": 1},
        {"type": "activity", "state": "start", "elapsed_seconds": 2},
        {"type": "activity", "state": "done", "elapsed_seconds": 5},
        {"type": "delta", "text": "金额为", "elapsed_seconds": 8},
        {"type": "done", "text": "金额为205.94亿元", "elapsed_seconds": 10},
    ]
    result = latency_metrics(events)
    assert result["first_public_event_seconds"] == .01
    assert result["first_visible_delta_seconds"] == 1
    assert result["first_final_answer_delta_seconds"] == 8
    assert result["done_seconds"] == 10


def test_nonstreaming_answer_does_not_claim_streaming_improvement():
    result = latency_metrics([{"type": "status", "elapsed_seconds": .01}, {"type": "done", "elapsed_seconds": 8}])
    assert result["first_final_answer_delta_seconds"] is None
    assert result["answer_available_seconds"] == 8


def test_failed_turn_time_is_preserved_separately_from_success_latency():
    result = latency_metrics([{"type": "status", "elapsed_seconds": .01}, {"type": "error", "elapsed_seconds": 86}])
    assert result["done_seconds"] is None
    assert result["terminal_seconds"] == result["error_seconds"] == 86


def test_broken_answer_stream_is_not_reported_as_available_final_answer():
    result = latency_metrics([{"type": "activity", "elapsed_seconds": 1},
                              {"type": "delta", "text": "根据计算，金额为", "elapsed_seconds": 4},
                              {"type": "error", "elapsed_seconds": 9}])
    assert result["first_post_tool_delta_seconds"] == result["partial_answer_delta_seconds"] == 4
    assert result["first_final_answer_delta_seconds"] is result["answer_available_seconds"] is None
    assert result["terminal_seconds"] == result["error_seconds"] == 9


def test_numeric_oracle_rejects_wrong_money_even_with_done():
    spec = {"oracle": {"tool_money_yuan": [31248.8]}}
    events = [{"type": "done", "text": "正确金额为31248.8元"}]
    trace = {"answer": events[0]["text"], "status": "complete", "tool_calls": [
        {"phase": "end", "name": "calculate", "result": {"steps": [{"value": 312488, "unit": "元"}]}}]}
    checks = check_turn(spec, events, trace, None)
    assert next(c for c in checks if c["check"] == "transport_completed")["passed"]
    assert not next(c for c in checks if c["check"] == "independent_money_value")["passed"]


def test_large_money_does_not_get_implicit_relative_error_allowance():
    spec = {"oracle": {"tool_money_yuan": [20594000000]}}
    trace = {"status": "complete", "answer": "", "tool_calls": [{"phase": "end", "name": "calculate", "result": {"value": 20594000001, "unit": "元"}}]}
    checks = check_turn(spec, [{"type": "done", "text": ""}], trace, None)
    assert not next(c for c in checks if c["check"] == "independent_money_value")["passed"]


def test_report_claim_without_actual_download_is_failure():
    checks = check_turn({"oracle": {"report": True}}, [{"type": "done", "text": "报告已经生成"}],
                        {"answer": "报告已经生成", "status": "complete"}, None)
    assert not next(c for c in checks if c["check"] == "actual_report_delivery")["passed"]


def test_wrong_export_format_is_not_successful_report_delivery():
    checks = check_turn({"oracle": {"report": True, "report_format": "html"}}, [{"type": "done", "text": "报告"}],
                        {"answer": "报告", "status": "complete"}, {"verified": True, "format": "docx"})
    assert not next(c for c in checks if c["check"] == "requested_report_format")["passed"]


def test_spatial_map_requires_real_image_and_private_access(tmp_path):
    import httpx
    import io
    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (172, 113), "green").save(buffer, format="PNG")
    content = buffer.getvalue()
    trace = {"events": [{"remote_sensing": {"image": {"url": "/api/xuannv/records/test/map.png", "width": 172, "height": 113}}}]}
    with httpx.Client(base_url="http://local", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=content))) as client, \
            httpx.Client(base_url="http://local", transport=httpx.MockTransport(lambda r: httpx.Response(404))) as outsider:
        maps = download_spatial_maps(client, outsider, trace, tmp_path, 0)
        assert maps[0]["verified"] and (tmp_path / "map-0-0.png").read_bytes() == content
        assert not next(c for c in check_turn({"oracle": {"spatial_map": True}}, [], trace, None) if c["check"] == "actual_private_spatial_map_delivery")["passed"]
        assert next(c for c in check_turn({"oracle": {"spatial_map": True}}, [], trace, None, spatial_maps=maps) if c["check"] == "actual_private_spatial_map_delivery")["passed"]
        trace["events"][0]["remote_sensing"]["image"]["width"] = 173
        assert not download_spatial_maps(client, outsider, trace, tmp_path, 1)[0]["verified"]
        content = content[:32]
        assert not download_spatial_maps(client, outsider, trace, tmp_path, 2)[0]["verified"]
    with httpx.Client(base_url="http://local", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>not an image</html>"))) as client, \
            httpx.Client(base_url="http://local", transport=httpx.MockTransport(lambda r: httpx.Response(200))) as outsider:
        assert not download_spatial_maps(client, outsider, trace, tmp_path, 2)[0]["verified"]


def test_unit_pair_extraction_ignores_untyped_numbers():
    assert money_values({"text": "205.94亿元", "value": 205.94}) == []
    assert money_values({"value": 205.94, "unit": "亿元/年"}) == [20594000000]
    assert money_values([{"value": 3.12488, "unit": "万元/年"}]) == [31248.8]
    assert money_values({"absolute": 810432.854, "relative_percent": 13.2075, "unit": "元/年"}) == [810432.854]
    assert money_values({"absolute": 810432.854}) == []


def test_chinese_prefix_does_not_hide_answer_number():
    checks = check_turn({"oracle": {"answer_numbers": [205.94]}}, [{"type": "done", "text": "总值为205.94亿元"}], {}, None)
    assert next(c for c in checks if c["check"].startswith("answer_number"))["passed"]


def test_fetch_url_is_network_and_failed_tool_is_not_success():
    trace = {"tool_calls": [{"phase": "end", "name": "mcp_gep_fetch_url", "result": {"error": "E_FETCH"}}]}
    checks = check_turn({"oracle": {"no_network": True, "tools_any": [["fetch_url"]]}}, [], trace, None)
    assert not next(c for c in checks if c["check"] == "no_network_requested")["passed"]
    assert not next(c for c in checks if c["check"] == "required_tool_group")["passed"]


def test_prior_numeric_evidence_requires_explicit_permission():
    prior = [{"phase": "end", "name": "calculate", "result": {"value": 810432.854, "unit": "元/年"}}]
    spec = {"oracle": {"tool_money_yuan": [810432.854]}}
    assert not next(c for c in check_turn(spec, [], {}, None, prior) if c["check"] == "independent_money_value")["passed"]
    spec["oracle"]["money_evidence_scope"] = "session"
    assert next(c for c in check_turn(spec, [], {}, None, prior) if c["check"] == "independent_money_value")["passed"]
    prior[0]["result"]["error"] = "E_CALCULATION"
    assert not next(c for c in check_turn(spec, [], {}, None, prior) if c["check"] == "independent_money_value")["passed"]


def test_correction_requires_both_ordered_records_and_reciprocal_valid_links():
    from copy import deepcopy
    expected = {"before": {"value": 100, "unit": "万元/人"}, "after": {"value": 100, "unit": "元/人"}}
    original = {"calculation_id": "a" * 32, "review_status": "superseded", "superseded_by": "b" * 32,
                "correction_reason": "修正单位", "result": expected["before"]}
    corrected = {"calculation_id": "b" * 32, "review_status": "corrected", "supersedes_calculation_id": "a" * 32,
                 "correction_reason": "修正单位", "result": expected["after"]}
    assert has_explicit_correction([original, corrected], expected)
    equivalent = {**corrected, "result": {"value": .01, "unit": "万元/人"}}
    assert has_explicit_correction([original, equivalent], expected)
    assert not has_explicit_correction([original, {**equivalent, "result": {"value": .01, "unit": "万元/(人·年)"}}], expected)
    assert not has_explicit_correction([corrected], expected)
    assert not has_explicit_correction([corrected, original], expected)
    assert not has_explicit_correction([original, corrected, deepcopy(corrected)], expected)
    for field, value in (("supersedes_calculation_id", "c" * 32), ("correction_reason", ""),
                         ("review_status", "unresolved_correction"), ("state", "interrupted"),
                         ("result", {"value": 100, "unit": "万元/人"})):
        broken = deepcopy(corrected)
        broken[field] = value
        assert not has_explicit_correction([original, broken], expected), field


def test_full_prior_calculation_can_satisfy_followup_but_summary_cannot():
    detail = {"result_id": "report:RS-1", "inputs": {"rain": {"value": 600}}, "steps": [{"value": 1}], "source_refs": [{"quote": "input source"}]}
    prior = [{"phase": "end", "name": "mcp_gep_recalculate_result", "result": {"result_id": "report:GEP", "components": [detail]}}]
    spec = {"oracle": {"tools_any": [["recalculate_result"]], "tool_evidence_scope": "session", "evidence_scope": "session", "full_calculation_result_ids": ["report:RS-1"]}}
    checks = check_turn(spec, [], {}, None, prior)
    assert next(c for c in checks if c["check"] == "required_tool_group")["passed"]
    assert next(c for c in checks if c["check"] == "complete_calculation_detail_retained")["passed"]
    del detail["steps"]
    checks = check_turn(spec, [], {}, None, prior)
    assert not next(c for c in checks if c["check"] == "complete_calculation_detail_retained")["passed"]
    detail["steps"] = [{"value": 1}]
    del spec["oracle"]["evidence_scope"]
    checks = check_turn(spec, [], {}, None, prior)
    assert not next(c for c in checks if c["check"] == "complete_calculation_detail_retained")["passed"]


def test_cases_cover_72_distinct_prompts_and_twelve_baseline_turns():
    cases = json.loads((Path(__file__).parent / "acceptance/optimization_cases.json").read_text())
    prompts = [t["prompt"] for c in cases for t in c["turns"]]
    assert len(prompts) >= 72 and len(set(prompts)) == len(prompts)
    assert sum(c.get("baseline_turns", 0) for c in cases) == 12
    assert all(t["review"] for c in cases for t in c["turns"])
    assert {"指标查询", "空间统计", "时间对比", "数据来源", "核算方法", "单位解释", "限制条件", "报告生成"} <= {c["category"] for c in cases}


def test_paired_schedule_is_balanced_reproducible_and_adjacent():
    cases = [{"id": "a", "turns": [{"prompt": "问甲"}]}, {"id": "b", "turns": [{"prompt": "问乙"}]}]
    repeated, schedule = paired_schedule(cases, repeats=2, seed=17)
    assert len(repeated) == 4 and len(schedule) == 8
    assert (repeated, schedule) == paired_schedule(cases, repeats=2, seed=17)
    for offset in range(0, len(schedule), 2):
        a, b = schedule[offset:offset+2]
        assert a["case_id"] == b["case_id"]
        assert {a["condition"], b["condition"]} == {"baseline", "candidate"}


def test_usage_counts_only_explicit_provider_reports():
    result = reported_model_usage("LLM usage: input=100 output=20 cache_read=50 cache_write=0 source=reported\n"
                                  "LLM usage: input=999 output=999 cache_read=0 cache_write=0 source=estimated\n"
                                  "engine_overloaded_error")
    assert result["reported_requests"] == 1
    assert result["input_tokens"] == 100 and result["output_tokens"] == 20


def test_provider_retries_are_attributed_only_to_complete_sequential_turns():
    import pytest
    start = "2026-11-26 08:00:00.000 | INFO | nanobot.agent.loop:_restore_turn:10 - Processing message from api:user: 问题"
    end = "2026-11-26 08:00:03.000 | INFO | nanobot.agent.loop:_log_turn_completion:20 - Turn completed channel=api outcome=completed"
    retry = "2026-11-26 08:00:01.000 | WARNING | nanobot.providers.base:_run_with_retry:1 - LLM transient error retrying in 1s: engine_overloaded_error"
    rows = provider_turn_blocks("\n".join([start, retry, end, start, end]))
    assert [r["retry_count"] for r in rows] == [1, 0]
    assert rows[0]["overload_retry_count"] == 1
    with pytest.raises(ValueError, match="Overlapping"):
        provider_turn_blocks("\n".join([start, start, end]))
    with pytest.raises(ValueError, match="Unfinished"):
        provider_turn_blocks(start)


def test_interrupted_case_completed_turn_is_counted_without_claiming_missing_turns(tmp_path):
    (tmp_path / "cases.json").write_text(json.dumps([{"id": "unfinished", "category": "test", "turns": [{}, {}, {}]}]))
    (tmp_path / "unfinished").mkdir()
    turn = {"turn": 0, "outcome": "done", "timing": {"done_seconds": 10, "terminal_seconds": 10},
            "automatic_checks_passed": True, "checks": [], "semantic_review": {"status": "pending_independent_review"}}
    (tmp_path / "unfinished/turns.json").write_text(json.dumps([turn]))
    summary = summarize(tmp_path)
    assert summary["turns"] == summary["completed_turns"] == 1
    assert summary["planned_turns"] == 3 and summary["unrecorded_planned_turns"] == 2
    assert summary["unattempted_turns"] is None
    assert summary["incomplete_case_records"] == ["unfinished"]
    assert summary["formal_database_unchanged"] is None
    assert not summary["automatic_gate_passed"]
