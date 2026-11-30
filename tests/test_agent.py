"""Public activity events and stream lifecycle, without network/model calls."""
import asyncio

from gep_web.agent import AgentRuntime, accounting_instructions, activity, source_links


def test_runtime_loads_real_accounting_policy_without_file_tool():
    policy = accounting_instructions()
    assert "calculate" in policy and "read_snapshot" in policy
    assert "不能把未知项自动补0" in policy


def test_calculation_progress_exposes_public_trace_and_source_not_record_path():
    import json
    out = activity({"name": "mcp_gep_calculate", "phase": "end", "call_id": "calc",
                    "arguments": {"purpose": "面积换算"},
                    "result": json.dumps({"trace_text": "area*100 = 1200 hm²", "record": "/private/record.json",
                                          "inputs": {"area": {"basis": "https://example.org/source"}}})})
    assert out["kind"] == "calculate" and out["state"] == "done"
    assert "1200 hm²" in out["calculation"]["trace_text"] and "未审核" in out["detail"]
    assert "/private" not in str(out)
    assert out["links"][0]["url"] == "https://example.org/source"


def test_trial_progress_keeps_partial_scope_and_trace_even_without_evidence_in_database():
    import json
    event = {"name": "mcp_gep_what_if", "phase": "end", "arguments": {"code": "RS-3"},
             "result": json.dumps({"result": {"kind": "partial", "value": 7520474.97, "covers": ["森林"]},
                                   "trace_text": "QCO2 = 44/12 × (0.758+0.448) × 15321.58"})}
    out = activity(event)
    assert "仅含森林" in out["detail"] and "QCO2 = 44/12" in out["calculation"]["trace_text"]
    event["result"] = json.dumps({"result": {"kind": "none", "value": None}, "trace_text": "Vfm = 0 元/a"})
    out = activity(event)
    assert "没有可报告" in out["detail"] and "Vfm = 0" not in out["detail"]
    assert out["calculation"]["result"] is None
    assert out["calculation"]["trace_text"] == ""


def test_public_calculation_keeps_this_call_steps_and_inputs_without_private_metadata():
    import json
    out = activity({"name": "mcp_gep_calculate", "phase": "end", "call_id": "delta",
                    "arguments": {"purpose": "比较价格", "scope": "海淀2024年"},
                    "result": json.dumps({"purpose": "比较价格", "scope": "海淀2024年", "record": "/private/file",
                        "inputs": {"old": {"value": 111, "label": "原碳价", "unit": "元/吨", "origin": "source", "basis": "价格公告", "snapshot": "/private/source"}},
                        "steps": [{"name": "change", "label": "涨幅", "expression": "old*0.2", "substituted": "111*0.2", "value": 22.2, "unit": "元/吨", "private": "secret"}],
                        "result": {"value": 22.2, "unit": "元/吨"}, "trace_text": "冗余长文本"})})
    calc = out["calculation"]
    assert calc["steps"][0]["substituted"] == "111*0.2"
    assert calc["steps"][0]["label"] == "涨幅"
    assert calc["inputs"][0]["label"] == "原碳价" and calc["scope"] == "海淀2024年"
    assert calc["trace_text"] == ""  # structured record is sufficient; avoid duplicating a long trace
    assert "private" not in str(out) and "secret" not in str(out)


def test_failed_calculation_is_not_presented_as_a_completed_trace():
    out = activity({"name": "mcp_gep_calculate", "phase": "end", "arguments": {"purpose": "计算"},
                    "result": {"error": "E_CALCULATE", "message": "缺输入"}})
    assert out["state"] == "error" and "calculation" not in out


def test_calculation_identity_and_explicit_correction_are_public_but_not_inferred_from_arguments():
    metadata = {"calculation_id": "b" * 32, "supersedes_calculation_id": "a" * 32,
                "correction_reason": "修正人均单位", "review_status": "unresolved_correction"}
    event = {"name": "mcp_gep_calculate", "phase": "end", "call_id": "fix",
             "arguments": {"supersedes_calculation_id": "c" * 32},
             "result": {"inputs": {}, "result": {"value": 1, "unit": "元/人"}, **metadata}}
    public = activity(event)
    assert {key: public["calculation"][key] for key in metadata} == metadata
    assert "未审核" in public["calculation"]["notice"]
    event["result"] = {"result": {"value": 2, "unit": "元/人"}}
    assert "supersedes_calculation_id" not in activity(event)["calculation"]


def test_search_results_preserve_titles_and_links():
    links = source_links('Results for: 森林\n\n1. 森林资源公报\n   https://example.org/forest\n   来源摘要\n2. 统计年鉴\n   https://example.org/yearbook')
    assert links == [{'url': 'https://example.org/forest', 'title': '森林资源公报'},
                     {'url': 'https://example.org/yearbook', 'title': '统计年鉴'}]


def test_search_error_explains_timeout_without_leaking_private_transport_details():
    out = activity({"name": "web_search", "phase": "error", "arguments": {"query": "北京碳价"},
                    "error_code": "SEARCH_TIMEOUT", "error": "Timeout proxy secret at http://private/"})
    assert out["detail"] == "北京碳价" and out["state"] == "error"
    assert "超时" in out["note"] and "没有取得结果" in out["note"]
    assert out["links"] == [] and "private" not in str(out) and "secret" not in str(out)


def test_search_errors_distinguish_no_results_from_no_remaining_search_budget():
    event = {"name": "web_search", "phase": "error", "arguments": {"query": "测试"}}
    empty = activity({**event, "error_code": "SEARCH_EMPTY"})
    exhausted = activity({**event, "error_code": "SEARCH_BUDGET"})
    unavailable = activity({**event, "error_code": "SEARCH_UNAVAILABLE"})
    assert "没有返回可用网页" in empty["note"]
    assert "达到上限" in exhausted["note"]
    assert "未返回可用结果" in unavailable["note"] and "不存在" in unavailable["note"]
    assert "未公开" not in str(empty) and "未公开" not in str(exhausted)


def test_search_duration_uses_each_execution_not_the_shared_batch_wait(monkeypatch):
    import gep_web.search as search
    from nanobot.agent.tools.base import ToolResult
    from nanobot.agent.tools.web import WebSearchTool
    ticks = iter([10, 12.1, 20, 28.4])
    monkeypatch.setattr(search, "monotonic", lambda: next(ticks))
    async def failed_search(self, query, count=None, **kw):
        return ToolResult.error("搜索超时", error_code="SEARCH_TIMEOUT")
    monkeypatch.setattr(WebSearchTool, "execute", failed_search)
    tool = search.RegionalSearchTool(WebSearchTool())
    class SequentialSearchLoop:
        async def process_direct(self, **kw):
            starts = [{"call_id": sid, "name": "web_search", "phase": "start", "arguments": {"query": "相同查询"}}
                      for sid in ("first", "second")]
            await kw["on_progress"]("", tool_events=starts)
            results = [await tool.execute(event["arguments"]["query"]) for event in starts]
            await kw["on_progress"]("", tool_events=[
                {**event, "phase": "error", "error_code": result.error_code, "error": str(result)}
                for event, result in zip(starts, results)])
            return type("Reply", (), {"content": "本次查询没有结果。"})()
    async def check():
        events = [e async for e in runtime_with(SequentialSearchLoop()).events("查资料", "duration", "海淀", 2025)]
        finished = [e for e in events if e.get("state") == "error"]
        assert [e["duration_seconds"] for e in finished] == [2.1, 8.4]
        assert all("超时" in e["note"] for e in finished)
    asyncio.run(check())


def test_activity_does_not_expose_raw_arguments_or_tool_results():
    out = activity({'call_id': 'abc', 'name': 'mcp_gep_submit_evidence', 'phase': 'end',
                    'arguments': {'code': 'RS-3', 'param_key': 'RS-3.CCO2', 'snapshot': '/private/file'},
                    'result': '{"error":"E_CHECK_FAILED", "private":"secret"}'})
    assert out['state'] == 'error' and out['subject'] == 'RS-3'
    assert out['label'] == '核对数据与来源'
    assert '/private' not in str(out) and 'secret' not in str(out)


class FakeLoop:
    async def process_direct(self, **kw):
        await kw['on_progress']('private reasoning', reasoning=True)
        await kw['on_progress']('', tool_events=[{'call_id': 'search-1', 'name': 'web_search',
                                                 'phase': 'start', 'arguments': {'query': kw['chat_id']}}])
        await kw['on_progress']('', tool_events=[{'call_id': 'search-1', 'name': 'web_search',
                                                 'phase': 'end', 'arguments': {'query': kw['chat_id']},
                                                 'result': '1. 原始资料\n https://example.org/source'}])
        await kw['on_stream']('正在回答')
        return type('Reply', (), {'content': '已核对资料。'})()


def runtime_with(loop):
    runtime = AgentRuntime()
    async def start():
        return loop
    runtime.start = start
    return runtime


def test_stream_contains_real_tool_lifecycle_and_final_answer_not_reasoning():
    async def check():
        runtime = runtime_with(FakeLoop())
        events = [e async for e in runtime.events('问题', 'test-session', '海淀', 2025)]
        assert [e['state'] for e in events if e['type'] == 'activity'] == ['running', 'done']
        assert events[-1] == {'type': 'done', 'text': '已核对资料。'}
        assert any(e['type'] == 'delta' for e in events)
        assert 'private reasoning' not in str(events)
    asyncio.run(check())


def test_concurrent_streams_do_not_mix_events():
    async def check():
        runtime = runtime_with(FakeLoop())
        async def collect(sid):
            return [e async for e in runtime.events('问题', sid, '海淀', 2025)]
        left, right = await asyncio.gather(collect('left'), collect('right'))
        assert {e['detail'] for e in left if e['type'] == 'activity'} == {'left'}
        assert {e['detail'] for e in right if e['type'] == 'activity'} == {'right'}
    asyncio.run(check())


def test_thinking_chunks_only_emit_coarse_deduplicated_public_stages():
    class ThinkingLoop:
        async def process_direct(self, **kw):
            for _ in range(5):
                await kw['on_progress']('private analysis', reasoning=True)
            await kw['on_progress']('', reasoning_end=True)
            await kw['on_progress']('', tool_events=[{'name': 'web_search', 'phase': 'end',
                                                      'arguments': {'query': '公开查询'}, 'result': ''}])
            for _ in range(5):
                await kw['on_progress']('private followup analysis', reasoning=True)
            await kw['on_stream']('答案')
            return type('Reply', (), {'content': '答案'})()
    async def check():
        events = [e async for e in runtime_with(ThinkingLoop()).events('问题', 'thinking', '海淀', 2025)]
        stages = [e['text'] for e in events if e['type'] == 'status']
        assert stages == ['正在处理你的问题…', '正在分析问题…', '正在分析已取得的资料…', '正在生成回答…']
        assert 'private' not in str(events)
    asyncio.run(check())


def test_disconnect_cancels_the_owned_agent_task():
    async def check():
        stopped = asyncio.Event()
        class BlockingLoop:
            async def process_direct(self, **kw):
                try:
                    await kw['on_stream']('started')
                    await asyncio.Event().wait()
                finally:
                    stopped.set()
        stream = runtime_with(BlockingLoop()).events('问题', 'cancel', '海淀', 2025)
        await anext(stream)  # initial public status
        assert (await anext(stream))['type'] == 'status'  # first answer is arriving
        assert (await anext(stream))['type'] == 'delta'
        await stream.aclose()
        assert stopped.is_set()
    asyncio.run(check())


def test_failure_sends_a_terminal_error_without_exception_details():
    async def check():
        class FailingLoop:
            async def process_direct(self, **kw):
                raise RuntimeError('private transport details')
        events = [e async for e in runtime_with(FailingLoop()).events('问题', 'fail', '海淀', 2025)]
        assert events[-1]['type'] == 'error'
        assert 'private transport details' not in str(events)
    asyncio.run(check())


def test_start_resolves_environment_and_limits_tools(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from nanobot.agent.loop import AgentLoop
    from nanobot.agent.tools.mcp import MCPProvider
    from nanobot.config import home, loader
    monkeypatch.setenv('GEP_TEST_TOKEN', 'test-only-value')
    monkeypatch.setenv('GEP_DATA', str(tmp_path / 'data'))
    config_path = tmp_path / 'config.json'
    config_path.write_text(json.dumps({'providers': {'moonshot': {'apiKey': '${GEP_TEST_TOKEN}'}},
                                       'tools': {'mcpServers': {'gep': {'command': 'python', 'env': {}}}}}))
    captured = {}
    async def noop():
        pass
    def build_loop(config, **kw):
        captured['config'] = config
        return SimpleNamespace(aclose=noop, context=SimpleNamespace(
            skills=SimpleNamespace(get_always_skills=lambda: ["gep-accounting"])))
    monkeypatch.setattr(AgentLoop, 'from_config', build_loop)
    monkeypatch.setattr(MCPProvider, 'from_config', lambda *args: SimpleNamespace(
        connect=noop, aclose=noop, connected_server_names={'gep'}))
    monkeypatch.setattr(home, 'set_home_path', lambda path: None)
    monkeypatch.setattr(loader, 'set_config_path', lambda path: None)
    async def check():
        runtime = AgentRuntime(); runtime.config_path = config_path
        await runtime.start()
        config = captured['config']
        assert config.providers.moonshot.api_key == 'test-only-value'
        assert not config.tools.exec.enable and not config.tools.file.enable and not config.tools.cli_apps.enable
        assert config.tools.mcp_servers['gep'].env['GEP_DATA'] == str(tmp_path / 'data')
        await runtime.aclose()
    asyncio.run(check())


def test_provider_error_response_is_not_reported_as_success():
    async def check():
        class ErrorLoop:
            async def process_direct(self, **kw):
                return type('Reply', (), {'content': 'Error: invalid_authentication_error'})()
        events = [e async for e in runtime_with(ErrorLoop()).events('问题', 'error', '海淀', 2025)]
        assert events[-1]['type'] == 'error'
        assert 'invalid_authentication' not in str(events)
    asyncio.run(check())


def test_internal_cancellation_emits_error_instead_of_heartbeating_forever():
    class CancelledLoop:
        async def process_direct(self, **kw):
            await kw['on_stream']('已有部分文字')
            raise asyncio.CancelledError()

    async def check():
        async with asyncio.timeout(1):
            events = [e async for e in runtime_with(CancelledLoop()).events('问题', 'internal-cancel', '海淀', 2025)]
        assert events[-1]['type'] == 'error'
        assert '中断' in events[-1]['message']
        assert any(e.get('text') == '已有部分文字' for e in events)
        assert not any(e['type'] in {'done', 'heartbeat'} for e in events)

    asyncio.run(check())


def test_blank_provider_response_is_not_saved_as_a_successful_answer():
    class EmptyLoop:
        async def process_direct(self, **kw):
            return type('Reply', (), {'content': '  \n'})()

    async def check():
        events = [e async for e in runtime_with(EmptyLoop()).events('问题', 'empty', '海淀', 2025)]
        assert events[-1]['type'] == 'error'
        assert '没有取得完整回答' in events[-1]['message']

    asyncio.run(check())
