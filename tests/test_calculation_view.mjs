import assert from "node:assert/strict";
import test from "node:test";
import { applyCalculationUpdates, calculationCoverage, calculationLabels, calculationReviewNotice, displayLabel, displayUnit, legacyCalculation, precise, readableExpression } from "../gep_web/static/calculation.mjs";

test("old rounded traces are translated without recalculating or inventing precision", () => {
  const raw = "辅助计算\n结果：490.842 元/(hm²·a)\narea = 15321.6 hm²；source：原文15321.58\nCCO2 = 111 元/t CO₂；source：2024年公告\nannual_CO2 = area*4.422 = 67752 t CO₂/a\nannual_value = annual_CO2*CCO2 = 7.52047e+06 元/a\nvalue_per_hm2 = annual_value/area = 490.842 元/(hm²·a)";
  const calculation = legacyCalculation(raw);
  assert.equal(calculation.inputs[0].value, 15321.6);
  assert.equal(calculation.steps[1].value, 7520470);
  assert.equal(precise(calculation.steps[1].value), "7,520,470");
  assert.equal(readableExpression(calculation.steps[1].expression, calculationLabels(calculation)), "年吸收二氧化碳量 × 二氧化碳价格");
  assert.equal(displayLabel(calculation.steps[2], 2), "每公顷年度价值");
  assert.equal(displayUnit(calculation.steps[2].unit), "元/公顷/年");
  assert.equal(calculation.result, undefined); // last step is not automatically the headline
  assert.equal(calculation.raw_text, raw);
});

test("labels are generic when unknown, units stay semantically distinct", () => {
  assert.equal(displayLabel({ name: "custom_variable" }, 0, true), "输入1");
  assert.equal(displayLabel({ name: "arbitrary_formula", label: "收支差额" }, 0), "收支差额");
  assert.equal(displayLabel({ name: "arbitrary_formula" }, 1), "步骤2");
  assert.equal(displayUnit("t C/(hm²·a)"), "吨碳/公顷/年");
  assert.equal(displayUnit("t CO₂/a"), "吨二氧化碳/年");
  assert.equal(displayUnit("元/t CO₂"), "元/吨二氧化碳");
  assert.equal(displayUnit("万元/a"), "万元/年");
});

test("unknown historical formats remain available as original text instead of a partial reconstruction", () => {
  const text = "计算\narea = 80 hm²；user：用户\n无法识别的一行\nvalue = area*2 = 160 元";
  const calculation = legacyCalculation(text);
  assert.deepEqual(calculation.steps, []);
  assert.deepEqual(calculation.inputs, []);
  assert.equal(calculation.raw_text, text);
});

test("display formatting preserves negative exponents and scientific notation", () => {
  assert.equal(readableExpression("(-2) ** 2 + 1e-06"), "(-2) ^ 2 + 1e-06");
  assert.equal(readableExpression("sqrt(amount)", { amount: "面积" }), "平方根(面积)");
  assert.equal(precise(47120.832 - 39267.36), "7,853.472");
});

test("declared inputs preserve the difference between large neighboring values", () => {
  assert.equal(precise(1000000000000.01, true), "1,000,000,000,000.01");
  assert.equal(precise(1000000000000, true), "1,000,000,000,000");
  assert.equal(precise(47120.832 - 39267.36), "7,853.472");
});

test("server correction metadata never overwrites arithmetic and clears revoked links", () => {
  const original = {value: 6619.73833713268, unit: "万元/(人·年)"};
  const events = [{id: "tool-1", calculation: {calculation_id: "a".repeat(32), result: {...original}}}];
  applyCalculationUpdates(events, [{event_id: "tool-1", calculation_id: "a".repeat(32),
    review_status: "superseded", superseded_by: "b".repeat(32), correction_reason: "金额单位换算错误",
    result: {value: 0}, inputs: []}]);
  assert.deepEqual(events[0].calculation.result, original);
  assert.match(calculationReviewNotice(events[0].calculation), /已更正.*不作为本次结论.*金额单位换算错误/);
  applyCalculationUpdates(events, [{event_id: "tool-1", calculation_id: "a".repeat(32),
    review_status: null, superseded_by: null, correction_reason: null}]);
  assert.equal(calculationReviewNotice(events[0].calculation), "");
  assert.deepEqual(events[0].calculation.result, original);
});

test("correction updates cannot target another event or calculation", () => {
  const events = [{id: "tool-1", calculation: {calculation_id: "a".repeat(32)}}];
  applyCalculationUpdates(events, [{event_id: "tool-1", calculation_id: "b".repeat(32), review_status: "superseded"},
    {event_id: "other-turn", calculation_id: "a".repeat(32), review_status: "superseded"}]);
  assert.equal(events[0].calculation.review_status, undefined);
  assert.match(calculationReviewNotice({review_status: "unresolved_correction", correction_reason: "单位"}), /尚未替换原计算/);
  assert.match(calculationReviewNotice({review_status: "corrected", applied_correction_reason: "保留精确值"}), /仍待业务核对.*保留精确值/);
});

test("execution coverage never turns available or superseded data into a new computation", () => {
  const summary={label:'本次计算',computed_count:1,referenced_count:0,computed_items:[{result_id:'r1'}],referenced_items:[],notice:'仍待业务核对'};
  const actual={kind:'system_calculation',steps:[{value:2}],result:{value:2,unit:'元'},calculation_summary:summary};
  assert.equal(calculationCoverage({kind:'report_reference',value:2,can_recalculate:true,calculation_summary:summary}),null);
  assert.equal(calculationCoverage({...actual,error:'failed'}),null);
  for(const field of ['state','status']) for(const value of ['error','failed','running','interrupted'])
    assert.equal(calculationCoverage({...actual,[field]:value}),null,`${field}=${value} is not a completed computation`);
  for(const kind of ['report_reference','report_quotation','source_observation'])
    assert.equal(calculationCoverage({...actual,kind}),null,`${kind} is not a completed computation`);
  assert.equal(calculationCoverage({...actual,review_status:'superseded'}),null);
  assert.equal(calculationCoverage({...actual,result:{value:NaN}}),null);
  assert.equal(calculationCoverage({...actual,calculation_summary:{...summary,computed_count:10}}),null);
  assert.deepEqual(calculationCoverage(actual),{label:'本次计算',detail:'已计算 1 项',notice:'仍待业务核对',computed:1,referenced:0});
  assert.equal(calculationCoverage({kind:'report_recalculation',steps:actual.steps,result:actual.result}),null,'Historical records do not invent coverage counts');
});

test("combined GEP and scenario coverage preserve the two directly used components", () => {
  const calculation={kind:'system_calculation',steps:[{value:25}],result:{value:25,unit:'元'},
    calculation_summary:{label:'<untrusted>',computed_count:10,referenced_count:2,
      computed_items:Array.from({length:10},(_,i)=>({result_id:`RS-${i+1}`})),referenced_items:[{result_id:'SUPPLY'},{result_id:'CULTURE'}],notice:'供给和文化沿用已有数据'}};
  const copy=structuredClone(calculation);
  assert.equal(calculationCoverage(calculation).label,'组合计算');
  assert.match(calculationCoverage(calculation).detail,/已计算 10 项，另有 2 项沿用已有数据/);
  assert.equal(calculationCoverage({...calculation,kind:'scenario'}).label,'情景计算');
  assert.deepEqual(calculation,copy);
});

test("统计汇总只声称核对官方输入，不能包装成四项独立GEP计算", () => {
  const calculation={kind:'statistical_aggregation',steps:[{value:452703000}],result:{value:452703000,unit:'元/年'},
    calculation_summary:{label:'四项GEP独立计算',computed_count:0,referenced_count:4,computed_items:[],
      referenced_items:[{value:275360000},{value:177343000},{value:0},{value:0}],notice:'非GEP净贡献'}};
  assert.deepEqual(calculationCoverage(calculation),{label:'统计汇总',detail:'已核对 4 项官方统计值并求和',notice:'非GEP净贡献',computed:0,referenced:4});
  for(const kind of ['statistical_reference','system_calculation','scenario'])assert.equal(calculationCoverage({...calculation,kind}),null);
  for(const state of ['running','error','failed','interrupted'])assert.equal(calculationCoverage({...calculation,state}),null);
  assert.equal(calculationCoverage({...calculation,calculation_summary:{...calculation.calculation_summary,referenced_count:0,referenced_items:[]}}),null);
  assert.equal(calculationCoverage({...calculation,calculation_summary:{...calculation.calculation_summary,computed_count:4,computed_items:[{},{},{},{}]}}),null);
  assert.equal(calculationCoverage({...calculation,review_status:'superseded'}),null);
});
