// Opt-in real model + HTTP/SSE + browser acceptance, against an ISOLATED instance.
// GEP_RUN_LIVE_BROWSER=1 node tests/browser_live_user.mjs http://127.0.0.1:8781
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdir, writeFile } from "node:fs/promises";
const require = createRequire(import.meta.url);
const { chromium } = require("../third_party/nanobot/webui/node_modules/playwright");
assert.equal(process.env.GEP_RUN_LIVE_BROWSER, "1", "Real model calls require explicit opt-in");
const base = process.argv[2];
assert.ok(base && base !== "http://127.0.0.1:8780", "Use a separate instance with an isolated database");
const output = "logs/strict-user-20261113/live-browser";
await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
const evidence = { transport: "real model, real HTTP/SSE, real browser; no mocked requests", turns: [], errors: [] };
const persist = () => writeFile(`${output}/results.json`, JSON.stringify(evidence, null, 2));
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1050 } });
  page.on("pageerror", (error) => evidence.errors.push(error.message));
  // Observe a clone of the REAL stream. Chromium may discard its CDP response
  // body when the UI correctly closes the reader at the terminal SSE event.
  // This observer never replaces a request or supplies a response fixture.
  await page.addInitScript(() => {
    const original = window.fetch.bind(window);
    window.__liveUserResponses = [];
    window.fetch = async (input, init) => {
      const response = await original(input, init);
      if (input === "/api/chat") {
        const record = { status: response.status, request: JSON.parse(init.body) };
        window.__liveUserResponses.push(record);
        response.clone().text().then((body) => { record.body = body; })
          .catch((error) => { record.error = error.message; });
      }
      return response;
    };
  });
  await page.goto(base);
  await page.waitForFunction(() => document.querySelector("#results-summary").textContent.includes("个项目"));
  async function turn(prompt) {
    const started = Date.now();
    const index = evidence.turns.length;
    await page.fill("#chat-input", prompt);
    await page.click("#send");
    await page.waitForFunction((i) => {
      const r = window.__liveUserResponses[i];
      return r && (r.body !== undefined || r.error);
    }, index, { timeout: 300000 });
    const response = await page.evaluate((i) => window.__liveUserResponses[i], index);
    assert.equal(response.status, 200);
    assert.ok(!response.error, response.error);
    const text = response.body;
    const events = text.split(/\r?\n/).filter((line) => line.startsWith("data: ")).map((line) => JSON.parse(line.slice(6)));
    const last = events.at(-1);
    const result = { prompt, seconds: (Date.now() - started) / 1000,
      request: response.request, events, answer: last?.text };
    evidence.turns.push(result);
    await persist();
    assert.equal(last?.type, "done", JSON.stringify(last));
    await page.waitForSelector("#send:not([hidden])", { timeout: 10000 });
    assert.equal(await page.locator(".error-message").count(), 0);
    assert.ok(await page.locator(".conversation-calculation").count() > 0);
    console.log(`Real browser turn ${evidence.turns.length}: completed in ${result.seconds}s`);
    return result;
  }
  // The final step can be a difference or a ratio. Verify the actual derived
  // monetary steps as well, without mistaking the last result for a total.
  const values = (t) => t.events.filter((e) => e.calculation).flatMap((e) => {
    const c = e.calculation;
    return [c.result, ...c.steps].filter((s) => s?.value != null &&
      (s.unit?.includes("元") || (!s.unit && c.kind !== "auxiliary")))
      .map((s) => s.value * (s.unit?.includes("万元") ? 10000 : 1));
  });
  const includes = (rows, expected) => rows.some((v) => Math.abs(v - expected) < .01);
  const first = await turn("我有1000亩森林，按北京参考固碳速率，碳价111元一吨二氧化碳，只算固碳，不上网。请给我一年的总价和算法。");
  assert.ok(includes(values(first), 32722.8), `Expected annual value 32722.8, got ${values(first)}`);
  const second = await turn("面积改成1000公顷，单价仍然111元一吨二氧化碳。请重算，并说比刚才多了多少。");
  assert.ok(includes(values(second), 490842), `Expected corrected annual value 490842, got ${values(second)}`);
  assert.ok(includes(values(second), 458119.2), "Expected a traceable increase of 458119.2 yuan");
  assert.equal(first.request.session_id, second.request.session_id);
  assert.equal(first.events.concat(second.events).some((e) => e.kind === "search"), false);
  await page.screenshot({ path: `${output}/actual-conversation.png`, fullPage: true });
  const third = await turn("再用玄女数据看东经116.18到116.20、北纬40.08到40.09这块地方的森林有多大，给我地图。这次只统计这个范围，不要套刚才的1000公顷，也不用算钱。");
  const remote = third.events.find((e) => e.remote_sensing?.areas?.length)?.remote_sensing;
  assert.ok(remote, "Expected real spatial analysis activity");
  assert.equal(remote.areas.find((a) => a.name === "森林").horizontal_area_hm2, 40.34);
  const imageResponse = await page.request.get(`${base}${remote.image.url}`);
  assert.equal(imageResponse.status(), 200);
  assert.ok(imageResponse.headers()["content-type"].includes("image/png"));
  const recordResponse = await page.request.get(`${base}${remote.record_url}`);
  assert.equal(recordResponse.status(), 200);
  const record = await recordResponse.json();
  assert.equal(record.formal, false);
  evidence.record_id = record.record_id;
  await page.screenshot({ path: `${output}/actual-map.png`, fullPage: true });
  await page.reload();
  await page.locator("#history [data-chat]").first().click();
  assert.equal(await page.locator(".turn").count(), 3);
  assert.match(await page.locator(".answer").last().innerText(), /40\.34/);
  assert.ok(await page.locator(".conversation-calculation").count() >= 2);
  assert.deepEqual(evidence.errors, []);
  evidence.status = "passed";
} catch (error) {
  evidence.status = "failed";
  evidence.failure = error.message;
  throw error;
} finally {
  await persist();
  await browser.close();
}
