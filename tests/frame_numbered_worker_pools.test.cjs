const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
require('../static/frame_trace_evidence.js');
require('../static/frame_evidence_sheet.js');
const {project}=globalThis.PerfSageEvidenceSheet;
const source=fs.readFileSync('static/report.js','utf8');
const ctx={displayNumber:v=>Number(v).toFixed(2),esc:String,scopedFrameKey:(_,card)=>card.op};
vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),ctx);

const member=(thread_id,n,start,impact_us)=>({thread_id,thread_name:'tp fixed '+n,waiting_thread_id:10,
  incarnation:1,impact_us,intervals_us:[[start,start+impact_us]],
  wake_paths:[[start,start+impact_us,[10,thread_id,thread_id,thread_id+100]]]});
const members=[member(21,1081,1000,4000),member(22,1082,5000,3000)];
const baseline_members=[member(23,1138,2000,2000)];
const part='blocker_priority_inversion';
const worker={...members[0],part,waiter:'UI',worker_key:'tp fixed',display_thread_name:'tp fixed',
  members,baseline_members,impact_us:5000,target_us:7000,baseline_us:2000};
const difference={status:'measured',duration_us:5000,totals_us:{sleep:5000},
  breakdown_us:{sleep:{[part]:5000}},wait_rows:{sleep:[worker]}};
const card={baseline_match:{matched:true},target:{frame_attribution_difference:difference},baseline:{}};
const [row]=ctx.displayedFrameRows(card);
assert.match(row.root_cause,/被tp fixed阻塞/);
assert.doesNotMatch(row.root_cause,/1081|1082|1138|新增/);
assert.match(row.evidence,/目标.*tp fixed 1081（TID 21） 4\.000 ms.*tp fixed 1082（TID 22） 3\.000 ms/);
assert.match(row.evidence,/基线.*tp fixed 1138（TID 23） 2\.000 ms/);
const metric=row.comparison_tables[0].rows[0];
assert.deepEqual([metric.target,metric.baseline,metric.delta],[7,2,5]);
const [reverse]=ctx.displayedFrameRows({...card,comparison_direction:'baseline_to_target'});
assert.match(reverse.evidence,/基线成员 tp fixed 1081.*目标成员 tp fixed 1138/);
// A single-frame ledger can be opened on either side without a direction flag.
const solo={...worker,impact_us:7000,episodes:2,baseline_members:undefined};
const [single]=ctx.frameAttributionRows({frame_attribution:{duration_us:7000,
  totals_us:{sleep:7000},breakdown_us:{sleep:{[part]:7000}},wait_rows:{sleep:[solo]}}});
assert.match(single.evidence,/成员 tp fixed 1081.*tp fixed 1082/);
assert.doesNotMatch(single.evidence,/目标成员|基线成员/);
const issue={name:row.root_cause,difference:true,row};

// Both recordings also contain the opposite side's TIDs. Only the selected
// pool members may mark a wait or an arrow, even outside that side's TOP rows.
function side(source_id,all=[...members,...baseline_members]){
  const frame={frame_attribution:{source_id,entry_blockers:{sleep:all},
    ready_ranges_us:all.map(m=>['sleep','priority_inversion',m.thread_id,...m.intervals_us[0]])}};
  const track=(thread_id,name)=>({thread_id,thread_key:String(thread_id),kind:'state',
    events:[{id:'state'+thread_id,name,start_ms:0,end_ms:10}]});
  const window={source_id,main_thread_key:'10',start_ns:0,duration_ms:10,
    tracks:[track(10,'Sleep'),...all.map(m=>track(m.thread_id,'Runnable'))],
    relations:all.map(({thread_id,intervals_us})=>({source_id,kind:'wakeup',id:'wake'+thread_id,
      source_thread:String(thread_id),target_thread:'10',source_lines:[thread_id,thread_id+100],
      source_ms:intervals_us[0][1]/1000,target_ms:intervals_us[0][1]/1000}))};
  return {window,frame};
}
for(const [index,expected] of [members,baseline_members].entries()){
  const {window,frame}=side(index?'baseline':'target');
  const marked=project(window,frame,[],issue,index,true);
  assert.deepEqual(marked.evidence_relation_marks.map(e=>e.id),expected.map(m=>'wake'+m.thread_id));
  assert.deepEqual(marked.relations.map(e=>e.id),expected.map(m=>'wake'+m.thread_id));
  assert.deepEqual(marked.evidence_events.filter(e=>e.thread_id!==10).map(e=>e.id),
    expected.map(m=>'state'+m.thread_id));
  assert.deepEqual(project(window,frame,[],issue,index,false).evidence_relation_marks,[]);
  const missing={...worker,[index?'baseline_members':'members']:undefined};
  const absent={...issue,row:{...row,traceBinding:{part,worker:missing}}};
  assert.deepEqual(project(window,frame,[],absent,index,true).evidence_relation_marks,[]);
}

// Literal names are already the display name. A saved dependency for the first
// member must not replace the group's evidence or supply a group-level cause.
const literal=(tid,start,us)=>({...member(tid,0,start,us),thread_name:'Worker',
  role:'main',waiter:'UI',process_name:'app',worker_key:'Worker',part,episodes:1});
const dependency={root_cause_id:'blocker_priority_inversion',root_cause_thread_id:21,
  root_cause:'UI被Worker阻塞，优先级反转',evidence:'首个线程的独立证据'};
const peers=[literal(21,1000,4000),literal(22,5000,3000)];
const pooled={...peers[0],members:peers,impact_us:7000,episodes:2};
for(const group of ['sleep','d']){
  const analysis_results=group==='sleep'?[dependency]:[{...dependency,
    root_cause_id:'d_wakeup_dependency_priority_inversion',thread_id:21,waiting_thread_id:10}];
  const target={analysis_results,frame_attribution:{duration_us:100000,totals_us:{[group]:7000},
    breakdown_us:{[group]:{[part]:7000}},wait_rows:{[group]:[pooled]}}};
  const rows=ctx.frameAttributionRows(target);
  assert.equal(rows.length,1);
  assert.equal(rows[0].impact_us,7000);
  assert.match(rows[0].root_cause,/UI被Worker阻塞，优先级反转/);
  assert.match(rows[0].evidence,/成员 Worker（TID 21） 4\.000 ms、Worker（TID 22） 3\.000 ms/);
  assert.equal(rows[0].summary_evidence,undefined);
  const stats=ctx.frameRootStatistics([1],new Map([[1,{target}]]),false);
  assert.match(stats,/<summary>1 帧<\/summary>.*<td>7\.000<\/td>/);
}

// Either side may contribute just one instance. The signed ledger carries both
// member arrays even when that side's single-frame card is below the cutoff.
for(const [left,right] of [
  [peers,[literal(23,2000,2000)]],
  [[literal(21,1000,7000)],[literal(22,2000,1000),literal(23,3000,1000)]],
]){
  const signed={...left[0],members:left,baseline_members:right,impact_us:5000,target_us:7000,baseline_us:2000};
  const pair={...card,difference_results:[dependency],target:{
    frame_attribution_difference:{...difference,wait_rows:{sleep:[signed]}}}};
  const [change]=ctx.displayedFrameRows(pair);
  assert.equal(change.impact_us,5000);
  assert.doesNotMatch(change.root_cause,/新增/);
  assert.deepEqual(Array.from(ctx.frameIssueKey(change)),['sleep','main','app','Worker',part]);
  const stats=ctx.frameRootStatistics([1],new Map([[1,pair]]),true);
  assert.match(stats,/<td>7\.000<\/td><td>2\.000<\/td><td><strong>\+5\.000<\/strong>/);
  for(const [index,expected] of [left,right].entries()){
    const label=index?'基线成员 ':'目标成员 ';
    assert.ok(change.evidence.includes(label+expected.map(m=>
      'Worker（TID '+m.thread_id+'） '+(m.impact_us/1000).toFixed(3)+' ms').join('、')));
    const {window,frame}=side(index?'baseline':'target',[...left,...right]);
    const marked=project(window,frame,[],{...issue,name:change.root_cause,row:change},index,true);
    assert.deepEqual(marked.relations.map(e=>e.id),expected.map(m=>'wake'+m.thread_id));
    assert.deepEqual(marked.evidence_events.filter(e=>e.thread_id!==10).map(e=>e.thread_id),
      expected.map(m=>m.thread_id));
  }
}

// A singleton on one side of a Binder or business pool may have no members
// array. Locate that exact ledger row, never the first same-name worker.
{
  const {window,frame}=side('baseline');
  const single={...baseline_members[0],part,role:'main'};
  const signed={...worker,role:'main',baseline_members:undefined,
    baseline_thread_id:single.thread_id,baseline_thread_name:single.thread_name};
  const selected={...issue,row:{...row,traceBinding:{part,worker:signed}}};
  const local=[{...single,thread_id:21},single];
  frame.frame_attribution.wait_rows={sleep:local};
  assert.deepEqual(project(window,frame,[],selected,1,true).evidence_relation_marks.map(e=>e.id),['wake23']);
  local.push({...single,incarnation:2});
  assert.deepEqual(project(window,frame,[],selected,1,true).evidence_relation_marks,[]);
}

// A combined load table belongs to the pool, not its first concrete TID.
const load={...worker,part:'blocker_load',target_other_functions:[{function_name:'work',cnt:1,cpu_load:7}]};
const [combined]=ctx.frameAttributionRows({frame_attribution_difference:{...difference,
  breakdown_us:{sleep:{blocker_load:5000}},wait_rows:{sleep:[load]}}},true);
assert.equal(combined.load_worker,'tp fixed');

// Native grouped loads retain distinct call paths for identically named functions.
{
  const {window,frame}=side('target');
  const functions=[{name:'work',path:'other',execution_windows_us:[[1000,2000]]},
    {name:'work',path:'selected',execution_windows_us:[[3000,4000]]}];
  const pooled={...load,members:[{...members[0],functions},{...members[1],functions:[]}]};
  const traceBinding={part:load.part,worker:pooled,workerFn:{name:'work',path:'selected'}};
  const marked=project(window,frame,[],{...issue,row:{...combined,traceBinding}},0,true);
  assert.deepEqual(marked.evidence_events.find(e=>e.thread_id===10).ranges,[{start_ms:3,end_ms:4}]);
  assert.deepEqual(marked.relations.map(e=>e.id),['wake21']);
}

// The worker pool owns 7 ms. The two function rows and their evidence belong
// to the individual problems, even if a different mechanism has the same owner.
{
  const loadPart='blocker_load';
  const functions=['Decode','Upload'].map((name,i)=>({name,role:'blocker',raw_name:name,path:'',
    calls:1,load_us:peers[i].impact_us,member_contributions:[peers[i]]}));
  const grouped={...pooled,part:loadPart,functions,load_remainders:{blocker:{load_us:0}}};
  const io={...pooled,part:'blocker_io_wait'};
  const ledger={duration_us:14000,totals_us:{sleep:14000},breakdown_us:{sleep:{[loadPart]:7000,[io.part]:7000}},
    wait_rows:{sleep:[grouped,io]}};
  const target={frame_attribution:ledger};
  const [wait,decode,upload]=ctx.frameAttributionRows(target);
  assert.deepEqual([wait.impact_us,decode.impact_us,upload.impact_us],[7000,4000,3000]);
  assert.match(decode.evidence,/成员 Worker（TID 21） 4\.000 ms/);
  assert.doesNotMatch(decode.evidence,/TID 22/);
  assert.match(upload.evidence,/成员 Worker（TID 22） 3\.000 ms/);
  assert.doesNotMatch(upload.evidence,/TID 21/);
  const cards=new Map([[1,{op:'home',target}],[2,{op:'list',target}]]);
  // Changing the path must also separate otherwise identical display titles.
  grouped.functions=functions.map((fn,i)=>({...fn,name:'Decode',raw_name:'Decode',path:i?'b':'a'}));
  {
    const stats=ctx.frameRootStatistics([1],cards,false);
    assert.equal(stats.match(/Decode高负载/g).length,2);
    assert.match(stats,/<td>4\.000<\/td>/);
    assert.match(stats,/<td>3\.000<\/td>/);
  }

  const prior=[literal(23,2000,2000)];
  const changes=functions.map((fn,i)=>({...fn,path:'branch',target_us:fn.load_us,
    baseline_us:i?0:2000,delta_us:i?3000:2000,...(i?{}:{baseline_member_contributions:prior})}));
  const signed={...grouped,impact_us:5000,target_us:7000,baseline_us:2000,baseline_members:prior,
    function_changes:changes,load_remainders:{blocker:{delta_us:0}}};
  const pair={...card,target:{frame_attribution_difference:{
    ...difference,breakdown_us:{sleep:{[loadPart]:5000}},wait_rows:{sleep:[signed]}}}};
  const [added,increase]=ctx.displayedFrameRows(pair);
  assert.deepEqual(Array.from(ctx.frameIssueKey(increase)),['sleep','main','app','Worker',loadPart,'Decode','branch']);
  assert.match(increase.evidence,/目标成员 Worker（TID 21） 4\.000 ms.*基线成员 Worker（TID 23） 2\.000 ms/);
  assert.doesNotMatch(increase.evidence,/TID 22/);
  assert.match(added.evidence,/目标成员 Worker（TID 22） 3\.000 ms/);
  assert.doesNotMatch(added.evidence,/TID 21|TID 23|基线成员/);

  // A component with no baseline has no baseline_member_contributions field.
  // It must never inherit the whole family's baseline from the parent row.
  signed.function_changes=[{name:'graphics_api_work',role:'blocker',path:'branch',
    member_contributions:peers,baseline_member_contributions:prior,load_parts:changes}];
  const [child]=ctx.displayedFrameRows(pair);
  assert.match(child.evidence,/目标成员 Worker（TID 22） 3\.000 ms/);
  assert.doesNotMatch(child.evidence,/TID 21|TID 23|基线成员/);
}

// The sheet uses the native component membership, including when one side
// contributed below its own single-frame TOP cutoff.
{
  const {issueMembers}=globalThis.PerfSageEvidenceSheet;
  const ids=(r,i)=>issueMembers(r,i).map(m=>[m.thread_id,m.impact_us]);
  const detail={...row,traceBinding:{...row.traceBinding,workerFn:{
    name:'Decode',target_us:2500,baseline_us:50,
    member_contributions:[{...members[1],impact_us:2500}],
    baseline_member_contributions:[{...baseline_members[0],impact_us:50}]}}};
  assert.deepEqual(ids(detail,0),[[22,2500]]);
  assert.deepEqual(ids(detail,1),[[23,50]]);
  const legacy={traceBinding:{worker,workerFn:{name:'Decode',target_us:2500,baseline_us:50}}};
  assert.deepEqual(ids(legacy,0),[]);
  assert.deepEqual(ids(legacy,1),[]);
  const rest={traceBinding:{worker,workerRemainder:{member_contributions:[{...members[0],impact_us:105}]}}};
  assert.deepEqual(ids(rest,0),[[21,105]]);
  assert.deepEqual(ids(rest,1),[]);
  const plain={...peers[0],target_us:4000,baseline_us:0};
  const singleDelta={...row,traceBinding:{part,worker:plain}};
  assert.deepEqual(ids(singleDelta,0),[[21,4000]]);
  assert.deepEqual(ids(singleDelta,1),[]);
  const {window,frame}=side('target',peers);
  frame.frame_attribution.wait_rows={sleep:[peers[0]]};
  const only=project(window,frame,[],{...issue,row:singleDelta},0,true);
  assert.deepEqual(only.relations.map(e=>e.id),['wake21']);
  assert.deepEqual(only.tracks.map(t=>t.thread_id),[10,21]);
  assert.deepEqual(project(window,frame,[],{...issue,row:singleDelta},1,true).relations,[]);
}

// Select an individual worker through its actual wake chain. The direct view
// excludes the upstream wake; unrelated arrows cannot return in either view.
{
  const {window,frame}=side('target',peers);
  window.tracks.push({thread_id:29,thread_key:'29',kind:'state',events:[]});
  window.relations.push(
    {source_id:'target',kind:'wakeup',id:'relay',source_thread:'29',target_thread:'10',source_lines:[29,129]},
    {source_id:'target',kind:'wakeup',id:'upstream',source_thread:'21',target_thread:'29',source_lines:[210,310]});
  frame.frame_attribution.entry_blockers.sleep[0]={...peers[0],
    wake_paths:[[1000,5000,[10,29,29,129],[29,21,210,310]]]};
  const singleRow={root_cause:'UI被Worker阻塞，优先级反转',attribution_group:'sleep',traceBinding:{part,worker:pooled}};
  const selected={row:singleRow,selected:1};
  const view=(m,chain)=>project(window,frame,[],selected,1,false,m,chain);
  assert.deepEqual(view(peers[0]).relations.map(e=>e.id),['relay','upstream']);
  assert.deepEqual(view(peers[0],false).relations.map(e=>e.id),['relay']);
  assert.deepEqual(view(peers[1]).tracks.map(t=>t.thread_id),[10,22]);
  assert.deepEqual(view({...peers[0],incarnation:2}).relations,[]);
  assert.equal(window.relations.length,4);
}

// A local function can be below TOP. Use its own call indices and preserve its
// parent calls, with no generic main/render wake in a non-blocking view.
{
  const {window,frame}=side('target');
  window.tracks[1].thread_role='render';
  window.tracks.push({thread_id:10,thread_key:'10',kind:'slice',events:[
    {id:'parent',name:'draw',start_ms:0,end_ms:8,depth:0},
    {id:'call',name:'decode',start_ms:1,end_ms:5,depth:1,source_call_index:4,parent_event_id:'parent'}
  ]});
  const fn={thread_id:10,role:'main',name:'decode',raw_name:'decode',path:'A'};
  frame.frame_attribution.functions=[{...fn,execution_call_indices:[4],execution_windows_us:[[1000,5000]]}];
  const selected={difference:true,row:{attribution_group:'load',root_cause:'decode',traceBinding:{fn}}};
  const view=project(window,frame,[],selected,1,true);
  assert.deepEqual(view.relations,[]);
  assert.deepEqual(view.tracks.map(t=>t.thread_id),[10,10]);
  assert.deepEqual(view.evidence_events.map(e=>e.id),['call']);
  assert.deepEqual(view.tracks[1].events.map(e=>e.id),['parent','call']);
  assert.deepEqual(project(window,frame,[],selected,1,false).evidence_events,[]);
}
