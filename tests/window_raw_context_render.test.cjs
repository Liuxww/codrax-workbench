const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const chart={context_kind:'requested_window_raw_facts',source_kind:'fence_window_cohort',source_id:'A',
  duration_ms:10,main_thread_key:'1',evidence_events:[],selection_events:[],
  tracks:[{thread_key:'1',thread_id:1,thread_name:'app',kind:'slice',events:[
    {id:'function:1:7',name:'doFrame',start_ms:0,end_ms:8,depth:0,parent_event_id:null},
    {id:'function:1:8',name:'nested',start_ms:1,end_ms:7,depth:1,parent_event_id:'function:1:7'}]},
    {thread_key:'2',thread_id:2,thread_name:'RT',kind:'state',events:[{id:'state:2:8',name:'Sleep',start_ms:0,end_ms:6,depth:0}]},
    {thread_key:'3',thread_id:3,thread_name:'observed waker',kind:'state',events:[{id:'state:3:9',name:'Running',start_ms:0,end_ms:8,depth:0}]}],
  relations:[{id:'wake',evidence_id:'sched_wakeup:3:2:6',source_id:'A',kind:'wakeup',source_thread:'3',target_thread:'2',
    source_ms:6,target_ms:6,source_event_id:'state:3:9',target_event_id:'state:2:8',
    source_anchor_status:'observed',target_anchor_status:'observed',source_lines:[12]}]};
const before=JSON.stringify(chart);
const html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:chart}});
assert.equal((html.match(/data-frame-trace-event=/g)||[]).length,4);
assert.equal((html.match(/marker-end=/g)||[]).length,1);
assert(html.includes('sched_wakeup:3:2:6'));
assert(!html.includes('explanation-function:')&&!html.includes('content:'));
assert.equal(JSON.stringify(chart),before);
const missing={...chart,relations:[{...chart.relations[0],source_anchor_status:'unavailable',source_event_id:null}]};
const missingHtml=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:missing}});
assert.equal((missingHtml.match(/marker-end=/g)||[]).length,0);
assert(missingHtml.includes('缺少可定位的事件端点'));
console.log('raw recorded context keeps nested calls and a wake independent of conclusion markers: passed');
