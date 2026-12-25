const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const test=require('node:test');
const code=fs.readFileSync(path.join(__dirname,'../static/report.js'),'utf8');
const helpers=code.slice(code.indexOf('const displayNumber'),code.indexOf('  const uniq'));
const start=code.indexOf('  function executionCoverageLabel(');
const functionCode=code.slice(start,code.indexOf('  initOperationComparison();',start));
test('应用表按稳定 ID 下钻并返回，跨页保留过滤范围和引用',()=>{
 const actions={},elements={};
 for(const id of ['applicationComparisonRows','applicationComparisonPager','applicationAnalysisDialog',
   'applicationAnalysisBody','applicationAnalysisTitle','applicationAnalysisClose','operationAnalysisDialog']){
   elements[id]={addEventListener(type,fn){actions[id+type]=fn;},
     showModal(){this.open=true;},close(){this.open=false;}};
 }
 const operations=Array.from({length:6},(_,i)=>({operation_id:'op'+i,test_scene_name:'用例'+i,
   atom_scene_operation:'操作'+i,operation_statistics:{}}));
 const apps=operations.map((row,i)=>({app_name:'应用'+i,target_count:10,baseline_count:9,frame_count_delta:1,
   coverage_complete:true,operations:[{operation_id:row.operation_id,whole_operation:true,target_count:10,
   baseline_count:9,frame_count_delta:1}],application_summary:{issues:[{title:'<em>布局</em>',
     text:'保存的证据',sources:[{operation:0}]}]}}));
 apps[5].operations.push({...apps[4].operations[0]});
 apps[5].application_summary.issues[0].counter_sources=[{operation:1}];
 const context={document:{getElementById:id=>elements[id]},operationSummaryReturn:null,
   ov:{application_comparison:{rows:apps,count_comparison_available:true},version_comparison:{target_frame_count:60}}};
 vm.runInNewContext(helpers+functionCode,context);
 let filter,opened,statistics;
 const showStatistics=(app,rows,operation,coverage)=>{statistics=coverage;};
 context.initApplicationComparison([...operations].reverse(),true,a=>filter=a,op=>opened=op,elements.operationAnalysisDialog,showStatistics);
 const click=(id,dataset)=>actions[id+'click']({target:{closest:()=>({dataset})}});
 assert.doesNotMatch(elements.applicationComparisonRows.innerHTML,/应用5/);
 click('applicationComparisonPager',{appPage:'1'});
 assert.match(elements.applicationComparisonRows.innerHTML,/应用5/);
 click('applicationComparisonRows',{appFilter:'5'});
 assert.equal(filter,apps[5]);
 click('applicationComparisonRows',{appAnalysis:'5'});
 assert.match(elements.applicationAnalysisBody.innerHTML,/<h2>辅助统计与快速分析<\/h2>[^]*sandbox="allow-scripts"/);
 assert.match(statistics,/共同执行[^]*同次差值[^]*排除帧数/);
 const summary=elements.applicationAnalysisBody.innerHTML.split('辅助统计与快速分析')[0];
 assert.match(summary,/<section class="op-summary op-core"><div class="op-core-heading"><h2>应用总结<\/h2>/);
 assert.match(summary,/目标 10 帧.*基线 9 帧.*差值 .*\+1/);
 assert.match(summary,/<h3><strong>1<\/strong><span>&lt;em&gt;布局/);
 assert.match(summary,/class="op-reading"[^]*保存的证据[^]*<details class="op-support"><summary>查看相关操作与反例/);
 assert.doesNotMatch(summary,/data-operation-priority|app-counts/);
 assert.match(elements.applicationAnalysisBody.innerHTML,/&lt;em&gt;布局/);
 assert.match(elements.applicationAnalysisBody.innerHTML,/用例5 · 操作5/);
 assert.match(elements.applicationAnalysisBody.innerHTML,/反例与限制 · .*用例4 · 操作4/);
 click('applicationAnalysisBody',{appOperation:'0'});
 assert.equal(opened,operations[5]);
 assert.equal(elements.applicationAnalysisDialog.open,false);
 actions.operationAnalysisDialogclose();
 assert.equal(elements.applicationAnalysisDialog.open,true);
 delete apps[0].application_summary;
 apps[0].operations[0].summarized=true;
 operations[0].operation_evidence={operation_summary:{overview:{text:'<操作结论>'}}};
 context.initApplicationComparison(operations,false,a=>filter=a,op=>opened=op,elements.operationAnalysisDialog,showStatistics);
 click('applicationComparisonRows',{appAnalysis:'0'});
 assert.doesNotMatch(statistics,/基线|同次差值/);
 const single=elements.applicationAnalysisBody.innerHTML.split('辅助统计与快速分析')[0];
 assert.match(single,/本版丢帧 10 帧[^]*<h3><strong>1<\/strong>[^]*用例0 · 操作0[^]*&lt;操作结论&gt;/);
 assert.equal(single.match(/用例0 · 操作0/g).length,1);
 assert.match(single,/丢帧 10 帧，居首/);
 assert.doesNotMatch(single,/基线|差值|查看相关操作/);
});
const showPageCode=code.slice(code.indexOf('  function showPage('),code.indexOf('  tabs.forEach(t => t.addEventListener'))+
 code.slice(code.indexOf('  const scopedFrameKey='),code.indexOf('  const frameInvestigationKey='));
function fixture(rows,available=true,hasBaseline=true,frameCards,baselineCards=[],groups=[],stages,savedEvidence){
 const events={},body={innerHTML:'',closest(){return null;},addEventListener(event,fn){events[event]=fn;}},buttons={};
 const dialogEvents={},dialog={open:false,showModal(){this.open=true;},close(){this.open=false;dialogEvents.close?.();},addEventListener(event,fn){dialogEvents[event]=fn;}};
 const restoreMessages=[];
 const answer={srcdoc:'',contentWindow:{postMessage(message){restoreMessages.push(message);}},removeAttribute(){this.srcdoc='';}},title={textContent:''},close={addEventListener(event,fn){this.click=fn;}};
 const returnButton={hidden:true,addEventListener(event,fn){this.click=fn;}};
 const pager={innerHTML:'',querySelector(selector){return {addEventListener(event,fn){buttons[selector]=fn;}}}};
 const messages={},focused=[],focusedCards=[],focusedSides=[];
 const context={operationSummaryReturn:null,pages:[],tabs:[],history:{},frameUiReady:false,
   PerfSageFrameTraceEvidence:{savedEvidence},
   addEventListener(event,fn){messages[event]=fn;},focusReportFrame(key,fromSummary,card,side){focused.push(key);focusedCards.push(card);focusedSides.push(side);context.showPage('frame',fromSummary);},
   REPORT_DATA:{report_layout:{has_baseline:hasBaseline},frame:{items:frameCards??rows.flatMap(row=>(row.agent_analysis?.frame_comparisons||[]).map(result=>({...row,frame_key:result.target_frame.observation_id}))),baseline_items:baselineCards}},ov:{operation_comparison:{rows,count_comparison_available:available},trace_frame_analysis:{groups},operation_summary_completed_stages:stages},
   document:{getElementById(id){return {operationComparisonRows:body,operationComparisonPager:pager,operationAnalysisDialog:dialog,operationAnalysisAnswer:answer,operationAnalysisTitle:title,operationAnalysisClose:close,frameReturnToOperationSummary:returnButton}[id]||null;}}};
 vm.createContext(context);
 context.frame=context.REPORT_DATA.frame;
 context.targetItems=context.frame.items;
 vm.runInContext(code.slice(code.indexOf('function frameAttributionRows('),code.indexOf('function frameInformation(')),context);
 vm.runInContext(helpers+showPageCode+functionCode+'initOperationComparison();',context);
 function clickFrameLink(attributes){
  const capture=[],bubble=[],sent=[];
  const iframe={document:{addEventListener(type,fn,useCapture){if(type==='click')(useCapture?capture:bubble).push(fn);}},
    window:{addEventListener(){}},parent:{postMessage(data){sent.push(data);messages.message({data,source:answer.contentWindow});}}};
  for(const [,script] of answer.srcdoc.matchAll(/<script>([\s\S]*?)<\/script>/g))vm.runInNewContext(script,iframe);
  const dataset=Object.fromEntries(Object.entries(attributes).map(([key,value])=>[
    key.replace(/-([a-z])/g,(_,letter)=>letter.toUpperCase()),value]));
  for(const click of [...capture,...bubble]){
   let stopped=false;
   click({target:{closest(selector){return selector.split(',').some(attr=>Object.hasOwn(attributes,attr.slice(6,-1)))?{dataset}:null;}},
    stopImmediatePropagation(){stopped=true;}});
   if(stopped)break;
  }
  return sent;
 }
 return {body,pager,dialog,answer,title,close,returnButton,restoreMessages,focused,focusedCards,focusedSides,clickFrameLink,showPage:context.showPage,message(data,source=answer.contentWindow){messages.message({data,source});},open(index){events.click({target:{closest(){return {dataset:{operationAnalysis:String(index)}};}}});},click(action){buttons['[data-operation-page="'+action+'"]']();}};
}
const rows=Array.from({length:12},(_,i)=>({app_name:'App',test_scene_name:'Case',atom_scene_operation:i===0?'<img src=x>':'Op'+i,target_count:20-i,baseline_count:8,frame_count_delta:12-i}));
test('comparison omits confirmed zero pairs before pagination without losing ties, improvements or unavailable counts',()=>{
 const zero={...rows[1],app_name:'nputmethod.anco',target_count:0,baseline_count:0,frame_count_delta:0};
 const input=[zero,rows[1],{...zero,app_name:'持平',target_count:13,baseline_count:13},
   {...zero,app_name:'改善',baseline_count:2,frame_count_delta:-2},
   {...zero,app_name:'新增',target_count:2,frame_count_delta:2},
   {...zero,app_name:'数量未知',baseline_count:null,frame_count_delta:null}];
 const table=fixture(input);
 assert.match(table.pager.innerHTML,/共 5 项.*1 \/ 1/);
 assert.doesNotMatch(table.body.innerHTML,/nputmethod/);
 assert.match(table.body.innerHTML,/新增.*持平.*改善.*数量未知/);
 assert.equal(input.length,6);
 assert.equal(input[0],zero);
 assert.match(fixture([zero]).body.innerHTML,/两侧均无丢帧/);
 const incomplete=fixture([zero],false);
 assert.match(incomplete.body.innerHTML,/nputmethod/);
 assert.match(incomplete.pager.innerHTML,/不代表完整版本变化/);
 assert.doesNotMatch(table.pager.innerHTML,/不代表完整版本变化/);
 assert.match(fixture([zero],true,false).body.innerHTML,/nputmethod/);
});
test('supplemental analyses are reachable without changing the original operation order',()=>{
 const table=fixture(rows.map((row,index)=>index===10||index===6?{...row,supplemental_analysis:true,
   agent_analysis:{status:'succeeded',html:'<p>已完成 '+index+'</p>'}}:row));
 assert.match(table.pager.innerHTML,/只看补充分析（2）/);
 table.click('next');
 const previous=table.body.innerHTML;
 table.click('supplemental');
 assert.match(table.pager.innerHTML,/返回全部操作.*共 2 项.*1 \/ 1/);
 assert.match(table.body.innerHTML,/Op6.*查看补充分析.*Op10.*查看补充分析/);
 assert.doesNotMatch(table.body.innerHTML,/Op5|未纳入总结范围/);
 table.open(1);
 assert.match(table.title.textContent,/Op10 · 补充分析（未纳入版本总结）/);
 assert.match(table.answer.srcdoc,/已完成 10/);
 table.click('supplemental');
 assert.equal(table.body.innerHTML,previous);
 assert.match(table.pager.innerHTML,/2 \/ 3/);
 assert.doesNotMatch(fixture(rows).pager.innerHTML,/补充分析/);
});
test('startup marks follow saved target and baseline evidence, not the operation name',()=>{
 const row={...rows[0],atom_scene_operation:'冷启动',startup_state_comparison:{
   basis:'native_startup_state_evidence',status:'different',counts:{target:{hot:2},baseline:{cold:1}}}};
 const html=fixture([row,rows[1]]).body.innerHTML;
 assert.match(html,/冷启动<\/button><div class="operation-startup".*目标 · 热启动.*基线 · 冷启动.*启动条件不同.*<td>20<\/td><td>8<\/td>/);
 assert.equal(html.match(/operation-startup/g).length,1);
 assert.doesNotMatch(fixture([row],true,false).body.innerHTML,/基线|启动条件不同/);
});
test('warm and prelaunch marks stay distinct and uncertain returns do not imply a mismatch',()=>{
 const row={...rows[1],startup_state_comparison:{status:'unknown',
   counts:{target:{warm:2,prelaunch:1},baseline:{warm_or_hot:1}}}};
 const html=fixture([row]).body.innerHTML;
 assert.match(html,/目标 · 温启动 2 次、温启动（预启动） 1 次.*基线 · 温热无法区分/);
 assert.doesNotMatch(html,/启动条件不同/);
});
test('Android and guest startup rows preserve mixed, unknown and missing records',()=>{
 const row={...rows[1],atom_scene_operation:'启动应用',startup_state_comparison:{
   basis:'bindApplication_marker_convention',status:'unknown',
   counts:{target:{cold:2,hot:1,unknown:1},baseline:{unknown:2}}}};
 assert.match(fixture([row]).body.innerHTML,/目标 · 冷启动 2 次、热启动 1 次、无法判定 1 次.*基线 · 无法判定/);
 const missing={...row,startup_state_comparison:undefined};
 assert.match(fixture([missing]).body.innerHTML,/目标 · 无记录.*基线 · 无记录/);
 assert.doesNotMatch(fixture([{...row,unbound_executions:[{}]}]).body.innerHTML,/operation-startup/);
});
test('case sequences separate sides and cases, sort execution IDs and filter without frame counts',()=>{
 const codeBlock=code.slice(code.indexOf('  function initCaseSequences('),start);
 const row={test_case_name:'<用例>',test_case_execution_id:'internal-Z',display_execution_id:'2',side:'target',selection_id:'A&B',
   operation_sequence:[[1,'<打开>'],[3,'滑动']],index_status:'partial',missing_ranges:[[2,2]]};
 const records=[{...row,test_case_execution_id:'internal-A',display_execution_id:'10',index_status:'missing_catalog',operation_sequence:[]},
   {...row,side:'baseline',index_status:'unknown',operation_sequence:[[null,'<返回>']]},row,
   {...row,test_case_name:'另一个',display_execution_id:null,capture_label:'100版本／1、LOG',index_status:'complete',operation_sequence:[[1,'搜索']]}];
 for(const paired of [true,false]){
   const panel={},picker={value:row.test_case_name},filter={value:''},runs={},count={};
   const sequencePrev={},sequenceNext={},sequencePage={};
   for(const element of [sequencePrev,sequenceNext,picker,filter])element.addEventListener=(event,fn)=>element[event]=fn;
   const elements={caseSequences:panel,sequenceCase:picker,sequenceFilter:filter,sequenceRuns:runs,sequenceCount:count};
   Object.assign(elements,{sequencePrev,sequenceNext,sequencePage});
   const data=records.filter(r=>paired||r.side==='target');
   vm.runInNewContext(helpers+codeBlock,{ov:{operation_execution_coverage:{operation_index_coverage:data}},
     REPORT_DATA:{report_layout:{has_baseline:paired}},document:{getElementById:id=>elements[id]}});
   assert.match(count.textContent,/2 个用例/);
   assert.match(picker.innerHTML,/&lt;用例&gt;/);
   assert.equal(sequencePage.textContent,'1 / 2');
   assert.equal(sequencePrev.disabled,true);
   assert.equal(sequenceNext.disabled,false);
   assert.match(runs.innerHTML,/执行 ID 2[^]*组 A&amp;B[^]*&lt;打开&gt;[^]*滑动[^]*目录缺少序号 2/);
   assert.doesNotMatch(runs.innerHTML,/执行 ID 10/);
   assert.equal(runs.innerHTML.includes('基线'),paired);
   if(paired)assert.match(runs.innerHTML,/目标[^]*基线[^]*序号未知 · &lt;返回&gt;/);
   assert.doesNotMatch(runs.innerHTML,/搜索|<打开>|internal/);
   sequenceNext.click();
   assert.equal(sequencePage.textContent,'2 / 2');
   assert.equal(sequenceNext.disabled,true);
   assert.equal(sequencePrev.disabled,false);
   assert.match(runs.innerHTML,/执行 ID 10[^]*缺少操作列表/);
   assert.doesNotMatch(runs.innerHTML,/执行 ID 2|基线/);
   sequencePrev.click();
   assert.match(runs.innerHTML,/执行 ID 2/);
   sequenceNext.click();
   filter.value='internal';filter.input();
   assert.equal(sequencePage.textContent,'0 / 0');
   assert.ok(sequencePrev.disabled&&sequenceNext.disabled);
   assert.match(runs.innerHTML,/没有匹配/);
   filter.value='10';filter.input();
   assert.equal(sequencePage.textContent,'1 / 1');
   assert.match(runs.innerHTML,/执行 ID 10/);
   assert.doesNotMatch(runs.innerHTML,/执行 ID 2/);
   picker.value='另一个';picker.change();
   assert.equal(filter.value,'');
   assert.match(runs.innerHTML,/原始采集 100版本／1、LOG[^]*搜索/);
   assert.doesNotMatch(runs.innerHTML,/滑动/);
 }
});
test('overview omits both execution panels and keeps the check on its referenced frame',()=>{
 const check={status:'执行待核实',detail:'行为差异',refs:['target']};
 const frames=[{frame_key:'target'},{frame_key:'other'}];
 const overview={operation_comparison:{rows:[{...rows[0],execution_checks:[check]}]},
   operation_execution_coverage:{operation_index_coverage:[{side:'target',operation_indices:[1],missing_ranges:[[2,3]]}]}};
 const inserted=[],panel={before:note=>inserted.push(note),querySelector:()=>null};
 const body={closest:()=>panel,addEventListener(){}},pager={querySelector:()=>({addEventListener(){}})};
 const elements={versionSummaryPanel:panel,operationComparisonRows:body,operationComparisonPager:pager};
 const setup=code.slice(code.indexOf('  const ov = REPORT_DATA.overview'),code.indexOf('  if(versionSummaryFrame)'));
 vm.runInNewContext(helpers+setup+functionCode+'initOperationComparison();',{
   REPORT_DATA:{overview,frame:{items:frames},report_layout:{has_baseline:true}},
   document:{querySelector:()=>null,getElementById:id=>elements[id],createElement:()=>({append(){}})}});
 assert.equal(inserted.length,0);
 assert.doesNotMatch(body.innerHTML,/执行待核实|行为差异/);
 assert.equal(frames[0].execution_check,check);
 assert.equal(frames[1].execution_check,undefined);
});
test('unbound operations leave execution details to the operation summary in both layouts',()=>{
 const target={side:'target',execution_id:'<run>',frame_count:20,index_count:3,reference_count:10,
   missing_ranges:[[4,10]],reason:'frame_outside_operation_intervals'};
 const baseline={side:'baseline',execution_id:'A',frame_count:8,index_count:4,reference_count:10,missing_ranges:[[2,2],[6,10]]};
 for(const paired of [true,false])for(const operation_evidence of [
    {summary_html:'<p>目标执行仅记录 3 步，原因待核实。</p>'},
    {operation_summary:{overview:{text:'目标执行仅记录 3 步，原因待核实。'},items:[]}}]){
  const report=fixture([{...rows[0],atom_scene_operation:'未提供操作',unbound_executions:paired?[target,baseline]:[target],
    operation_evidence}],true,paired);
  assert.match(report.body.innerHTML,/<td>未绑定操作<\/td><td>20<\/td>/);
  assert.doesNotMatch(report.body.innerHTML,/未提供操作|目标执行|基线执行|目录覆盖|未绑定记录/);
  assert.match(report.body.innerHTML,/查看分析/);
  report.open(0);
  assert.match(report.answer.srcdoc,/目标执行仅记录 3 步/);
 }
});
const f=fixture(rows);
assert(f.body.innerHTML.includes('&lt;img src=x&gt;')&&!f.body.innerHTML.includes('<img src=x>'));
assert(f.body.innerHTML.includes('+12')&&!f.body.innerHTML.includes('Op5'));
assert(f.pager.innerHTML.includes('1 / 3'));
f.click('prev');assert(f.pager.innerHTML.includes('1 / 3'));
f.click('next');assert(f.pager.innerHTML.includes('2 / 3')&&f.body.innerHTML.includes('Op5'));
f.click('next');assert(f.pager.innerHTML.includes('3 / 3')&&f.body.innerHTML.includes('Op11'));
f.click('next');assert(f.pager.innerHTML.includes('3 / 3'));
f.click('prev');assert(f.pager.innerHTML.includes('2 / 3'));
const partial=fixture(rows,false);assert(partial.body.innerHTML.includes('+12'));
const empty=fixture([]);assert(empty.pager.innerHTML.includes('0 项')&&empty.body.innerHTML.includes('暂无操作记录'));
console.log('operation comparison pagination, escaping, bounds and unavailable deltas passed');

test('the operation drawer keeps the measured difference and frame evidence visible together',()=>{
 const revision={presentation:'evidence_details',overview:{text:'布局负载增加。'},items:[{
  text:'目标布局负载更高。两侧独立统计。',priority:'P2',
  comparison_rows:[['目标','2 帧','35 ms','VSync 9'],['基线','1 帧','10 ms','VSync 7']]
 }]};
 const drawer=fixture([{...rows[0],operation_statistics:{html:'<body><h2>辅助统计与快速分析</h2></body>'},
  operation_evidence:{summary_html:summaryList,operation_summary:revision}}],true,true,[],[],[],[1,2,6]);
 drawer.open(0);
 assert(!drawer.answer.srcdoc.includes('<p data-operation-overview>布局负载增加。</p>'));
 assert(drawer.answer.srcdoc.includes('<h3><strong>P2</strong> 目标布局负载更高 · 影响帧数：目标 2 帧、基线 1 帧</h3><p>两侧独立统计。</p>'));
 assert.match(drawer.answer.srcdoc,/data-operation-evidence-table[^]*VSync 9[^]*VSync 7[^]*<\/table>/);
 assert.doesNotMatch(drawer.answer.srcdoc,/data-operation-folded-findings|<details>/);
 revision.show_operation_overview=true;
 const grouped=fixture([{...rows[0],operation_evidence:{summary_html:summaryList,operation_summary:revision}}],
   true,true,[],[],[],[1,2,6]);
 grouped.open(0);
 assert.match(grouped.answer.srcdoc,/<p data-operation-overview>布局负载增加。<\/p>[^]*目标布局负载更高/);
});

function issuePreview(category,facts,chart_explanation,operation_story,totals='',text='总述'){
 const bindings={},supplemental_evidence={};
 for(const [ref,fact] of Object.entries(facts)){
   if(ref.startsWith('T')){
     bindings[ref]={supplemental_ref:ref};
     supplemental_evidence[ref]=fact;
   }else bindings[ref]={fact};
 }
 const operation_summary={operation_story,input_id:'op',overview:{text},finding_ir:{input_id:'op',bindings},supplemental_evidence,
   items:[{priority:'P2',difference_category:category,owner_domain:'待确认',title:'业务变化',text:'完整量测',refs:Object.keys(facts),chart_explanation}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body>'+totals+'</body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 return report.answer.srcdoc;
}
test('retired frame account is not generated for saved operation inputs',()=>{
 const frame_count_balance={text:'新增 1 帧',target_frames:[
   {observation_id:'a',execution_id:'A',target:41,inside:false,baseline:91,status:'jank',cause:'测量高负载',costs:'负载 23.300 ms'},
   {observation_id:'b',execution_id:'A',target:42,inside:true,reference:92,status:'unmatched',cause:'原因待确认',evidence:'a < b'}
 ]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body><p>整段统计</p></body>'},
   operation_evidence:{summary_html:summaryList,frame_count_balance}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.doesNotMatch(html,/目标丢帧逐帧说明|operation-frame-account|查看全部 2 帧|负载 23.300 ms/);
 assert.match(html,/整段统计/);
 assert.doesNotMatch(html,/基线 92/);
});
test('core operation keeps the conclusion above optional evidence and the impact on the same heading',()=>{
 const operation_summary={operation_story:{layout:'core',intent:{},views:[]},overview:{text:'新增绑定负载。'},
   items:[{priority:'P2',difference_category:'负载',owner_domain:'三方应用',title:'列表项绑定新增，涉及 2 个丢帧，基线 0 个丢帧',
     text:'主线程重复绑定。',refs:[]}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.match(html,/op-summary op-core[^]*新增绑定负载。[^]*<strong>P2<\/strong>[^]*列表项绑定新增<\/span><\/h3><span>负载　·　涉及 2 个丢帧，基线 0 个丢帧/);
 assert.match(html,/主线程重复绑定。[^]*<details class="op-support"><summary>查看量测依据 · 三方应用/);
 assert.equal(html.match(/主线程重复绑定。/g).length,1);
});
test('single core uses the comparison layout without inventing a second side',()=>{
 const operation_summary={presentation:'evidence_details',overview:{text:'界面测量是主要热点。'},
   operation_story:{layout:'core',mode:'single',intent:{},support_indices:[1],views:[
    {kind:'timeline',platform:'aosp',execution:1,columns:[{vsync:201,offset_ms:0,window_ms:49,ref:'F1'}],
     tracks:[{item:0,hits:[201]}]}]},
   items:[{title:'界面测量负载，影响 2 帧',priority:'P1',text:'代表帧耗时 49.6 ms。另一帧未独立调查。',
     comparison_rows:[['目标','2 帧','91.2 ms','VSync 201']],refs:['F1']},
    {title:'等待 <资源>',priority:'P2',text:'等待对象待核实。',refs:['F2']}]};
 const drawer=fixture([{...rows[0],target_count:2,operation_statistics:{html:'<body>执行覆盖</body>'},
   operation_evidence:{schema:'single-version-summary/1',summary_html:summaryList,operation_summary}}],true,false);
 drawer.open(0);
 const html=drawer.answer.srcdoc;
 assert.match(html,/op-summary op-core[^]*本版丢帧 2 帧[^]*界面测量是主要热点。[^]*<strong>P1<\/strong>[^]*界面测量负载/);
 assert.match(html,/另一帧未独立调查。[^]*查看量测依据[^]*91.2 ms[^]*VSync 201[^]*其他问题[^]*等待 &lt;资源&gt;[^]*执行覆盖/);
 assert.doesNotMatch(html,/配对基线|缺少可靠配对|丢帧对照|基线帧|<th scope="col">侧别|<td>目标<\/td>|涉及 2 帧|undefined/);
});

test('saved revisions share the core layout without changing their published order or classification',()=>{
 for(const hasBaseline of [false,true]){
  const operation_summary={presentation:'evidence_details',finding_ir:{bindings:{}},show_operation_overview:true,
    overview:{text:'主线程测量占用较高。'},items:[{text:'测量开销。已核实。',priority:'P1'},
      {text:'调度等待。尚无归因。',priority:'P2'}]};
  const report=fixture([{...rows[0],operation_statistics:{html:'<body>原统计</body>'},operation_evidence:{
    schema:hasBaseline?'operation-evidence-ledger/1':'single-version-summary/1',summary_html:summaryList,operation_summary}}],
    true,hasBaseline);
  report.open(0);
  assert.match(report.answer.srcdoc,/op-summary op-core[^]*主线程测量占用较高。[^]*测量开销[^]*已核实。[^]*调度等待[^]*尚无归因。[^]*原统计/);
  assert.doesNotMatch(report.answer.srcdoc,/其他问题|undefined/);
 }
});

test('operation titles use the mean increase and count on worsening frames only',()=>{
 const facts=[
   {frames:8,positive_frames:6,target_us:118339,baseline_us:78370,
     increased_only:{target_us:118045,baseline_us:77752}},
   {frames:1,positive_frames:1,target_us:3210,baseline_us:0}
 ];
 const operation_summary={presentation:'evidence_details',overview:{text:'绘制负载增加。'},
   finding_ir:{bindings:{F1:{fact:facts[0]},F2:{fact:facts[1]}}},
   items:['traversal 负载增加','新增锁竞争'].map((title,i)=>({
     title,refs:['F'+(i+1)],priority:'P1',text:'绘制阶段。',new_issue:i===1,
     impact_scope:i?'，影响3.210ms，1次丢帧':'6.716ms，影响6次丢帧',
     impact_comparison:'两侧影响时长对照',net_impact_note:i?'':'全部 8 帧帧均净增 4.996 ms'
   }))};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body>原统计</body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}]);
 report.open(0);
 assert.match(report.answer.srcdoc,/traversal 负载增加，6 帧耗时增加，帧均增加 6\.716 ms/);
 assert.match(report.answer.srcdoc,/<em class="op-new-issue">新增<\/em>锁竞争，1 帧耗时增加，帧均增加 3\.210 ms/);
 assert.match(report.answer.srcdoc,/全部 8 帧帧均净增 4\.996 ms/);
 assert.doesNotMatch(report.answer.srcdoc,/新增丢帧中/);
});

test('published operation keeps its scoped resource evidence in both layouts',()=>{
 for(const hasBaseline of [false,true]){
  const resource_review={text:'主线程调度覆盖不完整。',details:['CPU <0> 忙碌时间 10 ms','未采集内存。']};
  const operation_summary={presentation:'evidence_details',finding_ir:{bindings:{}},items:[],overview:{text:'核对布局。'}};
  const report=fixture([{...rows[0],operation_statistics:{html:'<body>原统计</body>'},operation_evidence:{
    schema:hasBaseline?'operation-evidence-ledger/1':'single-version-summary/1',summary_html:summaryList,operation_summary,resource_review}}],
    true,hasBaseline);
  report.open(0);
  assert.match(report.answer.srcdoc,/核对布局。[^]*查看资源量测与缺口[^]*主线程调度覆盖不完整。[^]*CPU &lt;0&gt; 忙碌时间 10 ms[^]*未采集内存。[^]*原统计/);
  assert.equal(report.answer.srcdoc.match(/查看资源量测与缺口/g).length,1);
 }
});

test('other issues keep their category and priority independent of the main cause',()=>{
 const operation_summary={operation_story:{layout:'core',intent:{},views:[],support_indices:[0]},overview:{text:'列表负载增加。'},
   items:[{priority:'P1',difference_category:'I/O 阻塞',title:'主线程 I/O 等待增加，涉及 1 个丢帧',text:'未记录文件。',refs:[]},
     {priority:'P1',title:'跨帧列表负载增加',text:'覆盖更多帧。',refs:[]}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.equal(html.match(/<li data-operation-priority=/g).length,1);
 assert.match(html,/跨帧列表负载增加[^]*其他问题[^]*<details data-operation-support><summary>[^]*<strong>P1<\/strong> I\/O 阻塞[^]*主线程 I\/O 等待增加[^]*涉及 1 个丢帧[^]*未记录文件。/);
 assert.doesNotMatch(html,/支撑证据/);
});
test('repeated locks show one joint observation without conflating the two owners',()=>{
 const operation_summary={operation_story:{layout:'core',intent:{},views:[],support_indices:[0,1],
   repeated_locks:[{issues:[0,1],targets:[10,20],span_ms:69.675,uncovered:true}]},overview:{text:'绘制耗时增加。'},
   items:[{priority:'P2',difference_category:'锁阻塞',title:'资源锁等待（资源）新增，涉及 2 个丢帧',text:'未确认持锁者。',refs:[]},
     {priority:'P2',difference_category:'锁阻塞',title:'运行时锁等待（表锁）新增，涉及 2 个丢帧',text:'持锁方等待调度。',refs:[]}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.equal(html.match(/data-operation-lock-repeat/g).length,1);
 assert.match(html,/2 个丢帧都出现了资源锁等待和运行时锁等待，首尾帧起点相隔约 70 ms。基线未覆盖该时段/);
 assert.match(html,/未确认持锁者。[^]*持锁方等待调度。/);
});
test('the timeline belongs to operation totals and scatter samples to their original issue after sorting',()=>{
 const views=[{kind:'timeline',platform:'aosp',execution:1,tracks:[],columns:[{ref:'a',vsync:22,offset_ms:0,window_ms:20,status:'normal'}]},
   {kind:'scatter',item:0,ref:'T1'}];
 const operation_summary={operation_story:{layout:'core',intent:{},views,support_indices:[0]},overview:{text:'列表负载增加。'},
   supplemental_evidence:{T1:{function:'draw',examples:[{vsync:22,calls:1,load_ns:9000000,load:'9 ms',saved_jank:true},
     {vsync:33,calls:3,load_ns:4000000,load:'4 ms',saved_jank:false}]}},
   items:[{priority:'P2',title:'绘制（draw）负载增加',text:'绘制信息',refs:[]},{priority:'P1',title:'列表负载',text:'列表信息',refs:[]}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.match(html,/op-timeline[^]*丢帧分布[^]*丢帧回放[^]*列表信息[^]*其他问题[^]*绘制信息[^]*op-samples/);
 assert.equal(html.match(/class="op-samples"/g).length,1);
 assert.doesNotMatch(html,/查看丢帧时序|查看跨帧样本/);
});
test('independent distributions are labeled separately without an extra ranked issue',()=>{
 const sample=(n,calls,hits)=>({selected:'20 帧',observed:n+' 帧',calls,jank_vsyncs:hits,load:'5 ms'});
 const track={point:'draw',delta_ms:1,target:sample(8,10,[1,2]),baseline:sample(5,6,[3])};
 const html=issuePreview('负载',{},'',{layout:'core',intent:{},views:[],load_observations:[track]});
 assert.match(html,/跨帧量测 · draw 帧均负载持平，帧均调用次数增加 0.200 次[^]*帧数多 3 帧/);
 assert.equal(html.match(/<li data-operation-priority=/g).length,1);
});
test('a matched I/O window can show zero only with complete coverage',()=>{
 const make=(side,id,vsync,wait)=>({side,observation_id:id,vsync,family:'storage_io',covered_ns:100,window_ns:100,durations:{io_wait:wait}});
 const facts={F:{saved_io_samples:[{role:'main',observation_id:'f'}]},T1:make('target','f',12,'7.500 ms'),
   T2:make('baseline','f/baseline',8,'0.000 ms')};
 const show=()=>issuePreview('I/O 阻塞',facts,'无文件信息',{layout:'core',intent:{},views:[]});
 assert.match(show(),/目标 7.500 ms，基线 0.000 ms　目标帧 12 \/ 基线帧 8/);
 for(const [i,side] of [[1,'target'],[2,'baseline']]){
   Object.assign(facts['T'+i],{source_id:side,thread_id:i});
   facts['S'+i]={source_id:side,side,thread_id:i,observation_id:i===1?'s':'s/baseline',
     complete:true,io_wait_ns:i===1?983000:286000,vsync:20+i};
 }
 assert.match(show(),/目标帧 21 \/ 基线帧 22.*0\.983 ms.*0\.286 ms.*\+0\.697 ms/);
 facts.S2.thread_id=3;
 assert.doesNotMatch(show(),/0.983 ms/);
 facts.T2.covered_ns=99;
 assert.doesNotMatch(show(),/基线 0.000 ms/);
});
test('an operation story keeps the agent headline when ownership is unknown',()=>{
 const operation_summary={operation_story:{intent:{},views:[]},overview:{text:'单侧观察'},
   items:[{priority:'P1',title:'主线程等待',text:'等待 12 ms。'}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 assert.match(report.answer.srcdoc,/<h3><strong>P1<\/strong> 主线程等待<\/h3>[^]*等待 12 ms。/);
 assert.doesNotMatch(report.answer.srcdoc,/data-operation-owner/);
});
test('only remove identical plain counts already displayed above the overview',()=>{
 const summary='目标7帧、基线5帧，净增2帧。列表绑定变重。';
 const preview=delta=>issuePreview('负载',{},'',{intent:{},views:[]},
   '<div class="operation-statistics-totals"><strong>目标 7 帧</strong> · 基线 5 帧 · 差值 '+delta+'</div>',summary);
 assert.match(preview('+2'),/<p data-operation-overview>列表绑定变重。/);
 assert.ok(preview('+1（排除执行差异）').includes(summary));
 assert.ok(preview('+3').includes(summary));
 const core=issuePreview('负载',{},'',{layout:'core',intent:{},views:[{kind:'timeline',execution:1,platform:'aosp',
   columns:['normal','jank','weak','missing','unmatched'].map((status,i)=>({ref:'r'+i,status,vsync:i+1,window_ms:10,offset_ms:i*10})),
   tracks:[{item:0,hits:[1,2,3,4]},{item:0,hits:[1,2,3,4,5]}]}]},
   '<div class="operation-statistics-totals"><strong>目标 7 帧</strong> · 基线 5 帧 · 差值 +2</div>',summary.replace('。','；'));
 assert.match(core,/<p data-operation-overview>列表绑定变重。/);
 assert.match(core,/1 帧对应的基线正常，1 帧两侧都丢帧，3 帧缺少可靠配对/);
});
test('story keeps the conclusion visible with a one-line comparison and optional timeline',()=>{
 const T1={scope:'paired_frame',comparison:'paired',target_vsync:10,baseline_vsync:20,
   function:'draw',target_load:'8 ms',baseline_load:'4 ms'};
 const columns=[{vsync:12,offset_ms:0,window_ms:20,status:'missing'},
   {vsync:10,offset_ms:80,window_ms:20,status:'normal',baseline:20,stage:'<click>'}];
 const html=issuePreview('负载',{T1},'绘制负载增加',{intent:{raw:'<script>',description:'<script>'},
   views:[{kind:'timeline',platform:'aosp',execution:1,columns,tracks:[{item:0,hits:[10]}]}]});
 assert.match(html,/丢帧回放 · Android[^]*left:80%;width:20%/);
 assert.match(html,/data-event-card hidden[^]*目标帧 12[^]*未覆盖[^]*data-event-card>[^]*目标帧 10[^]*基线帧 20[^]*正常/);
 assert.match(html,/&lt;script&gt;[^]*&lt;click&gt;[^]*data-prev[^]*data-next/);
 assert.match(html,/<details class="op-support"><summary>查看丢帧时序<\/summary>[^]*<\/details>[^]*绘制负载增加[^]*op-values[^]*目标 8\.000 ms，基线 4\.000 ms/);
 assert.doesNotMatch(html,/issue-bar|完整量测/);
});
test('scatter shows a measured counterexample with actual frame identifiers',()=>{
 const T1={function:'<draw>',examples:[
   {vsync:33,calls:1,load:'9 ms',load_ns:9000000,saved_jank:true},
   {vsync:37,calls:4,load:'2 ms',load_ns:2000000,saved_jank:false}]};
 const html=issuePreview('负载',{T1},'解释',{intent:{},views:[{kind:'scatter',item:0,ref:'T1'}]});
 assert.match(html,/<details class="op-support"><summary>查看跨帧样本<\/summary>[^]*&lt;draw&gt;[^]*<svg[^]*帧 33 · 1 次 · 9 ms[^]*帧 37 · 4 次 · 2 ms/);
 assert.doesNotMatch(html,/NaN|<draw>|data-event-card/);
});
test('chart explanation replaces the measurement paragraph only when a chart is drawn',()=>{
 const T1={scope:'paired_frame',comparison:'paired',target_vsync:10,baseline_vsync:20,
   function:'draw',target_load:'8 ms',baseline_load:'4 ms'};
 const text='开销集中在 <draw> 内部。';
 const html=issuePreview('负载',{T1},text);
 assert.match(html,/issue-chart[^]*开销集中在 &lt;draw&gt; 内部。/);
 assert.doesNotMatch(html,/完整量测/);
 assert.match(issuePreview('负载',{T1}),/完整量测/);
 assert.match(issuePreview('负载',{},text),/完整量测/);
});
test('the same load measure is charted only with complete coverage on the same platform',()=>{
 for(const platform of ['aosp','harmony','guest','host']){
   const T1={platform,function:'<draw>',side:'target',scope:'observed_frame_series',complete:'4 帧',selected:'4 帧',load:'12 ms',calls:4};
   const T2={...T1,side:'baseline',load:'0 ms',calls:0};
   const html=issuePreview('负载',{T1,T2});
   assert.match(html,/issue-chart[^]*&lt;draw&gt; · 帧均负载[^]*\+3\.000 ms[^]*width:0%/);
   assert.match(html,/帧均调用 1.000 \/ 0.000 次/);
   assert.doesNotMatch(issuePreview('负载',{T1,T2:{...T2,complete:'2 帧'}}),/issue-chart/);
   assert.doesNotMatch(issuePreview('负载',{T1,T2:{...T2,platform:platform==='guest'?'host':'guest'}}),/issue-chart/);
 }
});
test('paired and one-sided supply losses have separate labels and scales',()=>{
 const T1={root_cause_id:'cpu_supply',side:'target',recorded_impact:'8.471 ms',observation_id:'x',vsync:11,matched_baseline_vsync:33};
 const T2={...T1,side:'baseline',observation_id:'x/baseline',vsync:33,recorded_impact:'3.402 ms'};
 const T3={...T1,observation_id:'y',vsync:22,recorded_impact:'23.175 ms'};
 const html=issuePreview('供给',{T1,T2,T3});
 assert.match(html,/\+5\.069 ms[^]*width:100%[^]*仅目标估算 · 22[^]*23\.175 ms/);
 assert.doesNotMatch(issuePreview('供给',{T1,T2:{...T2,vsync:34}}),/issue-pair/);
});
test('waiting for another thread never implies a zero baseline or a confirmed owner',()=>{
 const F1={saved_wait:{waiting_tid:12,blocker:'worker<script>',wait_ns:6000000,function:'work',function_ns:4000000}};
 const html=issuePreview('Sleep 阻塞',{F1});
 assert.match(html,/issue-flow[^]*6\.000 ms[^]*worker&lt;script&gt;[^]*work · 4\.000 ms/);
 assert.doesNotMatch(html,/issue-bar|持锁/);
});
test('the threshold fluctuation estimate appears below the delta and the summary keeps its threshold notes',()=>{
 const notes=['<p class="operation-threshold-note">基线有 5 帧贴近时长阈值。</p>',
  '<p class="operation-radar-threshold">基线有 6 帧贴近雷达阈值。</p>'];
 const row={...rows[0],threshold_sensitivity:{near_jank_delta:3,possible_fluctuation_frames:2},
  operation_statistics:{html:'<body><p>统计</p></body>',comparison_coverage:{
   common_executions:2,comparable_frame_count_delta:4,excluded_test_execution_frames:8}},
  operation_evidence:{summary_html:'<section><h2>操作总结</h2>'+notes.join('')+'</section>',
   operation_summary:{overview:{text:'已有总结'},items:[]}}};
 const report=fixture([row]);
 assert.match(report.body.innerHTML,/<td class="diff-positive">\+12<br><span class="muted">（同次操作差值 \+4，排除测试用例执行差异 8 帧）<\/span><br>/);
 assert.match(report.body.innerHTML,/（可能受阈值波动影响 2 帧）<\/span><\/td>/);
 assert.doesNotMatch(report.body.innerHTML,/临界丢帧净差/);
 report.open(0);
 for(const note of notes)assert.equal(report.answer.srcdoc.split(note).length,2);
 assert.doesNotMatch(fixture([{...row,threshold_sensitivity:{near_jank_delta:3,possible_fluctuation_frames:0}}]).body.innerHTML,
  /可能受阈值波动影响/);
});

test('the operation drawer keeps its scoped answer above saved statistics',()=>{
 const drawer=fixture([{...rows[0],operation_evidence:{focus_html:'<section>首页布局减少</section>'},
   operation_statistics:{retained_statistics:[{title:'布局',statistics:{target_frames:1}}]}}]);
 drawer.open(0);
 assert.match(drawer.answer.srcdoc,/首页布局减少[\s\S]+辅助统计与快速分析/);
});

test('a gain with only a focus answer can open its original operation drawer',()=>{
 const drawer=fixture([{...rows[0],target_count:0,baseline_count:2,frame_count_delta:-2,
   operation_evidence:{focus_html:'<section>执行 334 阶段 1，差值 -14 ms</section>'}}]);
 assert.match(drawer.body.innerHTML,/查看分析/);
 drawer.open(0);
 assert.match(drawer.answer.srcdoc,/执行 334 阶段 1，差值 -14 ms/);
});

test('an unselected operation opens statistics from saved counts',()=>{
 const drawer=fixture([{...rows[0],operation_statistics:{retained_statistics:[
  {title:'<root>',statistics:{target_frames:2,baseline_comparison:{target_frames:0,frame_delta:2}}}
 ]}}]);
 assert.match(drawer.body.innerHTML,/查看分析/);
 drawer.open(0);
 assert.match(drawer.answer.srcdoc,/<th scope="row">&lt;root&gt;<\/th><td>2<\/td><td>0<\/td><td>2<\/td>/);
});

const analyzed=fixture([{...rows[0],agent_analysis:{status:'succeeded',rank:1,title:'<title>',conclusion:'<script>evil()</script>'}},{...rows[1],agent_analysis:{status:'failed',rank:2,error:'/srv/private/report.html'}}]);
const nativeEvidence=fixture([{...rows[0],operation_evidence:{html:'<section>操作劣化证据</section>'},
 agent_analysis:{status:'succeeded',html:'<!doctype html><html><head><meta charset="utf-8"></head><body><p>原分析</p></body></html>'}}]);
nativeEvidence.open(0);
assert(nativeEvidence.answer.srcdoc.includes('<body><section>操作劣化证据</section><p>原分析</p>'));
const summaryList='<section><h2>操作总结</h2><ol><li>甲</li><li>乙</li><li>丙</li><li>丁</li></ol></section>';
const displayedSummaryList=summaryList.replace('<h2>操作总结</h2>','<h2>操作小结</h2>');
test('finding buttons follow the cited card across reading order, reference labels and return',()=>{
 const operation_summary={presentation:'evidence_details',overview:{text:'主要变化'},finding_ir:{bindings:{}},
  impact_ordered:true,reading_order:[1,0,2,3],jank_review:{support_indices:[0],text:'对照明细'},
  items:[{text:'锁等待',priority:'P2',frame_link:{observation_id:'a',vsync:8,baseline_vsync:4,reference_only:true}},
   {text:'布局变慢',priority:'P1',frame_link:{observation_id:'b',vsync:8,baseline_vsync:7}},
   {text:'目标侧绘制',priority:'P3',frame_link:{observation_id:'c',vsync:9}},
   {text:'阶段耗时波动',stage_observation:true}]};
 const row={...rows[1],operation_statistics:{html:'<body>统计</body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}};
 const cards=[{...rows[2],frame_key:'b'},...['a','b','c'].map(frame_key=>({...rows[1],frame_key}))];
 const report=fixture([row],true,true,cards);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.equal(html.match(/查看对应帧/g).length,3);
 assert.match(html,/布局变慢[^]*?data-codrax-observation="b"[^]*?对照基线 7/);
 assert.match(html,/无直接基线对照[^]*仅参考基线 4[^]*补充量测[^]*阶段耗时波动/);
 for(const [i,id] of ['a','b','c'].entries()){
  const [message]=report.clickFrameLink({'codrax-side':'target','codrax-observation':id,'operation-frame-link':''});
  assert.equal(message.fromFinding,true);
  assert.equal(report.focusedCards.at(-1),cards[i+1]);
  report.returnButton.click();
  assert.equal(report.restoreMessages.at(-1).observation_id,id);
 }
});
const comparisonRows=[
 {...rows[0],atom_scene_operation:'容器重启',
  operation_evidence:{summary_html:summaryList,operation_summary:{overview:{text:'容器重启结论'}}},
  operation_statistics:{html:'<body><p>重启统计</p></body>'}},
 {...rows[1],atom_scene_operation:'后台销毁',frame_count_delta:-1,
  operation_evidence:{summary_html:'<section><h2>操作总结</h2><p>后台销毁少 1 帧</p></section>',
   details_html:'<details><summary>执行对照明细</summary><p>执行证据</p></details>'+
    '<details><summary>应用与操作事件核对</summary><ul><li>重复的核对内容</li></ul></details>'},
  operation_statistics:{html:'<body><p>后台统计</p></body>'}}
];
const sameFormat=fixture(comparisonRows,true,true,undefined,[],[],[1,2,6]);
test('two operations in one comparison do not invent priorities for saved summaries',()=>{
 const report=fixture([{
  ...comparisonRows[0],operation_evidence:{operation_summary:{overview:{text:'首项结论'},items:[{text:'首项发现',evidence_detail:'持锁方身份待确认。'}],
   validation_warning:'unbound quantity'},summary_html:summaryList}
 },{
  ...comparisonRows[1],operation_evidence:{summary_html:'<section><h2>操作总结</h2><h3>主要问题</h3><ol class="summary-problems"><li>等待增加</li><li>绘制变慢</li><li data-conclusion-kind="unresolved"><strong>原因待确认</strong>。Trace 信息不足。</li></ol></section>'}
 }],true,true,undefined,[],[],[1,2,6]);
 report.open(0);
 assert.doesNotMatch(report.answer.srcdoc,/data-operation-priority/);
 assert.match(report.answer.srcdoc,/首项结论/);
 assert.match(report.answer.srcdoc,/<span data-operation-finding>首项发现<\/span><\/p><p>持锁方身份待确认。<\/p>/);
 assert.doesNotMatch(report.answer.srcdoc,/待复核|data-operation-summary-review/);
 assert.doesNotMatch(report.answer.srcdoc,/暂无调查回执|深入调查/);
 report.open(1);
 assert.doesNotMatch(report.answer.srcdoc,/data-operation-summary-review/);
 assert.doesNotMatch(report.answer.srcdoc,/主要问题/);
 assert.match(report.answer.srcdoc,/<h3 data-operation-findings>预分析发现<\/h3>/);
 assert.doesNotMatch(report.answer.srcdoc,/data-operation-priority|content:\s*"P" counter\(list-item\)/);
 assert.match(report.answer.srcdoc,/<li>等待增加<\/li><li>绘制变慢<\/li>/);
 assert.doesNotMatch(report.answer.srcdoc,/原因待确认/);
 assert.match(report.answer.srcdoc,/<details><summary>Trace 证据覆盖<\/summary><p>Trace 信息不足。<\/p>/);
});
assert.equal((sameFormat.body.innerHTML.match(/data-operation-analysis=/g)||[]).length,2);
for(const [index,ownText,otherText] of [[0,'容器重启结论','后台销毁少 1 帧'],[1,'后台销毁少 1 帧','容器重启结论']]){
 sameFormat.open(index);
 const html=sameFormat.answer.srcdoc;
 assert.equal((html.match(/<h2>操作小结<\/h2>/g)||[]).length,1);
 assert(!html.includes('<h2>操作总结</h2>'));
 assert(html.indexOf('<h2>操作小结</h2>')<html.indexOf(ownText));
 assert(html.indexOf(ownText)<html.indexOf('<h2>辅助统计与快速分析</h2>'));
 assert(!html.includes(otherText));
}
assert(!sameFormat.answer.srcdoc.includes('深入调查'));
assert(!sameFormat.answer.srcdoc.includes('应用与操作事件核对'));
assert(sameFormat.answer.srcdoc.includes('执行对照明细')&&sameFormat.answer.srcdoc.includes('执行证据'));

test('the application mismatch and the excluded comparison stay visible with either summary revision',()=>{
 const notice='<ul><li data-conclusion-kind="application-mismatch"><strong>基线疑似跑错应用</strong>。'+
  '执行 run-23 的该录制片段不参与 codrax agent 双帧对比调查。</li></ul>';
 for(const phase of ['first','revised']){
  const drawer=fixture([{...comparisonRows[0],operation_evidence:{summary_html:summaryList,
   operation_summary:{phase,overview:{text:'其他执行中布局变慢。'},items:[],application_review_html:notice}}}]);
  drawer.open(0);
  const summary=drawer.answer.srcdoc.split('<h2>辅助统计与快速分析</h2>')[0];
  assert(summary.includes(notice));
  assert(summary.includes('其他执行中布局变慢。'));
  assert.equal(summary.split('基线疑似跑错应用').length,2);
 }
});

const samples=fixture([{...comparisonRows[0],operation_evidence:{summary_html:summaryList,
 operation_summary:{overview:{text:'总结正文'},items:[
  {text:'目标侧等待更长。',evidence_detail:'其中 VSync 23 等待 10 ms。'},
  {text:'三帧供给损失较高。',evidence_table:{columns:['目标 VSync','频率损失估算'],
   rows:[[33,'1 ms'],[34,'2 ms'],[35,'<3 ms>']]}}
 ]}}}]);
samples.open(0);
assert(samples.answer.srcdoc.includes('<span data-operation-finding>目标侧等待更长。</span></p><p>其中 VSync 23 等待 10 ms。</p></li>'));
assert(samples.answer.srcdoc.includes('<table data-operation-evidence-table>'));
assert(samples.answer.srcdoc.includes('<th scope="col">频率损失估算</th>'));
assert(samples.answer.srcdoc.includes('<td>35</td><td>&lt;3 ms&gt;</td>'));

test('compressed Codrax originals are read only after expansion',async()=>{
 const row={...comparisonRows[0],agent_analysis:{status:'succeeded',frame_comparisons:[
  {status:'succeeded',investigation_id:'lazy',target_frame:{observation_id:'lazy-frame',vsync_id:23},
   answer_html_ref:'codrax-answer-0',answer_markdown:'保存的纯文本'}]}};
 const reads=[];
 const drawer=fixture([row],true,true,undefined,[],[],[1,2,6],async ref=>{
  reads.push(ref);return '<p>解压后的原文</p>';
 });
 drawer.open(0);
 assert(drawer.answer.srcdoc.includes('data-codrax-report-index="0"'));
 assert(!drawer.answer.srcdoc.includes('解压后的原文')&&!drawer.answer.srcdoc.includes('保存的纯文本'));
 assert.deepEqual(reads,[]);
 drawer.message({type:'codrax-load-operation-report',index:0});
 await new Promise(setImmediate);
 assert.deepEqual(reads,['codrax-answer-0']);
 assert.match(drawer.restoreMessages[0].html,/解压后的原文/);
 assert.match(drawer.restoreMessages[0].html,/default-src 'none'/);
});

const singleDrawer=fixture([{...rows[0],
 agent_analysis:{status:'succeeded',html:'<p>旧版模型总结</p>',generation_in_progress:true},
 operation_statistics:{html:'<html><body><p>执行覆盖</p></body></html>'},
 operation_evidence:{schema:'single-version-summary/1',summary_html:summaryList,
  investigation_html:'<p>单侧结构化结论</p>'}}],true,false);
singleDrawer.open(0);
assert(singleDrawer.answer.srcdoc.includes(displayedSummaryList));
assert(!singleDrawer.answer.srcdoc.includes('旧版模型总结'));
assert(!singleDrawer.body.innerHTML.includes('结论生成中'));
assert(singleDrawer.answer.srcdoc.indexOf('辅助统计与快速分析')<singleDrawer.answer.srcdoc.indexOf('执行覆盖'));
assert(singleDrawer.answer.srcdoc.indexOf('执行覆盖')<singleDrawer.answer.srcdoc.indexOf('codrax agent 深入调查'));
assert(singleDrawer.answer.srcdoc.includes('<p>单侧结构化结论</p>'));

test('single version presents native measurements separately from Agent receipts',()=>{
 const drawer=fixture([{...rows[0],operation_statistics:{html:'<body>执行覆盖</body>'},
  operation_evidence:{schema:'single-version-summary/1',summary_html:summaryList},
  agent_analysis:{status:'succeeded',frame_comparisons:[
   {status:'succeeded',investigation_id:'seed',target_frame:{observation_id:'f0',vsync_id:23},answer_markdown:'代表帧调查'},
   {status:'succeeded',comparison_id:'verified',method:'native_group_check',
    target_frame:{observation_id:'f1',vsync_id:24},answer_markdown:'本帧独占运行时间为 7.000 ms'}
  ]}}],true,false);
 drawer.open(0);
 const html=drawer.answer.srcdoc;
 assert.match(html,/24[^<]* · 工作台逐帧核验<\/summary>/);
 assert(html.includes('data-codrax-investigation-frame="f1"'));
 assert(html.includes('本帧独占运行时间为 7.000 ms'));
 assert.equal(html.split('代表帧调查').length,2);
});

const revisedSingle=fixture([{...rows[0],
 operation_statistics:{html:'<body><section><h2>辅助统计与快速分析</h2><h3>预分析根因统计</h3></section></body>'},
 operation_evidence:{schema:'single-version-summary/1',
  summary_html:'<section><h2>操作总结</h2><h3>主要问题</h3><p>旧版确定性正文</p></section>',
  operation_summary:{phase:'revised',overview:{text:'新版结论'},items:[]}}}],true,false);
revisedSingle.open(0);
assert(revisedSingle.answer.srcdoc.includes('新版结论'));
assert(revisedSingle.answer.srcdoc.includes('预分析根因统计'));
assert(!revisedSingle.answer.srcdoc.includes('主要问题'));
assert(!revisedSingle.answer.srcdoc.includes('旧版确定性正文'));
const comparisonInvestigation=fixture([{...rows[0],
 operation_statistics:{html:'<html><body><section><h2>辅助统计与快速分析</h2><p>执行对照</p></section></body></html>'},
 agent_analysis:{status:'succeeded',frame_comparisons:[{status:'succeeded',investigation_id:'interval',
  target_frame:{observation_id:'target-frame',vsync_id:23},answer_markdown:'原始调查 <script>'}]},
 operation_evidence:{summary_html:summaryList,investigation_html:'<p>双侧结构化结论</p>'}}]);
comparisonInvestigation.open(0);
const investigationHtml=comparisonInvestigation.answer.srcdoc;
assert(investigationHtml.indexOf('执行对照')<investigationHtml.indexOf('codrax agent 深入调查'));
assert(investigationHtml.includes('双侧结构化结论')&&investigationHtml.includes('原始调查 &lt;script&gt;'));
assert(investigationHtml.includes('data-codrax-investigation-frame="target-frame"'));

for(const reason_code of [undefined,'summary_model_unavailable']){
 const drawer=fixture([{...rows[0],
  operation_statistics:{html:'<body><p>统计明细</p></body>'},
  operation_evidence:{summary_html:'<section><h2>操作总结</h2><p>丢帧比基线多 3 帧（5 比 2）。</p></section>',
   investigation_html:'<p>旧版补充归纳</p>',
   operation_summary:{last_attempt:{phase:'revised',status:'unavailable',reason_code,
    investigation:{with_structured_evidence:1,without_structured_evidence:1,target_frames_with_structured_evidence:1}}}}}]);
 drawer.open(0);
 const html=drawer.answer.srcdoc;
 assert(html.indexOf('丢帧比基线多 3 帧')<html.indexOf('辅助统计与快速分析'));
 assert(!html.includes('旧版补充归纳'));
 assert(!html.includes('总结生成状态'));
 assert(!html.includes('个目标帧关联到可用的结构化调查结果'));
 assert(!html.includes(reason_code?'本轮未发起归纳':'本轮未生成新版模型总结'));
 assert(!html.includes('暂无 LangChain 总结'));
}

for(const revised of [false,true]){
 const row={...rows[0],
  operation_statistics:{html:'<body><section><h2>辅助统计与快速分析</h2><p>原有执行对照</p>'+
    '<details><summary><h3 style="display:inline">对照帧时长差异</h3></summary><table></table></details></section></body>'},
  operation_evidence:{summary_html:summaryList,investigation_html:'<p>旧版补充归纳</p>',
   codrax_lock_groups:[{kind:'monitor_contention',holder_site:'Ui.update',representative:'one',
    samples:[{comparison_id:'one',delta_ns:2000000,work:[],target:{source_id:'s',thread_id:1,start_ns:0,end_ns:3}}]}],
   operation_summary:{phase:revised?'revised':'first',overview:{text:revised?'二版结论':'首版结论'},
    ...(revised?{first_summary:{overview:'首版结论',items:[]}}:{}),
    items:[{text:'类校验 <原证据>',causality:'帧级因果未证实',paired_lock:revised}],
    last_attempt:{phase:'revised',status:revised?'succeeded':'unavailable',
     investigation:{with_structured_evidence:1,without_structured_evidence:1}}}},
  agent_analysis:{status:'succeeded',frame_comparisons:[
   {status:'succeeded',investigation_id:'r',context_basis:'operation_reference',
    target_frame:{observation_id:'r'},answer_html:'<p>原始报告</p>'},
   {status:'failed',investigation_id:'f',target_frame:{observation_id:'f'}}]}};
 const drawer=fixture([row]);drawer.open(0);
 const html=drawer.answer.srcdoc;
 assert(html.indexOf('<h2>操作小结</h2>')<html.indexOf('<h2>辅助统计与快速分析</h2>'));
 assert(html.indexOf('原有执行对照')<html.indexOf('<h2>Codrax Agent 深入调查</h2>'));
 assert(html.includes(revised?'二版结论':'首版结论'));
 assert(!html.includes(revised?'首版结论':'二版结论'));
 assert.equal((html.match(/<h2>操作小结<\/h2>/g)||[]).length,1);
 assert(html.includes('<span data-operation-finding>类校验 &lt;原证据&gt;</span>'));
 assert(html.indexOf('data-operation-lock-conclusion')>html.indexOf('<h2>Codrax Agent 深入调查</h2>'));
 assert(!html.includes('帧级因果未证实')&&!html.includes('本轮深查证据不全'));
 assert(!html.includes('总结生成状态')&&!html.includes('保留已发布总结'));
 assert(html.includes('正在加载原始报告')&&html.includes('分析失败')&&!html.includes('旧版补充归纳'));
 drawer.message({type:'codrax-load-operation-report',index:0},{});
 assert.equal(drawer.restoreMessages.length,0);
 drawer.message({type:'codrax-load-operation-report',index:0});
 assert(drawer.restoreMessages[0].html.includes('<p>原始报告</p>'));
 assert(html.includes(' · 参考窗口</summary>'));
 assert(!html.includes(summaryList)&&!html.includes('对照帧时长差异'));
}

for(const hasBaseline of [false,true]){
 const baseline={observation_id:'baseline',vsync_id:20};
 const frames=[
  {investigation_id:'shared',status:'succeeded',target_frame:{observation_id:'target-1',vsync_id:11},
   baseline_frames:hasBaseline?[baseline]:[],answer_markdown:'Markdown for shared interval'},
  {investigation_id:'shared',status:'succeeded',target_frame:{observation_id:'target-2',vsync_id:12,report_frame_keys:['older-key','target-2']},
   baseline_frames:hasBaseline?[baseline]:[],matching_review:{decision:'reference_only'},
   answer_html:'<p>Original interval HTML</p>',answer_markdown:'Markdown for shared interval'},
 {investigation_id:'text',status:'succeeded',target_frame:{observation_id:'target-3',vsync_id:13},
   answer_markdown:'# 问题\n\n```text codrax-user-request\nPrompt omitted from drawer\n```\n\nMarkdown fallback <example>'},
  {investigation_id:'status',status:'timed_out',target_frame:{observation_id:'target-4',vsync_id:14}}
 ];
 const row={...rows[0],operation_statistics:{html:'<html><body><p>统计</p></body></html>'},
  operation_evidence:{schema:hasBaseline?'operation-evidence-ledger/1':'single-version-summary/1',
   summary_html:summaryList,investigation_html:'<p>结构化发现</p>'}};
 const agent_analysis={status:'succeeded',frame_comparisons:frames};
 if(hasBaseline)row.agent_analysis=agent_analysis;
 const cards=frames.map(result=>({...row,frame_key:result.target_frame.observation_id}));
 const drawer=fixture([row],true,hasBaseline,cards,hasBaseline?[{...row,frame_key:'baseline'}]:[],[{...row,agent_analysis}]);
 drawer.open(0);
 const html=drawer.answer.srcdoc;
 assert(html.includes('<p>结构化发现</p>'));
 assert(!html.includes('Original interval HTML'));
 assert.equal(html.split('data-codrax-report-index="0"').length-1,1);
 const titles=Array.from(html.matchAll(/<summary>([^<]+)<\/summary>/g),match=>match[1]);
 assert(titles.some(title=>title.startsWith(hasBaseline
   ?'目标 VSync 11 对比基线 VSync 20 / 目标 VSync 12 对照基线 VSync 20'
   :'目标 VSync 11 / 目标 VSync 12')));
 assert(titles.some(title=>title.startsWith(hasBaseline?'目标 VSync 13（基线帧未记录）':'目标 VSync 13')));
 assert(html.indexOf('data-codrax-investigation-frame="target-2"')<html.indexOf('data-codrax-report-index="0"'));
 assert(html.indexOf('data-codrax-investigation-frame="target-3"')<html.indexOf('Markdown fallback &lt;example&gt;'));
 if(hasBaseline){
   assert.match(html,/<li><button [^>]*="target-1"[^>]*>查看目标 VSync 11 对比基线 VSync 20<\/button><\/li>/);
   assert.match(html,/<li><button [^>]*="target-2"[^>]*>查看目标 VSync 12 对照基线 VSync 20<\/button><\/li>/);
   assert(!html.includes('data-codrax-investigation-frame="baseline"'));
 }
 assert(!html.includes('<iframe sandbox')&&!html.includes('Markdown for shared interval'));
 assert(html.includes('Markdown fallback &lt;example&gt;')&&html.includes('分析失败（超时）'));
 assert(!html.includes('Prompt omitted from drawer'));
 for(const id of ['target-1','target-2','target-3','target-4'])
  assert.equal(html.split(`data-codrax-investigation-frame="${id}"`).length-1,1);
 drawer.clickFrameLink({'codrax-investigation-frame':'target-2'});
 assert.equal(drawer.focused.at(-1),'target-2');
 drawer.returnButton.click();
 assert.equal(drawer.restoreMessages.at(-1).observation_id,'target-2');
 assert.equal(drawer.focusedSides.at(-1),'target');
}
const referenceScope=rows[0];
const referenceRow={...referenceScope,operation_statistics:{html:'<body><p>统计</p></body>'},
 operation_evidence:{summary_html:summaryList,investigation_html:'<p>调查</p>'},
 agent_analysis:{status:'succeeded',frame_comparisons:[
  {investigation_id:'different-reference',status:'succeeded',
   target_frame:{observation_id:'target',report_frame_keys:['target','published-target'],vsync_id:11},
   matching_review:{decision:'reference_only'},baseline_frames:[
    {observation_id:'baseline-alias',report_frame_keys:['baseline-alias','published-reference'],vsync_id:22},
    {observation_id:'missing-reference',vsync_id:33}]}
 ]}};
const referenceDrawer=fixture([referenceRow],true,true,[{...referenceScope,frame_key:'published-target'}],
 [{...referenceScope,frame_key:'baseline-alias'}]);
referenceDrawer.open(0);
assert.match(referenceDrawer.answer.srcdoc,/data-codrax-investigation-frame="published-target"[^>]*>查看目标 VSync 11 对照基线 VSync 22、33/);
assert.equal([...referenceDrawer.answer.srcdoc.matchAll(/data-codrax-investigation-frame="/g)].length,1);
referenceDrawer.message({type:'codrax-focus-frame',observation_id:'published-target'});
assert.equal(referenceDrawer.focusedCards.at(-1).frame_key,'published-target');
assert.equal(referenceDrawer.focusedSides.at(-1),'target');

const missingTargetDrawer=fixture([referenceRow],true,true,[],[{...referenceScope,frame_key:'baseline-alias'}]);
missingTargetDrawer.open(0);
assert.match(missingTargetDrawer.answer.srcdoc,/对照基线 VSync 22、33（报告未保存目标帧卡/);
assert(!missingTargetDrawer.answer.srcdoc.includes('data-codrax-investigation-frame="'));

const codraxSelection={status:'reference_only',baseline:{vsync_id:44,thread_id:8,start_ns:40,end_ns:50}};
const selectedRecord={...referenceRow.agent_analysis.frame_comparisons[0],codrax_frame_selection:codraxSelection};
const selectedDrawer=fixture([{...referenceRow,agent_analysis:{status:'succeeded',frame_comparisons:[selectedRecord]}}],
 true,true,[{...referenceScope,frame_key:'published-target'}]);
selectedDrawer.open(0);
assert.match(selectedDrawer.answer.srcdoc,/data-codrax-investigation-frame="published-target"[^>]*>查看目标 VSync 11 对照基线 VSync 44/);
selectedDrawer.message({type:'codrax-focus-frame',observation_id:'published-target'});
assert.equal(selectedDrawer.focusedCards.at(-1).frame_key,'published-target');
assert.deepEqual(selectedRecord.baseline_frames.map(frame=>frame.vsync_id),[22,33]);

const savedBaseline={observation_id:'saved-baseline',source_id:'baseline-capture',vsync_id:3297,
 thread_id:64884,start_ns:100,end_ns:200};
const sameRecord={...selectedRecord,baseline_frames:[savedBaseline],
 codrax_frame_selection:{status:'reference_only',baseline:{...savedBaseline,start_ns:150}}};
const sameDrawer=fixture([{...referenceRow,agent_analysis:{status:'succeeded',frame_comparisons:[sameRecord]}}],
 true,true,[{...referenceScope,frame_key:'published-target'}]);
sameDrawer.open(0);
assert.match(sameDrawer.answer.srcdoc,/查看目标 VSync 11 对照基线 VSync 3297/);
const extraEvidence='<details class="root-statistics-section"><summary>差异统计</summary><table class="root-cause-table"><tbody><tr><td>traversal</td></tr></tbody></table></details>';
for(const closing of ['</details><!-- operation-difference-details -->','<!-- operation-evidence-details --></details>','</details>']){
 const oldAnalysis='<html><body><h2>辅助统计与快速分析</h2><details class="root-statistics-section"><summary>预分析根因统计</summary><details><summary>查看帧</summary></details>'+closing+'<p>其他统计</p></body></html>';
 const drawer=fixture([{...rows[0],operation_statistics:{html:oldAnalysis},
  operation_evidence:{summary_html:summaryList,details_html:extraEvidence}}]);
 drawer.open(0);
 assert(drawer.answer.srcdoc.includes('<body>'+displayedSummaryList+'<h2>辅助统计与快速分析</h2>'));
 assert(drawer.answer.srcdoc.includes('</summary></details></details>'+extraEvidence+'<p>其他统计</p>'));
 assert.equal(drawer.answer.srcdoc.split('traversal').length,2);
}
const countLine='<div class="operation-statistics-totals"><strong>目标 17 帧</strong> · <strong>基线 10 帧</strong> · <strong>差值 +0（排除测试用例执行差异 27 帧）</strong> · <strong>原始差值 +7</strong></div>';
const countSlot='<!-- operation-summary-totals:start --><p>丢帧比基线多 7 帧（17 比 10）。</p><!-- operation-summary-totals:end -->';
const countDrawer=fixture([{...rows[0],operation_statistics:{html:'<body><h2>辅助统计与快速分析</h2>'+countLine+'</body>'},
 operation_evidence:{summary_html:summaryList.replace('</h2>','</h2>'+countSlot)}}]);
countDrawer.open(0);
assert(countDrawer.answer.srcdoc.includes('<h2>操作小结</h2>'+countLine+'<ol>'));
assert.equal(countDrawer.answer.srcdoc.split(countLine).length,2);
assert(!countDrawer.answer.srcdoc.includes('丢帧比基线多 7 帧'));
test('统计小结保留预分析及执行范围，不展示上游错误',()=>{
 const drawer=fixture([{...rows[0],operation_statistics:{html:'<body>'+countLine+'</body>'},
  operation_evidence:{summary_html:'<section><h2>操作总结</h2><p>原始覆盖说明</p></section>',
    operation_summary:{generation_mode:'statistics_only',overview:{text:'统计小结。未核实可比丢帧净差。'},
      items:[],last_attempt:{status:'unavailable',reason:'provider error'}}}}]);
 drawer.open(0);
 assert.match(drawer.answer.srcdoc,/操作小结[^]*统计小结。未核实可比丢帧净差。[^]*原始覆盖说明/);
 assert.doesNotMatch(drawer.answer.srcdoc,/provider error/);
});
for(const revision of [undefined,{overview:{text:'模型总结'},items:[
 {text:'最能解释退化，目标 20.109 ms。',priority:'P2',preanalysis_root:{name:'布局 <高负载>'},
  sample_observations:['同帧 draw-VRI <细节>','同帧 postAndWait']},
 {text:'另一项独立发现',priority:'P2'},{text:'未评级的观测'}],
 jank_distribution_html:'<p data-operation-jank-distribution>应用行为与丢帧分布</p>'}]){
 const drawer=fixture([{...rows[0],
  operation_statistics:{html:'<body><h2>辅助统计与快速分析</h2>'+countLine+'</body>'},
  operation_evidence:{summary_html:summaryList.replace('</h2>','</h2>'+countSlot),operation_summary:revision}
 }],true,true,undefined,[],[],[1,2,6]);
 drawer.open(0);
 const html=drawer.answer.srcdoc;
 assert(html.includes('<h2>操作小结</h2>'+countLine));
 if(revision){
  assert(html.includes(countLine+'<p data-operation-overview>模型总结</p>'));
  assert.match(html,/data-operation-priority="P2"[^]*最能解释退化[^]*data-operation-priority="P2"[^]*另一项独立发现/);
  assert.match(html,/<ol style="list-style:none;padding:0"><li data-operation-priority="P2"><p><strong>P2<\/strong> <span data-operation-finding>最能解释退化，目标 20\.109 ms。<\/span>/);
  assert.match(html,/data-operation-priority="P2"[^]*<p data-operation-sample-observation>同帧 draw-VRI &lt;细节&gt;<\/p>[^]*同帧 postAndWait[^]*<\/li>/);
  assert.match(html,/<li><p><span data-operation-finding>未评级的观测<\/span>/);
  assert.doesNotMatch(html,/data-operation-priority="P[13]"/);
  assert(html.indexOf('另一项独立发现')<html.indexOf(revision.jank_distribution_html));
 }
 assert.equal(drawer.answer.srcdoc.split(countLine).length,2);
 assert(!drawer.answer.srcdoc.includes('丢帧比基线多 7 帧'));
}
const rankedSupplement=extraEvidence.replace('差异统计','逐帧对照');
const rankedDrawer=fixture([{...rows[0],operation_statistics:{html:'<html><body>'+countLine+
 '<section><details class="root-statistics-section"><summary>根因统计</summary></details>'+
 '<!-- operation-difference-details --></section><p>逐帧分析</p></body></html>'},
 operation_evidence:{summary_html:summaryList.replace('</h2>','</h2>'+countSlot),
 details_html:rankedSupplement,comparison_ledger:{findings:[]}}}]);
rankedDrawer.open(0);
const rankedHtml=rankedDrawer.answer.srcdoc;
assert(rankedHtml.includes('<h2>操作小结</h2>'+countLine+'<ol>'));
assert(rankedHtml.endsWith('</ol></section></body></html>'));
assert(!rankedHtml.includes('查看对照明细')&&!rankedHtml.includes(rankedSupplement));
assert(!rankedHtml.includes('逐帧分析'));
assert(analyzed.body.innerHTML.includes('查看分析'));
assert(!analyzed.body.innerHTML.includes('evil()')&&!analyzed.body.innerHTML.includes('&lt;title&gt;'));
assert(analyzed.body.innerHTML.includes('分析失败')&&!analyzed.body.innerHTML.includes('/srv/private'));
const generating=fixture([{...rows[0],agent_analysis:{status:'pending'}}]);
assert(generating.body.innerHTML.includes('结论生成中')&&!generating.body.innerHTML.includes('分析未生成'));
const progressing=fixture([{...rows[0],agent_analysis:{status:'succeeded',generation_in_progress:true,html:'<p>partial original</p>'}}]);
assert(progressing.body.innerHTML.includes('>查看分析</button> <span class="muted">结论生成中</span>'));
// Existing immutable stages have no generation_in_progress field. Explicit
// pending frame receipts still prove the operation is being generated.
const savedStage=fixture([{...rows[0],agent_analysis:{status:'succeeded',synthesis_status:'partial',html:'<p>saved original</p>',
 frame_comparisons:[{status:'pending',target_frame:{observation_id:'pending-frame'}},{status:'succeeded',target_frame:{observation_id:'saved-frame'}}]}}]);
assert(savedStage.body.innerHTML.includes('>查看分析</button> <span class="muted">结论生成中</span>'));
savedStage.open(0);assert.equal(savedStage.answer.srcdoc,'<p>saved original</p>');
const endedPartial=fixture([{...rows[0],agent_analysis:{status:'succeeded',synthesis_status:'partial',html:'<p>saved original</p>',
 frame_comparisons:[{status:'failed',target_frame:{observation_id:'failed-frame'}},{status:'succeeded',target_frame:{observation_id:'saved-frame'}}]}}]);
assert(endedPartial.body.innerHTML.includes('>查看分析</button> <span class="muted">部分完成</span>'));
assert(!endedPartial.body.innerHTML.includes('结论生成中'));
const unavailable=fixture([{...rows[0],agent_analysis:{status:'succeeded',synthesis_status:'unavailable',html:'<p>已保存统计</p>'}}]);
assert(unavailable.body.innerHTML.includes('>查看分析</button> <span class="muted">未形成可靠归纳</span>'));
const correspondence=fixture([{...rows[0],agent_analysis:{status:'succeeded',generation_mode:'deterministic_no_correspondence',html:'<p>基线没有对应的 Trace</p>'}}]);
assert(correspondence.body.innerHTML.includes('>查看分析</button>'));
correspondence.open(0);assert(correspondence.answer.srcdoc.includes('基线没有对应的 Trace'));
assert(!analyzed.dialog.open&&!analyzed.answer.srcdoc);
analyzed.open(0);
assert(analyzed.dialog.open&&analyzed.answer.srcdoc.includes('&lt;script&gt;evil()&lt;/script&gt;'));
assert.equal(analyzed.title.textContent,'App · Case · <img src=x>');
analyzed.close.click();assert(!analyzed.dialog.open&&!analyzed.answer.srcdoc);
const detailedRows=rows.map((row,i)=>({...row,agent_analysis:{status:'succeeded',html:`<h1>回答${i}</h1><p>${'完整回答'.repeat(600)}</p>`}}));
const detailed=fixture(detailedRows);detailed.click('next');
assert(detailed.body.innerHTML.includes('data-operation-analysis="5"'));
detailed.open(5);assert.equal(detailed.answer.srcdoc,detailedRows[5].agent_analysis.html);
assert(detailed.answer.srcdoc.length>1600&&!detailed.body.innerHTML.includes('完整回答'));

const mixed=[
 {atom_scene_operation:'tie-high',frame_count_delta:3,baseline_count:9},
 {atom_scene_operation:'negative',frame_count_delta:-2,baseline_count:0},
 {atom_scene_operation:'tie-low',frame_count_delta:3,baseline_count:1},
 {atom_scene_operation:'largest',frame_count_delta:8,baseline_count:20},
 {atom_scene_operation:'zero',frame_count_delta:0,baseline_count:2},
 {atom_scene_operation:'tie-mid',frame_count_delta:3,baseline_count:5}
];
const ordered=fixture(mixed);
const names=Array.from(ordered.body.innerHTML.matchAll(/data-replay-scope="operation"[^>]*>([^<]+)<\/button>/g),m=>m[1]);
assert.deepEqual(names,['largest','tie-low','tie-mid','tie-high','zero']);
ordered.click('next');assert(ordered.body.innerHTML.includes('negative'));
const statistics=fixture(mixed.map(row=>({...row,operation_statistics:{html:`<p>${row.atom_scene_operation}统计</p>`},
 ...(row.atom_scene_operation==='largest'?{agent_analysis:{status:'failed'}}:{})})));
assert(statistics.body.innerHTML.includes('>查看分析</button> <span class="muted">分析失败</span>'));
statistics.open(0);assert.equal(statistics.answer.srcdoc,'<p>largest统计</p>');
statistics.close.click();statistics.click('next');statistics.open(5);
assert.equal(statistics.answer.srcdoc,'<p>negative统计</p>');
assert.equal(mixed[0].atom_scene_operation,'tie-high');
const incomplete=fixture(mixed,false);
assert(incomplete.body.innerHTML.indexOf('tie-low')<incomplete.body.innerHTML.indexOf('tie-high'));
const unknown=fixture([{...rows[0],frame_count_delta:null}],false);
assert(unknown.body.innerHTML.includes('—')&&!unknown.body.innerHTML.includes('>null<'));
assert(unknown.body.innerHTML.includes('数量不可用，未触发'));
const notGenerated=fixture(rows,false);
const drawingOnly=fixture([{...rows[0],drawing_observations:['绘制记录']}]);
assert.match(drawingOnly.body.innerHTML,/查看绘制分布/);
assert.match(drawingOnly.body.innerHTML,/未生成分析/);
assert.doesNotMatch(drawingOnly.body.innerHTML,/查看分析/);
drawingOnly.open(0);
assert.match(drawingOnly.answer.srcdoc,/绘制记录/);
assert.doesNotMatch(drawingOnly.answer.srcdoc,/本报告未提供该操作的小结/);
assert(notGenerated.body.innerHTML.includes('未生成分析')&&!notGenerated.body.innerHTML.includes('>—</span>'));
notGenerated.click('next');assert(notGenerated.body.innerHTML.includes('未纳入总结范围'));
assert(!notGenerated.body.innerHTML.includes('未纳入 TOP5'));
const extended=fixture(rows.map((row,index)=>index===5?{...row,agent_analysis:{status:'succeeded',html:'<p>扩展操作总结</p>'}}:row));
extended.click('next');assert(extended.body.innerHTML.includes('查看分析'));
extended.open(5);assert(extended.answer.srcdoc.includes('扩展操作总结'));
const noIncrease=fixture([{...rows[0],frame_count_delta:0}]);
assert(noIncrease.body.innerHTML.includes('差值未增加，未触发'));
const partialAnalysis=fixture([{...rows[0],agent_analysis:{status:'succeeded',html:'<p>Observed range only</p>'}}],false);
assert(partialAnalysis.body.innerHTML.includes('查看分析'));
partialAnalysis.open(0);assert.equal(partialAnalysis.answer.srcdoc,'<p>Observed range only</p>');
console.log('delta ordering, baseline tie-break and pagination boundary passed');
const single=fixture([...rows].reverse(),true,false);
assert(single.body.innerHTML.includes('&lt;img src=x&gt;'));
assert(!single.body.innerHTML.includes('Op5')&&!single.body.innerHTML.includes('查看分析'));
assert.equal((single.body.innerHTML.match(/<td>/g)||[]).length,25);
assert(!single.body.innerHTML.includes('diff-positive'));
single.click('next');assert(single.body.innerHTML.includes('Op5'));
assert(fixture([],true,false).body.innerHTML.includes('colspan="5"'));

const singleAnalyzed=fixture([{...rows[0],agent_analysis:{status:'succeeded',html:'<p>当前操作根因</p>'}}],true,false);
assert(singleAnalyzed.body.innerHTML.includes('查看分析'));
singleAnalyzed.open(0);assert(singleAnalyzed.dialog.open&&singleAnalyzed.answer.srcdoc.includes('当前操作根因'));
singleAnalyzed.close.click();assert(!singleAnalyzed.dialog.open&&!singleAnalyzed.answer.srcdoc);
assert(single.body.innerHTML.includes('未生成分析'));
const singleSummary=fixture([{...rows[0],operation_evidence:{summary_html:summaryList}}],true,false);
singleSummary.open(0);
assert(singleSummary.answer.srcdoc.includes('<h2>操作小结</h2>'));

const linked=fixture([{...rows[0],agent_analysis:{status:'succeeded',html:'<button data-codrax-frame="selected">原文</button>',frame_comparisons:[{comparison_id:'selected',target_frame:{observation_id:'exact-target'}}]}}]);
linked.showPage('frame');
assert(linked.returnButton.hidden);
linked.open(0);
const suspendedAnswer=linked.answer.srcdoc;
assert(suspendedAnswer.includes('codrax-restore-frame-link'));
linked.message({type:'codrax-focus-frame',comparison_id:'selected'},{});
linked.message({type:'codrax-focus-frame',comparison_id:'other'});
assert(linked.dialog.open&&linked.focused.length===0);
assert.equal(linked.clickFrameLink({'codrax-frame':'selected'}).length,1);
assert(!linked.dialog.open);assert.deepEqual(linked.focused,['exact-target']);
assert(!linked.returnButton.hidden);
assert.equal(linked.answer.srcdoc,suspendedAnswer);
linked.message({type:'codrax-focus-frame',comparison_id:'selected'});
assert.equal(linked.focused.length,1);
linked.returnButton.click();
assert(linked.dialog.open&&linked.returnButton.hidden);
assert.equal(linked.answer.srcdoc,suspendedAnswer);
assert.equal(linked.restoreMessages[0].comparison_id,'selected');
linked.message({type:'codrax-focus-frame',comparison_id:'selected'});
linked.showPage('frame');
assert(linked.returnButton.hidden);
assert.equal(linked.answer.srcdoc,'');

const rootStatsRow={...rows[0],operation_statistics:{html:'<button data-codrax-observation="saved-frame">VSync 123</button>'}};
const exactCard={...rows[0],frame_key:'saved-frame',target:{vsync_id:123}};
const rootStats=fixture([rootStatsRow],true,false,[
  {...rows[1],frame_key:'saved-frame',target:{vsync_id:123}},
  {...rows[0],frame_key:'other-frame',target:{vsync_id:123}},
  exactCard,
]);
rootStats.open(0);
assert(rootStats.answer.srcdoc.includes('codrax-restore-frame-link'));
rootStats.message({type:'codrax-focus-frame',observation_id:'saved-frame'},{});
rootStats.message({type:'codrax-focus-frame',observation_id:'123'});
assert(rootStats.dialog.open&&rootStats.focused.length===0);
rootStats.clickFrameLink({'codrax-observation':'saved-frame'});
assert.deepEqual(rootStats.focusedCards,[exactCard]);
assert(!rootStats.dialog.open&&!rootStats.returnButton.hidden);
rootStats.returnButton.click();
assert(rootStats.dialog.open);
assert.equal(rootStats.restoreMessages[0].observation_id,'saved-frame');

test('root statistics open the exact unbound frame and return to the same side',()=>{
 for(const [side,operation,scene] of [['target','','Case'],['baseline',null,'Case'],['target',undefined,'']]){
  const row={...rootStatsRow,atom_scene_operation:'未提供操作',test_scene_name:scene||'未提供用例'};
  const card={...exactCard,atom_scene_operation:operation,test_scene_name:scene};
  const cards=[{...card,atom_scene_operation:'open'},{...card,test_scene_name:'other'},
    {...card,app_name:'other'},{...card,frame_key:'other'},card];
  const drawer=fixture([row],true,side==='baseline',side==='target'?cards:[{...card,side:'target'}],side==='baseline'?cards:[]);
  drawer.open(0);
  drawer.clickFrameLink({'codrax-observation':card.frame_key,'codrax-side':side});
  assert.equal(drawer.focusedCards[0],card);
  assert.deepEqual(drawer.focusedSides,[side]);
  assert(!drawer.dialog.open&&!drawer.returnButton.hidden);
  drawer.returnButton.click();
  assert(drawer.dialog.open);
  assert.equal(drawer.restoreMessages[0].side,side);
  assert.equal(drawer.restoreMessages[0].observation_id,card.frame_key);
 }
});

const baselineCard={...exactCard,side:'baseline'};
const legacyStatsRow={...rootStatsRow,operation_statistics:{html:rootStatsRow.operation_statistics.html+
 '<script>document.addEventListener("click",()=>parent.postMessage({type:"legacy-handler"},"*"));</script>'}};
const baselineStats=fixture([legacyStatsRow],true,true,[exactCard],[baselineCard]);
baselineStats.open(0);
assert.equal(baselineStats.clickFrameLink({'codrax-observation':'saved-frame','codrax-side':'baseline'}).length,1);
assert.deepEqual(baselineStats.focusedCards,[baselineCard]);
assert.deepEqual(baselineStats.focusedSides,['baseline']);
baselineStats.returnButton.click();
assert.equal(baselineStats.restoreMessages[0].side,'baseline');
assert.equal(baselineStats.restoreMessages[0].observation_id,'saved-frame');

const adjusted=fixture([{...rows[0],target_count:29,baseline_count:5,frame_count_delta:24,agent_analysis:{comparison_coverage:{comparable_frame_count_delta:0,excluded_test_execution_frames:24}}}]);
assert.match(adjusted.body.innerHTML,/<td class="diff-positive">\+24<br><span class="muted">（同次操作差值 \+0，排除测试用例执行差异 24 帧）<\/span><\/td>/);
const noShared=fixture([{...rows[0],target_count:17,baseline_count:10,frame_count_delta:7,
 operation_statistics:{comparison_coverage:{common_executions:0,raw_frame_count_delta:7,
  comparable_frame_count_delta:0,excluded_test_execution_frames:27}}}]);
assert.match(noShared.body.innerHTML,/<td class="diff-positive">\+7<br><span class="muted">（无同执行对照）<\/span><\/td>/);
assert(!noShared.body.innerHTML.includes('27 帧'));
const rawOrder=fixture([
 {...rows[0],atom_scene_operation:'raw-first',frame_count_delta:24,agent_analysis:{comparison_coverage:{comparable_frame_count_delta:0,excluded_test_execution_frames:24}}},
 {...rows[1],atom_scene_operation:'raw-second',frame_count_delta:10,agent_analysis:{comparison_coverage:{comparable_frame_count_delta:9,excluded_test_execution_frames:1}}}
]);
assert(rawOrder.body.innerHTML.indexOf('raw-first')<rawOrder.body.innerHTML.indexOf('raw-second'));
const rawNegative=fixture([{...rows[0],frame_count_delta:-4,agent_analysis:{comparison_coverage:{comparable_frame_count_delta:1,excluded_test_execution_frames:5}}}]);
assert.match(rawNegative.body.innerHTML,/>-4<br><span class="muted">（同次操作差值 \+1，排除测试用例执行差异 5 帧）<\/span><\/td>/);
assert(rawNegative.body.innerHTML.includes('var(--success-text,#15803d)'));

if(process.argv.includes('--chrome')){
  (async()=>{
    const {chromium}=require('playwright');
    const browser=await chromium.launch({headless:true,chromiumSandbox:true,channel:'chrome'});
    try{
      const page=await browser.newPage({colorScheme:'dark'});
      page.on('pageerror',error=>{throw error;});
      await page.route('https://report.test/fixture',route=>route.fulfill({contentType:'text/html',
        body:'<table><tbody id="operationComparisonRows"></tbody></table>'+
        '<div id="operationComparisonPager"></div><dialog id="operationAnalysisDialog">'+
        '<button id="operationAnalysisClose"></button><h2 id="operationAnalysisTitle"></h2>'+
        '<iframe id="operationAnalysisAnswer" sandbox="allow-scripts"></iframe></dialog>'}));
      await page.goto('https://report.test/fixture');
      const reportRow={...rows[0],operation_statistics:{html:'<body><section>'+
        '<details><summary>测试任务执行与对照覆盖</summary></details>'+
        '<p><strong>启动条件待确认 · 目标 无法判定 1 次；基线 无法判定 1 次</strong></p>'+
        '<!-- operation-difference-details --></section></body>'},
        operation_evidence:{summary_html:summaryList,comparison_ledger:{findings:[]},
          details_html:'<details class="root-statistics-section"><summary><h3>执行对照明细</h3></summary>'+
            '<table><tbody><tr><td>1.1.1.1</td><td>5 / 2</td>'+
            '<td>相差 +2.000 秒。时长按原始操作区间起止计算，包含分段录制间隙。同阶段仅在表列区间内核实。</td>'+
            '</tr></tbody></table></details>'+
            '<details><summary>操作时长核对</summary><p>时长</p></details>'+
            '<details><summary>应用与操作事件核对</summary><p>事件</p></details>'+
            '<details><summary>查看对照明细</summary><p>旧逐帧明细</p></details>'+
            '<details><summary>系统资源与运行背景</summary><p>旧资源结论</p></details>'}};
      await page.addScriptTag({content:`const REPORT_DATA={report_layout:{has_baseline:true},
        overview:{operation_comparison:{rows:[${JSON.stringify(reportRow)}]}}};
        const ov=REPORT_DATA.overview;let operationSummaryReturn=null;
        ${helpers}${showPageCode}${functionCode}initOperationComparison();`});
      await page.locator('[data-operation-analysis]').click();
      const projected=await page.evaluate(()=>{
        const html=document.getElementById('operationAnalysisAnswer').srcdoc;
        const drawer=new DOMParser().parseFromString(html,'text/html');
        return {titles:Array.from(drawer.querySelectorAll('summary'),node=>node.textContent),
          cells:Array.from(drawer.querySelectorAll('tbody td'),cell=>cell.textContent)};
      });
      assert(projected.titles.includes('执行对照明细'));
      assert.deepEqual(projected.cells,['1.1.1.1','5 / 2',
        '相差 +2.000 秒。时长按原始操作区间起止计算，包含分段录制间隙。同阶段仅在表列区间内核实。']);
      assert(!projected.titles.includes('查看对照明细'));
      console.log('ranked drawer keeps the execution comparison rows');
      const appPage=await browser.newPage();
      await appPage.route('https://report.test/app',route=>route.fulfill({contentType:'text/html',
        body:'<table><tbody id="applicationComparisonRows"></tbody><tbody id="operationComparisonRows"></tbody></table>'+
        '<div id="applicationComparisonPager"></div><div id="operationComparisonPager"></div>'+
        '<dialog id="applicationAnalysisDialog"><h2 id="applicationAnalysisTitle"></h2><button id="applicationAnalysisClose"></button>'+
        '<div id="applicationAnalysisBody"></div></dialog><dialog id="operationAnalysisDialog">'+
        '<button id="operationAnalysisClose"></button><h2 id="operationAnalysisTitle"></h2><iframe id="operationAnalysisAnswer"></iframe></dialog>'}));
      await appPage.goto('https://report.test/app');
      const ledger=(kind,ids)=>'<table data-frame-ledger="'+kind+'" data-observations="'+ids+'"><thead></thead></table>';
      const op={...rows[1],operation_id:'one',operation_statistics:{html:
        '<details><summary>测试任务执行与对照覆盖</summary>原始执行标识</details>'+
        '<details><summary>预分析根因统计</summary>'+ledger('regression','t t')+ledger('target','t')+ledger('baseline','b')+'</details>'},
        operation_evidence:{details_html:'<details><summary>执行对照明细</summary>目标绘制阶段</details>'}};
      const partial={...rows[2],operation_id:'partial',operation_statistics:{html:
        '<details><summary>执行对照明细</summary>其他应用明细</details>'}};
      const saved={...rows[3],operation_id:'saved',operation_statistics:{html:extraEvidence}};
      const card=(frame_key,vsync_id)=>({...rows[1],frame_key,target:{vsync_id},baseline:{vsync_id:42},
        baseline_match:{matched:true},display_execution_id:'1.1.1.1'});
      const data={report_layout:{has_baseline:true},frame:{items:[card('t',41)],baseline_items:[card('b',42)]},
        overview:{version_comparison:{target_frame_count:2},operation_comparison:{rows:[op,partial,saved]},
          application_comparison:{rows:[{app_name:'App',target_count:2,baseline_count:1,
            balance:{normal:1,jank:0,unmatched:0,excluded:0},operations:[
            {operation_id:'one',target_count:1,baseline_count:1,whole_operation:true},
            {operation_id:'saved',target_count:0,baseline_count:0,whole_operation:true},
            {operation_id:'partial',target_count:1,baseline_count:0,whole_operation:false}]}]}}};
      await appPage.addScriptTag({content:`const REPORT_DATA=${JSON.stringify(data)},frame=REPORT_DATA.frame,targetItems=frame.items,
        ov=REPORT_DATA.overview;let operationSummaryReturn=null;
        const framePairAttribution=()=>({status:'measured',target_duration_us:98000,baseline_duration_us:73000,duration_us:25000});
        const frameAttributionRows=()=>[{levels:['高负载','测量'],impact_us:30000}],displayedFrameRows=frameAttributionRows,hasFrameMatch=()=>true;
        ${helpers}${showPageCode}${code.slice(code.indexOf('  function frameRootStatistics('),code.indexOf('function frameInformation('))}
        ${functionCode}initOperationComparison();`});
      await appPage.locator('[data-app-analysis]').click();
      const stats=appPage.frameLocator('#applicationStatistics');
      await stats.locator('table[data-frame-ledger]').first().waitFor({state:'attached'});
      assert.deepEqual(await stats.locator('table[data-frame-ledger]').evaluateAll(nodes=>nodes.map(t=>t.dataset.frameLedger)),
        ['regression','target','baseline']);
      assert.deepEqual(await stats.locator('h4').allTextContents(),
        ['目标比基线劣化统计 · 1 帧','目标丢帧单帧根因统计 · 1 帧','基线丢帧单帧根因统计 · 1 帧']);
      const content=await stats.locator('body').textContent();
      assert.match(content,/原始执行标识[^]*执行对照明细[^]*目标绘制阶段[^]*预分析根因统计[^]*未计入目标 1 帧[^]*41 → 42/);
      assert.doesNotMatch(content,/其他应用明细|差异统计|已对账的目标丢帧|traversal|目标 → 基线 VSync|\+25\.000/);
      await appPage.close();

      await page.evaluate(()=>{
        document.getElementById('operationAnalysisDialog').close();
        const row=REPORT_DATA.overview.operation_comparison.rows[0];
        row.operation_evidence.operation_summary={
          overview:{text:'深查后的结论'},
          items:[{text:'布局耗时存在差异。',priority:'P1',causality:'帧级因果未证实'}],
          last_attempt:{phase:'revised',status:'succeeded',investigation:{with_structured_evidence:1}}
        };
        row.agent_analysis={frame_comparisons:[{
          comparison_id:'theme',status:'succeeded',target_frame:{observation_id:'theme',vsync_id:1},
          answer_html:'<!doctype html><html><head><style>'+
            ':root{color-scheme:light dark;--bg:#fff;--fg:#202124}body{background:var(--bg);color:var(--fg)}'+
            '@media (prefers-color-scheme: dark){:root{--bg:#0d1117;--fg:#e6edf3}}'+
            '</style></head><body><h1 id="heading">问题</h1><pre class="user-request">发给 Agent 的问题</pre>'+
            '<h2>运行时附件</h2><h1>回答</h1><p>Codrax 原始报告</p></body></html>'
        }]};
      });
      await page.locator('[data-operation-analysis]').click();
      const revised=await page.evaluate(()=>{
        const drawer=new DOMParser().parseFromString(
          document.getElementById('operationAnalysisAnswer').srcdoc,'text/html');
        return {
          headings:Array.from(drawer.querySelectorAll('body > section > h2'),node=>node.textContent),
          finding:drawer.querySelector('body > section li')?.textContent,
          cells:Array.from(drawer.querySelectorAll('tbody td'),cell=>cell.textContent),
          titles:Array.from(drawer.querySelectorAll('summary'),node=>node.textContent),
          text:drawer.body.textContent
        };
      });
      assert.deepEqual(revised.headings,['操作小结','辅助统计与快速分析','Codrax Agent 深入调查']);
      assert.equal(revised.finding,'P1 布局耗时存在差异。');
      assert.deepEqual(revised.cells,['1.1.1.1','5 / 2','相差 +2.000 秒。含录制间隙。']);
      assert(revised.titles.includes('执行对照明细'));
      assert(!revised.titles.includes('操作时长核对'));
      assert(!revised.titles.includes('应用与操作事件核对'));
      assert(!revised.titles.includes('查看对照明细'));
      assert(!revised.titles.includes('系统资源与运行背景'));
      assert(!revised.text.includes('旧资源结论'));
      assert(!revised.text.includes('启动条件待确认'));
      const drawer=page.frameLocator('#operationAnalysisAnswer');
      assert.equal(await drawer.locator('iframe').count(),0);
      await drawer.locator('summary').filter({hasText:'VSync 1'}).click();
      const original=drawer.frameLocator('iframe[title="codrax agent 原始调查结果"]');
      await original.getByRole('heading',{name:'回答',exact:true}).waitFor();
      assert.deepEqual(await original.locator('body').evaluate(body=>[
        body.textContent,getComputedStyle(body).backgroundColor,getComputedStyle(body).color
      ]),['运行时附件回答Codrax 原始报告','rgb(255, 255, 255)','rgb(32, 33, 36)']);
    }finally{await browser.close();}
  })().catch(error=>{console.error(error);process.exitCode=1;});
}

test('operation notes keep distinct examples and avoid repeating the headline',()=>{
 const operation_summary={presentation:'evidence_details',overview:{text:'锁等待增多。'},
   finding_ir:{bindings:{J:{fact:{source:'native_frame_difference'}},L:{fact:{category:'function_load',
     target:{affected:'2 帧'},baseline:{affected:'1 帧'},pair_summary:{pairs:2}}}}},
   jank_review:{text:'净增 1 帧。',support_indices:[],examples:{0:'目标 VSync 11 对基线 12，该项增加 3.000 ms。',
     1:'目标 VSync 11 对基线 12，该项增加 4.000 ms。'}},
   items:[{priority:'P1',refs:['J'],title:'Java 锁竞争，目标 1 帧等待贡献较基线增加 3.000 ms',
      text:'代表帧 VSync 11 对基线 12，等待贡献为 4.000000 ms 对 1.000000 ms，增加 3.000 ms。无法确认持锁线程。'},
     {priority:'P2',refs:['L'],title:'绘制帧均负载增加 2.000 ms，目标涉及 2 帧、基线 1 帧',
      text:'目标 VSync 11 对基线 123，负载增加。同类问题目标涉及 2 帧，基线涉及 1 帧。\n实测 2 帧，帧均负载目标 8.000 ms，基线 6.000 ms。'}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.equal(html.match(/3\.000 ms/g).length,1);
 assert.match(html,/代表帧 VSync 11 对基线 12（基线未丢帧）[^]*无法确认持锁线程/);
 assert.match(html,/该项增加 4\.000 ms。[^]*对基线 123，[^]*查看量测依据[^]*实测 2 帧/);
 assert.doesNotMatch(html,/同类问题目标涉及/);
});

test('one operation conclusion precedes the folded counts, model wording and threshold evidence',()=>{
 const operation_summary={presentation:'evidence_details',finding_ir:{},overview:{text:'I/O 文件尚未定位。'},
   reading_summary:'本次操作多丢 7 帧。',resource_conclusion:'客体主线程运行时间增加。',jank_review:{text:'净增 7 帧。',support_indices:[]},pattern_overview:['高负载帧均 +76.819 ms。'],
   show_operation_overview:true,items:[{priority:'P1',title:'主线程等待',text:'等待变长。',refs:[]}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.match(html,/<p data-operation-overview>本次操作多丢 7 帧。客体主线程运行时间增加。<\/p><details [^>]+data-operation-statistics>[^]*净增 7 帧。[^]*高负载帧均 \+76.819 ms。[^]*I\/O 文件尚未定位。<\/p>/);
 assert.equal(html.match(/I\/O 文件尚未定位/g).length,1);
});

test('baseline statistics keep the selected side and split identical wait labels by ledger category',()=>{
 const ledger=(kind,id)=>'<table data-frame-ledger="'+kind+'" data-observations="'+id+'"><thead></thead></table>';
 const row={...rows[1],operation_statistics:{html:'<body>'+ledger('target','t')+ledger('baseline','b')+'</body>'},
   operation_evidence:{summary_html:summaryList,operation_summary:{overview:{text:'操作结论。'},items:[]}}};
 const card=(id,vsync_id)=>({...rows[1],frame_key:id,target:{vsync_id,frame_attribution:{duration_us:10000,
   totals_us:{load:8000},breakdown_us:{load:{main:8000}},functions:[{role:'main',name:'draw',load_us:8000}]}}});
 const target=card('t',99),baseline=card('b',99);
 const drawer=fixture([row],true,true,[target],[baseline]);
 drawer.open(0);
 assert.match(drawer.answer.srcdoc,/data-frame-ledger="baseline"[^]*data-codrax-side="baseline" data-codrax-observation="b"/);
 drawer.clickFrameLink({'codrax-side':'baseline','codrax-observation':'b'});
 assert.equal(drawer.focusedCards.at(-1),baseline);
 assert.equal(drawer.focusedSides.at(-1),'baseline');
 const ctx={esc:String,frameAttributionRows:()=>['sleep','io','lock','d'].map(attribution_group=>({
   levels:['同步等待','相同线程'],attribution_group,impact_us:1000}))};
 vm.runInNewContext(code.slice(code.indexOf('  function frameRootStatistics('),code.indexOf('function frameInformation(')),ctx);
 const table=ctx.frameRootStatistics(['t'],new Map([['t',target]]),false);
 for(const wait of ['sleep','I/O','锁','D 状态'])assert(table.includes('同步等待（'+wait+'）'));
 assert.equal(table.match(/data-codrax-observation="t"/g).length,4);
});

test('net jank keeps primary comparisons visible and folds minor findings together',()=>{
 const operation_summary={presentation:'evidence_details',finding_ir:{},overview:{text:'绘制变慢。'},
   jank_review:{text:'净增 2 帧。',support_indices:[0],examples:{1:'目标 VSync 123 对基线 456，该项增加 8 ms。'}},
   items:[{priority:'P3',title:'次要等待',text:'短时等待。',refs:[]},
          {priority:'P1',title:'绘制负载增加',text:'主线程变慢。',refs:[]}]};
 const report=fixture([{...rows[0],operation_statistics:{html:'<body></body>'},
   operation_evidence:{summary_html:summaryList,operation_summary}}],true,true,[],[],[],[1,2,6]);
 report.open(0);
 const html=report.answer.srcdoc;
 assert.equal(html.match(/<li data-operation-priority=/g).length,1);
 assert.match(html,/data-jank-review>净增 2 帧。[^]*绘制负载增加[^]*基线未丢帧[^]*123 对基线 456[^]*<details class="op-support" data-other-findings>[^]*次要等待/);
});
