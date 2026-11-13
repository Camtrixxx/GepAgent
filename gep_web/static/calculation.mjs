// Presentation only: names and units become readable; stored arithmetic is unchanged.
const legacyNames = {
  area: "面积", hectares: "换算面积", ecsr: "植被固碳速率", scsr: "土壤固碳速率",
  cco2: "二氧化碳价格", carbon_price: "二氧化碳价格",
  annual_carbon: "年固定碳量", annual_co2: "年吸收二氧化碳量",
  annual_value: "年度估算价值", annual_value_wan: "年度估算价值（万元）",
  value_per_hm2: "每公顷年度价值",
};
export function displayLabel(item, index, input = false) {
  const label = String(item.label || "").trim();
  if (/[\u3400-\u9fff]/.test(label)) return label;
  return legacyNames[String(item.name || "").toLowerCase()] || `${input ? "输入" : "步骤"}${index + 1}`;
}
export function displayUnit(unit) {
  return String(unit || "")
    .replace(/hm(?:²|\^?2)/g, "公顷").replace(/km(?:²|2)/g, "平方公里")
    .replace(/m²/g, "平方米").replace(/m³/g, "立方米").replace(/\bha\b/g, "公顷")
    .replace(/(?:t|吨)\s*CO(?:₂|2)/g, "吨二氧化碳").replace(/(?:t|吨)\s*C\b/g, "吨碳")
    .replace(/\bt\b/g, "吨").replace(/\bkg\b/g, "千克")
    .replace(/\ba\b/g, "年")
    .replace(/\/\(([^()]+)\)/g, (_, inside) => `/${inside.replace(/[·×]/g, "/")}`);
}
// Declared inputs must remain distinguishable even for large, close values.
// Computed outputs retain the compact display that suppresses float noise.
export const precise = (value, exact = false) => typeof value === "number" && Number.isFinite(value)
  ? (exact ? value : Number(value.toPrecision(14))).toLocaleString("zh-CN", { maximumSignificantDigits: exact ? 21 : 14 }) : "待补充";
const functions = { sqrt: "平方根", log: "对数", exp: "指数", abs: "绝对值", min: "最小值", max: "最大值", sum: "合计" };
export function readableExpression(value, labels = {}) {
  return String(value || "").replace(/\b[A-Za-z_]\w*/g, (token) => labels[token] || functions[token] || token)
    .replace(/\*\*/g, "^").replace(/\*/g, " × ").replace(/\//g, " ÷ ").replace(/\s+/g, " ").trim();
}
export function calculationLabels(calculation) {
  return Object.fromEntries([
    ...(calculation.inputs || []).map((item, i) => [item.name, displayLabel(item, i, true)]),
    ...(calculation.steps || []).map((item, i) => [item.name, displayLabel(item, i)]),
  ].filter(([key]) => key));
}

// Compatibility for the old public calculate log, never an expression evaluator.
// In particular, rounded old inputs cannot be used to reconstruct precise results.
export function legacyCalculation(detail, title) {
  const lines = String(detail || "").split("\n");
  const inputs = [], steps = [];
  const numeric = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)\s+(.+)$/i;
  let invalid = false;
  for (const line of lines.slice(1)) {
    if (!line.trim() || /^结果[：:]/.test(line.trim())) continue;
    const assignment = line.match(/^([A-Za-z][A-Za-z0-9_]*)\s*=\s*(.+)$/);
    if (!assignment) { invalid = true; break; }
    const [, name, rest] = assignment;
    const declared = rest.match(/^(.*?)；\s*(source|user|assumption)[：:](.*)$/);
    const equal = rest.lastIndexOf(" = ");
    const parsed = (declared ? declared[1] : equal >= 0 ? rest.slice(equal + 3) : "").match(numeric);
    if (!parsed || !Number.isFinite(Number(parsed[1]))) { invalid = true; break; }
    const item = { name, value: Number(parsed[1]), unit: parsed[2] };
    if (declared) inputs.push({ ...item, origin: declared[2], basis: declared[3] });
    else steps.push({ ...item, expression: rest.slice(0, equal), historical: true });
  }
  const parsed = !invalid && inputs.length > 0 && steps.length > 0;
  return { kind: "auxiliary", title: "计算记录", purpose: lines[0] || title,
    inputs: parsed ? inputs : [], steps: parsed ? steps : [],
    notice: parsed ? "历史记录可能已取整；这里保留当时记录的数值。" : "这条历史记录只有原始文本，可展开查阅。",
    raw_text: detail };
}
