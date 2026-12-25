// Execute the actual report helpers against HTML produced by the native case pipeline.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(process.argv[2],'utf8');
const data=JSON.parse(html.match(/const REPORT_DATA = (.*?);<\/script>/s)[1]);
const source=fs.readFileSync(process.env.CODRAX_REPORT_JS||path.join(__dirname,'../static/report.js'),'utf8');
const context={REPORT_DATA:data};
vm.createContext(context);
// Run the report's own shared-ledger restoration before inspecting either side.
vm.runInContext(source.slice(source.indexOf('for(const cards of [REPORT_DATA.frame'),source.indexOf('const SHOW_FRAME_KEY_EVIDENCE')),context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/frame_trace_evidence.js'),'utf8'),context);
vm.runInContext(source.slice(source.indexOf('const SHOW_FRAME_KEY_EVIDENCE'),source.indexOf('  const setOptions =')),context);
for(const name of ['groupLockEvents','savedIoObjects','compactCauseEvidence','mergedConclusionDetails',
  'sourceCodeGuidance','workerEvidence','analysisResultList','targetFrameAnalysis','pairedFrameAnalysis',
  'getFrameFirstConclusion','frameIdentityLabel','getFrameSearchText','frameCauseUnresolved']){
  const code=source.match(new RegExp('  function '+name+'\\([^]*?\\n  \\}'));
  assert(code,`missing report helper ${name}`);vm.runInContext(code[0],context);
}
const title='未知CPU执行耗时(函数覆盖不足)';
const frame=data.frame.items.find(f=>f.target?.frame_local_observation?.root_cause===title);
assert(frame,'generated HTML lacks the native category');
if(process.argv.includes('--diagnostic')){
  const baseline=frame.baseline?.frame_local_observation?.root_cause===title;
  const checks={target_rendered:context.targetFrameAnalysis(frame.target,'目标帧根因',[]).includes(title),
    first_conclusion:context.getFrameFirstConclusion(frame)===title,
    searchable:context.getFrameSearchText(frame).includes(title.toLowerCase()),
    classified_order:!context.frameCauseUnresolved(frame),
    baseline_rendered:!baseline||context.pairedFrameAnalysis(frame).split('aria-label="基线帧分析"')[1].includes(title)};
  console.log(JSON.stringify(checks));process.exit(Object.values(checks).every(Boolean)?0:1);
}
assert(context.targetFrameAnalysis(frame.target,'目标帧根因',[]).includes(title));
const attribution=frame.baseline_match?.matched&&frame.difference_investigation?.attribution;
const activeTitle='高负载·'+title;
assert.equal(context.getFrameFirstConclusion(frame),activeTitle);
assert(context.getFrameSearchText(frame).includes(activeTitle.toLowerCase()),'visible category must be searchable');
assert.equal(context.frameCauseUnresolved(frame),Boolean(attribution&&!attribution.matched_rank));
assert(data.overview.root_cause_distribution.some(row=>row.root_cause===activeTitle&&row.affected_frames>0));
if(frame.baseline?.frame_local_observation?.root_cause===title){
  const baseline=context.pairedFrameAnalysis(frame).split('aria-label="基线帧分析"')[1];
  assert(baseline.includes(title),'paired baseline must render its native frame-local category');
  assert(!baseline.includes('原因待确认'));
}
const unresolved={target:{analysis_results:[{root_cause:'原因待确认'}]}};
assert.equal(context.frameCauseUnresolved(unresolved),true);
const difference={...frame,baseline_match:{matched:true},conclusion_mode:'difference',difference_investigation:{},
  difference_results:[{root_cause:'CPU调度延迟',status:'supported',causal_claim:true}]};
// A comparison has its own panel. The single-frame filter always uses this side's head.
assert.equal(context.getFrameFirstConclusion(difference),activeTitle);
assert.equal(context.frameCauseUnresolved(difference),false);
console.log('Actual saved HTML: category rendering, baseline, search, ordering and difference priority passed');
