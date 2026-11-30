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

// The server validates correction links within this turn. Updates carry review
// metadata only; the original inputs, arithmetic and amounts remain untouched.
export function applyCalculationUpdates(events, updates) {
  if (!Array.isArray(updates)) return;
  const fields = ["review_status", "superseded_by", "correction_reason", "applied_correction_reason",
    "correction_notice", "notice", "supersedes_calculation_id"];
  for (const update of updates) {
    const event = events.find(e => e.id === update.event_id);
    const calculation = event?.calculation;
    if (!calculation || !update.calculation_id || calculation.calculation_id !== update.calculation_id) continue;
    for (const field of fields) {
      if (update[field] === null) delete calculation[field];
      else if (typeof update[field] === "string") calculation[field] = update[field];
    }
  }
}

export function calculationReviewNotice(calculation) {
  const status = calculation.review_status;
  const reason = status === "superseded" ? calculation.correction_reason
    : calculation.applied_correction_reason || calculation.correction_reason;
  const text = status === "superseded" ? "已更正：原过程仅供核查，不作为本次结论。"
    : status === "corrected" ? "这是对前次计算的更正，仍待业务核对。"
    : status === "unresolved_correction" ? "更正关联未确认：尚未替换原计算，请核对。" : "";
  return text ? text + (reason ? ` 更正原因：${reason}` : "") : "";
}

// Coverage is attached only to an executed calculation, never inferred from a
// catalogue's ability to calculate. Old records simply keep their old detail.
export function calculationCoverage(calculation) {
  const summary = calculation?.calculation_summary;
  const unfinished = ["error", "failed", "running", "interrupted"];
  if (!summary || calculation.error || calculation.review_status === "superseded"
      || ["report_reference", "report_quotation", "source_observation", "statistical_reference"].includes(calculation.kind)
      || unfinished.includes(calculation.state) || unfinished.includes(calculation.status)
      || !Array.isArray(calculation.steps) || !calculation.steps.length
      || typeof calculation.result?.value !== "number" || !Number.isFinite(calculation.result.value)) return null;
  const computed = summary.computed_count, referenced = summary.referenced_count;
  const statistics=calculation.kind === "statistical_aggregation";
  if (!Number.isInteger(computed) || computed < 0 || !Number.isInteger(referenced) || referenced < 0
      || (statistics ? computed!==0 || referenced<1 : computed<1)
      || !Array.isArray(summary.computed_items) || summary.computed_items.length !== computed
      || !Array.isArray(summary.referenced_items) || summary.referenced_items.length !== referenced) return null;
  if(statistics)return {label:"统计汇总",detail:`已核对 ${referenced} 项官方统计值并求和`,
    notice:typeof summary.notice === "string" ? summary.notice : "",computed,referenced};
  const label = calculation.kind === "scenario" ? "情景计算" : referenced ? "组合计算" : "本次计算";
  return {label, detail: `已计算 ${computed} 项${referenced ? `，另有 ${referenced} 项沿用已有数据` : ""}`,
    notice: typeof summary.notice === "string" ? summary.notice : "", computed, referenced};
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
