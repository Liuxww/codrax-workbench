const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const tracks=['MainThread','RenderThread','CompThread_0','PresentFence_0','Worker'].map((name,i)=>({
  thread_key:String(i+1),thread_name:name,kind:'slice',events:[{
    id:String(i+1),name:i===0?'doFrame 46':name,start_ms:10,end_ms:20,depth:0}]}));
const view={source_kind:'fence_window_cohort',start_ns:0,end_ns:100000000,duration_ms:100,
  main_thread_key:'1',thread_order:['1','2','3','4','5'],tracks,
  relations:[{kind:'wakeup',source_thread:'5',target_thread:'1',source_ms:15,target_ms:15}],
  evidence_events:[{id:'1',rank:1,label:'计算负载'}],selection_events:[{id:'1',label:'命中应用帧'},{id:'4',label:'命中PresentFence'}]};
const before=JSON.stringify(view);
const html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{title:'Trace缩略图',target:view}});
assert.equal((html.match(/data-frame-trace-selection=/g)||[]).length,0);
assert(!html.includes('stroke="#087f8c"'));
assert(html.includes('流水线上下文（非根因）不画框'));
assert(html.includes('data-frame-trace-cause-badge="1"'));
assert(html.includes('stroke="#c92539"'));
assert(html.includes('编号彩色实线框：根因证据。'));
const names=['MainThread(tid:1)','RenderThread(tid:2)','CompThread_0(tid:3)','PresentFence_0(tid:4)','Worker(tid:5)'];
for(let i=1;i<names.length;i++)assert(html.indexOf('>'+names[i-1]+'</tspan>')<html.indexOf('>'+names[i]+'</tspan>'));
assert.equal(JSON.stringify(view),before);
console.log('Harmony window chart selection and ordering passed');
