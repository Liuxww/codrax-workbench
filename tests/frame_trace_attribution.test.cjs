const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const api=globalThis.PerfSageFrameTraceEvidence;
const tracks=[
  {kind:'state',thread_id:10,thread_key:'10',thread_name:'main',events:[
    {id:'run',name:'Running',start_ms:0,end_ms:1},
    {id:'wait',name:'Sleep',start_ms:1,end_ms:4},
    {id:'io',name:'Io',start_ms:4,end_ms:5}]},
  {kind:'slice',thread_id:10,thread_key:'10',thread_name:'main',
    events:[{id:'fn',name:'work',start_ms:0,end_ms:2,depth:0}]}];
const w={source_id:'guest',main_thread_key:'10',start_ns:1000000,duration_ms:6,tracks,
  evidence_causes:[{rank:1,title:'旧结论'}],evidence_events:[{id:'io',label:'差异根因'}]};
const worker={thread_id:22,thread_name:'worker',waiting_thread_id:10,incarnation:1,
  intervals_us:[[2000,3000],[4000,5000]]};
const book={source_id:'guest',entry_blockers:{sleep:[worker]},
  ready_ranges_us:[['sleep','priority_inversion',22,1900,2200],['sleep','priority_inversion',22,4500,5200]],
  io_details:[{thread_id:10}],trace_ranges_us:[['io','io',10,5000,6100],['unresolved','missing',10,6000,7000]]};
const row=(group,binding)=>({root_cause:group,attribution_group:group,traceBinding:binding});
const rows=[row('load',{fn:{thread_id:10,raw_name:'work',execution_windows_us:[[900,1600]]}}),
  row('sleep',{worker,part:'blocker_priority_inversion'}),row('io',{}),row('unresolved',{part:'missing'})];
const target=api.attributionWindow(w,{frame_attribution:book},rows);
assert.deepEqual(target.evidence_events.map(e=>[e.rank,e.id,e.thread_id,e.ranges]),[
  [1,'fn',10,[{start_ms:0,end_ms:.6}]],
  [2,'wait',10,[{start_ms:1,end_ms:1.2},{start_ms:3.5,end_ms:4}]],
  [3,'io',10,[{start_ms:4,end_ms:5}]]]);
assert.deepEqual(target.tracks,tracks);
// A call may lose the CPU several times. Keep exclusive evidence but outline each invocation once.
const split={...w,tracks:[tracks[0],{...tracks[1],events:[...tracks[1].events,
  {id:'again',name:'work',start_ms:2,end_ms:6,depth:0}]}]};
const interrupted=api.attributionWindow(split,{frame_attribution:book},[row('load',{fn:{
  thread_id:10,raw_name:'work',execution_windows_us:[[1100,1300],[2400,2600],[3300,3500],[5100,6100]]}})]);
assert.deepEqual(interrupted.evidence_events.map(m=>m.ranges.length),[2,2]);
const splitHtml=api.renderEvidence({target:interrupted},'target');
for(const id of ['fn','again']){
  assert.equal(splitHtml.split('data-frame-trace-evidence-range="'+id+'"').length-1,1);
}
assert.equal(splitHtml.split('data-frame-trace-cause-badge="1"').length-1,2);
assert.equal(w.evidence_events[0].label,'差异根因');
assert.equal(api.attributionWindow(w,{frame_attribution:{...book,source_id:'host'}},rows).evidence_events.length,0);
const render=target=>api.renderEvidence({target},'target');
const positions=h=>[...h.matchAll(/data-frame-trace-event="([^"]+)"[^>]*><rect x="([^"]+)" y="([^"]+)"/g)].map(m=>m.slice(1));
const html=render(target);
assert.equal(positions(html).length,4);
assert.deepEqual(positions(html),positions(render(w)));
assert.match(html,/data-frame-trace-cause-rank="2"/);
assert.match(html,/data-frame-trace-cause-scope-range="4"/);
assert.match(html,/关联线程 worker/);
assert.doesNotMatch(html,/旧结论|差异根因|data-frame-attribution|data-frame-trace-thread="22"/);
// Neither a pipeline role nor a wakeup edge alone proves a displayed cause.
const extra=(tid,role)=>({thread_id:tid,thread_key:String(tid),thread_role:role,kind:'state',
  events:[{id:'state'+tid,name:'Runnable',start_ms:0,end_ms:6}]});
const context={...w,tracks:[...tracks,extra(11,'render'),extra(20,'composition'),extra(21,'dependency'),extra(22,'dependency')],
  relations:[{id:'a',source_thread:20,target_thread:10},{id:'b',source_thread:22,target_thread:10}],
  preview_selection:{schema:'native-preview-selection/1',authoritative:true,source_id:'guest',
    fixed_thread_ids:[10,11,20],causal_thread_ids:[21,22],relation_ids:['a','b']}};
const selected=api.attributionWindow(context,{frame_attribution:book},rows);
assert.deepEqual(selected.tracks.map(t=>t.thread_id),[10,10,11,22]);
assert.deepEqual(selected.relations.map(r=>r.id),['b']);
assert.deepEqual(api.attributionWindow(context,{frame_attribution:book},[]).tracks.map(t=>t.thread_id),[10,10,11]);
assert.equal(context.tracks.length,6);
const harmony=(domain,observed_renderer)=>api.attributionWindow(context,{frame_attribution:{
  ...book,platform:'harmony',domain,observed_renderer}},[]).tracks.map(t=>t.thread_id);
assert.deepEqual(harmony('ui'),[10,10]);
assert.deepEqual(harmony('rs'),[10,10,11]);
const rsCycle={...context,tracks:context.tracks.filter(t=>t.thread_id!==11)};
assert.deepEqual(api.attributionWindow(rsCycle,{frame_attribution:{...book,platform:'harmony',domain:'rs',
  observed_renderer:{thread_id:21}}},[]).tracks.map(t=>t.thread_id),[10,10,21]);
