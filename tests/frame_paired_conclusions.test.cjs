const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const ctx={reportFrameRoots:()=>null,esc,causeTitle:v=>v,mergedConclusionDetails:()=>'',sourceCodeGuidance:()=>'',
  compactCauseEvidence:()=>'',versionPanel:()=>'',unmatchedPanel:()=>'<aside>unmatched</aside>',
  frameDisplayName:()=> 'frame',crossFrameInsightList:()=>''};
vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('  function analysisResultList('),source.indexOf('  function researchInspirationMarkup(')),ctx);
vm.runInContext(source.slice(source.indexOf('  function ohFrameDependencies('),source.indexOf('  function frameKeyEvidence(')),ctx);
vm.runInContext(source.slice(source.indexOf('  function targetFrameAnalysis('),source.indexOf('  function renderFrames(')),ctx);
const item={baseline_match:{matched:true},conclusion_mode:'target',difference_results:[],
  difference_investigation:{status:'not_investigated'},
  target:{analysis_results:[{root_cause:'target cause',evidence:'target evidence'}]},
  baseline:{analysis_results:[{root_cause:'baseline cause',evidence:'<baseline evidence>'}]}};
const before=JSON.stringify(item),html=ctx.frameCard(item,0);
assert(html.includes('frame-analysis-columns'));
assert(html.indexOf('aria-label="目标帧分析"')<html.indexOf('aria-label="基线帧分析"'));
for(const text of ['target cause','target evidence','baseline cause','&lt;baseline evidence&gt;'])assert(html.includes(text));
assert.equal(JSON.stringify(item),before);
const diagnosed=ctx.frameCard({...item,oh_frame_diagnosis:{stages:[{
  title:'<OH stage>',exclusive_states_ns:{running:1000000}}]}},0);
for(const text of ['target cause','baseline cause','&lt;OH stage&gt;'])assert(diagnosed.includes(text));
const chained=ctx.frameCard({...item,oh_frame_diagnosis:{dependency_chains:{status:'partial',
  transaction_chains:[{application:{process_id:42},identity:{index:'<transaction>'},
    status:'unknown',missing_evidence:['<capture>']} ]}}},0);
for(const text of ['target cause','baseline cause','&lt;transaction&gt;','&lt;capture&gt;'])assert(chained.includes(text));
const unavailable=ctx.frameCard({...item,baseline:{}},0);
assert(unavailable.includes('未提供该基线帧的分析结论'));
assert(!unavailable.includes('baseline cause'));
const difference=ctx.frameCard({...item,conclusion_mode:'difference',difference_results:[{root_cause:'difference cause'}]},0);
assert(difference.includes('difference cause'));
assert(!difference.includes('frame-analysis-columns')&&!difference.includes('baseline cause'));
const observations=ctx.frameCard({...item,difference_results:[{root_cause:'observed duration delta',causal_claim:false}]},0);
assert(observations.includes('frame-analysis-columns')&&observations.includes('baseline cause'));
assert(!observations.includes('observed duration delta'));
for(const match of [{matched:false},{not_applicable:true}]){
  const single=ctx.frameCard({...item,baseline_match:match},0);
  assert(single.includes('target cause'));
  assert(!single.includes('frame-analysis-columns')&&!single.includes('baseline cause'));
}
const css=fs.readFileSync('static/report.css','utf8');
ctx.REPORT_DATA={root_cause_evidence:{cases:[{id:'root',title:'统一下游根因',mechanism:'function_load'}],frame_roots:{paired:['root']}}};
vm.runInContext(source.slice(source.indexOf('  function reportFrameRoots('),source.indexOf('  function targetFrameAnalysis(')),ctx);
const unified=ctx.frameCard({...item,frame_key:'paired',conclusion_mode:'difference',difference_results:[{root_cause:'difference cause'}]},0);
assert(unified.includes('difference cause'));
for(const text of ['frame-analysis-columns','统一下游根因','target cause','baseline cause','查看原始帧结论与调查证据'])assert(!unified.includes(text));
const paired=ctx.frameCard({...item,frame_key:'paired'},0);
for(const text of ['frame-analysis-columns','target cause','target evidence','baseline cause'])assert(paired.includes(text));
assert(!paired.includes('统一下游根因')&&!paired.includes('查看原始帧结论与调查证据'));
assert(/\.frame-analysis-columns\{[^}]*grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/.test(css));
assert(/@media\(max-width:900px\)\{\.frame-analysis-columns\{grid-template-columns:1fr\}/.test(css));
console.log('Paired fallback conclusions: equal columns, independent evidence, unavailable, difference and unmatched cases passed');
