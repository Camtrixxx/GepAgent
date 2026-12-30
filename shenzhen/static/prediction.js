import { $, $$, esc, num, diff, post, api, message, icon } from "./ui.js";

const units = {
  农林牧渔产品: "亿元",
  水资源: "万立方米",
  调节气候: "亿千瓦时",
  旅游休闲服务: "亿元",
  涵养水源: "亿立方米",
};
const cases = { low: "保守", central: "基准", high: "积极" };
const options = (values, selected) =>
  Object.entries(values)
    .map(
      ([k, v]) =>
        `<option value="${k}" ${k == selected ? "selected" : ""}>${v}</option>`,
    )
    .join("");
const months = Object.fromEntries(
  Array.from({ length: 12 }, (_, i) => [i + 1, i + 1 + " 月"]),
);
const button = (id, symbol, title) =>
  `<button type="button" id="${id}">${icon(symbol)}${title}</button>`;
export function summary(f) {
  return `<div class="scenario"><div>2027 年 GEP · 基准情景</div>
 <div class="amount">${num(f.central)} <small>亿元</small></div>
 <div>较 2026 年估计值 ${f.movement ? esc(f.movement) : diff(f.change)}</div>
 <div class="range">${Object.entries(cases)
   .map(([k, name]) => `<div>${name}<b>${num(f[k])}</b></div>`)
   .join("")}</div></div>`;
}
function chart(f) {
  const series = [
    ...(f.trend?.series || [{ year: 2025, value: f.base }]),
    { year: 2026, value: f.now },
    { year: 2027, value: f.central },
  ];
  const min = Math.min(f.low, ...series.map((s) => s.value)),
    max = Math.max(f.high, ...series.map((s) => s.value));
  const x = (i) => 42 + (i * 486) / (series.length - 1);
  const y = (v) => 145 - ((v - min) / Math.max(0.01, max - min)) * 102;
  const line = series.map((r, i) => x(i) + "," + y(r.value));
  const split = series.length - 3;
  return `<div class="timeline"><div class="head"><h2>历年变化</h2><small>单位 · 亿元</small></div>
 <svg viewBox="0 0 570 194" role="img" aria-label="${series.map((r) => r.year + " 年 " + r.value + " 亿元").join("，")}">
 <defs><linearGradient id="f-area" x1="0" x2="0" y1="0" y2="1"><stop stop-color="#85cbbc" stop-opacity=".4"/><stop offset="1" stop-color="#e8f7f3" stop-opacity=".1"/></linearGradient></defs>
 <rect x="${x(split) + 33}" y="6" width="${565 - x(split) - 33}" height="156" rx="8" fill="#f2f6ff"/>
 ${[45, 100, 155].map((v) => `<path d="M14 ${v} H552" stroke="#dfeae4" stroke-dasharray="4 4"/>`).join("")}
 <path d="M42 155 L${line.slice(0, split + 1).join(" L")} V155 Z" fill="url(#f-area)"/>
 <path d="M${line.slice(0, split + 1).join(" L")}" stroke="#137c66" stroke-width="2.6" fill="none"/>
 <path d="M${line.slice(split).join(" L")}" stroke="#4773c7" stroke-dasharray="5 4" stroke-width="2.6" fill="none"/>
 ${series.map((r, i) => `<g fill="${i > split ? "#385eab" : "#1d5950"}"><circle cx="${x(i)}" cy="${y(r.value)}" r="4.2" stroke="white" stroke-width="1.8"/><text x="${x(i)}" y="${y(r.value) - 13}" font-weight="600">${num(r.value)}</text><text x="${x(i)}" y="184">${r.year}${r.year === 2026 ? "估" : r.year === 2027 ? "预" : ""}</text></g>`).join("")}</svg>
 <small>${f.trend ? `历史值取自送审稿${esc(f.trend.series[0].source)}，年均增长 ${f.trend.annual}%。` : "报告值为基期。"}虚线为估计和预测值。</small></div>`;
}
const sourceNames = {
  玄女: "玄女影像",
  气象: "气象估计",
  观测: "业务填报",
  持平: "沿用上年",
  历史: "参考上年增幅",
};
const signed = (v) => (Number(v) > 0 ? "+" + num(v) : num(v));
function config(f, run) {
  const p = f.plan,
    el = $("#editor");
  const input = (key, label, max, step = ".01", min = 0, placeholder = "") =>
    `<label>${label}<input name="${key}" type="number" min="${min}" max="${max}" step="${step}" value="${esc(p[key] ?? "")}" ${placeholder ? 'placeholder="' + placeholder + '"' : "required"}></label>`;
  const toggle = (key, label) =>
    `<label><input type="checkbox" name="${key}" ${p[key] ? "checked" : ""}> ${label}</label>`;
  el.innerHTML = `<div class="head"><h2>调整预测条件</h2><button data-close aria-label="关闭">×</button></div>
 <form id="assumptions"><div class="setting-columns">
 <section><h3>缺少填报数据时</h3>
 ${toggle("satellite", "用玄女影像估计农林牧渔产品和供水量")}
 ${p.cutoff < 12 ? "<small>未到 12 月，本次不使用年末影像。</small>" : ""}
 ${toggle("climate", "用气象资料估计气候调节变化")}
 ${toggle("tourism_history", "旅游休闲服务延续 2025 年增幅")}
 <small>已填报的指标优先使用填报数，没有填报的月份按上年同期补齐。</small>
 <h3>价格</h3>
 ${input("price", "原水单价（元/立方米）", 100, ".0001", 0.0001)}
 ${input("electricity", "生活消费电价（元/千瓦时）", 10, ".000001", 0.000001, "留空按上年报告折算")}
 <small>价格同时用于 2026 年和 2027 年。</small></section>
 <section><h3>变化幅度</h3>
 ${input("persistence", "2026 年增速有多少延续至次年（%）", 100)}
 ${input("response", "采用影像或气象变化的比例（%）", 100)}
 ${input("spread", "保守和积极方案的增速浮动（百分点）", 30)}
 <small>例如，增速为 4%，延续 50%，则次年基准增长 2%。上下浮动 2 个百分点时，另两种方案分别增长 0% 和 4%。</small>
 <details class="more"><summary>水源涵养成本（选填）</summary>
 <p>三项都填或全部留空。留空时按上年涵养水源价值与水量折算。</p>
 ${input("operation", "单位库容年运营成本（元/立方米）", 1000, ".000001", 0, "待核实")}
 ${input("construction", "单位库容造价（元/立方米）", 100000, ".000001", 0.000001, "待核实")}
 ${input("depreciation", "年折旧率（%）", 100, ".000001", 0.000001, "待核实")}
 </details></section></div>
 <div class="error" role="alert"></div><div class="buttons"><button class="solid">应用并重新计算</button><button type="button" id="reset-plan">恢复默认条件</button><small>已填报的数据会保留。</small></div></form>`;
  const form = $("#assumptions");
  form.onsubmit = (e) => {
    e.preventDefault();
    const next = { ...p };
    for (const i of form.querySelectorAll("input"))
      next[i.name] = i.type === "checkbox" ? i.checked : i.value || null;
    submit(form, () => run(next));
  };
  $("#reset-plan").onclick = () =>
    submit(form, () => run({ observations: p.observations }));
  el.showModal();
}
async function submit(form, save) {
  const button = form.querySelector("button.solid");
  button.disabled = true;
  try {
    await save();
    $("#editor").close();
  } catch (err) {
    form.querySelector(".error").textContent = err.message;
  } finally {
    button.disabled = false;
  }
}
function details(f) {
  const s = f.satellite,
    m = f.weather,
    t = f.trend;
  return `<details class="method-note"><summary>查看计算依据和数据来源</summary>
 <p>采用 GB/T 46869—2025 计价。预测的增速、影响比例和上下浮动由当前方案设定。</p>
 <p>2026 年只替换已有填报的月份，其余月份沿用上年同期。农林牧渔产品、供水量和气候调节缺少填报时，可采用影像或气象变化的 ${f.plan.response}%，气象变化再按已有月数占全年比例折算。次年延续 ${f.plan.persistence}% 的增速，另两种方案在此基础上上下浮动 ${f.plan.spread} 个百分点。</p>
 ${f.items
   .map(
     (
       r,
     ) => `<details class="more"><summary>${r.name} · ${esc(sourceNames[r.kind])}</summary>
 <p>${esc(r.source)}，基期见${esc(r.reference)}。<br>${esc(r.detail)}<br>${esc(r.formula)}<br>2025 年 ${r.quantity} → 2026 年 ${r.quantities.now} → 2027 年 ${r.quantities.central} ${r.unit}</p></details>`,
   )
   .join("")}
 ${t ? `<details class="more"><summary>单独按历史增速估计会怎样？</summary><p>2021 至 2025 年的复合年增长率为 ${t.annual}%。如果按这一增幅再延续两年，2027 年约为 ${num(t.target)} 亿元。它只用于对照，不加到分项预测里。</p><p>${t.checks.map((c) => `只用 2021 至 ${c.through} 年资料推到 ${c.year} 年，估计 ${num(c.estimated)} 亿元，报告为 ${num(c.actual)} 亿元，相差 ${signed(c.difference)} 亿元。`).join("<br>")}<br>这两次比较只能说明历史外推有局限，不能代表本次预测准确率。</p></details>` : ""}
 ${
   s
     ? `<details class="more"><summary>卫星影像如何使用？</summary><p>玄女地球分析 ${s.dates.join(" 与 ")} 两期卫星影像。仅对比共同可用的耕地植被和内陆水面。两期可比范围占 ${num((s.valid / s.footprint) * 100)}%。</p>${f.warnings
         .filter(
           (w) =>
             w.includes("影像") ||
             w.includes("覆盖") ||
             w.includes("对照") ||
             w.includes("玄女"),
         )
         .map((w) => `<p>${esc(w)}</p>`)
         .join("")}</details>`
     : ""
 }
 ${
   m
     ? `<details class="more"><summary>逐月气象数据</summary>
 <p>Open-Meteo 提供的 ERA5 参考蒸散量，按日累加，单位为毫米。格点 ${m.point[0]}°N，${m.point[1]}°E。单点只反映气象变化，不能代表全市实际蒸散量。</p>
 <div class="buttons"><a target="_blank" rel="noopener noreferrer" href="${esc(m.url)}">查看原始数据 ↗</a>${button("fetch-weather", "refresh-cw", "联网核验气象数据")}</div>
 <div class="scroll"><table><thead><tr><th>月份</th><th>2025 年</th><th>2026 年</th></tr></thead><tbody>${Object.keys(
   months,
 )
   .slice(0, Math.min(11, f.plan.cutoff))
   .map(
     (i) =>
       `<tr><td>${i} 月</td>${[2025, 2026].map((y) => `<td>${m.monthly[y + "-" + i.padStart(2, "0")]}</td>`).join("")}</tr>`,
   )
   .join("")}</tbody></table></div></details>`
     : ""
 }
 <p><a target="_blank" rel="noopener noreferrer" href="${f.price_url}">深圳市水务局 · 原水价格依据 ↗</a></p></details>`;
}
function body(f, previous) {
  const p = f.plan;
  const row = (r) =>
    `<tr><td>${r.name}</td><td>${num(r.now)}</td><td><strong>${num(r.central)}</strong></td><td>${r.movement}</td><td>${sourceNames[r.kind]}${r.months ? " · " + r.months + " 个月" : ""}</td></tr>`;
  const count = p.observations.length;
  return `<div class="head forecast-title"><div><h1>深圳市 2027 年 GEP 预测</h1><small>不含深汕特别合作区 · 内部测算，供工作参考</small></div>
 <div class="buttons">${f.satellite ? button("project-map", "map-pinned", "预测分布") : ""}${button("download-f", "download", "导出预测简报")}</div></div>
 <section class="inputs"><label>使用数据至 <select name="cutoff">${options(Object.fromEntries(Object.keys(months).map((i) => [i, "2026 年 " + i + " 月"])), p.cutoff)}</select></label>
 <span>${count ? "已录入 " + count + " 条，本次采用 " + f.applied + " 条" : "尚未填报业务数据"}</span>
 <div class="buttons">${button("observations", "plus", count ? "管理填报数据" : "补充数据")}${button("settings-f", "sliders-horizontal", "调整条件")}</div></section>
 ${previous ? `<div class="revision">上次预测 ${num(previous.central)} 亿元　本次相差 ${signed(+f.central - previous.central)} 亿元 <button class="link" id="revert">恢复上次方案</button></div>` : ""}
 <div class="future-row"><div class="primary-estimate">${summary(f)}</div><article>${chart(f)}</article></div>
 <div class="forecast-work"><div class="story">
 <article class="breakdown"><div class="head"><h2>哪些项目影响了预测？</h2><small>单位 · 亿元</small></div>
 <p>${esc(f.driver)}</p>
 <div class="scroll"><table><thead><tr><th>项目</th><th>2026 估计</th><th>2027 基准</th><th>比上年</th><th>依据</th></tr></thead><tbody>
 ${f.items.map(row).join("")}
 ${row({ name: "其他项目", central: f.fixed, now: f.fixed, movement: "持平", kind: "持平" })}
 <tr><td>总值</td><td>${num(f.now)}</td><td>${num(f.central)}</td><td>${f.movement}</td><td></td></tr></tbody></table></div>
 <small>合计按未取整金额计算。按 2025 年价值计，有填报的分项占 ${f.coverage.observed}%，用影像或气象估计的分项占 ${f.coverage.proxy}%。</small>
 ${details(f)}</article>
 <article class="what-if"><h2>换个条件，会相差多少？</h2><p>每次只改变一项，按影响金额排序。选择“采用”会更新上方结果，可恢复上一次结果。</p>
 ${f.comparisons.map((a, i) => `<div><span>${a.label}</span><strong>${num(a.value)} 亿元</strong><small>${a.movement}</small><button class="link" data-contrast="${i}">采用 ${icon("arrow-right")}</button></div>`).join("")}</article>
 </div>
 <article class="advisor"><div class="head"><h2>${icon("sparkles")}预测助手</h2><small>本地分析</small></div>
 <p>${esc(f.priority)} ${f.missing.length ? `<button type="button" class="link" id="fill-gap">${f.excluded ? "检查记录" : "去填报"} ${icon("arrow-right")}</button>` : ""}</p>
 ${f.risk ? `<p class="caveat">${esc(f.risk)}</p>` : ""}
 <form id="advisor"><textarea aria-label="询问预测助手" maxlength="300" placeholder="例如，水价调到 1.2 元会怎样？" rows="2" required></textarea><button type="submit" class="solid" title="发送问题">${icon("arrow-up")}</button></form>
 <div id="quick">${["写一段汇报要点", "优先补哪些数据？", "哪些假设影响最大？", "国标公式怎么算？", "查看历史对照", "增长来自哪项？"].map((q) => `<button type="button">${q}</button>`).join("")}</div>
 <div id="advice" aria-live="polite" hidden></div>
 <button type="button" class="link" id="ask-f">在智能对话中继续 ${icon("arrow-right")}</button></article></div>`;
}
function editor(f, save, fillGap = false) {
  const obs = f.plan.observations;
  const el = $("#editor");
  el.innerHTML = `<div class="head"><h2>补充 2026 年业务数据</h2><button data-close aria-label="关闭">×</button></div>
 <p>按相同范围填写两年同期数据，不含深汕特别合作区。本次截至 ${f.plan.cutoff} 月。${f.plan.cutoff < 12 ? "超过截止月的记录会保留，本次不计入。" : ""}选择全年会带入上年数。累计与单月不能重复。水资源填本地供水量，涵养水源填涵养水量。</p>
 <div class="buttons"><a href="/api/forecast/template?excel=true">下载 Excel 模板</a><a href="/api/forecast/template">CSV 模板</a>${button("import-obs", "upload", "导入表格")}<input id="obsfile" hidden type="file" accept=".xlsx,.csv"><small>导入后可预览，保存时替换原记录。</small></div>
 <form id="obsform"><div id="records"></div><button type="button" id="add-row">＋ 增加一行</button>
 <div class="error" role="alert"></div><button class="solid wide">保存并重算</button></form>`;
  function add(o = {}) {
    const div = document.createElement("div");
    div.className = "record";
    const ranges = Object.fromEntries(
      Object.keys(months)
        .slice(1, 11)
        .map((m) => ["1-" + m, "1–" + m + " 月累计"]),
    );
    const used = $$("#records [name=indicator]").map((item) => item.value);
    const name =
      o.indicator ??
      f.missing.find((key) => !used.includes(key)) ??
      f.missing[0];
    const period = o.start
      ? o.start + "-" + o.month
      : (o.month ??
        (f.plan.cutoff === 12
          ? 0
          : f.plan.cutoff === 1
            ? 1
            : "1-" + f.plan.cutoff));
    if (o.start) ranges[period] = o.start + "–" + o.month + " 月累计";

    div.innerHTML = `<label>指标<select name="indicator">${options(Object.fromEntries(Object.entries(units).map(([k, u]) => [k, k + " (" + u + ")"])), name)}</select></label>
 <label>时段<select name="month">${options({ 0: "全年", ...months, ...ranges }, period)}</select></label>
 <label>2025 同期<input name="previous" type="number" min="0" step=".000001" required value="${esc(o.previous ?? "")}"></label>
 <label>2026 观测<input name="current" type="number" min="0" step=".000001" required value="${esc(o.current ?? "")}"></label>
 <label>来源<input name="source" required maxlength="140" value="${esc(o.source ?? "")}" placeholder="表名或出处"></label><button type="button" aria-label="移除记录">${icon("trash")}</button>`;
    const previous = div.querySelector("[name=previous]");
    const indicator = div.querySelector("[name=indicator]");
    const month = div.querySelector("[name=month]");
    function fillAnnual() {
      previous.value =
        month.value === "0"
          ? f.items.find((r) => r.name === indicator.value).quantity
          : "";
    }
    if (o.previous == null) fillAnnual();
    month.onchange = indicator.onchange = () => {
      fillAnnual();
      div.querySelector("[name=current]").value = "";
    };
    div.querySelector("button").onclick = () => div.remove();
    $("#records").append(div);
    return div;
  }
  obs.forEach(add);
  if (!obs.length) add();
  let focus;
  if (fillGap && !f.excluded) {
    const target = f.missing[0];
    const covered = new Set();
    for (const o of obs.filter((o) => o.indicator === target)) {
      for (let m = o.start || o.month || 1; m <= (o.month || 12); m++)
        covered.add(m);
    }
    const first = Array.from({ length: f.plan.cutoff }, (_, i) => i + 1).find(
      (m) => !covered.has(m),
    );
    if (!obs.length) focus = $(".record");
    else if (first) {
      let last = first;
      while (last < f.plan.cutoff && !covered.has(last + 1)) last++;
      focus = add({
        indicator: target,
        ...(first === 1 && last === 12
          ? { month: 0 }
          : { start: first === last ? null : first, month: last }),
      });
    }
  }
  $("#add-row").onclick = () => add().querySelector("select").focus();
  $("#import-obs").onclick = () => $("#obsfile").click();
  $("#obsfile").onchange = async (e) => {
    const fd = new FormData();
    fd.append("file", e.target.files[0]);
    try {
      const data = await api("/api/forecast/import", {
        method: "POST",
        body: fd,
      });
      $("#records").replaceChildren();
      data.forEach(add);
      $("#editor .error").textContent = "";
    } catch (err) {
      $("#editor .error").textContent = err.message;
    }
    e.target.value = "";
  };
  $("#obsform").onsubmit = async (e) => {
    e.preventDefault();
    const data = $$(".record").map((el) => {
      const o = Object.fromEntries(
        [...el.querySelectorAll("select,input")].map((i) => [i.name, i.value]),
      );
      const period = o.month.split("-").map(Number);
      return {
        ...o,
        month: period.at(-1),
        start: period.length === 2 ? period[0] : null,
      };
    });
    await submit(e.target, () => save(data));
  };
  el.showModal();
  if (focus)
    focus
      .querySelector(
        focus.querySelector("[name=previous]").value
          ? "[name=current]"
          : "[name=previous]",
      )
      .focus();
}
export function prediction(report, plan, save, ask) {
  const screen = $("#screen");
  if (!report.can_forecast) {
    screen.innerHTML =
      '<article class="empty"><h2>请切换至深圳市 2025 年送审稿</h2><p>本页使用该报告中的五年历史值和分项数据。其他地区、年度请在报告解读中查看。</p><button data-page="overview">查看报告</button></article>';
    return;
  }
  const url = "/api/reports/" + report.id;
  let revision = 0,
    current = null,
    previous = null,
    controller;
  async function run(p) {
    const request = ++revision;
    controller?.abort();
    controller = new AbortController();
    const signal = controller.signal;
    screen.setAttribute("aria-busy", "true");
    let f;
    try {
      f = await api(url + "/forecast", { ...post(p), signal });
    } catch (e) {
      if (signal.aborted) return;
      throw e;
    } finally {
      if (request === revision) screen.removeAttribute("aria-busy");
    }
    if (request !== revision) return;
    if (current && JSON.stringify(f.plan) !== JSON.stringify(current.plan))
      previous = current;
    current = f;
    save(f.plan);
    screen.innerHTML = body(f, previous);
    const cutoff = $("[name=cutoff]");
    cutoff.onchange = async () => {
      try {
        await run({ ...f.plan, cutoff: +cutoff.value });
      } catch (err) {
        cutoff.value = f.plan.cutoff;
        message(err);
      }
    };
    const adopt = async (patch) => {
      await run({ ...f.plan, ...patch });
      window.scrollTo(0, 0);
    };
    $$("[data-contrast]").forEach(
      (btn) =>
        (btn.onclick = () => adopt(f.comparisons[btn.dataset.contrast].patch)),
    );
    if ($("#revert")) $("#revert").onclick = () => adopt(previous.plan);
    $("#settings-f").onclick = () => config(f, run);
    const saveRows = (observations) => run({ ...f.plan, observations });
    $("#observations").onclick = () => editor(f, saveRows);
    if ($("#fill-gap"))
      $("#fill-gap").onclick = () => editor(f, saveRows, true);
    $("#download-f").onclick = async () => {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(
        await api(url + "/forecast?download=true", post(f.plan), true),
      );
      link.download = "深圳市2027年GEP预测简报.docx";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    };
    const refresh = $("#fetch-weather");
    if (refresh)
      refresh.onclick = async () => {
        refresh.disabled = true;
        try {
          const data = await api("/api/forecast/weather", {
            ...post({}),
            signal,
          });
          if (request !== revision) return;
          if (data.version === f.weather.sha256)
            return message("气象数据与当前记录一致");
          await run({ ...f.plan, version: data.version });
          message("已更新气象资料并重新计算");
        } catch (err) {
          if (!signal.aborted) message(err);
        } finally {
          refresh.disabled = false;
        }
      };
    const field = $("#advisor textarea"),
      panel = $("#advice");
    let lastQuestion = "",
      pending = false;
    $("#ask-f").onclick = () =>
      ask("2027 年 GEP 预测，" + (lastQuestion || "请解释当前方案的主要变化"));
    $$("#quick button").forEach(
      (btn) =>
        (btn.onclick = () => {
          if (!pending) {
            field.value = btn.textContent;
            $("#advisor").requestSubmit();
          }
        }),
    );
    field.onkeydown = (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        $("#advisor").requestSubmit();
      }
    };
    $("#advisor").onsubmit = async (e) => {
      e.preventDefault();
      const question = field.value.trim();
      if (!question || pending) return;
      pending = true;
      lastQuestion = "";
      panel.hidden = false;
      panel.textContent = "正在核对数据和计算结果…";
      const controls = $$("#advisor button,#quick button");
      controls.forEach((b) => (b.disabled = true));
      try {
        const data = await api(url + "/ask", {
          ...post({ question, forecast_only: true, plan: f.plan }),
          signal,
        });
        if (request !== revision) return;
        const proposal = data.forecast;
        const changed =
          JSON.stringify(proposal.plan) !== JSON.stringify(f.plan);
        lastQuestion = changed ? "" : question;
        field.value = "";
        panel.innerHTML = `<strong>${esc(question)}</strong>${
          changed
            ? `<div class="trial"><small>试算结果 · 尚未应用</small><b>${num(proposal.central)} 亿元</b>较当前 ${signed(+proposal.central - f.central)} 亿元
       <button class="solid" type="button" id="apply-trial">采用本次条件</button></div>`
            : ""
        }
       <div class="advice-text">${esc(data.answer)}</div><button class="link" type="button" id="copy-advice">${icon("copy")}复制回答</button>`;
        if (changed) $("#apply-trial").onclick = () => adopt(proposal.plan);
        $("#copy-advice").onclick = async () => {
          await navigator.clipboard.writeText(data.answer);
          message("已复制回答");
        };
        if (panel.getBoundingClientRect().top > innerHeight - 160)
          panel.scrollIntoView({ block: "start" });
      } catch (err) {
        if (!signal.aborted) panel.textContent = err.message;
      } finally {
        pending = false;
        controls.forEach((b) => (b.disabled = false));
      }
    };
  }
  screen.innerHTML = "正在核对历史资料和填报数据…";
  run(plan).catch((err) => {
    if (revision === 1) {
      screen.innerHTML =
        '<article class="empty">' +
        esc(err.message) +
        ' <button id="restore">恢复默认</button></article>';
      $("#restore").onclick = () => run({});
    }
  });
  return () => {
    revision++;
    controller?.abort();
    screen.removeAttribute("aria-busy");
  };
}
