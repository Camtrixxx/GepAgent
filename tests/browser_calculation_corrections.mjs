// Real UI; controlled SSE and saved-analysis fixtures. Server persistence and
// report rendering are covered separately by Python and real-model acceptance.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdir,writeFile} from 'node:fs/promises';
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const base=process.argv[2] || 'http://127.0.0.1:8783';
const output=process.env.GEP_UI_TEST_OUTPUT || 'logs/optimization-20261126/root/corrections-browser';
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const page=await browser.newPage({viewport:{width:1440,height:1000}});
const evidence={mode:'real UI; explicit SSE and saved-analysis fixtures; no model calls',checks:[],errors:[]};
page.on('pageerror',error=>evidence.errors.push(error.message));
const oldId='a'.repeat(32),newId='b'.repeat(32),analysisId='c'.repeat(32);
const wrong={kind:'auxiliary',calculation_id:oldId,title:'人均金额',scope:'更正流程验收假设',
  inputs:[{name:'total',label:'总金额',value:10000,unit:'元',basis:'验收假设'}],
  steps:[{name:'per_person',label:'人均金额',expression:'total/100',substituted:'10000 / 100',value:100,unit:'万元/人'}],
  result:{label:'人均金额',value:100,unit:'万元/人'}};
const correction={...wrong,calculation_id:newId,supersedes_calculation_id:oldId,
  correction_reason:'原步骤把元错标为万元',review_status:'corrected',applied_correction_reason:'原步骤把元错标为万元',
  steps:[{name:'per_person',label:'人均金额',expression:'total/100',substituted:'10000 / 100',value:100,unit:'元/人'}],
  result:{label:'人均金额',value:100,unit:'元/人'}};
const savedOld={...wrong,review_status:'superseded',superseded_by:newId,correction_reason:correction.correction_reason};
try {
  await page.addInitScript(()=>{
    const original=window.fetch.bind(window);
    window.fetch=(url,options)=>{
      if(url!=='/api/chat') return original(url,options);
      const stream=new ReadableStream({start(controller){
        window.emit=e=>controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(e)}\n\n`));
        window.closeCorrectionStream=()=>controller.close();
      }});
      return Promise.resolve(new Response(stream,{headers:{'Content-Type':'text/event-stream'}}));
    };
  });
  await page.route(`**/api/analyses/${analysisId}`,route=>route.fulfill({json:{
    id:analysisId,title:'更正流程核查',region:'海淀',year:2025,status:'complete',
    calculations:[savedOld,correction],events:[],source_refs:[],reports:[],answer:'更正后为100元/人。'
  }}));
  await page.goto(base);await page.fill('#chat-input','核对人均金额，并保留更正过程。');await page.click('#send');
  await page.waitForFunction(()=>typeof window.emit==='function');
  await page.evaluate(c=>emit({type:'activity',id:'old-call',kind:'calculate',state:'done',label:'计算',calculation:c}),wrong);
  await page.waitForSelector('[data-calculation="old-call"]');
  assert.doesNotMatch(await page.locator('[data-calculation="old-call"] > summary').innerText(),/已更正/);
  await page.evaluate(({correction,oldId,newId})=>emit({type:'activity',id:'new-call',kind:'calculate',state:'done',label:'更正计算',
    calculation:correction,calculation_updates:[{event_id:'old-call',calculation_id:oldId,review_status:'superseded',
      superseded_by:newId,correction_reason:correction.correction_reason},
      {event_id:'new-call',calculation_id:newId,review_status:'corrected',applied_correction_reason:correction.correction_reason}]}),{correction,oldId,newId});
  await page.waitForFunction(()=>document.querySelector('[data-calculation="old-call"] > summary').textContent.includes('已更正'));
  assert.match(await page.locator('[data-calculation="old-call"] .calculation-review').textContent(),/不作为本次结论.*错标/);
  assert.match(await page.locator('[data-calculation="old-call"] .calculation-steps').textContent(),/100.*万元/);
  assert.match(await page.locator('[data-calculation="new-call"] .calculation-review').textContent(),/仍待业务核对/);
  evidence.checks.push('Correction is visible before the final answer; original arithmetic preserved with an explicit obsolete marker');
  await page.evaluate(analysisId=>{emit({type:'done',text:'更正后为100元/人。',analysis_id:analysisId});closeCorrectionStream();},analysisId);
  await page.waitForSelector('#send:not([hidden])');
  await page.waitForFunction(()=>localStorage.getItem('gep-chats-v2')?.includes('superseded'));
  await page.reload();await page.locator('#history [data-chat]').first().click();
  assert.match(await page.locator('[data-calculation="old-call"] > summary').innerText(),/已更正/);
  evidence.checks.push('Refresh preserves explicit correction markers');
  await page.locator(`.turn [data-outcome-action="open-analysis"][data-id="${analysisId}"]`).click();
  await page.waitForSelector('.outcome-calculation');
  const old=page.locator('.outcome-calculation').first();
  assert.match(await old.locator('h3').innerText(),/已更正/);
  assert.equal(await old.locator('.outcome-calculated-value').count(),0,'Superseded amount must not be a headline');
  assert.match(await old.locator('.calculation-review').textContent(),/不作为本次结论/);
  assert.match(await page.locator('.outcome-calculation').nth(1).locator('.outcome-calculated-value').innerText(),/100 元\/人/);
  evidence.checks.push('Saved-analysis view separates superseded process from the corrected headline');
  await page.screenshot({path:`${output}/corrected-analysis.png`,fullPage:true});
  assert.deepEqual(evidence.errors,[]);evidence.status='passed';
} catch(error) {
  evidence.status='failed';evidence.failure=error.message;
  await page.screenshot({path:`${output}/failure.png`,fullPage:true}).catch(()=>{});throw error;
} finally {
  await writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));await browser.close();
  console.log(`Evidence: ${output}`);
}
