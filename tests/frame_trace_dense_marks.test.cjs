const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const render=w=>globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:w}});
const event=(id,name,start_ms,end_ms)=>({id,name,start_ms,end_ms});
const window={duration_ms:100,source_id:'A',tracks:[{thread_key:'1',kind:'state',events:[
  event('io1','IO',1,1.5),event('running','Running',1.5,2),event('io2','IO',2,2.5),
  event('ready1','Runnable',3,3.5),event('sleep','Sleep',3.5,4),event('ready2','Runnable',4,4.5),
  event('far','IO',20,21)]}],evidence_events:[
  ...['io1','io2','far'].map(id=>({id,label:'主线程IO阻塞',rank:1})),
  ...['ready1','ready2'].map(id=>({id,label:'CPU调度延迟',rank:2}))]};
const count=(html,attr)=>(html.match(new RegExp(attr+'="','g'))||[]).length;
const before=JSON.stringify(window),html=render(window);
assert.equal(count(html,'data-frame-trace-merged-mark'),2);
assert.equal(count(html,'data-frame-trace-cause-badge'),3); // Two clusters and one sparse mark.
assert.equal(count(html,'data-frame-trace-event'),7);
assert(html.includes('证据区间合计 1.00 ms'));
assert(html.includes('1.00～2.50 ms'));
assert(html.includes('data-frame-trace-event="running"'));
assert(html.includes('data-frame-trace-event="sleep"'));
assert.equal(JSON.stringify(window),before);
// The backend's compact groups decode only when this evidence is opened.
const packed=structuredClone(window);
packed.evidence_events=[
  {rank:1,label:'主线程IO阻塞',events:['io1','io2','far'].map(id=>({id}))},
  {rank:2,label:'CPU调度延迟',events:['ready1','ready2'].map(id=>({id}))}];
const packedBefore=JSON.stringify(packed);
assert.deepEqual(globalThis.PerfSageFrameTraceEvidence.resolveEvidence({trace_evidence:{target:packed}}).target,window);
const normalized=html=>html.replace(/frame-evidence-\d+/g,'frame-evidence-ID');
assert.equal(normalized(render(packed)),normalized(html));
assert.equal(JSON.stringify(packed),packedBefore);
globalThis.document={getElementById:id=>id==='packed-evidence'?{textContent:JSON.stringify({target:packed})}:null};
const lazyFrame={trace_evidence:{_codrax_lazy_evidence:'packed-evidence'}};
const decoded=globalThis.PerfSageFrameTraceEvidence.resolveEvidence(lazyFrame);
assert.deepEqual(decoded.target,window);
assert.equal(globalThis.PerfSageFrameTraceEvidence.resolveEvidence(lazyFrame),decoded);
delete globalThis.document;
// Shared window blocks preserve exact facts, rendered marks and focus behavior.
globalThis.document={getElementById:id=>id==='shared-window'?{textContent:JSON.stringify(packed)}:null};
const shared={trace_evidence:{target:{_codrax_lazy_window:'shared-window'},baseline:{_codrax_lazy_window:'shared-window'}}};
const sharedBefore=JSON.stringify(shared);
assert.deepEqual(globalThis.PerfSageFrameTraceEvidence.resolveEvidence(shared),{target:window,baseline:window});
assert.equal(normalized(globalThis.PerfSageFrameTraceEvidence.render(shared)),
  normalized(globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:window,baseline:window}})));
assert.equal(JSON.stringify(shared),sharedBefore);
assert.throws(()=>globalThis.PerfSageFrameTraceEvidence.resolveEvidence({trace_evidence:{target:{_codrax_lazy_window:'missing-window'}}}),/报告证据数据缺失/);
delete globalThis.document;
// Density follows the displayed scale. Zooming in separates the same marks.
assert.equal(count(render({...window,duration_ms:10}),'data-frame-trace-merged-mark'),0);
// Different roots, sources and threads cannot share an outline.
const separate={...window,evidence_events:window.evidence_events.map(mark=>
  mark.id==='io2'?{...mark,rank:3}:mark.id==='ready2'?{...mark,label:'锁等待'}:mark)};
assert.equal(count(render(separate),'data-frame-trace-merged-mark'),0);
const scoped={...window,tracks:[window.tracks[0],{...window.tracks[0],thread_key:'2',source_id:'B'}],
  evidence_events:window.evidence_events.map(mark=>({...mark,source_id:'A',thread_id:1}))};
assert.equal(count(render(scoped),'data-frame-trace-merged-mark'),2);
// Clipped, disjoint saved ranges merge visually without counting the gap.
const ranged={duration_ms:100,tracks:[{thread_key:'1',kind:'state',events:[event('io','IO',0,10)]}],
  evidence_events:[{id:'io',label:'IO阻塞',ranges:[{start_ms:-1,end_ms:1},{start_ms:2,end_ms:3},{start_ms:8,end_ms:11}]}]};
const rangedHtml=render(ranged);
assert.equal(count(rangedHtml,'data-frame-trace-merged-mark'),1);
assert.equal(count(rangedHtml,'data-frame-trace-cause-badge'),2);
assert(rangedHtml.includes('证据区间合计 2.00 ms'));
// Unrelated function evidence retains its individual marks even when dense.
assert.equal(count(render({...window,tracks:window.tracks.map(track=>({...track,kind:'slice'}))}),'data-frame-trace-merged-mark'),0);
const chain=Array.from({length:80},(_,i)=>({start_ms:i,end_ms:i+.5}));
const overlap=render({duration_ms:100,tracks:[{thread_key:'1',kind:'state',events:[event('s','Sleep',0,90)]}],
  evidence_events:['线程高负载','优先级反转'].map((label,i)=>({id:'s',rank:i+1,label,single_frame:true,ranges:chain}))});
for(const rank of [1,2]){
  const boxes=[...overlap.matchAll(/data-frame-trace-cause-rank="(\d+)" x="([^"]+)" y="([^"]+)" width="([^"]+)"/g)]
    .filter(m=>Number(m[1])===rank);
  assert(boxes.length>1&&boxes.length<20);
  assert(boxes.every(m=>Number(m[4])<=92));
}
const badges=[...overlap.matchAll(/data-frame-trace-cause-badge="\d+"[^>]*><rect x="([^"]+)"/g)];
assert.equal(new Set(badges.map(m=>m[1])).size,badges.length);
console.log('Dense state outlines preserve separate causes, local gaps and exact facts');
