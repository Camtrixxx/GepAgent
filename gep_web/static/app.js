"use strict";
// GEP 核算工作台 — plain JS, no build step.

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STATE_NAME = { S0: "未取数", S1: "查证中", S2: "已确定", S3: "待反演", S4: "反演中", S5: "已反演", S6: "待评估", S7: "已评估", S8: "缺失" };
const CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳";

const st = { region: "海淀", year: 2025, overview: null, code: null, method: null, data: null, trial: {}, trialRes: null, tab: "calc" };

function store(k, v) { try { v === undefined ? null : localStorage.setItem(k, v); return localStorage.getItem(k); } catch { return null; } }
const actor = () => ($("#actor").value || "").trim();

function num(v, digits = 2) {
  if (v === null || v === undefined) return "—";
  const a = Math.abs(v);
  if (a !== 0 && (a < 1e-4 || a >= 1e12)) return v.toExponential(3);
  return v.toLocaleString("zh-CN", { maximumFractionDigits: a >= 100 ? digits : 6 });
}
function money(v) {
  if (v === null || v === undefined) return "—";
  const f = (x) => x.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (Math.abs(v) >= 1e8) return f(v / 1e8) + " 亿元";
  if (Math.abs(v) >= 1e4) return f(v / 1e4) + " 万元";
  return f(v) + " 元";
}
// "第 i 类生态系统面积" → "生态系统面积": the member column already says which one
const pname = (n) => String(n).replace(/^第\s*[a-zA-Z]\s*(类|种|个)?/, "");

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || `请求失败 ${r.status}`);
  return body;
}
const q = () => `region=${encodeURIComponent(st.region)}&year=${st.year}`;

// ---------- overview & subject list ----------
async function loadOverview() {
  $("#subjects").innerHTML = '<div class="group">加载中…</div>';
  st.overview = await api(`/api/overview?${q()}`);
  renderSubjects();
  const t = st.overview.total;
  $("#total").innerHTML = `已算出 <b>${money(t.computed)}</b>（${t.n_computed} 个科目）` +
    (t.n_partial ? ` · 部分已知 ${money(t.partial)}（${t.n_partial} 个科目，不完整）` : "");
}

function renderSubjects() {
  const groups = {};
  for (const s of st.overview.subjects) (groups[s.group] ||= []).push(s);
  $("#subjects").innerHTML = Object.entries(groups).map(([g, list]) => `
    <div class="group">${esc(g)}</div>
    ${list.map((s) => {
      const kind = !s.in_kb ? "nokb" : s.headline.kind;
      const cnt = s.in_kb ? `${s.done}/${s.n}` : "无依据";
      return `<button class="subj ${s.code === st.code ? "on" : ""}" data-code="${s.code}" data-method="${s.method || ""}" ${s.in_kb ? "" : "disabled"}
        title="${esc(s.method_name || "")}"><span class="dot ${kind}"></span><span>${esc(s.name)}
        <span class="muted" style="font-size:11px">${s.code}</span></span><span class="cnt">${cnt}</span></button>`;
    }).join("")}`).join("");
}

$("#subjects").addEventListener("click", (e) => {
  const b = e.target.closest(".subj");
  if (b && !b.disabled) openSubject(b.dataset.code, b.dataset.method || null);
});

// ---------- subject detail ----------
async function openSubject(code, method = null) {
  if (code !== st.code) { st.trial = {}; st.trialRes = null; }
  st.code = code; st.method = method;
  renderSubjects();
  const data = await api(`/api/subject/${code}?${q()}${method ? `&method=${method}` : ""}`);
  st.data = data; st.method = data.compute.method;
  $("#empty").hidden = true; $("#subject").hidden = false;
  $("#s-title").textContent = `${data.subject.name}（${code}）`;
  const c = data.compute;
  $("#s-meta").textContent = `${c.method_name} · ${c.standard || ""} · 参数就绪 ${c.done}`;
  $("#s-method").innerHTML = data.methods.map((m) =>
    `<option value="${m.id}" ${m.id === c.method ? "selected" : ""}>${esc(m.name)}${m.default_here ? "（本地默认）" : ""}</option>`).join("");
  if (Object.keys(st.trial).length) await runTrial(); else render();
}

$("#s-method").addEventListener("change", (e) => openSubject(st.code, e.target.value));

function render() {
  renderTrialBanner();
  renderCalc();
  renderParams();
  renderAbout();
  if (st.tab === "audit") renderAudit();
}

document.querySelector(".tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-tab]");
  if (!b) return;
  st.tab = b.dataset.tab;
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
  for (const t of ["calc", "params", "audit", "about"]) $(`#tab-${t}`).hidden = t !== st.tab;
  if (st.tab === "audit") renderAudit();
});

function steps() { return st.trialRes ? st.trialRes.steps : st.data.compute.steps; }

function renderCalc() {
  const c = st.data.compute;
  const ss = steps();
  const head = (() => {
    if (st.trialRes) return `<span class="badge b-trial">试算结果</span> ${money(st.trialRes.result.value)}${st.trialRes.result.kind === "partial" ? "（部分）" : ""}`;
    if (typeof c.value_yuan === "number") return `<span class="badge b-ok">已算出</span> <b>${money(c.value_yuan)}</b> /年`;
    const last = ss[ss.length - 1];
    if (last && last.partial) return `<span class="badge b-part">部分已知</span> ${money(last.partial.value)} /年（仅含${esc(last.partial.covers.join("、"))}，不计入正式结果）`;
    return `<span class="badge b-miss">尚不能计算</span>`;
  })();
  $("#tab-calc").innerHTML = `
    <div class="toolbar"><div>${head}</div><span class="muted">缺 ${c.missing.length} 个参数${c.open_index.length ? " · 含待登记的明细项" : ""}</span></div>
    ${ss.map((s, i) => stepCard(s, i)).join("")}`;
}

function stepCard(s, i) {
  let res;
  if (s.value !== null) res = `= <b class="num">${esc(s.value_text)}</b> ${esc(s.unit || "")}`;
  else if (s.partial) res = `<span class="badge b-part">未能算出</span> 已知部分小计 <span class="num">${esc(s.partial.value_text)}</span> ${esc(s.unit || "")}（仅含${esc(s.partial.covers.join("、"))}）`;
  else res = `<span class="badge b-miss">未能算出</span> 缺 ${s.missing.length} 项`;
  const terms = s.terms ? `
    <table class="terms"><thead><tr><th>分项</th><th>代入</th><th style="text-align:right">结果</th></tr></thead><tbody>
    ${s.terms.map((t) => `<tr><td>${esc(t.member)}</td><td class="subst">${esc(t.substituted)}</td>
      <td class="num">${t.value !== null ? esc(t.value_text) : `<span class="badge b-miss">缺 ${t.missing.length} 项</span>`}</td></tr>`).join("")}
    </tbody></table>` : `<div class="subst">${esc(s.substituted)}</div>`;
  const chips = s.inputs.filter((x) => x.kind === "param").map((x) => {
    const cls = x.missing ? "miss" : x.grade === "试算" ? "trial" : "";
    const val = x.missing ? "缺失" : `${num(x.value)} ${x.unit}`;
    const g = x.grade && !x.missing ? ` · ${x.grade}${x.grade === "试算" ? "" : "级"}` : "";
    return `<button class="chip ${cls}" data-key="${esc(x.param_key)}" data-eid="${x.evidence_id || ""}" title="${esc(x.source || "")}">
      ${esc(x.label)} = ${esc(val)}${g}</button>`;
  }).join("");
  return `<div class="step">
    <div class="step-head"><span class="step-no">${i + 1}</span><span class="step-id">${esc(s.id)}</span>
      <span class="ref">${s.ref ? `公式 ${esc(s.ref)}` : ""}</span><span class="muted">${esc(s.unit || "")}</span></div>
    <div class="formula">${esc(s.formula)}</div>
    ${terms}
    <div class="result">${res}</div>
    ${chips ? `<div class="inputs">${chips}</div>` : ""}
  </div>`;
}

$("#tab-calc").addEventListener("click", (e) => {
  const b = e.target.closest(".chip");
  if (!b) return;
  if (b.dataset.eid) showEvidence(+b.dataset.eid);
  else { switchTab("params"); const row = document.querySelector(`tr[data-key="${CSS.escape(b.dataset.key)}"]`); row && row.scrollIntoView({ block: "center" }); }
});
function switchTab(t) { document.querySelector(`.tabs button[data-tab="${t}"]`).click(); }

// ---------- params ----------
function renderParams() {
  const ps = st.data.plan.params;
  $("#tab-params").innerHTML = `
    <div class="toolbar">
      <span class="muted">在“试算值”列填入假设值后点“试算”，只看结果、不写入数据。</span>
      <button id="do-trial" class="ghost">试算</button>
      <button id="clear-trial" class="ghost" ${Object.keys(st.trial).length ? "" : "disabled"}>清除试算</button>
    </div>
    <div class="ptable-wrap"><table class="ptable"><thead><tr><th>参数</th><th style="text-align:right">当前值</th><th>等级</th><th>状态</th>
      <th>来源</th><th>试算值</th><th></th></tr></thead><tbody>
    ${ps.map((p) => {
      const ev = p.evidence;
      const ok = p.state === "S2" || p.state === "S5";
      return `<tr data-key="${esc(p.param_key)}">
        <td class="pname">${esc(pname(p.name))}${p.member ? `<div class="muted">${esc(p.member)}</div>` : ""}</td>
        <td class="num">${ev && ok ? num(ev.value) : "—"}<div class="muted unit">${esc(p.unit)}</div></td>
        <td>${ev && ok ? `<span class="badge grade g-${esc(ev.grade)}">${esc(ev.grade)}</span>` : ""}</td>
        <td><span class="badge ${ok ? "b-ok" : p.state === "S8" ? "b-miss" : ""}">${STATE_NAME[p.state] || p.state}</span>${p.locked ? '<span class="lock">已锁定</span>' : ""}</td>
        <td class="src">${ev ? `<button class="linkish" data-eid="${ev.id}">${esc(ev.source)}</button>` : `<span class="hint" title="${esc(p.source_hint || "")}">${esc(p.source_hint || "")}</span>`}</td>
        <td><input class="trial ${p.param_key in st.trial ? "set" : ""}" type="number" step="any" data-key="${esc(p.param_key)}"
          value="${p.param_key in st.trial ? st.trial[p.param_key] : ""}" placeholder="${ev && ok ? num(ev.value) : ""}"></td>
        <td><div class="acts"><button class="ghost" data-edit="${esc(p.param_key)}">${ev && ok ? "修改" : "填写"}</button>
          <button class="ghost" data-ask="${esc(p.param_key)}">智能体查</button></div></td></tr>`;
    }).join("")}
    </tbody></table></div>`;
}

$("#tab-params").addEventListener("click", async (e) => {
  const t = e.target;
  if (t.id === "do-trial") return runTrial(true);
  if (t.id === "clear-trial") { st.trial = {}; st.trialRes = null; return render(); }
  if (t.dataset.eid) return showEvidence(+t.dataset.eid);
  if (t.dataset.edit) return openEdit(t.dataset.edit);
  if (t.dataset.ask) return askAgent(t.dataset.ask);
});
$("#tab-params").addEventListener("change", (e) => {
  const t = e.target;
  if (!t.classList.contains("trial")) return;
  if (t.value === "") delete st.trial[t.dataset.key]; else st.trial[t.dataset.key] = parseFloat(t.value);
  t.classList.toggle("set", t.value !== "");
});

async function runTrial(jump = false) {
  if (!Object.keys(st.trial).length) { st.trialRes = null; return render(); }
  st.trialRes = await api("/api/what_if", { method: "POST", body: JSON.stringify({
    code: st.code, region: st.region, year: st.year, method: st.method, overrides: st.trial }) });
  render();
  if (jump) switchTab("calc");
}

function renderTrialBanner() {
  const b = $("#trial-banner");
  if (!st.trialRes) { b.hidden = true; return; }
  const r = st.trialRes, d = r.delta;
  const names = Object.keys(r.overrides).map((k) => `${k} = ${num(r.overrides[k])}`).join("，");
  b.hidden = false;
  b.innerHTML = `<b>试算中</b><span>${esc(names)}</span>
    <span>原结果 ${money(r.baseline.value)}${r.baseline.kind === "partial" ? "（部分）" : ""} → 试算 ${money(r.result.value)}${r.result.kind === "partial" ? "（部分）" : ""}</span>
    ${d ? `<span class="${d.abs >= 0 ? "pass" : "fail"}">${d.abs >= 0 ? "+" : ""}${money(d.abs)}${d.rel !== null ? `（${(d.rel * 100).toFixed(1)}%）` : ""}</span>` : ""}
    <span class="muted">试算值未经审核，不写入数据、不计入正式结果</span>`;
}

// ---------- evidence drawer ----------
async function showEvidence(eid) {
  const ev = await api(`/api/evidence/${eid}`);
  $("#drawer-title").textContent = `证据 #${ev.id} · ${ev.param_key}`;
  const c = ev.context;
  $("#drawer-body").innerHTML = `
    <dl class="kv">
      <dt>数值</dt><dd>${num(ev.value)} ${esc(ev.unit)}</dd>
      <dt>等级</dt><dd><span class="badge grade g-${esc(ev.grade)}">${esc(ev.grade || "—")}</span></dd>
      <dt>来源</dt><dd>${esc(ev.source)}</dd>
      <dt>数据年份</dt><dd>${esc(ev.data_year)}</dd>
      <dt>适用范围</dt><dd>${esc(ev.scope)}</dd>
      <dt>取数方式</dt><dd>${esc({ lookup: "查证", inversion: "反演", estimation: "评估" }[ev.channel] || ev.channel)}${ev.method ? ` · ${esc(ev.method)}` : ""}</dd>
      <dt>快照</dt><dd>${esc(c ? `${c.source_line}（${c.snapshot_file}）` : ev.snapshot || "")}</dd>
      <dt>提交时间</dt><dd>${new Date(ev.created_at * 1000).toLocaleString("zh-CN")}</dd>
    </dl>
    <div class="quote">${c && c.found ? `…${esc(c.before)}<mark>${esc(c.match)}</mark>${esc(c.after)}…` : esc(ev.snippet || "")}</div>
    ${c && !c.found ? `<p class="fail">在快照中未定位到原文片段</p>` : ""}`;
  $("#drawer").hidden = false;
}
$("#drawer").addEventListener("click", (e) => { if (e.target.dataset.close !== undefined) $("#drawer").hidden = true; });

// ---------- audit & about ----------
async function renderAudit() {
  const keys = new Set(st.data.plan.params.map((p) => p.param_key));
  const rows = (await api(`/api/audit?${q()}&limit=300`)).filter((a) => keys.has(a.object));
  $("#tab-audit").innerHTML = rows.length ? `<table><thead><tr><th>时间</th><th>操作人</th><th>对象</th><th>动作</th><th>字段</th><th>变化</th><th>结论</th></tr></thead><tbody>
    ${rows.map((a) => `<tr><td class="muted">${new Date(a.ts * 1000).toLocaleString("zh-CN")}</td><td>${esc(a.actor)}</td>
      <td>${esc(a.object)}</td><td>${esc(a.action)}</td><td>${esc(a.field || "")}</td>
      <td class="muted">${a.field === "evidence" ? "（见证据）" : `${esc(a.old ?? "")} → ${esc(a.new ?? "")}`}</td>
      <td>${a.verdict ? `<span class="badge ${a.verdict === "V1" ? "b-ok" : "b-miss"}">${a.verdict === "V1" ? "通过" : "不通过"}</span>` : ""}</td></tr>`).join("")}
    </tbody></table>` : `<p class="muted">该科目暂无操作记录</p>`;
}

function renderAbout() {
  const s = st.data.subject, m = st.data.methods.find((x) => x.id === st.method);
  $("#tab-about").innerHTML = `<p>${esc(s.definition || "")}</p>
    ${m && m.priority_note ? `<p class="muted">方法说明：${esc(m.priority_note)}</p>` : ""}
    ${(s.notes || []).length ? `<h3>口径说明</h3><ul>${s.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}`;
}

// ---------- edit dialog ----------
let editSnapshot = null;
function openEdit(key) {
  const p = st.data.plan.params.find((x) => x.param_key === key);
  const f = $("#edit-form"); f.reset(); editSnapshot = null;
  $("#src-status").textContent = ""; $("#edit-result").innerHTML = "";
  const ev = p.evidence, accepted = p.state === "S2" || p.state === "S5";
  $("#edit-title").textContent = `${accepted ? "修改" : "填写"}：${pname(p.name)}${p.member ? `（${p.member}）` : ""}`;
  $("#edit-current").textContent = accepted ? `当前值 ${num(ev.value)} ${ev.unit}，${ev.grade} 级，来源：${ev.source}` :
    `当前状态：${STATE_NAME[p.state]}。${p.source_hint ? `建议来源：${p.source_hint}` : ""}`;
  f.unit.value = p.unit; f.scope.value = st.region; f.data_year.value = st.year;
  $("#reason-row").hidden = !p.locked;
  f.dataset.key = key;
  $("#edit").showModal();
}

async function ensureSnapshot() {
  if (editSnapshot) return editSnapshot;
  const file = $("#src-file").files[0], text = $("#src-text").value.trim();
  let r;
  if (file) {
    const fd = new FormData(); fd.append("file", file); fd.append("actor", actor() || "未署名");
    r = await fetch("/api/source/file", { method: "POST", body: fd }).then((x) => x.json());
  } else if (text) {
    r = await api("/api/source/text", { method: "POST", body: JSON.stringify({ text, title: $("#edit-form").source.value || "人工录入来源", actor: actor() || "未署名" }) });
  } else throw new Error("请上传来源文件或粘贴来源原文");
  if (r.error) throw new Error(r.message);
  editSnapshot = r.snapshot;
  $("#src-status").textContent = `已保存来源快照（${r.chars} 字）`;
  return editSnapshot;
}
$("#src-file").addEventListener("change", () => { editSnapshot = null; });
$("#src-text").addEventListener("input", () => { editSnapshot = null; });

function candidate() {
  const f = $("#edit-form");
  return { code: st.code, region: st.region, year: st.year, param_key: f.dataset.key, value: parseFloat(f.value.value),
    unit: f.unit.value, source: f.source.value, snippet: f.snippet.value, data_year: parseInt(f.data_year.value),
    scope: f.scope.value, second_value: f.second_value.value ? parseFloat(f.second_value.value) : null,
    reason: f.reason.value, actor: actor() || "未署名" };
}

function rulesHtml(r) {
  const list = (r.results || r.rules || []).map((x) =>
    `<li class="${x.pass ? "pass" : "fail"}">${x.pass ? "✓" : "✗"} ${esc(x.rule)}${x.pass ? "" : `：${esc(x.detail)}（${esc(x.code)}）`}</li>`).join("");
  return `<ul class="rules">${list}</ul>`;
}

async function editAction(submit) {
  const out = $("#edit-result");
  try {
    if (!$("#edit-form").reportValidity()) return;
    const body = { ...candidate(), snapshot: await ensureSnapshot() };
    const r = await api(submit ? "/api/change" : "/api/check", { method: "POST", body: JSON.stringify(body) });
    if (r.error && !r.results && !r.rules) { out.innerHTML = `<p class="fail">${esc(r.message || r.error)}</p>`; return; }
    const grade = r.grade ? `等级 <b>${esc(r.grade)}</b>` : "";
    const notes = (r.grading_notes || []).join("；");
    if (!submit) { out.innerHTML = `<p>${grade} ${esc(notes)}</p>${rulesHtml(r)}`; return; }
    if (!r.changed) { out.innerHTML = `<p class="fail">${esc(r.reason || "未通过审核，原值保持不变")}</p>${rulesHtml(r)}`; return; }
    const imp = (r.impact || []).map((i) => `<li>${esc(i.name)}：${money(i.before.value)} → ${money(i.after.value)}${i.after.kind === "partial" ? "（部分）" : ""}</li>`).join("");
    out.innerHTML = `<p class="pass">已写入：${grade}，状态 ${STATE_NAME[r.state] || r.state}</p>${imp ? `<p>受影响的科目：</p><ul>${imp}</ul>` : ""}`;
    await loadOverview(); await openSubject(st.code, st.method);
  } catch (e) { out.innerHTML = `<p class="fail">${esc(e.message)}</p>`; }
}
$("#edit-check").addEventListener("click", () => editAction(false));
$("#edit-submit").addEventListener("click", () => editAction(true));

// ---------- chat ----------
// Minimal, safe rendering of agent replies: escape first, then a few markdown/LaTeX patterns.
function tex(t) {
  return t.replace(/\\[()\[\]]/g, "").replace(/\\cdot|\\times/g, "×").replace(/\\sum_?\{?([a-z])?\}?/g, "Σ")
    .replace(/_\{([^}]*)\}/g, "<sub>$1</sub>").replace(/([A-Za-z])_([A-Za-z0-9])(?![A-Za-z0-9])/g, "$1<sub>$2</sub>").replace(/\^\{([^}]*)\}/g, "<sup>$1</sup>")
    .replace(/\\(text|mathrm)\{([^}]*)\}/g, "$2").replace(/\\,/g, " ");
}
function md(src) {
  const lines = esc(src).split("\n");
  let html = "", list = null;
  const inline = (t) => tex(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
  for (const ln of lines) {
    const m = ln.match(/^\s*(?:[-*•]|\d+[.、)])\s+(.*)$/);
    if (m) { if (!list) { html += "<ul>"; list = true; } html += `<li>${inline(m[1])}</li>`; continue; }
    if (list) { html += "</ul>"; list = null; }
    const h = ln.match(/^#{1,4}\s+(.*)$/);
    if (h) html += `<div class="mh">${inline(h[1])}</div>`;
    else if (ln.trim()) html += `<p>${inline(ln)}</p>`;
  }
  return html + (list ? "</ul>" : "");
}
const session = "workbench-" + (store("gep-session") || store("gep-session", Math.random().toString(36).slice(2)) || "x");
function addMsg(cls, text) {
  const d = document.createElement("div"); d.className = `msg ${cls}`; d.textContent = text;
  $("#chat-log").appendChild(d); $("#chat-log").scrollTop = 1e9; return d;
}
async function sendChat(text) {
  addMsg("user", text);
  const bot = addMsg("bot", "…");
  let acc = "";
  try {
    const r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, session_id: session }) });
    const reader = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i).trim(); buf = buf.slice(i + 2);
        if (!line.startsWith("data:")) continue;
        const data = line.slice(5).trim();
        if (data === "[DONE]") continue;
        try {
          const j = JSON.parse(data);
          if (j.error) { acc += `\n[${j.error}]`; continue; }
          const delta = j.choices?.[0]?.delta?.content;
          if (delta) acc += delta;
        } catch { /* keep-alive or partial */ }
        bot.innerHTML = md(acc || "…"); $("#chat-log").scrollTop = 1e9;
      }
    }
  } catch (e) { acc += `\n[连接中断：${e.message}]`; }
  bot.innerHTML = md(acc || "（无回复）");
  addMsg("sys", "已刷新核算数据");
  await loadOverview(); if (st.code) await openSubject(st.code, st.method);
}
$("#chat-form").addEventListener("submit", (e) => {
  e.preventDefault(); const t = $("#chat-input").value.trim();
  if (t) { $("#chat-input").value = ""; sendChat(t); }
});
$("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#chat-form").requestSubmit(); } });

function askAgent(key) {
  const p = st.data.plan.params.find((x) => x.param_key === key);
  $("#chat-input").value = `请按 GEP 核算流程查证 ${st.region} ${st.year} 年 ${st.data.subject.name}（${st.code}）的参数 ${key}（${p.name}${p.member ? "，" + p.member : ""}，单位 ${p.unit}），` +
    `方法 ${st.method}。找到官方来源后固化快照并提交校验；查不到就如实说明。`;
  document.querySelector(".layout").classList.remove("no-chat"); $("#chat-input").focus();
}

$("#toggle-chat").addEventListener("click", () => {
  const l = document.querySelector(".layout");
  if (matchMedia("(max-width: 1100px)").matches) l.classList.toggle("show-chat"); else l.classList.toggle("no-chat");
});

async function health() {
  const h = await api("/api/health").catch(() => ({ agent: false }));
  const d = $("#agent-status"); d.className = `dot ${h.agent ? "ok" : "down"}`;
  d.title = h.agent ? "智能体服务在线" : "智能体服务未启动";
}

// ---------- init ----------
$("#actor").value = store("gep-actor") || "";
$("#actor").addEventListener("change", (e) => store("gep-actor", e.target.value.trim()));
$("#reload").addEventListener("click", async () => {
  st.region = $("#region").value.trim() || "海淀"; st.year = parseInt($("#year").value) || 2025;
  await loadOverview(); if (st.code) openSubject(st.code);
});
addMsg("sys", "可以让智能体查数据、解释公式，或试算“如果某参数是多少”。");
loadOverview().catch((e) => { $("#subjects").innerHTML = `<div class="group fail">${esc(e.message)}</div>`; });
health(); setInterval(health, 30000);
