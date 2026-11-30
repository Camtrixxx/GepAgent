// Actual spatial API responses -> public tool events -> browser map and trace.
// No model fixture invents values; no formal evidence is written.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
const require = createRequire(import.meta.url);
const { chromium } = require("../third_party/nanobot/webui/node_modules/playwright");
const base = process.argv[2] || "http://127.0.0.1:8780";
const output = process.env.GEP_UI_TEST_OUTPUT || "logs/xuannv-full-integration";
const python = process.env.GEP_TEST_PYTHON || "/data/heyuhang/gep_env/bin/python";
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(base);
  await page.click("#nav-results");
  await page.click("#nav-data");
  await page.waitForFunction(() => document.querySelector("#data-status").textContent.includes("GB"));
  const analysisResponse = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/xuannv/analyze");
  await page.click("#preview-data");
  const area = await (await analysisResponse).json();
  assert.ok(!area.error, JSON.stringify(area));
  assert.equal(area.areas.find((a) => a.class_code === "F").horizontal_area_hm2, 9471);
  await page.waitForFunction(() => document.querySelector("#data-preview img")?.naturalWidth > 0);
  assert.match(await page.locator("#data-preview").textContent(), /9,471/);
  const record = await page.request.get(base + area.record_url);
  assert.equal((await record.json()).record_id, area.record_id);
  const otherBrowser = await browser.newContext();
  assert.equal((await otherBrowser.request.get(base + area.record_url)).status(), 404,
    "Another anonymous browser cannot read this analysis record");
  assert.equal((await otherBrowser.request.get(base + area.image.url)).status(), 404,
    "Another anonymous browser cannot read this analysis map");
  await otherBrowser.close();
  await page.screenshot({ path: `${output}/data-desktop.png`, fullPage: true });

  const soilInputs = {
    erosivity: { value: 1200, unit: "MJ·mm/(hm²·h·a)", origin: "user", basis: "验收测试的明确情景值，并非实测" },
    erodibility: { value: 0.02, unit: "t·hm²·h/(hm²·MJ·mm)", origin: "user", basis: "验收测试的明确情景值，并非实测" },
  };
  const response = await page.request.post(base + "/api/xuannv/analyze", {
    data: { region: "海淀", year: 2025, operation: "soil", soil_inputs: soilInputs, class_codes: ["F"] },
    timeout: 120000,
  });
  const soil = await response.json();
  assert.ok(!soil.error, JSON.stringify(soil));
  const events = JSON.parse(execFileSync(python, ["-c", `
import json,sys
from gep_web.agent import activity
results=json.load(sys.stdin)
print(json.dumps([activity({"name":"mcp_gep_analyze_xuannv","phase":"end","call_id":str(i),
"arguments":{"operation":op},"result":result}) for i,(op,result) in enumerate(results)],ensure_ascii=False))
`], { input: JSON.stringify([["area", area], ["soil", soil]]), encoding: "utf8", timeout: 30000 }));
  await page.route("**/api/chat", (route) => route.fulfill({ status: 200, contentType: "text/event-stream",
    body: [...events, { type: "done", text: "已完成遥感分析，以下为真实工具结果的界面回放。" }]
      .map((event) => `data: ${JSON.stringify(event)}\n\n`).join("") }));
  await page.click("#new-chat");
  await page.fill("#chat-input", "看看海淀森林分布，试算土壤保持量。");
  await page.click("#send");
  await page.waitForSelector("#messages .remote-sensing-card img");
  await page.waitForSelector("#send:not([hidden])");
  const card = page.locator("#messages .conversation-calculation");
  assert.equal(await card.count(), 1);
  assert.match(await card.textContent(), /降雨侵蚀力|土壤保持量/);
  assert.match(await page.locator("#messages").textContent(), /逐像元/);
  assert.match(await page.locator("#messages").textContent(), /未审核/);
  await page.screenshot({ path: `${output}/trace-desktop.png`, fullPage: true });
  await page.reload();
  await page.locator("#history [data-chat]").first().click();
  assert.equal(await page.locator("#messages .remote-sensing-card").count(), 2);
  assert.equal(await page.locator("#messages .conversation-calculation").count(), 1);
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await page.screenshot({ path: `${output}/trace-mobile.png`, fullPage: true });
  assert.deepEqual(errors, []);
  console.log("PASS: real map/area/soil responses, provenance download, public trace, persisted history, desktop/mobile.");
} finally { await browser.close(); }
