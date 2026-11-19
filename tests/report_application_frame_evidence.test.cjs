const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={esc:v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  analysisResultList:(rows,title)=>'<div>'+title+': '+rows.map(r=>context.esc(r.root_cause)).join(', ')+'</div>'};
vm.createContext(context);
assert(!source.includes('function applicationFrameEvidence('));
assert(!source.includes('application_frame_evidence'));
assert(!source.includes('按时间定位的应用帧分析'));
Object.assign(context,{traceOpenButton:()=>'',schedulerMetrics:()=>'',frameIdentityLabel:()=>42,
  displayNumber:v=>String(v),kv:(label,value)=>`<span>${label}: ${value}</span>`});
vm.runInContext(source.slice(source.indexOf('function frameInformation('),source.indexOf('  function unmatchedPanel(')),context);
const pipeline=context.versionPanel('target',{duration_label:'主线程帧时长',frame_duration_ms:4,
  pipeline_selection:{duration_ns:35000000}},'目标',false);
assert(pipeline.includes('主线程帧时长: 4 ms')&&pipeline.includes('同帧有效时长: 35 ms'));
assert(!context.versionPanel('target',{frame_duration_ms:4},'目标',false).includes('同帧有效时长'));
console.log('Unified conclusion presentation and separate pipeline duration: passed');
