const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync('static/report.js','utf8');
const listeners=[],hosts=new Map();
const document={addEventListener:(name,fn)=>listeners.push([name,fn]),getElementById:id=>hosts.get(id)||null};
const ctx={document,REPORT_DATA:{report_layout:{has_baseline:false},overview:{core_issues:[]}},
 esc:v=>String(v??'').replaceAll('<','&lt;').replaceAll('"','&quot;'),
 displayNumber:v=>Number.isFinite(v)?String(Number(v.toFixed(2))):'-',progressiveData:()=>({})};
vm.createContext(ctx);
vm.runInContext(src.slice(src.indexOf('  function scopeLabel('),src.indexOf('  function crossFrameInsightList(')),ctx);
vm.runInContext(src.slice(src.indexOf('  function applicationRootSummaries('),src.indexOf('  function qualityBadge(')),ctx);
vm.runInContext(src.slice(src.indexOf('  function applicationPatternView('),src.indexOf('  function applicationRootSummaries(')),ctx);
vm.runInContext(src.slice(src.indexOf('function schedulerMetrics('),src.indexOf('function versionPanel(')),ctx);
const row={scope:'application',scope_key:['A'],lens:'frame_func_info',availability:'target_only',
 target_coverage:{available_count:7,total_count:9},baseline_coverage:{available_count:0,total_count:0},
 comparison_rows:Array.from({length:105},(_,i)=>({item:`call-${i}`,target_value:i+1,baseline_value:null,delta:null})),changes:[]};
const before=JSON.stringify(row);
let markup=ctx.lensTables([row],'facts',false,{appName:'A'});
assert(markup.includes('<details class="application-data system-details" open>'));
assert(markup.includes('<summary>系统指标明细</summary><div class="lens-table-stack">'));
assert(!markup.includes('展开系统指标明细'));
assert(!markup.includes('<th>范围</th>')&&!markup.includes('基线')&&!markup.includes('<th>差值</th>'));
assert(markup.includes('共 105 项')&&markup.includes('第 1 / 6 页'));
assert.equal((markup.match(/<tbody>[\s\S]*?<\/tbody>/)||[''])[0].match(/<tr>/g).length,20);
assert(!markup.includes('call-104'));
const id=markup.match(/id="(lens-table-\d+)"/)[1];const host={id,innerHTML:markup};hosts.set(id,host);
const button={dataset:{lensPage:id,page:'1'},disabled:false};const click=()=>listeners.find(x=>x[0]==='click')[1]({target:{closest:()=>button}});
click();assert(host.innerHTML.includes('call-20')&&!host.innerHTML.includes('call-0</td>'));
assert(host.innerHTML.includes('第 2 / 6 页'));
button.dataset.page='5';click();assert(host.innerHTML.includes('call-104'));assert.equal((host.innerHTML.match(/<tbody>[\s\S]*?<\/tbody>/)||[''])[0].match(/<tr>/g).length,5);
const second=ctx.lensTables([row],'second',false,{appName:'A'});assert(second.includes('第 1 / 6 页'));
assert.equal(listeners.filter(x=>x[0]==='click').length,1);
ctx.resetLensPages({querySelectorAll:()=>[host]});assert(host.innerHTML.includes('第 1 / 6 页'));
assert.equal(JSON.stringify(row),before);
assert(ctx.lensTables([{...row,scope_key:['A','case']}],'facts',false,{appName:'A'}).includes('<th>范围</th>'));
assert(ctx.lensTables([row],'facts').includes('<th>范围</th>'));
assert(!ctx.lensHighlights([row]).includes('基线')&&!ctx.lensHighlights([row]).includes('劣化'));
assert(ctx.lensHighlights([row]).includes('本次记录')&&ctx.lensHighlights([row]).includes('7/9'));
assert(!ctx.lensCard(row).includes('基线')&&!ctx.detailComparisonTable(row).includes('基线'));
ctx.REPORT_DATA.report_layout.has_baseline=true;
const paired={...row,availability:'both',baseline_coverage:{available_count:4,total_count:8},
 comparison_rows:[{item:'measure',target_value:5,baseline_value:3,delta:2}],changes:[{item:'measure',target_value:5,baseline_value:3,delta:2}]};
assert(ctx.lensTables([paired],'facts',false,{appName:'A'}).includes('<th>基线版本</th>'));
assert(ctx.lensHighlights([paired]).includes('较基线增加 2')&&ctx.lensHighlights([paired]).includes('4/8'));
assert(!ctx.lensTables([row],'facts',false,{appName:'A'}).includes('基线'));
assert(!ctx.lensCard({...paired,target_coverage:{available_count:0,total_count:2}}).includes('差值 2'));
assert.equal(ctx.lensTables([],'facts'),'');assert.equal(ctx.applicationPatternView('A'),'');
ctx.REPORT_DATA.overview.core_issues=[{root_cause:'measure高负载',main_atom_operations:[
 {app_name:'A',test_scene_name:'case1',atom_scene_operation:'tap',affected_frames:7},
 {app_name:'A',test_scene_name:'case2',atom_scene_operation:'swipe',affected_frames:2},
 {app_name:'B',test_scene_name:'private-B',affected_frames:100}]},
 {root_cause:'other-root',main_atom_operations:[{app_name:'A',affected_frames:1}]}];
let summary=ctx.applicationRootSummary('A');assert(summary.includes('涉及 9 帧')&&summary.includes('tap（7 帧）'));
assert(!summary.includes('private-B')&&!summary.includes('100')&&!summary.includes('%'));
assert(summary.startsWith('<p class="application-root-summary">已保存结果中'));
ctx.REPORT_DATA.report_layout.has_baseline=false;
assert(!ctx.applicationSummaryView('A',{target_count:10}).includes('基线'));
assert(!ctx.applicationSummaryView('A',{target_count:10}).includes('原因未明'));
const threads={scheduler_threads:[{role:'main',thread_id:1},{role:'render',thread_id:2},{role:'composition',thread_id:3}]};
for(const platform of ['harmony','openharmony']){const html=ctx.schedulerMetrics({...threads,platform});assert(!html.includes('渲染线程'));assert(html.includes('CompThread')&&html.includes('TID 1'));}
assert(ctx.schedulerMetrics({...threads,platform:'aosp'}).includes('渲染线程'));
assert(ctx.schedulerMetrics({...threads,function_name:'ReceiveVsync'}).includes('渲染线程'));
assert(!src.includes('`已量化 ${issue.impact_exact'));
assert(src.includes("`影响时长 ${issue.impact_exact?'':'至少 '}"));
assert(!fs.readFileSync('templates/pages/application.html','utf8').includes('data-root-evidence-scope="application"'));
assert(!fs.readFileSync('templates/partials/root_saved_evidence.html','utf8').includes('sceGapCollection'));
console.log('application report: exact saved stats, app-only scope, absent baseline, real pagination, highlights, explicit OH, no empty pattern/internal ledger passed');

// Complete app-owned category counts supersede a globally truncated top list.
ctx.REPORT_DATA.root_cause_evidence={cases:[{title:'full-root',application_distribution:[{app_name:'A',observation_count:17}],
 operation_distribution:[{app_name:'A',test_case_name:'case-full',operation_name:'tap',observation_count:4}]}]};
summary=ctx.applicationRootSummary('A');
assert(summary.includes('涉及 17 帧')&&!summary.includes('涉及 9 帧'));
assert(summary.includes('tap（4 帧）'));
ctx.REPORT_DATA.report_layout.has_baseline=true;
ctx.REPORT_DATA.root_version_comparison={rows:[{title:'increased',applications:[{app_name:'A',target_count:6,baseline_count:2,delta:4}]},
 {title:'reduced',applications:[{app_name:'A',target_count:1,baseline_count:4,delta:-3}]}]};
summary=ctx.applicationSummaryView('A',{target_count:10,baseline_count:12});
assert(summary.includes('减少 2 帧')&&summary.includes('increased（+4 帧）')&&summary.includes('reduced（-3 帧）'));
assert(ctx.applicationDistributions('A').includes('<th>基线</th>'));
console.log('application comparison: complete category counts and both increase/reduction summaries passed');
