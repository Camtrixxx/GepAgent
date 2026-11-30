// Real disposable API/UI tests; no model calls or supplied response fixtures.
// node tests/browser_supply_statistics.mjs http://127.0.0.1:8784
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const base=process.argv[2];
assert.ok(base && new URL(base).port!=='8780','Use an explicit disposable service, not production 8780');
const output=process.env.GEP_UI_TEST_OUTPUT || 'logs/supply-20261130/browser-supply';
const python=process.env.GEP_PYTHON || '/data/heyuhang/gep_env/bin/python';
const original='haidian-2025-report-v1',statistics='haidian-2025-supply-statistics-v1';
const values=[275360000,177343000,0,0],display=['2.7536 亿元/年','1.77343 亿元/年','0 元/年','0 元/年'];
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1440,height:1080},acceptDownloads:true});
const page=await context.newPage();await page.emulateMedia({reducedMotion:'reduce'});page.setDefaultTimeout(15000);
const evidence={mode:'Real isolated APIs, statistical calculation, downloads and browser; no model calls or response fixtures',checks:[],errors:[],documents:[]};
const passed=name=>{evidence.checks.push({name,status:'passed'});console.log(`PASS ${name}`);};
page.on('pageerror',error=>evidence.errors.push(error.message));
page.on('request',request=>{if(new URL(request.url()).pathname==='/api/chat')evidence.errors.push('Unexpected model request');});
const close=()=>page.locator('[data-close="result-dialog"]').click();
const open=async id=>{await page.locator(`[data-outcome-action="open-result"][data-id="${id}"]`).first().click();await page.waitForSelector('.outcome-detail-heading');};
const get=async path=>{const response=await context.request.get(base+path);assert.equal(response.status(),200);return response.json();};
async function download(buttonName,fileName) {
  const reportResponse=page.waitForResponse(r=>r.request().method()==='POST' && new URL(r.url()).pathname==='/api/reports');
  const wait=page.waitForEvent('download');await page.getByRole('button',{name:buttonName,exact:true}).click();
  const response=await reportResponse;assert.equal(response.status(),200);const report=await response.json();
  const file=await wait;assert.equal(await file.failure(),null);const path=`${output}/${fileName}.docx`;await file.saveAs(path);
  const bytes=await readFile(path);assert.equal(bytes.subarray(0,2).toString(),'PK');
  const text=execFileSync(python,['-c','from zipfile import ZipFile;from xml.etree import ElementTree as E;import sys;z=ZipFile(sys.argv[1]);r=E.fromstring(z.read("word/document.xml"));print("\\n".join(x.text or "" for x in r.iter() if x.tag.endswith("}t")))',path],{encoding:'utf8',maxBuffer:8*1024*1024});
  await writeFile(`${output}/${fileName}.txt`,text);
  const manifest=await get(report.download_url.replace(/\/download$/,'/manifest'));
  await writeFile(`${output}/${fileName}-manifest.json`,JSON.stringify(manifest,null,2));
  evidence.documents.push({fileName,sha256:createHash('sha256').update(bytes).digest('hex'),bytes:bytes.length,report_id:report.id});
  return {text,manifest,request:response.request().postDataJSON(),report};
}
try {
  await page.goto(base);await page.click('#nav-results');await page.waitForSelector('.catalog-result-row');
  const before=await get(`/api/datasets/${original}`);evidence.original_before=before;
  assert.equal(await page.locator('#catalog-dataset').inputValue(),original);
  assert.equal(await page.locator('.catalog-result-row').count(),17);
  assert.equal((await page.locator('#result-count').innerText()).trim(),'17');
  assert.equal(await page.locator('.catalog-category-main').count(),3);
  assert.match(await page.locator('.catalog-summary > .catalog-summary-top .catalog-total').innerText(),/205\.94/);
  assert.match(await page.locator(`[data-id="${original}:SUPPLY"]`).first().innerText(),/14\.2 亿元/);
  const supplement=page.locator(`.catalog-categories [data-id="${statistics}:SUPPLY"]`);
  assert.match(await supplement.innerText(),/2025 行业产值参考.*4\.52703 亿元\/年.*非GEP净贡献/s);
  await page.screenshot({path:`${output}/supply-overview-desktop.png`,fullPage:true});
  passed('default_report_keeps_17_indicators_and_three_categories_with_separate_statistics_reference');

  for(let n=1;n<=4;n++) {
    const row=page.locator(`.catalog-result-row[data-id="${original}:MP-${n}"]`);
    assert.match(await row.innerText(),/2025 行业产值参考/);assert.ok((await row.innerText()).includes(display[n-1]));
    assert.match(await row.innerText(),/原报告未拆分.*|非GEP净贡献/);
    await row.click();await page.waitForSelector('.outcome-supplements');
    assert.match(await page.locator('.outcome-detail-heading').innerText(),/未提供分项值/);
    assert.equal(await page.locator('[data-outcome-action="recalculate"]').count(),0);
    assert.ok(await page.locator('.outcome-supplements').evaluate(e=>Boolean(e.compareDocumentPosition(document.querySelector('.outcome-detail-heading'))&Node.DOCUMENT_POSITION_FOLLOWING)));
    await open(`${statistics}:MP-${n}`);
    assert.equal((await page.locator('.outcome-detail-heading .catalog-total').innerText()).trim(),display[n-1]);
    assert.match(await page.locator('.outcome-detail-heading').innerText(),/2025/);
    assert.equal(await page.locator('[data-outcome-action="recalculate"]').count(),0);
    const actual=await get(`/api/results/${statistics}:MP-${n}`);assert.equal(actual.value,values[n-1]);assert.equal(actual.kind,'statistical_reference');
    await page.locator('.calculation-source-details > summary').click();
    assert.ok(await page.locator('.catalog-source blockquote').count()>0);
    assert.ok(await page.locator('.catalog-source a[href^="https://"]').count()>0);
    assert.match(await page.locator('#result-dialog-body').innerText(),/非GEP净贡献/);
    if(n===3)await page.screenshot({path:`${output}/official-zero-with-source.png`,fullPage:true});
    await close();
  }
  passed('all_four_official_values_including_real_zeroes_are_visible_without_filling_report_nulls');

  await open(`${original}:SUPPLY`);
  const reference=await download('下载结果与参考','supply-reference-and-original');
  assert.deepEqual(reference.request.result_ids,[`${original}:SUPPLY`,`${statistics}:SUPPLY`]);
  assert.equal(reference.manifest.results.filter(r=>r.id===`${statistics}:SUPPLY`).length,1);
  assert.equal(reference.manifest.results.find(r=>r.id===`${original}:SUPPLY`).value,1420000000);
  assert.equal(reference.manifest.results.find(r=>r.id===`${statistics}:SUPPLY`).value,452703000);
  assert.match(reference.text,/补充统计参考/);assert.match(reference.text,/452,?703,?000/);assert.match(reference.text,/2025/);
  assert.match(reference.text,/非GEP|不计入原GEP|不等同于GEP/);
  assert.match(reference.text,/SHA256/);
  passed('reference_export_preserves_original_and_statistics_once_with_distinct_scope_and_source');
  await close();await open(`${statistics}:SUPPLY`);
  assert.equal(await page.getByRole('button',{name:'核对统计合计',exact:true}).count(),1);
  assert.equal(await page.locator('#outcome-carbon-price').count(),0);
  const response=page.waitForResponse(r=>r.request().method()==='POST'&&new URL(r.url()).pathname.endsWith('/recalculate'));
  await page.getByRole('button',{name:'核对统计合计',exact:true}).click();
  const calculation=await (await response).json();evidence.calculation=calculation;
  assert.equal(calculation.result.value,452703000);assert.equal(calculation.kind,'statistical_aggregation');
  assert.deepEqual(calculation.inputs.map(i=>i.value),values);
  assert.equal(calculation.calculation_summary.computed_count,0);assert.equal(calculation.calculation_summary.referenced_count,4);
  assert.equal(calculation.comparison.absolute,0);assert.equal(calculation.comparison.published_statistical_value,452703000);
  await page.waitForSelector('#outcome-action-result .calculation-coverage');
  assert.match(await page.locator('#outcome-action-result .outcome-calculated-value').innerText(),/本次统计合计：4\.52703 亿元\/年/);
  assert.match(await page.locator('#outcome-action-result .calculation-coverage').innerText(),/统计汇总.*已核对 4 项官方统计值并求和/);
  assert.doesNotMatch(await page.locator('#outcome-action-result .calculation-coverage strong').innerText(),/已计算|本次计算/);
  assert.match(await page.locator('#outcome-action-result .catalog-caution').first().innerText(),/同表公布合计：4\.52703.*求和差额：0 元\/年/);
  assert.doesNotMatch(await page.locator('#outcome-action-result .catalog-caution').first().innerText(),/未提供数值/);
  assert.match(await page.locator('#outcome-action-result .calculation-steps').innerText(),/275360000.*177343000.*0.*0.*452,703,000/s);
  await page.screenshot({path:`${output}/statistical-sum.png`,fullPage:true});
  passed('actual_statistical_sum_has_four_referenced_inputs_and_no_claim_of_independent_gep_calculation');

  const computed=await download('下载本次统计简报','actual-statistical-sum');
  assert.deepEqual(computed.request.analysis_ids,[calculation.analysis_id]);assert.deepEqual(computed.request.result_ids,[]);
  assert.match(computed.text,/452,?703,?000/);assert.match(computed.text,/统计汇总/);assert.match(computed.text,/275,?360,?000/);assert.match(computed.text,/177,?343,?000/);
  const outsider=await browser.newContext();
  try {for(const path of [`/api/analyses/${calculation.analysis_id}`,computed.report.download_url])assert.equal((await outsider.request.get(base+path)).status(),404);}
  finally {await outsider.close();}
  await close();await page.reload();await page.click('#nav-results');await page.click('#catalog-analysis-tab');
  await page.locator(`#analysis-list [data-id="${calculation.analysis_id}"]`).click();await page.waitForSelector('.calculation-coverage');
  assert.match(await page.locator('.calculation-coverage').first().innerText(),/统计汇总.*已核对 4 项官方统计值/);
  assert.match(await page.locator('.outcome-calculated-value').first().innerText(),/4\.52703/);
  passed('saved_statistics_and_real_word_retain_value_provenance_and_browser_ownership');
  await close();await page.click('#catalog-region-tab');

  await page.selectOption('#catalog-dataset',statistics);await page.waitForSelector(`.catalog-result-row[data-id="${statistics}:MP-1"]`);
  assert.equal(await page.locator('.catalog-result-row').count(),4);
  assert.equal(await page.locator('.catalog-category-main').count(),1);
  assert.match(await page.locator('.catalog-category-main').innerText(),/4\.52703/);
  assert.doesNotMatch(await page.locator('.catalog-summary').innerText(),/205\.94|14\.2 亿元/);
  await page.selectOption('#catalog-dataset',original);await page.waitForSelector(`.catalog-result-row[data-id="${original}:MP-1"]`);
  assert.equal(await page.locator('.catalog-result-row').count(),17);
  passed('statistics_dataset_is_separate_from_gep_categories_and_explicitly_selectable');

  await page.click('#context');await page.fill('#region','海淀');await page.fill('#year','2024');await page.locator('#context-form [type="submit"]').click();await page.click('#nav-results');
  await page.waitForFunction(()=>document.querySelector('#catalog-content').textContent.includes('还没有年度成果'));
  assert.doesNotMatch(await page.locator('#catalog-content').innerText(),/4\.52703|2\.7536|1\.77343/);
  await page.click('#context');await page.fill('#year','2025');await page.locator('#context-form [type="submit"]').click();await page.click('#nav-results');await page.waitForSelector('.catalog-result-row');
  assert.equal(await page.locator('#catalog-dataset').inputValue(),original);
  passed('statistics_never_fall_back_into_another_year');

  await page.setViewportSize({width:390,height:844});await page.reload();await page.click('#menu');await page.click('#nav-results');await page.waitForSelector('.catalog-result-row');
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1));
  assert.match(await page.locator(`.catalog-categories [data-id="${statistics}:SUPPLY"]`).innerText(),/4\.52703/);
  await page.screenshot({path:`${output}/supply-mobile.png`,fullPage:true});
  await open(`${original}:MP-3`);assert.ok(await page.evaluate(()=>document.querySelector('#result-dialog').scrollWidth<=document.querySelector('#result-dialog').clientWidth+1));
  assert.match(await page.locator('.outcome-supplements').innerText(),/0 元\/年/);await close();
  passed('mobile_overview_and_reference_detail_remain_readable_without_horizontal_overflow');
  const after=await get(`/api/datasets/${original}`);assert.deepEqual(after,before);
  const gep=await context.request.post(`${base}/api/results/${original}:GEP/recalculate`,{data:{}});assert.equal(gep.status(),200);const total=await gep.json();
  assert.ok(Math.abs(total.result.value-20594005966.819767)<1e-4);
  assert.equal(total.calculation_summary.computed_count,10);assert.equal(total.calculation_summary.referenced_count,2);
  assert.equal(total.calculation_summary.referenced_items.find(i=>i.result_id===`${original}:SUPPLY`).value,1420000000);
  assert.deepEqual(evidence.errors,[]);
  passed('original_report_and_gep_ten_plus_two_calculation_are_unchanged');
  evidence.status='passed';
}catch(error){evidence.status='failed';evidence.failure=error.message;await page.screenshot({path:`${output}/failure.png`,fullPage:true}).catch(()=>{});throw error;}
finally {await writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));await browser.close();}
