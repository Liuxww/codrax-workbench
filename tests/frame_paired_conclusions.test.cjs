const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const ctx={cpuStageContext:()=>'',workerEvidence:()=>'',esc,causeTitle:v=>v,mergedConclusionDetails:()=>'',sourceCodeGuidance:()=>'',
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
assert(oldDifference.includes('difference cause')&&!oldDifference.includes('基线帧根因'));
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
