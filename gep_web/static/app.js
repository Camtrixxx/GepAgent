import { readEvents } from "./stream.mjs";
import { applyCalculationUpdates, calculationLabels, calculationReviewNotice, displayLabel, displayUnit, legacyCalculation, precise, readableExpression } from "./calculation.mjs";
import { createResultsUI, calculationSummaryHTML, comparisonHTML, reportLinkHTML, resultValue } from "./results.mjs";

const $ = (s, root = document) => root.querySelector(s);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const paths = {
  leaf: '<path d="M5 19C1 8 11 4 20 4c0 10-4 17-13 15M6 20l9-10"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  chat: '<path d="M20 11a8 8 0 0 1-8 8H5l-3 2 1-6a8 8 0 1 1 17-4Z"/><path d="M7 10h9M7 14h5"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  trace:
    '<circle cx="6" cy="5" r="2"/><circle cx="18" cy="12" r="2"/><circle cx="6" cy="19" r="2"/><path d="M6 7v10M8 5h5a5 5 0 0 1 5 5M8 19h5a5 5 0 0 0 5-5"/>',
  user: '<circle cx="12" cy="8" r="3.5"/><path d="M5 21v-2a7 7 0 0 1 14 0v2"/>',
  settings:
    '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="2" fill="currentColor"/><circle cx="16" cy="17" r="2" fill="currentColor"/>',
  pin: '<path d="M18 9c0 5-6 11-6 11S6 14 6 9a6 6 0 0 1 12 0Z"/><circle cx="12" cy="9" r="2"/>',
  chevron: '<path d="m8 10 4 4 4-4"/>',
  "arrow-right": '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  "arrow-up": '<path d="M12 20V4m-6 6 6-6 6 6"/>',
  close: '<path d="m6 6 12 12M6 18 18 6"/>',
  book: '<path d="M12 5v16M12 5C8 2 3 3 3 3v16s5-1 9 2c4-3 9-2 9-2V3s-5-1-9 2Z"/>',
  globe:
    '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  refresh:
    '<path d="M20 9a8 8 0 0 0-14-4L3 8m0-5v5h5M4 15a8 8 0 0 0 14 4l3-3m0 5v-5h-5"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  external:
    '<path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
  upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>',
};
const icon = (name) =>
  `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${paths[name] || paths.trace}</svg>`;
function hydrate(root = document) {
  root.querySelectorAll("[data-icon]").forEach((el) => {
    el.innerHTML = icon(el.dataset.icon);
  });
}
hydrate();

const storage = {
  get(key, fallback) {
    try {
      return JSON.parse(localStorage.getItem(key)) ?? fallback;
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* private/full storage: the current session still works */
    }
  },
};
const saved = storage.get("gep-context-v2", { region: "海淀", year: 2025 });
const savedChats = storage.get("gep-chats-v2", []);
const st = {
  region: saved.region || "海淀",
  year: +saved.year || 2025,
  chats: Array.isArray(savedChats) ? savedChats : [],
  chat: null,
  view: "chat",
  busy: false,
  controller: null,
  overview: null,
  filter: "all",
  search: "",
  detail: null,
  code: null,
  method: null,
  tab: "calc",
  trial: null,
  subjectVersion: 0,
  overviewVersion: 0,
  sourceVersion: 0,
  editVersion: 0,
  editSnapshot: null,
  editParam: null,
  role: "visitor",
};
let resultsUI;
let toastTimer;
function toast(message) {
  $("#toast").textContent = message;
  $("#toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    $("#toast").hidden = true;
  }, 5000);
}
async function api(path, options = {}) {
  const r = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok)
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : typeof data.message === "string" ? data.message : "暂时无法完成操作，请稍后重试。",
    );
  return data;
}
const post = (path, data, opts = {}) =>
  api(path, { method: "POST", body: JSON.stringify(data), ...opts });
const query = () =>
  new URLSearchParams({ region: st.region, year: st.year }).toString();
const number = (v) =>
  typeof v === "number" && Number.isFinite(v)
    ? v.toLocaleString("zh-CN", {
        maximumFractionDigits: Math.abs(v) < 1 ? 6 : 2,
      })
    : "—";
function money(v) {
  if (typeof v !== "number" || !Number.isFinite(v)) return "尚待补充资料";
  if (Math.abs(v) >= 1e8) return `${number(v / 1e8)} 亿元`;
  if (Math.abs(v) >= 1e4) return `${number(v / 1e4)} 万元`;
  return `${number(v)} 元`;
}
function safeURL(value) {
  try {
    const u = new URL(value);
    return ["https:", "http:"].includes(u.protocol) ? u.href : null;
  } catch {
    return null;
  }
}
function link(url, title) {
  const u = safeURL(url);
  return u
    ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(title || new URL(u).hostname)}${icon("external")}</a>`
    : esc(title || "");
}
const pname = (s) =>
  String(s || "").replace(/^第\s*[a-zA-Z]\s*(类|种|个)?/, "");
const isAccepted = (p) =>
  ["S2", "S5"].includes(p.state) && p.check_state === "V1";
const contextLabel = () => `${st.region} · ${st.year} 年`;
function syncContext() {
  $("#context-label").textContent = contextLabel();
  $("#region").value = st.region;
  $("#year").value = st.year;
  storage.set("gep-context-v2", { region: st.region, year: st.year });
}
function saveChats() {
  clearTimeout(chatSaveTimer);
  chatSaveTimer = null;
  storage.set("gep-chats-v2", st.chats.slice(0, 20));
}
let chatSaveTimer = null;
function scheduleChatSave() {
  if (!chatSaveTimer) chatSaveTimer = setTimeout(saveChats, 300);
}
// A refresh ends the browser's stream. Keep the received content and make that
// interruption explicit when the user returns to the saved conversation.
for (const chat of st.chats) {
  for (const turn of chat.turns || []) {
    if (!turn.inProgress) continue;
    turn.inProgress = false;
    turn.error = "上次回答因页面关闭或刷新而中断，已收到的内容已保留。可以继续提问。";
    for (const event of turn.events || [])
      if (event.state === "running") event.state = "interrupted";
  }
}
window.addEventListener("pagehide", saveChats);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) saveChats();
});
function newChat() {
  if (st.busy) return;
  st.chat = null;
  closeDetail();
  showView("chat");
  renderHistory();
  renderChat();
  $("#chat-input").focus();
}
function renderHistory() {
  $("#history").innerHTML = st.chats.length
    ? st.chats
        .map(
          (c) =>
            `<button data-chat="${esc(c.id)}" class="${st.chat?.id === c.id ? "active" : ""}" ${st.busy ? "disabled" : ""} title="${esc(c.title)}">${esc(c.title)}</button>`,
        )
        .join("")
    : '<div class="history-empty">从一个问题开始，<br>留下你的探索记录。</div>';
}
function showView(view) {
  st.view = view;
  $("#chat-view").hidden = view !== "chat";
  $("#results-view").hidden = view !== "results";
  $("#maintenance-view").hidden = view !== "maintenance";
  $("#data-view").hidden = view !== "data";
  $("#nav-chat").classList.toggle("active", view === "chat");
  $("#nav-results").classList.toggle("active", ["results", "data", "maintenance"].includes(view));
  $("#nav-data").classList.toggle("active", view === "data");
  $("#page-title").textContent = { chat: "问一问", results: "成果", data: "地图与数据", maintenance: "核算资料" }[view];
  closeSidebar();
  if (view === "results") resultsUI.load().catch((e) => toast(e.message));
  if (view === "maintenance") loadOverview().catch((e) => toast(e.message));
  if (view === "data") loadDataStatus().catch((e) => toast(e.message));
}
async function loadDataStatus() {
  const status = await api("/api/xuannv");
  const progress = status.download || status.verification;
  const states = { downloading: "数据下载中", checking: "正在校验", verified: "全部资产已校验", failed: "部分资产待重试" };
  const percent = progress?.total_bytes ? Math.min(100, progress.verified_bytes / progress.total_bytes * 100) : 0;
  $("#data-status").innerHTML = `<strong>${esc(states[progress?.state] || "等待准备数据")}</strong>
    ${progress ? `<p>${number(progress.verified_bytes / 1e9)} / ${number(progress.total_bytes / 1e9)} GB 已校验 · ${number(progress.checked_files)} / ${number(progress.total_files)} 个文件</p><progress value="${percent}" max="100" aria-label="已校验的数据比例"></progress>` : ""}
    <p>影像时段：${esc(status.observation_period)} · 10米分辨率</p>
    <p>${esc(status.notice)}${status.reproduction ? ` 全区分类已重算，与发布结果相差 ${number(status.reproduction.published_class_mismatches)} 个像元。` : ""}</p>`;
}
function localRecordURL(value, file) {
  return typeof value === "string" && new RegExp(`^/api/xuannv/records/[a-f0-9]{24}/${file}$`).test(value) ? value : null;
}
function remoteSensingHTML(result) {
  const coordinate = (v) => typeof v === "number" && Number.isFinite(v) ? v.toFixed(5) : "—";
  const image = result.image || {};
  const map = localRecordURL(image.url, "map\\.png");
  const record = localRecordURL(result.record_url, "record\\.json");
  const coverage = result.coverage || {};
  return `<section class="remote-sensing-card" aria-label="遥感分析结果">
    <div class="remote-sensing-heading"><strong>${esc(coverage.scope || "玄女遥感分析")}</strong><span class="status-pill">辅助分析 · 未审核</span></div>
    ${map ? `<figure><a href="${esc(map)}" target="_blank" rel="noopener" aria-label="打开地图大图" title="点按查看大图"><img src="${esc(map)}" width="${Number(image.width) || 1024}" height="${Number(image.height) || 1024}" alt="${esc(image.alt || "地表分布图")}" loading="lazy"></a><figcaption class="map-legend">${(image.legend || []).map((item) => `<span>${/^#[0-9a-f]{6}$/i.test(item.color) ? `<i style="background:${item.color}"></i>` : ""}${esc(item.name)}</span>`).join("")}</figcaption></figure>` : ""}
    ${result.areas?.length ? `<div class="remote-area-list">${result.areas.map((a) => `<div><span>${esc(a.name)}</span><strong>${number(a.horizontal_area_hm2)} <small>公顷</small></strong>${a.pixel_count != null ? `<small>${number(a.pixel_count)} 个网格 × 100 平方米 ÷ 10,000</small>` : ""}</div>`).join("")}</div>` : ""}
    ${result.matches?.length ? `<details class="calculation-data"><summary>相似地块 · ${result.matches.length} 处</summary><ol>${result.matches.map((m) => `<li>${esc(m.published_class || "地块")} · ${coordinate(m.longitude)}, ${coordinate(m.latitude)} · 相似度 ${number(m.cosine_similarity)}</li>`).join("")}</ol></details>` : ""}
    ${result.pixel_examples?.length ? `<details class="calculation-data"><summary>看看单个网格怎么算</summary><p>${esc(result.pixel_examples_notice)}</p><ol>${result.pixel_examples.map((p, i) => `<li>示例 ${i+1}：面积 ${number(p.area_hm2)} 公顷，地形因子 ${number(p.terrain_factor)}，覆盖因子 ${number(p.cover_factor)}，保持土壤 ${number(p.soil_retention_t_per_year)} 吨/年。</li>`).join("")}</ol></details>` : ""}
    ${coverage.covered_horizontal_area_hm2 != null ? `<p class="calculation-meta">覆盖面积 ${number(coverage.covered_horizontal_area_hm2)} 公顷。${esc(coverage.notice || "")}</p>` : ""}
    <p class="calculation-notice">${esc(result.notice || "遥感辅助分析，尚未作为正式核算结果。")}</p>
    ${record ? `<a class="remote-record-link" href="${record}" target="_blank" rel="noopener">查看完整分析记录 ${icon("external")}</a>` : ""}</section>`;
}
async function previewData(button) {
  button.disabled = true;
  $("#data-preview").textContent = "正在读取实际栅格、统计面积并生成地图…";
  try {
    const result = await post("/api/xuannv/analyze", { region: "海淀", year: st.year, operation: "area" });
    if (result.error) throw new Error(result.message);
    $("#data-preview").innerHTML = remoteSensingHTML(result);
  } catch (error) {
    $("#data-preview").textContent = error.message;
  } finally { button.disabled = false; }
}
function closeSidebar() {
  $("#sidebar").classList.remove("open");
  $("#sidebar-shade").hidden = true;
}

// Only a small, escaped subset of Markdown is rendered; external links are HTTP(S) only.
function inline(text) {
  const links = [];
  let out = esc(text).replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    (_, label, raw) => {
      const u = raw
        .replaceAll("&amp;", "&")
        .replaceAll("&#39;", "'")
        .replaceAll("&quot;", '"');
      const address = safeURL(u);
      if (!address) return label;
      links.push(
        `<a href="${esc(address)}" target="_blank" rel="noopener noreferrer">${label}</a>`,
      );
      return `\u0000${links.length - 1}\u0000`;
    },
  );
  out = out
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
  return out.replace(/\u0000(\d+)\u0000/g, (_, n) => links[n]);
}
function markdown(text) {
  const lines = String(text || "").split("\n");
  let html = "",
    list = false,
    code = false,
    table = false;
  for (const line of lines) {
    if (line.startsWith("```")) {
      if (list) {
        html += "</ul>";
        list = false;
      }
      html += code ? "</code></pre>" : "<pre><code>";
      code = !code;
      continue;
    }
    if (code) {
      html += esc(line) + "\n";
      continue;
    }
    if (/^\s*\|/.test(line)) {
      if (list) {
        html += "</ul>";
        list = false;
      }
      if (/^\s*\|[\s:|\-]+\|\s*$/.test(line)) continue;
      if (!table) {
        html += "<table><tbody>";
        table = true;
      }
      html += `<tr>${line
        .trim()
        .replace(/^\||\|$/g, "")
        .split("|")
        .map((cell) => `<td>${inline(cell.trim())}</td>`)
        .join("")}</tr>`;
      continue;
    }
    if (table) {
      html += "</tbody></table>";
      table = false;
    }
    const item = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.+)$/);
    if (item) {
      if (!list) {
        html += "<ul>";
        list = true;
      }
      html += `<li>${inline(item[1])}</li>`;
      continue;
    }
    if (list) {
      html += "</ul>";
      list = false;
    }
    const heading = line.match(/^#{1,6}\s+(.+)$/);
    if (heading) html += `<h3>${inline(heading[1])}</h3>`;
    else if (line.trim()) html += `<p>${inline(line)}</p>`;
  }
  return (
    html +
    (list ? "</ul>" : "") +
    (table ? "</tbody></table>" : "") +
    (code ? "</code></pre>" : "")
  );
}
function activityHTML(turn) {
  const events = turn.events || [],
    running = st.busy && st.chat?.turns.at(-1) === turn;
  if (!events.length && !running) return "";
  return `<details class="activity" ${(turn.activityOpen ?? running) ? "open" : ""}><summary>${running ? '<span class="spinner"></span>' : icon("check")}<span>${running ? esc(turn.status || "正在处理问题…") : turn.error ? "处理过程 · 本次未完成" : `已完成 ${events.filter((e) => e.state === "done").length} 项操作`}</span>${icon("chevron")}</summary><div class="activity-list">${events.map((e) => {
    const seconds = Number.isFinite(e.duration_seconds) && e.duration_seconds >= 0 ? Math.ceil(e.duration_seconds) : null;
    const duration = seconds === null ? "" : e.duration_seconds < 1 ? "不到1秒" : seconds < 60 ? `${seconds}秒` : `${Math.floor(seconds / 60)}分${seconds % 60}秒`;
    const stateLabel = e.state === "error" ? (e.kind === "search" ? " · 未取得结果" : " · 未完成") : e.state === "interrupted" ? " · 已中止" : "";
    const note = e.note || (e.kind === "search" && e.state === "error" ? "这次检索没有返回可用结果，不代表资料不存在。" : "");
    return `<div class="activity-row ${e.state === "error" ? "error" : ""}">${e.state === "running" && running ? '<span class="spinner"></span>' : icon(e.state === "error" ? "close" : e.kind === "search" ? "search" : e.kind === "read" ? "book" : "check")}<div><strong>${esc(e.label)}${stateLabel}${duration ? `<span class="activity-duration">${duration}</span>` : ""}</strong><span class="activity-detail">${esc(e.kind === "calculate" ? e.detail?.split("\n")[0] : e.detail)}</span>${note ? `<span class="activity-note">${esc(note)}</span>` : ""}${e.links?.length ? `<div class="activity-links">${e.links.map((l) => link(l.url, l.title)).join("")}</div>` : ""}</div></div>`;
  }).join("")}</div></details>`;
}
// Keep arithmetic attached to the tool call that produced this answer. Trials
// are deliberately absent from the formal evidence database.
function calculationEvents(turn) {
  return (turn.events || []).filter((e) => e.state === "done").flatMap((e) => {
    if (e.calculation) {
      if (!e.calculation.steps?.length && e.calculation.trace_text)
        return [{ ...e, calculation: legacyCalculation(`${e.calculation.purpose || e.label}\n${e.calculation.trace_text}`, e.label) }];
      return [e];
    }
    // Older records are read without reevaluating their rounded numbers.
    if (e.kind === "calculate" && e.detail?.includes("\n")) {
      return [{ ...e, calculation: legacyCalculation(e.detail, e.label) }];
    }
    return [];
  });
}
function calculationStepsHTML(calculation) {
  const labels = calculationLabels(calculation);
  return (calculation.steps || []).map((step, i) => {
    const partial = step.partial;
    const value = step.value ?? partial?.value;
    const terms = (step.terms || []).filter((t) => t.value !== null);
    const title = calculation.kind === "auxiliary" ? displayLabel(step, i) : step.label || (
      step.unit?.includes("元") ? "换算价值" : "计算生态贡献");
    // For a partial sum, show only evaluated terms. The separate notice names
    // the included scope; missing ecosystem types never become numeric zeroes.
    const expression = partial?.substituted || (partial && terms.length
      ? terms.map((t) => `(${t.substituted})`).join(" + ") : step.substituted || step.expression);
    return `<li><div class="calculation-step-heading"><span>${i + 1}</span><strong>${esc(title)}</strong></div>
      ${expression ? `<div class="calculation-equation">${esc(readableExpression(expression, labels))}${value != null ? ` = <strong>${precise(value)}</strong> ${esc(displayUnit(step.unit))}` : ""}</div>` : ""}
      ${value == null ? '<p class="calculation-meta">这一步还需要补充资料。</p>' : ""}
      ${partial ? `<p class="calculation-meta">仅含${esc((partial.covers || []).join("、"))}</p>` : ""}
      ${step.ref ? `<p class="calculation-meta">公式依据：${esc(step.ref)}</p>` : ""}
      ${step.formula || step.expression ? `<details class="calculation-formula"><summary>原始公式</summary><code>${esc(step.id || step.name || "")} = ${esc(step.formula || step.expression)}</code></details>` : ""}</li>`;
  }).join("");
}
function calculationsHTML(turn) {
  const events = calculationEvents(turn);
  if (!events.length) return "";
  return `<div class="conversation-calculations">${events.map((event, i) => {
    const c = event.calculation;
    const superseded = c.review_status === "superseded";
    const reviewNotice = calculationReviewNotice(c);
    const estimate = ["auxiliary", "trial", "scenario"].includes(c.kind);
    const notice = [estimate ? "这是本次分析的计算记录，不会自动替换区域成果。" : "", c.notice].filter(Boolean).join(" ");
    const open = turn.calculationsOpen?.[event.id] ?? i === events.length - 1;
    const known = (c.inputs || []).filter((input) => input.value != null);
    const missing = (c.inputs || []).filter((input) => input.value == null);
    const inputHTML = (input) => `<div class="calculation-input"><div><strong>${esc(displayLabel(input, c.inputs.indexOf(input), true))}</strong><span>${precise(input.value, true)} ${esc(displayUnit(input.unit))}</span></div>
      ${input.basis ? `<p>${esc(input.basis)}</p>` : ""}</div>`;
    return `<details class="conversation-calculation" data-calculation="${esc(event.id)}" ${open ? "open" : ""}>
      <summary>${icon("trace")}<span>${superseded ? "已更正的计算过程" : "查看计算过程"}<span class="calculation-caption">${esc(c.title)}</span></span>
      ${!superseded && c.kind !== "auxiliary" && c.result?.value != null ? `<span class="calculation-total">${c.kind==="statistical_aggregation"?esc(resultValue({...c.result,kind:c.kind})):`${money(c.result.value)} / 年`}</span>` : ""}${icon("chevron")}</summary>
      <div class="calculation-body">
        ${reviewNotice ? `<p class="catalog-caution calculation-review" role="note">${esc(reviewNotice)}</p>` : ""}
        ${calculationSummaryHTML(c)}
        ${c.purpose ? `<p class="calculation-purpose">${esc(c.purpose)}</p>` : ""}
        ${c.scope || c.method ? `<p class="calculation-meta">${esc([c.scope, c.method].filter(Boolean).join(" · "))}</p>` : ""}
        ${notice ? `<p class="calculation-notice">${esc(notice)}</p>` : ""}
        ${c.steps?.length ? `<ol class="calculation-steps">${calculationStepsHTML(c)}</ol>` : ""}
        ${c.raw_text ? `<details class="calculation-raw calculation-data"><summary>原始详细记录</summary><pre class="calculation-text">${esc(c.raw_text)}</pre></details>` : ""}
        ${known.length ? `<details class="calculation-data"><summary>输入数据与依据 · ${known.length} 项</summary><div class="calculation-inputs">${known.map(inputHTML).join("")}</div></details>` : ""}
        ${missing.length ? `<details class="calculation-data"><summary>尚未计入的缺失数据 · ${missing.length} 项</summary><div class="calculation-inputs">${missing.map(inputHTML).join("")}</div></details>` : ""}
        ${event.links?.length ? `<div class="calculation-sources">${event.links.map((l) => link(l.url, l.title)).join("")}</div>` : ""}
      </div></details>`;
  }).join("")}</div>`;
}
function turnHTML(turn) {
  // Method/plan reads do not save evidence. Keep this answer's arithmetic in
  // its own cards instead of linking to a different, possibly empty method.
  const maps = (turn.events || []).filter((e) => e.state === "done" && e.remote_sensing).map((e) => remoteSensingHTML(e.remote_sensing)).join("");
  const referenced = new Map();
  (turn.events || []).filter(e => e.state === "done").forEach(e => {
    for (const r of e.query_result?.results || (e.query_result?.id ? [e.query_result] : []))
      if (r.id && r.value != null) referenced.set(r.id, r);
  });
  const resultLinks = [...referenced.values()].sort((a,b) => Number(b.indicator_id === "GEP") - Number(a.indicator_id === "GEP")).slice(0,3).map(r => `<button class="source-link" data-outcome-action="open-result" data-id="${esc(r.id)}">查看${esc(r.name || "成果")}与依据 →</button>`).join("");
  const comparisons = (turn.events || []).filter(e => e.state === "done" && e.comparison).map(e => comparisonHTML(e.comparison)).join("");
  return `<div class="user-message">${esc(turn.question)}</div><div class="assistant-mark">${icon("leaf")}GEP</div>${activityHTML(turn)}<div class="answer">${markdown(turn.answer)}</div>${maps}${calculationsHTML(turn)}${comparisons}${reportLinkHTML(turn.report,turn.report_error,turn.analysis_id)}${resultLinks ? `<div class="answer-result-links">${resultLinks}</div>` : ""}${turn.analysis_id ? `<div class="answer-result-links"><button class="secondary-button" data-outcome-action="open-analysis" data-id="${esc(turn.analysis_id)}">查看分析记录与下载简报 ${icon("arrow-right")}</button></div>` : ""}${turn.error ? `<div class="error-message">${esc(turn.error)}</div>` : ""}`;
}
function renderChat() {
  const turns = st.chat?.turns || [];
  $("#welcome").hidden = !!turns.length;
  $("#chat-view").classList.toggle("is-empty", !turns.length);
  $("#messages").innerHTML = turns
    .map(
      (turn, i) =>
        `<article class="turn" data-turn="${i}">${turnHTML(turn)}</article>`,
    )
    .join("");
}
function updateTurn(turn, index, answerOnly = false) {
  // Completion refreshes can finish after a user has opened another chat.
  if (st.chat?.turns[index] !== turn) return;
  const scroll = $("#conversation-scroll"),
    atBottom =
      scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 140;
  const node = $(`[data-turn="${index}"]`);
  if (node) {
    // Streaming words must not recreate maps, tables or a user's expanded
    // calculation inputs on every chunk. Tool/status changes still repaint
    // the complete turn so the visible activity remains accurate.
    if (answerOnly) node.querySelector(".answer").innerHTML = markdown(turn.answer);
    else node.innerHTML = turnHTML(turn);
  }
  if (atBottom) scroll.scrollTop = scroll.scrollHeight;
}
function setBusy(busy) {
  st.busy = busy;
  $("#send").hidden = busy;
  $("#stop").hidden = !busy;
  $("#new-chat").disabled = busy;
  $("#context").disabled = busy;
  $("#chat-input").readOnly = busy;
  renderHistory();
}
async function sendChat(text) {
  if (st.busy || !text.trim()) return;
  showView("chat");
  if (!st.chat) {
    st.chat = {
      id: `workbench-${globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`}`,
      title: text.slice(0, 42),
      region: st.region,
      year: st.year,
      turns: [],
    };
    st.chats.unshift(st.chat);
    st.chats = st.chats.slice(0, 20);
  }
  const turn = {
    question: text,
    answer: "",
    events: [],
    status: "正在处理你的问题…",
    inProgress: true,
  };
  st.chat.turns.push(turn);
  st.chat.turns = st.chat.turns.slice(-40);
  const index = st.chat.turns.length - 1;
  $("#chat-input").value = "";
  $("#chat-input").style.height = "";
  setBusy(true);
  renderChat();
  saveChats();
  $("#conversation-scroll").scrollTop = $("#conversation-scroll").scrollHeight;
  st.controller = new AbortController();
  let finished = false,
    lastPaint = 0,
    paintTimer = null;
  const paintAnswer = () => {
    paintTimer = null;
    updateTurn(turn, index, true);
    lastPaint = Date.now();
  };
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: st.controller.signal,
      body: JSON.stringify({
        message: text,
        session_id: st.chat.id,
        region: st.region,
        year: st.year,
      }),
    });
    if (!response.ok || !response.body)
      throw new Error("暂时无法连接智能体，请稍后重试。");
    for await (const event of readEvents(response.body)) {
      if (event.type === "delta") turn.answer += event.text;
      if (event.type === "status") turn.status = event.text;
      if (event.type === "activity") {
        const existing = turn.events.find((e) => e.id === event.id);
        if (existing) Object.assign(existing, event);
        else turn.events.push(event);
        applyCalculationUpdates(turn.events, event.calculation_updates);
        turn.status =
          event.state === "running" ? `${event.label}…` : "正在整理资料…";
      }
      if (event.type === "done") {
        finished = true;
        turn.inProgress = false;
        if (event.text) turn.answer = event.text;
        if (event.analysis_id) turn.analysis_id = event.analysis_id;
        if (event.report) turn.report = event.report;
        if (event.report_error) turn.report_error = event.report_error;
      }
      if (event.type === "error") {
        finished = true;
        turn.inProgress = false;
        turn.error = event.message;
        // A failed final model request can follow useful completed tools. The
        // server still saves that analysis, so keep its trace reachable here.
        if (event.analysis_id) turn.analysis_id = event.analysis_id;
      }
      if (event.type !== "heartbeat") scheduleChatSave();
      if (event.type === "delta") {
        const remaining = Math.max(0, 65 - (Date.now() - lastPaint));
        if (!remaining) {
          clearTimeout(paintTimer);
          paintAnswer();
        } else if (paintTimer === null) {
          // Paint even if the next network chunk takes seconds to arrive.
          paintTimer = setTimeout(paintAnswer, remaining);
        }
      } else if (event.type !== "heartbeat") {
        clearTimeout(paintTimer);
        paintTimer = null;
        updateTurn(turn, index);
        lastPaint = Date.now();
      }
      // A terminal event completes the answer even if the server or proxy
      // keeps its connection open. Do not restore a complete answer as stopped.
      if (finished) break;
    }
    if (!finished)
      throw new Error("连接已中断，已有内容已保留。你可以继续提问。");
    if (!turn.answer && !turn.error)
      turn.error = "这次没有得到回答，请换一个更具体的问题重试。";
  } catch (e) {
    turn.error =
      e.name === "AbortError"
        ? "已停止生成。已经完成的资料核对会保留。"
        : e.message;
  } finally {
    clearTimeout(paintTimer);
    turn.inProgress = false;
    for (const e of turn.events)
      if (e.state === "running") e.state = "interrupted";
    setBusy(false);
    st.controller = null;
    saveChats();
    updateTurn(turn, index);
    await loadOverview().catch(() => {});
    if (st.chat?.turns[index] === turn && st.code)
      await openSubject(st.code, st.method).catch((e) => toast(e.message));
    updateTurn(turn, index);
    health();
  }
}

async function loadOverview() {
  const version = ++st.overviewVersion;
  const overview = await api(`/api/overview?${query()}`);
  if (version !== st.overviewVersion) return;
  st.overview = overview;
  const rows = overview.subjects,
    ready = rows.filter((s) => s.headline?.kind === "computed").length;
  $("#results-summary").textContent =
    `${contextLabel()} · ${ready} 个项目已有完整结果，${rows.filter((s) => s.headline?.kind === "partial").length} 个项目已有部分数据。这里根据已通过程序检查的参数计算，不等于成果已获业务审定。报告引用与对话分析请在「成果」查看。`;
  renderResults();
}
function renderResults() {
  if (!st.overview) return;
  const rows = st.overview.subjects.filter(
    (s) => s.name.includes(st.search) && (st.filter === "all" || s.done > 0),
  );
  const groups = {};
  for (const row of rows) (groups[row.group] ||= []).push(row);
  $("#results-list").innerHTML =
    Object.entries(groups)
      .map(
        ([group, items]) =>
          `<section class="result-group"><h2>${esc({ 物质产品: "自然提供的产品", 调节服务: "自然的调节与保护", 文化服务: "自然带来的美好生活" }[group] || group)}</h2><div class="result-grid">${items
            .map((s) => {
              const kind = s.headline?.kind || "none";
              const label = !s.in_kb
                ? "暂未支持"
                : kind === "computed"
                  ? "已算出"
                  : kind === "partial"
                    ? "部分已知"
                    : "待补充";
              return `<button class="result-card" data-subject="${s.code}" ${s.in_kb ? "" : "disabled"}><div class="result-card-top"><strong>${esc(s.name)}</strong><span class="status-pill ${kind === "computed" ? "ready" : kind === "partial" ? "partial" : ""}">${label}</span></div><div class="result-card-value ${kind === "none" ? "pending" : ""}">${kind === "none" ? (s.in_kb ? "等待资料，让价值清晰" : "尚无可用的计算依据") : money(s.headline.value)}</div><div class="result-card-meta"><span>${kind === "partial" ? "已知部分，不是完整结果" : kind === "computed" ? "每年 · 查看计算过程" : s.in_kb ? `已准备 ${s.done} / ${s.n} 项数据` : ""}</span>${icon("arrow-right")}</div>${s.in_kb ? `<div class="progress-track"><i style="width:${Math.min(100, s.n ? (s.done / s.n) * 100 : 0)}%"></i></div>` : ""}</button>`;
            })
            .join("")}</div></section>`,
      )
      .join("") ||
    '<div class="empty-state">还没有匹配的项目。<br>换个关键词，或在对话中开始查找资料。</div>';
}
function closeDetail() {
  ++st.subjectVersion;
  st.code = null;
  st.detail = null;
  st.trial = null;
  $("#detail").hidden = true;
  $("#detail-shade").hidden = true;
  document.body.classList.remove("has-detail");
}
async function openSubject(code, method = null) {
  const version = ++st.subjectVersion;
  if (st.code !== code || (method && st.method !== method)) {
    st.trial = null;
    st.tab = "calc";
  }
  st.code = code;
  st.method = method;
  st.detail = null;
  $("#detail").hidden = false;
  $("#detail-shade").hidden = false;
  document.body.classList.add("has-detail");
  $("#detail-body").innerHTML =
    '<div class="empty-state"><span class="spinner"></span> 正在整理计算过程…</div>';
  const selected =
    method || st.overview?.subjects.find((s) => s.code === code)?.method;
  try {
    const data = await api(
      `/api/subject/${encodeURIComponent(code)}?${query()}${selected ? `&method=${encodeURIComponent(selected)}` : ""}`,
    );
    if (version !== st.subjectVersion) return;
    st.detail = data;
    st.method = data.compute.method;
    renderDetail();
  } catch (e) {
    if (version === st.subjectVersion)
      $("#detail-body").innerHTML =
        `<div class="empty-state">${esc(e.message)}</div>`;
  }
}
function traceHTML(steps) {
  return steps
    .map((step, i) => {
      const name =
        i === steps.length - 1
          ? "换算成生态价值"
          : steps.length > 2
            ? `计算${step.unit?.includes("元") ? "价值" : "生态贡献"}${steps.length > 3 ? ` · 第 ${i + 1} 步` : ""}`
            : "计算自然的生态贡献";
      return `<section class="trace-step"><span class="step-number">${i + 1}</span><div class="step-heading">${name}</div><p class="step-summary">${step.value !== null ? `${number(step.value)} ${esc(step.unit || "")}` : step.partial ? `已知部分：${number(step.partial.value)} ${esc(step.unit || "")}，仅含${esc(step.partial.covers.join("、"))}` : "还需要补充数据，才能完成这一步。"}</p><div class="step-inputs">${step.inputs
        .filter((p) => p.kind === "param")
        .slice(0, 4)
        .map(inputHTML)
        .join("")}</div>${
        step.inputs.filter((p) => p.kind === "param").length > 4
          ? `<details class="technical"><summary>查看其余 ${step.inputs.filter((p) => p.kind === "param").length - 4} 项数据</summary><div class="step-inputs technical-content">${step.inputs
              .filter((p) => p.kind === "param")
              .slice(4)
              .map(inputHTML)
              .join("")}</div></details>`
          : ""
      }<details class="technical"><summary>公式与详细代入</summary><div class="technical-content"><span>依据：公式 ${esc(step.ref)} · ${esc(step.id)}</span><div class="formula">${esc(step.formula)}</div><div class="formula">${esc(step.substituted)}</div>${(step.terms || []).map((t) => `<div class="term-row"><span>${esc(t.member)}</span><span>${t.value === null ? "待补充" : `${number(t.value)} ${esc(step.unit || "")}`}</span></div>`).join("")}</div></details></section>`;
    })
    .join("");
}
function inputHTML(p) {
  return `<button class="input-row ${p.missing ? "missing" : ""}" ${p.evidence_id ? `data-evidence="${p.evidence_id}"` : `data-data-tab="${esc(p.param_key)}"`}><span>${esc(pname(p.name))}<small>${p.missing ? "等待资料" : esc(p.source || "已核对的数据")}</small></span><span>${p.missing ? "待补充" : `${number(p.value)}<small>${esc(p.unit)}</small>`}</span></button>`;
}
function renderDetail() {
  if (!st.detail) return;
  const d = st.detail,
    c = d.compute,
    h = c.headline;
  $("#detail-body").innerHTML =
    `<h1 class="detail-title">${esc(d.subject.name)}</h1><div class="detail-subtitle">${esc(contextLabel())}</div><section class="result-hero"><span class="status-pill ${h.kind === "computed" ? "ready" : h.kind === "partial" ? "partial" : ""}">${h.kind === "computed" ? "已算出" : h.kind === "partial" ? "部分已知" : "还差一些资料"}</span><div class="value ${h.kind === "none" ? "pending" : ""}">${money(h.value)}</div><p>${h.kind === "computed" ? "每年的生态价值。下面可以查看计算步骤与数据来源。" : h.kind === "partial" ? `仅含${esc(h.covers?.join("、") || "已知项目")}，不计入完整结果。` : `已准备 ${c.done.split("/")[0]} 项数据。补齐资料后，这里会展示计算结果。`}</p>${h.kind !== "computed" ? `<button class="secondary-button" data-ask-subject>${icon("search")}帮我查找缺少的资料</button>` : ""}</section><div class="detail-tabs"><button data-tab="calc" class="${st.tab === "calc" ? "active" : ""}">怎么算的</button><button data-tab="data" class="${st.tab === "data" ? "active" : ""}">用到的数据</button><button data-tab="audit" class="${st.tab === "audit" ? "active" : ""}">修改记录</button></div><div id="detail-tab">${st.tab === "calc" ? `${st.trial ? `<div class="trial-result">假设试算：${money(st.trial.result.value)}${st.trial.result.kind === "partial" ? "（仅已知部分）" : ""}<br>假设值未经核对，不会保存或计入正式结果。<button class="source-link" id="clear-trial">退出试算</button></div>` : ""}${c.open_index.length ? '<p class="notice">还需要确认完整的项目明细，才能得出完整结果。</p>' : ""}${traceHTML(st.trial?.steps || c.steps)}<details class="technical"><summary>计算依据与方法</summary><div class="technical-content"><p>${esc(d.subject.definition)}</p><label for="method">选择计算方法</label><select id="method" class="method-select">${d.methods.map((m) => `<option value="${esc(m.id)}" ${m.id === st.method ? "selected" : ""}>${esc(m.name)}${m.default_here ? "（本地默认）" : ""}</option>`).join("")}</select><p>${esc(c.standard)}</p>${(d.subject.notes || []).map((n) => `<p class="about-note">${esc(n)}</p>`).join("")}</div></details>` : st.tab === "data" ? dataHTML(d.plan.params) : '<div class="muted">正在读取修改记录…</div>'}</div>`;
  if (st.tab === "audit") renderAudit().catch((e) => toast(e.message));
}
function dataHTML(params) {
  return (
    `<p class="muted">点击来源查看原文，改变数值可独立试算。${st.role === "maintainer" ? "维护模式下可以补充或更新共享资料。" : "共享资料由维护者更新。"}</p>` +
    params
      .map((p) => {
        const ev = p.evidence,
          accepted = isAccepted(p);
        return `<section class="data-item" data-key="${esc(p.param_key)}"><div class="data-item-head"><span>${esc(pname(p.name))}${p.member ? ` · ${esc(p.member)}` : ""}</span><span>${accepted ? `${number(ev?.value)} ${esc(p.unit)}` : "待补充"}</span></div><p>${esc(ev?.source || p.source_hint || "还没有可用的来源资料")}</p><div class="data-actions">${ev ? `<button data-evidence="${ev.id}">查看来源</button>` : ""}${st.role === "maintainer" ? `<button data-edit="${esc(p.param_key)}">${accepted ? "更新数据" : "补充资料"}</button>` : ""}<button data-ask="${esc(p.param_key)}">帮我查找</button></div><details class="technical"><summary>改变数值试算</summary><div class="trial-editor"><input type="number" step="any" aria-label="${esc(pname(p.name))}的假设值" placeholder="填写假设值（${esc(p.unit)}）"><button class="secondary-button" data-trial="${esc(p.param_key)}">试算</button></div></details></section>`;
      })
      .join("")
  );
}
async function renderAudit() {
  const version = st.subjectVersion,
    keys = new Set(st.detail.plan.params.map((p) => p.param_key));
  const rows = await api(`/api/audit?${query()}&limit=300`);
  if (version !== st.subjectVersion || st.tab !== "audit") return;
  const relevant = rows.filter(
    (r) =>
      keys.has(r.object) &&
      ["取数", "解锁", "缺失", "验证数据撤销"].includes(r.action),
  );
  $("#detail-tab").innerHTML = relevant.length
    ? relevant
        .map((r) => {
          const p = st.detail.plan.params.find((p) => p.param_key === r.object);
          const action =
            r.action === "取数"
              ? r.verdict === "V1"
                ? "提交并完成数据校验"
                : "提交资料，仍需补充"
              : r.action === "解锁"
                ? "申请更新原有数据"
                : r.action === "验证数据撤销"
                  ? "已撤销验证数据，恢复为待补充"
                  : "记录待补充资料";
          return `<div class="audit-item">${esc(pname(p?.name || r.object))}<div class="change">${action}${r.action === "解锁" && r.new ? ` · ${esc(r.new)}` : ""}</div><small>${esc(r.actor.replace(/^user:/, "").replace(/^agent$/, "智能体"))} · ${new Date(r.ts * 1000).toLocaleString("zh-CN")}</small></div>`;
        })
        .join("")
    : '<div class="empty-state">还没有修改记录。<br>补充或更新资料后，会在这里留下记录。</div>';
}
async function showEvidence(id) {
  const version = ++st.sourceVersion;
  $("#source-title").textContent = "数据来源";
  $("#source-body").innerHTML = '<p class="muted">正在读取原文…</p>';
  $("#source-dialog").showModal();
  let ev;
  try {
    ev = await api(`/api/evidence/${id}`);
  } catch (error) {
    if (version === st.sourceVersion && $("#source-dialog").open)
      $("#source-body").innerHTML = `<p class="notice">${esc(error.message)}</p><p class="muted">请关闭后重新打开来源重试。</p>`;
    return;
  }
  if (version !== st.sourceVersion || !$("#source-dialog").open) return;
  const ctx = ev.context;
  $("#source-body").innerHTML =
    `<dl class="source-meta"><dt>来源</dt><dd>${esc(ev.source)}</dd><dt>数值</dt><dd>${number(ev.value)} ${esc(ev.unit)}</dd><dt>年份</dt><dd>${esc(ev.data_year)}</dd><dt>地区</dt><dd>${esc(ev.scope)}</dd>${ev.source_url ? `<dt>原始网页</dt><dd>${link(ev.source_url)}</dd>` : ""}</dl><blockquote class="source-quote">${ctx?.found ? `${esc(ctx.before)}<mark>${esc(ctx.match)}</mark>${esc(ctx.after)}` : esc(ev.snippet || "暂无引用片段")}</blockquote>${ctx && !ctx.found ? '<p class="notice">暂未在当前快照中定位到引用，请核对原始资料。</p>' : ""}<details class="technical"><summary>查看核对信息</summary><div class="technical-content">证据编号 #${ev.id} · 来源等级 ${esc(ev.grade || "待确认")}<br>${esc(ctx?.source_line || "")}<br>保存于 ${new Date(ev.created_at * 1000).toLocaleString("zh-CN")}</div></details>`;
}
function askSubject(key) {
  if (!st.detail) return;
  const d = st.detail,
    p = key ? d.plan.params.find((p) => p.param_key === key) : null;
  const request = p
    ? `请查找${st.region} ${st.year} 年${d.subject.name}所需的${p.name}${p.member ? `（${p.member}）` : ""}，核对来源后补充数据。参数 ${key}，单位 ${p.unit}，方法 ${st.method}。`
    : `请查看${st.region} ${st.year} 年${d.subject.name}还缺哪些资料，按${st.method}方法查找并核对来源，再说明能算出哪些结果。`;
  showView("chat");
  closeDetail();
  $("#chat-input").value = request;
  $("#chat-input").focus();
}
async function trial(button) {
  const input = $("input", button.parentElement),
    value = Number(input.value);
  if (!input.value.trim() || !Number.isFinite(value))
    return toast("请填写一个有效的假设值。");
  const version = st.subjectVersion;
  button.disabled = true;
  try {
    const result = await post("/api/what_if", {
      code: st.code,
      region: st.region,
      year: st.year,
      method: st.method,
      overrides: { [button.dataset.trial]: value },
    });
    if (version !== st.subjectVersion) return;
    st.trial = result;
    st.tab = "calc";
    renderDetail();
  } finally {
    button.disabled = false;
  }
}

function invalidateEdit() {
  ++st.editVersion;
  $("#edit-submit").disabled = $("#edit-check").disabled = false;
  $("#edit-result").innerHTML = "";
}
function openEdit(key) {
  if (st.role !== "maintainer") return toast("请先在工作台设置中进入维护模式。");
  invalidateEdit();
  const p = st.detail.plan.params.find((p) => p.param_key === key),
    form = $("#edit-form");
  form.reset();
  st.editSnapshot = null;
  st.editParam = { ...p, code: st.code, region: st.region, year: st.year };
  $("#edit-title").textContent =
    `${isAccepted(p) ? "更新" : "补充"}：${pname(p.name)}${p.member ? ` · ${p.member}` : ""}`;
  $("#edit-current").textContent = isAccepted(p)
    ? `当前数值：${number(p.evidence.value)} ${p.unit}。新资料通过核对后才会替换。`
    : "请提供数值及其来源，系统会先检查再保存。";
  form.elements.unit.value = p.unit;
  form.elements.scope.value = st.region;
  form.elements.data_year.value = st.year;
  $("#reason-row").hidden = !p.evidence;
  form.elements.reason.required = !!p.evidence;
  $("#src-status").textContent = "";
  $("#edit-result").innerHTML = "";
  $("#edit-dialog").showModal();
}
async function ensureSnapshot(version) {
  if (st.editSnapshot) return st.editSnapshot;
  const file = $("#src-file").files[0],
    text = $("#src-text").value.trim();
  let result;
  if (file) {
    if (file.size > 20 * 1024 * 1024)
      throw new Error("请上传小于 20MB 的文件。");
    const form = new FormData();
    form.append("file", file);
    form.append("actor", $("#actor").value || "未署名");
    const response = await fetch("/api/source/file", {
      method: "POST",
      body: form,
    });
    result = await response.json();
    if (!response.ok)
      throw new Error(result.detail || "资料上传失败，请检查文件。");
  } else if (text)
    result = await post("/api/source/text", {
      text,
      title: $("#edit-form").elements.source.value,
      actor: $("#actor").value || "未署名",
    });
  else throw new Error("请粘贴来源原文，或上传一份资料。");
  if (result.error) throw new Error(result.message);
  if (version === st.editVersion && $("#edit-dialog").open) {
    st.editSnapshot = result.snapshot;
    $("#src-status").textContent = "来源已保存，接下来核对引用与数值。";
  }
  return result.snapshot;
}
async function editAction(submit) {
  if (st.role !== "maintainer") return toast("当前为只读访问，不能修改共享资料。");
  const form = $("#edit-form");
  if (!form.reportValidity()) return;
  const version = st.editVersion,
    param = st.editParam;
  $("#edit-submit").disabled = $("#edit-check").disabled = true;
  try {
    const values = Object.fromEntries(new FormData(form));
    const snapshot = await ensureSnapshot(version);
    // Saving a source can outlive the dialog or a user's edits. Never attach
    // that old response to a different parameter or validate changed fields.
    if (version !== st.editVersion || !$("#edit-dialog").open) return;
    const body = {
      ...values,
      code: param.code,
      param_key: param.param_key,
      region: param.region,
      year: param.year,
      value: Number(values.value),
      data_year: Number(values.data_year),
      actor: $("#actor").value || "未署名",
      snapshot,
    };
    const out = await post(submit ? "/api/change" : "/api/check", body);
    if (version !== st.editVersion || !$("#edit-dialog").open) {
      if (submit && out.changed) await loadOverview();
      return;
    }
    const checks = out.results || out.rules || [];
    const labels = {
      "V-01": "数据口径",
      "V-02": "计量单位",
      "V-03": "地区与年份",
      "V-04": "原文引用",
      "V-05": "引用中的数值",
      "V-06": "数据一致性",
    };
    const summary =
      submit && out.changed
        ? out.accepted
          ? "已保存，计算结果已更新。"
          : "资料已记录，仍需进一步查证后才能用于计算。"
        : out.message ||
          out.reason ||
          (out.check_state === "V1"
            ? "基础校验通过。保存时还会按来源等级判断能否用于计算。"
            : "有些资料需要再核对一下。");
    $("#edit-result").innerHTML =
      `<p class="${out.check_state === "V1" ? "pass" : "fail"}">${esc(summary)}</p><ul class="checks">${checks.map((c) => `<li class="${c.pass ? "pass" : "fail"}">${labels[c.rule] || esc(c.rule)}：${c.pass ? "通过" : esc(c.detail)}</li>`).join("")}</ul>`;
    if (submit && out.changed) {
      await loadOverview();
      if (st.code === body.code) await openSubject(st.code, st.method);
    }
  } catch (e) {
    if (version === st.editVersion && $("#edit-dialog").open)
      $("#edit-result").textContent = e.message;
  } finally {
    if (version === st.editVersion)
      $("#edit-submit").disabled = $("#edit-check").disabled = false;
  }
}

// One delegated handler keeps newly rendered cards and panels interactive.
function rememberCalculation(panel, open) {
  const index = Number(panel.closest("[data-turn]")?.dataset.turn);
  const turn = st.chat?.turns[index];
  if (!turn) return;
  turn.calculationsOpen ||= {};
  if (turn.calculationsOpen[panel.dataset.calculation] === open) return;
  turn.calculationsOpen[panel.dataset.calculation] = open;
  saveChats();
}
document.addEventListener("toggle", (event) => {
  if (event.target.matches?.(".conversation-calculation"))
    rememberCalculation(event.target, event.target.open);
}, true);
document.addEventListener("click", async (event) => {
  const calculationSummary = event.target.closest(".conversation-calculation > summary");
  if (calculationSummary) {
    // Native keyboard activation also dispatches click. Save before the
    // asynchronous toggle event, so a stream repaint or reload cannot lose it.
    rememberCalculation(calculationSummary.parentElement, !calculationSummary.parentElement.open);
    return;
  }
  const activitySummary = event.target.closest(".activity summary");
  if (activitySummary) {
    const index = Number(activitySummary.closest("[data-turn]").dataset.turn);
    st.chat.turns[index].activityOpen = !activitySummary.parentElement.open;
    saveChats();
    return;
  }
  const button = event.target.closest("button");
  if (!button || button.disabled) return;
  try {
    if (button.dataset.close) {
      $(`#${button.dataset.close}`).close();
      return;
    }
    if (button.dataset.prompt) {
      showView("chat");
      closeDetail();
      $("#chat-input").value = button.dataset.prompt;
      $("#chat-input").focus();
      return;
    }
    if (button.dataset.subject) {
      await openSubject(button.dataset.subject);
      return;
    }
    if (button.dataset.evidence) {
      await showEvidence(button.dataset.evidence);
      return;
    }
    if (button.dataset.tab || button.dataset.dataTab) {
      st.tab = button.dataset.tab || "data";
      renderDetail();
      return;
    }
    if (button.dataset.ask || button.hasAttribute("data-ask-subject")) {
      askSubject(button.dataset.ask);
      return;
    }
    if (button.dataset.edit) {
      openEdit(button.dataset.edit);
      return;
    }
    if (button.dataset.trial) {
      await trial(button);
      return;
    }
    if (button.dataset.filter) {
      st.filter = button.dataset.filter;
      $("#filters")
        .querySelectorAll("button")
        .forEach((b) => b.classList.toggle("active", b === button));
      renderResults();
      return;
    }
    if (button.dataset.chat) {
      if (st.busy) return;
      st.chat = st.chats.find((c) => c.id === button.dataset.chat);
      st.region = st.chat.region;
      st.year = st.chat.year;
      syncContext();
      closeDetail();
      showView("chat");
      renderHistory();
      renderChat();
      await loadOverview();
      return;
    }
    switch (button.id) {
      case "new-chat":
        newChat();
        break;
      case "nav-chat":
        showView("chat");
        break;
      case "nav-data":
        showView("data");
        break;
      case "open-maintenance":
        showView("maintenance");
        break;
      case "refresh-data":
        await loadDataStatus();
        break;
      case "preview-data":
        await previewData(button);
        break;
      case "nav-results":
      case "welcome-results":
        showView("results");
        break;
      case "refresh-results":
        button.disabled = true;
        try {
          await loadOverview();
        } finally {
          button.disabled = false;
        }
        break;
      case "context":
        $("#context-dialog").showModal();
        break;
      case "settings":
        $("#settings-dialog").showModal();
        await loadAccess();
        break;
      case "access-login":
        await changeAccess(true, button);
        break;
      case "access-logout":
        await changeAccess(false, button);
        break;
      case "menu":
        $("#sidebar").classList.add("open");
        $("#sidebar-shade").hidden = false;
        break;
      case "sidebar-shade":
        closeSidebar();
        break;
      case "close-detail":
      case "detail-shade":
        closeDetail();
        break;
      case "stop":
        st.controller?.abort();
        break;
      case "edit-check":
        await editAction(false);
        break;
      case "clear-trial":
        st.trial = null;
        renderDetail();
        break;
    }
  } catch (e) {
    toast(e.message);
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("dialog[open]")) {
    closeDetail();
    closeSidebar();
  }
});
$("#chat-form").addEventListener("submit", (e) => {
  e.preventDefault();
  sendChat($("#chat-input").value.trim()).catch((err) => toast(err.message));
});
$("#chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!st.busy) $("#chat-form").requestSubmit();
  }
});
$("#chat-input").addEventListener("input", (e) => {
  e.target.style.height = "auto";
  e.target.style.height = `${Math.min(180, e.target.scrollHeight)}px`;
});
$("#subject-search").addEventListener("input", (e) => {
  st.search = e.target.value.trim();
  renderResults();
});
$("#detail-body").addEventListener("change", (e) => {
  if (e.target.id === "method")
    openSubject(st.code, e.target.value).catch((err) => toast(err.message));
});
$("#context-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (st.busy) return;
  st.region = $("#region").value.trim() || "海淀";
  st.year = +$("#year").value;
  syncContext();
  $("#context-dialog").close();
  newChat();
  try {
    await loadOverview();
  } catch (err) {
    toast(err.message);
  }
});
$("#settings-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const name = $("#actor").value.trim();
  storage.set("gep-actor-v2", name);
  $("#actor-name").textContent = name || "我的工作台";
  $("#settings-dialog").close();
});
$("#edit-form").addEventListener("submit", (e) => {
  e.preventDefault();
  editAction(true);
});
$("#edit-dialog").addEventListener("close", invalidateEdit);
$("#edit-form").addEventListener("input", invalidateEdit);
$("#src-text").addEventListener("input", () => {
  st.editSnapshot = null;
});
$("#src-file").addEventListener("change", () => {
  st.editSnapshot = null;
});
async function health() {
  const h = await api("/api/health").catch(() => ({ agent_status: "offline" }));
  const labels = {
    ready: "智能体已就绪",
    idle: "开始对话即可连接",
    unconfigured: "智能体待配置",
    offline: "连接暂不可用",
  };
  $("#agent-status").textContent = labels[h.agent_status] || "智能体待连接";
  $("#agent-status").classList.toggle(
    "unavailable",
    ["unconfigured", "offline"].includes(h.agent_status),
  );
}
async function loadAccess() {
  try {
    const access = await api("/api/access");
    st.role = access.role === "maintainer" ? "maintainer" : "visitor";
    $("#access-status").textContent = st.role === "maintainer"
      ? "维护模式：可以补充和更新共享核算资料。"
      : "公开访问：可以查阅成果、独立分析和下载简报。";
  } catch {
    st.role = "visitor";
    $("#access-status").textContent = "当前按只读权限访问。维护权限暂时未能读取。";
  }
  $("#access-login-fields").hidden = st.role === "maintainer";
  $("#access-logout").hidden = st.role !== "maintainer";
  if (st.detail && st.tab === "data") renderDetail();
}
async function changeAccess(login, button) {
  const input = $("#access-token"), token = input.value.trim();
  if (login && !token) return toast("请填写维护令牌。");
  button.disabled = true;
  $("#access-feedback").textContent = "正在验证访问权限…";
  try {
    await post(`/api/access/${login ? "login" : "logout"}`, login ? {token} : {});
    await loadAccess();
    $("#access-feedback").textContent = login ? "已进入维护模式。令牌不会保存在浏览器存储中。" : "已退出维护模式。";
    if (!login && $("#edit-dialog").open) $("#edit-dialog").close();
  } catch (error) {
    $("#access-feedback").textContent = error.message;
  } finally {
    input.value = "";
    button.disabled = false;
  }
}
resultsUI = createResultsUI({
  api, post, getContext: () => ({region: st.region, year: st.year}), toast,
  prompt(text) {
    if ($("#result-dialog").open) $("#result-dialog").close();
    closeDetail(); showView("chat"); $("#chat-input").value = text; $("#chat-input").focus();
  },
  renderCalculation(c) {
    const reviewNotice = calculationReviewNotice(c);
    return `${reviewNotice ? `<p class="catalog-caution calculation-review" role="note">${esc(reviewNotice)}</p>` : ""}<ol class="calculation-steps">${calculationStepsHTML(c)}</ol>${c.inputs?.length ? `<details class="calculation-data"><summary>输入数据与依据 · ${c.inputs.length} 项</summary><div class="calculation-inputs">${c.inputs.map((p,i)=>`<div class="calculation-input"><div><strong>${esc(displayLabel(p,i,true))}</strong><span>${precise(p.value,true)} ${esc(displayUnit(p.unit))}</span></div><p>${esc(p.basis || "")}</p></div>`).join("")}</div></details>` : ""}`;
  },
  renderRemote: remoteSensingHTML,
  renderMarkdown: markdown,
  onCount(count) { $("#result-count").textContent = count || ""; },
  onReportAvailable(analysisId, report) {
    for (const chat of st.chats) for (const turn of chat.turns || [])
      if (turn.analysis_id === analysisId) { turn.report = report; delete turn.report_error; }
    saveChats(); renderChat();
  },
});
$("#actor").value = storage.get("gep-actor-v2", "");
$("#actor-name").textContent = $("#actor").value || "我的工作台";
syncContext();
renderHistory();
renderChat();
loadOverview().catch((e) => {
  $("#results-list").innerHTML =
    `<div class="empty-state">${esc(e.message)}<br>请点击刷新重试。</div>`;
});
health();
loadAccess();
resultsUI.load();
setInterval(health, 30000);
setInterval(() => { if (st.view === "data" && !document.hidden) loadDataStatus().catch(() => {}); }, 15000);
