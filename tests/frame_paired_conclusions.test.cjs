const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
require('../static/frame_trace_evidence.js');
const ctx={cpuStageContext:()=>'',workerEvidence:()=>'',esc,causeTitle:globalThis.PerfSageFrameTraceEvidence.causeTitle,
  executionByFrame:new Map(),mergedConclusionDetails:()=>'',sourceCodeGuidance:()=>'',
  compactCauseEvidence:()=>'',versionPanel:()=>'',unmatchedPanel:()=>'<aside>unmatched</aside>',
  frameDisplayName:()=> 'frame',frameComparisonButton:()=>'',frlist:null};
vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('  function analysisResultList('),source.indexOf('  const issueFramesByKey')),ctx);
assert(!source.includes('function ohFrameDependencies('),'retired OH-only context must not return');
vm.runInContext(source.slice(source.indexOf('  function targetFrameAnalysis('),source.indexOf('  function renderFrames(')),ctx);
const item={baseline_match:{matched:true},conclusion_mode:'target',difference_results:[],
  difference_investigation:{status:'not_investigated'},
  target:{analysis_results:[{root_cause:'target cause',evidence:'target evidence'}]},
  baseline:{analysis_results:[{root_cause:'baseline cause',evidence:'<baseline evidence>'}]}};
const before=JSON.stringify(item),html=ctx.frameCard(item,0);
const insufficient={status:'执行证据不足，仅对比已对齐阶段',detail:'执行详情'};
assert.equal(ctx.frameCard({...item,execution_check:insufficient},0),html);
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
const onlyLoad=ctx.targetFrameAnalysis({analysis_results:[...item.target.analysis_results,pending]},'目标帧根因',[]);
assert.equal(onlyLoad.match(/class="analysis-result-group"/g).length,1);
assert.equal(onlyLoad.match(/class="analysis-result-item"/g).length,2);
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
  conclusion_mode:'difference',difference_results:[{root_cause:'difference cause'}]};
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
for(const text of ['目标帧根因','基线帧根因','目标 256.140 ms','基线 7.859 ms',
  '分析窗口 +248.281 ms','回调前 +237.878 ms','回调内 +3.425 ms','回调后 +6.978 ms',
  '主线程 Running +236.963 ms','不能相加作为整帧差额'])assert(comparison.includes(text),text);
assert(comparison.indexOf('baseline cause')<comparison.indexOf('差异分析'));
assert(comparison.indexOf('分析窗口 +248.281 ms')<comparison.indexOf('difference cause'));
assert(!comparison.includes('236.747'));
const attribution={schema:'frame-delta-attribution/2',wall_delta_ns:248281000,target_ns:256140000,baseline_ns:7859000,
  primary:{phase:'before_callback',kind:'unknown_cpu_execution',state:'running',delta_ns:228570000,
    phase_delta_ns:237878000,target_ns:234250000,baseline_ns:5680000,unmarked_delta_ns:227705000},
  phases:[{phase:'before_callback',delta_ns:237878000},{phase:'callback',delta_ns:3425000},{phase:'after_callback',delta_ns:6978000}],
  main_state_deltas_ns:{running:236963000,sleep:-2000000,io:13318000}};
const deltaCard=ctx.frameCard({...longFrame,difference_investigation:{status:'unexplained',attribution}},0);
const deltaPanel=deltaCard.slice(deltaCard.indexOf('差异分析'));
assert.match(deltaPanel,/analysis-result-list">\s*<article class="analysis-result-item">\s*<div class="analysis-result-index">1<\/div>\s*<div class="analysis-result-body"><div class="analysis-result-root">回调前主线程 Running 耗时增加<\/div>/);
assert(!deltaPanel.includes('NaN'));
for(const token of ['回调前主线程 Running +228.570 ms','无具体函数点位覆盖的 Running +227.705 ms','回调前 +237.878 ms',
   '整窗主线程 Running +236.963 ms','Sleep -2.000 ms'])assert(deltaCard.includes(token),token);
for(const token of ['局部差异与证据','局部机制','difference cause'])assert(!deltaCard.includes(token),token);
const dominant=ctx.frameCard({...longFrame,difference_results:[{rank:1,root_cause:'布局高负载',
  target_contribution_ns:201000000,baseline_contribution_ns:1000000,contribution_delta_ns:200000000}],
  difference_investigation:{status:'partial',attribution:{...attribution,matched_rank:1,
    primary:{...attribution.primary,kind:'state_increase',unmarked_delta_ns:0}}}},0);
assert(dominant.includes('class="analysis-result-root">布局高负载</div>'));
assert(dominant.includes('同阶段实测贡献从 1.000 ms 增至 201.000 ms'));
assert(!dominant.includes('局部差异与证据')&&dominant.includes('只能解释部分变化'));
const incomplete=ctx.frameCard({...item,difference_investigation:{status:'incomplete',attribution:{
  ...attribution,primary:{kind:'scheduler_gap',phase:'before_callback',phase_delta_ns:237878000},
  phases:[{...attribution.phases[0],state_deltas_ns:{running:37878000}},...attribution.phases.slice(1)],
  target_unknown_ns:200000000,baseline_unknown_ns:0}}},0);
assert(incomplete.includes('该阶段主线程已记录的变化　Running +37.878 ms'));
assert(incomplete.includes('调度记录缺失')&&!incomplete.includes('无具体函数点位覆盖'));
assert(!ctx.frameCard({...longFrame,baseline:{...longFrame.baseline,frame_timing:null}},0).includes('回调前'));
assert(!ctx.frameCard({...longFrame,baseline_match:{reference_only:true}},0).includes('差异分析'));
const observations=ctx.frameCard({...item,difference_results:[{root_cause:'observed duration delta',causal_claim:false}]},0);
assert(observations.includes('frame-analysis-columns')&&observations.includes('baseline cause'));
assert(!observations.includes('observed duration delta'));
const reference=ctx.frameCard({...item,
  baseline_match:{matched:false,reference_only:true,score:.9},
  baseline:{...item.baseline,correspondence_use:'reference_only'},
  difference_investigation:{status:'reference_only'}},0);
assert(!reference.includes('同操作参考'));
assert(reference.includes('target cause')&&reference.includes('baseline cause'));
assert(reference.includes('基线仅供参考'));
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
