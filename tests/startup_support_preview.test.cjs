const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const api=globalThis.PerfSageFrameTraceEvidence;
const state=(tid,name)=>({thread_key:tid,thread_name:name,kind:'state',events:[{id:'state:'+tid,name:'Running',start_ms:0,end_ms:20,depth:0}]});
const calls={thread_key:'7',thread_name:'main',kind:'slice',events:[
 {id:'parent',name:'ActivityThreadMain',start_ms:1,end_ms:18,depth:0},
 {id:'call',name:'makeApplication',parent_event_id:'parent',start_ms:3,end_ms:12,depth:1},
 {id:'other-call',name:'unrelatedCall',start_ms:18,end_ms:19,depth:0}]};
const selected={thread_key:'10',thread_name:'desktop',kind:'slice',events:[{id:'response',name:'desktopSwap',start_ms:0,end_ms:1,depth:0}]};
const w={source_kind:'vnext_frame_facts',preview_profile:'startup_support_evidence/1',start_ns:1000000000,duration_ms:20,
 main_thread_key:'7',tracks:[state('7','main'),calls,state('9','unrelated-service'),state('8','root-worker'),selected],
 evidence_events:[{id:'call',label:'makeApplication 调用区间',ranges:[{start_ms:3,end_ms:12}]}],
 selection_events:[{id:'response',purpose:'response_endpoint_witness'}],evidence_relations:[],focus_regions:[],
 relations:[{id:'root-wake',kind:'wakeup',source_thread:'8',target_thread:'7',source_ms:12,target_ms:12,
   source_event_id:'state:8',target_event_id:'state:7',source_lines:[15]},
 {id:'other-wake',kind:'wakeup',source_thread:'9',target_thread:'8',source_ms:11,target_ms:11,source_lines:[14]}]};
w.tracks[0].events=[{id:'state:7',name:'Sleep',start_ms:0,end_ms:12,depth:0},
 {id:'state:7:next',name:'Running',start_ms:12,end_ms:20,depth:0}];
const before=JSON.stringify(w);
let focused=api.conclusionFocus(w);
assert.deepEqual([...new Set(focused.tracks.map(t=>t.thread_key))],['7','10']);
assert.deepEqual(focused.tracks.find(t=>t.kind==='slice'&&t.thread_key==='7').events.map(e=>e.id),['parent','call']);
assert.equal(focused.relations.length,0);
let html=api.render({trace_evidence:{startup:true,target:w}});
assert(html.includes('makeApplication'));assert(html.includes('ActivityThreadMain'));assert(html.includes('desktopSwap'));
assert(!html.includes('unrelated-service'));assert(!html.includes('root-worker'));assert(!html.includes('unrelatedCall'));
assert.equal((html.match(/marker-end=/g)||[]).length,0);
assert.equal(JSON.stringify(w),before);
const positive={...w,evidence_relations:['root-wake']};
focused=api.conclusionFocus(positive);
assert.deepEqual(focused.relations.map(r=>r.id),['root-wake']);
assert(focused.tracks.some(t=>t.thread_key==='8'));assert(!focused.tracks.some(t=>t.thread_key==='9'));
assert.equal(focused.tracks.find(t=>t.thread_key==='7'&&t.kind==='slice').events.find(e=>e.id==='call').parent_event_id,'parent');
html=api.render({trace_evidence:{startup:true,target:positive}});
assert.equal((html.match(/marker-end=/g)||[]).length,2); // one saved edge in each of two support views
assert(html.includes('root-worker'));assert(!html.includes('unrelated-service'));
assert.equal(focused.start_ns,w.start_ns);assert.equal(focused.tracks[1].events[1].start_ms,3);
for(const source_kind of ['vnext_frame_facts','fence_chain_facts','fence_window_cohort']) {
 const ordinary={...w,preview_profile:undefined,source_kind};
 assert.equal(api.conclusionFocus(ordinary),ordinary);
 const full=api.render({trace_evidence:{target:ordinary}});assert(full.includes('unrelated-service'));
}
console.log('startup support preview: saved calls/ancestry/endpoints retained; unrelated wake graph omitted; ordinary/Fence unchanged');
const scopeOnly={...w,process_phase_model:'harmony-startup-process/1',
  focus_regions:[{label:'supply-context-only',start_ms:0,end_ms:20,duration_ms:3,rank:2,evidence_binding:'scope_only'}],
  evidence_causes:[{rank:2,title:'supply-context-only',unlocated:true}]};
html=api.render({trace_evidence:{startup:true,target:scopeOnly}});
assert(html.includes('supply-context-only'));
assert(!html.includes('data-startup-phase-cause="supply-context-only"'));
assert(html.includes('整段估算'));
const eventStyle={...w,evidence_events:[{id:'call',rank:2,label:'call load'}],
  evidence_causes:[{rank:2,title:'call load'}],
  focus_regions:[{label:'call load',start_ms:3,end_ms:12,duration_ms:4,rank:2,
    evidence_events:[{id:'call',rank:2,label:'call load'}]}]};
html=api.render({trace_evidence:{startup:true,target:eventStyle}});
assert(html.includes('data-frame-trace-cause-rank="2"'));
assert(html.includes('data-frame-trace-cause-badge="2"'));
assert(html.includes('data-frame-trace-evidence-range="call"'));
assert(!html.includes('data-startup-phase-cause='));
const related={...w,source_id:'A',thread_order:['7','20'],
  tracks:[state('30','blocking-worker'),state('20','RenderThread'),state('7','main-thread')],
  evidence_events:[],selection_events:[],relations:[],evidence_relations:[],
  supply_bands:[{schema:'saved-supply-band/1',source_id:'A',thread_id:30,label:'阻塞链供给不足',
    segments:[{start_ms:0,end_ms:1}]}]};
assert.deepEqual(api.conclusionFocus(related).tracks.map(t=>t.thread_key),['30','7']);
related.preview_selection={schema:'native-preview-selection/1',authoritative:true,source_id:'A',
  fixed_thread_ids:[7,20],causal_thread_ids:[30],relation_ids:[]};
html=api.render({trace_evidence:{startup:true,target:related}});
assert(html.indexOf('main-thread')<html.indexOf('RenderThread'));
assert(html.indexOf('RenderThread')<html.indexOf('blocking-worker'));
const legacyStyle={...eventStyle,preview_profile:undefined,evidence_events:[]};
html=api.render({trace_evidence:{startup:true,target:legacyStyle}});
assert(html.includes('data-frame-trace-evidence-range="call"'));
assert(!html.includes('data-startup-phase-cause='));
