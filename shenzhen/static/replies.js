import MarkdownIt from "./vendor/markdown-it.js";
import { esc } from "./ui.js";

// No raw HTML, embedded media, automatic links or third-party requests from answers.
const md = new MarkdownIt({
  html: false,
  linkify: false,
  breaks: true,
  maxNesting: 20,
});
md.validateLink = (href) => /^https?:\/\//i.test(href);
md.renderer.rules.link_open = (tokens, index) =>
  `<a href="${esc(tokens[index].attrGet("href"))}" target="_blank" rel="noopener noreferrer">`;
md.renderer.rules.image = (tokens, index) => esc(tokens[index].content);
md.renderer.rules.table_open = () =>
  '<div class="answer-table" tabindex="0" role="region" aria-label="回答表格"><table>';
md.renderer.rules.table_close = () => "</table></div>";

export function renderReply(turn) {
  // File excerpts are original, untrusted text. Keep their formatting literal.
  if (turn.tool === "attachments" && turn.model === "local-rules")
    return '<div class="answer excerpt">' + esc(turn.answer) + "</div>";
  return '<div class="answer prose">' + md.render(turn.answer) + "</div>";
}

export function suggestions(turn, canForecast) {
  if (!turn) return [];
  if (turn.tool === "forecast")
    return [
      turn.forecast?.plan?.cutoff === 12
        ? "只用前6个月呢？"
        : "改用全年资料呢？",
      "哪些假设影响最大？",
      "写一段100字以内的预测汇报",
      "优先补哪些数据？",
    ];
  if (turn.tool === "estimate")
    return [
      "看看水资源分布",
      "原水单价改为1.2元重新推算",
      "把推算差异写成汇报",
    ];
  if (turn.tool === "distribution")
    return [
      turn.layer === 2 ? "只看农林牧渔产品分布" : "只看水资源分布",
      "玄女推算和报告差多少？",
    ];
  if (turn.tool === "report") {
    if (/三类|结构|占比|构成/.test(turn.question))
      return ["哪一项增长最快？", "写三句话汇报全市 GEP", "各区 GEP 排名前三"];
    if (/排名|排第|各区|哪个区/.test(turn.question))
      return ["各区 GEP 排名", "哪个区增幅最大？", "哪个区降幅最大？"];
    return [
      "把三类价值和占比列成表格",
      "各区 GEP 排名前三",
      "写三句话汇报全市 GEP",
      ...(canForecast ? ["预测 2027 年 GEP"] : []),
    ];
  }
  return [];
}

// innerText omits the generated numbers of HTML lists. Provide both formats so
// a paste into a document keeps the table, and a text editor gets tabs and numbers.
export async function copyReply(prose, raw) {
  if (!prose) return navigator.clipboard.writeText(raw);
  const clone = prose.cloneNode(true);
  clone.querySelectorAll("table").forEach((t) => {
    t.setAttribute("border", "1");
    t.setAttribute("cellpadding", "6");
  });
  const html = clone.innerHTML;
  for (const list of clone.querySelectorAll("ul,ol")) {
    let n = list.start;
    for (const item of list.children) {
      const prefix = list.tagName === "OL" ? n++ + ". " : "• ";
      (item.querySelector(":scope > p") || item).prepend(prefix);
    }
  }
  clone.style.cssText =
    "position:fixed;left:-100000px;top:0;opacity:0;pointer-events:none";
  clone.setAttribute("aria-hidden", "true");
  document.body.append(clone);
  const text = clone.innerText.trim();
  clone.remove();
  if (window.ClipboardItem && navigator.clipboard?.write) {
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/plain": new Blob([text], { type: "text/plain" }),
          "text/html": new Blob([html], { type: "text/html" }),
        }),
      ]);
      return;
    } catch {
      // Some environments only grant plain text clipboard access.
    }
  }
  await navigator.clipboard.writeText(text);
}
