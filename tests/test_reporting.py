"""Export correctness: preserved zeros, actual scope and immutable evidence."""
from copy import deepcopy
from decimal import Decimal
import hashlib
import io
import json

from docx import Document
import pytest

from gep_core.reporting import blocks, build_brief, calculation_blocks, render_docx, render_html


def analysis(calculations=None, events=None):
    return {"id": "test-analysis", "title": "用户分析", "region": "海淀", "year": 2025,
            "status": "complete", "question": "帮我比较一下", "answer": "测试记录",
            "calculations": calculations or [], "events": events or []}


@pytest.mark.parametrize("left_year,left_value,right_year,right_value,difference", [
    (2025, 106, 2024, 111, 5), (2024, 111, 2025, 106, -5),
])
def test_export_comparison_direction_is_explicit_without_rewriting_observed_values(
        left_year, left_value, right_year, right_value, difference):
    comparison = {"comparable": True,
        "left": {"id": "left", "name": "碳价", "region": "北京", "year": left_year, "value": left_value, "unit": "元/吨二氧化碳"},
        "right": {"id": "right", "name": "碳价", "region": "北京", "year": right_year, "value": right_value, "unit": "元/吨二氧化碳"},
        "delta": {"absolute": difference, "relative_percent": difference / left_value * 100, "unit": "元/吨二氧化碳"}}
    original = deepcopy(comparison)
    payload = build_brief("价格比较", [], [analysis(events=[{"comparison": comparison}])])
    direction = f"从{left_year}年（基期）到{right_year}年（比较期）"
    text = render_html(payload).decode()
    doc = Document(io.BytesIO(render_docx(payload)))
    paragraphs = "\n".join(p.text for p in doc.paragraphs)
    for content in (text, paragraphs):
        assert direction in content
        assert "差值为比较期减去基期，变化率以基期为分母" in content
        assert f"差值：{difference} 元/吨二氧化碳" in content
    assert comparison == original


def test_spatial_zero_is_exported_as_zero_in_html_and_word():
    spatial = {"remote_sensing": {"coverage": {"scope": "用户指定矩形"},
                                  "areas": [
                                      {"name": "园地与草地", "horizontal_area_hm2": 0, "pixel_count": 0},
                                      {"name": "森林", "horizontal_area_hm2": 40.34, "pixel_count": 4034},
                                  ]}}
    payload = build_brief("空间统计", [], [analysis(events=[spatial])])
    rows = next(content[1] for kind, content in blocks(payload)
                if kind == "table" and content[0][0] == "类别")
    assert rows == [["园地与草地", "0", "0"], ["森林", "40.34", "4034"]]
    assert "<td>园地与草地</td><td>0</td><td>0</td>" in render_html(payload).decode()
    document = Document(io.BytesIO(render_docx(payload)))
    spatial_table = next(t for t in document.tables if t.rows[0].cells[0].text == "类别")
    assert [c.text for c in spatial_table.rows[1].cells] == ["园地与草地", "0", "0"]


@pytest.mark.parametrize("scope", ["朝阳区 · 2024年 · 用户假设1000亩", "2024年与2025年北京碳市场价格比较"])
def test_calculation_scope_survives_export_instead_of_inheriting_ui_region_year(scope):
    calculation = {"purpose": "用户情景估算", "scope": scope,
                   "steps": [{"expression": "1000/15*1.206*44/12*106", "value": 31248.8, "unit": "元/年"}],
                   "result": {"value": 31248.8, "unit": "元/年"}}
    payload = build_brief("情景简报", [], [analysis(calculations=[calculation])])
    summary = next(content for kind, content in blocks(payload)
                   if kind == "table" and content[0][0] == "计算")
    assert summary[1][0][1] == scope
    assert ("text", "计算适用范围：" + scope) in list(calculation_blocks(calculation))
    html = render_html(payload).decode()
    assert scope in html
    doc = Document(io.BytesIO(render_docx(payload)))
    assert any("计算适用范围：" + scope == p.text for p in doc.paragraphs)


def test_structured_calculation_region_year_take_priority_over_session_context():
    calculation = {"purpose": "跨地区计算", "region": "朝阳", "year": 2024,
                   "steps": [{"expression": "0*106", "value": 0, "unit": "元/年"}],
                   "result": {"value": 0, "unit": "元/年"}}
    payload = build_brief("计算", [], [analysis(calculations=[calculation])])
    summary = next(content for kind, content in blocks(payload)
                   if kind == "table" and content[0][0] == "计算")
    assert summary[1][0][1] == "朝阳 · 2024 年"
    assert summary[1][0][2] == "0 元/年"


def test_export_freezes_nested_input_records_before_computing_its_fingerprint():
    result = {"id": "r", "name": "缺失分项", "region": "海淀", "year": 2025,
              "value": None, "unit": "元/年", "source_refs": [{"quote": "原文"}]}
    calc = {"purpose": "估算", "scope": "用户给定范围", "result": {"value": 10, "unit": "元/年"}}
    a = analysis(calculations=[calc])
    original_result, original_analysis = deepcopy(result), deepcopy(a)
    payload = build_brief("冻结简报", [result], [a])
    result["source_refs"][0]["quote"] = "后来修改的原文"
    a["calculations"][0]["result"]["value"] = 999
    assert payload["results"] == [original_result]
    assert payload["analyses"] == [original_analysis]
    expected = hashlib.sha256(json.dumps({k: v for k, v in payload.items() if k != "snapshot_sha256"},
                                        ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()
    assert payload["snapshot_sha256"] == expected
    table = next(content for kind, content in blocks(payload)
                 if kind == "table" and content[0][0] == "指标")
    assert table[1][0][2] == "未提供分项值"


def test_available_method_does_not_become_an_executed_calculation_in_export(tmp_path):
    from gep_core.results import ResultCatalog, REPORT_DATASET
    result = ResultCatalog(tmp_path).get_result(REPORT_DATASET + ":RS-3")
    assert result["can_recalculate"] is True
    assert result["verification"]["arithmetic"] == "available"
    payload = build_brief("仅引用报告", [result], [analysis()])
    content = list(blocks(payload))
    table = next(value for kind, value in content if kind == "table" and value[0][0] == "指标")
    assert table[1][0][2:] == ["600 万元/年", "报告引用"]
    assert ("heading", "本次计算摘要") not in content
    assert payload["analyses"][0]["calculations"] == []


def test_calculation_equations_keep_declared_units_and_explicit_conversion_steps():
    calculation = {
        "scope": "100公顷假设森林，年度固碳",
        "inputs": {"amount": {"label": "年度固碳金额", "value": 46873.2,
                                "unit": "元/年", "basis": "前一步计算"}},
        "steps": [
            {"label": "年度固碳价值", "substituted": "442.2 * 106", "value": 46873.2, "unit": "元/年"},
            {"label": "换算万元", "substituted": "46873.2 / 10000", "value": 4.68732, "unit": "万元/年"},
        ],
        "result": {"value": 46873.2, "unit": "元/年"},
    }
    payload = build_brief("试算步骤", [], [analysis(calculations=[calculation])])
    content = list(calculation_blocks(calculation))
    assert ("text", "1. 年度固碳价值：442.2 * 106 = 46,873.2 元/年") in content
    assert ("text", "2. 换算万元：46873.2 / 10000 = 4.68732 万元/年") in content
    inputs = next(value for kind, value in content if kind == "table")
    assert inputs[1][0][1] == "46,873.2 元/年"
    assert "442.2 * 106 = 46,873.2 元/年" in render_html(payload).decode()
    doc = Document(io.BytesIO(render_docx(payload)))
    assert any("442.2 * 106 = 46,873.2 元/年" in p.text for p in doc.paragraphs)
    summary = next(value for kind, value in blocks(payload)
                   if kind == "table" and value[0][0] == "计算")
    assert summary[1][0][2] == "4.6873 万元/年"


@pytest.mark.parametrize("left,right,expected_left,expected_right,expected_difference", [
    (100000000000001, 100000000000000, "100,000,000,000,001", "100,000,000,000,000", "1"),
    (1.000000000000001, 1.0, "1.000000000000001", "1", "0.0000000000000011102230246251565"),
])
def test_export_preserves_adjacent_inputs_and_their_difference(left, right, expected_left, expected_right, expected_difference):
    from gep_core.calculator import calculate
    inputs = {name: {"label": label, "value": value, "unit": "元", "origin": "user", "basis": "用户提供的精细变化量"}
              for name, label, value in [("before", "原金额", left), ("after", "新金额", right)]}
    calculation = calculate(inputs, [{"name": "difference", "label": "金额差", "expression": "before-after", "unit": "元"}],
                            "核对微小变化", "同一对象同口径金额比较")
    payload = build_brief("精细变化", [], [analysis(calculations=[calculation])])
    html = render_html(payload).decode()
    assert f"{expected_left} 元" in html and f"{expected_right} 元" in html
    doc = Document(io.BytesIO(render_docx(payload)))
    input_table = next(t for t in doc.tables if t.rows[0].cells[0].text == "输入")
    displayed = [row.cells[1].text for row in input_table.rows[1:]]
    assert displayed == [f"{expected_left} 元", f"{expected_right} 元"]
    assert displayed[0] != displayed[1]
    # Read the actual document back and verify round-trip numbers, not just the
    # presence of a nonzero difference elsewhere in the generated document.
    decoded = [Decimal(text.removesuffix(" 元").replace(",", "")) for text in displayed]
    assert decoded == [Decimal(str(left)), Decimal(str(right))]
    equation = next(p.text for p in doc.paragraphs if p.text.startswith("1. 金额差："))
    assert equation.endswith(f"= {expected_difference} 元")


def test_original_unit_integer_display_does_not_round_through_float():
    from gep_core.reporting import value_text
    exact_integer = 100000000000000000001
    assert value_text(exact_integer, "元", compact=False) == "100,000,000,000,000,000,001 元"


def test_water_runoff_provenance_survives_actual_html_and_word_exports(tmp_path):
    from gep_core.results import ResultCatalog, REPORT_DATASET
    catalog = ResultCatalog(tmp_path)
    calculation = catalog.recalculate(REPORT_DATASET + ":RS-1")
    payload = build_brief("水源涵养复核", [catalog.get_result(REPORT_DATASET + ":RS-1")],
                          [analysis(calculations=[calculation])])
    expected_quote = "α | 径流系数（绿地/森林/园草/耕地/水域） | 0.192 0/0.013 3/0.095 4/0.469 6/0 | —"
    html = render_html(payload).decode()
    assert expected_quote in html and "Word正文块347，行4" in html
    doc = Document(io.BytesIO(render_docx(payload)))
    assert expected_quote in [p.text for p in doc.paragraphs]
    assert any("Word正文块347，行4" in p.text for p in doc.paragraphs)
    inputs = next(t for t in doc.tables if t.rows[0].cells[0].text == "输入")
    rows = {r.cells[0].text: [c.text for c in r.cells] for r in inputs.rows[1:]}
    for name, value in [("城市绿地", "0.192"), ("森林", "0.0133"), ("园地与草地", "0.0954"),
                        ("耕地", "0.4696"), ("湿地与水域", "0")]:
        row = rows[name + "地表径流系数"]
        assert row[1] == value + " 无量纲"
        assert "Word正文块347，行4" in row[-1] and f"{name}={value}" in row[-1]
    assert any("保留耕地负项" in p.text for p in doc.paragraphs)
    assert any("810,415,061.985 元/年" in p.text for p in doc.paragraphs)


def test_chained_corrections_keep_original_figures_but_only_latest_result_in_summary():
    first, second, last, scenario_id = (char * 32 for char in "abcd")
    def calculation(identifier, value):
        return {"calculation_id": identifier, "purpose": "人均GEP", "scope": "同一报告人口与总额",
                "steps": [{"label": "人均GEP", "substituted": "报告总额 / 人数 / 10000",
                           "value": value, "unit": "万元/(人·年)"}],
                "result": {"value": value, "unit": "万元/(人·年)"}}
    old = calculation(first, 6619.73833713268)
    old.update(review_status="superseded", superseded_by=second, correction_reason="纠正万人到人数的单位换算")
    middle = calculation(second, .66)
    middle.update(review_status="superseded", superseded_by=last, correction_reason="避免过早舍入总额",
                  supersedes_calculation_id=first, applied_correction_reason="纠正万人到人数的单位换算")
    final = calculation(last, .661973833713268)
    final.update(review_status="corrected", supersedes_calculation_id=second, correction_reason="避免过早舍入总额")
    scenario = calculation(scenario_id, .7)
    scenario["purpose"] = "另一个人口假设"
    payload = build_brief("更正记录", [], [analysis(calculations=[old, middle, final, scenario])])
    rows = next(value[1] for kind, value in blocks(payload) if kind == "table" and value[0][0] == "计算")
    assert len(rows) == 2 and [row[0] for row in rows] == ["人均GEP", "另一个人口假设"]
    assert rows[0][-1].startswith("已更正；") and "已更正" not in rows[1][-1]
    html = render_html(payload).decode()
    assert html.count("<h3>已更正，仅保留核查过程，不作为结论</h3>") == 2
    assert "6,619.73833713268 万元/(人·年)" in html
    doc = Document(io.BytesIO(render_docx(payload)))
    paragraphs = [p.text for p in doc.paragraphs]
    assert paragraphs.count("已更正，仅保留核查过程，不作为结论") == 2
    assert "更正后记录：" + second in paragraphs and "更正后记录：" + last in paragraphs
    assert "更正前记录：" + first in paragraphs and "更正前记录：" + second in paragraphs
    assert "本次更正依据：纠正万人到人数的单位换算" in paragraphs
    assert "更正原因：避免过早舍入总额" in paragraphs
    assert any("6,619.73833713268 万元/(人·年)" in p for p in paragraphs)
    assert any("0.661973833713268 万元/(人·年)" in p for p in paragraphs)
    summary = next(t for t in doc.tables if t.rows[0].cells[0].text == "计算")
    assert len(summary.rows) == 3
    assert [r.cells[0].text for r in summary.rows[1:]] == ["人均GEP", "另一个人口假设"]
    assert payload["analyses"][0]["calculations"][0]["steps"][0]["value"] == 6619.73833713268


@pytest.mark.parametrize("status", ["unresolved_correction", None])
def test_unresolved_correction_does_not_claim_any_old_record_is_superseded(status):
    old = {"calculation_id": "a" * 32, "purpose": "旧试算", "scope": "范围",
           "steps": [{"expression": "5*2", "value": 10, "unit": "元"}],
           "result": {"value": 10, "unit": "元"}}
    candidate = {"calculation_id": "b" * 32, "purpose": "待确认更正", "scope": "范围",
                 "supersedes_calculation_id": "c" * 32, "correction_reason": "声明另一个未知计算存在单位错误",
                 "steps": [{"expression": "5*4", "value": 20, "unit": "元"}],
                 "result": {"value": 20, "unit": "元"}}
    if status:
        candidate["review_status"] = status
    payload = build_brief("关联未确认", [], [analysis(calculations=[old, candidate])])
    html = render_html(payload).decode()
    assert "更正关联未确认，未替换原记录" in html
    assert "声明更正前记录：" + "c" * 32 in html
    assert "已更正，仅保留核查过程，不作为结论" not in html
    doc = Document(io.BytesIO(render_docx(payload)))
    summary = next(t for t in doc.tables if t.rows[0].cells[0].text == "计算")
    assert [r.cells[2].text for r in summary.rows[1:]] == ["10 元", "20 元"]
    assert "更正关联未确认，未替换原记录" in summary.rows[2].cells[-1].text
    assert "声明更正前记录：" + "c" * 32 in [p.text for p in doc.paragraphs]
    assert "review_status" not in payload["analyses"][0]["calculations"][0]


def test_superseded_only_record_keeps_audit_details_without_active_summary():
    calculation = {"calculation_id": "a" * 32, "purpose": "错误试算", "scope": "范围",
                   "review_status": "superseded", "superseded_by": "b" * 32, "correction_reason": "单位错误",
                   "steps": [{"label": "旧结果", "substituted": "1 * 10000", "value": 10000, "unit": "元"}],
                   "result": {"value": 10000, "unit": "元"}}
    payload = build_brief("旧过程", [], [analysis(calculations=[calculation])])
    content = list(blocks(payload))
    assert ("heading", "本次计算摘要") not in content
    doc = Document(io.BytesIO(render_docx(payload)))
    assert "已更正，仅保留核查过程，不作为结论" in [p.text for p in doc.paragraphs]
    assert "1. 旧结果：1 * 10000 = 10,000 元" in [p.text for p in doc.paragraphs]


def test_actual_calculation_leads_word_and_html_while_original_remains_a_comparison(tmp_path):
    from gep_core.results import ResultCatalog, REPORT_DATASET
    catalog = ResultCatalog(tmp_path)
    baseline = catalog.get_result(REPORT_DATASET + ":RS-3")
    computed = catalog.recalculate(baseline["id"])
    scenario = catalog.recalculate(baseline["id"], {"carbon_price": 120})
    payload = build_brief("固碳计算与情景", [baseline], [analysis(calculations=[computed, scenario])])
    content = list(blocks(payload))
    assert content.index(("heading", "本次计算摘要")) < content.index(("heading", "已有成果对照（未改写原值）"))
    tables = [data for kind, data in content if kind == "table"]
    assert tables[0][0][0] == "计算" and len(tables[0][1]) == 2
    assert [row[2] for row in tables[0][1]] == ["613.6134 万元/年", "694.6567 万元/年"]
    assert tables[1][1][0][2:] == ["600 万元/年", "报告引用"]
    html = render_html(payload).decode()
    assert html.index("<h2>本次计算摘要</h2>") < html.index("<h2>已有成果对照（未改写原值）</h2>")
    assert "57888.061 * 106" in html
    assert baseline["source_refs"][0]["quote"] in html
    doc = Document(io.BytesIO(render_docx(payload)))
    assert doc.tables[0].rows[0].cells[0].text == "计算"
    assert [row.cells[2].text for row in doc.tables[0].rows[1:]] == ["613.6134 万元/年", "694.6567 万元/年"]
    assert doc.tables[1].rows[1].cells[2].text == "600 万元/年"
    equation = next(p.text for p in doc.paragraphs if p.text.startswith("8. 固碳年度价值："))
    exported = Decimal(equation.rsplit(" = ", 1)[1].removesuffix(" 元/年").replace(",", ""))
    assert abs(exported - Decimal("6136134.466")) < Decimal("0.000001")
    headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert headings.index("计算与分析过程") < headings.index("已有成果的依据与适用范围")
    assert any(p.text == baseline["source_refs"][0]["quote"] for p in doc.paragraphs)


def test_mixed_gep_report_keeps_two_carried_inputs_visible_next_to_computed_summary(tmp_path):
    from gep_core.results import ResultCatalog, REPORT_DATASET
    catalog = ResultCatalog(tmp_path)
    calculation = catalog.recalculate(REPORT_DATASET + ":GEP")
    payload = build_brief("GEP组合计算", [catalog.get_result(REPORT_DATASET + ":GEP")],
                          [analysis(calculations=[calculation])])
    content = list(blocks(payload))
    summary = next(value for kind, value in content if kind == "table" and value[0][0] == "计算")
    assert len(summary[1]) == 1
    assert "10项调节服务" in summary[1][0][-1] and "未独立重算" in summary[1][0][-1]
    assert "组合计算" in summary[1][0][0]
    carried = next(value for kind, value in content if kind == "table" and value[0][0] == "沿用的已有数据")
    assert [row[1:] for row in carried[1]] == [["14.2 亿元/年", "参与汇总，未独立重算"], ["78.8 亿元/年", "参与汇总，未独立重算"]]
    html = render_html(payload).decode()
    for item in calculation["calculation_summary"]["referenced_items"]:
        assert item["source_refs"][0]["quote"] in html
    doc = Document(io.BytesIO(render_docx(payload)))
    carried_doc = next(t for t in doc.tables if t.rows[0].cells[0].text == "沿用的已有数据")
    assert len(carried_doc.rows) == 3
    assert calculation["baseline"]["value"] == 20594000000


@pytest.mark.parametrize("change", [
    {"steps": []}, {"error": "E_FAILED"}, {"state": "running"}, {"status": "error"},
    {"kind": "report_reference"}, {"result": {"value": None, "unit": "元"}},
    {"result": {"value": True, "unit": "元"}},
])
def test_descriptions_or_failed_records_do_not_claim_a_completed_calculation(change):
    calculation = {"title": "待执行任务", "scope": "用户范围", "result": {"value": 10, "unit": "元"},
                   "steps": [{"expression": "5*2", "value": 10, "unit": "元"}],
                   "calculation_summary": {"label": "本次计算", "notice": "描述不能代替实际计算"}}
    calculation.update(change)
    payload = build_brief("结果检查", [], [analysis(calculations=[calculation])])
    content = list(blocks(payload))
    assert ("heading", "本次计算摘要") not in content
    assert not any(kind == "text" and text.startswith("本次计算范围：") for kind, text in content)
    assert "未执行独立计算" in payload["notice"]


def test_completed_steps_survive_interrupted_analysis_without_dropping_scope():
    from gep_core.calculator import calculate
    calculation = calculate({"price": {"value": 0, "unit": "元/吨", "origin": "user", "basis": "明确零价情景"}},
                            [{"name": "amount", "label": "零价结果", "expression": "price*10", "unit": "元"}],
                            "零价情景", "朝阳 · 2024年 · 用户假设10吨")
    record = analysis(calculations=[calculation])
    record["status"] = "interrupted"
    payload = build_brief("已完成步骤", [], [record])
    content = list(blocks(payload))
    summary = next(value for kind, value in content if kind == "table" and value[0][0] == "计算")
    assert summary[1][0][1:3] == ["朝阳 · 2024年 · 用户假设10吨", "0 元"]
    assert any(kind == "text" and "状态：已中止" in text for kind, text in content)
