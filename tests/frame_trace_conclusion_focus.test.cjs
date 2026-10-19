const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const api=globalThis.PerfSageFrameTraceEvidence;
const state=(tid,id,name,a,b)=>({thread_key:tid,kind:'state',thread_name:tid,events:[{id,name,start_ms:a,end_ms:b}]});
const w={duration_ms:100,main_thread_key:'1',tracks:[state('1','wait','Sleep',0,50),
  {thread_key:'2',thread_name:'Supporting worker',kind:'state',events:[
    {id:'run',name:'Running',start_ms:0,end_ms:30},{id:'ready',name:'Runnable',start_ms:30,end_ms:50},
    {id:'sleep',name:'Sleep',start_ms:50,end_ms:100}]},
  state('99','noise','Sleep',0,100),{thread_key:'99',kind:'slice',events:[{id:'noise-fn',name:'unrelated',start_ms:0,end_ms:20}]}],
  relations:[{id:'supported-wake',kind:'wakeup',source_thread:'2',target_thread:'1',source_ms:50,target_ms:50,source_event_id:'ready',target_event_id:'wait'},
    {id:'noise-wake',kind:'wakeup',source_thread:'99',target_thread:'1',source_ms:20,target_ms:20},
    {id:'noise-lock',kind:'lock_owner',source_thread:'99',target_thread:'1',source_ms:50,target_ms:50}],
  evidence_events:[{id:'wait',label:'saved conclusion'},{id:'ready',label:'saved contribution'}],evidence_relations:['supported-wake']};
const before=JSON.stringify(w),view=api.conclusionFocus(w);
assert.deepEqual(view.tracks.map(t=>t.thread_key),['1','2']);
assert.deepEqual(view.tracks[1].events.map(e=>e.name),['Running','Runnable','Sleep']);
assert.deepEqual(view.relations.map(r=>r.id),['supported-wake']);
assert.equal(view.focus_omitted_tracks,2);assert.equal(view.focus_omitted_relations,2);
assert.equal(JSON.stringify(w),before);
const none=api.conclusionFocus({...w,evidence_events:[],evidence_relations:[]});
assert.deepEqual(none.tracks.map(t=>t.thread_key),['1']);assert.equal(none.relations.length,0);
const legacy=api.conclusionFocus({duration_ms:1,tracks:[],relations:[]});assert(legacy.focus_unavailable);
const phase=api.conclusionFocus({...w,evidence_events:[],evidence_relations:[],phase_cause_regions:[
  {label:'saved startup cause',thread_name:'Supporting worker',evidence_events:[{id:'ready'}]}]});
assert.deepEqual(phase.tracks.map(t=>t.thread_key),['1','2']);
assert(!phase.tracks.some(t=>t.thread_key==='99'));
console.log('Conclusion-focused tracks, actual wakes, four-state context and immutable saved facts: passed');
