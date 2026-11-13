import assert from "node:assert/strict";
import test from "node:test";
import { calculationLabels, displayLabel, displayUnit, legacyCalculation, precise, readableExpression } from "../gep_web/static/calculation.mjs";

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
