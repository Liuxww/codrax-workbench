const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const calls=[];
const context={
  esc:v=>String(v??'').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  frameDisplayName:i=>i.target.frame_display_name,
  versionPanel:(side,target,label)=>{calls.push({side,target,label});return `<div>${label} ${target.frame_duration_ms} ms</div>`;},
  targetFrameAnalysis:target=>target.analysis_results.map(r=>r.root_cause).join(' '),
  ohFrameDiagnosis:d=>d?.domain||'',
  PerfSageFrameTraceEvidence:{render:stage=>stage.trace_evidence?'Trace证据':''}
};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function frameCard('),source.indexOf('  function renderFrames(')),context);
const item={frame_domain:'rs',frame_key:'rs-99',source_id:'source<1>',version_label:'基线版本',
  target:{frame_display_name:'RS 帧 99'},baseline_match:{not_applicable:true},
  rs_stages:[{stage_label:'RS 主线程',target:{frame_duration_ms:54,analysis_results:[{root_cause:'主线程原因'}]},oh_frame_diagnosis:{domain:'rs'}},
    {stage_label:'RS 渲染',target:{frame_duration_ms:33,analysis_results:[{root_cause:'渲染原因'}]},trace_evidence:{target:{}}}]};
const before=JSON.stringify(item),html=context.frameCard(item,0);
assert.equal((html.match(/class="frame-card"/g)||[]).length,1);
for(const text of ['RS 帧 99','RS 主线程','RS 渲染','主线程原因','渲染原因','54 ms','33 ms','Trace证据','source&lt;1&gt;'])assert(html.includes(text),text);
assert(!html.includes('未匹配基线')&&!html.includes('未知应用')&&!html.includes('目标版本'));
assert.equal(calls.length,2);assert(calls.every(call=>call.label==='基线版本'));
assert.equal(JSON.stringify(item),before);
assert(source.includes('...(REPORT_DATA.oh_rs_analysis?.cards||[])'));
console.log('One independent RS frame card preserves both stage projections and version side');
require('../static/frame_trace_evidence.js');
const window={start_ms:0,end_ms:10,main_thread_key:'301',main_thread_label:'RS 渲染线程',
  tracks:[{thread_key:'301',thread_name:'UniRender',kind:'state',
    events:[{name:'Running',start_ms:0,end_ms:10,depth:0}]}],relations:[]};
const trace=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:window}});
assert(trace.includes('RS 渲染线程')&&!trace.includes('应用主线程'));
