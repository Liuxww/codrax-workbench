const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const render=window=>globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:window}});
// Exercise the actual SVG renderer, including all saved annotation sources.
const chart={source_id:'trace-A',duration_ms:12,start_ns:1000000000,main_thread_key:'1',
  focus:{start_ms:2,end_ms:10},analysis_range:{start_ns:1002000000,end_ns:1010000000},
  milestones:[{time_ms:2,label:'start boundary'},{time_ms:10,label:'end boundary'}],
  tracks:[
    {source_id:'trace-A',thread_key:'1',thread_name:'main',kind:'state',events:[
      {id:'sleep',name:'Sleep',start_ms:0,end_ms:8}]},
    {source_id:'trace-A',thread_key:'1',thread_name:'main',kind:'slice',events:[
      {id:'parent',name:'doFrame',start_ms:0,end_ms:11,depth:0,parent_event_id:null},
      {id:'child',name:'measure',start_ms:1,end_ms:9,depth:1,parent_event_id:'parent'}]},
    {source_id:'trace-A',thread_key:'2',thread_name:'worker',kind:'state',events:[
      {id:'running',name:'Running',start_ms:0,end_ms:9}]}],
  evidence_events:[{id:'child',label:'function load',rank:1,source_id:'trace-A',thread_id:'1'}],
  evidence_relations:['wake','flow'],selection_relations:['flow'],
  evidence_causes:[{rank:1,title:'function load'},
    {rank:2,title:'unlocated annotation',unlocated:true,ranges:[{source_id:'trace-A',thread_id:'1',start_ms:2,end_ms:7}]},
    {rank:3,title:'range observation',range_only:true,ranges:[{source_id:'trace-A',thread_id:'1',start_ms:2,end_ms:7}]}],
  phase_cause_regions:[{label:'legacy phase annotation',start_ms:2,end_ms:7,evidence_events:[{id:'child'}]}],
  relations:[{id:'wake',kind:'wakeup',source_id:'trace-A',source_thread:'2',target_thread:'1',
    source_event_id:'running',target_event_id:'sleep',source_anchor_status:'observed',target_anchor_status:'observed',
    source_ms:8,target_ms:8,source_lines:[19]},
    {id:'flow',kind:'flow',source_id:'trace-A',source_thread:'1',target_thread:'2',
      source_event_id:'child',target_event_id:'running',source_ms:4,target_ms:4}]};
for(const mode of [
  {source_kind:'fence_window_cohort',context_kind:'requested_window_raw_facts'},
  {source_kind:'fence_window_cohort',context_kind:'requested_window_raw_facts',evidence_kind:'wakeup_chain'},
  {source_kind:'fence_window_cohort'},
  {source_kind:'fence_chain_facts'},
  {source_kind:'vnext_frame_facts',context_kind:'requested_window_raw_facts'}]){
  const window={...chart,...mode},before=JSON.stringify(window),html=render(window);
  assert(!html.includes('stroke-dasharray'),JSON.stringify(mode));
  assert(!html.includes('stroke="#7a8797"'));
  assert(!html.includes('stroke="#bd7a22"'));
  assert(!html.includes('data-frame-trace-unlocated-cause-rank'));
  assert(!html.includes('data-startup-phase-cause'));
  assert(html.includes('data-frame-trace-analysis-range="true"'));
  assert(html.includes('fill="#fff1d6" opacity=".6"'));
  assert(html.includes('x="333.3333333333333" y="28"'));
  assert.equal((html.match(/data-frame-trace-event=/g)||[]).length,4);
  assert(html.includes('data-frame-trace-depth="1"'));
  assert(html.includes('data-frame-trace-cause-rank="1"'));
  assert(html.includes('marker-end='));
  assert(html.includes('19'));
  if(!mode.context_kind)assert.equal((html.match(/marker-end=/g)||[]).length,2);
  else assert.equal((html.match(/marker-end=/g)||[]).length,1);
  assert.equal(JSON.stringify(window),before);
}
// Normal frame and startup retain relation styles and numbered event evidence;
// phase context does not add a second outline around the same event.
for(const source_kind of ['vnext_frame_facts','startup_trace_facts']){
  const window={...chart,source_kind},before=JSON.stringify(window),html=render(window);
  assert(html.includes('stroke="#7a8797" stroke-dasharray="5 4"'));
  assert(html.includes('stroke-dasharray="5 3"'));
  assert(!html.includes('data-startup-phase-cause'));
  assert(html.includes('data-frame-trace-cause-rank="1"'));
  assert(!html.includes('data-frame-trace-unlocated-cause-rank'));
  assert(!html.includes('stroke-dasharray="3 2"'));
  assert(!html.includes('data-frame-trace-range-cause="2"'));
  assert(html.includes('data-frame-trace-cause-scope-range="3"'));
  assert.equal(JSON.stringify(window),before);
}
console.log('Fence raw/legacy no-dash SVG and ordinary/startup regressions passed');
