import assert from "node:assert/strict";
import test from "node:test";
import {allowedDownload, calculationSummaryHTML, comparisonHTML, preferredDataset, reportLinkHTML, resultExportIds, resultValue, savedReportsHTML, sourceDetailsHTML, sourceHTML, supplementaryHTML, supplementaryResults, verificationText} from "../gep_web/static/results.mjs";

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
  assert.match(verificationText({kind:'report_reference'}),/已有成果.*待业务核对/);
  assert.match(verificationText({kind:'system_calculation'}),/待业务核对/);
  assert.match(verificationText({kind:'scenario'}),/不替代基准/);
  assert.equal(verificationText({kind:'system_calculation',verification:{label:'已完成算术复核，待业务确认'}}),'已完成算术复核，待业务确认');
});

test("calculation-first coverage and expandable sources retain real provenance without executable markup", () => {
  const reference={title:'来源<资料>',quote:'原文<b>不是HTML</b>',url:'https://example.org/source',location:'表1'};
  const html=sourceDetailsHTML([reference]);
  assert.match(html,/^<details[^>]*><summary>数据来源与原文 · 1 项/);
  assert.doesNotMatch(html,/<details[^>]* open|<b>不是HTML/);
  assert.match(html,/href="https:\/\/example.org\/source"/);
  assert.match(html,/&lt;b&gt;不是HTML&lt;\/b&gt;/);
  const c={kind:'system_calculation',steps:[{value:2}],result:{value:2},calculation_summary:{computed_count:1,referenced_count:0,computed_items:[{}],referenced_items:[],notice:'<script>not executable</script>'}};
  const rendered=calculationSummaryHTML(c);
  assert.match(rendered,/本次计算.*已计算 1 项/);assert.match(rendered,/&lt;script&gt;/);assert.doesNotMatch(rendered,/<script>/);
  assert.equal(calculationSummaryHTML({...c,review_status:'superseded'}),'');
  assert.equal(calculationSummaryHTML({kind:'report_reference',can_recalculate:true}),'');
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

test("反向比较明确基期和方向，保留真实差值而不自动换号", () => {
  const comparison={comparable:true,left:{year:2025,value:106,unit:'元/吨二氧化碳'},
    right:{year:2024,value:111,unit:'元/吨二氧化碳'},delta:{absolute:5,relative_percent:4.716981132075472,unit:'元/吨二氧化碳'}};
  const original=structuredClone(comparison),html=comparisonHTML(comparison);
  assert.match(html,/从 2025 年（基期）到 2024 年（比较期）/);
  assert.match(html,/变化量为比较期减去基期，变化率以基期为分母/);
  assert.match(html,/变化量：5 元\/吨二氧化碳/);
  assert.match(html,/变化率：4\.72%/);
  assert.deepEqual(comparison,original);
});

test("统计参考保留精度与真零，不改变原报告金额显示", () => {
  assert.equal(resultValue({value:452703000,unit:'元/年',kind:'statistical_reference'}),'4.52703 亿元/年');
  assert.equal(resultValue({value:177343000,unit:'元/年',kind:'statistical_reference'}),'1.77343 亿元/年');
  assert.equal(resultValue({value:0,unit:'元/年',kind:'statistical_reference'}),'0 元/年');
  assert.equal(resultValue({value:452703000,unit:'元/年',kind:'statistical_aggregation'}),'4.52703 亿元/年');
  assert.equal(resultValue({value:1420000000,unit:'元/年',kind:'report_reference'}),'14.2 亿元/年');
});

test("补充资料只关联明确同年同地区记录，真零可见且不会填改原值", () => {
  const original={id:'report:MP-3',region:'海淀',year:2025,value:null,included_in:'report:SUPPLY'};
  const valid={id:'statistics:MP-3',kind:'statistical_reference',name:'牧业产值',metric_label:'行业产值',
    region:'海淀',year:2025,value:0,unit:'元/年',supplements_result_id:original.id,coverage:{scope:'全年行业统计'}};
  const record={...original,supplementary_results:[valid,valid,{...valid,id:'old',year:2024},{...valid,id:'foreign',region:'北京'},
    {...valid,id:'unlinked',supplements_result_id:'report:MP-1'},{...valid,id:'unknown',value:null},{...valid,id:'bad',value:NaN}]};
  const copy=structuredClone(record);
  assert.deepEqual(supplementaryResults(record),[valid]);
  const html=supplementaryHTML(record);
  assert.match(html,/2025 年行业产值参考/);assert.match(html,/0 元\/年/);assert.match(html,/非GEP净贡献/);
  assert.match(html,/data-id="statistics:MP-3"/);assert.doesNotMatch(html,/2024|data-id="foreign"/);
  assert.deepEqual(resultExportIds([record,valid,record]),[original.id,valid.id]);
  assert.deepEqual(record,copy);
  const hostile=supplementaryHTML({...original,supplementary_results:[{...valid,name:'<script>',metric_label:'<img onerror=bad>',coverage:{scope:'<bad>'}}]});
  assert.match(hostile,/&lt;img/);assert.doesNotMatch(hostile,/<script>|<img|<bad>/);
});

test("默认选主报告而非文件排序首位补充集，保留用户明确选择", () => {
  const supplement={id:'a-stats',is_supplement:true},report={id:'z-report',summary:{total_id:'z-report:GEP'}};
  assert.equal(preferredDataset([supplement,report]).id,report.id);
  assert.equal(preferredDataset([supplement,report],supplement.id).id,supplement.id);
  assert.equal(preferredDataset([supplement]).id,supplement.id);
  assert.equal(preferredDataset([]),undefined);
});
