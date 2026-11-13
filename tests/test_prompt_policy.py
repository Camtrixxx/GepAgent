"""Keep the full accounting policy in native system context, not chat history."""
import asyncio
from pathlib import Path

from nanobot.agent.context import ContextBuilder, TranscriptInput

from gep_web.agent import AgentRuntime, accounting_instructions


ROOT = Path(__file__).resolve().parents[1]


def test_multi_turn_requests_keep_user_facts_and_only_one_system_policy(tmp_path):
    skill = tmp_path / "skills/gep-accounting"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text((ROOT / "skills/gep-accounting/SKILL.md").read_text())
    (tmp_path / "SOUL.md").write_text((ROOT / "deploy/SOUL.md").read_text())
    builder = ContextBuilder(tmp_path)
    assert "gep-accounting" in builder.skills.get_always_skills()

    class RecordingLoop:
        history = []
        requests = []

        async def process_direct(self, **kw):
            text = kw["content"]
            self.requests.append(builder.build_transcript(
                TranscriptInput(history=list(self.history), current_message=text), channel="api"))
            answer = "已保留来源：https://example.org/forest，价格为用户给定情景。"
            self.history.extend([{"role": "user", "content": text},
                                 {"role": "assistant", "content": answer}])
            return type("Reply", (), {"content": answer})()

    loop = RecordingLoop()
    runtime = AgentRuntime()

    async def start():
        return loop

    runtime.start = start
    questions = ["森林面积9471公顷，价格111元/吨。", "价格提高两成，其他不变。",
                 "请保留这段原文：\n\n用户问题：此处也是用户提供的文字。"]

    async def check():
        for question in questions:
            events = [e async for e in runtime.events(question, "prompt-size", "海淀", 2025)]
            assert events[-1]["type"] == "done"

    asyncio.run(check())
    policy = accounting_instructions()
    for request in loop.requests:
        assert request[0]["role"] == "system"
        assert policy in request[0]["content"]
        assert sum(policy in message.get("content", "") for message in request) == 1
        assert "不能把未知项自动补0" in request[0]["content"]
    user_messages = [m["content"] for m in loop.history if m["role"] == "user"]
    assert user_messages == [f"当前核算范围：海淀，2025 年。\n\n用户问题：{q}" for q in questions]
    assert all(len(m) < 150 for m in user_messages)
    assert "9471公顷" in loop.requests[-1][1]["content"]
    assert "https://example.org/forest" in loop.requests[-1][2]["content"]


def test_start_refuses_a_workspace_without_accounting_policy_and_closes_resources(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import pytest
    from nanobot.agent.loop import AgentLoop
    from nanobot.agent.tools.mcp import MCPProvider
    from nanobot.config import home, loader

    closed = []

    async def close_loop():
        closed.append("loop")

    async def close_mcp():
        closed.append("mcp")

    async def unexpected_connect():
        raise AssertionError("A missing policy must fail before starting accounting tools")

    loop = SimpleNamespace(aclose=close_loop, context=SimpleNamespace(
        skills=SimpleNamespace(get_always_skills=lambda: [])))
    monkeypatch.setattr(AgentLoop, "from_config", lambda *a, **kw: loop)
    monkeypatch.setattr(MCPProvider, "from_config", lambda *a, **kw: SimpleNamespace(
        connect=unexpected_connect, aclose=close_mcp))
    monkeypatch.setattr(home, "set_home_path", lambda path: None)
    monkeypatch.setattr(loader, "set_config_path", lambda path: None)
    config = tmp_path / "config.json"
    config.write_text("{}")
    runtime = AgentRuntime()
    runtime.config_path = config

    with pytest.raises(RuntimeError, match="未加载核算规则"):
        asyncio.run(runtime.start())
    assert closed == ["loop", "mcp"]
    assert runtime.loop is None and runtime.mcp is None
