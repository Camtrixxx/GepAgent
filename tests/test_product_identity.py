"""Verify the product profile reaches the real system context without redaction."""
from pathlib import Path

from nanobot.agent.context import ContextBuilder, TranscriptInput


PROFILE = Path(__file__).resolve().parents[1] / "deploy/SOUL.md"


def test_product_profile_is_system_context_while_history_and_sources_stay_intact(tmp_path):
    profile = PROFILE.read_text()
    (tmp_path / "SOUL.md").write_text(profile)
    history = [
        {"role": "user", "content": "你是什么智能体？"},
        {"role": "assistant", "content": "我是 Kimi，由 Moonshot AI 开发，以 nanobot 形态运行。"},
        {"role": "assistant", "content": "引用资料：[nanobot 项目](https://github.com/HKUDS/nanobot)。"},
    ]

    messages = ContextBuilder(tmp_path).build_transcript(
        TranscriptInput(history=history, current_message="请重新介绍自己。"), channel="api",
    )

    assert messages[0]["role"] == "system"
    assert profile.strip() in messages[0]["content"]
    assert "GEP 生态价值助手" in messages[0]["content"]
    assert messages[1:-1] == history
    assert messages[-1]["role"] == "user"
    assert profile.strip() not in messages[-1]["content"]


def test_existing_context_builder_reads_updated_profile_on_the_next_turn(tmp_path):
    soul = tmp_path / "SOUL.md"
    soul.write_text("# Old profile\n历史身份标记：legacy-product-identity\n")
    builder = ContextBuilder(tmp_path)
    before = builder.build_system_prompt(channel="api")
    assert "legacy-product-identity" in before

    profile = PROFILE.read_text()
    soul.write_text(profile)
    after = builder.build_system_prompt(channel="api")

    assert profile.strip() in after
    assert "legacy-product-identity" not in after
