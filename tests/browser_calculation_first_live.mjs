// One genuine model turn, browser/SSE, saved trace and downloaded Word.
// Works with an isolated or deployed service; creates only a private analysis/export.
// GEP_RUN_LIVE_BROWSER=1 GEP_UI_TEST_OUTPUT=<new-directory> node tests/browser_calculation_first_live.mjs <base-url>
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
import {resolve} from 'node:path';

assert.equal(process.env.GEP_RUN_LIVE_BROWSER,'1','Real model calls require GEP_RUN_LIVE_BROWSER=1');
assert.ok(process.argv[2],'Supply the isolated or deployed base URL explicitly');
const target=new URL(process.argv[2]);
assert.ok(['http:','https:'].includes(target.protocol) && !target.username && !target.password,'Use an HTTP(S) URL without embedded credentials');
assert.ok(!target.search && !target.hash && target.pathname==='/','Supply the service root URL');
const base=target.origin;
const output=resolve(process.env.GEP_UI_TEST_OUTPUT || `logs/calculation-first-live-${new Date().toISOString().replace(/[:.]/g,'-')}`);
const python=process.env.GEP_PYTHON || 'python3';
const timeout=Number(process.env.GEP_LIVE_BROWSER_TIMEOUT_MS || 420000);
assert.ok(Number.isFinite(timeout) && timeout>=1000,'GEP_LIVE_BROWSER_TIMEOUT_MS must be a positive timeout');
const question='海淀2025年固碳服务一年值多少钱？请先给结论和关键过程，再生成简洁Word简报。';
const expected=6136134.466;
await mkdir(output,{recursive:true});
// Refuse to silently overwrite an earlier acceptance attempt, including failures.
await writeFile(`${output}/run.json`,JSON.stringify({base,question,started_at:new Date().toISOString()},null,2),{flag:'wx'});
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1440,height:1080},acceptDownloads:true});
const page=await context.newPage();
page.setDefaultTimeout(20000);
await page.emulateMedia({reducedMotion:'reduce'});
const evidence={mode:'One real model request and real browser/HTTP/SSE, trace and Word; no model response fixtures',
  base,question,checks:[],errors:[],mutating_browser_requests:[],artifacts:{}};
const digest=bytes=>createHash('sha256').update(bytes).digest('hex');
async function save(name,value) {
  const bytes=typeof value==='string' || Buffer.isBuffer(value)?value:JSON.stringify(value,null,2);
  await writeFile(`${output}/${name}`,bytes);
  evidence.artifacts[name]={sha256:digest(bytes),bytes:Buffer.byteLength(bytes)};
}
const passed=name=>{evidence.checks.push({name,status:'passed'});console.log(`PASS ${name}`);};
async function screenshot(name) {await page.screenshot({path:`${output}/${name}`,fullPage:true});const bytes=await readFile(`${output}/${name}`);evidence.artifacts[name]={sha256:digest(bytes),bytes:bytes.length};}
async function jsonGet(path) {const response=await context.request.get(base+path);assert.equal(response.status(),200,`GET ${path}`);return response.json();}
function actualResult(value) {return typeof value==='string'?JSON.parse(value):value;}
function assertCoverage(c) {
  assert.ok(Math.abs(c.result.value-expected)<1e-7,`Expected ${expected} yuan, received ${c.result.value}`);
  assert.equal(c.result.unit,'元/年');
  assert.equal(c.calculation_summary.computed_count,1);
  assert.equal(c.calculation_summary.referenced_count,0);
  assert.equal(c.calculation_summary.computed_items.length,1);
  assert.equal(c.calculation_summary.referenced_items.length,0);
  assert.ok(c.steps?.length>0 && c.inputs?.length>0,'Actual inputs and arithmetic must be retained');
}
function assertLeadingMoney(text) {
  const match=text.match(/(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|元)/);
  assert.ok(match,'The leading conclusion must contain a monetary result');
  const scale=match[2]==='亿元'?1e8:match[2]==='万元'?1e4:1;
  const decimals=(match[1].split('.')[1] || '').length;
  const tolerance=.5*scale*10**(-decimals)+1e-6;
  assert.ok(Math.abs(Number(match[1].replaceAll(',',''))*scale-expected)<=tolerance,
    `Leading monetary result ${match[0]} differs from the actual computation (tolerance ${tolerance})`);
}
page.on('pageerror',error=>evidence.errors.push(error.message));
page.on('request',request=>{if(!['GET','HEAD','OPTIONS'].includes(request.method()))evidence.mutating_browser_requests.push({method:request.method(),path:new URL(request.url()).pathname});});
try {
  // Observe a clone of the real fetch stream. The original request and response
  // are returned untouched; no routes, fixtures, answer injection or retries.
  await page.addInitScript(()=>{
    const original=window.fetch.bind(window);window.__calculationFirstResponses=[];
    window.fetch=async(input,init)=>{
      const url=new URL(typeof input==='string'?input:input instanceof Request?input.url:String(input),location.href);
      const record=url.pathname==='/api/chat'?{started_at:Date.now(),body:'',complete:false,request:JSON.parse(init.body),timing:[],pending:''}:null;
      if(record)window.__calculationFirstResponses.push(record);
      const response=await original(input,init);
      if(record) {
        record.status=response.status;record.headers_ms=Date.now()-record.started_at;
        const reader=response.clone().body.getReader(),decoder=new TextDecoder();
        (async()=>{try {
          for(;;) {
            const {value,done}=await reader.read(),chunk=decoder.decode(value,{stream:!done});
            if(chunk && record.first_byte_ms===undefined)record.first_byte_ms=Date.now()-record.started_at;
            record.body+=chunk;record.pending+=chunk;
            const lines=record.pending.split(/\r?\n/);record.pending=lines.pop();
            for(const line of lines)if(line.startsWith('data:')) {
              const event=JSON.parse(line.slice(5).trim());
              record.timing.push({elapsed_ms:Date.now()-record.started_at,type:event.type,state:event.state,kind:event.kind,id:event.id,
                has_calculation:!!event.calculation,has_answer_text:event.type==='delta' && !!event.text});
            }
            if(done)break;
          }
          record.elapsed_ms=Date.now()-record.started_at;record.complete=true;
        }catch(error){record.error=error.message;}})();
      }
      return response;
    };
  });
  const index=await page.goto(base);assert.equal(index.status(),200);
  evidence.ui_version=index.headers()['x-gep-ui-version'] || null;
  await page.waitForSelector('#chat-input');
  assert.match(await page.locator('#context-label').innerText(),/海淀.*2025/);
  const access=await jsonGet('/api/access');assert.equal(access.role,'visitor');assert.equal(access.can_edit,false);
  const available=await jsonGet('/api/results?region=%E6%B5%B7%E6%B7%80&year=2025');
  const sourceResult=available.results.find(r=>r.indicator_id==='RS-3');
  assert.ok(sourceResult,'The requested carbon result must exist before the live turn');
  const resultPath=`/api/results/${encodeURIComponent(sourceResult.id)}`;
  const baseline=await jsonGet(resultPath);await save('catalog-before.json',baseline);
  assert.equal(baseline.value,6000000,'The existing catalog reference is preserved separately from the calculation');
  await page.fill('#chat-input',question);await page.click('#send');
  await page.waitForFunction(()=>window.__calculationFirstResponses[0]?.complete || window.__calculationFirstResponses[0]?.error,null,{timeout});
  const responses=await page.evaluate(()=>window.__calculationFirstResponses);
  assert.equal(responses.length,1,'Acceptance must send exactly one live user turn');
  const record=responses[0];await save('response.sse',record.body);
  const events=record.body.split(/\r?\n/).filter(line=>line.startsWith('data:')).map(line=>JSON.parse(line.slice(5).trim()));
  await save('events.json',events);await save('request.json',record.request);
  evidence.latency={headers_ms:record.headers_ms,first_byte_ms:record.first_byte_ms,
    first_activity_ms:record.timing.find(e=>e.type==='activity')?.elapsed_ms,
    first_calculation_ms:record.timing.find(e=>e.has_calculation && e.state==='done')?.elapsed_ms,
    first_answer_delta_ms:record.timing.find(e=>e.has_answer_text)?.elapsed_ms,
    terminal_ms:record.timing.find(e=>['done','error'].includes(e.type))?.elapsed_ms,total_stream_ms:record.elapsed_ms};
  await save('latency.json',{...evidence.latency,timeline:record.timing});
  assert.equal(record.status,200);assert.ok(!record.error,record.error);
  assert.equal(events.filter(e=>e.type==='error').length,0,'The actual stream must complete without a terminal error');
  const done=events.findLast(e=>e.type==='done');assert.ok(done,'Missing real terminal done event');
  assert.ok(done.analysis_id);await save('answer.md',done.text);evidence.analysis_id=done.analysis_id;
  await page.waitForSelector('#send:not([hidden])');
  assert.equal(await page.locator('.error-message').count(),0);
  const trace=await jsonGet(`/api/analyses/${done.analysis_id}/trace`);await save('trace.json',trace);
  assert.equal(trace.status,'complete');assert.equal(trace.question,question);
  assert.equal(trace.tool_calls.filter(c=>/(?:^|_)(?:submit_evidence|set_index_members|mark_missing)$/.test(c.name)).length,0,
    'The live model must not call formal data mutation tools');
  const tool=trace.tool_calls.filter(c=>c.phase==='end' && /(?:^|_)recalculate_result$/.test(c.name))
    .map(c=>({...c,result:actualResult(c.result)})).find(c=>c.result.result_id===sourceResult.id);
  assert.ok(tool,'The trace must contain a successful actual recalculate_result call for RS-3');
  assertCoverage(tool.result);
  assert.equal(tool.result.baseline.value,6000000);
  assert.ok(!Object.keys(tool.result.overrides || {}).length,'This question must use registered inputs, not a scenario');
  const event=events.find(e=>e.state==='done' && e.recalculation?.result_id===sourceResult.id);
  assert.ok(event?.calculation);assertCoverage(event.recalculation);assertCoverage(event.calculation);
  passed('actual_recalculate_tool_and_public_event_match_independent_value_and_one_computed_item');

  const visibleAnswer=(await page.locator('.turn .answer').last().innerText()).trim();
  assert.ok(visibleAnswer);assertLeadingMoney(visibleAnswer);
  const lead=done.text.replace(/^\s{0,3}#{1,6}\s+.*$/gm,'').replace(/[*_`>#]/g,'').trim();
  const openingClause=lead.split(/[，,。！？；;\n]/,1)[0];
  assert.doesNotMatch(openingClause,/^(?:根据|依据|按照|据|从|参考).*(?:报告|文件|文档|资料)/,'The answer should lead with the computed conclusion instead of document attribution');
  assertLeadingMoney(lead);
  const card=page.locator('.conversation-calculation').filter({has:page.locator('.calculation-caption').filter({hasText:'固碳'})}).first();
  await card.waitFor();if(!await card.evaluate(e=>e.open))await card.locator(':scope > summary').click();
  assert.match(await card.locator('.calculation-caption').innerText(),/本次计算/);
  assert.match(await card.locator('.calculation-total').innerText(),/613\.61\s*万元/);
  assert.doesNotMatch(await card.locator('.calculation-total').innerText(),/(?:^|\s)600\s*万元/);
  assert.match(await card.locator('.calculation-coverage').innerText(),/本次计算.*已计算 1 项/);
  assert.ok(await card.locator('.calculation-steps li').count()>0);
  await page.locator('.turn .answer').last().evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}));
  await screenshot('actual-answer.png');
  await card.evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}));
  await screenshot('actual-answer-and-calculation.png');
  passed('answer_and_visible_card_lead_with_actual_calculation_instead_of_catalog_value');

  assert.ok(!done.report_error,done.report_error);assert.equal(done.report?.format,'docx','The model must prepare the requested Word brief');
  assert.match(done.report.download_url,/^\/api\/reports\/[A-Za-z0-9_-]+\/download$/);
  const reportLink=page.locator('.turn a.report-download-link').filter({hasText:'Word'}).last();
  await reportLink.waitFor();assert.equal(await reportLink.getAttribute('href'),done.report.download_url);
  const downloaded=page.waitForEvent('download');await reportLink.click();const file=await downloaded;
  assert.equal(await file.failure(),null);const wordPath=`${output}/actual-calculation-brief.docx`;await file.saveAs(wordPath);
  const wordBytes=await readFile(wordPath);assert.equal(wordBytes.subarray(0,2).toString(),'PK');
  evidence.artifacts['actual-calculation-brief.docx']={sha256:digest(wordBytes),bytes:wordBytes.length};
  const paragraphs=JSON.parse(execFileSync(python,['-c',
    'import json,sys;from zipfile import ZipFile;from xml.etree import ElementTree as E;z=ZipFile(sys.argv[1]);r=E.fromstring(z.read("word/document.xml"));ns={"w":"http://schemas.openxmlformats.org/wordprocessingml/2006/main"};print(json.dumps(["".join(t.text or "" for t in p.findall(".//w:t",ns)) for p in r.findall(".//w:p",ns)],ensure_ascii=False))',wordPath],{encoding:'utf8',maxBuffer:8*1024*1024}));
  const documentText=paragraphs.join('\n');await save('word-readable.txt',documentText);
  const summaryStart=paragraphs.indexOf('本次计算摘要');assert.ok(summaryStart>=0);
  const summaryEnd=paragraphs.findIndex((p,i)=>i>summaryStart && ['已有成果对照（未改写原值）','计算与分析过程'].includes(p));
  assert.ok(summaryEnd>summaryStart);const summary=paragraphs.slice(summaryStart+1,summaryEnd).join('\n');
  assertLeadingMoney(summary);assert.match(summary,/固碳.*本次计算/);
  const fullValue=documentText.match(/固碳年度价值：[^\n]*=\s*([\d,.]+)\s*元\/年/);
  assert.ok(fullValue,'Word must retain the full executed value step and annual unit');
  assert.ok(Math.abs(Number(fullValue[1].replaceAll(',',''))-expected)<1e-7);
  const sourceStart=paragraphs.indexOf('来源索引与原文摘录');assert.ok(sourceStart>summaryStart,'Sources must remain accessible after the computed summary');
  assert.match(paragraphs.slice(sourceStart).join('\n'),/表|§|固碳/);
  assert.match(documentText,/SHA256/);assert.match(documentText,/106/);
  const manifestPath=done.report.download_url.replace(/\/download$/,'/manifest');
  const manifest=await jsonGet(manifestPath);await save('report-manifest.json',manifest);
  assert.ok(manifest.analyses.some(a=>a.id===done.analysis_id),'Word snapshot must contain this actual live turn');
  assert.ok(trace.source_refs.length>0,'This calculation must remain source traceable');
  for(const source of trace.source_refs.filter(s=>s.sha256))assert.ok(documentText.includes(source.sha256),'Word must retain each source fingerprint');
  passed('real_word_download_contains_calculated_summary_actual_steps_and_traceable_sources');

  const outsider=await browser.newContext();
  try {
    for(const path of [`/api/analyses/${done.analysis_id}`,`/api/analyses/${done.analysis_id}/trace`,done.report.download_url,manifestPath])
      assert.equal((await outsider.request.get(base+path)).status(),404,`Other browser must not access ${path}`);
  }finally {await outsider.close();}
  passed('owner_trace_and_word_access_work_and_other_browser_receives_404');
  await page.locator(`.turn [data-outcome-action="open-analysis"][data-id="${done.analysis_id}"]`).click();
  const savedCard=page.locator('#result-dialog-body > .outcome-calculation').filter({has:page.locator('h3').filter({hasText:'固碳'})}).first();
  await savedCard.waitFor();assert.match(await savedCard.locator('.outcome-calculated-value').innerText(),/^本次结果：613\.61 万元\/年/);
  assert.match(await savedCard.locator('.calculation-coverage').innerText(),/本次计算.*已计算 1 项/);
  const sources=savedCard.locator(':scope > .calculation-source-details');assert.equal(await sources.evaluate(e=>e.open),false);
  await sources.locator(':scope > summary').click();assert.ok(await sources.locator('.catalog-source blockquote').count()>0);
  await screenshot('actual-saved-calculation-and-sources.png');
  await page.locator('[data-close="result-dialog"]').click();await page.reload();
  await page.locator('#history [data-chat]').first().click();
  assert.equal(await page.locator('.turn').count(),1);
  assert.equal((await page.locator('.turn .answer').last().innerText()).trim(),visibleAnswer);
  assert.match(await page.locator('.conversation-calculation .calculation-total').first().innerText(),/613\.61\s*万元/);
  assert.match(await page.locator('.conversation-calculation .calculation-coverage').first().textContent(),/本次计算.*已计算 1 项/);
  assert.equal(await page.locator('.turn a.report-download-link').last().getAttribute('href'),done.report.download_url);
  await screenshot('actual-conversation-after-refresh.png');
  passed('refresh_preserves_answer_computation_coverage_and_download_link');
  const after=await jsonGet(resultPath);await save('catalog-after.json',after);assert.deepEqual(after,baseline);
  assert.deepEqual(evidence.mutating_browser_requests,[{method:'POST',path:'/api/chat'}]);
  assert.deepEqual(evidence.errors,[]);
  evidence.catalog_equality='The queried catalog result is identical before and after; this is not a whole-database fingerprint assertion.';
  passed('catalog_value_unchanged_and_browser_sent_only_the_single_private_chat_write');
  evidence.status='passed';
}catch(error) {
  evidence.status='failed';evidence.failure=error.message;
  // Preserve partial real stream/timing even on timeout or a failed assertion.
  const partial=await page.evaluate(()=>window.__calculationFirstResponses || []).catch(()=>[]);
  if(partial.length)await save('stream-observation.json',partial);
  await screenshot('failure.png').catch(()=>{});throw error;
}finally {
  await writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));
  await browser.close();console.log(`Evidence: ${output}`);
}
