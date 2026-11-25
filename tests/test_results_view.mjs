import assert from "node:assert/strict";
import test from "node:test";
import {allowedDownload, comparisonHTML, reportLinkHTML, resultValue, savedReportsHTML, sourceHTML, verificationText} from "../gep_web/static/results.mjs";

test("成果金额转换保留年度口径，缺项和零严格区分", () => {
  assert.equal(resultValue({value:20594000000,unit:"元/年"}),"205.94 亿元/年");
  assert.equal(resultValue({value:6000000,unit:"元/年"}),"600 万元/年");
  assert.equal(resultValue({value:0,unit:"元/年"}),"0 元/年");
  assert.equal(resultValue({value:null,unit:"元/年"}),"未提供数值");
  assert.equal(resultValue({value:null,included_in:"SUPPLY"}),"已包含在上级合计，未提供分项值");
  assert.equal(resultValue({value:NaN}),"未提供数值");
});

test("实物量和单价不会误标为年度价值总量", () => {
  assert.equal(resultValue({value:5.79,unit:"万吨二氧化碳/年"}),"5.79 万吨二氧化碳/年");
  assert.equal(resultValue({value:106,unit:"元/吨二氧化碳"}),"106 元/吨二氧化碳");
  assert.equal(resultValue({value:9471,unit:"公顷"}),"9,471 公顷");
});

test("报告来源原文与标题作为文本显示，危险链接不执行", () => {
  const html=sourceHTML({title:'<script>alert(1)</script>',location:'表 "1"',quote:'<img src=x onerror=alert(1)>',url:'javascript:alert(1)',sha256:'<bad>'});
  assert.ok(!html.includes('<script>'));
  assert.ok(!html.includes('<img'));
  assert.ok(!html.includes('href="javascript:'));
  assert.match(html,/&lt;script&gt;/);
  assert.match(html,/&lt;img/);
  const valid=sourceHTML({title:'公开数据',url:'https://example.org/source?a=1&b=2'});
  assert.match(valid,/rel="noopener noreferrer"/);
  assert.match(valid,/a=1&amp;b=2/);
});

test("报告下载仅接受本服务报告端点", () => {
  assert.equal(allowedDownload('/api/reports/abc123/download.docx'),'/api/reports/abc123/download.docx');
  assert.equal(allowedDownload('/api/reports/abc123/download?format=html'),'/api/reports/abc123/download?format=html');
  for (const value of ['javascript:alert(1)','https://example.org/private','//example.org/api/reports/1','/api/reports/../../.env','/api/reports/1?next=https://example.org',null]) assert.equal(allowedDownload(value),null);
});

test("引用、复算、情景以及业务确认状态不混同", () => {
  assert.match(verificationText({kind:'report_reference'}),/报告引用/);
  assert.match(verificationText({kind:'system_calculation'}),/待业务核对/);
  assert.match(verificationText({kind:'scenario'}),/不替代基准/);
  assert.equal(verificationText({kind:'system_calculation',verification:{label:'已完成算术复核，待业务确认'}}),'已完成算术复核，待业务确认');
});

test("问答报告只显示真实的本服务下载地址，失败提供安全重试", () => {
  assert.equal(reportLinkHTML(null,null,'analysis1'),'');
  const valid=reportLinkHTML({download_url:'/api/reports/report1/download',format:'docx'},null,'analysis1');
  assert.match(valid,/下载 Word简报/);assert.match(valid,/href="\/api\/reports\/report1\/download" download/);
  const bad=reportLinkHTML({download_url:'javascript:alert(1)'},'<script>unsafe</script>','<analysis>');
  assert.doesNotMatch(bad,/href=|<script>|<analysis>/);assert.match(bad,/重新生成简报/);assert.match(bad,/&lt;script&gt;/);
});

test("分析中保存的报告只提供安全链接，缺少报告不制造空下载入口", () => {
  assert.equal(savedReportsHTML(null),'');assert.equal(savedReportsHTML([]),'');
  const html=savedReportsHTML([{download_url:'/api/reports/file1/download',format:'docx',created_at:1795597200,title:'<script>标题</script>'},{download_url:'javascript:alert(1)',format:'docx'}]);
  assert.match(html,/已生成的简报/);assert.match(html,/&lt;script&gt;标题&lt;\/script&gt;/);
  assert.doesNotMatch(html,/<script>|javascript:|Invalid Date/);assert.equal((html.match(/href=/g) || []).length,1);
});

test("年度比较显示差值与变化率，缺值和基期零不编造百分比", () => {
  const values={left:{year:2024,value:111,unit:'元/吨二氧化碳'},right:{year:2025,value:106,unit:'元/吨二氧化碳'}};
  const html=comparisonHTML({...values,comparable:true,delta:{absolute:-5,relative_percent:-5/111*100,unit:'元/吨二氧化碳'},notice:'仅为价格变化'});
  assert.match(html,/-5 元\/吨二氧化碳/);assert.match(html,/-4\.5%/);assert.match(html,/仅为价格变化/);
  assert.match(comparisonHTML({...values,comparable:true,delta:{absolute:106,relative_percent:null,unit:'元/吨二氧化碳'}}),/基期为零，不计算变化率/);
  const rejected=comparisonHTML({...values,comparable:false,reasons:['边界不同'],delta:null});
  assert.match(rejected,/暂不能直接比较/);assert.match(rejected,/边界不同/);assert.doesNotMatch(rejected,/变化率/);
});
