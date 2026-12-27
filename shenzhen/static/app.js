import { drawMap } from "./map.js";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (v) =>
  String(v ?? "—").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const signs = {
  star: "M10 3Q10 12 2 13Q10 14 10 22Q11 14 19 13Q11 12 10 3ZM19 2V8M16 5H22",
  plus: "M12 5v14M5 12h14",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
};
$$("[data-icon]").forEach(
  (el) =>
    (el.innerHTML =
      '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="' +
      signs[el.dataset.icon] +
      '"/></svg>'),
);
const groups = ["物质产品", "调节服务", "文化旅游服务"];
const num = (v, d = 2) =>
  v == null
    ? "—"
    : Number(v).toLocaleString("zh-CN", {
        minimumFractionDigits: d,
        maximumFractionDigits: d,
      });
const diff = (v, unit = "%") =>
  v == null
    ? "—"
    : '<span class="' +
      (v < 0 ? "down" : "up") +
      '">' +
      (+v > 0 ? "+" : "") +
      esc(v) +
      unit +
      "</span>";
let page = "overview",
  report,
  result,
  settings,
  dispose,
  group = "",
  layer = 0,
  seq = 0;
const at = (path = "") => "/api/reports/" + report.id + path;
const post = (data) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});
async function api(path, options, download = false) {
  const res = await fetch(path, options);
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    throw Error(
      typeof error.detail === "string"
        ? error.detail
        : "请求失败，请检查输入和服务状态",
    );
  }
  return download ? res.blob() : res.json();
}
let timer;
function message(e) {
  $("#toast").textContent = e.message || e;
  $("#toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("#toast").hidden = true), 4800);
}
window.addEventListener("unhandledrejection", (e) => message(e.reason));
async function refresh(id) {
  const { reports, online } = await api("/api/reports");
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
    report = null;
    $("#remove").hidden = true;
    $("#screen").innerHTML =
      '<article class="empty"><h2>建立你的 GEP 报告库</h2><p>导入第一份核算报告，查看价值结构和推算结果。</p><button data-add>添加报告</button></article>';
    return;
  }
  select.value = reports.some((r) => r.id === id) ? id : reports[0].id;
  await load(select.value);
}
async function load(id) {
  const req = ++seq;
  const data = await api("/api/reports/" + id);
  const options = {
    use_ledger: data.has_ledger,
    price: "1.06",
    sensitivity: "1",
  };
  const calc = await api("/api/reports/" + id + "/estimate", post(options));
  if (req !== seq) return;
  report = data;
  result = calc;
  settings = options;
  $("#remove").hidden = data.reference;
  $("#conversation").replaceChildren();
  $("#remote input").checked = false;
  $("#scope").textContent =
    data.region + " · " + data.year + " 年 · " + data.edition;
  page = "overview";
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
  if (!result.available)
    return (
      "<article><p>" +
      esc(result.notice) +
      '</p><button data-page="compare">查看推算</button></article>'
    );
  const m = result.metrics;
  return (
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
    '<div class="mapbox"><canvas aria-label="产品价值网格，可缩放拖动"></canvas><div class="tooltip" hidden></div><div class="tools"><button data-zoom="1.5">＋</button><button data-zoom=".67">−</button><button data-zoom="0">复位</button></div><details class="float" open><summary>报告服务价值 · 亿元</summary>' +
    groups
      .slice(1)
      .map((k) => "<p>" + k + "　<b>" + esc(item(k)?.value) + "</b></p>")
      .join("") +
    '<small>仅供对照，未分配到网格</small></details><div class="mapkey">' +
    key() +
    "<small>同色越深，单元价值越高</small></div></div><p>" +
    result.mode +
    " · " +
    num(result.rows[layer ? layer - 1 : 2].value) +
    " 亿元　" +
    (m.dates
      ? "按 20 米分析像元的分项权重分配至 320 米网格。空白区域无权重或缺测。"
      : "按清单单元中心显示。") +
    '悬停或点按查看金额。</p><button id="savegrid">导出当前分项 CSV</button> <small>' +
    (report.region === "深圳市"
      ? "区界参考阿里云 DataV，龙岗区与大鹏新区共用外边界。"
      : "仅显示清单坐标。") +
    (m.dates
      ? "玄女模型使用 " + m.tiles + " 对同季单景图块，未使用全年时序。"
      : "") +
    "</small></article>"
  );
}
function render() {
  if (!report) return;
  dispose?.();
  $$("nav button").forEach((el) =>
    el.classList.toggle("active", el.dataset.page === page),
  );
  $("#screen").innerHTML =
    '<div class="title"><h1>' +
    esc(report.region) +
    " " +
    report.year +
    " 年" +
    { overview: "生态产品总值", compare: "GEP 推算", map: "价值分布" }[page] +
    '</h1><span class="badge">' +
    esc(report.edition) +
    "</span></div>" +
    { overview, compare, map: mapPage }[page]();
  const canvas = $("canvas");
  if (canvas)
    dispose = drawMap(
      canvas,
      result.points,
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
    await refresh();
  }
  if (btn.id === "savegrid") {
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
    for (const p of result.points)
      if (columns.some((i) => p[i]))
        rows.push([p[0], p[1], ...columns.map((i) => (1e8 * p[i]).toFixed(4))]);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(
      new Blob(["\ufeff" + rows.map((r) => r.join(",")).join("\r\n")], {
        type: "text/csv;charset=utf-8",
      }),
    );
    link.download =
      report.region + report.year + "年" + result.mode + "分布.csv";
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
  if (btn.id === "assistant") {
    if (!report) return message("请先添加报告");
    $("#chat").showModal();
  }
  if (btn.closest("#prompts")) {
    $("#question input").value = btn.textContent;
    $("#question").requestSubmit();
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
    await refresh(data.id);
    $("#upload").close();
    e.target.reset();
  } catch (err) {
    status.textContent = err.message;
  } finally {
    b.disabled = false;
  }
};
$("#question").onsubmit = async (e) => {
  e.preventDefault();
  const field = $("#question input"),
    q = field.value.trim(),
    id = report.id;
  if (!q || $("#question button").disabled) return;
  const add = (txt, cls = "") => {
    const el = document.createElement("p");
    el.textContent = txt;
    el.className = cls;
    $("#conversation").append(el);
    el.scrollIntoView({ block: "nearest" });
    return el;
  };
  add(q, "mine");
  field.value = "";
  const reply = add("正在查询…");
  $("#question button").disabled = true;
  try {
    const data = await api(
      at("/ask"),
      post({ ...settings, question: q, online: $("#remote input").checked }),
    );
    if (id === report?.id) reply.textContent = data.answer;
  } catch (err) {
    reply.textContent = err.message;
  } finally {
    $("#question button").disabled = false;
  }
};
refresh();
