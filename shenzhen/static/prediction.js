import { $, $$, esc, num, diff, post, api, message, icon } from "./ui.js";

const units = {
  农林牧渔产品: "亿元",
  水资源: "万立方米",
  调节气候: "亿千瓦时",
  旅游休闲服务: "亿元",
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
 <div>较 2026 年估计值 ${diff(f.change)}</div>
 <div class="range">${Object.entries(cases)
   .map(([k, name]) => `<div>${name}<b>${num(f[k])}</b></div>`)
   .join("")}</div></div>`;
}
function chart(f) {
  const min = Math.min(f.low, f.base, f.now),
    max = Math.max(f.high, f.base, f.now);
  const y = (v) => 160 - ((v - min) * 116) / Math.max(0.01, max - min);
  const before = y(f.base),
    now = y(f.now),
    end = y(f.central);
  return `<div class="fan"><strong>年度变化</strong><small>亿元 · 阴影为情景范围</small>
 <svg viewBox="0 0 400 206" role="img" aria-label="2025 报告 ${f.base}，2026 估计 ${f.now}，2027 基准情景 ${f.central}">
 ${[44, 102, 160].map((v) => `<path d="M20 ${v}h360" stroke="#e4ece9" stroke-dasharray="4 4"/>`).join("")}
 <path d="M194 ${now}L340 ${y(f.high)}V${y(f.low)}Z" fill="#bde9d9"/>
 <path d="M48 ${before}L194 ${now}L340 ${end}" stroke="#12836e" stroke-dasharray="5 4" stroke-width="2" fill="none"/>
 ${[
   [48, before, f.base, "2025 报告"],
   [194, now, f.now, "2026 估计"],
   [340, end, f.central, "2027 基准"],
 ]
   .map(
     ([x, v, a, label]) =>
       `<circle cx="${x}" cy="${v}" r="5" fill="#fff" stroke="#0a8068" stroke-width="3"/><text x="${x}" y="${v - 13}">${num(a)}</text><text x="${x}" y="194" fill="#65807a">${label}</text>`,
   )
   .join("")}</svg></div>`;
}
function config(p) {
  const input = (key, label, max, step = ".01", min = 0) =>
    `<label>${label}<input type="number" name="${key}" step="${step}" min="${min}" max="${max}" value="${p[key] ?? ""}" ${key === "electricity" ? 'placeholder="按基期反推"' : "required"}></label>`;
  return `<form id="assumptions"><h2>${icon("sliders-horizontal")}情景设置</h2>
 <label>2026 年观测截止月<select name="cutoff">${options(months, p.cutoff)}</select></label>
 <div class="input-pair">${input("persistence", "增速延续率 %", 100)}${input("spread", "浮动 ± 百分点", 30)}</div>
 ${input("response", "代理响应系数 %", 100)}
 <div class="input-pair">${input("price", "水价 元/m³", 100, ".0001", 0.0001)}${input("electricity", "电价 元/kWh", 10, ".000001", 0.000001)}</div>
 <label><input type="checkbox" name="satellite" ${p.satellite ? "checked" : ""}>玄女 · 12 月影像</label><small id="sat-note" ${p.cutoff == 12 ? "hidden" : ""}>当前截止月早于 12 月，不使用卫星影像。</small>
 <label><input type="checkbox" name="climate" ${p.climate ? "checked" : ""}>ERA5 · 气象代理</label>
 <div class="buttons"><button class="solid">应用并重算</button><button type="button" id="reset-plan">重置参数</button></div>
 <small id="dirty" hidden>先应用修改，再导出或提问。</small></form>`;
}
function sources(f) {
  const s = f.satellite,
    m = f.weather;
  return `<article class="evidence"><h2>推演依据</h2><p>${f.method}</p>
 ${f.items
   .map(
     (
       r,
     ) => `<details><summary>${r.name} · ${r.kind}　${r.formula.split(" · ")[0]}</summary>
 <p>${esc(r.source)} · ${esc(r.reference)}<br>${r.detail}<br>${r.formula}<br>2025 原量 ${r.quantity} → 2026 估计 ${r.quantities.now} → 2027 基准 ${r.quantities.central} ${r.unit}</p></details>`,
   )
   .join("")}
 ${s ? `<details><summary>玄女地球 · 两期可比像元 ${num((s.valid / s.footprint) * 100)}%</summary><p>Sentinel-2 L2A · ${s.dates.join(" / ")}，WorldCover 2021 掩膜。玄女 5 m 模型，20 m 分析像元。分项掩膜覆盖不足 50% 时停用代理。</p><code>模型 SHA-256 ${s.model_sha256}</code><code>网格 SHA-256 ${s.sha256}</code></details>` : ""}
 ${
   m
     ? `<details><summary>Open-Meteo · ERA5 逐月参考蒸散量</summary>
 <p>格点 ${m.point.join("°N / ")}°E · 北京时间日值求和 · mm　<a target="_blank" rel="noopener noreferrer" href="${esc(m.url)}">查询原始数据 ↗</a></p>
 <div class="scroll"><table><thead><tr><th>月份</th><th>2025</th><th>2026</th></tr></thead><tbody>${Object.keys(
   months,
 )
   .slice(0, Math.min(11, f.plan.cutoff))
   .map(
     (i) =>
       `<tr><td>${i} 月</td>${[2025, 2026].map((y) => `<td>${m.monthly[y + "-" + i.padStart(2, "0")]}</td>`).join("")}</tr>`,
   )
   .join("")}</tbody></table></div><code>SHA-256 ${m.sha256}</code></details>`
     : ""
 }
 <p><a target="_blank" rel="noopener noreferrer" href="${f.price_url}">深圳市水务局 · 默认原水价参考 ↗</a></p>
 ${f.warnings.map((w) => `<p>${w}</p>`).join("")}</article>`;
}
function body(f) {
  return `<div class="head forecast-title"><div><h1>深圳市 2027 年 GEP 预测</h1><small>不含深汕特别合作区　·　观测截至 2026 年 ${f.plan.cutoff} 月</small></div>
 <div class="buttons">${f.satellite ? button("project-map", "map-pinned", "预测分布") : ""}${button("ask-f", "messages-square", "问助手")}${button("download-f", "download", "导出预测")}</div></div>
 <div class="forecast-grid"><div>
 <article class="outlook">${summary(f)}${chart(f)}</article>
 <div class="weights"><div>按 2025 年分项价值计</div><span>观测驱动 <b>${f.coverage.observed}%</b></span><span>代理驱动 <b>${f.coverage.proxy}%</b></span><span>无变化信号 <b>${f.coverage.fixed}%</b></span></div>
 <article class="breakdown"><div class="head"><h2>价值分解</h2><small>单位 · 亿元</small></div>
 <div class="scroll"><table><thead><tr><th>分项</th><th>2025 报告</th><th>2026 估计</th><th>保守</th><th>基准</th><th>积极</th></tr></thead><tbody>
 ${[...f.items, { name: "其他分项", kind: "持平", ...Object.fromEntries(["base", "now", ...Object.keys(cases)].map((k) => [k, f.fixed])) }, { name: "总值", ...f }].map((r) => `<tr><td>${r.name} ${r.kind ? `<em>${r.kind}</em>` : ""}</td>${["base", "now", ...Object.keys(cases)].map((k) => `<td title="${r[k]}">${num(r[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
 <small>总值按未舍入数据合计。悬停可查看四位小数。</small></article>
 <div class="warning">${f.notice}
 ${f.warnings.some((w) => w.includes("方向相反")) ? "上一期两项面积代理与报告价值变化方向不一致，建议关闭玄女对照，并优先录入实测。" : ""}</div>
 ${sources(f)}
 </div><div><article class="inputs">
 <h2>${icon("database")}观测数据</h2>
 <p>${f.plan.observations.length ? "录入 " + f.plan.observations.length + " 条，本次采用 " + f.plan.observations.filter((o) => (o.month || 12) <= f.plan.cutoff).length + " 条" : "尚未录入同口径观测"}</p>
 ${button("observations", "plus", "录入或导入观测")}
 ${button("fetch-weather", "refresh-cw", "联网核验气象数据")}
 <small>仅查询固定公开气象接口，不发送报告内容。</small>
 ${config(f.plan)}</article></div></div>`;
}
function editor(f, save) {
  const obs = f.plan.observations;
  const el = $("#editor");
  el.innerHTML = `<div class="head"><h2>录入 2026 年观测</h2><button data-close aria-label="关闭">×</button></div>
 <p>深圳市，不含深汕特别合作区。按同口径填写单月或全年数值。手动选择全年时自动填入报告基期量。缺月按 2025 年同期补齐，同一指标的全年与月度记录不能混用。</p>
 <div class="buttons"><a href="/api/forecast/template">下载 CSV 模板</a>${button("import-obs", "upload", "从 CSV 替换")}<input id="obsfile" hidden type="file" accept=".csv"></div>
 <form id="obsform"><div id="records"></div><button type="button" id="add-row">＋ 增加一行</button>
 <div class="error" role="alert"></div><button class="solid wide">保存并重算</button></form>`;
  function add(o = {}) {
    const div = document.createElement("div");
    div.className = "record";
    div.innerHTML = `<label>指标<select name="indicator">${options(Object.fromEntries(Object.entries(units).map(([k, u]) => [k, k + " (" + u + ")"])), o.indicator)}</select></label>
 <label>月份<select name="month">${options({ 0: "全年", ...months }, o.month)}</select></label>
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
    if (!o.indicator) fillAnnual();
    month.onchange = indicator.onchange = fillAnnual;
    div.querySelector("button").onclick = () => div.remove();
    $("#records").append(div);
  }
  (obs.length ? obs : [{}]).forEach(add);
  $("#add-row").onclick = () => add();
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
    const data = $$(".record").map((el) =>
      Object.fromEntries(
        [...el.querySelectorAll("select,input")].map((i) => [
          i.name,
          i.name === "month" ? +i.value : i.value,
        ]),
      ),
    );
    try {
      await save(data);
      el.close();
    } catch (err) {
      $("#editor .error").textContent = err.message;
    }
  };
  el.showModal();
}
export function prediction(report, plan, save, ask) {
  const screen = $("#screen");
  if (!report.can_forecast) {
    screen.innerHTML =
      '<article class="empty">当前仅支持深圳市 2025 年参考报告。请在报告库中切换，避免混用区域和年份。</article>';
    return;
  }
  const url = "/api/reports/" + report.id + "/forecast";
  let revision = 0;
  async function run(p) {
    const request = ++revision;
    const f = await api(url, post(p));
    if (request !== revision) return;
    save(f.plan);
    screen.innerHTML = body(f);
    const form = $("#assumptions");
    function params() {
      return {
        ...f.plan,
        ...Object.fromEntries(new FormData(form)),
        electricity: form.elements.electricity.value || null,
        climate: form.elements.climate.checked,
        satellite: form.elements.satellite.checked,
      };
    }
    form.oninput = () => {
      $("#sat-note").hidden = form.elements.cutoff.value === "12";
      $("#dirty").hidden = false;
      if ($("#project-map")) $("#project-map").disabled = true;
      $("#ask-f").disabled = $("#download-f").disabled = true;
    };
    form.onsubmit = (e) => {
      e.preventDefault();
      run(params());
    };
    $("#reset-plan").onclick = () => run({ observations: f.plan.observations });
    $("#ask-f").onclick = () => ask("解释当前 2027 年 GEP 预测的公式和来源");
    $("#download-f").onclick = async () => {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(
        await api(url + "?download=true", post(f.plan), true),
      );
      link.download = "深圳市2027年GEP情景预测.docx";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    };
    $("#observations").onclick = () =>
      editor(f, (observations) => run({ ...params(), observations }));
    $("#fetch-weather").onclick = async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const data = await api("/api/forecast/weather", post({}));
        if (request !== revision) return;
        await run({ ...params(), climate: true, version: data.version });
        message(
          data.version === f.weather?.sha256
            ? "气象数据与当前快照一致"
            : "已加载核验后的公开气象数据",
        );
      } finally {
        btn.disabled = false;
      }
    };
  }
  screen.innerHTML = "正在核验观测与基期…";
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
  };
}
