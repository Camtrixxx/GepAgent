// Real accounting tools -> public events -> browser. Only the chat transport is mocked.
// No model/network search is invoked, and all tool data lives in a temporary directory.
// Run: node tests/browser_calculations.mjs [http://127.0.0.1:8780]
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("../third_party/nanobot/webui/node_modules/playwright");
const root = fileURLToPath(new URL("../", import.meta.url));
const base = process.argv[2] || "http://127.0.0.1:8780";
const output = process.env.GEP_UI_TEST_OUTPUT || "logs";
const python = process.env.GEP_PYTHON || "/data/heyuhang/gep_env/bin/python";

// Importing mcp_server creates its service, so GEP_DATA must be set before import.
const fixture = JSON.parse(execFileSync(python, ["-c", String.raw`
import json, math, os, sqlite3, tempfile
from pathlib import Path
with tempfile.TemporaryDirectory(prefix="gep-browser-trace-") as isolated:
    os.environ["GEP_DATA"] = isolated
    from gep_core.mcp_server import what_if, calculate
    from gep_web.agent import activity

    def event(call_id, name, arguments, result):
        assert not result.get("error"), result
        return activity({"call_id": call_id, "name": name, "phase": "end",
                         "arguments": arguments, "result": json.dumps(result, ensure_ascii=False)})

    base_args = {"code": "RS-3", "region": "海淀", "year": 2024, "method_id": "db11_m2",
                 "overrides": {"RS-3.S[森林]": 80, "RS-3.ECSR[森林]": .758,
                               "RS-3.SCSR[森林]": .448, "RS-3.CCO2": 111}}
    baseline = what_if(**base_args)
    raised_args = {**base_args, "overrides": {**base_args["overrides"], "RS-3.CCO2": 133.2}}
    raised = what_if(**raised_args)
    assert baseline["result"]["kind"] == raised["result"]["kind"] == "partial"
    assert math.isclose(baseline["result"]["value"], 39267.36)
    assert math.isclose(raised["result"]["value"], 47120.832)

    aux_args = {
        "purpose": "1200亩林地的年度固碳估值与碳价上涨两成的比较",
        "scope": "海淀，2024年；假设1200亩均为森林，仅估算固碳部分",
        "inputs": {
            "area": {"label": "林地面积", "value": 1200, "unit": "亩", "origin": "user", "basis": "用户提供1200亩"},
            "ecsr": {"label": "植被固碳速率", "value": .758, "unit": "吨碳/(公顷·年)", "origin": "source", "basis": "DB11/T 2059-2022 E.7参考系数"},
            "scsr": {"label": "土壤固碳速率", "value": .448, "unit": "吨碳/(公顷·年)", "origin": "source", "basis": "DB11/T 2059-2022 E.7参考系数"},
            "carbon_price": {"label": "基准碳价", "value": 111, "unit": "元/吨CO₂", "origin": "source", "basis": "仅用于来源链接显示测试 https://example.org/source <script>window.traceUnsafe=true</script>"},
            "increase": {"label": "涨价幅度", "value": .2, "unit": "比例", "origin": "user", "basis": "用户给出涨两成"}
        },
        "steps": [
            {"name": "hectares", "label": "面积换算", "expression": "area/15", "unit": "公顷"},
            {"name": "carbon_rate", "label": "合计固碳速率", "expression": "ecsr+scsr", "unit": "吨碳/(公顷·年)"},
            {"name": "annual_co2", "label": "年度二氧化碳吸收量", "expression": "hectares*carbon_rate*44/12", "unit": "吨CO₂/年"},
            {"name": "base_value", "label": "基准年度估值", "expression": "annual_co2*carbon_price", "unit": "元/年"},
            {"name": "raised_price", "label": "上涨两成后的碳价", "expression": "carbon_price*(1+increase)", "unit": "元/吨CO₂"},
            {"name": "raised_value", "label": "涨价后的年度估值", "expression": "annual_co2*raised_price", "unit": "元/年"},
            {"name": "value_increase", "label": "每年增加的价值", "expression": "raised_value-base_value", "unit": "元/年"}
        ]
    }
    auxiliary = calculate(**aux_args)
    assert math.isclose(auxiliary["result"]["value"], 7853.472)
    project = [event("baseline", "mcp_gep_what_if", base_args, baseline),
               event("raised", "mcp_gep_what_if", raised_args, raised),
               event("project-calculation", "mcp_gep_calculate", aux_args, auxiliary)]

    missing_args = {"code": "RS-6", "region": "海淀", "year": 2024, "method_id": "db11",
                    "overrides": {"RS-6.P[森林]": 600, "RS-6.S_veg[森林]": 12, "RS-6.Pwe": 20}}
    missing = what_if(**missing_args)
    assert missing["result"]["kind"] == "none"
    diagnostic_args = {
        "purpose": "错误算法复核，不是有效估值",
        "scope": "年降雨量不能代替暴雨数据，工程造价不能直接当年价值",
        "inputs": {
            "rain": {"label": "年降雨量", "value": 600, "unit": "毫米", "origin": "user", "basis": "用户提出的错误算法输入"},
            "area": {"label": "面积", "value": 12, "unit": "平方公里", "origin": "user", "basis": "用户输入"},
            "cost": {"label": "工程造价", "value": 20, "unit": "元/立方米", "origin": "user", "basis": "用户输入"}
        },
        "steps": [{"name": "invalid_amount", "label": "机械相乘，仅用于解释错误", "expression": "rain/1000*area*1000000*cost", "unit": "元"}]
    }
    diagnostic = calculate(**diagnostic_args)
    boundary = [event("missing", "mcp_gep_what_if", missing_args, missing),
                event("diagnostic", "mcp_gep_calculate", diagnostic_args, diagnostic)]

    # Intentionally omit all labels: the UI must not expose internal names as headings.
    unlabeled_args = {
        "purpose": "按2024年面积与碳价近似估算2025年海淀森林固碳",
        "scope": "海淀，2025年；采用2024年森林面积和碳价作为近似，仅估算固碳部分",
        "inputs": {
            "site_area": {"value": 15321.58, "unit": "hm²", "origin": "source", "basis": "2024年海淀森林面积15321.58公顷"},
            "plant_rate": {"value": .758, "unit": "t C/(hm²·a)", "origin": "source", "basis": "标准参考植被固碳速率"},
            "soil_rate": {"value": .448, "unit": "t C/(hm²·a)", "origin": "source", "basis": "标准参考土壤固碳速率"},
            "unit_price": {"value": 111, "unit": "元/t CO₂", "origin": "source", "basis": "2024年北京碳价作为近似值"}
        },
        "steps": [
            {"name": "carbon_mass", "expression": "(plant_rate+soil_rate)*site_area", "unit": "t C/a"},
            {"name": "co2_mass", "expression": "carbon_mass*44/12", "unit": "t CO₂/a"},
            {"name": "annual_total", "expression": "co2_mass*unit_price", "unit": "元/a"},
            {"name": "annual_ten_thousand", "expression": "annual_total/10000", "unit": "万元/a"},
            {"name": "per_area_result", "expression": "annual_total/site_area", "unit": "元/(hm²·a)"}
        ]
    }
    unlabeled = calculate(**unlabeled_args)
    assert math.isclose(unlabeled["result"]["value"], 490.842)
    display = [event("unlabeled", "mcp_gep_calculate", unlabeled_args, unlabeled)]
    db = sqlite3.connect(Path(isolated) / "gep.sqlite")
    assert all(db.execute("SELECT count(*) FROM " + table).fetchone()[0] == 0
               for table in ("evidence", "param_state", "audit"))
    db.close()
    print(json.dumps({"project": project, "boundary": boundary, "display": display}, ensure_ascii=False))
`], { cwd: root, encoding: "utf8", timeout: 30000 }));

// Preserve the old record's precision. Its source text mentions a more precise area,
// but the rendered arithmetic must use the recorded 15321.6 and 7.52047e+06 values.
const legacyDetail = `辅助计算（未审核）：按2024年面积与碳价近似估算2025年海淀森林固碳
结果：490.842 元/(hm²·a)
area = 15321.6 hm²；source：2024年海淀森林面积15321.58公顷 https://example.org/forest
ECSR = 0.758 t C/(hm²·a)；source：标准参考植被固碳速率
SCSR = 0.448 t C/(hm²·a)；source：标准参考土壤固碳速率
CCO2 = 111 元/t CO₂；source：2024年北京碳价作为近似值
annual_carbon = (ECSR+SCSR)*area = 18477.8 t C/a
annual_CO2 = annual_carbon*44/12 = 67752 t CO₂/a
annual_value = annual_CO2*CCO2 = 7.52047e+06 元/a
annual_value_wan = annual_value/10000 = 752.047 万元/a
value_per_hm2 = annual_value/area = 490.842 元/(hm²·a)`;
fixture.display.unshift({
  type: "activity", id: "legacy", kind: "calculate", state: "done",
  label: "辅助计算与估算", detail: legacyDetail,
  links: [{ title: "旧记录的来源", url: "https://example.org/forest" }],
});

await mkdir(output, { recursive: true });
const browser = await chromium.launch({ headless: true, args: ["--no-sandbox"] });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.addInitScript(() => localStorage.setItem("gep-context-v2", JSON.stringify({ region: "海淀", year: 2024 })));
  const errors = [];
  const subjectRequests = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (new URL(request.url()).pathname.startsWith("/api/subject/"))
      subjectRequests.push(request.url());
  });
  await page.goto(base);
  await page.waitForFunction(() => document.querySelector("#results-summary").textContent.includes("个项目"));

  let currentEvents = fixture.project;
  await page.route("**/api/chat", (route) => route.fulfill({
    status: 200,
    contentType: "text/event-stream",
    body: [...currentEvents, { type: "done", text: "**计算已完成。**请核对下面的本次计算过程。" }]
      .map((event) => `data: ${JSON.stringify(event)}\n\n`).join(""),
  }));
  await page.click("#new-chat");
  await page.fill("#chat-input", "1200亩林地每年固碳值多少，碳价涨两成会怎样？");
  await page.click("#send");
  await page.waitForSelector(".answer strong");
  await page.waitForSelector("#send:not([hidden])");

  const card = (id) => page.locator(`.conversation-calculation[data-calculation="${id}"]`);
  const project = card("project-calculation");
  assert.equal(await page.locator(".conversation-calculation").count(), 3);
  assert.equal(await project.evaluate((element) => element.open), true);
  assert.match(await project.locator("summary").first().textContent(), /查看计算过程/);
  const numericText = (value) => value.replaceAll(",", "").replaceAll("，", "");
  const stepText = numericText(await project.locator(".calculation-steps").innerText());
  for (const number of ["1200", "80", "1.206", "353.76", "39267.36", "133.2", "47120.832", "7853.472"])
    assert.ok(stepText.includes(number), `Missing calculation value ${number}: ${stepText}`);
  assert.match(stepText, /1200\s*[÷/]\s*15/);
  assert.match(stepText, /353\.76\s*[×*]\s*111/);
  assert.match(stepText, /47120\.832\s*[−-]\s*39267\.36/);
  await project.locator(".calculation-data summary").first().click();
  const inputText = await project.locator(".calculation-inputs").innerText();
  assert.match(inputText, /亩/);
  assert.match(inputText, /DB11\/T 2059-2022/);
  assert.match(inputText, /用户提供1200亩/);
  assert.ok(await project.locator('a[href="https://example.org/source"]').count() > 0);
  assert.equal(await project.locator("script").count(), 0);
  assert.equal(await page.evaluate(() => window.traceUnsafe), undefined);
  await project.locator(".calculation-data summary").first().click();
  assert.deepEqual(subjectRequests, [], "Conversation traces must not fetch the formal database");

  // Standard-method cards must retain the particular trial, including partial scope.
  await card("baseline").locator("summary").first().click();
  assert.match(numericText(await card("baseline").innerText()), /39267\.36/);
  assert.match(await card("baseline").innerText(), /森林/);
  assert.match(numericText(await card("baseline").locator(".calculation-steps").innerText()), /353\.76\s*[×*]\s*111/);
  await card("baseline").locator("summary").first().click();
  await card("raised").locator("summary").first().click();
  assert.match(numericText(await card("raised").innerText()), /47120\.832/);
  await card("raised").locator("summary").first().click();

  // Keyboard toggles must persist exactly as mouse toggles do.
  await project.locator("summary").first().focus();
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => !document.querySelector('[data-calculation="project-calculation"]').open);
  await page.reload();
  await page.waitForSelector("#history button");
  await page.locator("#history button").first().click();
  await page.waitForSelector('[data-calculation="project-calculation"]');
  assert.equal(await project.evaluate((element) => element.open), false);
  await project.locator("summary").first().focus();
  await page.keyboard.press("Space");
  await page.waitForFunction(() => document.querySelector('[data-calculation="project-calculation"]').open);
  assert.match(numericText(await project.locator(".calculation-steps").innerText()), /7853\.472/);
  await page.locator("#chat-input").focus();
  await project.evaluate((element) => element.scrollIntoView({ block: "start" }));
  await page.screenshot({ path: `${output}/ui-calculations.png` });

  await page.setViewportSize({ width: 390, height: 844 });
  await project.evaluate((element) => element.scrollIntoView({ block: "start" }));
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.equal(await project.evaluate((element) => element.scrollWidth > element.clientWidth + 1), false);
  await page.screenshot({ path: `${output}/ui-calculations-mobile.png` });

  currentEvents = fixture.boundary;
  await page.fill("#chat-input", "年降雨量乘面积再乘工程造价，可以当作生态价值吗？");
  await page.click("#send");
  await page.waitForSelector('[data-calculation="diagnostic"]');
  await page.waitForSelector("#send:not([hidden])");
  const diagnostic = card("diagnostic");
  assert.equal(await diagnostic.evaluate((element) => element.open), true);
  assert.match(await diagnostic.innerText(), /错误算法复核，不是有效估值/);
  assert.match(await diagnostic.innerText(), /机械相乘/);
  await card("missing").locator("summary").first().click();
  const missingText = await card("missing").innerText();
  assert.match(missingText, /缺|补|没有/);
  assert.doesNotMatch(missingText, /(?:^|[^\d])0\s*元/);

  // A separate chat covers both old text records and new structured results without labels.
  await page.setViewportSize({ width: 1440, height: 1000 });
  currentEvents = fixture.display;
  await page.click("#context");
  await page.fill("#year", "2025");
  await page.locator('#context-form button[type="submit"]').click();
  await page.fill("#chat-input", "把年度固碳价值和每公顷价值的计算展示清楚。");
  await page.click("#send");
  await page.waitForSelector('[data-calculation="unlabeled"]');
  await page.waitForSelector("#send:not([hidden])");
  assert.equal(await page.locator(".conversation-calculation").count(), 2);
  const legacy = card("legacy");
  const unlabeled = card("unlabeled");
  await legacy.locator("summary").first().click();
  const internalNames = /\b(?:area|ECSR|SCSR|CCO2|annual_carbon|annual_CO2|annual_value|annual_value_wan|value_per_hm2|site_area|plant_rate|soil_rate|unit_price|carbon_mass|co2_mass|annual_total|annual_ten_thousand|per_area_result)\b|source\s*[:：]/;
  for (const panel of [legacy, unlabeled]) {
    assert.equal(await panel.locator(".calculation-total").count(), 0,
      "The final per-hectare step must not become the annual-total headline");
    assert.doesNotMatch(await panel.locator("summary").first().innerText(), /490\.842/);
    await panel.locator(".calculation-data:not(.calculation-raw) > summary").first().click();
    const visible = await panel.innerText();
    assert.doesNotMatch(visible, internalNames);
    assert.match(visible, /公顷/);
    assert.match(visible, /年/);
    assert.match(visible, /二氧化碳/);
    assert.doesNotMatch(visible, /hm[²2]|t\s*C(?:O[₂2])?\s*\/|元\/a/);
    assert.match(numericText(visible), /490\.842/);
  }
  const legacySteps = numericText(await legacy.locator(".calculation-steps").innerText());
  assert.match(legacySteps, /7520470/);
  assert.match(legacySteps, /67752/);
  assert.doesNotMatch(legacySteps, /7520474\.97036|67752\.02676/);
  const legacyInputValues = await legacy.locator(".calculation-input > div > span").allTextContents();
  assert.match(numericText(legacyInputValues[0]), /15321\.6(?:\s|$)/);
  assert.doesNotMatch(numericText(legacyInputValues[0]), /15321\.58/);
  const unlabeledSteps = numericText(await unlabeled.locator(".calculation-steps").innerText());
  assert.match(unlabeledSteps, /7520474\.97036/);
  assert.match(unlabeledSteps, /490\.842/);
  assert.match(unlabeledSteps, /步骤1/);
  assert.match(await unlabeled.locator(".calculation-inputs").innerText(), /输入1/);
  for (const panel of [legacy, unlabeled]) {
    const steps = panel.locator(".calculation-steps > li");
    assert.equal(await steps.count(), 5);
    assert.match(await steps.nth(2).innerText(), /元\s*\/\s*年/);
    assert.match(await steps.nth(4).innerText(), /490\.842/);
    assert.match(await steps.nth(4).innerText(), /公顷.*年/);
  }

  // Original records remain inspectable, but code-facing names are not in the normal view.
  const raw = legacy.locator("details.calculation-raw");
  assert.equal(await raw.evaluate((element) => element.open), false);
  await raw.locator("summary").click();
  const rawText = await raw.locator(".calculation-text").innerText();
  assert.match(rawText, /area = 15321\.6/);
  assert.match(rawText, /annual_value = annual_CO2\*CCO2 = 7\.52047e\+06/);
  assert.match(rawText, /source：/);
  await raw.locator("summary").click();
  await unlabeled.locator(".calculation-formula summary").first().click();
  assert.match(await unlabeled.locator(".calculation-formula[open]").innerText(), /plant_rate/);
  await unlabeled.locator(".calculation-formula summary").first().click();
  await page.locator("#chat-input").focus();
  await legacy.evaluate((element) => element.scrollIntoView({ block: "start" }));
  await page.screenshot({ path: `${output}/ui-calculations-readable.png` });

  await page.reload();
  await page.waitForSelector("#history button");
  await page.locator("#history button").first().click();
  await page.waitForSelector('[data-calculation="legacy"][open]');
  assert.doesNotMatch(await legacy.innerText(), internalNames);
  assert.match(numericText(await legacy.locator(".calculation-steps").innerText()), /7520470/);
  await page.setViewportSize({ width: 390, height: 844 });
  await legacy.evaluate((element) => element.scrollIntoView({ block: "start" }));
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  assert.equal(await legacy.evaluate((element) => element.scrollWidth > element.clientWidth + 1), false);
  await page.screenshot({ path: `${output}/ui-calculations-readable-mobile.png` });
  assert.deepEqual(subjectRequests, []);
  assert.deepEqual(errors, []);
  console.log("PASS: real trial/auxiliary calculations, numeric substitutions, readable labels/units, legacy precision and raw records, inputs and sources, partial/missing scope, diagnostic purpose, local history, keyboard toggles, mobile layout; no formal-data writes or model calls.");
} finally {
  await browser.close();
}
