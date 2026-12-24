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
const scoped={...worker,functions:[
  {name:'lcom',execution_windows_us:[[2200,2400]]},
  {name:'small',execution_windows_us:[[4100,4200]]}]};
const sliced=api.attributionWindow(w,{frame_attribution:{...book,
  trace_ranges_us:[['sleep','running',22,2000,3000,10],['sleep','running',22,4000,5000,10]]}},
  [row('sleep',{worker:scoped,part:'blocker_load',workerFn:scoped.functions[0]}),
   row('sleep',{worker:scoped,part:'blocker_load',workerRemainder:{load_us:1700}})]);
assert.deepEqual(sliced.evidence_events.map(e=>e.ranges),[
  [{start_ms:1.2,end_ms:1.4}],
  [{start_ms:1,end_ms:1.2},{start_ms:1.4,end_ms:2},{start_ms:3,end_ms:3.1},{start_ms:3.2,end_ms:4}]]);
// Supply TOPs use the same lane for Running losses and Runnable delays. Other TOPs
// can still mark the same state events without inheriting any of their numbers.
for(const platform of ['harmony','guest','aosp']){
  const chart={...w,source_id:platform,tracks:[{...tracks[0],events:[...tracks[0].events,
    {id:'ready',name:'Runnable (Preempted)',start_ms:5,end_ms:6}]}],
    supply_bands:[{schema:'saved-supply-band/1',source_id:platform,thread_id:10,rank:5,total_impact_ms:.2,
      aggregation_ms:1,segments:[{start_ms:0,end_ms:1,cpu:0,frequency:1e6,min_frequency:1e6,max_frequency:1e6,
        reference_frequency:2e6,compute_ratio:.5,compute_scale:1,samples:1,estimated_impact_ms:.2}]}]};
  const ledger={source_id:platform,platform,trace_ranges_us:[
    ['supply','higher_capacity_busy',10,900,1400],['supply','frequency_ramp',10,1200,2400],
    ['supply','thermal_limit',10,1500,1900],['load','main',10,1000,1800]],
    ready_ranges_us:[['supply','cpu_competition',10,6200,7600]]};
  const tops=['higher_capacity_busy','frequency_ramp','thermal_limit','cpu_competition'].map(part=>row('supply',{part}));
  tops.push(row('load',{role:'main'}));
  const original=structuredClone(chart);
  const view=api.attributionWindow(chart,{frame_attribution:ledger},tops);
  assert.deepEqual(view.evidence_events.map(e=>[e.id,e.rank]),[['run',5]]);
  assert.deepEqual(view.supply_marks[10].map(m=>[m.rank,m.ranges[0].start_ms,m.ranges[0].end_ms]),
    [[1,0,.4],[2,.2,1],[3,.5,.9],[4,5.2,6]]);
  for(const side of ['target','baseline']){
    const svg=api.renderEvidence({[side]:view},side);
    assert.equal(svg.split('data-frame-trace-supply-band=').length,2);
    const [state,band]=svg.split('data-frame-trace-supply-band="10"');
    assert.match(state,/data-frame-trace-thread="10".*data-frame-trace-event="run"/);
    assert.doesNotMatch(state,/data-frame-trace-cause-(?:badge|rank)="[1-4]"/);
    assert.match(state,/data-frame-trace-cause-badge="5"/);
    assert.match(band,/算力供给.*影响估算 0.2/);
    assert.deepEqual([...band.matchAll(/data-frame-trace-cause-badge="(\d+)"/g)].map(m=>m[1]),['1','2','3','4']);
    assert.equal((band.match(/data-frame-trace-supply-mark="\d+" data-supply-thread="10"/g)||[]).length,4);
  }
  assert.deepEqual(chart,original);
  const noSamples=api.attributionWindow({...chart,supply_bands:[]},{frame_attribution:ledger},[tops[3]]);
  const timing=api.renderEvidence({target:noSamples},'target');
  assert.match(timing,/算力供给.*data-frame-trace-supply-mark="1"/);
  assert.doesNotMatch(timing,/影响估算|data-frame-trace-supply-segment=/);
  for(const absent of [{...ledger,source_id:'other'},{...ledger,trace_ranges_us:[
    ['supply','higher_capacity_busy',20,1100,1300],['supply','higher_capacity_busy',10,2000,2400]]}]){
    const missing=api.attributionWindow(chart,{frame_attribution:absent},[tops[0]]);
    assert.equal(missing.evidence_causes[0].unlocated,true);
    assert.doesNotMatch(api.renderEvidence({target:missing},'target'),/data-frame-trace-supply-mark=/);
  }
}
const cutWindow=api.attributionWindow(w,{frame_attribution:{...book,trace_ranges_us:[
  ['trace_truncated','missing',10,1000,1500],['unresolved','missing',10,3000,3500],
  ['trace_truncated','missing',10,6000,7000]]}},[row('trace_truncated',{part:'missing'})]);
assert.deepEqual(cutWindow.evidence_causes[0].ranges.map(r=>[r.start_ms,r.end_ms]),[[0,.5],[5,6]]);
assert.equal(cutWindow.evidence_events.length,0);
// The first callback in a group may be absent from the bounded preview.
// Only the exact contributing calls can stand in for the group's example name.
const callback='TimerCallback CallbackInfo address:0x01';
const callbacks={...w,tracks:[tracks[0],{...tracks[1],events:[
  {id:'outer',source_call_index:6,name:callback,start_ms:0,end_ms:1,depth:0},
  {id:'second',source_call_index:8,name:callback.replace('01','02'),start_ms:.2,end_ms:.5,depth:1},
  {id:'third',source_call_index:9,name:callback.replace('01','03'),start_ms:.5,end_ms:.9,depth:1}]}]};
const group={thread_id:10,raw_name:callback,execution_windows_us:[[1000,1200],[1200,1500],[1500,1900]],
  execution_call_indices:[7,8,9]};
const locate=(view,fn)=>api.attributionWindow(view,{frame_attribution:book},[row('load',{fn})]);
const missing=locate({...w,tracks:[tracks[0]]},group);
assert.deepEqual(missing.evidence_events,[]);
assert.equal(missing.evidence_causes[0].unlocated,true);
assert.match(api.renderEvidence({target:missing},'target'),/未定位原始事件/);
const located=locate(callbacks,group);
assert.deepEqual(located.evidence_events.map(m=>[m.id,m.ranges]),[
  ['second',[{start_ms:.2,end_ms:.5}]],['third',[{start_ms:.5,end_ms:.9}]]]);
assert.ok(located.evidence_events.every(m=>!m.label.includes('0x01')));
const callbackHtml=api.renderEvidence({target:located},'target');
assert.deepEqual([...callbackHtml.matchAll(/data-frame-trace-evidence-range="([^"]+)"/g)].map(m=>m[1]),['second','third']);
const foreign={...callbacks,tracks:[tracks[0],{...callbacks.tracks[1],source_id:'host'},
  {...callbacks.tracks[1],thread_id:20}]};
assert.deepEqual(locate(foreign,group).evidence_events,[]);
const threadOnly=api.attributionWindow(w,{frame_attribution:{...book,trace_ranges_us:[['load','main',10,1000,1600]]}},
  [row('load',{role:'main'})]);
assert.deepEqual(threadOnly.evidence_events.map(m=>m.id),['run']);
assert.deepEqual(locate(w,{thread_id:10,raw_name:callback,execution_windows_us:[[1000,1500]]}).evidence_events,[]);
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
// The intermediate thread has no exclusive TOP amount. Removing it breaks
// both recorded arrows from the worker to the waiting application.
const relay={...extra(20,'dependency'),events:[
  {name:'Sleep',id:'relay-wait',start_ms:1,end_ms:2},
  {name:'Running',id:'relay-run',start_ms:2,end_ms:4}]};
const upstream={...extra(22,'dependency'),events:[{name:'Running',id:'work-run',start_ms:1,end_ms:2}]};
const workerSupply=api.attributionWindow({...w,tracks:[...tracks,upstream]},{frame_attribution:{
  ...book,trace_ranges_us:[['worker_supply','frequency_ramp',22,1700,2600]]}},
  [row('sleep',{worker,part:'blocker_frequency_ramp'})]);
assert.deepEqual(workerSupply.evidence_events,[]);
assert.deepEqual(workerSupply.supply_marks[22][0].ranges,[{start_ms:1,end_ms:1.6}]);
assert.match(render(workerSupply),/data-frame-trace-event="work-run".*data-frame-trace-supply-band="22".*data-frame-trace-supply-mark="1" data-supply-thread="22"/);
assert.match(render(workerSupply),/data-frame-trace-event="wait"/);
assert.doesNotMatch(render(workerSupply).split('<text data-frame-trace-thread=')[1],/data-frame-trace-cause-rank=/);
const wake=(id,from,to,ms,lines)=>({id,kind:'wakeup',source_id:'guest',
  source_thread:String(from),target_thread:String(to),source_ms:ms,target_ms:ms,
  wait_start_ns:2000000,source_lines:lines});
const chain={...context,tracks:[...tracks,relay,upstream,extra(21,'dependency')],
  relations:[wake('end',20,10,4,[1,2]),wake('start',22,20,2,[3,4]),wake('noise',21,10,5,[5,6])],
  preview_selection:{...context.preview_selection,relation_ids:['start','end','noise']}};
const path=[2000,3000,[10,20,1,2],[20,22,3,4]];
const blocked=(view,paths)=>api.attributionWindow(view,{frame_attribution:{...book,
  entry_blockers:{sleep:[{...worker,intervals_us:[[2000,3000]],wake_paths:paths}]},
  trace_ranges_us:[['sleep','running',22,2000,3000,10]]}},
  [rows[0],row('sleep',{worker,part:'blocker_load'})]);
for(const paths of [[path],undefined]){
  const projected=blocked(chain,paths);
  assert.deepEqual(projected.relations.map(e=>e.id),['end','start']);
  assert.deepEqual(projected.tracks.map(t=>t.thread_id),[10,10,20,22]);
  const svg=render(projected);
  assert.equal((svg.match(/marker-end=/g)||[]).length,2);
  assert.equal((svg.match(/data-frame-trace-relation-cause="2"/g)||[]).length,2);
}
assert.equal(blocked(chain,[[3000,4000,...path.slice(2)]]).relations.length,0);
assert.equal(blocked({...chain,preview_selection:{...chain.preview_selection,relation_ids:['end']}},[path]).relations.length,0);
assert.equal(blocked({...chain,relations:[chain.relations[0],{...chain.relations[1],source_id:'host'}]},[path]).relations.length,0);
const unavailable=blocked({...chain,relations:[chain.relations[0],
  {...chain.relations[1],target_anchor_status:'unavailable'}]},[path]);
assert.match(render(unavailable),/唤醒链未完整定位/);
assert.doesNotMatch(render(unavailable),/marker-end=/);
const lock={thread_id:10,lock_group:['java','View'],intervals_us:[[2000,3000]],
  leader:{...worker,mechanism:'load'}};
const lockView=api.attributionWindow(chain,{frame_attribution:{...book,
  entry_blockers:{lock:[{...worker,wake_paths:[path]}]},
  trace_ranges_us:[['lock','running',22,2000,3000,10]]}},[row('lock',{lock})]);
assert.equal((render(lockView).match(/data-frame-trace-relation-cause="1"/g)||[]).length,2);
const harmony=(domain,observed_renderer)=>api.attributionWindow(context,{frame_attribution:{
  ...book,platform:'harmony',domain,observed_renderer}},[]).tracks.map(t=>t.thread_id);
assert.deepEqual(harmony('ui'),[10,10]);
assert.deepEqual(harmony('rs'),[10,10,11]);
const rsCycle={...context,tracks:context.tracks.filter(t=>t.thread_id!==11)};
assert.deepEqual(api.attributionWindow(rsCycle,{frame_attribution:{...book,platform:'harmony',domain:'rs',
  observed_renderer:{thread_id:21}}},[]).tracks.map(t=>t.thread_id),[10,10,21]);
