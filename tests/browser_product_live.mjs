// Opt-in REAL model → browser → report acceptance; no route handlers or fixtures.
// GEP_RUN_LIVE_BROWSER=1 node tests/browser_product_live.mjs http://127.0.0.1:8781
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdir,writeFile,readFile} from 'node:fs/promises';
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
assert.equal(process.env.GEP_RUN_LIVE_BROWSER,'1','Real model calls require explicit opt-in');
const base=process.argv[2];
assert.ok(base && new URL(base).port!=='8780','Use an isolated instance, not the production service');
const output=`${process.env.GEP_UI_TEST_OUTPUT || 'logs/product-delivery-20261125/live-browser-v2'}/run-${new Date().toISOString().replace(/[:.]/g,'-')}`;
await mkdir(output,{recursive:true});
const evidence={transport:'real model, HTTP/SSE, browser, generated Word file; no mock responses',base,started_at:new Date().toISOString(),turns:[],checks:[],errors:[]};
const persist=()=>writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const page=await browser.newPage({viewport:{width:1440,height:1080}});
page.setDefaultTimeout(15000);
page.on('pageerror',error=>evidence.errors.push(error.message));
const mark=name=>{evidence.checks.push({name,status:'passed'});console.log(`PASS ${name}`);};
try {
  // Observe a clone of the real stream because the UI cancels its reader at done.
  // Requests and responses remain unchanged; partial raw output survives failures.
  await page.addInitScript(()=>{
    const original=window.fetch.bind(window);window.__productLive=[];
    window.fetch=async(input,init)=>{
      const response=await original(input,init);
      if(input==='/api/chat'){
        const record={status:response.status,request:JSON.parse(init.body),body:'',complete:false};window.__productLive.push(record);
        const reader=response.clone().body.getReader(),decoder=new TextDecoder();
        (async()=>{try{for(;;){const{value,done}=await reader.read();record.body+=decoder.decode(value,{stream:!done});if(done)break;}record.complete=true;}catch(error){record.error=error.message;}})();
      }
      return response;
    };
  });
  await page.goto(base);await page.waitForFunction(()=>document.querySelector('#results-summary').textContent.includes('个项目'));
  async function turn(question){
    const index=evidence.turns.length,started=Date.now();
    await page.fill('#chat-input',question);await page.click('#send');
    await page.waitForFunction(i=>window.__productLive[i]?.complete || window.__productLive[i]?.error,index,{timeout:600000});
    const response=await page.evaluate(i=>window.__productLive[i],index);
    await writeFile(`${output}/turn-${index+1}.sse`,response.body);
    const events=response.body.split(/\r?\n/).filter(line=>line.startsWith('data: ')).map(line=>JSON.parse(line.slice(6)));
    const done=events.findLast(event=>event.type==='done');
    const result={question,seconds:(Date.now()-started)/1000,status:response.status,request:response.request,events};
    evidence.turns.push(result);await persist();
    assert.equal(response.status,200);assert.ok(!response.error,response.error);
    assert.ok(done,`No done event: ${JSON.stringify(events.at(-1))}`);
    assert.equal(events.filter(e=>e.type==='error').length,0);
    await page.waitForSelector('#send:not([hidden])');assert.equal(await page.locator('.turn').last().locator('.error-message').count(),0);
    console.log(`Real turn ${index+1} completed in ${result.seconds}s`);
    return {events,done};
  }
  const first=await turn('帮我按海淀2025年报告里的参数复核一下固碳价值，再看看碳价改成每吨二氧化碳120元会值多少钱。把依据和算法讲清楚。');
  const calculations=first.events.filter(e=>e.state==='done' && (e.recalculation || e.calculation)).map(e=>e.recalculation || e.calculation);
  const values=calculations.flatMap(c=>[c.result?.value,c.comparison?.baseline_recalculated_value].filter(Number.isFinite));
  assert.ok(values.some(v=>Math.abs(v-6136134.466)<.01),`Missing report-parameter result: ${values}`);
  assert.ok(values.some(v=>Math.abs(v-6946567.32)<.01),`Missing 120-yuan scenario: ${values}`);
  assert.ok(calculations.some(c=>c.source_refs?.some(s=>s.location && (s.quote || s.url))),'Expected locatable calculation sources');
  assert.ok(await page.locator('.conversation-calculation').count()>=2,'Both calculations must be visible');
  assert.match(await page.locator('#messages').innerText(),/计算过程/);
  await page.locator('.activity > summary').first().click();
  assert.match(await page.locator('.activity-list').first().innerText(),/复核|复算|计算/);
  await page.screenshot({path:`${output}/real-calculations.png`,fullPage:true});mark('real_model_returns_both_verified_calculations_and_sources');
  const second=await turn('把刚才的报告原值、复算和120元碳价情景整理成一份可以下载的Word简报，保留出处和适用限制。');
  assert.equal(second.done.report?.format,'docx',JSON.stringify(second.done));
  assert.ok(second.done.analysis_id);assert.ok(!second.done.report_error,second.done.report_error);
  const report=second.done.report;
  const link=page.locator('.turn').last().locator('.report-download-link');await link.waitFor();
  assert.equal(await link.getAttribute('href'),report.download_url);
  const downloading=page.waitForEvent('download');await link.click();const download=await downloading;
  const docxPath=`${output}/real-brief.docx`;await download.saveAs(docxPath);
  const bytes=await readFile(docxPath);assert.equal(bytes.subarray(0,2).toString(),'PK');
  const text=execFileSync(process.env.GEP_TEST_PYTHON || '/data/heyuhang/gep_env/bin/python',['-c',`import sys,zipfile,xml.etree.ElementTree as E
with zipfile.ZipFile(sys.argv[1]) as z:
 root=E.fromstring(z.read('word/document.xml'))
 print('\\n'.join(''.join(p.itertext()) for p in root.iter('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p')))
`,docxPath],{encoding:'utf8',maxBuffer:4000000});
  await writeFile(`${output}/real-brief.txt`,text);
  const amounts=[...text.replaceAll(',','').matchAll(/([-+]?\d+(?:\.\d+)?)\s*(亿|万)?\s*元/g)].map(m=>Number(m[1])*(m[2]==='亿'?1e8:m[2]==='万'?1e4:1));
  assert.ok(amounts.some(value=>Math.abs(value-6136134.466)<1),'Word must contain 613.6134 万元 or the equivalent yuan amount');
  assert.ok(amounts.some(value=>Math.abs(value-6946567.32)<1),'Word must contain 694.6567 万元 or the equivalent yuan amount');
  assert.match(text,/来源/);assert.match(text,/审定|限制|适用/);assert.match(text,/SHA256/);
  await page.screenshot({path:`${output}/real-report-delivery.png`,fullPage:true});mark('real_generated_word_preserves_both_amounts_sources_and_limits');
  const detailResponse=await page.request.get(`${base}/api/analyses/${second.done.analysis_id}`);assert.equal(detailResponse.status(),200);
  const detail=await detailResponse.json();await writeFile(`${output}/analysis-detail.json`,JSON.stringify(detail,null,2));
  assert.ok(detail.related_analysis_ids.includes(first.done.analysis_id),'Follow-up must retain the previous analysis');
  assert.ok(detail.reports.some(r=>r.id===report.id),'Generated file must be linked on the server');
  await page.reload();await page.locator('#history [data-chat]').first().click();
  assert.equal(await page.locator('.turn').count(),2);
  assert.equal(await page.locator('.turn').last().locator('.report-download-link').getAttribute('href'),report.download_url);
  mark('real_chat_and_report_survive_refresh');
  await page.evaluate(()=>localStorage.removeItem('gep-chats-v2'));await page.reload();
  await page.click('#nav-results');await page.click('#catalog-analysis-tab');
  await page.locator(`#analysis-list [data-id="${second.done.analysis_id}"]`).click();
  const saved=page.locator(`.saved-reports a[href="${report.download_url}"]`);await saved.waitFor();
  const again=page.waitForEvent('download');await saved.click();await (await again).saveAs(`${output}/retained-brief.docx`);
  assert.deepEqual(await readFile(`${output}/retained-brief.docx`),bytes);
  await page.getByRole('button',{name:'查看前序分析 1',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#result-dialog-body').textContent.includes('613.61'));
  assert.match(await page.locator('#result-dialog-body').innerText(),/来源|报告/);
  await page.screenshot({path:`${output}/retained-analysis.png`,fullPage:true});mark('server_retains_word_and_prior_evidence_without_local_chat_cache');
  assert.deepEqual(evidence.errors,[]);evidence.status='passed';
} catch(error){
  evidence.status='failed';evidence.failure={message:error.message,stack:error.stack};
  evidence.raw_streams=await page.evaluate(()=>window.__productLive).catch(()=>[]);
  await page.screenshot({path:`${output}/failure.png`,fullPage:true}).catch(()=>{});
  throw error;
} finally {evidence.finished_at=new Date().toISOString();await persist();console.log(`Evidence: ${output}`);await browser.close();}
