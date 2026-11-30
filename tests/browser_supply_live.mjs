// One genuine model turn, browser/SSE, saved trace and downloaded Word.
// Works with an isolated or deployed service; creates only a private analysis/export.
// GEP_RUN_LIVE_BROWSER=1 GEP_UI_TEST_OUTPUT=<new-directory> node tests/browser_supply_live.mjs <base-url>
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
const output=resolve(process.env.GEP_UI_TEST_OUTPUT || `logs/supply-live-${new Date().toISOString().replace(/[:.]/g,'-')}`);
const python=process.env.GEP_PYTHON || 'python3';
const timeout=Number(process.env.GEP_LIVE_BROWSER_TIMEOUT_MS || 420000);
assert.ok(Number.isFinite(timeout) && timeout>=1000,'GEP_LIVE_BROWSER_TIMEOUT_MS must be a positive timeout');
const question='海淀2025年供给产品现在能查到哪些数据？请核对四类行业产值的合计，并生成一份简洁Word说明，说明和原GEP报告怎么对应。';
const expected=452703000;
const reportDataset='haidian-2025-report-v1', statisticsDataset='haidian-2025-supply-statistics-v1';
const statisticalId=`${statisticsDataset}:SUPPLY`, originalId=`${reportDataset}:SUPPLY`;
const sectorValues=[275360000,177343000,0,0];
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
const evidence={mode:'One real user turn through browser/HTTP/SSE, trace and Word; no model response fixtures or browser retries',
  base,question,checks:[],errors:[],review_flags:[],mutating_browser_requests:[],artifacts:{}};
const digest=bytes=>createHash('sha256').update(bytes).digest('hex');
async function save(name,value) {
  const bytes=typeof value==='string' || Buffer.isBuffer(value)?value:JSON.stringify(value,null,2);
  await writeFile(`${output}/${name}`,bytes);
  evidence.artifacts[name]={sha256:digest(bytes),bytes:Buffer.byteLength(bytes)};
}
async function screenshot(name) {await page.screenshot({path:`${output}/${name}`,fullPage:true});const bytes=await readFile(`${output}/${name}`);evidence.artifacts[name]={sha256:digest(bytes),bytes:bytes.length};}
async function jsonGet(path) {const response=await context.request.get(base+path);assert.equal(response.status(),200,`GET ${path}`);return response.json();}
function actualResult(value) {return typeof value==='string'?JSON.parse(value):value;}

// Independent checks continue after assertion failures so an imperfect answer
// does not prevent preservation of its actual downloadable document and trace.
async function check(name,fn) {
  try {await fn();evidence.checks.push({name,status:'passed'});console.log(`PASS ${name}`);}
  catch(error) {evidence.checks.push({name,status:'failed',error:error.message});console.error(`FAIL ${name}: ${error.message}`);await screenshot(`failure-${evidence.checks.length}.png`).catch(()=>{});}
  await writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));
}
function assertStatistical(c) {
  assert.equal(c.kind,'statistical_aggregation');assert.equal(c.result.value,expected);assert.equal(c.result.unit,'元/年');
  assert.equal(c.calculation_summary.computed_count,0);assert.deepEqual(c.calculation_summary.computed_items,[]);
  assert.equal(c.calculation_summary.referenced_count,4);
  assert.deepEqual(c.calculation_summary.referenced_items.map(i=>i.result_id),[1,2,3,4].map(n=>`${statisticsDataset}:MP-${n}`));
  assert.deepEqual(c.calculation_summary.referenced_items.map(i=>i.value),sectorValues);
  assert.deepEqual(c.inputs.map(i=>i.value),sectorValues);assert.ok(c.steps.length>0);
}
const sectorPatterns=[/农业|种植业/,/林业/,/畜牧|牧业/,/渔业/];
const unitScale=unit=>unit==='亿元'?1e8:unit==='万元'?1e4:1;
function moneyValues(text) {
  return [...String(text).matchAll(/(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|元)/g)].map(m=>({
    value:Number(m[1].replaceAll(',',''))*unitScale(m[2]),
    // Permit ordinary display rounding, but never a different source value.
    tolerance:.5*unitScale(m[2])*10**(-(m[1].split('.')[1] || '').length)+1e-6,
    text:m[0]}));
}
function containsMoney(text,expectedValue) {return moneyValues(text).some(m=>Math.abs(m.value-expectedValue)<=m.tolerance);}
function rowMoney(row,headers) {
  return row.flatMap((cell,index)=>{
    const explicit=moneyValues(cell);if(explicit.length)return explicit;
    const unit=String(headers[index] || '').match(/亿元|万元|元/)?.[0];
    return unit && /^\s*[\d,.]+\s*$/.test(cell)?moneyValues(`${cell}${unit}`):[];
  });
}
function sectorEvidence(text,tables,index) {
  const name=sectorPatterns[index];
  const eligible=label=>name.test(label) && !/农林牧渔|总产值|总计|合计/.test(label);
  const rows=tables.flatMap(table=>table.rows.filter(row=>eligible(row[0] || '')).map(row=>({text:row.join(' | '),amounts:rowMoney(row,table.headers)})));
  const lines=text.split(/\n|[。；]/).filter(line=>eligible(line));
  return [...rows,...lines.map(line=>({text:line,amounts:moneyValues(line)}))];
}
function assertAnswerValues(text,tables) {
  assert.match(text,/2025/);assert.match(text,/统计|产值/);assert.match(text,/GEP/i);
  assert.ok(containsMoney(text,expected),'Answer must include the actual statistics total, with a correct unit');
  assert.ok(containsMoney(text,1420000000),'The separate 14.20亿元 original report reference must remain visible');
  const selected=[];
  for(let i=0;i<4;i++) {
    const candidates=sectorEvidence(text,tables,i);
    const match=candidates.find(row=>row.amounts.some(v=>Math.abs(v.value-sectorValues[i])<=v.tolerance)
      || (sectorValues[i]===0 && /(?:^|[^\d])0(?:\.0+)?(?:[^\d]|$)|均为零|为零/.test(row.text)));
    assert.ok(match,`The answer must expose the correct value for sector MP-${i+1}, including explicit real zeroes`);
    selected.push(match);
  }
  assert.match(text,/(?:不等同|不等于|并非|不是|非|不能)[^。；\n]{0,80}(?:GEP|净贡献|生态贡献)|(?:GEP|净贡献|生态贡献)[^。；\n]{0,80}(?:不等同|不等于|不能替代)/i,
    'Answer must state the statistical output/GEP distinction; full semantics still require review');
  evidence.answer_sector_evidence=selected;
}
function wordContent(path) {
  return JSON.parse(execFileSync(python,['-c',
    'import json,sys;from zipfile import ZipFile;from xml.etree import ElementTree as E;r=E.fromstring(ZipFile(sys.argv[1]).read("word/document.xml"));ns={"w":"http://schemas.openxmlformats.org/wordprocessingml/2006/main"};txt=lambda x:"".join(t.text or "" for t in x.findall(".//w:t",ns));print(json.dumps({"paragraphs":[txt(p) for p in r.findall(".//w:p",ns)],"tables":[[[txt(c) for c in row.findall("w:tc",ns)] for row in table.findall("w:tr",ns)] for table in r.findall(".//w:tbl",ns)]},ensure_ascii=False))',path],
    {encoding:'utf8',maxBuffer:12*1024*1024}));
}
page.on('pageerror',error=>evidence.errors.push(error.message));
page.on('request',request=>{if(!['GET','HEAD','OPTIONS'].includes(request.method()))evidence.mutating_browser_requests.push({method:request.method(),path:new URL(request.url()).pathname});});
try {
  // Observe a clone of the real fetch stream. The original request and response
  // are returned untouched; no routes, fixtures, answer injection or retries.
  await page.addInitScript(()=>{
    const original=window.fetch.bind(window);window.__supplyResponses=[];
    window.fetch=async(input,init)=>{
      const url=new URL(typeof input==='string'?input:input instanceof Request?input.url:String(input),location.href);
      const record=url.pathname==='/api/chat'?{started_at:Date.now(),body:'',complete:false,request:JSON.parse(init.body),timing:[],pending:''}:null;
      if(record)window.__supplyResponses.push(record);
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
  await page.waitForSelector('#chat-input');assert.match(await page.locator('#context-label').innerText(),/海淀.*2025/);
  const access=await jsonGet('/api/access');assert.equal(access.role,'visitor');assert.equal(access.can_edit,false);
  const originalPath=`/api/results/${encodeURIComponent(originalId)}`,statisticsPath=`/api/results/${encodeURIComponent(statisticalId)}`;
  const before={original:await jsonGet(originalPath),statistics:await jsonGet(statisticsPath)};
  await save('catalog-before.json',before);assert.equal(before.original.value,1420000000);assert.equal(before.statistics.value,expected);
  await page.fill('#chat-input',question);await page.click('#send');
  await page.waitForFunction(()=>window.__supplyResponses[0]?.complete || window.__supplyResponses[0]?.error,null,{timeout});
  const responses=await page.evaluate(()=>window.__supplyResponses);
  assert.equal(responses.length,1,'Send exactly one real user request');
  const record=responses[0];await save('response.sse',record.body);await save('request.json',record.request);
  const events=record.body.split(/\r?\n/).filter(line=>line.startsWith('data:')).map(line=>JSON.parse(line.slice(5).trim()));
  await save('events.json',events);
  evidence.latency={headers_ms:record.headers_ms,first_byte_ms:record.first_byte_ms,
    first_activity_ms:record.timing.find(e=>e.type==='activity')?.elapsed_ms,
    first_calculation_ms:record.timing.find(e=>e.has_calculation&&e.state==='done')?.elapsed_ms,
    first_answer_delta_ms:record.timing.find(e=>e.has_answer_text)?.elapsed_ms,
    terminal_ms:record.timing.find(e=>['done','error'].includes(e.type))?.elapsed_ms,total_stream_ms:record.elapsed_ms};
  await save('latency.json',{...evidence.latency,timeline:record.timing});
  assert.equal(record.status,200);assert.ok(!record.error,record.error);
  const done=events.findLast(e=>e.type==='done');assert.ok(done?.analysis_id,'No successful terminal answer/analysis');
  assert.equal(events.filter(e=>e.type==='error').length,0);
  evidence.analysis_id=done.analysis_id;await save('answer.md',done.text);
  await page.waitForSelector('#send:not([hidden])');
  const trace=await jsonGet(`/api/analyses/${done.analysis_id}/trace`);await save('trace.json',trace);
  const completed=trace.tool_calls.filter(c=>c.phase==='end');
  const recalculations=completed.filter(c=>/(?:^|_)recalculate_result$/.test(c.name)).map(c=>({...c,result:actualResult(c.result)}));
  const actual=recalculations.find(c=>c.result?.result_id===statisticalId && !c.result?.error);
  const activity=events.find(e=>e.state==='done'&&e.recalculation?.result_id===statisticalId);
  evidence.completed_tool_names=completed.map(c=>c.name);
  evidence.additional_calculations=recalculations.filter(c=>c!==actual).map(c=>({name:c.name,call_id:c.call_id,result_id:c.result?.result_id,kind:c.result?.kind,result:c.result?.result}));
  if(evidence.additional_calculations.length)evidence.review_flags.push('Additional/duplicate recalculations occurred; inspect their necessity, scope and latency. They are recorded, not auto-rejected.');
  const otherArithmetic=completed.filter(c=>/(?:^|_)(?:calculate|compute_subject|what_if)$/.test(c.name));
  if(otherArithmetic.length)evidence.review_flags.push(`Other arithmetic tools were used: ${otherArithmetic.map(c=>c.name).join(', ')}; inspect trace for duplicate or unrelated work.`);
  evidence.semantic_review='Required: check classification/boundaries and any unnecessary GEP/regulation work; automated checks do not replace semantic review.';

  await check('actual_statistics_aggregation_is_452703000_with_zero_gep_computations_and_four_references',async()=>{
    assert.equal(trace.status,'complete');assert.ok(actual,'Missing actual recalculate_result for the statistics SUPPLY ID');
    assertStatistical(actual.result);assert.equal(actual.result.comparison.published_statistical_value,expected);assert.equal(actual.result.comparison.absolute,0);
    assert.ok(activity?.calculation,'Public SSE must contain the real calculation card');assertStatistical(activity.recalculation);assertStatistical(activity.calculation);
    assert.equal(trace.tool_calls.filter(c=>/(?:^|_)(?:submit_evidence|set_index_members|mark_missing)$/.test(c.name)).length,0);
  });
  const visibleAnswer=(await page.locator('.turn .answer').last().innerText()).trim();
  const answerTables=await page.locator('.turn .answer').last().locator('table').evaluateAll(tables=>tables.map(t=>{
    const rows=[...t.rows].map(r=>[...r.cells].map(c=>c.innerText));return {headers:rows[0] || [],rows:rows.slice(1)};
  }));
  await save('answer-rendered.txt',visibleAnswer);await save('answer-tables.json',answerTables);
  await check('answer_exposes_correct_four_sector_values_real_zeroes_and_original_report_boundary',async()=>{
    assertAnswerValues(visibleAnswer,answerTables);
  });
  await check('chat_card_identifies_statistics_and_retains_exact_total_and_process',async()=>{
    assert.ok(activity?.id);const card=page.locator(`.conversation-calculation[data-calculation="${activity.id}"]`);
    await card.waitFor();if(!await card.evaluate(e=>e.open))await card.locator(':scope > summary').click();
    assert.match(await card.locator('.calculation-total').innerText(),/4\.52703\s*亿元/);
    assert.match(await card.locator('.calculation-coverage').innerText(),/统计汇总.*4.*统计值/);
    assert.doesNotMatch(await card.locator('.calculation-coverage strong').innerText(),/已计算\s*4|独立.*GEP/);
    assert.ok(await card.locator('.calculation-steps li').count()>0);
    await card.evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}));await screenshot('actual-statistics-card.png');
  });
  await page.locator('.turn .answer').last().evaluate(e=>e.scrollIntoView({block:'start',behavior:'instant'}));await screenshot('actual-answer.png');

  let manifestPath,manifest,documentText;
  await check('actual_word_has_separate_original_and_statistics_tables_and_preserved_sources',async()=>{
    assert.ok(!done.report_error,done.report_error);assert.equal(done.report?.format,'docx');
    assert.match(done.report.download_url,/^\/api\/reports\/[A-Za-z0-9_-]+\/download$/);
    const link=page.locator('.turn a.report-download-link').filter({hasText:'Word'}).last();await link.waitFor();
    assert.equal(await link.getAttribute('href'),done.report.download_url);
    const wait=page.waitForEvent('download');await link.click();const file=await wait;assert.equal(await file.failure(),null);
    const path=`${output}/actual-supply-brief.docx`;await file.saveAs(path);const bytes=await readFile(path);
    evidence.artifacts['actual-supply-brief.docx']={sha256:digest(bytes),bytes:bytes.length};assert.equal(bytes.subarray(0,2).toString(),'PK');
    const parsed=wordContent(path);documentText=parsed.paragraphs.join('\n');await save('word-readable.txt',documentText);await save('word-structure.json',parsed);
    manifestPath=done.report.download_url.replace(/\/download$/,'/manifest');manifest=await jsonGet(manifestPath);await save('report-manifest.json',manifest);
    assert.ok(manifest.analyses.some(a=>a.id===done.analysis_id));
    const original=manifest.results.find(r=>r.id===originalId),statistics=manifest.results.find(r=>r.id===statisticalId);
    assert.equal(original?.kind,'report_reference');assert.equal(original.value,1420000000);
    assert.equal(statistics?.kind,'statistical_reference');assert.equal(statistics.value,expected);
    assert.equal(manifest.results.filter(r=>r.id===statisticalId).length,1,'No duplicate statistics total in the document snapshot');
    const sourceTable=parsed.tables.find(rows=>rows[0]?.some(c=>/结果来源/.test(c))&&rows.slice(1).some(r=>r[0]?.includes('供给')&&containsMoney(r.join(' '),1420000000)));
    const statisticsTable=parsed.tables.find(rows=>rows[0]?.some(c=>/统计产值/.test(c))&&rows.slice(1).some(r=>containsMoney(r.join(' '),expected)));
    assert.ok(sourceTable && statisticsTable && sourceTable!==statisticsTable,'Original GEP reference and industry output must be separate tables');
    assert.match(statisticsTable.flat().join(' '),/2025/);assert.match(documentText,/统计参考/);
    assert.match(documentText,/非独立|不等同|不是.*净贡献|不是独立/);
    assert.doesNotMatch(documentText,/与未修改参数的复算基准相比|变化率[：:\s]*未提供/);
    assert.ok(actual.result.source_refs.length>0);
    for(const source of actual.result.source_refs) {
      if(source.sha256)assert.ok(documentText.includes(source.sha256),'Word must preserve actual statistics source fingerprints');
      if(source.url)assert.ok(documentText.includes(source.url),'Word must retain original statistics source URLs');
    }
  });
  await check('trace_sources_remain_locatable_and_private_downloads_reject_other_browsers',async()=>{
    assert.ok(actual?.result.source_refs.length>0);assert.ok(actual.result.source_refs.some(s=>s.quote&&s.location&&s.url&&s.sha256));
    const owner=await jsonGet(`/api/analyses/${done.analysis_id}`);assert.equal(owner.id,done.analysis_id);
    assert.ok(done.report?.download_url);const outsider=await browser.newContext();
    try {for(const path of [`/api/analyses/${done.analysis_id}`,`/api/analyses/${done.analysis_id}/trace`,done.report.download_url,done.report.download_url.replace(/\/download$/,'/manifest')])
      assert.equal((await outsider.request.get(base+path)).status(),404,`Other browser accessed ${path}`);
    }finally {await outsider.close();}
  });
  await check('saved_analysis_retains_statistics_type_source_access_and_no_false_scenario_language',async()=>{
    await page.locator(`.turn [data-outcome-action="open-analysis"][data-id="${done.analysis_id}"]`).click();
    const card=page.locator('#result-dialog-body > .outcome-calculation').filter({has:page.locator('.calculation-coverage strong').filter({hasText:'统计汇总'})}).first();
    await card.waitFor();assert.match(await card.locator('.outcome-calculated-value').innerText(),/4\.52703\s*亿元/);
    assert.doesNotMatch(await card.innerText(),/与未修改参数的复算基准相比|变化率[：:\s]*未提供/);
    const sources=card.locator(':scope > .calculation-source-details');if(!await sources.evaluate(e=>e.open))await sources.locator(':scope > summary').click();
    assert.ok(await sources.locator('.catalog-source blockquote').count()>0);
    assert.ok(await sources.locator('.catalog-source a[href^="https://"]').count()>0);await screenshot('saved-statistics-and-sources.png');
  });
  if(await page.locator('#result-dialog').evaluate(e=>e.open))await page.locator('[data-close="result-dialog"]').click();
  await page.reload();await page.locator('#history [data-chat]').first().click();
  await check('refresh_preserves_one_answer_statistics_card_and_word_link',async()=>{
    assert.equal(await page.locator('.turn').count(),1);assert.equal((await page.locator('.turn .answer').last().innerText()).trim(),visibleAnswer);
    assert.ok(activity?.id);const card=page.locator(`.conversation-calculation[data-calculation="${activity.id}"]`);
    assert.match(await card.locator('.calculation-total').textContent(),/4\.52703\s*亿元/);
    assert.match(await card.locator('.calculation-coverage').textContent(),/统计汇总.*4.*统计值/);
    assert.equal(await page.locator('.turn a.report-download-link').last().getAttribute('href'),done.report.download_url);
    await screenshot('actual-answer-after-refresh.png');
  });
  await check('only_one_chat_post_and_original_and_statistics_catalog_values_are_unchanged',async()=>{
    const after={original:await jsonGet(originalPath),statistics:await jsonGet(statisticsPath)};await save('catalog-after.json',after);assert.deepEqual(after,before);
    assert.deepEqual(evidence.mutating_browser_requests,[{method:'POST',path:'/api/chat'}]);assert.deepEqual(evidence.errors,[]);
    evidence.catalog_equality='Two queried catalog records are identical before/after; not a whole-database fingerprint claim.';
  });
  evidence.status=evidence.checks.some(c=>c.status==='failed')?'failed':'passed';
  if(evidence.status==='failed')process.exitCode=1;
}catch(error) {
  evidence.status='failed';evidence.failure=error.message;process.exitCode=1;
  const partial=await page.evaluate(()=>window.__supplyResponses || []).catch(()=>[]);
  if(partial.length)await save('stream-observation.json',partial);
  await screenshot('fatal-failure.png').catch(()=>{});
}finally {
  await writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));await browser.close();console.log(`Evidence: ${output}`);
}
