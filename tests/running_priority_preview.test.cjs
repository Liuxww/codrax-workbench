const assert=require('node:assert/strict');
const listeners={};
globalThis.document={addEventListener:(name,listener)=>{listeners[name]=listener;}};
require('../static/frame_trace_evidence.js');
const render=(event)=>globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:{
  duration_ms:10,axis_origin_ms:1000,tracks:[{thread_key:'100',kind:'state',events:[
    {id:'run',name:'Running',start_ms:2,end_ms:8,...event}]}]}}});
function detail(html){
  const group=html.match(/<g data-frame-trace-event="run"[^>]*data-frame-trace-detail="([^"]*)"[^>]*>/);
  assert(group);assert(html.includes('<title>'+group[1]+'</title>'));
  return group[1];
}
assert(detail(render({priority_segments:[{start_ms:0,end_ms:10,priority:0}]})).includes('调度优先级：0'));
const changed=detail(render({priority_segments:[{start_ms:0,end_ms:5,priority:120},
  {start_ms:5,end_ms:10,priority:110}]}));
assert(changed.includes('1002.00 ～ 1005.00 ms：120；1005.00 ～ 1008.00 ms：110'));
const panel={textContent:''};
const node={dataset:{frameTraceDetail:changed},closest:()=>({querySelector:()=>panel})};
listeners.click({type:'click',target:{closest:selector=>selector==='[data-frame-trace-detail]'?node:null}});
assert.equal(panel.textContent,changed);
assert(detail(render({})).includes('调度优先级：未记录'));
assert(detail(render({priority_segments:[{start_ms:2,end_ms:4,priority:null},
  {start_ms:4,end_ms:8,priority:100}]})).includes('1002.00 ～ 1004.00 ms：未记录'));
assert(!detail(render({name:'Runnable'})).includes('调度优先级'));
console.log('Running hover/click priority details passed');
