// Real isolated APIs, calculations, saved analyses and Word files. No model calls.
// Run against a disposable service: node tests/browser_result_delivery.mjs <base>
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const base=process.argv[2];
if(!base || new URL(base).port==='8780')throw new Error('Use an explicitly supplied disposable service, not production 8780.');
const output=process.env.GEP_UI_TEST_OUTPUT || 'logs/presentation-20261130/browser-delivery';
const python=process.env.GEP_PYTHON || '/data/heyuhang/gep_env/bin/python';
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1440,height:1050},acceptDownloads:true});
const page=await context.newPage();
await page.emulateMedia({reducedMotion:'reduce'});
page.setDefaultTimeout(15000);
const checks=[],errors=[];page.on('pageerror',e=>errors.push(e.message));
const passed=name=>{checks.push({name,status:'passed'});console.log(`PASS ${name}`);};
const close=()=>page.locator('[data-close="result-dialog"]').click();
const open=async code=>{await page.locator(`[data-outcome-action="open-result"][data-id$=":${code}"]`).click();await page.waitForSelector('.outcome-detail-heading');};
try {
  await page.goto(base);await page.click('#nav-results');await page.waitForSelector('.catalog-result-row');
  assert.match(await page.locator('#catalog-content').innerText(),/已有成果.*待业务核对/);
  assert.equal(await page.locator('#catalog-content .calculation-coverage').count(),0);
  await open('RS-3');
  assert.match(await page.locator('.outcome-detail-heading').innerText(),/600 万元\/年/);
  assert.equal(await page.getByRole('button',{name:'计算这项价值',exact:true}).count(),1);
  assert.equal(await page.locator('.calculation-source-details').evaluate(e=>e.open),false);
  assert.equal(await page.locator('.outcome-calculated-value').count(),0);
  passed('available_source_is_not_presented_as_executed_calculation');

  const recalc=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/recalculate'));
  await page.getByRole('button',{name:'计算这项价值',exact:true}).click();
  const calculation=await (await recalc).json();
  assert.ok(Math.abs(calculation.result.value-6136134.466)<1e-7);
  assert.equal(calculation.calculation_summary.computed_count,1);
  assert.equal(calculation.calculation_summary.referenced_count,0);
  await page.waitForSelector('#outcome-action-result .calculation-coverage');
  assert.match(await page.locator('#outcome-action-result .outcome-calculated-value').innerText(),/613\.61 万元\/年/);
  assert.match(await page.locator('#outcome-action-result .outcome-calculated-value').innerText(),/^本次结果/);
  const computedBox=await page.locator('#outcome-action-result .outcome-calculated-value').boundingBox();
  assert.ok(computedBox.y>=0 && computedBox.y+computedBox.height<1050,'New computed headline must scroll into view');
  assert.match(await page.locator('#outcome-action-result .calculation-coverage').innerText(),/本次计算.*已计算 1 项/);
  assert.ok(await page.locator('#outcome-action-result').evaluate(e=>Boolean(e.compareDocumentPosition(document.querySelector('.outcome-detail-heading'))&Node.DOCUMENT_POSITION_FOLLOWING)));
  assert.match(await page.locator('.outcome-detail-heading').innerText(),/600 万元\/年/);
  await page.locator('#outcome-action-result .calculation-source-details > summary').click();
  assert.match(await page.locator('#outcome-action-result .catalog-source').first().innerText(),/表2-1|表 2-1/);
  await page.locator('#outcome-action-result .calculation-source-details > summary').click();
  await page.locator('#outcome-action-result').evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}));
  await page.screenshot({path:`${output}/computed-result-first.png`,fullPage:true});
  passed('executed_result_precedes_preserved_baseline_and_sources_remain_accessible');

  const exportResponse=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname==='/api/reports');
  const download=page.waitForEvent('download');
  await page.getByRole('button',{name:'下载本次计算简报',exact:true}).click();
  const exportHTTP=await exportResponse, request=exportHTTP.request().postDataJSON();
  assert.deepEqual(request.analysis_ids,[calculation.analysis_id]);assert.deepEqual(request.result_ids,[]);
  const report=await exportHTTP.json(),file=await download;
  const path=`${output}/current-calculation.docx`;await file.saveAs(path);
  assert.equal((await readFile(path)).subarray(0,2).toString(),'PK');
  const documentText=execFileSync(python,['-c','from zipfile import ZipFile;from xml.etree import ElementTree as E;import sys;z=ZipFile(sys.argv[1]);r=E.fromstring(z.read("word/document.xml"));print("\\n".join(x.text or "" for x in r.iter() if x.tag.endswith("}t")))',path],{encoding:'utf8'});
  const fullValue=documentText.match(/固碳年度价值：[^\n]*=\s*([\d,.]+)\s*元\/年/);
  assert.ok(fullValue,'The actual value step and its declared unit must be in the Word file');
  assert.ok(Math.abs(Number(fullValue[1].replaceAll(',',''))-6136134.466)<1e-7);
  assert.ok(documentText.indexOf('本次计算摘要')<documentText.indexOf('报告原值'),'Calculated summary must precede baseline comparison');
  assert.match(documentText,/106/);
  passed('download_current_computation_exports_its_actual_analysis_and_word_values');

  await close();await page.reload();await page.click('#nav-results');await page.click('#catalog-analysis-tab');
  await page.locator(`#analysis-list [data-id="${calculation.analysis_id}"]`).click();
  await page.waitForSelector('.calculation-coverage');
  assert.match(await page.locator('.calculation-coverage').first().innerText(),/已计算 1 项/);
  assert.match(await page.locator('.outcome-calculated-value').first().innerText(),/613\.61/);
  const stranger=await browser.newContext();
  assert.equal((await stranger.request.get(base+`/api/analyses/${calculation.analysis_id}`)).status(),404);
  await stranger.close();
  passed('saved_computation_keeps_coverage_and_private_ownership_after_refresh');
  await close();await page.click('#catalog-region-tab');await open('GEP');
  assert.match(await page.locator('[data-outcome-action="recalculate"]').innerText(),/计算可计算部分并汇总/);
  await page.locator('[data-outcome-action="recalculate"]').click();
  await page.waitForSelector('#outcome-action-result > .outcome-calculation > .calculation-coverage');
  const coverage=await page.locator('#outcome-action-result > .outcome-calculation > .calculation-coverage').innerText();
  assert.match(coverage,/组合计算.*已计算 10 项，另有 2 项沿用已有数据/);
  assert.match(coverage,/供给、文化.*未独立重算/);
  await page.screenshot({path:`${output}/combined-gep-boundary.png`,fullPage:true});
  passed('combined_gep_discloses_computed_and_carried_components_next_to_result');

  // Exercise the actual price controls and saved records for individual and
  // mixed calculations. A source-backed baseline must not erase scenario kind.
  for (const code of ['RS-3','GEP']) {
    await close();await open(code);
    await page.locator('summary').filter({hasText:'改变碳价做情景分析'}).click();
    await page.fill('#outcome-carbon-price','120');
    const scenarioResponse=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/recalculate'));
    await page.locator('#outcome-scenario-form [type="submit"]').click();
    const scenario=await (await scenarioResponse).json();
    assert.equal(scenario.kind,'scenario');
    assert.equal(scenario.overrides.carbon_price,120);
    const referenced=code==='GEP'?2:0,computed=code==='GEP'?10:1;
    assert.equal(scenario.calculation_summary.referenced_count,referenced);
    assert.equal(scenario.calculation_summary.computed_count,computed);
    const assertScenario=async container=>{
      const card=page.locator(container);
      assert.match(await card.locator(':scope > h3').innerText(),/情景计算/);
      const summary=card.locator(':scope > .calculation-coverage');
      assert.equal(await summary.count(),1);
      assert.match(await summary.innerText(),new RegExp(`情景计算.*已计算 ${computed} 项`));
      if(referenced) assert.match(await summary.innerText(),/另有 2 项沿用已有数据/);
      assert.equal(await card.locator(':scope > .outcome-calculated-value').count(),1);
      assert.match(await card.locator(':scope > .outcome-calculated-value').innerText(),/^本次结果/);
      assert.equal(await card.locator('.calculation-total').count(),0,'Do not render duplicate totals inside step details');
    };
    await page.waitForSelector('#outcome-action-result > .outcome-calculation > .calculation-coverage');
    await assertScenario('#outcome-action-result > .outcome-calculation');
    if(code==='GEP') {
      const carbonPart=scenario.components.find(c=>c.result_id.endsWith(':RS-3'));
      assert.equal(carbonPart.kind,'scenario');
      assert.match(carbonPart.title,/情景计算/);
      const carbonDetails=page.locator('#outcome-action-result .technical').filter({has:page.locator('summary').filter({hasText:'固碳 · 情景计算'})}).first();
      await carbonDetails.locator(':scope > summary').click();
      assert.ok(await carbonDetails.locator('.calculation-steps li').count()>0);
    }
    await page.locator('#outcome-action-result').evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}));
    await page.screenshot({path:`${output}/scenario-${code}.png`,fullPage:true});
    await page.getByRole('button',{name:'打开已保存分析',exact:true}).click();
    await page.waitForSelector('#result-dialog-body > .outcome-calculation');
    await assertScenario('#result-dialog-body > .outcome-calculation');
    passed(`${code.toLowerCase()}_scenario_labels_and_coverage_remain_consistent_in_saved_result`);
  }

  await close();await open('MP-1');
  assert.equal(await page.locator('[data-outcome-action="recalculate"]').count(),0);
  assert.equal(await page.locator('.calculation-coverage').count(),0);
  assert.match(await page.locator('.outcome-detail-heading').innerText(),/未提供分项值/);
  passed('missing_supply_breakdown_is_not_relabelled_as_an_independent_computation');
  assert.deepEqual(errors,[]);
  await writeFile(`${output}/evidence.json`,JSON.stringify({mode:'real APIs, numerical tools, saved records and Word; no model requests',checks,errors,calculation,report},null,2));
} catch(error) {checks.push({name:'delivery',status:'failed',error:error.message});throw error;}
finally {await writeFile(`${output}/results.json`,JSON.stringify({checks,errors},null,2));await browser.close();}
