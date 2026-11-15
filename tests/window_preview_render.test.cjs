const assert=require('node:assert/strict');
const fs=require('node:fs');
require('../static/frame_trace_evidence.js');
const frame=process.argv[2]?JSON.parse(fs.readFileSync(process.argv[2],'utf8')):{trace_evidence:{target:{
  source_kind:'fence_window_cohort',start_ns:13762937471000,duration_ms:60,
  analysis_range:{start_ns:13762937471000,end_ns:13762983005000},main_thread_key:'17267',
  tracks:[{thread_key:'19050',thread_name:'Reade2-V17',kind:'slice',events:[{
    id:'producer',name:'submitBuffer',start_ms:20,end_ms:21,depth:0}]}],relations:[],
  milestones:[{time_ms:0,label:'实际分析帧范围起点 13762937.471 ms'},
              {time_ms:45.534,label:'实际分析帧范围终点 13762983.005 ms'}]}}};
const before=JSON.stringify(frame);
const html=globalThis.PerfSageFrameTraceEvidence.render(frame);
assert(html.includes('data-frame-trace-analysis-range="true"'));
assert(!html.includes('实际分析帧范围起点'),'retired milestone labels must not obscure the Fence axis');
assert(html.includes('Reade2-V17'));
assert(!html.includes('未丢帧'));
assert.equal(JSON.stringify(frame),before);
console.log('Native window boundaries and independent producer use the unchanged renderer: passed');
