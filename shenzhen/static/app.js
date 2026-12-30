import { chatFiles, userMessage } from "./attachments.js";
import { renderReply, suggestions, copyReply } from "./replies.js";
import { drawMap } from "./map.js";
import { $, $$, esc, num, diff, post, api, message, icon } from "./ui.js";
import { prediction, summary } from "./prediction.js";
$$("[data-icon]").forEach((el) => (el.outerHTML = icon(el.dataset.icon)));
const groups = ["物质产品", "调节服务", "文化旅游服务"];
const landing = new URLSearchParams(location.search).get("view");
let workspace,
  page = ["overview", "compare", "map", "prediction"].includes(landing)
    ? landing
    : "chat",
  report,
  projectedMap,
  result,
  settings,
  dispose,
  group = "",
  layer = 0,
  seq = 0;
const at = (path = "") => "/api/reports/" + report.id + path;
async function refresh(id, uploaded = false) {
  const { reports, online, workspace: owner } = await api("/api/reports");
  workspace = owner;
  $("#remote").hidden = !online;
  const select = $("#library");
  select.replaceChildren(
    ...reports.map(
      (r) => new Option(r.region + " · " + r.year + " 年  /  " + r.title, r.id),
    ),
  );
  $(".report-picker").hidden = $("#export").hidden = !reports.length;
  if (!reports.length) {
    ++seq;
    stop();
    report = null;
    plan = {};
    active = null;
    attachments.clear();
    field.value = "";
    threads = read("threads", []);
    if (uploaded) page = "overview";
    render();
    return;
  }
  try {
    id ??= localStorage.getItem("sz:" + workspace + ":selected");
  } catch {}
  select.value = reports.some((r) => r.id === id) ? id : reports[0].id;
  await load(select.value, uploaded);
}
async function load(id, showOverview = false) {
  stop();
  const req = ++seq;
  const data = await api("/api/reports/" + id);
  const options = {
    use_ledger: data.has_ledger,
    price: "1.06",
    sensitivity: "1",
  };
  const calc = await api("/api/reports/" + id + "/estimate", post(options));
  if (req !== seq) return;
  projectedMap = null;
  report = data;
  try {
    localStorage.setItem("sz:" + workspace + ":selected", id);
  } catch {}
  result = calc;
  settings = options;
  attachments.clear();
  threads = read("threads", []);
  active = null;
  plan = read("plan", {});
  $("#question textarea").value = "";
  $("#consent").hidden = true;
  $("#remote input").checked = false;
  if (showOverview) page = "overview";
  group = "";
  layer = 0;
  render();
}
async function recalc(options) {
  const req = ++seq;
  const data = await api(at("/estimate"), post(options));
  if (req !== seq) return;
  result = data;
  settings = options;
  const expanded = $(".recalc details")?.open;
  render();
  if (expanded && $(".recalc details")) $(".recalc details").open = true;
}
function head(title, extra = "") {
  return '<div class="head"><h2>' + title + "</h2>" + extra + "</div>";
}
function table(headers, rows) {
  return (
    '<div class="scroll"><table><thead><tr>' +
    headers.map((h) => "<th>" + h + "</th>").join("") +
    "</tr></thead><tbody>" +
    rows.join("") +
    "</tbody></table></div>"
  );
}
const tr = (cells, cls = "") =>
  '<tr class="' +
  cls +
  '">' +
  cells.map((v) => "<td>" + v + "</td>").join("") +
  "</tr>";
const item = (name) => report.rows.find((r) => r.name === name);
function hero() {
  const total = item("GEP");
  const share = (r) =>
    r?.share ??
    (r && +total?.value > 0 ? num((100 * r.value) / total.value) : null);
  const series = groups.map(item);
  const waves = Array.from(
    { length: 22 },
    (_, i) =>
      '<path d="M 0 ' +
      (104 + i * 4) +
      " C 120 " +
      (85 - i * 3) +
      ",170 " +
      (190 - i * 5) +
      ",260 " +
      (65 + i * 2) +
      " S 380 " +
      (20 + i * 4) +
      ",450 " +
      (6 + i * 4) +
      '"/>',
  ).join("");
  return (
    '<article class="hero"><svg class="waves" viewBox="0 0 450 200" fill="none" stroke="currentColor">' +
    waves +
    '</svg><span>生态产品总值 · GEP</span><div class="big">' +
    num(total?.value) +
    ' <small>亿元</small></div><div class="context">' +
    (total?.growth ? "同比 " + diff(total.growth) + "　" : "") +
    esc(report.scope) +
    '</div><div class="track">' +
    series
      .map(
        (r, i) =>
          '<i class="c' +
          i +
          '" style="width:' +
          Math.min(100, Number(share(r)) || 0) +
          '%"></i>',
      )
      .join("") +
    '</div><div class="legend">' +
    series
      .map(
        (r, i) =>
          '<div><span><i class="c' +
          i +
          '"></i>' +
          groups[i] +
          "</span><strong>" +
          num(r?.value) +
          "</strong><small>" +
          (share(r) != null ? esc(share(r)) + "%" : "—") +
          "</small></div>",
      )
      .join("") +
    "</div></article>"
  );
}
function indicators() {
  const rows = report.rows.filter(
    (r) => r.name !== "GEP" && (!group || r.group === group),
  );
  const simple = rows.filter(
    (r) => !r.parent && (group ? r.name !== group : groups.includes(r.name)),
  );
  const main = simple.length ? simple : rows.filter((r) => !r.parent);
  return `<article class="indicators">${head("价值构成", "<small>单位 · 亿元</small>")}
 <div class="tabs">${["", ...groups].map((g) => `<button data-group="${g}" class="${g === group ? "active" : ""}">${g || "三类合计"}</button>`).join("")}</div>
 ${table(
   ["项目", "价值", "同比", "占总值"],
   main.map((r) =>
     tr([
       esc(r.name),
       "<b>" + esc(r.value) + "</b>",
       diff(r.growth),
       r.share ? esc(r.share) + "%" : "—",
     ]),
   ),
 )}
 <details class="more"><summary>查看${group || "全部"}明细及出处</summary>
 ${table(
   ["指标", "实物量", "价值", "同比", "出处"],
   rows.map((r) =>
     tr([
       esc((r.parent ? r.parent + " · " : "") + r.name),
       esc(r.physical || "—"),
       esc(r.value),
       diff(r.growth),
       esc(r.source),
     ]),
   ),
 )}
 </details></article>`;
}
function ranks() {
  let areas = report.districts;
  if (!areas.length) return "";
  const ranked = areas
    .filter((a) => !a.excluded)
    .sort((a, b) => b.values[3] - a.values[3]);
  return (
    "<article>" +
    head("各区 GEP 排名", "<small>亿元</small>") +
    ranked
      .map(
        (a, i) =>
          '<div class="rank"><small>' +
          String(i + 1).padStart(2, "0") +
          "</small>" +
          esc(a.name) +
          '<i><s style="width:' +
          (100 * a.values[3]) / ranked[0].values[3] +
          '%"></s></i><b>' +
          esc(a.values[3]) +
          "</b></div>",
      )
      .join("") +
    "<p>" +
    areas
      .filter((a) => a.excluded)
      .map((a) => esc(a.name) + " " + esc(a.values[3]) + " 亿元，仅作对照。")
      .join("") +
    "</p><details><summary>查看分区明细与同比</summary>" +
    table(
      ["地区", "物质产品", "调节服务", "文化旅游", "GEP"],
      areas.map((a) =>
        tr([
          esc(a.name),
          ...a.values.map((v, i) => esc(v) + "<br>" + diff(a.growth[i])),
        ]),
      ),
    ) +
    "</details></article>"
  );
}
function highlights() {
  const totals = groups.map(item).filter((r) => r?.value);
  const largest = totals.sort((a, b) => Number(b.value) - Number(a.value))[0];
  const areas = report.districts.filter((r) => !r.excluded);
  const rising = areas.filter((a) => Number(a.growth[3]) > 0);
  const facts = [];
  const last = report.extra["上年GEP"]?.[0];
  const increment = report.extra["年度增量"]?.[0];
  if (last && increment)
    facts.push([
      "年度变化",
      `上年为 ${esc(last)}，今年增加 <b>${esc(increment)}</b>。`,
    ]);
  if (largest && totals.length === 3)
    facts.push([
      "主要来源",
      `<b>${esc(largest.name)}</b>占比最高，价值 ${num(largest.value)} 亿元。`,
    ]);
  if (areas.length && areas.every((a) => a.growth[3] != null))
    facts.push([
      "区域表现",
      `纳入核算的 ${areas.length} 个地区中，<b>${rising.length} 个</b>较上年增长。`,
    ]);
  if (!facts.length)
    facts.push([
      "已读取",
      `共识别 ${report.rows.length} 项数据，可展开分项核对原文。`,
    ]);
  return `<article class="readout"><h2>报告要点</h2>${facts.map(([k, v]) => `<div><span>${k}</span><p>${v}</p></div>`).join("")}
 <div class="buttons"><button class="link" data-page="compare">对比推算结果 ${icon("arrow-right")}</button>${report.can_forecast ? '<button class="link" data-page="prediction">查看年度预测 ' + icon("arrow-right") + "</button>" : ""}</div></article>`;
}
function notes() {
  const critical = report.warnings.filter(
    (w) =>
      w.includes("未识别") ||
      w.includes("与报告总值") ||
      (/相差/.test(w) &&
        Math.abs(Number(w.match(/相差 ([+\-]?[\d.]+)/)?.[1])) >= 0.01),
  );
  const info = report.warnings.filter((w) => !critical.includes(w));
  const source = report.extra["核算依据"];
  return `${critical.map((w) => `<p class="warning">${esc(w)}</p>`).join("")}
 ${info.length || source ? `<details class="footnote"><summary>查看核算说明</summary>${source ? `<p>${esc(source[0])}（${esc(source[1])}）</p>` : ""}${info.map((w) => `<p>${esc(w)}</p>`).join("")}</details>` : ""}`;
}
const key = () =>
  '<div class="keys">' +
  (layer !== 2 ? '<span><i class="farm"></i>农林牧渔产品</span>' : "") +
  (layer !== 1 ? '<span><i class="water"></i>水资源</span>' : "") +
  "</div>";
function preview() {
  return result.available
    ? '<article class="preview">' +
        head(
          "产品价值分布",
          '<button class="link" data-page="map">展开地图 ↗</button>',
        ) +
        '<canvas aria-label="物质产品空间分布"></canvas><div class="head">' +
        key() +
        "<small>" +
        result.mode +
        "</small></div></article>"
    : '<article class="empty">' +
        head("产品价值分布") +
        "<p>" +
        esc(result.notice) +
        '</p><button data-page="compare">查看数据要求 →</button></article>';
}
function overview() {
  return `<div class="grid">${hero()}${highlights()}</div>${notes()}
 <div class="grid details"><aside>${indicators()}${result.available ? preview() : ""}</aside>${ranks() || "<article><h2>分区情况</h2><p>这份报告未提取到可比较的分区数据。</p></article>"}</div>`;
}
function sources() {
  return `<article>${head("使用本地清单")}
 <p>如有各地块的产量和单价，可直接导入，按清单重新计算。</p>
 <div class="buttons"><a href="${at("/template")}">下载模板</a><button id="csv">导入清单</button>
 <input type="file" hidden id="file" accept=".csv">${report.has_ledger ? '<button id="drop">移除清单</button>' : ""}</div>
 <details class="more"><summary>填写说明</summary><p>范围填「${esc(report.scope)}」。两类产品均需填写，同类地块编号不能重复。价格按元填，水量按立方米填。坐标采用 GCJ-02 经纬度。上传 CSV 会替换现有清单。</p></details></article>`;
}
function compare() {
  const r = result,
    m = r.metrics;
  const toggle = report.has_ledger
    ? `<div class="tabs methods"><button data-mode="grid" class="${settings.use_ledger ? "" : "active"}">卫星影像估算</button><button data-mode="ledger" class="${settings.use_ledger ? "active" : ""}">按清单计算</button></div>`
    : "";
  if (!r.available)
    return (
      toggle +
      `<div class="grid"><article><h2>需要补充数据</h2><p>${esc(r.notice)}</p></article>${sources()}</div>`
    );
  const total = r.rows[3],
    lead = r.rows
      .slice(0, 2)
      .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))[0];
  const controls = settings.use_ledger
    ? `<article>${head("已使用的清单")}<p>共 ${m.records} 条记录，来源为 ${m.sources.map(esc).join("、")}。</p></article>`
    : `<article class="recalc"><details><summary>调整水价和影像影响</summary><form id="params">
 <label>原水单价（元/立方米）<input name="price" type="number" min="0" max="100" step="0.0001" required value="${esc(settings.price)}"></label>
 <label>面积变化影响倍数<input name="sensitivity" type="number" min="0" max="2" step="0.001" required value="${esc(settings.sensitivity)}"></label>
 <small>填 1 表示产品数量与面积同比例变化，填 0 表示沿用上年数量。</small>
 <div class="buttons"><button class="solid">重新推算</button><button type="button" id="reset">恢复默认</button></div></form></details></article>`;
  const method = settings.use_ledger
    ? "按上传清单中的数量和单价计算。"
    : "玄女根据耕地植被和内陆水面变化估算产品价值。面积变化不一定代表实际产量变化。";
  const detail = settings.use_ledger
    ? ""
    : `<details class="more"><summary>查看影像和计算过程</summary>
 ${table(
   ["面积（平方公里）", "2024 年末", "2025 年末", "变化"],
   m.factors.map((f, i) =>
     tr([
       i ? "内陆水面" : "耕地植被",
       num(f.before),
       num(f.after),
       diff(f.change),
     ]),
   ),
 )}
 <p>根据报告同比倒算上年价值，按面积变化的 ${esc(m.sensitivity)} 倍调整数量。估计供水量 ${num(m.water_volume.value)} 万立方米，报告为 ${num(m.water_volume.baseline)} 万立方米。水价采用 ${esc(m.price)} 元/立方米。</p>
 <small>影像日期 ${m.dates.join(" / ")}　<a target="_blank" rel="noopener noreferrer" href="${m.price_url}">原水价格依据 ↗</a></small></details>`;
  return (
    toggle +
    `<div class="grid estimate-grid"><aside><article>
 ${head(settings.use_ledger ? "清单推算结果" : "玄女影像推算结果", '<button class="link" data-page="map">查看分布 ↗</button>')}
 <div class="big">${num(total.value)} <small>亿元</small></div>
 <p>报告总值 ${num(total.baseline)} 亿元，相差 ${diff(numSigned(total.delta), " 亿元")}（${diff(total.percent)}）。</p>
 ${table(
   ["项目", "报告值", "推算值", "相差（亿元）"],
   r.rows.map((a) =>
     tr(
       [
         esc(a.name),
         num(a.baseline),
         num(a.value),
         diff(numSigned(a.delta), ""),
       ],
       a.name === "GEP" ? "subtotal" : "",
     ),
   ),
 )}
 ${detail}</article></aside><aside>
 <article class="why">${head("差额从哪里来")}
 <p>${Number(lead.delta) ? `差额最大的产品是 <b>${esc(lead.name)}</b>，比报告${lead.delta > 0 ? "高" : "低"} ${num(Math.abs(lead.delta))} 亿元。` : "两类产品与报告一致。"}调节服务和文化旅游服务沿用报告值。</p><small>${method}仅供比对，正式核算以核定数据为准。</small></article>
 ${controls}${sources()}</aside></div>`
  );
}
const numSigned = (v) =>
  Number(v).toFixed(Math.abs(v) > 0 && Math.abs(v) < 0.01 ? 4 : 2);
function mapPage() {
  const data = projectedMap || result;
  if (!data.available)
    return (
      "<article><p>" +
      esc(data.notice) +
      '</p><button data-page="compare">查看推算</button></article>'
    );
  const m = data.metrics;
  return (
    (report.can_forecast
      ? `<div class="map-switch buttons"><button data-page="map" class="${projectedMap ? "" : "solid"}">2025 推算</button>${plan.cutoff < 12 || plan.satellite === false ? "<small>查看 2027 分布需选用 12 月影像</small>" : `<button id="project-map" class="${projectedMap ? "solid" : ""}">2027 基准情景</button>`}<button data-page="prediction">预测设置 ↗</button></div>`
      : "") +
    '<article class="atlas">' +
    head(
      `<span>${["物质产品合计", "农林牧渔产品", "水资源"][layer]}</span> <b class="map-amount">${num(data.rows[layer ? layer - 1 : 2].value)} 亿元</b>`,
      '<div class="tabs">' +
        ["全部产品", "农林牧渔产品", "水资源"]
          .map(
            (s, i) =>
              '<button class="' +
              (i === layer ? "active" : "") +
              '" data-layer="' +
              i +
              '">' +
              s +
              "</button>",
          )
          .join("") +
        "</div>",
    ) +
    '<div class="mapbox"><canvas aria-label="产品价值网格，可缩放拖动"></canvas><div class="tooltip" hidden></div><div class="tools"><button data-zoom="1.5">＋</button><button data-zoom=".67">−</button><button data-zoom="0">复位</button></div><details class="float" open><summary>' +
    (projectedMap ? "预测" : "报告") +
    "服务价值 · 亿元</summary>" +
    groups
      .slice(1)
      .map(
        (k) =>
          "<p>" +
          k +
          "　<b>" +
          esc(projectedMap?.services[k] ?? item(k)?.value) +
          "</b></p>",
      )
      .join("") +
    '<small>仅供对照，未分配到网格</small></details><div class="mapkey">' +
    key() +
    `<small>同色越深，价值越高</small></div></div><div class="map-footer">
 <div><p>${projectedMap ? "按 2026 年末的分布展示预测金额，未预测地表变化。" : m.dates ? "根据玄女影像分配产品价值。" : "根据清单地点显示产品价值。"}点选色块可查看金额。</p>
 <details><summary>地图说明</summary><small>${m.dates ? "每格约 320 米见方。空白处无可用分配依据。" : ""}${report.region === "深圳市" ? "区界参考阿里云 DataV，龙岗区与大鹏新区共用外边界。" : ""}各颜色分别比较深浅。</small></details></div>
 <button id="savegrid">${icon("download")}导出当前分项</button></div></article>`
  );
}
function reportActions() {
  return `<div class="report-actions"><button class="solid" id="add">${icon("plus")}添加报告</button>${report && !report.reference ? `<button id="remove">${icon("trash")}删除当前报告</button>` : ""}</div>`;
}
function render() {
  dispose?.();
  dispose = null;
  document.body.classList.toggle("talk", page === "chat");
  $("#screen").hidden = page === "chat";
  $("#chat").hidden = page !== "chat";
  if (page !== "map") projectedMap = null;
  $("#crumb").textContent = $("nav [data-page=" + page + "]")
    .textContent.replace("2027", "")
    .trim();
  document.body.classList.toggle(
    "future",
    page === "prediction" || !!projectedMap,
  );
  paintThreads();
  $$("nav button").forEach((el) =>
    el.classList.toggle("active", el.dataset.page === page),
  );
  if (page === "chat") {
    $("#screen").replaceChildren();
    paintChat();
    return;
  }
  if (!report) {
    $("#screen").innerHTML =
      page === "overview"
        ? `<article class="empty"><h2>报告解读</h2><p>尚未添加核算报告。按地区和年份归档后，可查看指标、推算结果和地图。</p>${reportActions()}</article>`
        : '<article class="empty"><h2>还没有核算报告</h2><p>请先在报告解读中建立报告库。</p><button data-page="overview">前往报告解读</button></article>';
    return;
  }
  if (page === "prediction") {
    const id = report.id;
    dispose = prediction(
      report,
      plan,
      (updated) => {
        if (id === report?.id) savePlan(updated);
      },
      (question) => {
        if (pending) return message("请先停止正在进行的查询");
        openThread(null);
        askNow(question);
      },
    );
    return;
  }
  $("#screen").innerHTML =
    '<div class="title"><h1>' +
    esc(report.region) +
    " " +
    (projectedMap ? 2027 : report.year) +
    " 年" +
    { overview: "生态产品总值", compare: "GEP 推算", map: "价值分布" }[page] +
    '</h1><span class="badge">' +
    (projectedMap ? "研究情景" : esc(report.edition)) +
    "</span>" +
    (page === "overview" ? reportActions() : "") +
    "</div>" +
    { overview, compare, map: mapPage }[page]();
  const canvas = $("canvas");
  if (canvas)
    dispose = drawMap(
      canvas,
      (projectedMap || result).points,
      layer,
      report.region === "深圳市",
      page === "overview",
    );
  if ($("#params"))
    $("#params").onsubmit = (e) => {
      e.preventDefault();
      recalc({ ...settings, ...Object.fromEntries(new FormData(e.target)) });
    };
  if ($("#file"))
    $("#file").onchange = async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const form = new FormData();
      form.append("file", file);
      const id = report.id;
      const info = await api(at("/ledger"), { method: "POST", body: form });
      if (id !== report?.id) return;
      report.has_ledger = true;
      await recalc({ ...settings, use_ledger: true });
      message("已载入 " + info.count + " 条量价记录");
    };
}
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  const d = btn.dataset;
  if (d.page && workspace) {
    document.body.classList.remove("drawer");
    projectedMap = null;
    page = d.page;
    layer = 0;
    render();
    window.scrollTo(0, 0);
  }
  if (d.group !== undefined) {
    group = d.group;
    render();
  }
  if (d.layer !== undefined) {
    layer = +d.layer;
    render();
  }
  if (d.mode) recalc({ ...settings, use_ledger: d.mode === "ledger" });
  if (d.close !== undefined) btn.closest("dialog").close();
  if (btn.id === "add" && page === "overview") $("#upload").showModal();
  if (btn.id === "csv") $("#file").click();
  if (btn.id === "reset")
    recalc({ use_ledger: false, sensitivity: "1", price: "1.06" });
  if (btn.id === "drop" && confirm("移除此报告的量价清单？")) {
    await api(at("/ledger"), { method: "DELETE" });
    report.has_ledger = false;
    await recalc({ ...settings, use_ledger: false });
  }
  if (btn.id === "remove" && confirm("删除当前导入报告及其清单？")) {
    await api(at(), { method: "DELETE" });
    write("threads", []);
    write("plan", {});
    await refresh(undefined, true);
  }
  if (btn.id === "project-map") {
    if (plan.cutoff < 12 || plan.satellite === false) {
      message("要查看预测分布，请在年度预测中选择 12 月并启用卫星影像。");
      return;
    }
    const data = await api(at("/forecast?spatial=true"), post(plan));
    if (!btn.isConnected) return;
    page = "map";
    layer = 0;
    projectedMap = data;
    render();
    window.scrollTo(0, 0);
  }
  if (btn.id === "savegrid") {
    const data = projectedMap || result;
    const columns = layer ? [layer + 1] : [2, 3];
    const rows = [
      [
        "经度 GCJ-02",
        "纬度 GCJ-02",
        ...columns.map((i) =>
          i === 2 ? "农林牧渔产品（元）" : "水资源（元）",
        ),
      ],
    ];
    for (const p of data.points)
      if (columns.some((i) => p[i]))
        rows.push([p[0], p[1], ...columns.map((i) => (1e8 * p[i]).toFixed(4))]);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob(["\ufeff" + rows.map((r) => r.join(",")).join("\r\n")], {
        type: "text/csv;charset=utf-8",
      }),
    );
    link.download =
      report.region +
      (projectedMap ? 2027 : report.year) +
      "年" +
      data.mode +
      "分布.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  }
  if (btn.id === "export") {
    const url = URL.createObjectURL(
      await api(at("/brief"), post(settings), true),
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = report.region + report.year + "年GEP简报.docx";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }
});
$("#library").onchange = (e) => load(e.target.value);
$("#uploadForm").onsubmit = async (e) => {
  e.preventDefault();
  const status = $("#upload .error"),
    b = $("#upload .wide");
  status.textContent = "";
  b.disabled = true;
  try {
    const data = await api("/api/reports", {
      method: "POST",
      body: new FormData(e.target),
    });
    await refresh(data.id, true);
    $("#upload").close();
    e.target.reset();
  } catch (err) {
    status.textContent = err.message;
  } finally {
    b.disabled = false;
  }
};
let threads = [],
  active,
  plan = {},
  pending;
const field = $("#question textarea");
const pages = {
  report: "overview",
  estimate: "compare",
  distribution: "map",
  forecast: "prediction",
};
const labels = {
  report: "报告解读",
  estimate: "GEP 推算",
  distribution: "价值分布",
  forecast: "年度预测",
  attachments: "文件问答",
  notice: "操作说明",
};
function read(key, fallback) {
  try {
    return (
      JSON.parse(
        localStorage.getItem(
          "sz:" + workspace + ":" + (report?.id || "general") + ":" + key,
        ),
      ) ?? fallback
    );
  } catch {
    return fallback;
  }
}
function write(key, value) {
  try {
    localStorage.setItem(
      "sz:" + workspace + ":" + (report?.id || "general") + ":" + key,
      JSON.stringify(value),
    );
  } catch {
    message("浏览器空间不足，本次更改只保留到刷新前");
  }
}
function savePlan(updated) {
  plan = updated;
  write("plan", plan);
  if (active && active.plan !== plan) {
    active.plan = plan;
    write("threads", threads);
  }
}
function paintThreads() {
  $("#threads").innerHTML =
    threads
      .map(
        (t, i) =>
          `<div class="${active === t ? "selected" : ""}"><button data-thread="${i}" title="${esc(t.turns[0].question)}">${icon("message-square-text")}<span>${esc(t.turns[0].question)}</span></button><button data-delete="${i}" aria-label="删除对话">${icon("trash")}</button></div>`,
      )
      .join("") || "<small>还没有对话记录</small>";
}
function answer(turn, previous) {
  const f = turn.forecast;
  if (!f || turn.topic || turn.model !== "local-rules")
    return renderReply(turn);
  const p = f.plan;
  const last = previous?.forecast;
  const change = last ? Number(f.central) - Number(last.central) : 0;
  const delta =
    Math.abs(change) < 0.01
      ? diff((change * 10000).toFixed(1), " 万元")
      : diff(change.toFixed(2), " 亿元");
  const comparison = last
    ? `<p>较上一轮基准情景${change === 0 ? "持平" : " " + delta}</p>`
    : "";
  return `<div class="forecast-reply">${summary(f)}
 <div class="answer"><strong>深圳市 · 截至 2026 年 ${p.cutoff} 月</strong><p>不含深汕特别合作区</p>
 <p>水价 ${esc(p.price)} 元/m³　延续率 ${esc(p.persistence)}%</p>
 <p>${esc(f.status || "")}${p.satellite === false ? " · 未采用卫星影像" : p.cutoff < 12 ? " · 未使用年末影像" : ""}</p>
 <p>${esc(f.driver || "")}</p>
 ${comparison}<small>研究情景，仅供复核</small></div></div>
 <details class="explain" ${/依据|原因|为什么|公式|怎么算|来源|方法/.test(turn.question) ? "open" : ""}><summary>2027 年基准情景 · 展开推演明细</summary><div class="explanation">${esc(turn.answer)}</div></details>`;
}
const attachments = chatFiles(paintComposer);
function paintComposer() {
  const attached = !!attachments.batch;
  const started = !!(active?.turns.length || pending);
  attachments.lock(!!pending);
  field.required = !attached;
  if ($("#conversation .follow")) $("#conversation .follow").hidden = attached;
  $(".caution").textContent = attached
    ? "原文件不入库，文件名和回答会保留在本机对话记录中"
    : "报告原值与研究情景分别标注，正式使用前请核验数据与口径";
  $("#scope").textContent = attached
    ? "当前仅查询所选文件"
    : report
      ? "当前报告　" +
        report.region +
        " · " +
        report.year +
        " 年 · " +
        report.edition
      : "可以直接添加文件提问，或前往工作台解读核算报告";
  $(".rule").lastChild.textContent = attached ? "本地摘录" : "本地规则";
  $("#context-plan").hidden =
    attached ||
    !started ||
    active?.turns.at(-1)?.tool !== "forecast" ||
    !plan.cutoff;
  $("#context-plan").textContent =
    "预测 · 截至 " +
    plan.cutoff +
    " 月 · " +
    (plan.observations?.length || 0) +
    " 条填报";
  field.placeholder = attached
    ? "询问文件内容，或直接发送查看摘录…"
    : active?.turns.at(-1)?.tool === "attachments"
      ? "继续查询文件请重新添加，或直接询问报告…"
      : !report
        ? "点击回形针或拖入文件，再输入问题…"
        : started
          ? "继续追问，或交给我下一项任务…"
          : report.can_forecast
            ? "查数据、比较各区、试算明年，或让我写一段汇报…"
            : "询问当前报告，或添加文件提问…";
}
function paintChat() {
  const turns = active?.turns || [],
    started = !!(turns.length || pending);
  $("#chat").classList.toggle("started", started);
  $("#start").hidden = started;
  paintComposer();
  const dialog = $("#conversation");
  dialog.innerHTML =
    turns
      .map(
        (t, i) => `<section class="exchange">${userMessage(t)}
 <div class="reply"><strong>${icon("leaf")}深圳 GEP 助手</strong><small>${labels[t.tool] || "问答"} · ${t.model === "local-rules" ? "本地" : esc(t.model)}</small></div>
 ${answer(t, turns[i - 1])}
 <div class="turn-actions">${pages[t.tool] ? `<button data-revisit="${i}">打开${labels[t.tool]}${icon("arrow-right")}</button>` : ""}
 ${["report", "estimate", "forecast"].includes(t.tool) ? `<button data-doc="${i}">${icon("download")}${t.tool === "forecast" ? "预测简报" : "核算简报"}</button>` : ""}
 <button data-copy="${i}" title="复制回答">${icon("copy")}复制</button></div></section>`,
      )
      .join("") +
    (pending
      ? `${userMessage(pending)}<div class="waiting">${pending.online ? "正在核对资料并生成回答" : pending.batch ? "正在读取附件" : "正在查询"} ···</div>`
      : "");
  if (
    turns.length &&
    !pending &&
    !attachments.batch &&
    turns.at(-1).tool !== "attachments"
  ) {
    const latest = turns.at(-1);
    const choices = suggestions(latest, report?.can_forecast)
      .filter((q) => q !== latest.question)
      .slice(0, 3);
    dialog.innerHTML +=
      '<div class="follow">' +
      choices
        .map((q) => `<button data-query="${esc(q)}">${esc(q)}</button>`)
        .join("") +
      "</div>";
  }
  $("#send").hidden = !!pending;
  $("#stop").hidden = !pending;
  dialog.scrollTop = dialog.scrollHeight;
  if (!pending && dialog.lastElementChild) {
    const last = dialog.querySelectorAll(".mine");
    if (last.length)
      dialog.scrollTop = Math.min(
        dialog.scrollTop,
        last[last.length - 1].offsetTop - 12,
      );
  }
}
function stop() {
  pending?.controller.abort();
  pending = null;
}
function openThread(t) {
  stop();
  active = t;
  attachments.clear();
  page = "chat";
  field.value = "";
  field.style.height = "";
  document.body.classList.remove("drawer");
  if (t) savePlan(t.plan || {});
  $("#remote input").checked = false;
  $("#consent").hidden = true;
  render();
  field.focus();
}
function askNow(question) {
  if (pending) return message("请先停止正在进行的查询");
  attachments.clear();
  page = "chat";
  render();
  field.value = question;
  $("#question").requestSubmit();
}
$("#new").onclick = () => {
  if (workspace) openThread(null);
};
$("#stop").onclick = () => {
  field.value = pending.question;
  stop();
  paintChat();
};
$("#remote input").onchange = (e) => {
  $("#consent").hidden = !e.target.checked;
};
$("#menu").onclick = () =>
  document.body.classList.toggle(
    matchMedia("(max-width: 920px)").matches ? "drawer" : "folded",
  );
$("#scrim").onclick = () => document.body.classList.remove("drawer");
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.body.classList.remove("drawer");
});
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn || !workspace) return;
  const d = btn.dataset;
  if (d.query) askNow(d.query);
  if (d.thread !== undefined) openThread(threads[+d.thread]);
  if (d.delete !== undefined && confirm("删除这条本地对话？")) {
    const [old] = threads.splice(+d.delete, 1);
    write("threads", threads);
    if (old === active) openThread(null);
    else paintThreads();
  }
  if (d.copy !== undefined) {
    const node = btn.closest(".exchange");
    const prose = node.querySelector(".prose");
    try {
      await copyReply(prose, active.turns[+d.copy].answer);
    } catch {
      const selection = window.getSelection();
      selection.selectAllChildren(prose || node.querySelector(".answer"));
      return message("已选中回答，请使用系统复制功能");
    }
    message("已复制回答");
  }
  if (d.doc !== undefined) {
    const turn = active.turns[+d.doc];
    const projection = turn.forecast;
    const link = document.createElement("a");
    link.download = projection
      ? "深圳市2027年GEP预测简报.docx"
      : report.region + report.year + "年GEP简报.docx";
    btn.disabled = true;
    try {
      link.href = URL.createObjectURL(
        await api(
          at(projection ? "/forecast?download=true" : "/brief"),
          post(projection?.plan || turn.settings || settings),
          true,
        ),
      );
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 5000);
    } finally {
      btn.disabled = false;
    }
  }
  if (d.revisit !== undefined) {
    projectedMap = null;
    const turn = active.turns[+d.revisit];
    if (turn.forecast) savePlan(turn.forecast.plan);
    page = pages[turn.tool];
    layer = turn.layer || 0;
    if (turn.settings && ["distribution", "estimate"].includes(turn.tool))
      await recalc(turn.settings);
    else if (turn.estimate_price)
      await recalc({
        ...settings,
        use_ledger: false,
        price: turn.estimate_price,
      });
    else render();
    window.scrollTo(0, 0);
  }
});
field.oninput = () => {
  field.style.height = "auto";
  field.style.height = Math.min(field.scrollHeight + 3, 170) + "px";
};
field.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("#question").requestSubmit();
  }
};
$("#question").onsubmit = async (e) => {
  e.preventDefault();
  const batch = attachments.batch;
  const online = $("#remote input").checked;
  const question =
    field.value.trim() ||
    (batch ? (online ? "请概括所附文件的内容" : "查看附件内容") : "");
  if (!question || pending) return;
  if (!batch && !report)
    return message("请先添加聊天文件，或前往报告解读选择核算报告");
  const request = (pending = {
    question,
    batch,
    filenames: attachments.names,
    online,
    controller: new AbortController(),
  });
  const previous = active?.turns.at(-1);
  const calculation =
    !batch &&
    ["estimate", "distribution"].includes(previous?.tool) &&
    previous.settings?.use_ledger === settings.use_ledger &&
    previous.settings?.sensitivity === settings.sensitivity
      ? previous.settings
      : settings;
  const history = (active?.turns || [])
    .filter((t) => (batch ? t.batch === batch : !!pages[t.tool]))
    .slice(-6)
    .map((t) => ({
      question: t.question,
      answer: t.answer.slice(0, 3000),
      tool: t.tool,
    }));
  field.value = "";
  field.style.height = "";
  paintChat();
  try {
    const data = await api(batch ? "/api/chat/attachments" : at("/ask"), {
      ...(batch
        ? attachments.request({ question, online, history })
        : post({ ...calculation, question, history, plan, online })),
      signal: request.controller.signal,
    });
    if (pending !== request) return;
    const tool = data.forecast ? "forecast" : data.tools.at(-1) || "notice";
    if (data.forecast) savePlan(data.forecast.plan);
    const turns = active?.turns || [];
    const f = data.forecast;
    turns.push({
      question,
      batch,
      filenames: request.filenames,
      topic: data.topic,
      layer: data.layer,
      settings:
        batch || data.forecast
          ? undefined
          : { ...calculation, price: data.estimate_price ?? calculation.price },
      answer: data.answer,
      tool,
      model: data.model,
      estimate_price: data.estimate_price,
      forecast: f
        ? {
            plan: f.plan,
            driver: f.driver,
            low: f.low,
            central: f.central,
            high: f.high,
            change: f.change,
            movement: f.movement,
            status: f.status,
            now: f.now,
          }
        : null,
    });
    if (active) threads.splice(threads.indexOf(active), 1);
    active = { turns: turns.slice(-40), plan };
    threads.unshift(active);
    threads = threads.slice(0, 24);
    write("threads", threads);
  } catch (err) {
    if (pending === request) {
      field.value = question;
      message(err);
    }
  } finally {
    if (pending === request) {
      pending = null;
      paintThreads();
      if (page === "chat") {
        paintChat();
        field.focus();
      }
    }
  }
};
refresh();
