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
const icon = (name) =>
  `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><use href="/static/icons.svg#${name}"/></svg>`;
export { $, $$, esc, num, diff, post, api, message, icon };
