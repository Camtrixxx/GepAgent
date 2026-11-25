"""Business result events, private tool audit and the public write boundary."""
import asyncio
import json
from types import SimpleNamespace

from gep_web.agent import AgentRuntime, activity, _prepare_public_workspace, _isolate_public_context


def record():
    return {"id": "haidian-2025-report-v1:RS-3", "dataset_id": "haidian-2025-report-v1",
            "name": "固碳", "region": "海淀", "year": 2025, "kind": "report_reference",
            "value": 6000000, "unit": "元/年", "verification": {"business": "pending"},
            "limitations": ["面积口径待核对"], "snapshot": "/private/report.txt",
            "source_refs": [{"title": "海淀年度报告", "source_id": "report-1", "location": "表5-4",
                             "quote": "固碳 0.06 亿元", "sha256": "a" * 64, "hash_scope": "excerpt",
                             "path": "/private/source.docx"}]}


def test_catalog_lookup_keeps_reference_and_verification_separate_from_computation():
    out = activity({"name": "mcp_gep_query_results", "phase": "end", "call_id": "lookup",
                    "arguments": {"region": "海淀", "year": 2025, "query": "固碳"},
                    "result": {"region": "海淀", "year": 2025, "results": [record()]}})
    assert out["state"] == "done" and out["label"] == "查阅年度成果"
    found = out["query_result"]["results"][0]
    assert found["value"] == 6000000 and found["verification"]["business"] == "pending"
    assert found["source_refs"][0]["quote"] == "固碳 0.06 亿元"
    assert found["source_refs"][0]["hash_scope"] == "excerpt"
    assert "calculation" not in out and "private" not in str(out)


def test_report_recalculation_preserves_inputs_steps_and_distinct_original_value():
    result = {"kind": "system_calculation", "result_id": record()["id"], "baseline": record(),
              "inputs": [{"name": "price", "label": "碳价", "value": 106, "unit": "元/吨二氧化碳",
                          "basis": "北京2025年配额线上均价", "private": "secret"}],
              "steps": [{"name": "annual_value", "label": "年度固碳价值", "expression": "57888.061*106",
                         "substituted": "57888.061 × 106", "value": 6136134.466, "unit": "元/年"}],
              "result": {"value": 6136134.466, "unit": "元/年", "label": "年度固碳价值"},
              "limitations": ["不是业务审定"], "source_refs": record()["source_refs"],
              "interpretations": ["原报告以亿元保留两位小数"]}
    out = activity({"name": "mcp_gep_recalculate_result", "phase": "end", "result": json.dumps(result)})
    assert out["recalculation"]["baseline"]["value"] == 6000000
    assert out["calculation"]["result"]["value"] == 6136134.466
    assert out["calculation"]["kind"] == "report_recalculation"
    assert out["calculation"]["steps"][0]["substituted"] == "57888.061 × 106"
    assert "private" not in str(out) and "secret" not in str(out)
    result["kind"] = "scenario"
    result["comparison"] = {"baseline_recalculated_value": 6136134.466, "absolute": 810432.854}
    changed = activity({"name": "mcp_gep_recalculate_result", "phase": "end", "result": result})
    assert changed["calculation"]["kind"] == "scenario"
    assert "情景" in changed["detail"]
    assert changed["recalculation"]["comparison"]["absolute"] == 810432.854


def test_incomparable_results_are_a_completed_explanation_not_a_fake_delta():
    out = activity({"name": "mcp_gep_compare_results", "phase": "end", "result": {
        "comparable": False, "reasons": ["地区不一致"], "delta": None,
        "left": record(), "right": {**record(), "region": "北京"}}})
    assert out["state"] == "done" and out["comparison"]["delta"] is None
    assert out["comparison"]["reasons"] == ["地区不一致"]
    assert "不能直接比较" in out["detail"] and "calculation" not in out


def test_missing_results_and_failed_recalculations_never_produce_fake_records():
    empty = activity({"name": "mcp_gep_query_results", "phase": "end", "result": {"results": []}})
    assert empty["query_result"]["results"] == [] and "0 项" in empty["detail"]
    failed = activity({"name": "mcp_gep_recalculate_result", "phase": "end",
                       "result": {"error": "E_RESULT_INPUT", "message": "缺少计算明细"}})
    assert failed["state"] == "error" and "calculation" not in failed and "recalculation" not in failed


def test_report_request_keeps_real_selection_without_claiming_generated_download():
    result = {"kind": "report_request", "result_ids": [record()["id"]], "title": "海淀简报", "format": "docx",
              "include_conversation": True, "notice": "资料已准备，回答完成后生成文件。",
              "private": "do not expose", "download_url": "/not-yet-created.docx"}
    event = {"name": "mcp_gep_prepare_report", "phase": "end", "result": result}
    out = activity(event)
    assert out["state"] == "done" and out["kind"] == "report"
    assert out["report_request"]["result_ids"] == [record()["id"]]
    assert out["report_request"]["include_conversation"] is True
    assert "private" not in str(out) and "download_url" not in str(out)
    error = activity({**event, "result": {"error": "E_RESULT_NOT_FOUND", "message": "未找到成果"}})
    assert error["state"] == "error" and "report_request" not in error
    assert error["detail"] == "未找到成果"


def test_tool_audit_callback_is_request_owned_and_never_receives_reasoning():
    class Loop:
        async def process_direct(self, **kw):
            await kw["on_progress"]("private thought", reasoning=True)
            args = {"region": "海淀", "year": 2025, "query": kw["chat_id"]}
            call = {"name": "mcp_gep_query_results", "call_id": "same-call", "arguments": args}
            await kw["on_progress"]("", tool_events=[{**call, "phase": "start"}])
            await asyncio.sleep(0)
            await kw["on_progress"]("", tool_events=[{**call, "phase": "end", "result": {"results": [record()]}}])
            return SimpleNamespace(content="报告引用，待核对。")

    async def run():
        runtime = AgentRuntime()

        async def start():
            return Loop()

        runtime.start = start

        async def collect(sid):
            audit = []

            async def capture(event):
                audit.append(event)

            events = [e async for e in runtime.events("查看", sid, "海淀", 2025, on_tool_event=capture)]
            return audit, events

        (left, left_public), (right, _) = await asyncio.gather(collect("left"), collect("right"))
        assert [e["phase"] for e in left] == ["start", "end"]
        assert left[0]["arguments"]["query"] == "left" and right[0]["arguments"]["query"] == "right"
        assert left[1]["duration_seconds"] >= 0
        assert "private thought" not in str(left)
        assert "/private" not in str(left_public)
        assert "arguments" not in str(left_public)

    asyncio.run(run())


def test_web_runtime_only_registers_explicit_read_and_analysis_tools(tmp_path, monkeypatch):
    from nanobot.agent.loop import AgentLoop
    from nanobot.agent.tools.mcp import MCPProvider
    from nanobot.config import home, loader

    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"tools": {"mcpServers": {"gep": {"command": "python", "env": {}}}}}))
    captured = {}

    async def noop():
        pass

    def build_loop(config, **kw):
        captured["config"] = config
        captured["sessions"] = kw["session_manager"]
        return SimpleNamespace(aclose=noop, context=SimpleNamespace(
            skills=SimpleNamespace(get_always_skills=lambda: ["gep-accounting"])))

    def build_mcp(config, registry):
        captured["tools"] = registry

        async def connect():
            for name in ("mcp_gep_query_results", "mcp_gep_recalculate_result", "mcp_gep_compare_results",
                         "mcp_gep_calculate", "mcp_gep_prepare_report", "mcp_gep_submit_evidence", "mcp_gep_set_index_members",
                         "mcp_gep_mark_missing", "mcp_gep_get_audit", "mcp_gep_future_write", "exec"):
                registry.register(SimpleNamespace(name=name))

        return SimpleNamespace(connect=connect, aclose=noop, connected_server_names={"gep"})

    monkeypatch.setattr(AgentLoop, "from_config", build_loop)
    monkeypatch.setattr(MCPProvider, "from_config", build_mcp)
    monkeypatch.setattr(home, "set_home_path", lambda path: None)
    monkeypatch.setattr(loader, "set_config_path", lambda path: None)
    monkeypatch.setenv("GEP_DATA", str(tmp_path / "data"))

    async def run():
        runtime = AgentRuntime()
        runtime.config_path = config_path
        await runtime.start()
        assert set(captured["tools"].tool_names) == {"mcp_gep_query_results", "mcp_gep_recalculate_result",
                                                    "mcp_gep_compare_results", "mcp_gep_calculate", "mcp_gep_prepare_report"}
        assert captured["config"].tools.mcp_servers["gep"].env["GEP_AGENT_READ_ONLY"] == "1"
        assert captured["config"].agents.defaults.dream.enabled is False
        assert captured["config"].agents.defaults.unified_session is False
        assert captured["config"].workspace_path.name == "agent_workspace"
        assert captured["sessions"].sessions_dir.parent == tmp_path / "data/workbench/sessions"
        await runtime.aclose()

    asyncio.run(run())


def test_public_context_excludes_personal_bootstrap_and_shared_memory_but_keeps_session_history(tmp_path):
    import pytest
    from nanobot.agent.context import ContextBuilder, TranscriptInput

    public = _prepare_public_workspace(tmp_path)
    # Even a stale or accidentally created file in the public directory cannot
    # become a cross-browser instruction or memory source.
    (public / "USER.md").write_text("OPERATOR_PRIVATE_PROFILE_942")
    (public / "AGENTS.md").write_text("OPERATOR_PRIVATE_INSTRUCTIONS_942")
    personal = public / "skills/personal"
    personal.mkdir()
    (personal / "SKILL.md").write_text('---\nname: personal\nmetadata: {"nanobot": {"always": true}}\n---\nOPERATOR_PRIVATE_SKILL_942')
    context = ContextBuilder(public)
    context.memory.write_memory("OTHER_VISITOR_PRIVATE_FACT_942")
    memory_before = context.memory.memory_file.read_bytes()
    loop = SimpleNamespace(context=context)
    _isolate_public_context(loop)
    transcript = context.build_transcript(TranscriptInput(
        history=[{"role": "user", "content": "THIS_SESSION_AREA_1000"}], current_message="继续计算"), channel="api")
    text = str(transcript)
    assert "OPERATOR_PRIVATE" not in text and "OTHER_VISITOR_PRIVATE" not in text
    assert "THIS_SESSION_AREA_1000" in text
    assert "query_results" in transcript[0]["content"] and "GEP" in transcript[0]["content"]
    context.memory.append_history("DO_NOT_PERSIST_OTHER_VISITOR", session_key="api:browser-a")
    checkpoint = context.memory.raw_archive([{"role": "user", "content": "KEEP_ONLY_SESSION_CHECKPOINT"}], session_key="api:browser-a")
    assert "KEEP_ONLY_SESSION_CHECKPOINT" in checkpoint
    assert not context.memory.history_file.exists()
    assert context.memory.memory_file.read_bytes() == memory_before
    with pytest.raises(RuntimeError, match="跨会话记忆"):
        context.memory.write_memory("attempt")
    with pytest.raises(RuntimeError, match="产品身份"):
        context.memory.write_soul("attempt")
