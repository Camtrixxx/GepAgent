// Optional UI smoke test. Uses the existing nanobot dev-only Playwright installation.
// Run against a running workbench: node tests/browser.mjs [http://127.0.0.1:8780]
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
const require = createRequire(import.meta.url);
const {
  chromium,
} = require("../third_party/nanobot/webui/node_modules/playwright");
const base = process.argv[2] || "http://127.0.0.1:8780";
const output = process.env.GEP_UI_TEST_OUTPUT || "logs";
await mkdir(output, { recursive: true });
const browser = await chromium.launch({
  headless: true,
  args: ["--no-sandbox"],
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base);
  await page.waitForFunction(() =>
    document.querySelector("#results-summary").textContent.includes("个项目"),
  );
  await page.screenshot({ path: `${output}/ui-home.png` });
  await page.click("#nav-results");
  await page.click("#open-maintenance");
  await page.waitForSelector(".result-card");
  assert.equal(await page.locator(".result-card").count(), 23);
  await page.screenshot({ path: `${output}/ui-results.png` });
  await page.fill("#subject-search", "固碳");
  assert.equal(await page.locator(".result-card").count(), 1);
  await page.click('[data-subject="RS-3"]');
  await page.waitForSelector(".trace-step");
  await page.screenshot({ path: `${output}/ui-trace.png` });
  await page.click('[data-tab="data"]');
  await page.waitForSelector(".data-item");
  const evidence = page.locator(".data-actions [data-evidence]");
  if (await evidence.count()) {
    await evidence.first().click();
    await page.waitForSelector(".source-quote");
    assert.ok((await page.locator(".source-quote").textContent()).length > 10);
    await page.click('[data-close="source-dialog"]');
  }
  assert.equal(await page.locator("[data-edit]").count(), 0, "Anonymous visitors cannot edit shared parameters");
  await page.locator(".data-item .technical summary").first().click();
  await page.locator(".trial-editor input").first().fill("2");
  await page.locator("[data-trial]").first().click();
  await page.waitForSelector(".trial-result");
  await page.click("#clear-trial");
  assert.equal(await page.locator(".trial-result").count(), 0);
  await page.click('[data-tab="audit"]');
  await page.waitForFunction(
    () =>
      !document.querySelector("#detail-tab").textContent.includes("正在读取"),
  );
  await page.click("#close-detail");

  // Browser-only fixture: validates rendering and persistence; never changes accounting data.
  const events = [
    {
      type: "activity",
      id: "search",
      kind: "search",
      label: "搜索网页",
      detail: "界面测试查询",
      state: "running",
      links: [],
    },
    {
      type: "activity",
      id: "search",
      kind: "search",
      label: "搜索网页",
      detail: "界面测试查询",
      state: "done",
      links: [
        { title: "测试来源 <script>", url: "https://example.org/source" },
        { title: "不安全链接", url: "javascript:alert(1)" },
      ],
    },
    {
      type: "activity",
      id: "compute",
      kind: "calculate",
      label: "计算生态价值",
      detail: "固碳",
      state: "done",
      subject: "RS-3",
      links: [],
    },
    {
      type: "activity", id: "auxiliary", kind: "calculate", state: "done",
      label: "辅助计算与估算",
      detail: "辅助计算（未审核）：1200 hm²\narea = 12 km²；用户输入\nhectares = area*100 = 1200 hm²",
      links: [],
    },
    { type: "delta", text: "界面测试回答。" },
    { type: "done", text: "界面测试回答。**来源可以展开查看。**" },
  ];
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: events.map((e) => `data: ${JSON.stringify(e)}\r\n\r\n`).join(""),
    }),
  );
  await page.click("#new-chat");
  await page.fill("#chat-input", "界面交互测试");
  await page.click("#send");
  await page.waitForSelector(".answer strong");
  await page.waitForSelector("#send:not([hidden])");
  await page.click(".activity summary");
  assert.equal(await page.locator(".activity-row").count(), 3);
  assert.doesNotMatch(await page.locator(".activity-list").innerText(), /area\*100/);
  assert.equal(await page.locator(".activity-links a").count(), 1);
  assert.equal(await page.locator(".activity-links script").count(), 0);
  // Old text-only calculation records remain readable, without opening a
  // different result from the formal database.
  await page.waitForSelector(".conversation-calculation[open]");
  assert.equal(await page.locator(".calculation-raw").evaluate((el) => el.open), false);
  await page.locator(".calculation-raw > summary").click();
  assert.match(await page.locator(".calculation-text").textContent(), /area\*100 = 1200 hm²/);
  assert.equal(await page.locator(".message-footer .trace-link").count(), 0);
  await page.reload();
  await page.waitForSelector("#history button");
  await page.locator("#history button").first().click();
  await page.waitForSelector(".answer strong");
  assert.match(await page.locator(".activity-list").textContent(), /辅助计算（未审核）/);
  await page.unroute("**/api/chat");

  // Keep a request pending, then verify that stop cancels it and unlocks the composer.
  await page.route("**/api/chat", async (route) => {
    await new Promise((r) => setTimeout(r, 1500));
    await route.abort().catch(() => {});
  });
  await page.fill("#chat-input", "取消测试");
  await page.click("#send");
  await page.waitForSelector("#stop:not([hidden])");
  assert.equal(await page.locator("#new-chat").isDisabled(), true);
  await page.click("#stop");
  await page.waitForSelector("#send:not([hidden])");
  assert.match(
    await page.locator(".error-message").last().textContent(),
    /已停止/,
  );
  assert.equal(await page.locator("#new-chat").isDisabled(), false);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.click("#menu");
  await page.click("#new-chat");
  await page.screenshot({ path: `${output}/ui-mobile.png` });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
    false,
  );
  await page.click("#welcome-results");
  await page.click("#open-maintenance");
  await page.fill("#subject-search", "固碳");
  await page.click('[data-subject="RS-3"]');
  await page.waitForSelector(".trace-step");
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
    false,
  );
  await page.screenshot({ path: `${output}/ui-mobile-trace.png` });
  assert.deepEqual(errors, []);
  console.log(
    "PASS: desktop/mobile, results, trace, evidence, read-only edit boundary, trial, audit, event stream, safe links, history, cancellation.",
  );
} finally {
  await browser.close();
}
