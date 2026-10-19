const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={esc:v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  analysisResultList:(rows,title)=>'<div>'+title+': '+rows.map(r=>context.esc(r.root_cause)).join(', ')+'</div>'};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function applicationFrameEvidence('),source.indexOf('  function frameCard(')),context);
const frames=[{frame_identity:42,thread_id:100,start_ns:0,end_ns:30000000,recorded:true,
  analysis_results:[{root_cause:'Shader 编译'},{root_cause:'<script>unsafe</script>'}]},
  {frame_identity:43,thread_id:100,start_ns:40000000,end_ns:70000000,recorded:false,analysis_results:[]}];
const before=JSON.stringify(frames),markup=context.applicationFrameEvidence(frames);
assert.equal(context.applicationFrameEvidence([]),'');
assert(markup.includes('应用帧 42 · TID 100 · 30.00 ms'));
assert(markup.includes('应用帧 43 · TID 100 · 30.00 ms'));
assert(markup.includes('Shader 编译')&&markup.includes('不能视为已检查'));
assert(markup.includes('&lt;script&gt;')&&!markup.includes('<script>'));
assert(markup.includes('不跨帧相加'));
assert.equal(JSON.stringify(frames),before);
assert(source.includes('applicationFrameEvidence(i.target?.application_frame_evidence||[])'));
Object.assign(context,{traceOpenButton:()=>'',schedulerMetrics:()=>'',frameIdentityLabel:()=>42,
  displayNumber:v=>String(v),kv:(label,value)=>`<span>${label}: ${value}</span>`});
vm.runInContext(source.slice(source.indexOf('function versionPanel('),source.indexOf('  function unmatchedPanel(')),context);
const pipeline=context.versionPanel('target',{duration_label:'主线程帧时长',frame_duration_ms:4,
  pipeline_selection:{duration_ns:35000000}},'目标',false);
assert(pipeline.includes('主线程帧时长: 4 ms')&&pipeline.includes('同帧有效时长: 35 ms'));
assert(!context.versionPanel('target',{frame_duration_ms:4},'目标',false).includes('同帧有效时长'));
console.log('Saved application-frame evidence identity, scope, missing facts and escaping: passed');
