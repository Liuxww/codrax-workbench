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
// Each thread keeps its original supply bar below its scheduler states.
// Multiple causes on that thread share the bar without duplicating samples.
const supply={duration_ms:100,source_id:'A',axis_origin_ms:40,tracks:['1','2'].map(thread_key=>({
  kind:'state',thread_key,events:[event('run'+thread_key,'Running',0,100)]})),
  supply_marks:{1:[
    {rank:1,label:'高算力核被占用',ranges:[{start_ms:3,end_ms:4},{start_ms:0,end_ms:1.5},{start_ms:1,end_ms:2},{start_ms:8,end_ms:9}]},
    {rank:2,label:'提频慢',ranges:chain}],
    2:[{rank:1,label:'高算力核被占用',ranges:[{start_ms:2,end_ms:3}]}]}};
const beforeSupply=JSON.stringify(supply);
const supplyHtml=render(supply);
assert.equal(JSON.stringify(supply),beforeSupply);
assert.equal(count(supplyHtml,'data-frame-trace-supply-band'),2);
assert.match(supplyHtml,/data-frame-trace-event="run1".*data-frame-trace-supply-band="1".*data-frame-trace-event="run2".*data-frame-trace-supply-band="2"/);
assert.equal(supplyHtml.match(/data-frame-trace-supply-mark="1" data-supply-thread="1"/g).length,2);
assert.equal(supplyHtml.match(/data-frame-trace-supply-mark="1" data-supply-thread="2"/g).length,1);
assert(supplyHtml.includes('合并 3 处标记 · 40.00～44.00 ms；证据区间合计 3.00 ms'));
assert.equal(count(supplyHtml,'data-frame-trace-cause-badge'),3);
assert.equal(supplyHtml.match(/data-frame-trace-supply-mark="2"/g).length,1);
const supplyBoxes=[...supplyHtml.matchAll(/<rect data-frame-trace-supply-mark="(\d+)"[^>]* y="([\d.]+)"[^>]* height="([\d.]+)"[^>]* fill="none" stroke="#[\da-f]+"/g)];
assert.equal(supplyBoxes.length,4);
assert(supplyBoxes.every(m=>Number(m[3])>2));
assert.notEqual(supplyBoxes[0][2],supplyBoxes[2][2]); // Overlapping outlines remain distinguishable.
assert.equal(Number(supplyBoxes[0][2])+Number(supplyBoxes[0][3])/2,
  Number(supplyBoxes[2][2])+Number(supplyBoxes[2][3])/2); // Same bar centre.
assert(supplyHtml.includes('合并 80 处标记 · 40.00～119.50 ms；证据区间合计 40.00 ms'));
const sampled={...supply,supply_bands:[1,2,3].map(thread_id=>({
  schema:'saved-supply-band/1',thread_id,source_id:'A',total_impact_ms:thread_id,
  segments:[{cpu:thread_id,start_ms:thread_id,end_ms:thread_id+1,compute_ratio:.8}]
}))};
const pair=globalThis.PerfSageFrameTraceEvidence.renderEvidence({target:sampled,baseline:sampled},'target');
assert.equal(count(pair,'data-frame-trace-supply-band'),4);
const samples=[...pair.matchAll(/data-frame-trace-supply-segment="(\d+)"[^>]* y="(\d+)"/g)];
assert.deepEqual(samples.map(m=>m[1]),['1','2','1','2']);
assert.equal(new Set(samples.map(m=>m[2])).size,2);
const heatmap=html=>html.match(/<rect data-frame-trace-supply-segment="[^"]+"[^>]+>/g);
assert.deepEqual(heatmap(render(sampled)),heatmap(render({...sampled,supply_marks:undefined})));
assert(heatmap(pair).every(rect=>rect.includes('height="8"')));
assert.match(pair,/影响估算 1.00 ms.*影响估算 2.00 ms/);
assert.doesNotMatch(pair,/影响估算 3.00 ms/);
const stateHtml=render({...supply,evidence_events:[1,5].map(rank=>({
  id:'run1',label:'原因'+rank,single_frame:true,rank,ranges:chain
}))}).split('data-frame-trace-supply-band="1"')[0];
assert.equal(count(stateHtml,'data-frame-trace-cause-badge'),2);
assert.equal(count(stateHtml,'data-frame-trace-merged-mark'),2);
assert.match(stateHtml,/data-frame-trace-cause-rank="5"[^>]* height="14.6"/);
assert.equal((stateHtml.match(/<rect data-frame-trace-cause-rank="\d+"[^>]* fill="none" stroke=/g)||[]).length,2);
const separated=render({...supply,evidence_events:[{id:'run1',label:'线程高负载',single_frame:true,rank:1,
  ranges:[...chain,{start_ms:92,end_ms:94}]}]}).split('data-frame-trace-supply-band="1"')[0];
assert.equal(count(separated,'data-frame-trace-cause-rank'),2);
assert.equal(count(separated,'data-frame-trace-cause-badge'),1);
const zoom=render({...supply,duration_ms:10,supply_marks:{1:[supply.supply_marks[1][0]]}});
assert.equal(count(zoom,'data-frame-trace-supply-mark'),3); // Only the two overlapping intervals still share a box.
assert(zoom.includes('合并 2 处标记 · 40.00～42.00 ms；证据区间合计 2.00 ms'));
console.log('Dense state outlines preserve separate causes, local gaps and exact facts');
