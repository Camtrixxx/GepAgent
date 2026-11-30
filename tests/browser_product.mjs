// Real HTTP integration of the outcome workspace. Uses an isolated server/data
// directory, creates private analysis/export records, and makes no LLM calls.
import assert from "node:assert/strict";
import {createRequire} from "node:module";
import {mkdir,readFile,writeFile} from "node:fs/promises";
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const base=process.argv[2] || 'http://127.0.0.1:8781';
const output=process.env.GEP_UI_TEST_OUTPUT || 'logs/product-acceptance/browser';
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const checks=[],errors=[];
const context=await browser.newContext({viewport:{width:1440,height:1000},acceptDownloads:true});
const page=await context.newPage();
await page.emulateMedia({reducedMotion:'reduce'});
page.on('pageerror',e=>errors.push(e.message));
page.setDefaultTimeout(15000);
const passed=name=>{checks.push({name,status:'passed'});console.log(`PASS ${name}`);};
const close=()=>page.locator('[data-close="result-dialog"]').click();
const region=async(name,year)=>{
  await page.click('#context');await page.fill('#region',name);await page.fill('#year',String(year));
  await page.locator('#context-form [type="submit"]').click();
  if(await page.locator('#menu').isVisible())await page.click('#menu');
  await page.click('#nav-results');
};
try {
  await page.goto(base);
  await page.click('#nav-results');
  await page.waitForFunction(()=>document.querySelector('#catalog-content').textContent.includes('205.94'));
  assert.equal(await page.locator('#maintenance-view').isVisible(),false);
  assert.match(await page.locator('#catalog-content').innerText(),/待业务|未业务|待核对/);
  assert.equal(await page.locator('.catalog-result-row').count(),17);
  await page.screenshot({path:`${output}/results-desktop.png`,fullPage:true});
  passed('年度报告开箱可查且不冒充已审定成果');

  await page.locator('[data-outcome-action="open-result"][data-id$=":MP-1"]').click();
  await page.waitForFunction(()=>document.querySelector('#result-dialog-body').textContent.includes('未提供分项值'));
  assert.doesNotMatch(await page.locator('.outcome-detail-heading .catalog-total').innerText(),/^0 /);
  await close();passed('合计中未拆分项目不显示零或重复合计');

  await page.locator('[data-outcome-action="open-result"][data-id$=":RS-3"]').click();
  assert.equal(await page.locator('.calculation-source-details').first().evaluate(e=>e.open),false);
  await page.locator('.calculation-source-details > summary').first().click();
  await page.waitForSelector('.catalog-source blockquote');
  assert.match(await page.locator('#result-dialog-body').innerText(),/600 万元\/年/);
  assert.match(await page.locator('#result-dialog-body').innerText(),/0\.06/);
  assert.match(await page.locator('#result-dialog-body').innerText(),/表.*5-4|表.*2-1/);
  passed('固碳原值单位来源与原文可见');
  await page.locator('[data-outcome-action="recalculate"]').click();
  await page.waitForFunction(()=>document.querySelector('#outcome-action-result').textContent.includes('613.61'));
  assert.match(await page.locator('#outcome-action-result').innerText(),/57,?888|57888/);
  const analysisLink=page.locator('#outcome-action-result [data-outcome-action="open-analysis"]');
  const analysisId=await analysisLink.getAttribute('data-id');
  assert.ok(analysisId);
  await analysisLink.click();
  await page.waitForFunction(()=>document.querySelector('#result-dialog-body').textContent.includes('613.61'));
  const download=page.waitForEvent('download');
  await page.locator('[data-outcome-action="export-analysis"][data-format="docx"]').click();
  const file=await download;
  assert.match(file.suggestedFilename(),/\.docx$/);
  const path=`${output}/analysis.docx`;await file.saveAs(path);
  assert.equal((await readFile(path)).subarray(0,2).toString(),'PK');
  await close();passed('独立复算记录与真实Word导出');

  await page.locator('[data-outcome-action="open-result"][data-id$=":RS-3"]').click();
  await page.locator('summary').filter({hasText:'改变碳价做情景分析'}).click();
  await page.fill('#outcome-carbon-price','120');
  await page.locator('#outcome-scenario-form [type="submit"]').click();
  await page.waitForFunction(()=>document.querySelector('#outcome-action-result').textContent.includes('694.66'));
  assert.match(await page.locator('.outcome-detail-heading .catalog-total').innerText(),/600 万元\/年/);
  await close();passed('价格情景单独保存而不覆盖报告基准');

  await page.click('#catalog-analysis-tab');
  await page.waitForSelector('.analysis-card');
  assert.ok(await page.locator('.analysis-card').count()>=2);
  const stranger=await browser.newContext();
  const denied=await stranger.request.get(`${base}/api/analyses/${analysisId}`);
  assert.equal(denied.status(),404);
  await stranger.close();passed('分析列表与浏览器身份隔离');

  await page.click('#catalog-region-tab');
  await page.locator('[data-outcome-action="open-result"][data-id$=":GEP"]').click();
  await page.locator('[data-outcome-action="compare-previous"]').click();
  await page.waitForFunction(()=>document.querySelector('#outcome-action-result').textContent.includes('没有找到上一年度'));
  await close();passed('历史GEP缺失明确说明而不编造同比');

  await region('北京',2025);
  await page.waitForFunction(()=>document.querySelector('#catalog-content').textContent.includes('106'));
  await page.locator('.catalog-result-row').first().click();
  await page.locator('[data-outcome-action="compare-previous"]').click();
  await page.waitForFunction(()=>document.querySelector('#outcome-action-result').textContent.includes('两个时期的比较'));
  assert.match(await page.locator('#outcome-action-result').innerText(),/111/);
  assert.match(await page.locator('#outcome-action-result').innerText(),/106/);
  await close();passed('真实北京碳价两期比较且不称为GEP变化');

  await region('杭州',2024);
  await page.waitForSelector('.catalog-empty');
  assert.doesNotMatch(await page.locator('#catalog-content').innerText(),/205\.94/);
  passed('地区年份切换不沿用海淀数据');
  await region('海淀',2025);
  await page.waitForSelector('.catalog-result-row');
  await page.click('#open-maintenance');
  await page.locator('[data-subject="RS-3"]').click();
  await page.click('[data-tab="data"]');
  assert.equal(await page.locator('[data-edit]').count(),0);
  await page.click('#close-detail');
  const forbidden=await context.request.post(`${base}/api/change`,{data:{}});
  assert.equal(forbidden.status(),403);passed('匿名用户可查资料但不能修改共享参数');

  if(process.env.GEP_UI_MAINTAINER_TOKEN){
    await page.click('#settings');await page.fill('#access-token',process.env.GEP_UI_MAINTAINER_TOKEN);await page.click('#access-login');
    await page.waitForSelector('#access-logout:not([hidden])');
    assert.equal(await page.locator('#access-token').inputValue(),'');
    const persisted=await page.evaluate(()=>Object.values(localStorage).join(''));
    assert.ok(!persisted.includes(process.env.GEP_UI_MAINTAINER_TOKEN));
    await page.click('#access-logout');await page.waitForSelector('#access-login-fields:not([hidden])');
    await page.click('[data-close="settings-dialog"]');passed('维护登录退出且令牌不写浏览器存储');
  }
  await page.click('#nav-results');await page.waitForSelector('.catalog-result-row');
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.screenshot({path:`${output}/results-mobile.png`,fullPage:true});
  await page.locator('[data-outcome-action="open-result"][data-id$=":RS-3"]').click();
  assert.ok(await page.locator('#result-dialog').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await page.screenshot({path:`${output}/source-mobile.png`,fullPage:true});
  await close();passed('移动端成果列表和来源详情无横向溢出');
  assert.deepEqual(errors,[]);
} catch(error) {
  checks.push({name:'browser_product',status:'failed',message:error.message});
  await page.screenshot({path:`${output}/failure.png`,fullPage:true}).catch(()=>{});
  process.exitCode=1;console.error(error);
} finally {
  await writeFile(`${output}/results.json`,JSON.stringify({mode:'real API; isolated data; no LLM calls',checks,errors},null,2));
  await browser.close();
}
