// Real frontend with a controlled SSE transport: verify streaming does not
// repeatedly destroy open calculation cards and paints the last buffered text.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {mkdir,writeFile} from 'node:fs/promises';
const require=createRequire(import.meta.url);
const {chromium}=require('../third_party/nanobot/webui/node_modules/playwright');
const base=process.argv[2] || 'http://127.0.0.1:8783';
const output=process.env.GEP_UI_TEST_OUTPUT || 'logs/optimization-20261126/root/streaming';
await mkdir(output,{recursive:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const page=await browser.newPage({viewport:{width:1440,height:1000}});
const evidence={mode:'real frontend, controlled SSE transport; no model calls',errors:[]};
page.on('pageerror',e=>evidence.errors.push(e.message));
try {
  await page.addInitScript(()=>{
    const original=window.fetch.bind(window);
    window.fetch=(url,options)=>{
      if(url!=='/api/chat')return original(url,options);
      const stream=new ReadableStream({start(controller){
        window.streamCalls=(window.streamCalls || 0)+1;
        window.emitStream=e=>controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(e)}\n\n`));
        window.closeStream=()=>controller.close();
      }});
      return Promise.resolve(new Response(stream,{headers:{'Content-Type':'text/event-stream'}}));
    };
  });
  await page.goto(base);
  await page.fill('#chat-input','给我逐步计算，并保留展开的输入。');
  await page.click('#send');
  await page.waitForFunction(()=>typeof window.emitStream==='function');
  await page.evaluate(()=>{
    emitStream({type:'activity',id:'calc',state:'done',kind:'calculate',label:'计算',calculation:{
      kind:'auxiliary',title:'测试固碳',scope:'用户给定情景',
      inputs:[{name:'area',label:'森林面积',value:100,unit:'公顷',basis:'用户给定'}],
      steps:[{name:'value',label:'估算价值',expression:'area*2',substituted:'100 × 2',value:200,unit:'元/年'}],
    }});
    emitStream({type:'delta',text:'结果：'});
  });
  await page.locator('.calculation-data > summary').first().click();
  await page.evaluate(()=>{
    window.originalCard=document.querySelector('.conversation-calculation');
    window.turnReplacements=0;
    window.streamObserver=new MutationObserver(records=>{
      turnReplacements+=records.filter(r=>r.target.matches?.('article.turn') && r.type==='childList').length;
    });
    streamObserver.observe(document.querySelector('article.turn'),{childList:true});
  });
  // Several distinct network arrivals, then a quiet period without a terminal
  // event: the final short chunk still needs to reach the visible answer.
  await page.evaluate(async()=>{
    for(let i=0;i<40;i++){
      emitStream({type:'delta',text:` 第${i}步`});
      await new Promise(r=>setTimeout(r,12));
    }
    emitStream({type:'delta',text:' 尾部已到达'});
  });
  await page.waitForTimeout(150);
  evidence.observed=await page.evaluate(()=>({
    same_card:originalCard===document.querySelector('.conversation-calculation'),
    input_still_open:document.querySelector('.calculation-data').open,
    turn_replacements:turnReplacements,
    answer:document.querySelector('.answer').textContent,
  }));
  assert.equal(evidence.observed.same_card,true,'Answer tokens replaced the calculation card');
  assert.equal(evidence.observed.input_still_open,true,'Streaming closed the user-opened inputs');
  assert.equal(evidence.observed.turn_replacements,0,'Token updates must only repaint the answer');
  assert.match(evidence.observed.answer,/尾部已到达/,'Last delta must paint without waiting for done/heartbeat');
  await page.evaluate(()=>{streamObserver.disconnect();emitStream({type:'done',text:'测试回答完整结束。'});closeStream();});
  await page.waitForSelector('#send:not([hidden])');
  assert.equal(await page.locator('.answer').innerText(),'测试回答完整结束。');
  await page.fill('#chat-input','后续请求失败，也保留已有结果。');
  await page.click('#send');
  await page.waitForFunction(()=>window.streamCalls===2);
  await page.evaluate(()=>{
    emitStream({type:'delta',text:'已取得部分资料。'});
    emitStream({type:'status',stage:'retry',state:'waiting',attempt:2,max_attempts:4,category:'server',text:'模型服务繁忙，正在重试。'});
    emitStream({type:'error',category:'server',message:'模型服务繁忙，已完成的步骤已保留。',analysis_id:'a'.repeat(32)});
    closeStream();
  });
  await page.waitForSelector('#send:not([hidden])');
  const failed=page.locator('.turn').last();
  assert.match(await failed.locator('.answer').innerText(),/已取得部分资料/);
  assert.equal(await failed.locator('[data-outcome-action="open-analysis"]').getAttribute('data-id'),'a'.repeat(32));
  assert.match(await failed.locator('.error-message').innerText(),/模型服务繁忙/);
  evidence.failed_turn_analysis_link_preserved=true;
  assert.deepEqual(evidence.errors,[]);
  evidence.status='passed';
}catch(error){evidence.status='failed';evidence.failure=error.message;throw error;}
finally{
  await writeFile(`${output}/results.json`,JSON.stringify(evidence,null,2));
  await page.screenshot({path:`${output}/streaming.png`,fullPage:true}).catch(()=>{});
  await browser.close();
  console.log(JSON.stringify(evidence));
}
