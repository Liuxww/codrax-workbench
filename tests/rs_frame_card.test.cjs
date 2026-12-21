const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={
  cpuStageContext:()=>'',esc:v=>String(v??'').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  frameDisplayName:i=>i.target.frame_display_name,
  frameMechanismBadges:()=>'',frameComparisonButton:()=>'',codraxBaseline:()=>null,
  baselineOptions:()=>[],candidateIndex:()=>0,
  versionPanel:(side,target,label)=>`<div>${label} ${target.frame_duration_ms} ms</div>`,
  targetFrameAnalysis:target=>(target.analysis_results||[]).map(r=>r.root_cause).join(' '),
  ohFrameDiagnosis:()=>'',
  pairedFrameAnalysis:()=>'<p>双侧根因</p>',
  frameDifferenceAnalysis:()=>'',
  PerfSageFrameTraceEvidence:{render:()=>''}
};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(source.slice(source.indexOf('  function frameCard('),source.indexOf('  async function renderFrameThumbnail(')),context);
for(const matched of [false,true]){
  const item={app_name:'app<1>',target:{frame_display_name:'41',frame_duration_ms:40,
    analysis_results:[{root_cause:'应用帧根因'}]},baseline:{frame_duration_ms:35},
    baseline_match:{not_applicable:!matched,matched}};
  const before=JSON.stringify(item),html=context.frameCard(item,0);
  assert(html.includes('app&lt;1&gt;')&&html.includes('40 ms'));
  assert(html.includes(matched?'双侧根因':'应用帧根因'));
  assert.equal(html.includes('基线版本'),matched);
  assert(!html.includes('rs-frame-stage')&&!html.includes('RenderService'));
  assert.equal(JSON.stringify(item),before);
}
console.log('Application frame cards preserve single/version rendering after RS card retirement');
