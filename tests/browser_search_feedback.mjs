// Real core calculations + public events; chat delivery is a deterministic fixture.
// Covers the misleading saved-data link reported after read-only method lookup.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
const require = createRequire(import.meta.url);
const { chromium } = require("../third_party/nanobot/webui/node_modules/playwright");
const root = fileURLToPath(new URL("../", import.meta.url));
const base = process.argv[2] || "http://127.0.0.1:8780";
const output = process.env.GEP_UI_TEST_OUTPUT || "logs/search-feedback-20261113/ui";
const fixture = JSON.parse(execFileSync("/data/heyuhang/gep_env/bin/python", ["-c", String.raw`
import json,os,tempfile
from pathlib import Path
with tempfile.TemporaryDirectory(prefix="gep-saved-link-") as folder:
    os.environ["GEP_DATA"]=folder
    from gep_core.service import GepService
    from gep_web.agent import activity
    svc=GepService(Path(folder))
    def event(name,args,result):
        return activity({"name":name,"call_id":name,"phase":"end","arguments":args,"result":result})
    method=event("mcp_gep_get_subject_method",{"code":"RS-3","region":"海淀"},svc.method("RS-3","海淀"))
    plan=event("mcp_gep_plan_subject",{"code":"RS-3","region":"海淀","year":2025,"method_id":"db11_m2"},svc.plan("RS-3","海淀",2025,"db11_m2"))
    result=svc.calculate({"area":{"label":"森林面积","value":9471,"unit":"公顷","origin":"assumption","basis":"本次回归场景，非正式数据"},"rate":{"label":"年固二氧化碳速率","value":4.422,"unit":"吨二氧化碳/公顷/年","origin":"assumption","basis":"本次回归场景"},"price":{"label":"碳价","value":111,"unit":"元/吨二氧化碳","origin":"assumption","basis":"本次回归场景"}},[{"name":"annual","label":"年度固碳价值","expression":"area*rate*price","unit":"元/年"}],"森林固碳价值估算","海淀，2025年情景")
    calc=event("mcp_gep_calculate",{"purpose":"森林固碳价值估算"},result)
    counts={table:svc.store.db.execute("SELECT count(*) FROM "+table).fetchone()[0] for table in ["evidence","param_state","index_members","audit"]}
    assert not any(counts.values()),counts
    print(json.dumps({"events":[method,plan,calc],"isolated_database_rows":counts},ensure_ascii=False))
`], { cwd: root, encoding: "utf8", timeout: 30000 }));
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
const evidence = { transport: "real accounting outputs; simulated chat delivery; real page and read-only APIs", isolated_database_rows: fixture.isolated_database_rows, results: [] };
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const errors = [], subjectRequests = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("request", (request) => {
  if (new URL(request.url()).pathname.startsWith("/api/subject/")) subjectRequests.push(request.url());
});
try {
  await page.goto(base);
  await page.waitForFunction(() => document.querySelector("#results-summary").textContent.includes("个项目"));
  const events = [
    { type: "activity", id: "slow-search", kind: "search", state: "error", label: "搜索网页",
      detail: "site:sthjj.beijing.gov.cn 2025年 北京 碳排放配额 线上成交均价 元/吨",
      duration_seconds: 12.2, note: "这次搜索超时，正在换一种查找方式。<script>window.unsafeNote=true</script>", links: [] },
    { type: "activity", id: "recovered-search", kind: "search", state: "done", label: "搜索网页",
      detail: "北京 碳市场 2025 年度报告", duration_seconds: 80,
      note: "已使用备用搜索找到来源。", links: [{ title: "测试来源", url: "https://example.org/source" }] },
    { type: "activity", id: "old-search", kind: "search", state: "error", label: "搜索网页",
      detail: "旧对话的失败查询，没有耗时或具体原因字段", links: [] },
    ...fixture.events, { type: "done", text: "仅按森林固碳估算，约464.88万元/年。请查看本次计算过程。" },
  ];
  await page.route("**/api/chat", (route) => route.fulfill({ contentType: "text/event-stream",
    body: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") }));
  await page.fill("#chat-input", "海淀的森林一年大概值多少钱？");
  await page.click("#send");
  await page.waitForSelector(".conversation-calculation[open]");
  await page.waitForSelector("#send:not([hidden])");
  assert.equal(await page.locator(".message-footer .trace-link").count(), 0,
    "Reading a method or plan must not imply that data was saved to the formal database");
  assert.doesNotMatch(await page.locator("#messages").innerText(), /已保存资料/);
  assert.match(await page.locator(".conversation-calculation").innerText(), /本次分析.*不会自动替换区域成果/);
  assert.match((await page.locator(".calculation-equation").innerText()).replaceAll(",", ""), /4648764\.582/);
  assert.deepEqual(subjectRequests, [], "The conversation must keep this call's calculation instead of fetching another method");
  evidence.results.push({ name: "read_only_lookup_does_not_claim_saved_data", status: "passed" });
  await page.locator(".activity > summary").click();
  const activity = await page.locator(".activity-list").innerText();
  assert.match(activity, /site:sthjj\.beijing\.gov\.cn/);
  assert.match(activity, /13秒/);
  assert.match(activity, /1分20秒/);
  assert.match(activity, /这次搜索超时/);
  assert.match(activity, /备用搜索找到来源/);
  const oldSearch = page.locator(".activity-row").nth(2);
  assert.match(await oldSearch.innerText(), /未取得结果/);
  assert.match(await oldSearch.innerText(), /不代表资料不存在/);
  assert.equal(await oldSearch.locator(".activity-duration").count(), 0);
  assert.equal(await page.locator(".activity-list script").count(), 0);
  assert.equal(await page.evaluate(() => window.unsafeNote), undefined);
  evidence.results.push({ name: "search_keeps_query_duration_and_reason", status: "passed" });
  await page.screenshot({ path: `${output}/calculation-and-search.png`, fullPage: true });
  await page.reload();
  await page.locator("#history [data-chat]").first().click();
  assert.equal(await page.locator(".message-footer .trace-link").count(), 0);
  assert.doesNotMatch(await page.locator("#messages").innerText(), /已保存资料/);
  assert.match(await page.locator(".conversation-calculation").innerText(), /不会自动替换区域成果/);
  assert.match(await page.locator(".activity-list").innerText(), /这次搜索超时/);
  evidence.results.push({ name: "historical_events_reopen_without_false_saved_link", status: "passed" });
  await page.click("#nav-results");
  await page.click("#open-maintenance");
  await page.waitForFunction(() => document.querySelector("#results-summary").textContent.includes("个项目"));
  assert.match(await page.locator("#results-summary").innerText(), /程序检查.*业务审定.*报告引用.*对话分析/);
  assert.equal(await page.locator(".result-card").count(), 23);
  await page.click('[data-subject="RS-3"]');
  await page.waitForSelector(".detail-title");
  assert.match(await page.locator(".detail-title").innerText(), /固碳/);
  evidence.results.push({ name: "formal_results_remain_available_with_explanation", status: "passed" });
  assert.deepEqual(errors, []);
  evidence.status = "passed";
} catch (error) {
  evidence.status = "failed";
  evidence.failure = error.message;
  throw error;
} finally {
  await page.screenshot({ path: `${output}/final.png`, fullPage: true }).catch(() => {});
  await writeFile(`${output}/results.json`, JSON.stringify(evidence, null, 2));
  await browser.close();
}
console.log("PASS: read-only lookup, actual estimate trace, search status/duration, history, and formal results explanation.");
