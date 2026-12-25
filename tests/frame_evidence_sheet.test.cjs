const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
require('../static/frame_evidence_sheet.js');
const {pairing,project,shareURL,impact}=globalThis.PerfSageEvidenceSheet;
const api=globalThis.PerfSageFrameTraceEvidence;
const frames=[{frame_duration_ms:31},{frame_duration_ms:21}];
const item={baseline_match:{matched:true}};
const input={item,frames,side:'target'};
assert.equal(pairing(input).delta,null);
assert.equal(pairing({...input,comparison:{status:'measured',duration_us:9876}}).delta,9.876);
assert.deepEqual(pairing({...input,side:'baseline'}).labels,['基线','目标']);
for(const changes of [{candidate:true},{comparison:{status:'trace_truncated'}},{comparison:{window_basis_changed:true}},
  {frames:[frames[0]]},{item:{...item,matching_review:{decision:'reference_only'}}},
  {item:{baseline_match:{matched:true,reference_only:true}}},
  {item:{baseline_match:{matched:true,codrax_context:{baseline_frame_confirmed:false}}}}]){
  assert.equal(pairing({...input,...changes}).delta,null);
}
const w={start_ns:1000000,source_id:'trace',duration_ms:25,tracks:[
  {thread_id:123,thread_key:'123',kind:'slice',thread_name:'main',events:[
    {id:'x',name:'draw',start_ms:0,end_ms:5,depth:0,source_call_index:1},
    {id:'y',name:'draw',start_ms:10,end_ms:14,depth:0,source_call_index:2}]}],
  evidence_events:[{id:'x',rank:1,label:'渲染高负载'},{id:'y',rank:3,label:'绘制高负载'}]};
const issue={name:'绘制高负载',rank:'3',selected:0};
const selected=project(w,{},null,issue,0,true);
assert.deepEqual(selected.evidence_events.map(e=>e.id),['y']);
assert.equal(w.evidence_events.length,2);
assert.equal(project(w,{},null,issue,1,false),null);
assert.equal(project(w,{},null,issue,1,true),null);
assert.deepEqual(project(w,{},null,{...issue,difference:true},0,true).evidence_events,[]);
const binderIssue={name:'transact被binder阻塞，CPU调度延迟',description:'binder:9_0：累计阻塞贡献 1.50 ms，覆盖 1 段 Sleep',rank:1,selected:0};
const binderFrame={analysis_results:[{rank:1,root_cause:binderIssue.name,root_cause_id:'cpu_scheduling_delay',
  root_cause_scope:'blocking_dependency',thread_id:11,root_cause_thread_id:22}]};
const edge={source_id:'a',kind:'wakeup',id:'edge',source_thread:'22',target_thread:'11',
  source_event_id:'owner',target_event_id:'wait',source_anchor_status:'observed',target_anchor_status:'observed',target_ms:8};
const binder={coverage_complete:true,source_id:'a',relations:[edge],evidence_relation_marks:[{...edge,rank:1,label:binderIssue.name}],
  tracks:[
    {kind:'state',thread_id:11,thread_role:'main',events:[{id:'wait',start_ms:2,end_ms:8,name:'Sleep'}]},
    {kind:'slice',thread_id:11,thread_role:'main',events:[{id:'call',start_ms:1,end_ms:9,name:'transact[x]'}]},
    {kind:'state',thread_id:22,events:[{id:'r',start_ms:1,end_ms:3.5,name:'Runnable'},
      {id:'owner',start_ms:3.5,end_ms:8.2,name:'Running'},{id:'later',start_ms:8.2,end_ms:9,name:'Runnable'}]}
  ]};
const showBinder=(data)=>project(data,binderFrame,null,binderIssue,0,false);
const markedBinder=showBinder(binder);
assert.deepEqual(markedBinder.evidence_events.map(m=>m.id),['call','wait','r']);
assert.deepEqual(markedBinder.evidence_events[2].ranges,[{start_ms:2,end_ms:3.5}]);
assert.equal(markedBinder.binder.call,'8.000 ms');
assert.equal(markedBinder.binder.sleep,'6.000 ms');
assert.equal(binder.evidence_events,undefined);
for(const changed of [{coverage_complete:false},{relations:[{...edge,source_id:'b'}]},
  {relations:[{...edge,target_event_id:'other'}]},{evidence_relation_marks:[]}]){
  assert.equal(showBinder({...binder,...changed}).binder,undefined);
}
const frame={frame_attribution:{source_id:'trace'}};
const row={attribution_group:'load',root_cause:'绘制高负载',traceBinding:{fn:{
  role:'main',name:'draw',thread_id:123,execution_call_indices:[2],execution_windows_us:[[11000,15000]]}}};
const diff={...issue,difference:true,row:{traceBinding:{fn:{name:'draw',role:'main'}}}};
const other=project(w,frame,[row],diff,1,true);
assert.deepEqual(other.evidence_events.map(e=>e.id),['y']);
const namedRow=raw_name=>({...row,traceBinding:{fn:{...row.traceBinding.fn,raw_name}}});
assert.deepEqual(project(w,frame,[namedRow('draw')],diff,1,true).evidence_events.map(e=>e.id),['y']);
assert.deepEqual(project(w,frame,[namedRow('other')],diff,1,true).evidence_events,[]);
assert.equal(project(w,frame,[row,row],diff,1,true).evidence_events.length,0);
assert.equal(project(w,frame,[row],diff,1,false).evidence_events.length,0);
const full=api.sheetView(selected,50);
assert.match(full,/50.00 ms/);
assert.match(full,/data-spot=/);
assert.match(full,/data-frame-trace-evidence-range="y"/);
assert.doesNotMatch(full,/data-frame-trace-evidence-range="x"/);
assert.match(api.sheetView(selected,8,{start_ms:8,end_ms:16}),/16.00 ms/);
assert.equal(w.tracks[0].events[1].start_ms,10);
assert.doesNotMatch(api.renderEvidence({target:w},'target'),/data-spot=/);
const locator={issue_side:'baseline',issue_index:2,issue_key:'sample',section:'guest'};
const state={button:3,name:'测量高负载',candidate:1,note:'A&B # 调用'};
const link=new URL(shareURL('https://workbench.test/api/online?load_id=local&sheet_artifact=abc&sheet_revision=v2#frame',locator,state));
assert.equal(link.pathname,'/reports/abc');
assert.equal(link.search,'');
const params=new URLSearchParams(link.hash.slice(1));
assert.equal(params.get('revision'),'v2');
assert.deepEqual(JSON.parse(params.get('sheet')),state);
assert.equal(params.get('issue_side'),'baseline');
assert.equal(new URL(shareURL('file:///G:/report.html?app_platform=guest#frame',locator,state)).search,'?app_platform=guest');
const sample=(id,app,op,causes)=>({frame_key:id,app_name:app,atom_scene_operation:op,
  test_scene_name:app+'_容器重启后冷启动_DH',rows:causes.map(root_cause=>({root_cause}))});
const a=sample(1,'甲','启动',['慢','慢']);
const b=sample(2,'甲','退出',['快','慢']);
const c=sample(3,'乙','启动',['慢']);
const stats=(cards,first=false)=>impact(cards,a,'慢','target',first,false,c=>c.rows,x=>x,c=>c.frame_key);
assert.match(stats([a,a,b]).summary,/2 帧中有 2 帧.*另涉及 1 个操作.*未覆盖其他应用/);
assert.match(stats([a,b,c],true).summary,/3 帧中有 2 帧.*其他 1 个应用/);
assert.equal(stats([a,b,c]).details.length,3);
assert.deepEqual(stats([a,b,c]).apps.map(row=>[row.name,row.count]),[['甲',2],['乙',1]]);
assert.match(stats([a,b,c]).line,/2 个应用.*3 个操作.*3 帧/);
assert.match(stats([a,b,c]).summary,/退出 1 帧.*乙 · 启动 · 容器重启后冷启动 1 帧.*其他 1 个应用.*乙/);
assert.equal(stats([a,{...a,frame_key:4,app_name:'launcher'}]).details.length,1);
assert.match(stats([]).summary,/缺少/);
const {handoff}=globalThis.PerfSageEvidenceSheet;
const pairInput={...input,initial:'绘制高负载',issue:{...issue,description:'draw：排他 Running 4 ms，调用 2 次，影响时长 3.5 ms'},impact:stats([a]),
  frames:frames.map((frame,i)=>({...frame,vsync_id:i+1}))};
const brief=handoff(pairInput,[w,null],false);
const cold=handoff({...pairInput,item:{...item,...a,frame_application_label:'应用未识别',app_name:'launcher',
  atom_scene_operation:a.test_scene_name+'—采集后段（构造）'}},[w,null],false);
assert.deepEqual(cold.fields,[['测试应用','甲'],['操作','容器重启后冷启动'],['问题',cold.title]]);
assert.match(cold.message,/测试应用　甲.*操作　容器重启后冷启动.*问题　/);
assert.doesNotMatch(cold.message,/采集阶段|采集后段/);
const legacy={...a,app_name:'.ugc.aweme.lite',test_scene_name:'抖音极速版_容器重启后冷启动',atom_scene_operation:''};
const legacyStats=impact([legacy],legacy,'慢','target',false,false,c=>c.rows,x=>x,c=>c.frame_key);
assert.match(legacyStats.line,/1 个操作.*当前操作 1 帧/);
assert.deepEqual(legacyStats.apps,[{name:'抖音极速版',operations:['容器重启后冷启动（1 帧）'],count:1}]);
const start={...a,atom_scene_operation:'启动过程（构造）'};
const later={...a,frame_key:6,atom_scene_operation:a.test_scene_name+'—采集后段（构造）'};
const grouped=impact([start,later,b],start,'慢','target',false,false,c=>c.rows,x=>x,c=>c.frame_key);
assert.match(grouped.summary,/当前操作占 2 帧，另涉及 1 个操作/);
assert.doesNotMatch([grouped.summary,...grouped.details].join(' '),/采集阶段|采集后段|启动过程/);
const ordinary=handoff({...pairInput,item:{...item,app_name:'com.demo',test_scene_name:'首页',atom_scene_operation:'首页—滑动列表'}},[w,null],false);
assert.match(ordinary.message,/应用　com.demo.*操作　滑动列表.*问题　.+\n目标版本　未记录\n用例　首页/);
assert.equal(brief.title,issue.name);
assert.equal(brief.detail,pairInput.issue.description);
assert.doesNotMatch(brief.message,/基线|多用|同名标记/);
const difference={...issue,difference:true,name:'高负载·draw负载增加',description:'影响时长 +1.200 ms，基线 2.300 ms → 目标 3.500 ms'};
const compared=handoff({...pairInput,issue:difference},[w,w],true);
assert.equal(compared.title,difference.name);
assert.equal(compared.detail,difference.description);
assert.ok(compared.message.includes(difference.description));
assert.doesNotMatch(compared.message,/10.000 ms|第 1 次/);
const unavailable=handoff({...pairInput,issue:{...difference,description:''}},[w,w],true);
assert.equal(unavailable.detail,'');
assert.equal(unavailable.title,difference.name);
const lockText='锁等待：InternTable lock；实测阻塞并集 24.38 ms；7 个片段；点位墙钟 24.63 ms（不作为阻塞影响）';
const lock=handoff({...pairInput,issue:{...issue,name:'ART 锁等待',description:lockText}},[w,null],false);
assert.equal(lock.title,'ART 锁等待');
assert.equal(lock.detail,lockText);
const single=handoff(pairInput,[w,null],false,null,'自定义标题','补充影响');
assert.equal(single.title,'自定义标题');
assert.equal(single.note,'补充影响');
assert.equal(single.positions.length,1);
assert.match(single.message,/原结论　绘制高负载/);
console.log('Evidence sheet: saved rows, scope, side-specific marks and immutable inputs passed');
