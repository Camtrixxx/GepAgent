// Deterministic browser regressions for ordinary user actions under delayed,
// failed and interrupted requests. Chat/evidence transports are fixtures;
// the app, navigation, history, forms and accounting reads are real.
// No model calls and no writes to formal accounting records.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir, writeFile } from "node:fs/promises";
const require = createRequire(import.meta.url);
const { chromium } = require("../third_party/nanobot/webui/node_modules/playwright");
const base = process.argv[2] || "http://127.0.0.1:8780";
const output = process.env.GEP_UI_TEST_OUTPUT || "logs/strict-user-20261113/ui";
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
const results = [];
const deferred = () => {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
};
const sse = (events) => events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join("");
async function ready(page) {
  await page.goto(base);
  await page.waitForFunction(() => document.querySelector("#results-summary").textContent.includes("个项目"));
}
async function withEvidenceButton(page) {
  // A deterministic evidence control is required even for a fresh empty workspace.
  // Preserve the real subject/parameter response and attach only a UI fixture.
  await page.route("**/api/subject/RS-3?*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.plan.params[0].evidence = { id: 101, source: "界面测试来源1" };
    body.plan.params[1].evidence = { id: 102, source: "界面测试来源2" };
    await route.fulfill({ json: body });
  });
}
async function send(page, text) {
  await page.fill("#chat-input", text);
  await page.click("#send");
  await page.waitForSelector("#send:not([hidden])");
}
async function test(name, run) {
  if (process.env.GEP_UI_CASE && process.env.GEP_UI_CASE !== name) return;
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.emulateMedia({ reducedMotion: "reduce" });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  try {
    await run(page);
    assert.deepEqual(errors, [], "Unexpected browser errors");
    results.push({ name, status: "passed" });
  } catch (error) {
    results.push({ name, status: "failed", error: error.message, browser_errors: errors });
  } finally {
    await page.screenshot({ path: `${output}/${name}.png`, fullPage: true }).catch(() => {});
    await page.close();
    console.log(`${results.at(-1).status.toUpperCase()}: ${name}`);
  }
}
try {
  await test("data_to_conversation", async (page) => {
    await ready(page);
    await page.click("#nav-results");
    await page.click("#nav-data");
    await page.locator("#data-view [data-prompt]").click();
    assert.equal(await page.locator("#chat-view").isVisible(), true, "Data CTA must open the chat composer");
    assert.match(await page.locator("#chat-input").inputValue(), /玄女遥感数据/);
    assert.equal(await page.locator("#chat-input").evaluate((el) => document.activeElement === el), true);
  });

  await test("previous_chat_cannot_repaint_new_chat", async (page) => {
    const overviewPaused = deferred(), releaseOverview = deferred();
    let blockNext = false;
    await page.route("**/api/overview?*", async (route) => {
      if (blockNext) {
        blockNext = false;
        const response = await route.fetch();
        overviewPaused.resolve();
        await releaseOverview.promise;
        await route.fulfill({ response });
      } else await route.continue();
    });
    await page.route("**/api/chat", (route) => {
      const { message } = route.request().postDataJSON();
      return route.fulfill({ contentType: "text/event-stream", body: sse([{ type: "done", text: `回答：${message}` }]) });
    });
    await ready(page);
    blockNext = true;
    await send(page, "第一个独立问题");
    await overviewPaused.promise;
    await page.click("#new-chat");
    await send(page, "第二个独立问题");
    await page.waitForFunction(() => document.querySelector(".answer")?.textContent.includes("第二个独立问题"));
    releaseOverview.resolve();
    await page.waitForTimeout(300);
    assert.equal(await page.locator(".user-message").textContent(), "第二个独立问题", "Old turn completion must not replace the selected conversation");
    assert.match(await page.locator(".answer").textContent(), /第二个独立问题/);
  });

  await test("source_dialog_keeps_selected_evidence", async (page) => {
    await withEvidenceButton(page);
    const firstPaused = deferred(), releaseFirst = deferred();
    let requestIndex = 0;
    const source = (id) => ({ id, source: `证据来源${id}`, value: id, unit: "公顷", data_year: 2025,
      scope: "海淀", snippet: `来源${id}的原文`, grade: "B", created_at: 1 });
    await page.route("**/api/evidence/*", async (route) => {
      requestIndex += 1;
      const index = requestIndex;
      if (index === 1) {
        firstPaused.resolve();
        await releaseFirst.promise;
      }
      await route.fulfill({ json: source(index) });
    });
    await ready(page);
    await page.click("#nav-results");
    await page.click("#open-maintenance");
    await page.click('[data-subject="RS-3"]');
    await page.click('[data-tab="data"]');
    const evidence = page.locator(".data-actions [data-evidence]");
    await evidence.nth(0).click();
    await firstPaused.promise;
    await page.click('[data-close="source-dialog"]');
    await evidence.nth(1).click();
    await page.waitForFunction(() => document.querySelector("#source-body").textContent.includes("证据来源2"));
    releaseFirst.resolve();
    await page.waitForTimeout(300);
    assert.match(await page.locator("#source-body").textContent(), /证据来源2/, "The latest source selected must retain its own evidence");
    assert.doesNotMatch(await page.locator("#source-body").textContent(), /证据来源1/);
  });

  await test("source_failure_is_visible_in_dialog", async (page) => {
    await withEvidenceButton(page);
    await page.route("**/api/evidence/*", (route) => route.fulfill({ status: 503, json: { detail: "来源服务暂时不可用" } }));
    await ready(page);
    await page.click("#nav-results");
    await page.click("#open-maintenance");
    await page.click('[data-subject="RS-3"]');
    await page.click('[data-tab="data"]');
    await page.locator(".data-actions [data-evidence]").first().click();
    await page.waitForTimeout(200);
    assert.match(await page.locator("#source-body").textContent(), /来源服务暂时不可用/);
    assert.doesNotMatch(await page.locator("#source-body").textContent(), /正在读取/);
  });

  await test("reload_preserves_partial_answer_and_interruption", async (page) => {
    await page.addInitScript(() => {
      const original = window.fetch;
      window.fetch = async (input, init) => {
        if (input !== "/api/chat") return original(input, init);
        const encoder = new TextEncoder();
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(encoder.encode('data: {"type":"activity","id":"search1","kind":"search","label":"搜索网页","state":"running","detail":"森林面积"}\n\n'));
            controller.enqueue(encoder.encode('data: {"type":"delta","text":"已找到一份森林面积资料，继续核对中。"}\n\n'));
            controller.enqueue(encoder.encode('data: {"type":"status","text":"继续查找资料"}\n\n'));
          },
        });
        return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
      };
    });
    await ready(page);
    await page.fill("#chat-input", "用户刷新了尚未完成的回答");
    await page.click("#send");
    await page.waitForFunction(() => document.querySelector(".answer")?.textContent.includes("已找到"));
    await page.reload();
    await page.locator("#history [data-chat]").first().click();
    assert.match(await page.locator(".answer").textContent(), /已找到一份森林面积资料/);
    assert.match(await page.locator(".error-message").textContent(), /中断|未完成/);
    await page.locator(".activity > summary").click();
    assert.match(await page.locator(".activity-list").textContent(), /已中止/);
    assert.equal(await page.locator("#send").isVisible(), true);
  });

  await test("completed_answer_survives_reload_and_storage_failure", async (page) => {
    await page.addInitScript(() => {
      const original = window.fetch;
      window.fetch = async (input, init) => {
        if (input !== "/api/chat") return original(input, init);
        return new Response(new ReadableStream({
          start(controller) {
            // A valid terminal event with a proxy that leaves the connection open.
            controller.enqueue(new TextEncoder().encode('data: {"type":"done","text":"这是完整回答。"}\n\n'));
          },
        }), { headers: { "Content-Type": "text/event-stream" } });
      };
    });
    await ready(page);
    await send(page, "已经完成的回答应该保留");
    await page.reload();
    await page.locator("#history [data-chat]").first().click();
    assert.match(await page.locator(".answer").textContent(), /这是完整回答/);
    assert.equal(await page.locator(".error-message").count(), 0, "Completed answers are never restored as interrupted");
    await page.evaluate(() => {
      Storage.prototype.setItem = () => { throw new DOMException("Storage is full", "QuotaExceededError"); };
    });
    await send(page, "浏览器存储已满时仍可正常提问");
    assert.equal(await page.locator(".turn").count(), 2);
    assert.match(await page.locator(".answer").last().textContent(), /这是完整回答/);
    assert.equal(await page.locator(".error-message").count(), 0);
    assert.equal(await page.locator("#new-chat").isDisabled(), false);
  });

  await test("closed_edit_cannot_reuse_another_source", async (page) => {
    await page.route("**/api/access", route => route.fulfill({json:{role:"maintainer",can_edit:true}}));
    const sourcePaused = deferred(), releaseSource = deferred();
    const snapshots = [], checks = [];
    await page.route("**/api/source/text", async (route) => {
      const body = route.request().postDataJSON();
      snapshots.push(body.text);
      const index = snapshots.length;
      if (index === 1) {
        sourcePaused.resolve();
        await releaseSource.promise;
      }
      await route.fulfill({ json: { snapshot: `/isolated-source-${index}.txt` } });
    });
    await page.route("**/api/check", (route) => {
      checks.push(route.request().postDataJSON());
      return route.fulfill({ json: { check_state: "V1", results: [] } });
    });
    await ready(page);
    await page.click("#nav-results");
    await page.click("#open-maintenance");
    await page.click('[data-subject="RS-3"]');
    await page.click('[data-tab="data"]');
    const editButtons = page.locator(".data-actions [data-edit]");
    const fill = async (text) => {
      await page.fill('#edit-form [name="value"]', "12");
      await page.fill('#edit-form [name="source"]', text);
      await page.fill("#src-text", text);
      await page.fill('#edit-form [name="snippet"]', text);
      if (await page.locator('#edit-form [name="reason"]').isVisible())
        await page.fill('#edit-form [name="reason"]', "隔离界面测试");
    };
    await editButtons.nth(0).click();
    await fill("第一个参数的来源包含数值12");
    await page.click("#edit-check");
    await sourcePaused.promise;
    await page.click('[data-close="edit-dialog"]');
    await editButtons.nth(1).click();
    await fill("第二个参数的独立来源包含数值12");
    releaseSource.resolve();
    await page.waitForTimeout(250);
    await page.click("#edit-check");
    await page.waitForFunction(() => !document.querySelector("#edit-check").disabled);
    assert.equal(snapshots.length, 2, "A later edit must save its own source instead of reusing a closed dialog's pending snapshot");
    assert.equal(checks.length, 1, "The closed edit must not continue validation with its stale response");
    assert.equal(checks.at(-1).snapshot, "/isolated-source-2.txt");
    assert.equal(checks.at(-1).source, "第二个参数的独立来源包含数值12");
  });

  await test("failure_retry_and_context_history_mobile", async (page) => {
    const requests = [];
    let fail = true;
    await page.route("**/api/chat", (route) => {
      const body = route.request().postDataJSON();
      requests.push(body);
      return route.fulfill(fail ? { status: 503, json: { detail: "temporarily unavailable" } } : {
        contentType: "text/event-stream", body: sse([{ type: "done", text: `测试回答：${body.region} ${body.year}` }]),
      });
    });
    await ready(page);
    await send(page, "失败后还可以继续问吗");
    assert.match(await page.locator(".error-message").textContent(), /无法连接/);
    fail = false;
    await send(page, "再试一次");
    assert.match(await page.locator(".answer").last().textContent(), /海淀 2025/);
    assert.equal(requests[0].session_id, requests[1].session_id);
    await page.click("#context");
    await page.fill("#region", "杭州");
    await page.fill("#year", "2024");
    await page.locator('#context-form button[type="submit"]').click();
    await send(page, "新地区的问题");
    assert.equal(requests[2].region, "杭州");
    assert.equal(requests[2].year, 2024);
    assert.notEqual(requests[1].session_id, requests[2].session_id);
    await page.locator("#history [data-chat]").nth(1).click();
    assert.match(await page.locator("#context-label").textContent(), /海淀.*2025/);
    assert.equal(await page.locator(".turn").count(), 2);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.click("#menu");
    await page.click("#nav-results");
    await page.click("#nav-data");
    assert.equal(await page.locator("#sidebar-shade").isVisible(), false);
    assert.equal(await page.locator("#data-view").isVisible(), true);
  });
} finally {
  await writeFile(`${output}/results.json`, JSON.stringify({ transport: "deterministic fixtures for concurrency and failure paths; real app and read-only accounting APIs", results }, null, 2));
  await browser.close();
}
if (results.some((result) => result.status === "failed")) process.exitCode = 1;
