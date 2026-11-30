// Failure, stale-response and untrusted-source regressions for the new outcome UI.
// Real app/read APIs; only designated network failure and delay boundaries are fixtures.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdir,writeFile} from 'node:fs/promises';
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const base=process.argv[2] || 'http://127.0.0.1:8781';
const output=process.env.GEP_UI_TEST_OUTPUT || 'logs/product-acceptance/browser-edges';
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const checks=[];
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
async function run(name,fn){
 const page=await browser.newPage({viewport:{width:1360,height:1000}});await page.emulateMedia({reducedMotion:'reduce'});page.setDefaultTimeout(12000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 try {await page.goto(base);await page.click('#nav-results');await page.waitForSelector('.catalog-result-row');await fn(page);assert.deepEqual(errors,[]);checks.push({name,status:'passed'});console.log(`PASS ${name}`);}
 catch(e){checks.push({name,status:'failed',error:e.message});process.exitCode=1;console.error(`FAIL ${name}: ${e.message}`);await page.screenshot({path:`${output}/${name}.png`,fullPage:true}).catch(()=>{});}
 finally {await page.close();}
}
const openCarbon=page=>page.locator('[data-outcome-action="open-result"][data-id$=":RS-3"]').click();
const close=page=>page.locator('[data-close="result-dialog"]').click();
try{
 await run('source_markup_is_text',async page=>{
  await page.route('**/api/results/*RS-3',async route=>{const response=await route.fetch();const r=await response.json();r.source_refs=[{title:'<img src=x onerror=window.badSource=true>',quote:'<script>window.badSource=true</script>',url:'javascript:alert(1)',location:'恶意标记测试'}];await route.fulfill({json:r});});
  await openCarbon(page);await page.locator('.calculation-source-details > summary').first().click();await page.waitForSelector('.catalog-source blockquote');
  assert.match(await page.locator('#result-dialog .catalog-source').innerText(),/<script>/);
  assert.equal(await page.locator('#result-dialog .catalog-source script,#result-dialog .catalog-source img,#result-dialog .catalog-source [href^="javascript:"]').count(),0);
  assert.equal(await page.evaluate(()=>window.badSource),undefined);
 });
 await run('late_result_cannot_replace_new_selection',async page=>{
  const paused=deferred(),release=deferred();
  await page.route('**/api/results/*RS-3',async route=>{const response=await route.fetch();paused.resolve();await release.promise;await route.fulfill({response});});
  await openCarbon(page);await paused.promise;await close(page);
  await page.locator('[data-outcome-action="open-result"][data-id$=":RS-1"]').click();
  await page.waitForFunction(()=>document.querySelector('#result-dialog-title').textContent==='水源涵养');release.resolve();await page.waitForTimeout(150);
  assert.equal(await page.locator('#result-dialog-title').innerText(),'水源涵养');
  assert.match(await page.locator('.outcome-detail-heading .catalog-total').innerText(),/8\.1 亿元/);
 });
 await run('source_failure_has_actionable_message',async page=>{
  await page.route('**/api/results/*RS-3',route=>route.fulfill({status:503,json:{error:'E_TEST',message:'来源暂时不可用，请重试'}}));
  await openCarbon(page);await page.waitForFunction(()=>document.querySelector('#result-dialog-body').textContent.includes('来源暂时不可用'));
  assert.doesNotMatch(await page.locator('#result-dialog-body').innerText(),/正在读取/);
 });
 await run('catalog_refresh_cannot_cross_region',async page=>{
  const paused=deferred(),release=deferred();let once=true;
  await page.route('**/api/results?*',async route=>{if(once){once=false;const response=await route.fetch();paused.resolve();await release.promise;await route.fulfill({response});}else await route.continue();});
  await page.click('#catalog-refresh');await paused.promise;
  await page.click('#context');await page.fill('#region','杭州');await page.fill('#year','2024');await page.locator('#context-form [type="submit"]').click();
  await page.click('#nav-results');await page.waitForFunction(()=>document.querySelector('#catalog-content').textContent.includes('还没有年度成果'));
  release.resolve();await page.waitForTimeout(150);
  assert.doesNotMatch(await page.locator('#catalog-content').innerText(),/205\.94/);assert.match(await page.locator('#catalog-context').innerText(),/杭州.*2024/);
 });
 await run('export_failure_does_not_claim_download',async page=>{
  await page.route('**/api/reports',route=>route.fulfill({status:503,json:{error:'E_TEST',message:'导出服务暂时不可用'}}));
  let downloads=0;page.on('download',()=>downloads++);
  await page.locator('[data-outcome-action="export-dataset"][data-format="docx"]').click();
  await page.waitForFunction(()=>document.querySelector('#toast').textContent.includes('导出服务暂时不可用'));
  assert.equal(downloads,0);assert.equal(await page.locator('[data-outcome-action="export-dataset"][data-format="docx"]').isDisabled(),false);
 });
 await run('late_recalculation_does_not_overwrite_new_record',async page=>{
  await openCarbon(page);await page.waitForSelector('[data-outcome-action="recalculate"]');
  const paused=deferred(),release=deferred();
  await page.route('**/api/results/*/recalculate',async route=>{const response=await route.fetch();paused.resolve();await release.promise;await route.fulfill({response});});
  await page.locator('[data-outcome-action="recalculate"]').click();await paused.promise;await close(page);
  await page.locator('[data-outcome-action="open-result"][data-id$=":RS-1"]').click();await page.waitForFunction(()=>document.querySelector('#result-dialog-title').textContent==='水源涵养');
  release.resolve();await page.waitForTimeout(150);assert.doesNotMatch(await page.locator('#outcome-action-result').innerText(),/613\.61/);assert.equal(await page.locator('#result-dialog-title').innerText(),'水源涵养');
 });
 await run('zero_price_scenario_is_not_missing_data',async page=>{
  await openCarbon(page);await page.locator('summary').filter({hasText:'改变碳价做情景分析'}).click();await page.fill('#outcome-carbon-price','0');await page.locator('#outcome-scenario-form [type="submit"]').click();
  await page.waitForSelector('.outcome-calculated-value');assert.match(await page.locator('.outcome-calculated-value').innerText(),/0 元\/年/);assert.match(await page.locator('.outcome-detail-heading .catalog-total').innerText(),/600 万元/);
 });
}finally{await writeFile(`${output}/results.json`,JSON.stringify({checks},null,2));await browser.close();}
