// The outcome view keeps report quotations, reproducible calculations and
// private analyses distinct. All dynamic text is escaped before rendering.
import {calculationCoverage} from "./calculation.mjs";
export const escapeHTML = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const esc = escapeHTML;
const number = (value) => typeof value === "number" && Number.isFinite(value)
  ? value.toLocaleString("zh-CN", {maximumFractionDigits: Math.abs(value) < 1 ? 6 : 2}) : "—";

export function resultValue(record) {
  if (typeof record?.value !== "number" || !Number.isFinite(record.value))
    return record?.included_in ? "已包含在上级合计，未提供分项值" : "未提供数值";
  const unit = record.unit || "";
  if (/^元(?:\/年|\/a)?$/.test(unit)) {
    const suffix = unit.includes("/") ? "/年" : "";
    const scale = Math.abs(record.value) >= 1e8 ? 1e8 : Math.abs(record.value) >= 1e4 ? 1e4 : 1;
    const display = ["statistical_reference","statistical_aggregation"].includes(record.kind)
      ? (record.value / scale).toLocaleString("zh-CN", {maximumFractionDigits:5}) : number(record.value / scale);
    return `${display} ${scale === 1e8 ? "亿元" : scale === 1e4 ? "万元" : "元"}${suffix}`;
  }
  return `${number(record.value)} ${unit}`.trim();
}

export function allowedDownload(url) {
  return typeof url === "string" && /^\/api\/reports\/[A-Za-z0-9_-]+(?:\/[A-Za-z0-9_.-]+)?(?:\?format=(?:html|docx))?$/.test(url) ? url : null;
}

export function reportLinkHTML(report, error, analysisId) {
  const url = allowedDownload(report?.download_url);
  if (url) return `<div class="answer-result-links"><a class="report-download-link" href="${esc(url)}" download>下载${report.format === "docx" ? " Word" : "网页"}简报</a></div>`;
  if (!error && !report) return "";
  const message = typeof error === "string" ? error : "未能取得有效的简报下载地址。";
  return `<div class="report-generation-error" role="status"><p class="notice">简报尚未生成：${esc(message)}</p>${analysisId ? `<button class="secondary-button" data-outcome-action="export-saved-analysis" data-id="${esc(analysisId)}" data-format="${report?.format === "html" ? "html" : "docx"}">重新生成简报</button>` : '<p class="muted">可以再次提问“生成简报”重试。</p>'}</div>`;
}

export function verificationText(record) {
  if (["report_reference", "report_quotation"].includes(record?.kind)
      && (!record.verification?.label || record.verification.label === "报告引用 · 待业务核对"))
    return "已有成果 · 待业务核对";
  if (record?.verification?.label) return record.verification.label;
  const kind = record?.kind;
  return ({report_reference:"报告引用 · 待业务核对",report_quotation:"报告引用 · 待业务核对",statistical_reference:"官方行业产值参考 · 非GEP净贡献",statistical_aggregation:"统计汇总 · 非GEP净贡献",system_calculation:"系统复算 · 待业务核对",report_recalculation:"报告复算 · 待业务核对",scenario:"情景估算 · 不替代基准",remote_sensing:"遥感统计 · 请核对适用范围",chat:"问答分析记录"})[kind] || "待业务核对";
}

export function calculationSummaryHTML(calculation) {
  const summary=calculationCoverage(calculation);
  if(!summary)return "";
  return `<div class="calculation-coverage" role="note"><strong>${esc(summary.label)} · ${esc(summary.detail)}</strong>${summary.notice?`<p class="calculation-meta">${esc(summary.notice)}</p>`:""}</div>`;
}

export function sourceDetailsHTML(sources, title="数据来源与原文") {
  const refs=Array.isArray(sources)?sources:[];
  return `<details class="technical calculation-source-details"><summary>${esc(title)} · ${refs.length} 项</summary><div class="technical-content">${refs.length?refs.map(sourceHTML).join(""):'<p class="muted">尚未提供可定位的来源。</p>'}</div></details>`;
}

export function sourceHTML(source) {
  let url = null;
  try { const u = new URL(source.url); if (["http:","https:"].includes(u.protocol)) url = u.href; } catch { /* no external source */ }
  return `<article class="catalog-source"><strong>${esc(source.title || source.source_id || "来源资料")}</strong>
    <p class="muted">${esc(source.location || "")}</p>
    ${source.quote || source.excerpt ? `<blockquote>${esc(source.quote || source.excerpt)}</blockquote>` : '<p class="muted">此来源未提供原文摘录。</p>'}
    ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">打开原始网页 ↗</a>` : ""}
    ${source.sha256 ? `<details class="technical"><summary>来源版本指纹</summary><code>${esc(source.sha256)}</code></details>` : ""}</article>`;
}

const array = (v) => Array.isArray(v) ? v : [];
const codeOf = (r) => r.indicator_id || r.code || String(r.id || "").split(":").at(-1);
const rowsOf = (d) => array(d.results);
const textOf = (value) => typeof value === "string" ? value : value?.message || value?.notice || value?.description || value?.name || value?.label || "";
const listHTML = (items) => `<ul class="catalog-notes">${array(items).map(v=>`<li>${esc(textOf(v))}</li>`).join("")}</ul>`;
const dateText = (value) => { const d = new Date(typeof value === "number" ? value * 1000 : value); return Number.isNaN(d.getTime()) ? "" : d.toLocaleString("zh-CN"); };

// Supplemental statistics remain separate records. Never fill a report's empty
// value with a different year, region, or unlinked item (including a real zero).
export function supplementaryResults(record) {
  const seen=new Set();
  return array(record?.supplementary_results).filter(s=>s?.kind==="statistical_reference"
    && s.id && !seen.has(s.id) && s.supplements_result_id===record.id
    && s.region===record.region && s.year===record.year
    && typeof s.value==="number" && Number.isFinite(s.value) && (seen.add(s.id),true));
}
export function preferredDataset(datasets, previousId) {
  const items=array(datasets);
  return items.find(d=>d.id===previousId) || items.find(d=>!d.is_supplement && d.summary?.total_id)
    || items.find(d=>!d.is_supplement) || items[0];
}
export function resultExportIds(records) {
  return [...new Set(array(records).flatMap(r=>[r.id,...supplementaryResults(r).map(s=>s.id)]).filter(Boolean))];
}
export function supplementaryHTML(record) {
  const rows=supplementaryResults(record);
  if(!rows.length)return "";
  return `<section class="outcome-supplements"><h3>${esc(record.year)} 年行业产值参考</h3><p class="muted">官方统计产值，非GEP净贡献；与原报告口径不同，分别查看，不相加。</p>${rows.map(s=>`<button class="catalog-supplement-link" data-outcome-action="open-result" data-id="${esc(s.id)}"><span>${esc(s.metric_label || s.name)}</span><strong>${esc(resultValue(s))}</strong><small>${esc(s.region)} · ${esc(s.year)} 年 · ${esc(s.coverage?.scope || "行业统计范围")} · 查看数据与来源 →</small></button>`).join("")}</section>`;
}

export function savedReportsHTML(reports) {
  const available=array(reports).filter(report=>allowedDownload(report?.download_url));
  if(!available.length)return "";
  return `<section class="saved-reports outcome-section"><h3>已生成的简报</h3><p class="muted">保留生成时的结果与依据，可以直接下载。</p><ul>${available.map(report=>`<li><a class="report-download-link" href="${esc(allowedDownload(report.download_url))}" download>${esc(report.title || (report.format === "docx" ? "Word 简报" : "网页简报"))} ↓</a><span class="muted">${esc(dateText(report.created_at))}</span></li>`).join("")}</ul></section>`;
}

export function comparisonHTML(out) {
  const comparable=out.comparable === true;
  const delta=out.delta;
  const from=out.left?.year != null ? `${out.left.year} 年` : "基准记录";
  const to=out.right?.year != null ? `${out.right.year} 年` : "比较记录";
  return `<section class="outcome-comparison"><h3>${comparable?"两个时期的比较":"暂不能直接比较"}</h3>${out.message?`<p>${esc(out.message)}</p>`:""}${listHTML(out.reasons || out.limitations)}${comparable?`<p class="comparison-direction">比较方向：从 ${esc(from)}（基期）到 ${esc(to)}（比较期）。变化量为比较期减去基期，变化率以基期为分母。</p><p>${esc(out.left?.year)} 年：${esc(resultValue(out.left))}<br>${esc(out.right?.year)} 年：${esc(resultValue(out.right))}</p>${delta?`<p>变化量：${esc(resultValue({value:delta.absolute,unit:delta.unit}))}${delta.relative_percent != null ? `；变化率：${esc(number(delta.relative_percent))}%` : "；基期为零，不计算变化率"}</p>`:""}`:""}<p class="muted">${esc(out.notice || out.interpretation || "数值变化不直接代表生态改善，请同时考虑价格和口径变化。")}</p></section>`;
}

export function createResultsUI({api, post, getContext, toast, prompt, renderCalculation, renderRemote, renderMarkdown, onCount, onReportAvailable}) {
  const $ = (s) => document.querySelector(s);
  const state = {payload:null, dataset:null, tab:"region", load:0, detail:0, record:null, analysis:null};
  function setTab(tab) {
    state.tab = tab;
    $("#catalog-region").hidden = tab !== "region";
    $("#catalog-analysis").hidden = tab !== "analysis";
    document.querySelectorAll("[data-catalog-view]").forEach(b => {
      const active = b.dataset.catalogView === tab;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", String(active));
    });
  }
  async function load() {
    const version = ++state.load, context = getContext();
    $("#catalog-context").textContent = `${context.region} · ${context.year} 年`;
    $("#catalog-content").innerHTML = '<p class="muted">正在读取当前范围的成果…</p>';
    try {
      const data = await api(`/api/results?${new URLSearchParams(context)}`);
      if (version !== state.load) return;
      if (data.error) throw new Error(data.message || "读取成果失败");
      state.payload = data;
      const datasets = array(data.datasets);
      const selected = preferredDataset(datasets,state.dataset?.id);
      if (selected) {
        const full = array(selected.results).length ? selected : await api(`/api/datasets/${encodeURIComponent(selected.id)}`);
        if (version !== state.load) return;
        state.dataset = full;
      } else state.dataset = null;
      renderRegion();
      renderAnalyses();
      onCount?.(new Set(array(data.results).filter(r=>r.role === "indicator").map(r=>r.indicator_id || r.id)).size);
    } catch (e) {
      if (version !== state.load) return;
      state.payload = null; state.dataset = null;
      $("#catalog-content").innerHTML = `<div class="empty-state">${esc(e.message)}<br>请点击刷新重试。</div>`;
      $("#analysis-list").innerHTML = '<p class="muted">分析记录暂时未能读取。</p>';
      onCount?.(0);
    }
  }
  function renderRegion() {
    const d = state.dataset;
    if (!d) {
      $("#catalog-content").innerHTML = '<div class="catalog-empty"><h2>这个范围还没有年度成果。</h2><p>可以在对话中查找资料或开展估算。新分析会独立保存，不会用其他地区或年份的数据填充这里。</p><button class="secondary-button" data-outcome-action="ask-empty">让智能体查一查</button></div>';
      return;
    }
    const rows = rowsOf(d), total = rows.find(r=>codeOf(r)==="GEP");
    const categories = rows.filter(r=>["SUPPLY","REGULATION","CULTURE"].includes(codeOf(r)));
    const indicators = rows.filter(r=>!['GEP','SUPPLY','REGULATION','CULTURE'].includes(codeOf(r)));
    const datasets = array(state.payload?.datasets);
    $("#catalog-content").innerHTML = `
      ${datasets.length > 1 ? `<label class="catalog-dataset-picker">成果与参考资料<select id="catalog-dataset">${datasets.map(x=>`<option value="${esc(x.id)}" ${x.id===d.id?'selected':''}>${esc(x.title || x.id)}</option>`).join("")}</select></label>` : ""}
      <section class="catalog-summary" aria-label="年度成果概览">
        <div class="catalog-summary-top"><div><span class="eyebrow">${esc(total?.name || d.title)}</span>${total ? `<div class="catalog-total">${esc(resultValue(total))}</div>` : `<h2>${esc(d.title)}</h2>`}</div>
        <div class="catalog-export"><button class="secondary-button" data-outcome-action="export-dataset" data-format="docx">下载 Word 简报</button><button class="source-link" data-outcome-action="export-dataset" data-format="html">网页版</button></div></div>
        <p class="catalog-provenance">${esc(verificationText(total || d))} · ${esc(d.title || "")} · ${esc(String(d.version || "").replace(/\s*\/\s*SHA256.*$/i, ""))}</p>
        ${array(d.limitations).length ? `<p class="catalog-caution">${esc(textOf(d.limitations[0]))}</p>` : ""}
        ${categories.length ? `<div class="catalog-categories">${categories.map(r=>`<div class="catalog-category"><button class="catalog-category-main" data-outcome-action="open-result" data-id="${esc(r.id)}"><span>${esc(r.name)}${supplementaryResults(r).length?' · 原报告':''}</span><strong>${esc(resultValue(r))}</strong><small>查看依据 ↗</small></button>${supplementaryResults(r).map(s=>`<button class="catalog-supplement-link" data-outcome-action="open-result" data-id="${esc(s.id)}"><span>${esc(s.year)} 行业产值参考</span><strong>${esc(resultValue(s))}</strong><small>官方统计 · 非GEP净贡献 ↗</small></button>`).join("")}</div>`).join("")}</div>` : ""}
        ${total ? `<button class="source-link" data-outcome-action="open-result" data-id="${esc(total.id)}">查看总值的来源与包含范围 →</button>` : ""}
      </section>
      <div class="catalog-list-heading"><h2>指标明细</h2><label class="search-box"><span class="sr-only">搜索成果指标</span><input id="catalog-search" placeholder="查找指标" aria-label="查找成果指标"></label></div>
      <div id="catalog-indicators">${indicatorHTML(indicators)}</div>
      <details class="catalog-document technical"><summary>成果版本、数据范围与待核对事项</summary><div class="technical-content"><p>${esc(d.coverage?.scope || "")}</p>${listHTML(d.limitations)}${array(d.sources).map(sourceHTML).join("")}</div></details>
      <p class="results-footnote">这里展示已有资料中的成果。本次计算与情景单独保存在“分析记录”，同一指标的不同版本不重复相加；没有提供的数据不按零处理。</p>`;
  }
  function indicatorHTML(rows) {
    if (!rows.length) return '<p class="empty-state">没有匹配的指标。</p>';
    const groups = new Map();
    rows.forEach(r=>{const g=r.group || "观测指标";if(!groups.has(g))groups.set(g,[]);groups.get(g).push(r);});
    return [...groups].map(([group, items]) => `<section class="catalog-group"><h3>${esc(group)}</h3>${items.map(r=>{
      const supplements=supplementaryResults(r);
      const value=supplements.length?supplements.map(s=>`<span class="catalog-supplement-value"><small>${esc(s.year)} 行业产值参考</small><strong>${esc(resultValue(s))}</strong><small>非GEP净贡献 · 原报告${r.value==null?'未拆分':'另列'}</small></span>`).join(""):esc(resultValue(r));
      return `<button class="catalog-result-row" data-outcome-action="open-result" data-id="${esc(r.id)}"><span class="catalog-result-name"><strong>${esc(r.name)}</strong><small>${array(r.physical).map(p=>`${esc(p.name || "")} ${esc(resultValue(p))}`).join("；") || esc(r.coverage?.scope || "")}</small></span><span class="catalog-result-number ${r.value == null&&!supplements.length?'is-missing':''}">${value}</span><span class="catalog-row-arrow" aria-hidden="true">→</span></button>`;
    }).join("")}</section>`).join("");
  }
  function renderAnalyses() {
    const rows = array(state.payload?.analyses);
    $("#analysis-list").innerHTML = rows.length ? rows.map(a=>`<button class="analysis-card" data-outcome-action="open-analysis" data-id="${esc(a.id)}"><span class="analysis-card-top"><strong>${esc(a.title || a.question || "分析记录")}</strong><span aria-hidden="true">→</span></span><span>${esc([a.region, a.year ? `${a.year} 年` : "", dateText(a.created_at)].filter(Boolean).join(" · "))}</span><small>${esc(a.status === "interrupted" ? "已中止 · 已完成的步骤仍保留" : a.status === "error" ? "未完成 · 可查看已取得的资料" : verificationText(a))}</small></button>`).join("") : '<div class="catalog-empty"><h2>还没有分析记录。</h2><p>在对话中提问，或对报告结果执行复算后，可以在这里回看依据与计算过程。</p><button class="secondary-button" data-outcome-action="ask-empty">开始一次分析</button></div>';
  }
  function beginDetail(title) {
    const version = ++state.detail;
    $("#result-dialog-title").textContent = title;
    $("#result-dialog-body").innerHTML = '<p class="muted">正在读取结果与依据…</p>';
    if (!$("#result-dialog").open) $("#result-dialog").showModal();
    return version;
  }
  const isCurrent = version => version === state.detail && $("#result-dialog").open;
  async function openResult(id) {
    const version=beginDetail("结果与依据"); state.analysis=null;
    try {
      const r=await api(`/api/results/${encodeURIComponent(id)}`);
      if(!isCurrent(version))return;
      if(r.error)throw new Error(r.message || "未能读取成果");
      state.record=r; $("#result-dialog-title").textContent=r.name || "结果与依据";
      const canRecalculate=r.verification?.arithmetic === "available" || r.can_recalculate === true;
      const statistical=r.kind==="statistical_reference", supplements=supplementaryResults(r);
      const carbon=['RS-3','REGULATION','GEP'].includes(codeOf(r));
      $("#result-dialog-body").innerHTML=`<div id="outcome-action-result" role="status"></div>${supplementaryHTML(r)}<div class="outcome-detail-heading">${supplements.length?'<h3>原报告对照</h3>':""}<span class="status-pill">${esc(verificationText(r))}</span>${statistical?`<p class="muted">${esc(r.metric_label || "官方行业产值")}</p>`:""}<div class="catalog-total">${esc(resultValue(r))}</div><p class="muted">${esc(r.region)} · ${esc(r.year)} 年 · ${esc(r.coverage?.scope || "")}</p></div>
      ${statistical?`<p class="catalog-caution">这是行业产值统计参考，非GEP净贡献；与原报告口径不同，不替换原报告，也不与其相加。</p>${r.supplements_result_id?`<button class="source-link" data-outcome-action="open-result" data-id="${esc(r.supplements_result_id)}">查看原报告对照 →</button>`:""}`:""}
      ${r.display_value != null ? `<p class="muted">来源原值：${esc(r.display_value)} ${esc(r.display_unit || r.unit)}</p>` : ""}
      ${array(r.physical).length?`<div class="outcome-physical">${array(r.physical).map(p=>`<p>${esc(p.name || "实物量")}：${esc(resultValue(p))}</p>`).join("")}</div>`:""}
      <div class="outcome-actions"><button class="secondary-button" data-outcome-action="ask-result">继续追问</button><button class="secondary-button" data-outcome-action="export-result" data-format="docx">${supplements.length?'下载结果与参考':statistical?'下载统计参考':'下载已有成果'}</button><button class="source-link" data-outcome-action="compare-previous">与上一年比较</button></div>
      <section class="outcome-section"><h3>计算方法与操作</h3><p>${esc(typeof r.method === "string" ? r.method : r.method?.name || "请以所选数据版本的方法为准")}</p>
      ${canRecalculate?`<p class="muted">${statistical ? "将4项官方行业产值相加，核对统计合计；不等于独立核算4项GEP。" : codeOf(r)==="GEP" ? "实际计算10项调节服务，再与已有的供给和文化服务值汇总。" : "使用已整理的参数，执行公式并展示每一步。"}新结果独立保存，上方已有成果保留作对照。</p><button class="secondary-button" data-outcome-action="recalculate">${statistical ? "核对统计合计" : codeOf(r)==="GEP" ? "计算可计算部分并汇总" : "计算这项价值"}</button>${carbon&&!statistical?'<details class="technical"><summary>改变碳价做情景分析</summary><form id="outcome-scenario-form" class="outcome-scenario"><label>碳价（元/吨二氧化碳）<input id="outcome-carbon-price" type="number" min="0" max="100000" step="any" required placeholder="例如 120"></label><button type="submit" class="secondary-button">计算情景</button></form><p class="muted">这是指定价格情景，不代表当前市场价格。</p></details>':''}`:`<p class="catalog-caution">${statistical?'本项为官方行业统计值，可查数值和来源；没有独立GEP核算输入。':'尚缺完整计算输入，目前可查已有成果及其依据。'}</p>`}</section>
      <section class="outcome-section">${sourceDetailsHTML(r.source_refs)}</section>
      <section class="outcome-section"><h3>适用范围与限制</h3>${listHTML(r.limitations)}<p class="muted">数值可引用或可复算，不等于已完成业务审定；生态服务价值不代表实际现金收入。</p></section>
      <details class="technical"><summary>成果版本</summary><div class="technical-content"><p>成果编号：${esc(r.id)}</p><p>数据版本：${esc(r.dataset_id || "")}</p></div></details>`;
    } catch(e) {if(isCurrent(version))$("#result-dialog-body").innerHTML=`<p class="notice">${esc(e.message)}</p>`;}
  }
  function calculationHTML(c) {
    const comparison=c.comparison;
    const resultLabel=c.kind==="statistical_aggregation"?"本次统计合计":calculationCoverage(c)?"本次结果":c.result?.label || "计算结果";
    const change=comparison?c.kind==="statistical_aggregation"?`<p class="catalog-caution">同表公布合计：${esc(resultValue({value:comparison.published_statistical_value,unit:comparison.unit,kind:c.kind}))}；求和差额：${esc(resultValue({value:comparison.absolute,unit:comparison.unit}))}。${esc(comparison.notice || "")}</p>`:`<p class="catalog-caution">同方法原参数复算：${esc(resultValue({value:comparison.baseline_recalculated_value,unit:comparison.unit}))}；变化量：${esc(resultValue({value:comparison.absolute,unit:comparison.unit}))}${comparison.relative_percent!=null?`（${esc(number(comparison.relative_percent))}%）`:""}。${esc(comparison.notice || "")}</p>`:"";
    const components=array(c.components).map(part=>`<details class="technical"><summary>${esc(part.title || part.name || "分项计算")} · ${esc(resultValue(part.result))}</summary><div class="technical-content">${renderCalculation?.(part) || ""}${listHTML(part.interpretations)}${listHTML(part.limitations)}</div></details>`).join("");
    const baseline=c.baseline;
    const reference=baseline?`<details class="technical calculation-baseline"><summary>与已有成果对照</summary><div class="technical-content"><p>原资料列示：${esc(resultValue(baseline))}。原值保留，未被本次计算替换。</p><p>${esc(verificationText(baseline))}</p></div></details>`:"";
    return `<section class="outcome-calculation"><h3>${c.review_status === "superseded" ? "已更正 · " : ""}${esc(c.title || c.purpose || "计算记录")}</h3><p class="muted">${esc(c.scope || "")}</p>${c.result && c.review_status !== "superseded"?`<p class="outcome-calculated-value">${esc(resultLabel)}：${esc(resultValue({...c.result,kind:c.kind}))}</p>`:""}${calculationSummaryHTML(c)}${change}${renderCalculation?.(c) || ""}${components}${listHTML(c.interpretations)}${listHTML(c.limitations)}${reference}${sourceDetailsHTML(c.source_refs)}</section>`;
  }
  async function openAnalysis(id) {
    const version=beginDetail("分析记录"); state.record=null;
    try {
      const a=await api(`/api/analyses/${encodeURIComponent(id)}`);
      if(!isCurrent(version))return;
      if(a.error)throw new Error(a.message || "无法读取分析");
      state.analysis=a; $("#result-dialog-title").textContent=a.title || "分析记录";
      const events=array(a.events), calculations=array(a.calculations);
      const fromEvents=calculations.length?[]:events.filter(e=>e.state==="done" && e.calculation).map(e=>e.recalculation || e.calculation);
      const remote=events.filter(e=>e.state==="done" && e.remote_sensing).map(e=>renderRemote?.(e.remote_sensing) || "").join("");
      const related=[...new Set(array(a.related_analysis_ids).filter(id=>typeof id === "string" && id !== a.id))];
      $("#result-dialog-body").innerHTML=`<p class="catalog-provenance">${esc([a.region,a.year?`${a.year} 年`:"",dateText(a.created_at)].filter(Boolean).join(" · "))}</p><p class="catalog-caution">${esc(a.status === "interrupted" ? "这次分析已中止；下面保留已完成的步骤。" : a.status === "error" ? "这次分析未完成，请核对资料缺口。" : "分析记录独立留存，不自动覆盖区域成果。")}</p><div class="outcome-actions"><button class="secondary-button" data-outcome-action="export-analysis" data-format="docx">下载 Word 简报</button><button class="source-link" data-outcome-action="export-analysis" data-format="html">网页版</button><a class="source-link" href="/api/analyses/${encodeURIComponent(a.id)}/trace" download>下载核查记录</a></div><div id="outcome-action-result" role="status"></div>${a.question?`<p class="analysis-question">${esc(a.question)}</p>`:""}${a.answer?`<div class="answer">${renderMarkdown?.(a.answer) || esc(a.answer)}</div>`:""}${[...calculations,...fromEvents].map(calculationHTML).join("")}${a.calculation?calculationHTML(a.calculation):""}${a.result && a.steps?calculationHTML(a):""}${a.comparison?comparisonHTML(a.comparison):events.filter(e=>e.comparison).map(e=>comparisonHTML(e.comparison)).join("")}${remote}${listHTML(a.limitations)}${array(a.source_refs).map(sourceHTML).join("")}<details class="technical"><summary>查看调用记录 · ${events.length} 项</summary><div class="technical-content">${events.map(e=>`<div class="analysis-event"><strong>${esc(e.label || e.name || e.type || "处理资料")}</strong><span>${esc(e.state || e.phase || "")}${Number.isFinite(e.duration_seconds)?` · ${number(e.duration_seconds)} 秒`:""}</span><p>${esc(e.detail || "")}</p></div>`).join("") || '<p class="muted">详细工具输入与输出保存在上方可下载的核查记录中。</p>'}</div></details>`;
      $("#outcome-action-result").insertAdjacentHTML("afterend",savedReportsHTML(a.reports));
      if(related.length) $("#result-dialog-body").insertAdjacentHTML("beforeend",`<section class="outcome-section"><h3>关联前序分析</h3><p class="muted">本次追问可能沿用了这些分析的输入与依据；导出的简报会保留关联记录。</p><div class="outcome-actions">${related.map((id,i)=>`<button class="secondary-button" data-outcome-action="open-analysis" data-id="${esc(id)}">查看前序分析 ${i+1}</button>`).join("")}</div></section>`);
    } catch(e) {if(isCurrent(version))$("#result-dialog-body").innerHTML=`<p class="notice">${esc(e.message)}</p>`;}
  }
  async function recalculate(overrides, button) {
    const r=state.record;if(!r)return;
    const version=state.detail; button.disabled=true;
    $("#outcome-action-result").textContent="正在按所选版本计算…";
    try {
      const out=await post(`/api/results/${encodeURIComponent(r.id)}/recalculate`,{overrides});
      if(out.error)throw new Error(out.message || "计算未完成");
      if(!isCurrent(version))return;
      const id=out.analysis_id || out.analysis?.id;
      $("#outcome-action-result").innerHTML=`${calculationHTML(out)}${id?`<div class="outcome-actions"><button class="secondary-button" data-outcome-action="export-saved-analysis" data-id="${esc(id)}" data-format="docx">${out.kind==="statistical_aggregation"?'下载本次统计简报':'下载本次计算简报'}</button><button class="source-link" data-outcome-action="open-analysis" data-id="${esc(id)}">打开已保存分析</button></div>`:""}`;
      $("#outcome-action-result").scrollIntoView({block:"start",behavior:"instant"});
      await load();
    } catch(e) {if(isCurrent(version))$("#outcome-action-result").textContent=e.message;}
    finally {button.disabled=false;}
  }
  async function comparePrevious(button) {
    const r=state.record;if(!r)return;
    const version=state.detail;button.disabled=true;
    $("#outcome-action-result").textContent="正在查找上一年度的同一指标…";
    try {
      const previous=await api(`/api/results?${new URLSearchParams({region:r.region,year:r.year-1})}`);
      const choices=array(previous.results).filter(p=>codeOf(p)===codeOf(r));
      if(!isCurrent(version))return;
      if(choices.length!==1) {$("#outcome-action-result").textContent=choices.length?"上一年有多个数据版本，请在对话中指定采用哪份成果后比较。":"没有找到上一年度的同一指标，暂时不能判断同比变化。可以请智能体查找历史资料；当前结果不会冒充历史数据。";return;}
      const out=await post("/api/compare",{left_id:choices[0].id,right_id:r.id});
      if(!isCurrent(version))return;
      if(out.error)throw new Error(out.message || "比较未完成");
      $("#outcome-action-result").innerHTML=comparisonHTML(out)+(out.analysis_id?`<button class="secondary-button" data-outcome-action="open-analysis" data-id="${esc(out.analysis_id)}">打开已保存对比</button>`:"");
      await load();
    } catch(e) {if(isCurrent(version))$("#outcome-action-result").textContent=e.message;}
    finally{button.disabled=false;}
  }
  async function exportReport({resultIds=[],analysisIds=[],title,format="docx"}, button) {
    button.disabled=true;const previous=button.textContent;button.textContent="正在生成…";
    try {
      const out=await post("/api/reports",{result_ids:resultIds,analysis_ids:analysisIds,title,format});
      if(out.error)throw new Error(out.message || "简报生成失败");
      const url=allowedDownload(out.download_url);
      if(!url)throw new Error("没有取得有效的下载地址，请重试。");
      const a=document.createElement("a");a.href=url;a.download="";a.textContent="下载已生成的简报";a.className="report-download-link";
      const target=button.closest(".report-generation-error") || ($("#result-dialog").open?$("#outcome-action-result"):$("#catalog-content"));
      target?.append(a);a.click();toast("简报已生成，包含本次选定版本的结果、来源与限制。");
      return out;
    } catch(e){toast(e.message);}
    finally{button.disabled=false;button.textContent=previous;}
  }
  document.addEventListener("click",async e=>{
    const b=e.target.closest("button");if(!b || b.disabled)return;
    if(b.dataset.catalogView){setTab(b.dataset.catalogView);return;}
    if(b.id==="catalog-refresh"){b.disabled=true;try{await load();}finally{b.disabled=false;}return;}
    const action=b.dataset.outcomeAction;if(!action)return;
    try {
      if(action==="open-result")return await openResult(b.dataset.id);
      if(action==="open-analysis")return await openAnalysis(b.dataset.id);
      if(action==="ask-empty"){const c=getContext();return prompt(`帮我查找${c.region}${c.year}年的生态价值资料，先说明已有成果，再计算资料支持的结果。`);}
      if(action==="ask-result"){const r=state.record;$("#result-dialog").close();return prompt(`请分析${r.region}${r.year}年${r.name}（结果编号 ${r.id}）。有完整参数时请实际计算，先给结果与关键步骤，再说明依据和必要的使用范围；无法计算的部分请明确说明。`);}
      if(action==="recalculate")return await recalculate({},b);
      if(action==="compare-previous")return await comparePrevious(b);
      if(action==="export-dataset")return await exportReport({resultIds:resultExportIds(rowsOf(state.dataset)),title:`${state.dataset.title} · 成果简报`,format:b.dataset.format},b);
      if(action==="export-result")return await exportReport({resultIds:resultExportIds([state.record]),title:`${state.record.name} · ${state.record.kind==="statistical_reference"?'统计参考':'成果简报'}`,format:b.dataset.format},b);
      if(action==="export-analysis")return await exportReport({analysisIds:[state.analysis.id],title:state.analysis.title || "生态价值分析简报",format:b.dataset.format},b);
      if(action==="export-saved-analysis"){
        const report=await exportReport({analysisIds:[b.dataset.id],title:"生态价值分析简报",format:b.dataset.format},b);
        if(report)onReportAvailable?.(b.dataset.id,report);
        return;
      }
    } catch(error){toast(error.message);}
  });
  document.addEventListener("submit",e=>{
    if(e.target.id!=="outcome-scenario-form")return;
    e.preventDefault();if(!e.target.reportValidity())return;
    const input=$("#outcome-carbon-price"),price=Number(input.value);
    if(!input.value.trim() || !Number.isFinite(price) || price<0)return toast("请填写有效的非负碳价。");
    recalculate({carbon_price:price},e.target.querySelector('button[type="submit"]'));
  });
  document.addEventListener("input",e=>{
    if(e.target.id!=="catalog-search")return;
    const q=e.target.value.trim();
    $("#catalog-indicators").innerHTML=indicatorHTML(rowsOf(state.dataset).filter(r=>!['GEP','SUPPLY','REGULATION','CULTURE'].includes(codeOf(r)) && `${r.name} ${r.group || ""}`.includes(q)));
  });
  document.addEventListener("change",async e=>{
    if(e.target.id!=="catalog-dataset")return;
    const version=++state.load;
    try{const d=await api(`/api/datasets/${encodeURIComponent(e.target.value)}`);if(version!==state.load)return;state.dataset=d;renderRegion();}catch(error){toast(error.message);}
  });
  $("#result-dialog").addEventListener("close",()=>{++state.detail;state.record=null;state.analysis=null;});
  return {load,openResult,openAnalysis,setTab};
}
