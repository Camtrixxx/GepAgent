// Read-only targeted regression for mixed frontend caches after deployment.
// Only the obsolete, unversioned app.js is replayed from Git as a cache fixture.
// The baseline also removes version prefixes from the current HTML to reproduce
// the old delivery scheme; all API requests use the real server and are GET-only.
// node tests/browser_asset_refresh.mjs http://127.0.0.1:8780
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdir,readFile,writeFile} from 'node:fs/promises';
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const base=(process.argv[2] || 'http://127.0.0.1:8780').replace(/\/$/,'');
const output=`${process.env.GEP_UI_TEST_OUTPUT || 'logs/asset-refresh-20261126'}/run-${new Date().toISOString().replace(/[:.]/g,'-')}`;
const oldApp=process.env.GEP_OLD_APP_PATH
  ? await readFile(process.env.GEP_OLD_APP_PATH,'utf8')
  : execFileSync('git',['show','5d02c3c:gep_web/static/app.js'],{encoding:'utf8',maxBuffer:4000000});
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const evidence={base,mode:'read-only production API; obsolete unversioned app.js cache fixture',started_at:new Date().toISOString(),cases:[]};
let activePage;
async function inspect(name,legacyDelivery){
  const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage();activePage=page;
  const record={name,errors:[],requests:[],responses:[],old_cache_hits:0};evidence.cases.push(record);
  page.setDefaultTimeout(15000);
  page.on('pageerror',error=>record.errors.push(error.message));
  page.on('request',request=>record.requests.push({path:new URL(request.url()).pathname,method:request.method()}));
  page.on('response',response=>record.responses.push({path:new URL(response.url()).pathname,status:response.status(),cache_control:response.headers()['cache-control'] || null,content_type:response.headers()['content-type'] || null}));
  await page.route('**/api/**',route=>['GET','HEAD'].includes(route.request().method())?route.continue():route.abort('blockedbyclient'));
  await page.route(`${base}/static/app.js`,route=>{record.old_cache_hits++;return route.fulfill({contentType:'text/javascript',body:oldApp});});
  if(legacyDelivery){
    const response=await context.request.get(base+'/');assert.equal(response.status(),200);
    const legacyHTML=(await response.text()).replaceAll(/\/static\/[a-f0-9]{12}\//g,'/static/');
    await page.route(base+'/',route=>route.fulfill({contentType:'text/html',body:legacyHTML}));
  }
  await page.goto(base+'/');await page.click('#nav-results');
  if(legacyDelivery){
    await page.waitForFunction(()=>document.querySelectorAll('.result-card').length===23);
    assert.equal(record.old_cache_hits,1);
    assert.equal(await page.locator('#catalog-content').innerText(),'');
    assert.match(await page.locator('#catalog-context').innerText(),/正在读取成果/);
    assert.equal(await page.locator('#maintenance-view').getAttribute('hidden'),'');
    assert.equal(record.requests.some(r=>r.path==='/api/results'),false);
    record.dom={page_title:await page.locator('#page-title').innerText(),catalog_context:await page.locator('#catalog-context').innerText(),catalog_content:await page.locator('#catalog-content').innerText(),hidden_old_cards:await page.locator('.result-card').count()};
    assert.deepEqual(record.errors,[],'This regression previously failed silently');
    record.status='reproduced';
  }else{
    await page.waitForFunction(()=>document.querySelector('#catalog-content')?.textContent.includes('205.94'));
    assert.equal(record.old_cache_hits,0,'The new entry must bypass the cached unversioned app.js');
    assert.equal(await page.locator('.catalog-result-row').count(),17);
    const assets=record.requests.filter(r=>r.path.startsWith('/static/'));
    assert.ok(assets.length>=5,'Entry CSS and all four JavaScript modules must load');
    const versioned=assets.map(r=>/^\/static\/([a-f0-9]{12})\/(.+)$/.exec(r.path));
    assert.ok(versioned.every(Boolean),`Unversioned asset request: ${JSON.stringify(assets)}`);
    const versions=[...new Set(versioned.map(m=>m[1]))];assert.equal(versions.length,1);
    assert.deepEqual(versioned.map(m=>m[2]).filter(p=>/\.m?js$/.test(p)).sort(),['app.js','calculation.mjs','results.mjs','stream.mjs']);
    const index=record.responses.find(r=>r.path==='/');assert.match(index?.cache_control || '',/no-store/);
    for(const asset of record.responses.filter(r=>r.path.startsWith('/static/'))){assert.equal(asset.status,200);assert.match(asset.cache_control || '',/no-cache/);assert.match(asset.cache_control || '',/must-revalidate/);}
    const legacy=await context.request.get(base+'/static/app.js');assert.equal(legacy.status(),200);
    assert.match(legacy.headers()['cache-control'] || '',/no-cache/);assert.match(legacy.headers()['cache-control'] || '',/must-revalidate/);
    record.asset_version=versions[0];record.dom={total:await page.locator('.catalog-summary .catalog-total').innerText(),indicator_count:await page.locator('.catalog-result-row').count()};
    await page.screenshot({path:`${output}/current-results.png`,fullPage:true});
    await page.locator('[data-outcome-action="open-result"][data-id$=":RS-3"]').click();
    await page.waitForFunction(()=>document.querySelector('#result-dialog-body')?.textContent.includes('600 万元'));
    assert.match(await page.locator('#result-dialog-body').innerText(),/表2-1.*第7条/s);
    record.dom.detail_value=await page.locator('.outcome-detail-heading .catalog-total').innerText();
    assert.deepEqual(record.errors,[]);record.status='passed';
  }
  assert.ok(record.requests.every(r=>['GET','HEAD'].includes(r.method)),'No shared state mutations permitted');
  await page.screenshot({path:`${output}/${name}.png`,fullPage:true});
  console.log(`${record.status.toUpperCase()} ${name}`);await context.close();activePage=null;
}
try{
  await inspect('mixed-cache-before-versioning',true);
  await inspect('versioned-entry-with-old-cache',false);
  evidence.status='passed';
}catch(error){
  evidence.status='failed';evidence.failure={message:error.message,stack:error.stack};
  if(activePage)await activePage.screenshot({path:`${output}/failure.png`,fullPage:true}).catch(()=>{});
  throw error;
}finally{
  evidence.finished_at=new Date().toISOString();await writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));
  console.log(`Evidence: ${output}`);await browser.close();
}
