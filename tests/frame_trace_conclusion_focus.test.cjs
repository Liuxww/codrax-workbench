const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const api=globalThis.PerfSageFrameTraceEvidence;
const state=(tid,id,name,a,b)=>({thread_key:tid,kind:'state',thread_name:tid,events:[{id,name,start_ms:a,end_ms:b}]});
const w={duration_ms:100,source_id:'saved-startup-source',source_kind:'vnext_frame_facts',preview_profile:'startup_support_evidence/1',main_thread_key:'1',tracks:[state('1','wait','Sleep',0,50),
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
// Fence renders the saved bounded raw tracks first; this must not globally
// disable the explicit startup support-evidence profile.
const ordinary={...w,preview_profile:undefined};
assert.equal(api.conclusionFocus(ordinary),ordinary);
const fence={...ordinary,context_kind:'requested_window_raw_facts',source_kind:'fence_window_cohort'};
const fenceBefore=JSON.stringify(fence);
assert.deepEqual(api.conclusionFocus(fence).tracks.map(t=>t.thread_key),['1','2','99','99']);
assert.deepEqual(api.conclusionFocus(fence).relations.map(r=>r.id),['supported-wake','noise-wake','noise-lock']);
assert.equal(JSON.stringify(fence),fenceBefore);
const startupProfile=api.conclusionFocus({...fence,preview_profile:'startup_support_evidence/1'});
assert.deepEqual(startupProfile.tracks.map(t=>t.thread_key),['1','2']);
assert.deepEqual(startupProfile.relations.map(r=>r.id),['supported-wake']);
const none=api.conclusionFocus({...w,evidence_events:[],evidence_relations:[]});
assert.deepEqual(none.tracks.map(t=>t.thread_key),['1']);assert.equal(none.relations.length,0);
const legacy=api.conclusionFocus({duration_ms:1,preview_profile:'startup_support_evidence/1',tracks:[],relations:[]});assert(legacy.focus_unavailable);
const phase=api.conclusionFocus({...w,evidence_events:[],evidence_relations:[],phase_cause_regions:[
  {label:'saved startup cause',thread_name:'Supporting worker',evidence_events:[{id:'ready'}]}]});
assert.deepEqual(phase.tracks.map(t=>t.thread_key),['1','2']);
assert(!phase.tracks.some(t=>t.thread_key==='99'));
console.log('Conclusion-focused tracks, actual wakes, four-state context and immutable saved facts: passed');

const pipeline={duration_ms:40,source_id:'saved-startup-source',source_kind:'vnext_frame_facts',preview_profile:'startup_support_evidence/1',main_thread_key:'1',evidence_events:[{id:'measure',label:'measure evidence'}],
  selection_events:[{id:'frame'},{id:'render'},{id:'compose'},{id:'fence'}],selection_relations:['recorded-content-link'],
  tracks:[{thread_key:'1',thread_name:'main',kind:'slice',events:[
    {id:'frame',name:'doFrame',depth:0,start_ms:0,end_ms:30},
    {id:'traverse',name:'traversal',parent_event_id:'frame',depth:1,start_ms:2,end_ms:25},
    {id:'measure',name:'measure',parent_event_id:'traverse',depth:2,start_ms:3,end_ms:20}]},
    {thread_key:'2',thread_name:'RenderThread',kind:'slice',events:[{id:'render',name:'DrawFrames 1',start_ms:21,end_ms:24,depth:0}]},
    {thread_key:'3',thread_name:'CompThread',kind:'slice',events:[{id:'compose',name:'compose',start_ms:25,end_ms:30,depth:0}]},
    {thread_key:'4',thread_name:'present',kind:'slice',events:[{id:'fence',name:'Present Fence',start_ms:30,end_ms:35,depth:0}]},
    {thread_key:'99',thread_name:'noise',kind:'slice',events:[{id:'noise',name:'unrelated',start_ms:1,end_ms:5,depth:0}]}],
  relations:[{evidence_id:'recorded-content-link',kind:'flow',source_thread:'3',target_thread:'4',source_ms:30,target_ms:30,label:'recorded association'}]};
const focused=api.conclusionFocus(pipeline);
assert.deepEqual(focused.tracks.map(t=>t.thread_key),['1','2','3','4']);
assert.deepEqual(focused.tracks[0].events.map(e=>e.id),['frame','traverse','measure']);
assert.equal(focused.relations.length,1);
const html=api.render({trace_evidence:{target:pipeline}});
for(const label of ['measure','traversal','DrawFrames 1','CompThread','Present Fence'])assert(html.includes(label),label);
assert(!html.includes('unrelated'));
assert(html.includes('recorded association'));

// A phase overview is still a conclusion preview. A selected endpoint alone
// must not authorize every coincident scheduler relationship.
const overview=api.conclusionFocus({...w,phase_overview:true,evidence_relations:[],
  evidence_events:[{id:'wait'}],relations:[...w.relations,
    {id:'endpoint-only',kind:'wakeup',source_thread:'99',target_thread:'1',target_event_id:'wait',source_ms:50,target_ms:50}]});
assert.equal(overview.relations.length,0);
assert(!overview.tracks.some(t=>t.thread_key==='99'));
