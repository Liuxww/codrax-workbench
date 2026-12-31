const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
require('../static/frame_trace_evidence.js');
const ctx={frame:{},cpuStageContext:()=>'',workerEvidence:()=>'',esc,causeTitle:globalThis.PerfSageFrameTraceEvidence.causeTitle,
  executionByFrame:new Map(),mergedConclusionDetails:()=>'',sourceCodeGuidance:()=>'',
  compactCauseEvidence:()=>'',versionPanel:()=>'',unmatchedPanel:()=>'<aside>unmatched</aside>',
  frameDisplayName:()=> 'frame',frameComparisonButton:()=>'',frlist:null};
vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),ctx);
vm.runInContext(source.slice(source.indexOf('  function analysisResultList('),source.indexOf('  const issueFramesByKey')),ctx);
vm.runInContext(source.slice(source.indexOf('  function targetFrameAnalysis('),source.indexOf('  function renderFrames(')),ctx);
// Single-frame statistics follow the exact frame card threshold and combine same-frame causes.
{
  const card=(vsync_id,loads)=>({target:{vsync_id,frame_attribution:{duration_us:10000,
    totals_us:{load:10000},breakdown_us:{load:{main:10000}},functions:loads.map(load_us=>({
      name:'draw',display_title:'绘制高负载',role:'main',load_us}))}}});
  const cards=new Map([['a',card(11,[3000,1000])],['b',card(12,[500])],['c',card(13,[499])]]);
  const table=ctx.frameRootStatistics(['a','b','c'],cards,false);
  assert.match(table,/2 帧/);
  assert.match(table,/66\.7%<\/td><td>4\.500<\/td><td><strong>2\.250/);
  assert.equal((table.match(/data-codrax-observation="a"/g)||[]).length,1);
  assert.match(table,/原因待确认.*data-codrax-observation="c".*33\.3%.*—.*—/);
  assert.doesNotMatch(table,/0\.499 ms/);
  const mixed=ctx.targetFrameAnalysis(cards.get('c').target,'单帧根因',[]);
  assert.equal((mixed.match(/class="analysis-result-root"/g)||[]).length,1);
  assert.match(mixed,/原因待确认[\s\S]*9\.501 ms.*低于.*0\.499 ms/);
  const cut=card(14,[2100,2000,1900,1800,1700]).target;
  Object.assign(cut.frame_attribution,{totals_us:{load:9500,trace_truncated:500},breakdown_us:{load:{main:9500},trace_truncated:{before:500}},
    trace_truncation:{root_cause_id:'trace_truncated',root_cause:'Trace 截断',evidence:'帧头缺失 0.500 ms。'}});
  const truncated=ctx.targetFrameAnalysis(cut,'单帧根因',[]);
  assert.match(truncated,/Trace 截断[\s\S]*证据不完整/);
  assert.doesNotMatch(truncated,/原因待确认/);
}
// A change that ranks sixth on one card counts only on the other card where it is visible.
{
  const card=(vsync_id,deltas)=>({
    baseline_match:{matched:true},baseline:{vsync_id:vsync_id+100},
    target:{vsync_id,frame_attribution_difference:{
      status:'measured',duration_us:21000,totals_us:{load:21000},breakdown_us:{load:{main:21000}},
      function_changes:deltas.map((delta_us,i)=>({name:'fn'+i,role:'main',display_title:'fn'+i+'高负载',
        target_us:delta_us+500,baseline_us:500,delta_us}))
    }}});
  const cards=new Map([['first',card(21,[6000,5000,4000,3000,2000,1000])],
    ['next',card(22,[1000,2000,3000,4000,5000,6000])]]);
  const table=ctx.frameRootStatistics(['first','next'],cards,true);
  const row=table.split('<tr>').find(r=>r.includes('fn5负载增加'));
  assert.match(row,/1 帧/);
  assert.match(row,/22 → 122/);
  assert(!row.includes('21 → 121'));
  assert.match(row,/6\.500<\/td><td>0\.500<\/td><td><strong>\+6\.000/);
  assert.equal((table.match(/data-codrax-observation=/g)||[]).length,10);
  assert(!table.includes('合计'));
}
assert(!source.includes('function ohFrameDependencies('),'retired OH-only context must not return');
const item={baseline_match:{matched:true},conclusion_mode:'target',difference_results:[],
  difference_investigation:{status:'not_investigated'},
  target:{analysis_results:[{root_cause:'target cause',evidence:'target evidence'}]},
  baseline:{analysis_results:[{root_cause:'baseline cause',evidence:'<baseline evidence>'}]}};
const before=JSON.stringify(item),html=ctx.frameCard(item,0);
const signed={status:'measured',duration_us:6000,totals_us:{load:3000,io:2000,lock:1000},
  breakdown_us:{load:{main:3000},io:{},lock:{}},
  function_changes:[{name:'measure',role:'main',display_title:'测量高负载',target_us:4000,baseline_us:1000,delta_us:3000}],
  lock_changes:[{lock_group:['art_runtime_lock','Test'],role:'main',title:'Test锁竞争',target_us:1000,baseline_us:0,delta_us:1000}]};
const changeItem={baseline_match:{reference_only:true},target:{frame_attribution_difference:signed}};
const changed=ctx.displayedFrameRows(changeItem);
assert.equal(changed[0].root_cause,'高负载·测量负载增加');
assert.match(changed[1].root_cause,/IO阻塞时间增加/);
assert.equal(changed[2].root_cause,'同步等待·新增Test锁竞争');
assert.equal(ctx.displayedFrameRows(changeItem,true)[0].root_cause,'高负载·测量');
// State totals remain in the ledger, even when no mechanism can be ranked.
for(const [group,part] of [['running','common_parent'],['sleep','common_parent'],['d','common_parent'],
  ['d','unresolved'],['supply','ready'],['supply','ready_unknown']]){
  const frame={baseline_match:{matched:true},target:{frame_attribution_difference:{
    status:'measured',totals_us:{[group]:6000},breakdown_us:{[group]:{[part]:6000}}}}};
  assert.equal(ctx.displayedFrameRows(frame,true)[0].impact_us,6000);
  assert.equal(ctx.displayedFrameRows(frame).length,0,group+'/'+part);
}
// A new worker may cost more than the net change.
const worker={part:'blocker_priority_inversion',role:'main',waiter:'UI',thread_name:'Worker',
  target_us:4000,baseline_us:0,impact_us:4000};
const waits={...signed,totals_us:{sleep:2500,lock:1000},breakdown_us:{sleep:{common_parent:2500},lock:{}},
  wait_rows:{sleep:[worker]},wait_increases:{sleep:[{title:'UI被Worker阻塞，优先级反转新增 4.000 ms',text:'基线 0.000 ms'}]},
  blocking_evidence:[{group:'lock',role:'main',lock_group:['art_runtime_lock','Test'],
    title:'主线程等待Test锁，关联线程 Worker 高负载',text:'同锁点。目标侧最大贡献关联线程 Worker。'}]};
const pairedWait={baseline_match:{matched:true},target:{frame_attribution_difference:waits}};
const parents=ctx.displayedFrameRows(pairedWait);
assert.equal(parents.length,2);
assert.equal(parents[0].impact_us,4000);
assert.match(parents[0].root_cause,/新增UI被Worker阻塞，优先级反转/);
assert.match(parents[1].waitDetails[0].title,/Worker 高负载/);
assert.equal(ctx.displayedFrameRows(pairedWait,true).reduce((sum,r)=>sum+r.impact_us,0),3500);
waits.blocking_evidence=[];
assert.equal(ctx.displayedFrameRows(pairedWait).length,1,'unexplained lock stays out of TOP');
waits.totals_us.sleep=waits.breakdown_us.sleep.common_parent=-500;
const masked=ctx.displayedFrameRows(pairedWait);
assert.equal(masked.length,1);
assert.match(masked[0].root_cause,/新增UI被Worker阻塞，优先级反转/);
assert.equal(masked[0].impact_us,4000);
const rs={baseline_match:{matched:true},target:{
  frame_attribution_difference:{status:'measured',totals_us:{load:89},breakdown_us:{load:{render:89}}},
  frame_attribution:{breakdown_us:{load:{main:633,render:89}},functions:[{role:'main',load_us:633}]}},
  baseline:{frame_attribution:{breakdown_us:{load:{main:1586}},functions:[{role:'main',load_us:1586}]}}};
const remainder=ctx.displayedFrameRows(rs)[0].comparison_tables[0].rows[0];
assert.deepEqual([remainder.target,remainder.baseline,remainder.delta],[0.089,0,0.089]);
const unpaired={frame_attribution:{duration_us:2000,totals_us:{io:2000},breakdown_us:{io:{}}},
  frame_attribution_difference:{status:'new_frame',duration_us:2000}};
assert.match(ctx.displayedFrameRows({target:unpaired})[0].root_cause,/新增/);
const unmatchedCard={baseline_match:{matched:false},target:unpaired};
const unmatchedBefore=JSON.stringify(unmatchedCard);
const unmatchedHtml=ctx.frameCard(unmatchedCard,0);
const [singlePanel,newPanel]=unmatchedHtml.split('差异分析');
assert.match(singlePanel,/目标帧根因/);
assert(singlePanel.includes(ctx.frameAttributionRows(unpaired)[0].root_cause));
assert.doesNotMatch(singlePanel,/新增|基线帧根因/);
assert.match(newPanel,/新增问题（未匹配基线帧） · \+2\.000 ms/);
assert(newPanel.includes(ctx.displayedFrameRows(unmatchedCard)[0].root_cause));
assert.equal(JSON.stringify(unmatchedCard),unmatchedBefore);
const noSample={scope:'anchors',status:'unknown',observation:'主线程 measure 调用累计墙钟耗时缺少可核实的独立回调样本。'};
const noScope={status:'unknown',reason:'no_unique_execution_scope'};
const noContrast=ctx.frameCard({...unmatchedCard,independent_samples:[noSample,noScope]},0);
assert.doesNotMatch(noContrast,/独立对照|独立回调样本|无法比较|data-independent-sample/);
assert.equal(noContrast,unmatchedHtml);
const fallbackOnly=ctx.frameCard({...item,difference_investigation:null,independent_samples:[noSample]},0);
assert.match(fallbackOnly,/基线仅供参考/);
assert.doesNotMatch(fallbackOnly,/独立对照|已匹配|差异分析/);
const mixedContrast=ctx.frameCard({...unmatchedCard,independent_samples:[noSample,
  {scope:'operation',status:'observed',observation:'未超过基线样本峰值。'},
  {scope:'operation',status:'not_seen',observation:'未观察到同组调用。'}]},0);
assert.match(mixedContrast,/同操作独立对照[\s\S]*未超过基线样本峰值[\s\S]*未观察到同组调用/);
assert.doesNotMatch(mixedContrast,/独立回调样本|锚点间独立对照/);
assert.match(mixedContrast,/新增问题[^<]* · \+2\.000 ms/);
// Previewing a candidate doesn't turn the unmatched accounting into a measured comparison.
ctx.preview={...unmatchedCard,preanalysis_candidates:[{source_id:'b',thread_id:1,frame_id:9,start_ns:10,end_ns:20}]};
ctx.frame.candidate_details={'b:1:9:10:20':{baseline:item.baseline}};
vm.runInContext('candidateSelections.set(preview,1)',ctx);
const previewHtml=ctx.frameCard(ctx.preview,0);
assert.match(previewHtml,/目标帧根因[\s\S]*基线帧根因[\s\S]*baseline cause[\s\S]*差异分析 · 新增问题（未匹配基线帧）/);
assert.equal(previewHtml.split('差异分析').length,2);
// A scheduler state can be visible on the single frame without qualifying as a regression.
const stateOnly={frame_information:{...unpaired,frame_attribution:{
  duration_us:2000,totals_us:{supply:2000},breakdown_us:{supply:{ready:2000}}}}};
const stateCard={...unmatchedCard,target:stateOnly};
const [stateSingle,stateDelta]=ctx.frameCard(stateCard,0).split('差异分析');
assert(stateSingle.includes(ctx.frameAttributionRows(stateOnly)[0].root_cause));
assert.match(stateDelta,/暂无可展示的劣化根因/);
assert.doesNotMatch(stateDelta,/单帧根因|analysis-result-root/);
assert.doesNotMatch(ctx.frameCard({...unmatchedCard,baseline_match:{not_applicable:true}},0),/差异分析/);
assert.doesNotMatch(ctx.frameCard(unmatchedCard,0,0,'baseline'),/差异分析/);
const eventName='H:Et:123,1000000,1000010,RefreshProduct,1,[page.cpp(Update:20)]';
const eventTitle='RefreshProduct事件回调处理（提交自 page.cpp::Update）';
const eventFn={role:'main',name:eventName,raw_name:eventName,load_us:2000,calls:1,
  display_title:eventTitle+'高负载',trace_points_us:{'Et:123,1000000,1000010,RefreshProduct,1,':2000}};
const costs={duration_us:2000,totals_us:{load:2000},breakdown_us:{load:{main:2000}}};
const eventFrame={frame_attribution:{...costs,functions:[eventFn]}};
assert.equal(ctx.frameAttributionRows(eventFrame)[0].root_cause,'高负载·'+eventTitle);
assert.equal(ctx.frameAttributionRows(eventFrame)[0].traceBinding.fn.raw_name,eventName);
eventFrame.frame_attribution_difference={...costs,status:'measured',function_changes:[{
  ...eventFn,target_us:2000,baseline_us:500,delta_us:1500,target_trace_points_us:eventFn.trace_points_us,
  baseline_trace_points_us:{'Et:345,2000000,2000010,RefreshProduct,1,':500}}]};
assert.equal(ctx.displayedFrameRows({target:eventFrame,baseline_match:{matched:true}})[0].root_cause,
  '高负载·'+eventTitle+'负载增加');
for(const label of ['GLES2 123','GLES2 456','GLES2 0xabc']){
  const fn={...eventFn,name:label,raw_name:label,display_title:label+'高负载',trace_points_us:{[label]:2000}};
  assert.equal(ctx.frameAttributionRows({frame_attribution:{...costs,functions:[fn]}})[0].root_cause,'高负载·GLES2');
}
assert.equal(ctx.displayedFrameRows({target:unpaired})[0].comparison_tables[0].rows[0].baseline,0);
assert.doesNotMatch(ctx.frameAttributionRows(unpaired)[0].root_cause,/新增|增加/);
const insufficient={status:'执行证据不足，仅对比已对齐阶段',detail:'执行详情'};
assert.equal(ctx.frameCard({...item,execution_check:insufficient},0),html);
const observation={status:'执行观测差异',detail:'执行 2 · 帧间隔有差异'};
assert.equal(ctx.frameCard({...item,execution_check:observation},0),html,'帧卡不显示执行观测差异提示');
const startup={status:'启动类型不同，仅对比已对齐阶段',detail:'冷启动与热启动'};
const startupHtml=ctx.frameCard({...item,execution_check:startup},0);
assert(startupHtml.includes(startup.status)&&startupHtml.includes(startup.detail));
const build=ctx.frameCard({...item,target:{analysis_results:[{
  root_cause_id:'harmony_custom_build',root_cause:'构建 ToolBoxPanelViewV3 组件高负载',
  evidence:'BuildItem 影响时长 7.65 ms'}]}},0);
assert(build.includes('>构建 ToolBoxPanelViewV3 组件高负载</div>'));
assert(build.includes('BuildItem 影响时长 7.65 ms'));
const sleep={root_cause:'被 PartnerBystande 阻塞，优先级反转',root_cause_id:'sleep_dependency',evidence:'影响 103.45 ms'};
const measured={...item,target:{analysis_results:[...item.target.analysis_results,sleep]}};
const original=JSON.stringify(measured);
const measuredHtml=ctx.frameCard(measured,0);
assert.equal(measuredHtml.match(/PartnerBystande/g).length,2); // title attribute and text
assert(!measuredHtml.includes('主要耗时'));
assert.equal(JSON.stringify(measured),original);
const pending={root_cause:'Sleep 耗时，原因待确认',state_supplement:true,evidence:'主线程 Sleep 558.00 ms'};
const onlyPending=ctx.targetFrameAnalysis({analysis_results:[pending,
  {root_cause:'Runnable 耗时，原因待确认',state_supplement:true,evidence:'主线程 Runnable 20.00 ms'}]},'单帧根因',[]);
assert.equal(onlyPending.match(/class="analysis-result-root"/g).length,1);
assert.match(onlyPending,/>原因待确认<\/div>[\s\S]*Sleep 558.00 ms[\s\S]*Runnable 20.00 ms/);
const onlyLoad=ctx.targetFrameAnalysis({analysis_results:[...item.target.analysis_results,pending]},'目标帧根因',[]);
assert.equal(onlyLoad.match(/class="analysis-result-group"/g).length,1);
assert.equal(onlyLoad.match(/class="analysis-result-item"/g).length,1);
assert(!onlyLoad.includes('原因待确认'));
assert(onlyLoad.includes('主线程 Sleep 558.00 ms')&&!onlyLoad.includes('主要耗时'));
const tagged=ctx.frameCard({
  ...item,
  target:{...item.target,special_frame_tags:[
    {id:'accessibility_wakeup',evidence:'binder_reply_70ms'},{id:'jit_compile',evidence:'process_overlap'}
  ]},
  baseline:{...item.baseline,special_frame_tags:[{id:'gc_activity',evidence:'gc_wait',duration_ns:1250000}]}
},0);
const header=tagged.slice(0,tagged.indexOf('class="frame-body"'));
assert(header.includes('无障碍唤醒') && header.includes('Binder reply 结束到帧开始'));
assert(header.includes('JIT 编译</span>') && header.includes('基线 · GC 活动 · 1.25 ms'));
assert(!tagged.slice(header.length).includes('status-mechanism'));
assert(html.includes('frame-analysis-columns'));
assert(html.indexOf('aria-label="目标帧分析"')<html.indexOf('aria-label="基线帧分析"'));
for(const text of ['target cause','target evidence','baseline cause','&lt;baseline evidence&gt;'])assert(html.includes(text));
assert.equal(JSON.stringify(item),before);
const baselineJank=ctx.frameCard({...item,difference_investigation:{status:'baseline_jank_not_compared'}},0);
for(const text of ['target cause','baseline cause'])assert(baselineJank.includes(text));
assert(!baselineJank.includes('以下分别展示两帧自身的分析结论'));
assert(!baselineJank.includes('差异分析'));
const diagnosed=ctx.frameCard({...item,oh_frame_diagnosis:{stages:[{
  title:'<OH stage>',exclusive_states_ns:{running:1000000}}]}},0);
for(const text of ['target cause','baseline cause'])assert(diagnosed.includes(text));
assert(!diagnosed.includes('OH stage'),'unadmitted legacy stage context must not become evidence');
const chained=ctx.frameCard({...item,oh_frame_diagnosis:{dependency_chains:{status:'partial',
  transaction_chains:[{application:{process_id:42},identity:{index:'<transaction>'},
    status:'unknown',missing_evidence:['<capture>']} ]}}},0);
for(const text of ['target cause','baseline cause'])assert(chained.includes(text));
assert(!chained.includes('transaction')&&!chained.includes('capture'),'legacy unverified dependencies must not be projected');
const unavailable=ctx.frameCard({...item,baseline:{}},0);
assert(unavailable.includes('未提供该基线帧的分析结论'));
assert(!unavailable.includes('baseline cause'));
const differenceCard={...item,baseline:{...item.baseline,frame_status:'normal'},
  target:{...item.target,frame_duration_ms:100},conclusion_mode:'difference',
  difference_results:[{root_cause:'负载·difference cause',impact_duration_ns:20000000}]};
const difference=ctx.frameCard(differenceCard,0);
assert(difference.includes('difference cause')&&difference.includes('基线帧根因'));
assert(difference.includes('baseline cause')&&difference.includes('&lt;baseline evidence&gt;'));
const oldDifference=ctx.frameCard({...differenceCard,baseline:{frame_status:'normal'}},0);
assert(oldDifference.includes('difference cause')&&oldDifference.includes('未提供该基线帧的分析结论'));
const scope=(id,duration,running)=>({vsync_id:id,frame_duration_ms:duration,
  frame_analysis:{start_ns:0,end_ns:Math.round(duration*1e6)},scheduler_accounting:'main_thread_time',
  scheduler_states:[{name:'running',duration_ms:running}]});
const timing=(start,end,finish)=>({start_ns:0,callback_start_ns:start,callback_end_ns:end,end_ns:finish});
const longFrame={...differenceCard,
  difference_investigation:{status:'explained',state_deltas_ns:{running:236747000}},
  target:{...item.target,...scope(4206,256.14,243.856),frame_timing:timing(243984000,249162000,256140000)},
  baseline:{...item.baseline,...scope(4308,7.859,6.893),frame_timing:timing(6106000,7859000,7859000)}};
const comparison=ctx.frameCard(longFrame,0);
for(const text of ['目标帧根因','基线帧根因',
  '回调前 +237.878 ms','回调内 +3.425 ms','回调后 +6.978 ms',
  '主线程 Running +236.963 ms'])assert(comparison.includes(text),text);
assert(!comparison.includes('不能相加作为整帧差额'));
assert(comparison.indexOf('baseline cause')<comparison.indexOf('差异分析'));
assert(!comparison.includes('分析窗口 +248.281 ms'));
assert(comparison.indexOf('差异分析')<comparison.indexOf('difference cause'));
assert(!comparison.includes('236.747'));
const attribution={schema:'frame-delta-attribution/2',wall_delta_ns:248281000,target_ns:256140000,baseline_ns:7859000,
  primary:{phase:'before_callback',kind:'unknown_cpu_execution',state:'running',delta_ns:228570000,
    phase_delta_ns:237878000,target_ns:234250000,baseline_ns:5680000,unmarked_delta_ns:227705000},
  phases:[{phase:'before_callback',delta_ns:237878000},{phase:'callback',delta_ns:3425000},{phase:'after_callback',delta_ns:6978000}],
  main_state_deltas_ns:{running:236963000,sleep:-2000000,io:13318000}};
const deltaCard=ctx.frameCard({...longFrame,difference_investigation:{status:'unexplained',attribution}},0);
const deltaPanel=deltaCard.slice(deltaCard.indexOf('差异分析'));
assert(!deltaPanel.includes('analysis-result-root">回调前主线程 Running 耗时增加'));
assert(deltaPanel.includes('差异原因待确认'));
assert(!deltaPanel.includes('NaN'));
for(const token of ['回调前主线程 Running +228.570 ms','无具体函数点位覆盖的 Running +227.705 ms','回调前 +237.878 ms',
   '整窗主线程 Running +236.963 ms','Sleep -2.000 ms'])assert(deltaCard.includes(token),token);
for(const token of ['局部差异与证据','局部机制','difference cause'])assert(!deltaCard.includes(token),token);
const dominant=ctx.frameCard({...longFrame,difference_results:[{rank:1,root_cause:'高负载·布局高负载',impact_duration_ns:200000000,
  target_contribution_ns:201000000,baseline_contribution_ns:1000000,contribution_delta_ns:200000000}],
  difference_investigation:{status:'partial',attribution:{...attribution,matched_rank:1,
    primary:{...attribution.primary,kind:'state_increase',unmarked_delta_ns:0}}}},0);
assert(dominant.includes('class="analysis-result-root">高负载·布局负载增加</div>'));
assert(dominant.includes('同阶段实测贡献从 1.000 ms 增至 201.000 ms'));
assert(!dominant.includes('局部差异与证据')&&dominant.includes('只能解释部分变化'));
const incomplete=ctx.frameCard({...item,difference_investigation:{status:'incomplete',attribution:{
  ...attribution,primary:{kind:'scheduler_gap',phase:'before_callback',phase_delta_ns:237878000},
  phases:[{...attribution.phases[0],state_deltas_ns:{running:37878000}},...attribution.phases.slice(1)],
  target_unknown_ns:200000000,baseline_unknown_ns:0}}},0);
assert(incomplete.includes('该阶段主线程已记录的变化　Running +37.878 ms'));
assert(incomplete.includes('调度记录缺失')&&!incomplete.includes('无具体函数点位覆盖'));
assert(!ctx.frameCard({...longFrame,baseline:{...longFrame.baseline,frame_timing:null}},0).includes('回调前'));
assert(ctx.frameCard({...longFrame,baseline_match:{reference_only:true}},0).includes('差异分析'));
const observations=ctx.frameCard({...item,difference_results:[{root_cause:'observed duration delta',causal_claim:false}]},0);
assert(observations.includes('frame-analysis-columns')&&observations.includes('baseline cause'));
assert(!observations.includes('observed duration delta'));
const reference=ctx.frameCard({...item,
  baseline_match:{matched:false,reference_only:true,score:.9},
  baseline:{...item.baseline,correspondence_use:'reference_only'},
  difference_investigation:{status:'reference_only'}},0);
assert(!reference.includes('同操作参考'));
assert(reference.includes('target cause')&&reference.includes('baseline cause'));
assert(!reference.includes('基线仅供参考'));
// Legacy cards must not reintroduce the retired section or change other output.
for(const card of [item,{...item,conclusion_mode:'difference',difference_results:[{root_cause:'difference cause'}]}]){
  assert.equal(ctx.frameCard({...card,comparison_measurements:[{root_cause:'retired delta',evidence:'retired evidence'}]},0),ctx.frameCard(card,0));
}
for(const match of [{matched:false},{not_applicable:true}]){
  const single=ctx.frameCard({...item,baseline_match:match},0);
  assert(single.includes('target cause'));
  assert(!single.includes('frame-analysis-columns')&&!single.includes('baseline cause'));
}
const css=fs.readFileSync('static/report.css','utf8');
assert(/\.frame-analysis-columns\{[^}]*grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/.test(css));
assert(/@media\(max-width:900px\)\{\.frame-analysis-columns\{grid-template-columns:1fr\}/.test(css));
console.log('Paired fallback conclusions: equal columns, independent evidence, unavailable, difference and unmatched cases passed');
