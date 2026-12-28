import { drawMap } from "./map.js";
import { $, $$, esc, num, diff, post, api, message, icon } from "./ui.js";
import { prediction, summary } from "./prediction.js";
$$("[data-icon]").forEach((el) => (el.outerHTML = icon(el.dataset.icon)));
const groups = ["物质产品", "调节服务", "文化旅游服务"];
let workspace,
  page = "chat",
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
  select.hidden = $("#export").hidden = !reports.length;
  if (!reports.length) {
    dispose?.();
    stop();
    threads = [];
    active = null;
    paintThreads();
    $("#chat").hidden = true;
    $("#screen").hidden = false;
    document.body.classList.remove("talk", "future");
    report = null;
    $("#remove").hidden = true;
    $("#screen").innerHTML =
      '<article class="empty"><h2>建立你的 GEP 报告库</h2><p>导入第一份核算报告，查看价值结构和推算结果。</p><button data-add>添加报告</button></article>';
    return;
  }
  try {
    id ??= localStorage.getItem("sz:" + workspace + ":selected");
  } catch {}
  select.value = reports.some((r) => r.id === id) ? id : reports[0].id;
  await load(select.value, uploaded);
}
async function load(id, uploaded = false) {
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
  $("#remove").hidden = data.reference;
  threads = read("threads", []);
  active = null;
  plan = read("plan", {});
  $("#question textarea").value = "";
  $("#consent").hidden = true;
  $("#remote input").checked = false;
  $("#scope").textContent =
    "当前报告　" + data.region + " · " + data.year + " 年 · " + data.edition;
  page = uploaded ? "overview" : "chat";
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
  render();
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
  return (
    '<article class="indicators">' +
    head("核算指标", "<small>价值量单位 · 亿元</small>") +
    '<div class="tabs">' +
    ["", ...groups]
      .map(
        (g) =>
          '<button data-group="' +
          g +
          '" class="' +
          (g === group ? "active" : "") +
          '">' +
          (g || "全部") +
          "</button>",
      )
      .join("") +
    "</div>" +
    table(
      ["指标名称", "功能量", "价值量", "同比", "占比", "来源"],
      rows.map((r) =>
        tr(
          [
            esc(r.name),
            esc(r.physical || "—"),
            "<b>" + esc(r.value) + "</b>",
            diff(r.growth),
            r.share ? esc(r.share) + "%" : "—",
            esc(r.source),
          ],
          r.parent ? "child" : groups.includes(r.name) ? "subtotal" : "",
        ),
      ),
    ) +
    "</article>"
  );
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
function notes() {
  return (
    "<article>" +
    head("口径与复核") +
    Object.entries(report.extra)
      .map(
        ([k, [v, src]]) =>
          "<p><b>" + esc(k) + "</b>　" + esc(v) + " · " + esc(src) + "</p>",
      )
      .join("") +
    report.warnings
      .map((w) => '<p class="warning">' + esc(w) + "</p>")
      .join("") +
    "<small>原件 SHA-256</small><code>" +
    report.sha256 +
    "</code></article>"
  );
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
  return (
    '<div class="grid">' +
    hero() +
    preview() +
    '</div><div class="grid details">' +
    indicators() +
    "<aside>" +
    ranks() +
    notes() +
    "</aside></div>"
  );
}
function sources() {
  return (
    "<article>" +
    head("量价清单") +
    "<p>可导入玄女底座导出的同范围产品清单。每行按数量 × 单价计算，单价以元计。坐标为 GCJ-02 经纬度，水资源数量用立方米。每个分项的单元编号须唯一。</p><p>核算范围填「" +
    esc(report.scope) +
    '」。请确认覆盖完整，导入后将替换当前报告的旧清单。</p><div class="buttons"><a href="' +
    at("/template") +
    '">下载模板</a><button id="csv">导入 CSV</button><input id="file" type="file" accept=".csv" hidden>' +
    (report.has_ledger ? '<button id="drop">移除清单</button>' : "") +
    "</div></article>"
  );
}
function compare() {
  const r = result,
    m = r.metrics;
  const toggle = report.has_ledger
    ? '<div class="tabs"><button data-mode="grid" class="' +
      (!settings.use_ledger ? "active" : "") +
      '">影像情景</button><button data-mode="ledger" class="' +
      (settings.use_ledger ? "active" : "") +
      '">量价清单</button></div>'
    : "";
  if (!r.available)
    return (
      toggle +
      '<div class="grid"><article><h2>暂无法合并推算</h2><p>' +
      esc(r.notice) +
      "</p></article>" +
      sources() +
      "</div>"
    );
  const total = r.rows[3],
    v = m.water_volume;
  const panel = settings.use_ledger
    ? "<article>" +
      head("清单来源") +
      "<p>已计入 " +
      m.records +
      " 条记录。" +
      m.sources.map(esc).join("、") +
      "</p></article>"
    : "<article>" +
      head("情景参数") +
      '<form id="params"><label>面积变化响应系数（0 – 2）<input name="sensitivity" type="number" min="0" max="2" step="0.001" required value="' +
      settings.sensitivity +
      '"></label><label>原水单价（元 / 立方米）<input name="price" type="number" min="0" max="100" step="0.0001" required value="' +
      settings.price +
      '"></label><p>系数为 1 时，产品量随代理面积同比例变化。设为 0 则沿用基期量。</p><div class="buttons"><button class="solid">重新推算</button><button type="button" id="reset">恢复默认</button></div></form></article>';
  const evidence = settings.use_ledger
    ? ""
    : "<article>" +
      head("两期影像如何影响结果", "<small>代理面积 · km²</small>") +
      table(
        ["代理变量", "2024.12", "2025.12", "变化率"],
        m.factors.map((f, i) =>
          tr([
            i ? "内陆水面候选" : "耕地内植被",
            f.before,
            f.after,
            diff(f.change),
          ]),
        ),
      ) +
      "<p>按报告当年金额 ÷（1 ＋ 同比）反推基期，农林牧渔产品为 " +
      m.factors[0].previous +
      " 亿元。水资源按 1.06 元/立方米折算基期供水量 " +
      m.factors[1].previous +
      " 万立方米。</p><p>基期量 ×（1 ＋ 面积变化率 × 响应系数）得到本期情景量。农林牧渔产品保持基期价格，水资源按选定单价计价。</p><p>水资源功能量推算为 " +
      v.value +
      " 万立方米，较报告 " +
      v.baseline +
      " 万立方米相差 " +
      diff(v.delta, " 万立方米") +
      '。按报告供水量和<a target="_blank" rel="noopener noreferrer" href="' +
      m.price_url +
      '">深圳市原水单价</a>复核为 ' +
      m.water_check +
      " 亿元。农林牧渔产品未披露分品种量价。</p><small>Sentinel-2　" +
      m.dates.join(" / ") +
      "　·　玄女 5 m 模型　·　ESA WorldCover 2021</small><details><summary>影像方法与误差来源</summary><p>将两期同季单景的玄女嵌入汇总到 20 米，使用同一个分类器分别识别耕地范围内的植被和内陆水面候选。仅分析两期共同有效的像元。植被与水体相对卫星场景分类标签的留出图块 F1 为 " +
      m.f1.join(" 和 ") +
      "，该分数不能衡量产量或价值推算精度。</p><p>单日物候、收割时间、水库调度和地类掩膜年份都可能造成偏差。调节与文化旅游服务沿用报告，合并值差额全部来自物质产品替换和报告尾差。</p><code>模型 SHA-256 " +
      m.model_sha256 +
      "</code></details></article>";
  return (
    toggle +
    '<div class="grid details"><aside><article>' +
    head(
      r.mode + " · GEP",
      '<button class="link" data-page="map">查看分布 ↗</button>',
    ) +
    '<div class="big">' +
    num(total.value) +
    " <small>亿元</small></div>较报告 " +
    diff(total.delta, " 亿元") +
    "　" +
    diff(total.percent) +
    '<p class="warning">' +
    r.notice +
    "</p>" +
    table(
      ["项目", "报告值", "推算值", "差额（亿元）", "偏差率"],
      r.rows.map((a) =>
        tr(
          [a.name, a.baseline, a.value, diff(a.delta, ""), diff(a.percent)],
          a.name === "GEP" ? "subtotal" : "",
        ),
      ),
    ) +
    "<p>仅替换物质产品，沿用调节服务 " +
    r.retained[groups[1]] +
    " 亿元和文化旅游服务 " +
    r.retained[groups[2]] +
    " 亿元。差额按未取整数计算。</p></article>" +
    evidence +
    "</aside><aside>" +
    panel +
    sources() +
    "<article><small>推算数据 SHA-256</small><code>" +
    m.sha256 +
    "</code></article></aside></div>"
  );
}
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
      ? `<div class="map-switch buttons"><button data-page="map" class="${projectedMap ? "" : "solid"}">2025 推算</button><button id="project-map" class="${projectedMap ? "solid" : ""}">2027 基准情景</button><button data-page="prediction">预测设置 ↗</button></div>`
      : "") +
    '<article class="atlas">' +
    head(
      "物质产品价值分布",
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
    "<small>同色越深，单元价值越高</small></div></div><p>" +
    data.mode +
    " · " +
    num(data.rows[layer ? layer - 1 : 2].value) +
    " 亿元　" +
    (m.dates
      ? "按 20 米分析像元的分项权重分配至 320 米网格。空白区域无权重或缺测。"
      : "按清单单元中心显示。") +
    '悬停或点按查看金额。</p><button id="savegrid">导出当前分项 CSV</button> <small>' +
    (report.region === "深圳市"
      ? "区界参考阿里云 DataV，龙岗区与大鹏新区共用外边界。"
      : "仅显示清单坐标。") +
    (projectedMap
      ? "权重沿用 2026 年 12 月单景，未预测 2027 年地表变化。"
      : m.dates
        ? "玄女模型使用 " + m.tiles + " 对同季单景图块，未使用全年时序。"
        : "") +
    "</small></article>"
  );
}
function render() {
  if (!report) return;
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
  if (page === "prediction") {
    const id = report.id;
    dispose = prediction(
      report,
      plan,
      (updated) => {
        if (id === report?.id) savePlan(updated);
      },
      askNow,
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
    "</span></div>" +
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
  if (d.page && report) {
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
  if (btn.id === "add" || d.add !== undefined) $("#upload").showModal();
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
    await refresh();
  }
  if (btn.id === "project-map") {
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
};
function read(key, fallback) {
  try {
    return (
      JSON.parse(
        localStorage.getItem("sz:" + workspace + ":" + report.id + ":" + key),
      ) ?? fallback
    );
  } catch {
    return fallback;
  }
}
function write(key, value) {
  try {
    localStorage.setItem(
      "sz:" + workspace + ":" + report.id + ":" + key,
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
  if (!f || turn.model !== "local-rules")
    return '<div class="answer">' + esc(turn.answer) + "</div>";
  const p = f.plan;
  const last = previous?.forecast;
  const change = last ? Number(f.central) - Number(last.central) : 0;
  const comparison = last
    ? `<p>较上一轮基准情景${change === 0 ? "持平" : " " + diff(change.toFixed(4), " 亿元")}</p>`
    : "";
  return `<div class="forecast-reply">${summary(f)}
 <div class="answer"><strong>深圳市 · 截至 2026 年 ${p.cutoff} 月</strong><p>不含深汕特别合作区</p>
 <p>水价 ${esc(p.price)} 元/m³　延续率 ${esc(p.persistence)}%</p>
 <p>代理响应 ${esc(p.response)}%　浮动 ±${esc(p.spread)} 个百分点</p>
 ${comparison}<small>研究情景，仅供复核</small></div></div>
 <details class="explain" ${/依据|原因|为什么|公式|怎么算|来源|方法/.test(turn.question) ? "open" : ""}><summary>2027 年基准情景 · 展开推演明细</summary><div class="explanation">${esc(turn.answer)}</div></details>`;
}
function paintChat() {
  const turns = active?.turns || [],
    started = !!(turns.length || pending);
  $("#chat").classList.toggle("started", started);
  $("#context-plan").hidden = !report.can_forecast || !plan.cutoff;
  $("#context-plan").textContent =
    "预测 · 截至 " +
    plan.cutoff +
    " 月 · " +
    (plan.observations?.length || 0) +
    " 条观测";
  field.placeholder = started
    ? "继续追问，或调整情景参数…"
    : report.can_forecast
      ? "询问报告数据，或预测 2027 年深圳 GEP…"
      : "询问当前报告的指标、分项或推算差异…";
  $("#start").hidden = $("#prompts").hidden = started;
  const prompts = [
    ["file-chart-column", "解读报告", "三类价值构成及占比"],
    ["calculator", "GEP 推算", "推算结果与报告差异"],
    ["map-pinned", "查看地图", "查看产品价值空间分布"],
    report.can_forecast
      ? ["chart-no-axes-combined", "预测 2027", "预测次年 GEP 情景"]
      : ["book-open", "分项明细", "列出报告分项明细"],
  ];
  $("#prompts").innerHTML = prompts
    .map(
      ([key, title, q]) =>
        `<button data-query="${q}"><span>${icon(key)}</span><strong>${title}</strong>${icon("arrow-up-right")}<small>${q}</small></button>`,
    )
    .join("");
  const dialog = $("#conversation");
  dialog.innerHTML =
    turns
      .map(
        (t, i) => `<div class="mine">${esc(t.question)}</div>
 <div class="reply"><strong>${icon("leaf")}深圳 GEP 助手</strong><small>${t.model === "local-rules" ? "本地规则" : esc(t.model)} · ${labels[t.tool]}</small></div>
 ${answer(t, turns[i - 1])}
 <div class="turn-actions"><button data-revisit="${i}">打开${labels[t.tool]}${icon("arrow-right")}</button>
 <button data-copy="${i}" title="复制回答">${icon("copy")}</button></div>`,
      )
      .join("") +
    (pending
      ? `<div class="mine">${esc(pending.question)}</div><div class="waiting">正在查询 ···</div>`
      : "");
  if (turns.length && !pending) {
    const suggestions =
      turns.at(-1).tool === "forecast"
        ? ["只用前6个月呢？", "水价调到1.2元呢？", "解释预测公式和来源"]
        : report.can_forecast
          ? ["各区 GEP 排名", "用全年数据预测 2027 年"]
          : ["三类价值构成", "推算差异"];
    dialog.innerHTML +=
      '<div class="follow">' +
      suggestions
        .map((q) => `<button data-query="${q}">${q}</button>`)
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
  page = "chat";
  render();
  field.value = question;
  $("#question").requestSubmit();
}
$("#new").onclick = () => {
  if (report) openThread(null);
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
  if (!btn || !report) return;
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
    await navigator.clipboard.writeText(active.turns[+d.copy].answer);
    message("已复制回答");
  }
  if (d.revisit !== undefined) {
    projectedMap = null;
    const turn = active.turns[+d.revisit];
    if (turn.forecast) savePlan(turn.forecast.plan);
    page = pages[turn.tool];
    if (turn.estimate_price)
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
  const question = field.value.trim();
  if (!question || pending || !report) return;
  const request = (pending = { question, controller: new AbortController() });
  const history = (active?.turns || []).slice(-6).map((t) => ({
    question: t.question,
    answer: t.answer.slice(0, 3000),
    tool: t.tool,
  }));
  field.value = "";
  field.style.height = "";
  paintChat();
  try {
    const data = await api(at("/ask"), {
      ...post({
        ...settings,
        question,
        history,
        plan,
        online: $("#remote input").checked,
      }),
      signal: request.controller.signal,
    });
    if (pending !== request) return;
    const tool = data.forecast ? "forecast" : data.tools.at(-1);
    if (data.forecast) savePlan(data.forecast.plan);
    const turns = active?.turns || [];
    const f = data.forecast;
    turns.push({
      question,
      answer: data.answer,
      tool,
      model: data.model,
      estimate_price: data.estimate_price,
      forecast: f
        ? {
            plan: f.plan,
            low: f.low,
            central: f.central,
            high: f.high,
            change: f.change,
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
