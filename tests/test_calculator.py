import json

import pytest

from gep_core.calculator import calculate, evaluate
from gep_core.service import DOCS, GepService


def test_multistep_unit_conversion_and_estimate_is_not_formal(tmp_path):
    svc = GepService(tmp_path)
    inputs = {
        "area": {"value": 12, "unit": "km²", "origin": "user", "basis": "用户提供12平方公里"},
        "rate": {"value": 1.206, "unit": "t C/(hm²·a)", "origin": "assumption", "basis": "验收假设，非本地实测"},
        "price": {"value": 111, "unit": "元/t CO₂", "origin": "user", "basis": "用户提供的情景单价"},
    }
    steps = [
        {"name": "hectares", "expression": "area*100", "unit": "hm²"},
        {"name": "carbon", "expression": "hectares*rate*44/12", "unit": "t CO₂/a"},
        {"name": "value", "expression": "carbon*price", "unit": "元/a"},
    ]
    out = svc.calculate(inputs, steps, "森林项目估算", "海淀2024年假设项目")
    assert out["result"]["value"] == pytest.approx(589010.4)
    assert out["formal"] is False and out["assumptions"] == ["rate"]
    assert out["steps"][2]["inputs"] == {"carbon": pytest.approx(5306.4), "price": 111}
    assert out["steps"][2]["substituted"] == "5306.4 * 111"
    assert "输入1：12 平方公里；用户提供：" in out["trace_text"]
    assert "步骤3：5306.4 × 111 = 589010.4 元/年" in out["trace_text"]
    assert out["result"]["label"] == "步骤3的结果"
    assert all(name not in out["trace_text"] for name in ("area", "rate", "price", "hectares", "carbon"))
    assert json.loads(open(out["record"]).read())["inputs"] == inputs
    assert svc.store.db.execute("select count(*) from evidence").fetchone()[0] == 0
    assert svc.store.db.execute("select count(*) from param_state").fetchone()[0] == 0
    assert svc.store.db.execute("select count(*) from audit").fetchone()[0] == 0


def test_weighted_comparison_and_bounded_functions():
    assert evaluate("sum([a*2,b*3])/5", {"a": 10, "b": 20}) == 16
    assert evaluate("sqrt(81)+abs(-2)+max(1,3)", {}) == 14


def test_project_calculation_shows_numeric_steps_and_names_the_final_difference():
    inputs = {
        name: {"value": value, "unit": unit, "origin": "user", "basis": "回放用户数据与指定情景"}
        for name, value, unit in [("area", 1200, "亩"), ("ecsr", .758, "t C/(hm²·a)"),
                                  ("scsr", .448, "t C/(hm²·a)"), ("price", 111, "元/t CO₂")]
    }
    inputs["area"]["label"] = "林地面积"
    steps = [
        {"name": "ha", "label": "换算面积", "expression": "area/15", "unit": "hm²"},
        {"name": "co2", "label": "固定二氧化碳", "expression": "ha*(ecsr+scsr)*44/12", "unit": "t CO₂/a"},
        {"name": "base", "label": "基准价值", "expression": "co2*price", "unit": "元/a"},
        {"name": "higher_price", "expression": "price*1.2", "unit": "元/t CO₂"},
        {"name": "higher_value", "expression": "co2*higher_price", "unit": "元/a"},
        {"name": "difference", "label": "价值增加", "expression": "higher_value-base", "unit": "元/a"},
        {"name": "difference_wan", "label": "价值增加（万元）", "expression": "difference/10000", "unit": "万元/a"},
    ]
    result = calculate(inputs, steps, "森林项目碳价情景比较", "海淀2024年1200亩项目")
    assert [s["value"] for s in result["steps"]] == pytest.approx([80, 353.76, 39267.36, 133.2, 47120.832, 7853.472, .7853472])
    assert result["steps"][2]["substituted"] == "353.76 * 111"
    assert result["steps"][5]["substituted"] == "47120.832 - 39267.36"
    assert result["steps"][-1]["substituted"] == "7853.472 / 10000"
    assert result["result"]["name"] == "difference_wan" and result["result"]["label"] == "价值增加（万元）"
    assert result["inputs"]["area"]["label"] == "林地面积"
    assert "47120.832 - 39267.36 = 7853.472" in result["trace_text"]
    assert "7853.472 ÷ 10000 = 0.7853472" in result["trace_text"]
    for step in result["steps"]:
        assert evaluate(step["substituted"], {}) == pytest.approx(step["value"])


def test_forest_trace_uses_meaningful_chinese_labels_and_readable_units():
    inputs = {
        "area": {"label": "森林面积", "value": 15321.58, "unit": "hm²", "origin": "source", "basis": "当地森林资源公报"},
        "ECSR": {"label": "植被固碳速率", "value": .758, "unit": "t C/(hm²·a)", "origin": "source", "basis": "地方标准参考值"},
        "SCSR": {"label": "土壤固碳速率", "value": .448, "unit": "t C/(hm²·a)", "origin": "assumption", "basis": "暂用参考值，非地块实测"},
        "carbon_price": {"label": "碳价", "value": 111, "unit": "元/t CO₂", "origin": "user", "basis": "用户指定价格"},
    }
    steps = [
        {"name": "annual_carbon", "label": "每年固定的碳", "expression": "area*(ECSR+SCSR)", "unit": "t C/a"},
        {"name": "annual_CO2", "label": "换算成二氧化碳", "expression": "annual_carbon*44/12", "unit": "t CO₂/a"},
        {"name": "annual_value", "label": "每年的固碳价值", "expression": "annual_CO2*carbon_price", "unit": "元/a"},
        {"name": "value_per_hm2", "label": "每公顷的价值", "expression": "annual_value/area", "unit": "元/(hm²·a)"},
    ]
    result = calculate(inputs, steps, "森林固碳估算", "海淀2024年森林")
    text = result["trace_text"]
    assert "森林面积：15321.58 公顷；来源资料/记录：当地森林资源公报" in text
    assert "吨碳/（公顷·年）" in text and "吨二氧化碳/年" in text
    assert "估算假设：暂用参考值" in text and "用户提供：用户指定价格" in text
    assert "每年的固碳价值：67752.02676 × 111 = 7520474.97036 元/年" in text
    assert "每公顷的价值：7520474.97036 ÷ 15321.58 = 490.842 元/（公顷·年）" in text
    assert all(name not in text for name in (*inputs, *(s["name"] for s in steps), "hm²", "source：", "user：", "assumption："))
    assert result["result"]["label"] == "每公顷的价值"
    assert result["result"]["value"] == pytest.approx(490.842)
    # Friendly text leaves the calculation and original declarations intact.
    assert result["inputs"] == inputs
    assert result["steps"][0]["expression"] == "area*(ECSR+SCSR)"
    assert result["steps"][0]["unit"] == "t C/a"


def test_derived_hypothetical_value_is_not_labeled_public_observation():
    basis = "沿用本会话上一轮的假设情景计算结果，不是公开观测"
    result = calculate({"value_yuan": {"label": "上一轮假设金额", "value": 117183,
        "unit": "元/年", "origin": "source", "basis": basis}},
        [{"name": "value_wan", "label": "换算为万元", "expression": "value_yuan/10000", "unit": "万元/年"}],
        "单位换算", "沿用上一轮假设范围")
    assert result["result"]["value"] == 11.7183
    assert result["inputs"]["value_yuan"]["basis"] == basis
    assert result["inputs"]["value_yuan"]["origin"] == "source"
    assert "来源资料/记录：" + basis in result["trace_text"]
    assert "公开资料：" not in result["trace_text"]
    assert result["formal"] is False


def test_ordinary_amounts_and_literal_exponents_display_as_decimal_without_correcting_input():
    result = calculate({"amount": {"value": 1200000, "unit": "元", "origin": "source",
                                   "basis": "提供的片段记载1000000元，尚需核对输入"}},
                       [{"name": "combined", "expression": "amount+1e6", "unit": "元"}], "数值复核", "测试")
    assert result["inputs"]["amount"]["value"] == 1200000
    assert result["result"]["value"] == 2200000 and result["result"]["label"] == "步骤1的结果"
    assert "输入1：1200000 元" in result["trace_text"]
    assert "步骤1：1200000 + 1000000 = 2200000 元" in result["trace_text"]
    assert "e+" not in result["trace_text"] and "amount" not in result["trace_text"]


@pytest.mark.parametrize("expression", ["x**2", "-x**2", "x-y", "x/(y+1e-10)", "sum([x,y,1e-9])"])
def test_substitution_preserves_negative_precedence_and_scientific_notation(expression):
    inputs = {name: {"value": value, "unit": "1", "origin": "user", "basis": "数值边界测试"}
              for name, value in {"x": -2, "y": 1e-9}.items()}
    out = calculate(inputs, [{"name": "result", "expression": expression, "unit": "1"}], "数值核对", "测试")
    step = out["steps"][0]
    assert evaluate(step["substituted"], {}) == pytest.approx(evaluate(expression, {"x": -2, "y": 1e-9}))
    if expression == "x**2":
        assert "(-2) ** 2" == step["substituted"]


@pytest.mark.parametrize("expression", [
    "__import__('os').system('touch /tmp/gep-should-not-exist')",
    "().__class__", "open('/etc/passwd').read()", "[x for x in range(5)]",
    "lambda: 1", "a[0]", "2**1000000", "10**(10**10)", "1e999", "True", "1/0",
    "sum([1]*1000000000)", "unknown+1", "sqrt(-1)", "1+" * 600,
])
def test_invalid_code_and_unbounded_work_are_rejected(expression):
    out = calculate({"x": {"value": 1, "unit": "1", "origin": "user", "basis": "test"}},
                    [{"name": "result", "expression": expression, "unit": "1"}], "test", "test")
    assert out["error"] == "E_CALCULATE" and out["formal"] is False


def test_inputs_must_explain_origin_units_and_assumptions():
    out = calculate({"x": {"value": 10}}, [{"name": "y", "expression": "x*2", "unit": "元"}], "估算", "海淀2024")
    assert out["error"] == "E_CALCULATE"


@pytest.mark.parametrize("a,b,expression", [
    (1000000000000.01, 1000000000000, "a-b"),
    (1000000000000.01, 1000000000000, "1000000000000.01-b"),
    (1.000000000000001, 1, "a-b"),
    (1.000000000000001, 1, "1/(a-b)"),
])
def test_trace_preserves_small_differences_and_denominators(a, b, expression):
    inputs = {name: {"value": value, "unit": "1", "origin": "user", "basis": "用户提供的精细变化量"}
              for name, value in {"a": a, "b": b}.items()}
    result = calculate(inputs, [{"name": "change", "expression": expression, "unit": "1"}],
                       "核对变化量", "同一对象前后比较")
    step = result["steps"][0]
    assert evaluate(step["substituted"], {}) == step["value"]
    # The public trace must not reduce distinct values to the same printed input.
    assert str(a) in result["trace_text"]
    assert str(a) in step["substituted"]


def test_snapshot_reader_locates_exact_context_and_blocks_other_files(tmp_path):
    svc = GepService(tmp_path / "run")
    text = "URL: https://example.org/data\n" + "正文\n" * 100 + "海淀森林面积15321.58公顷\n" + "尾文\n" * 100
    snapshot = svc.root / "snapshots/source.txt"
    snapshot.write_text(text)
    out = svc.read_snapshot(str(snapshot), "15321.58", limit=200)
    assert out["text"] == text[out["offset"]:out["next_offset"]]
    assert "海淀森林面积15321.58公顷" in out["text"]
    assert out["source_url"] == "https://example.org/data"
    assert svc.read_snapshot(str(snapshot), "不存在")["found"] is False
    assert svc.read_snapshot(str(DOCS / "DB11-T2059-2022.txt"), "0.758")["found"]
    private = tmp_path / "private.txt"
    private.write_text("private")
    assert svc.read_snapshot(str(private))["error"] == "E_SOURCE"
    link = svc.root / "snapshots/link.txt"
    link.symlink_to(private)
    assert svc.read_snapshot(str(link))["error"] == "E_SOURCE"
