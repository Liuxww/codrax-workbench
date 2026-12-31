const test=require('node:test');
const assert=require('node:assert/strict');
require('../static/replay_artwork.js');
require('../static/user_operation_replay.js');
const {buildCase,timeline}=globalThis.PerfSageReplay;
const {phoneStateAt,pageOffset,illustratedPage,pageComparison,pageAt}=globalThis.PerfSageReplay;

test('load is pending until a display witness, and unknown components use neutral content',()=>{
  const events=[[5,'route_load','harmony',{component:'HalfPage60'},'owner',3],
    [8,'ability_resume','harmony',{},'owner',4],[10,'page_show','harmony',{},'owner',5],
    [20,'node_update','harmony',{component:'WechatAppPage'},'owner',6],
    [25,'node_update','harmony',{component:'WePageWrapper'},'owner',7]];
  const build=events=>timeline({run:{side:'target'},cards:[],raw:{events,gestures:[],platform:'harmony',
    start_ns:0,end_ns:1e6,frames:'0,11;'}});
  const t=build(events);
  assert.equal(pageAt(t.visual,9),undefined);
  assert.equal(pageAt(t.visual,10).component,'HalfPage60');
  assert.equal(illustratedPage(null,pageAt(t.visual,10)).kind,'neutral');
  assert.equal(pageAt(t.visual,25).component,'HalfPage60');
  assert.equal(t.visual.clues.at(-1)[1].name,'WePageWrapper');
  assert.equal(t.fidelity.pageLevel,'已确认');
  assert.equal(build(events.slice(0,2)).fidelity.pageLevel,'有线索');
  assert.equal(build(events.slice(3)).visual.pages.at(-1)[1].component,'');
  assert.equal(build(events.slice(3)).fidelity.pageLevel,'有线索');
});

test('a correlated unidentified app surface releases stale desktop coverage without claiming an app',()=>{
  const events=[[1,'surface_focus','harmony',{scene:'SCBDesktop'},'context'],
    [5,'surface_focus','harmony',{scene:'AppWindow',node:'9',focus_line:44},'context'],
    [8,'node_update','harmony',{component:'ReaderPage'},'owner']];
  const t=timeline({cards:[],run:{side:'target'},raw:{events,gestures:[],platform:'harmony',
    start_ns:0,end_ns:1e6,application_identity:{basis:'short_name',name:'.tencent.wechat'}}});
  assert.equal(t.visual.coveredAt(2),true);
  assert.equal(t.visual.coveredAt(6),false);
  assert.equal(t.fidelity.appResolved,false);
  assert.equal(t.fidelity.pageLevel,'有线索');
  assert.equal(phoneStateAt(t,9).foreground,undefined);
});

test('node transforms retain independent producers and parent edges on reverse seeks',()=>{
  const {nodeAt}=globalThis.PerfSageReplay;
  const events=[[0,'bounds','harmony',{width:400,height:800,node_id:5},'owner'],
    [2,'render_task','harmony',{node_id:6,parent_id:5,component:'Image'},'owner'],
    [3,'translate','harmony',{node_id:6,to:[8,12],tag:'Image'},'owner'],
    [4,'scale','harmony',{node_id:5,to:[.5,.5],tag:'Column'},'owner'],
    [5,'translate','harmony',{node_id:6,to:[50,60],producer:2},'context'],
    [6,'scale','harmony',{node_id:6,to:[0,0],producer:3},'context'],
    [7,'bounds','harmony',{width:0,height:100,node_id:7},'owner']];
  const t=timeline({cards:[],run:{side:'target'},raw:{events,gestures:[],platform:'harmony',start_ns:0,end_ns:1e6}});
  const geo=t.visual.geometry;
  assert.equal(nodeAt(geo,'harmony/owner/6',1),undefined);
  assert.equal(nodeAt(geo,'harmony/owner/6',6).x,4);
  assert.equal(nodeAt(geo,'harmony/2/6',6).y,60);
  assert.equal(nodeAt(geo,'harmony/3/6',6).sx,0);
  assert.equal(nodeAt(geo,'harmony/owner/6',3).y,12);
  assert.equal(t.fidelity.geometryMapped,5);
  assert.equal(t.fidelity.geometryTotal,6);
});

test('fractional scroll commands work with zero touches without guessed coasting',()=>{
  const events=[[0,'bounds','harmony',{width:164,height:340,node_id:1},'owner'],
    [1,'active_range','harmony',{first:5,last:9,parent_id:1},'owner'],
    [10,'scroll_by','harmony',{offset:23,node_id:1},'owner'],
    [25,'scroll_by','harmony',{offset:-11.5,node_id:1},'owner']];
  const t=timeline({cards:[],run:{side:'target'},raw:{events,gestures:[],platform:'harmony',start_ns:0,end_ns:1e6,frames:'0,20;'}});
  const pos=at=>pageOffset(t.visual,pageAt(t.visual,at),at).rows;
  assert.equal(pos(100),.25);assert.equal(pos(10),.5);assert.equal(pos(9),0);
  assert.equal(t.visual.travel.length,0);
  assert.equal(t.fidelity.framePercent,75);
  assert.equal(t.fidelity.gesturePercent,null);
});

test('a hide for the outgoing page does not cancel the pending destination',()=>{
  const show=[18,'page_show','harmony',{},'owner'];
  const events=[[0,'router_page','harmony',{component:'HomePage'},'owner'],
    [10,'route_load','harmony',{component:'HalfPage60'},'owner'],
    [15,'page_hide','harmony',{},'owner'],show];
  const [t]=scriptTracks('org.sample',['查看'],{0:{events}});
  assert.equal(pageAt(t.visual,16).component,'HomePage');
  assert.equal(pageAt(t.visual,18).component,'HalfPage60');
  const [stopped]=scriptTracks('org.sample',['查看'],{0:{events:[...events.slice(0,2),
    [15,'ability_stop','harmony',{},'owner'],show]}});
  assert.equal(pageAt(stopped.visual,18),null);
});

test('dispatch coordinates determine turn direction and a window loss ends the sequence',()=>{
  const name='com.ss.android.ugc.aweme';
  for(const platform of ['guest','android']){
    const focus=(t,state)=>[t,'input_focus',platform,{window_key:1,state,package:name},'context'];
    const dispatch=(t,action,x,y)=>[t,'input_dispatch',platform,{window_key:1,app_channel:1,action,x,y},'context'];
    const track=(x,y,extra=[])=>scriptTracks(name,['浏览'],{0:{platform,application_identity:{name,basis:'observed'},
      events:[[0,'bounds',platform,{width:100,height:200},'context'],focus(1,'true'),
        dispatch(10,'DOWN',20,20),...extra,dispatch(50,'MOVE',x,y),dispatch(100,'UP',x,y)]}})[0];
    const down=track(20,180);
    assert.deepEqual(down.visual.motion.turns.map(([,g])=>g.step),[-1]);
    assert.equal(down.visual.contacts.length,0);
    assert.equal(track(90,21).visual.motion.turns.length,0);
    assert.equal(track(20,22).visual.gestureHints[0][1].type,'tap');
    assert.equal(track(20,22).visual.motion.turns.length,0);
    const lost=track(20,180,[focus(30,'false')]);
    assert.deepEqual(lost.visual.inputs.map(e=>e[5].action),['DOWN']);
    assert.equal(lost.visual.motion.turns.length,0);
    assert.equal(track(20,180,[focus(30,'false'),focus(40,'true')]).visual.motion.turns.length,0);
  }
});

test('dispatcher hints require matching recipients and never create finger samples or anchors',()=>{
  const pkg='org.sample';
  const focus=[0,'input_focus','android',{package:pkg,state:'true',window_key:2},'context'];
  const dispatch=(at,action,y,id=2)=>[at,'input_dispatch','android',{app_channel:1,window_key:id,action,x:30,y},'context'];
  const build=events=>timeline({cards:[],run:{side:'target'},raw:{events,application_identity:{name:pkg,basis:'observed'},
    gestures:[],platform:'android',start_ns:0,end_ns:1e6}});
  const a=dispatch(10,'DOWN',100),b=dispatch(30,'UP',10);
  const track=build([focus,a,dispatch(20,'MOVE',50),b]);
  assert.equal(track.visual.gestureHints[0][1].type,'drag');
  assert.equal(track.visual.contacts.length,0);
  assert.equal(track.fidelity.gestureLinked,0);
  assert.equal(build([focus,a,dispatch(30,'UP',10,3)]).visual.gestureHints.length,0);
  assert.equal(build([focus,a,dispatch(30,'CANCEL',30)]).visual.gestureHints.length,0);
  assert.equal(build([focus,a,dispatch(20,'UP',100)]).visual.gestureHints[0][1].type,'tap');
  const click=build([[1,'system_interaction','android',{scene:'ACE_CLICK'},'owner']]);
  assert.equal(click.visual.gestureHints[0][1].coords.length,0);
});

test('a same-case cross-capture checkpoint carries only a labelled page reference',()=>{
  const raw={test_scene_name:'flow',side:'target',execution_id:8,source_id:'a',thread_id:1,platform:'harmony',
    application_identity:{name:'org.sample',basis:'observed'},operation_index:1,atom_scene_operation:'a',
    start_ns:0,end_ns:1000000,gestures:[],events:[[1,'router_page','harmony',{component:'MapPage'},'owner'],
      [2,'active_range','harmony',{first:4,last:7},'owner']]};
  const next={...raw,operation_index:2,source_id:'b',atom_scene_operation:'b',events:[]};
  const play=patch=>timeline(buildCase({frame:{user_operation_replays:[raw,{...next,...patch}]}},'flow')
    .runs.flatMap(r=>r.operations).find(o=>o.name==='b'));
  const t=play({});
  assert.equal(t.visual.discontinuous,true);
  assert.equal(pageAt(t.visual,0).component,'MapPage');
  assert.equal(pageAt(t.visual,0).reference,true);
  assert.equal(pageAt(t.visual,0).range,undefined);
  assert.equal(t.fidelity.pageLevel,'无');
  assert.equal(pageAt(play({execution_id:9}).visual,0),undefined);
  const context=play({page_context:[[-50,'route_load','harmony',{component:'LoginPage'},'source']],
    events:[[3,'page_show','harmony',{},'owner']]});
  assert.equal(pageAt(context.visual,3).component,'LoginPage');
  assert.equal(context.start,0);
});

test('offline replay audit flags a brief return to the launcher at the event boundary',()=>{
  const audit=require('../tools/audit_user_replay.cjs');
  const raw={source_id:'s',test_scene_name:'case',execution_id:4,side:'target',thread_id:2,platform:'harmony',
    gestures:[],app_name:'app',start_ns:0,end_ns:1000000000,operation_index:1,atom_scene_operation:'open',events:[]};
  assert.throws(()=>audit([]),/No user_operation_replays/);
  assert.deepEqual(audit([raw]).issues,[]);
  raw.events=[[500000,'surface_focus','harmony',{scene:'SCBDesktop'},'context'],
    [530000,'ability_resume','harmony',{},'owner']];
  assert.deepEqual(audit([raw]).issues.map(x=>[x.reason,x.us]),[['check_short_transition',500000]]);
});

test('stopped activity resumes its own controls and position until recreation or destruction',()=>{
  for(const platform of ['guest','android']){
    const e=(t,k,component)=>[t,k,platform,{component},'owner'];
    const events=[e(0,'performResume','pkg.A'),e(2,'view_type','SongListView'),
      e(3,'performStop','pkg.A'),e(4,'performResume','pkg.A'),e(5,'activity_intent'),
      e(6,'performResume','pkg.B'),e(7,'activity_destroy','pkg.A'),e(8,'performResume','pkg.A'),
      e(9,'view_type','MapView'),e(10,'activity_create','A'),e(11,'performResume','pkg.A')];
    const v=timeline({run:{side:'target'},cards:[],raw:{platform,events,gestures:[]}}).visual;
    assert.equal(pageAt(v,3),null);
    assert.equal(pageAt(v,5).kind,'music');
    assert.equal(pageAt(v,8).kind,'list');
    assert.equal(pageAt(v,11).kind,'list');
  }
});

test('modal and input focus are bound to owner, page and node across operation boundaries',()=>{
  const e=(t,k,node_id,scope='owner')=>[t,k,'harmony',{node_id},scope];
  const raw={platform:'harmony',source_id:'s',side:'target',test_scene_name:'flow',execution_id:2,
    operation_index:1,atom_scene_operation:'a',app_name:'app',thread_id:6,start_ns:0,end_ns:1000000,
    gestures:[],events:[[0,'router_main','harmony',{component:'Main'},'owner'],
    e(1,'modal_visible',0,'context'),e(2,'field_focus',7),e(3,'custom_keyboard_close',8),
    e(4,'custom_keyboard_close',7),e(5,'modal_visible'),e(6,'node_update')]};
  const next={...raw,operation_index:2,atom_scene_operation:'b',start_ns:raw.end_ns,end_ns:2000000,
    events:[e(10,'modal_removed'),e(11,'field_focus',1),[12,'router_page','harmony',{component:'Detail',from:'Main'},'owner']]};
  const [a,b]=buildCase({frame:{user_operation_replays:[raw,next]}},'flow').runs[0].operations.map(x=>timeline(x).visual);
  assert.ok(!pageAt(a,1).modal);
  assert.equal(pageAt(a,3).field,7);
  assert.equal(pageAt(a,4).field,undefined);
  assert.ok(pageAt(b,0).modal);
  assert.ok(!pageAt(b,10).modal);
  assert.equal(pageAt(b,12).field,undefined);
});

test('batch metrics separate listener callbacks from gestures and flag brief route reversals',()=>{
  const audit=require('../tools/audit_user_replay.cjs');
  const raw={platform:'guest',source_id:'s',side:'target',test_scene_name:'flow',execution_id:1,
    operation_index:1,atom_scene_operation:'a',app_name:'app',thread_id:6,start_ns:0,end_ns:1000000000,
    gestures:[],events:[[0,'performResume','guest',{component:'A'},'owner'],
    [50000,'touch_listener','guest',{component:'EditText',event_id:7},'owner'],
    [60000,'performResume','guest',{component:'B'},'owner'],
    [70000,'performResume','guest',{component:'A'},'owner']]};
  const report=audit([raw,{...raw,test_scene_name:'other',events:[[1,'text_click','host',{node_id:1},'owner']]}]);
  assert.equal(report.operations,2);
  assert.equal(report.coverage.touchTarget,1);
  assert.equal(report.coverage.gesture,0);
  assert.equal(report.paired,0);
  assert.equal(report.passPercent,50);
  assert.deepEqual(report.reasons,{check_short_route:1});
  assert.equal(report.issues[0].scene,'flow');
  assert.equal(report.issues[0].us,60000);
});

test('independent floating and PiP modes survive an adjacent cut and end by session ID',()=>{
  const event=(at,scene,window_id,rect)=>[at,'system_interaction','harmony',{scene,window_id,rect},rect?'context':'owner'];
  const a={source_id:'s',test_scene_name:'case',execution_id:4,side:'target',thread_id:2,platform:'harmony',
    rs_surfaces:[['display',1,[[0,0,0,500,1000,1000]]]],gestures:[],app_name:'app',
    start_ns:0,end_ns:1000000000,operation_index:1,atom_scene_operation:'open',
    events:[event(10,'WMS_FLOATING',7),event(20,'WMS_DRAG_BOUNDS',7,[20,30,200,300]),
      event(30,'WMS_PIP',9),event(40,'WMS_KEYBOARD_BOUNDS',77,[0,800,500,200])]};
  const b={...a,start_ns:a.end_ns,end_ns:2000000000,operation_index:2,atom_scene_operation:'close',
    events:[event(100,'WMS_FULLSCREEN',7),event(200,'WMS_SPLIT',9),event(300,'WMS_FULLSCREEN',9)]};
  const cuts=patch=>buildCase({frame:{user_operation_replays:[a,{...b,...patch}]}},'case').runs[0].operations;
  const [one,two]=cuts({});
  const at=t=>phoneStateAt(timeline(two),t).floating.map(x=>x.panel.view);
  assert.deepEqual(at(400),[]);
  assert.deepEqual(at(201),['split']);
  assert.deepEqual(at(150),['pip']);
  assert.deepEqual(at(0),['window','pip']);
  assert.equal(phoneStateAt(timeline(two),0).floating[0].measured[1],20);
  assert.equal(phoneStateAt(timeline(one),900000).floating.length,2);
  assert.equal(phoneStateAt(timeline(cuts({thread_id:3})[1]),0).floating.length,0);
});

test('three paired swipes advance the simulated feed, not the desktop, and restore on multi-level return',()=>{
  for(const platform of ['guest','android','harmony']){
    const route=(at,component,from)=>[at,'router_page',platform,{component,from},'owner'];
    const times=[100000,500000,900000];
    const gestures=times.map(t=>['complete',platform,[[t,250,850],[t+150000,250,150]]]);
    const events=[route(0,'Main'),...times.map(t=>[t+50000,'animation_start',platform,{scene:'APP_SWIPER_SCROLL'},'owner']),
      route(1300000,'LiveRoomPage','Main'),route(1400000,'SearchPage','LiveRoomPage'),route(1500000,'Main','SearchPage')];
    const raw={source_id:'s',test_scene_name:'case',execution_id:5,side:'target',thread_id:2,platform,
      rs_surfaces:[['display',1,[[0,0,0,500,1000,1000]]]],gestures,events,app_name:'抖音',
      start_ns:0,end_ns:1800000000,operation_index:1,atom_scene_operation:'browse'};
    const next={...raw,events:[],gestures:[],operation_index:2,atom_scene_operation:'next',start_ns:raw.end_ns,end_ns:2000000000};
    const ops=buildCase({frame:{user_operation_replays:[raw,next]}},'case').runs[0].operations;
    const after=timeline(ops[1]),track=timeline(ops[0]);
    const pos=(t,x=track)=>pageOffset(x.visual,phoneStateAt(x,t).pageState,t);
    assert.equal(pos(0,after).clip,3);
    assert.equal(pos(1510000).clip,3);
    assert.equal(pos(1350000).clip,0);
    assert.equal(illustratedPage(track.visual.profile,phoneStateAt(track,1350000).pageState).live,true);
    assert.ok(phoneStateAt(track,1450000).pageState.search);
    assert.equal(pos(1510000).rows,pos(1250000).rows);
    assert.deepEqual([1250000,850000,450000,0].map(t=>pos(t).clip),[3,2,1,0]);
    assert.ok(pos(175000).clip>0&&pos(175000).clip<1);
  }
});

test('the same observed route keeps independent layout hints and phase anchors',()=>{
  const profile=globalThis.PerfSageArtwork.lookup('微信');
  const raw={component:'DetailPage',kind:'list'};
  const other={...raw,kind:'chat',feature:'MessageList',line:33};
  assert.equal(illustratedPage(profile,other).kind,'chat');
  assert.equal(illustratedPage(profile,raw,new Map([['DetailPage','chat']])).kind,'neutral');
  const lane=(at,from)=>({end:1000,visual:{platform:'android',contacts:[],signals:[
    [at,'router_page',null,null,'android',{component:'Detail',from},'owner']]}});
  assert.equal(phaseGuide(lane(50,'a'),lane(150,'a'))[1].shared,150);
  assert.equal(phaseGuide(lane(50,'a'),lane(150,'b')).length,1);
});

test('Harmony phase alignment keeps same-named destinations on distinct paths separate',()=>{
  const lane=(route_key,from_key)=>({end:1000,events:[
    [100,'nav_destination',null,null,'harmony',{component:'Detail',from:'Home',route_key,from_key},'owner']]});
  assert.equal(phaseGuide(lane('a','b'),lane('a','b')).length,2);
  assert.equal(phaseGuide(lane('a','b'),lane('a','c')).length,1);
  assert.equal(phaseGuide(lane('a','b'),lane('c','b')).length,1);
});

test('page comparison follows only its bound producer and capture in both directions',()=>{
  const clock={source_id:'B',thread_id:11,start_ns:0,end_ns:500000000};
  const page_evidence={routes:[],features:[]};
  const comparison={status:'unknown',peer:clock,target_only:[],baseline_only:[]};
  const target={run:{side:'target'},raw:{page_evidence,page_comparison:comparison}};
  const baseline={run:{side:'baseline'},raw:{...clock,page_evidence}};
  assert.equal(pageComparison(target,baseline),comparison);
  assert.equal(pageComparison(baseline,target),comparison);
  for(const patch of [{source_id:'next'},{thread_id:22},{start_ns:12},{end_ns:300000000},{page_evidence:null}]){
    const other={...baseline,raw:{...baseline.raw,...patch}};
    assert.equal(pageComparison(target,other),undefined);
    assert.equal(pageComparison(other,target),undefined);
  }
  assert.equal(pageComparison({...target,stepOnly:true},baseline),undefined);
  assert.equal(pageComparison(target,{...baseline,stepOnly:true}),undefined);
  assert.equal(pageComparison({...target,raw:{}},baseline),undefined);
  assert.equal(pageComparison(target,undefined),undefined);
});

test('17 source occurrences yield 11 steps, keeping alternate frame clocks and repeated names',()=>{
  const scene='Case',side='target',execution_id='7',full='com.huawei.hmos.photos';
  const steps=Array.from({length:11},(_,i)=>[i+1,'Tap']);
  const coverage={test_case_name:scene,side,test_case_execution_id:execution_id,operation_sequence:steps};
  const raws=['B','A'].flatMap(source_id=>steps.slice(0,source_id==='B'?6:11).map(([operation_index,atom_scene_operation])=>({
    test_scene_name:scene,side,execution_id,source_id,operation_index,atom_scene_operation,
    thread_id:1,app_name:source_id==='A'?full:full.slice(-15),frames:'1,2;'.repeat(source_id==='B'?3:2)
  })));
  const card={test_scene_name:scene,atom_scene_operation:'Tap',operation_ordinal:2,replay_clock:{source_id:'B'}};
  const lane={execution_id,operation_ordinal:2,target:{source_id:'B',thread_id:1,frames:3}};
  const overview={operation_execution_coverage:{operation_index_coverage:['A','B'].map(s=>({...coverage,source_ids:[s]}))},
    operation_comparison:{rows:[{test_scene_name:scene,atom_scene_operation:'Tap',app_name:'Desktop',operation_alignment:[lane,lane,{...lane,operation_ordinal:null}]}]}};
  const {runs,owners}=buildCase({overview,frame:{user_operation_replays:raws,items:[card]}},scene);
  assert.equal(runs.length,1);
  assert.equal(runs[0].primarySource,'A');
  assert.equal(runs[0].operations.length,11);
  assert.equal(runs[0].operations[1].candidates.length,2);
  assert.equal(runs[0].operations[1].source,'A');
  assert.equal(runs[0].operations[1].cards.length,0);
  assert.equal(owners.get(card).op.raw.source_id,'B');
  assert.equal(owners.get(card).op.track,lane.target);
});

test('catalogue suffixes only decorate unresolved comm, never override a conflict',()=>{
  const {forOperation,lookup}=globalThis.PerfSageArtwork;
  for(const pkg of ['com.huawei.hmos.photos','com.xiaomi.smarthome','com.ss.android.ugc.aweme','com.ss.android.ugc.aweme.lite','com.tencent.qqmusic.activity']){
    const name=pkg.slice(-15);
    assert.equal(lookup(name),undefined);
    assert.equal(forOperation({app_name:name}),lookup(pkg));
    assert.equal(forOperation(undefined,name),undefined);
    assert.equal(forOperation({app_name:name,application_identity:{name:'',basis:'ambiguous'}}),undefined);
    assert.equal(forOperation({application_identity:{name,basis:'short_name'}}),lookup(pkg));
    assert.equal(forOperation({application_identity:{name:name.slice(1),basis:'short_name'}}),undefined);
    assert.equal(forOperation({app_name:pkg,application_identity:{name:'',basis:'conflict'}},pkg),undefined);
  }
});

test('direct seeks restore a route and its list only across adjacent cuts of one execution',()=>{
  const {pageAt}=globalThis.PerfSageReplay;
  const route=(at,component,from)=>[at,'router_page','harmony',{component,from},'owner'];
  const first={test_scene_name:'scenario',execution_id:7,source_id:'s',thread_id:31,app_name:'app',
    platform:'harmony',side:'target',operation_index:1,atom_scene_operation:'a',gestures:[],
    start_ns:0,end_ns:100000,events:[route(1,'Home'),[2,'active_range','harmony',{first:3,last:6},'owner'],
      route(50,'Detail','Home')]};
  const next={...first,operation_index:2,atom_scene_operation:'b',start_ns:100000,end_ns:200000,
    prelude_start_us:-50,events:[route(-10,'Stale'),route(20,'Home','Detail')]};
  const ops=patch=>buildCase({frame:{user_operation_replays:[first,{...next,...patch}]}},'scenario')
    .runs.flatMap(r=>r.operations);
  const [a,b]=ops({});
  const t=timeline(b);
  assert.equal(t.start,0);
  assert.equal(pageAt(t.visual,20).range.first,3);
  assert.equal(pageAt(t.visual,0).component,'Detail');
  assert.equal(pageAt(t.visual,0).inherited,true);
  assert.equal(pageAt(timeline(a).visual,80).component,'Detail');
  assert.equal(timeline(b),t);
  for(const patch of [{start_ns:100001},{start_ns:99999},{source_id:'other'},{execution_id:8},
    {thread_id:32},{operation_index:3},{platform:'guest'},{app_name:'other'},{side:'baseline'}]){
    const other=ops(patch).find(o=>o.name==='b');
    assert.equal(other.previous,undefined);
    assert.equal(pageAt(timeline(other).visual,20)?.range,undefined);
  }
  assert.equal(pageAt(timeline(ops({events:[route(20,'Home','Unknown')]})[1]).visual,20).range,undefined);
});

test('device continuity survives app changes without transferring app controls or inventing input',()=>{
  const base={test_scene_name:'case',source_id:'capture',execution_id:'run',platform:'harmony',
    side:'target',gestures:[],rs_surfaces:[['display','screen',[[0,0,0,500,1000,1000]]]]};
  const a={...base,operation_index:1,atom_scene_operation:'a',app_name:'appA',thread_id:10,
    start_ns:0,end_ns:1000000,events:[[0,'router_page','harmony',{component:'ChatPage'},'owner'],
      [1,'surface_focus','harmony',{scene:'SCBDesktop'},'context'],
      [2,'animation_start','harmony',{scene:'APP_SWIPER_SCROLL'},'context']],
    rs_surfaces:[...base.rs_surfaces,['card','tile',[[10,-450,200,100,200,1000],[950,50,200,100,200,1000]]]]};
  const b={...base,operation_index:2,atom_scene_operation:'b',app_name:'launcher',thread_id:null,
    stage_basis:'system_events',start_ns:a.end_ns,end_ns:2000000,
    events:[[55,'system_interaction','harmony',{scene:'ENTER_RECENT'},'context']]};
  const c={...b,operation_index:3,atom_scene_operation:'c',app_name:'appB',
    start_ns:b.end_ns,end_ns:3000000,events:[[50,'animation_start','harmony',
      {scene:'LAUNCHER_APP_LAUNCH_FROM_RECENT'},'context']],
    rs_surfaces:[...base.rs_surfaces,['window','task',[[80,50,200,320,600,1000],[950,0,0,500,1000,1000]]]]};
  const ops=buildCase({frame:{user_operation_replays:[a,b,c]}},'case').runs[0].operations;
  const last=timeline(ops[2]),mid=timeline(ops[1]);
  assert.equal(mid.visual.desktopPage,-1);
  assert.deepEqual(mid.visual.focus,[[-Infinity,true]]);
  assert.equal(mid.visual.desktopCards.length,1);
  assert.equal(mid.visual.pages.length,0);
  assert.equal(mid.frames.length,0);
  assert.equal(mid.marks.length,0);
  assert.equal(last.visual.tasks[0].end,50);
  assert.equal(last.visual.tasks[0].visibleUntil,80);
  assert.equal(last.visual.contacts.length,0);
  assert.equal(last.visual.pages.length,0);
});

test('Android home needs a completed transition and guest events cannot set host focus',()=>{
  for(const [platform,layer,duration,expected] of [['android','android',60,true],
      ['android','android',200,false],['guest','guest',60,false]]){
    const raw={platform,stage_basis:'system_events',gestures:[],start_ns:0,end_ns:100000,
      events:[[10,'system_interaction',layer,{scene:'LAUNCHER_APP_CLOSE_TO_HOME',duration_us:duration},'context']]};
    const {visual}=timeline({raw,cards:[],run:{side:'target'}});
    assert.equal(!!visual.checkpoint.device.desktop,expected);
    assert.equal(visual.contacts.length,0);
  }
});

test('only confirmed recents and identified floating sessions carry across a cut',()=>{
  const signal=(at,scene,window_id,rect)=>[at,'system_interaction','harmony',{scene,window_id,rect},'owner'];
  function cut(scene){
    const raw={platform:'harmony',thread_id:11,execution_id:1,source_id:'source',app_name:'app',side:'target',
      operation_index:1,test_scene_name:'test',atom_scene_operation:'a',start_ns:0,end_ns:100000,gestures:[],
      events:[signal(20,scene),signal(40,'WMS_FLOATING',8)]};
    const rect=[20,40,50,80];
    const next={...raw,operation_index:2,atom_scene_operation:'b',start_ns:100000,end_ns:200000,
      events:[signal(5,'WMS_DRAG_BOUNDS',7,rect),signal(7,'WMS_DRAG_BOUNDS',8,rect),signal(90,'EXIT_RECENT')]};
    return timeline(buildCase({frame:{user_operation_replays:[raw,next]}},'test').runs[0].operations[1]).visual;
  }
  const confirmed=cut('ENTER_RECENT');
  assert.equal(confirmed.tasks[0].confirmedAt,-80);
  assert.equal(confirmed.tasks[0].end,90);
  assert.deepEqual(confirmed.actions.filter(a=>a.rects).map(a=>a.rects[1]),[8]);
  assert.equal(cut('GESTURE_TO_RECENTS').tasks.length,0);
});

test('pending controls never leak across activities, stop or another runtime',()=>{
  const {pageAt}=globalThis.PerfSageReplay;
  for(const platform of ['android','guest']){
    const events=['activity_create','view_type','performResume','performStop'].map((k,i)=>
      [i,k,platform,{component:['old.Home','SongListView','new.Detail','new.Detail'][i]},'owner']);
    const v=timeline({run:{side:'target'},cards:[],raw:{platform,events,gestures:[]}}).visual;
    assert.equal(pageAt(v,1),undefined);
    assert.equal(pageAt(v,2).kind,'list');
    assert.equal(pageAt(v,3),null);
  }
});

test('a contact alone cannot move content and disjoint trails reuse one slot',()=>{
  const gestures=['cancelled','complete','complete'].map((k,i)=>[k,'harmony',[[i*1e6,30,90],[i*1e6+100,30,12]]]);
  const events=[[0,'bounds','harmony',{width:80,height:100},'context'],
    [90,'scroll','harmony',{},'owner'],[2000090,'scroll','harmony',{},'owner']];
  const v=timeline({run:{side:'target'},cards:[],raw:{platform:'harmony',gestures,events}}).visual;
  assert.deepEqual(v.drags.map(d=>d.type),['unbound','unbound','content']);
  assert.equal(v.slots.length,1);
  assert.equal(v.travel[0].direction,0);
});

test('case playback skips missing operations and only advances through same-side IDs when enabled',()=>{
  const scene='连播', coverage=[], raw=[];
  for(const [side,id] of [['target',10],['target',2],['target',3],['baseline',2]]){
    const source=side+id;
    coverage.push({side,test_case_name:scene,test_case_execution_id:id,display_execution_id:id,
      source_ids:[source],operation_sequence:[[1,'启动'],[2,'缺失'],[3,'滑动']]});
    if(id!==3)for(const [operation_index,atom_scene_operation] of [[3,'滑动'],[1,'启动']]){
      raw.push({side,source_id:source,test_scene_name:scene,execution_id:id,operation_index,atom_scene_operation});
    }
  }
  const {runs}=buildCase({frame:{user_operation_replays:raw},
    overview:{operation_execution_coverage:{operation_index_coverage:coverage}}},scene);
  const {nextCaseOperation:next}=globalThis.PerfSageReplay;
  assert.deepEqual(runs.map(r=>r.id),[2,3,10,2]);
  assert.equal(next(runs,runs[0],0,false),runs[0].operations[2]);
  assert.equal(next(runs,runs[0],2,false),undefined);
  assert.equal(next(runs,runs[0],2,true),runs[2].operations[0]);
  assert.equal(next(runs,runs[2],2,true),undefined);
  assert.equal(next(runs,runs[3],2,true),undefined);
});

test('session bounds follow an owner mode only until its replacement, without cross-layer joins',()=>{
  const rect=[12,34,100,300];
  const markers=[
    [0,'WMS_DRAG_BOUNDS',4],[10,'WMS_FLOATING',4],[20,'WMS_DRAG_BOUNDS',5],
    [30,'WMS_DRAG_BOUNDS',4,'host'],[40,'WMS_DRAG_BOUNDS',4],[50,'WMS_DRAG_BOUNDS',4],
    [60,'WMS_FULLSCREEN',4],[70,'WMS_DRAG_BOUNDS',4],[80,'WMS_KEYBOARD_BOUNDS',7]
  ];
  const events=markers.map(([t,scene,window_id,layer='harmony'])=>{
    const geometry=scene.endsWith('_BOUNDS');
    return [t,'system_interaction',layer,{scene,window_id,rect:geometry?rect:null},geometry?'context':'owner',t];
  });
  const {actions}=timeline({run:{side:'target'},cards:[],raw:{events,gestures:[]}}).visual;
  assert.deepEqual(actions.map(a=>a.scene),['WMS_FLOATING','WMS_DRAG_BOUNDS','WMS_FULLSCREEN','WMS_KEYBOARD_BOUNDS']);
  assert.deepEqual(actions[1].rects[2].map(r=>r[0]),[40,50]);
  assert.equal(actions[3].view,'keys');
});

test('IME requests have no keyboard illustration and only same-layer CUJs pair',()=>{
  const events=['IME_REQUEST_SHOW','IME_ANIMATION','IME_INSETS_SHOW_ANIMATION','IME_INSETS_HIDE_ANIMATION','IME_INSETS_HIDE_ANIMATION']
    .map((scene,i)=>[i*1000000,'system_interaction',i===3?'host':'guest',{scene},'owner',i]);
  const {actions}=timeline({run:{side:'target'},cards:[],raw:{platform:'guest',events,gestures:[]}}).visual;
  assert.deepEqual(actions.map(a=>a.view),[undefined,undefined,'keys',undefined,'keys']);
  assert.equal(actions[2].until,4000000);
});

test('close-only signals cannot create an overlay, even with another layer active',()=>{
  const events=['CLOSE_DESKTOP_FOLDER','L:TraceopenFolder','CLOSE_FOLDER_ANI','CLOSE_FOLDER_ANI','CLOSE_FOLDER_ANI']
    .map((scene,i)=>[i*100000,'system_interaction',i===2?'guest':'host',{scene},'context']);
  const {actions}=timeline({run:{side:'target'},cards:[],raw:{events,gestures:[]}}).visual;
  assert.deepEqual(actions.map(a=>a.view),[undefined,'folder',undefined,'folder',undefined]);
  assert.equal(actions[3].closing,true);
});

test('a single measured desktop exit can animate the placeholder without claiming ownership',()=>{
  const screen=['display','1',[[0,0,0,500,1000,1000]]];
  const shrinking=['window','2',[[100,0,0,500,1000,1000],[300,30,45,80,160,120]]];
  const raw={gestures:[],events:[[200,'surface_focus','harmony',{scene:'SCBDesktop'},'context']],
    rs_surfaces:[screen,shrinking]};
  const view=()=>timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(view().closingWindow,shrinking);
  assert.equal(view().primary,null);
  raw.rs_surfaces.push(['card','4',[[210,30,90,160,60,1000]]]);
  assert.equal(view().desktopCards[0].initial,true);
  raw.events.push([205,'animation_start','harmony',{scene:'APP_SWIPER_SCROLL'},'context']);
  assert.equal(view().desktopCards[0].initial,false);
  raw.platform='guest';
  assert.equal(view().closingWindow,undefined);
  raw.platform='harmony';
  raw.rs_surfaces.push(['window','3',shrinking[2]]);
  assert.equal(view().closingWindow,undefined);
});

test('pinch requires recognizer and simultaneous contacts on one layer, and rewinds deterministically',()=>{
  const {twoFingerPose}=globalThis.PerfSageReplay;
  const v={bounds:{width:200,height:200},actions:[{at:10,layer:'harmony',scene:'ACE_PINCH'}],
    contacts:[{layer:'harmony',a:0,b:100,coords:[[0,50,100],[100,0,100]]},
      {layer:'harmony',a:0,b:100,coords:[[0,150,100],[100,200,100]]}]};
  assert.equal(twoFingerPose(v,9),undefined);
  assert.equal(twoFingerPose(v,101),undefined);
  assert.deepEqual(twoFingerPose(v,50),{origin:'50% 50%',transform:'scale(1.5)'});
  v.contacts[1].layer='guest';
  assert.equal(twoFingerPose(v,50),undefined);
});

test('two fingers move the zoom centre without also dragging the underlying list',()=>{
  const raw={events:[[10,'system_interaction','harmony',{scene:'ACE_PINCH'},'owner']],
    rs_surfaces:[['display','d',[[0,0,0,200,200,1000]]]],
    gestures:[50,150].map(x=>['complete','harmony',[[0,x,100],[100,x*1.5-30,120]]])};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(v.drags.length,0);
  assert.equal(globalThis.PerfSageReplay.twoFingerPose(v,100).transform,'translate(10%,10%) scale(1.5)');
});

test('only widget rendering holds a gap between draws, respecting hides, track ends and rewind',()=>{
  const {motionRect,surfaceAt}=globalThis.PerfSageReplay;
  const a=[0,10,10,30,30,1000],b=[600000,10,10,30,30,1000];
  const card=['card','c',[a,[300000,10,10,30,30,0],b]];
  assert.equal(motionRect(card,200000),a);
  assert.equal(surfaceAt(card,200000),undefined);
  assert.equal(motionRect(['window','w',card[2]],200000),undefined);
  assert.equal(motionRect(card,300000),undefined);
  assert.equal(motionRect(card,500000),undefined);
  assert.equal(motionRect(card,800000),undefined);
  assert.equal(motionRect(card,200000),a);
});

test('desktop cards supply a single measured displacement independent of finger deltas',()=>{
  const {desktopOffset}=globalThis.PerfSageReplay;
  const events=[[0,'surface_focus','harmony',{scene:'SCBDesktop'},'context'],
    [1,'animation_start','harmony',{scene:'APP_SWIPER_SCROLL'},'context']];
  const raw={events,gestures:[],rs_surfaces:[['display','d',[[0,0,0,500,1000,1000]]],
    ['card','c',[[100,20,50,460,210,1000],[20100,-480,50,460,210,1000]]]]};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(desktopOffset(v,0),0);
  assert.equal(desktopOffset(v,10100),-.5);
  assert.equal(desktopOffset(v,300000),-1);
  assert.equal(desktopOffset(v,100),0);
});

test('only opaque desktop layout cards from the opening are present before a launch',()=>{
  const events=[[500000,'launch_from_icon','harmony',{},'package']];
  const raw={events,gestures:[],rs_surfaces:[
    ['display','d',[[0,0,0,800,1600,1000]]],
    ['candidate','app',[[560000,200,400,400,800,100]]],
    ['card','static',[[530000,55,300,220,180,1000]]],
    ['card','hidden',[[510000,20,50,100,120,0]]],
    ['card','fade',[[520000,20,50,100,120,300]]],
    ['card','later',[[900000,15,250,150,180,1000]]]]};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.deepEqual(v.desktopCards.map(c=>c.initial),[true,false,false,false]);
  assert.equal(globalThis.PerfSageReplay.surfaceAt(v.desktopCards[0].surface,0),undefined);
});

test('sparse siblings and a late incoming card use the same page translation in both directions',()=>{
  const {desktopOffset}=globalThis.PerfSageReplay;
  for(const sign of [-1,1]){
    const events=[[0,'surface_focus','harmony',{scene:'SCBDesktop'},'context'],
      [100,'animation_start','harmony',{scene:'APP_SWIPER_SCROLL'},'context']];
    const raw={events,gestures:[],rs_surfaces:[
      ['display','d',[[0,0,0,800,1600,1000]]],
      ['card','static',[[0,350,500,180,100,1000],[40000,350,500,180,100,1000]]],
      ['card','moving',[[0,40,50,720,220,1000],[40000,40+800*sign,50,720,220,1000]]],
      ['card','incoming',[[10000,40-600*sign,50,720,220,1000]]]]};
    const v=timeline({run:{side:'target'},cards:[],raw}).visual;
    const projected=t=>v.desktopCards.map(c=>c.left+desktopOffset(v,t)*v.display.width);
    assert.deepEqual(projected(40000),[350+800*sign,40+800*sign,40]);
    assert.deepEqual(projected(20000),[350+400*sign,40+400*sign,40-400*sign]);
    assert.deepEqual(projected(10000),[350+200*sign,40+200*sign,40-600*sign]);
  }
});

test('offline artwork uses exact identities, never operation substrings or arbitrary markup',()=>{
  const {catalog,lookup,illustration}=globalThis.PerfSageArtwork;
  for(const p of catalog){
    assert.equal(lookup(p.name),p);
    assert.doesNotMatch(illustration(p,()=>'',-12),/undefined|NaN/);
  }
  assert.equal(lookup('com.amap.hmapp').name,'高德地图');
  assert.equal(lookup('com.tencent.qqmusic.activity').type,'music');
  assert.equal(lookup('com.ss.android.ugc.aweme.lite').name,'抖音极速版');
  assert.equal(lookup('com.ss.android.ugc.aweme.lite.other'),undefined);
  assert.equal(lookup('从设置进入微信'),undefined);
  assert.equal(lookup('<img onerror=alert(0)>'),undefined);
});

test('requested apps have distinct offline menus with complete shortcut coverage',()=>{
  const {lookup,panelFor,illustration}=globalThis.PerfSageArtwork;
  const apps='支付宝 应用市场 负一屏 高德 百度 备忘录 bilibili 浏览器 相机 大众点评 网易云 deepseek 抖音极速 抖音商城 米家 momo taptap 元宝 卓易通 滴滴出行 豆瓣 抖音 番茄 红果免费短剧 华为日历 华为阅读 华为视频 华为音乐 华为商城 剪映 京东 今日头条 快手 酷狗音乐 华为桌面 美团 图库 拼多多 爱奇艺 QQ QQ浏览器 QQ音乐 设置 淘宝 腾讯新闻 腾讯视频 主题 同花顺 王者荣耀 天气 微博 唯品会 微信 WPS 小红书 咸鱼 小艺 携程 知乎 google google_photo shopee'.split(' ').map(n=>lookup(n.replace('_',' ')));
  assert.equal(new Set(apps).size,62);
  for(const app of apps){
    assert.equal(new Set(app.shortcuts).size,8,app.name);
    for(const key of app.shortcuts)assert.ok(app.panels.has(key),app.name+'/'+key);
    assert.equal(app.routes.size,app.panels.size,app.name);
    for(const [id,key] of app.routes){
      assert.match(id,/^[a-z][a-z0-9]*$/);
      assert.equal(panelFor(app,id+'Page'),key);
    }
    for(const [key,controls] of app.panels){
      assert.equal(panelFor(app,'pages/'+key),key);
      assert.equal(new Set(controls).size,4,app.name+'/'+key);
      const html=illustration(app,()=>'',0,key);
      for(const label of controls)assert.ok(html.includes(label),app.name+'/'+key+'/'+label);
    }
  }
  assert.equal(panelFor(lookup('支付宝'),'点击地铁'),undefined);
  assert.equal(panelFor(lookup('支付宝'),'MetroPage'),'地铁');
  assert.equal(panelFor(lookup('支付宝'),'com.example.TransferToBankActivity'),'转到银行卡');
  assert.equal(panelFor(lookup('支付宝'),'NotMetroPage'),undefined);
  assert.equal(panelFor(lookup('微信'),'MetroPage'),undefined);
  assert.equal(panelFor(lookup('支付宝'),'pages/转到银行卡'),'转到银行卡');
  assert.equal(panelFor(lookup('微信'),'pages/转到银行卡'),undefined);
  assert.equal(lookup('com.google.android.apps.photos'),lookup('Google Photo'));
  assert.notEqual(lookup('Google'),lookup('Chrome'));
  assert.notEqual(lookup('Google Photos'),lookup('图库'));
  assert.doesNotMatch(illustration(lookup('Shopee'),()=>'',0,'<img src=x>'),/<img/);
});

test('three swipes and tab changes keep motion cues without inventing a notification panel',()=>{
  for(const platform of ['harmony','guest','android']){
    const layer=platform==='guest'?'host':platform;
    const scenes=[...Array(3).fill(['APP_SWIPER_SCROLL','APP_SWIPER_FLING']).flat(),
      'APP_TAB_SWITCH','SETTINGS_PAGE_SCROLL','TASKBAR_EXPAND','TASKBAR_COLLAPSE'];
    const events=scenes.map((scene,i)=>[i*400000,'animation_start',layer,{scene},'owner']);
    events.push([5000000,'surface_focus',layer,{scene:'status_bar_notification_panel'},'context']);
    const {actions}=timeline({run:{side:'target'},cards:[],raw:{platform,gestures:[],events}}).visual;
    assert.deepEqual(actions.slice(0,-1).map(a=>a.scene),scenes);
    assert.deepEqual(actions.filter(a=>a.view).map(a=>a.view),['shade']);
  }
});

test('window animation, split and PiP stay separate from ordinary RS draws',()=>{
  const {system,pose}=globalThis.PerfSageArtwork;
  const raw={gestures:[],platform:'android',events:['DESKTOP_MODE_DRAG_WINDOW','PIP_TRANSITION','SPLIT_SCREEN_ENTER','UNKNOWN']
    .map((scene,i)=>[i*900000,'system_interaction','android',{scene,duration_us:600000},'context'])};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.deepEqual(v.actions.map(a=>a.view),['window','pip','split']);
  assert.equal(v.actions[0].duration,600000);
  assert.equal(new Set(v.actions.map(a=>system(a.view))).size,3);
  const el={style:{}};
  const sample=t=>{pose(el,'window',v.actions[0].scene,t);return el.style.transform;};
  const first=sample(.25);
  assert.notEqual(first,sample(.9));
  assert.equal(first,sample(.25));
});

test('page artwork follows owner navigation and seeks backwards without future controls',()=>{
  const view=(platform,events)=>timeline({run:{side:'target'},cards:[],raw:{platform,gestures:[],
    events:events.map(([kind,component,layer=platform,scope='owner'],i)=>[i*10,kind,layer,{component},scope,i])}}).visual;
  const {pageAt}=globalThis.PerfSageReplay;
  const h=view('harmony',[['route_load','MapPage'],['router_page','MapPage'],['node_update','SearchBar'],
    ['nav_destination','AlbumPage'],['image_loaded','Image'],['render_task','Image']]);
  assert.equal(pageAt(h,0),undefined);
  assert.equal(pageAt(h,50).pictures,1);
  assert.equal(pageAt(h,40).pictures,0);
  assert.equal(pageAt(h,30).kind,'gallery');
  assert.equal(pageAt(h,30).search,false);
  assert.equal(pageAt(h,20).search,true);
  assert.equal(pageAt(h,10).kind,'map');
  assert.equal(pageAt(h,10).search,false);
  const g=view('guest',[['router_main','MapPage','host'],['activity_create','Home'],
    ['view_type','SongListView'],['performResume','example.Home'],['activity_create','Other'],
    ['performResume','example.Other'],['view_type','VideoView','guest','context']]);
  assert.equal(pageAt(g,10),undefined);
  assert.equal(pageAt(g,40).kind,'music');
  assert.equal(pageAt(g,60).kind,'list');
  for(const platform of ['android','guest']){
    const launch=name=>view(platform,[['activity_create','example.Home'],['view_type','SongListView'],
      ['performResume',name]]);
    assert.equal(pageAt(launch('example.Home'),20).kind,'music');
    assert.equal(pageAt(launch('another.Home'),20).kind,'list');
  }
  assert.equal(pageAt(view('android',[['view_type','VideoView']]),0).kind,'video');
});

test('output tracks override image hints on their own clock without predicting future frames',()=>{
  const {mediaAt}=globalThis.PerfSageReplay;
  const v=timeline({run:{side:'target'},cards:[],raw:{platform:'guest',gestures:[],
    events:[[1,'view_type','guest',{component:'ImageView'},'owner',1]],
    media_tracks:[['video_output',14,[[100,2],[200,3]]],['audio_write',16,[[150,4]]],
      ['audio_stop',16,[[180,6]]],['player_stop',17,[[250,7]]]]}}).visual;
  assert.equal(mediaAt(v,99,10).kind,'list');
  assert.equal(mediaAt(v,100,10).kind,'video');
  assert.equal(mediaAt(v,170,10).source.i,1);
  assert.equal(mediaAt(v,170,10).audio.line,4);
  assert.equal(mediaAt(v,200,10).audio,null);
  assert.equal(mediaAt(v,200,10).source.i,2);
  assert.equal(mediaAt(v,250,10).kind,'list');
  assert.equal(mediaAt(v,100,10).source.line,2);
});

test('an expired visual cue freezes only its illustration without reviving a stopped output',()=>{
  const {mediaAt}=globalThis.PerfSageReplay;
  for(const [track,stop,kind] of [
    ['preview_candidate','preview_end','camera'],['preview_output','preview_end','camera'],
    ['video_output','player_stop','video'],['video_render','player_stop','video']
  ]){
    const v={pages:[],media:[[track,5,[[100,1],[1200000,2]]]]};
    assert.equal(mediaAt(v,90,90),undefined);
    const held=mediaAt(v,980000,980000);
    assert.equal(held.kind,kind);
    assert.equal(held.heldFrame,1);
    assert.equal(held.source,undefined);
    assert.equal(mediaAt(v,1200000,1200000).source.i,2);
    assert.equal(mediaAt(v,980000,980000,[700000,'page_hide']),undefined);
    v.media.push([stop,5,[[120,3]]]);
    assert.equal(mediaAt(v,130,130),undefined);
    assert.equal(mediaAt(v,980000,980000),undefined);
    assert.equal(mediaAt(v,110,110).source.i,1);
  }
});

test('camera, web, audio and map cues have independent visibility boundaries',()=>{
  const {mediaAt}=globalThis.PerfSageReplay;
  const v={pages:[[1,{kind:'map'}]],media:[
    ['map_output',3,[[10,10]]],['preview_start',4,[[20,11]]],['preview_end',4,[[30,12]]],
    ['web_layout',5,[[33,13]]],['web_visible',5,[[40,14]]],['web_hidden',5,[[50,15]]],
    ['audio_start',6,[[60,16]]],['audio_write',6,[[70,17]]],['preview_candidate',0,[[80,18,19,7]]]]};
  assert.equal(mediaAt(v,10,10).source.kind,'map_output');
  assert.equal(mediaAt(v,20,20).kind,'camera');
  assert.equal(mediaAt(v,40,33).kind,'map');
  assert.equal(mediaAt(v,40,40).kind,'map');
  assert.equal(mediaAt(v,40,40).embeddedWeb.kind,'web_visible');
  assert.equal(mediaAt(v,60,60).embeddedWeb,undefined);
  assert.equal(mediaAt(v,60,60).kind,'map');
  assert.equal(mediaAt(v,60,60).audio,null);
  assert.equal(mediaAt(v,70,70).audio.tid,6);
  assert.equal(mediaAt(v,80,80).source.request,19);
  assert.equal(mediaAt(v,1000000,1000000).source,undefined);
  assert.equal(mediaAt({pages:[],media:[['map_output',3,[[10,2]]]]},10,10),undefined);
});


const run=(side,id,source)=>({
  test_case_name:'用例',side,test_case_execution_id:'internal-'+id,display_execution_id:id,
  source_ids:[source],operation_sequence:[[1,'打开'],[2,'返回'],[3,'打开']]
});
const card=(source,ordinal,at)=>({
  frame_key:source+at,app_name:'App',test_scene_name:'用例',atom_scene_operation:ordinal===2?'返回':'打开',
  operation_ordinal:ordinal,replay_clock:{source_id:source,start_us:1000,end_us:2000,callback_us:at},
  target:{frame_duration_ms:0.1,root_cause:'绘制'}
});

test('multiple executions and repeated names share exactly one timeline per operation',()=>{
  const items=[card('a',3,1010),card('a',3,1400),card('a',1,1050),card('z',2,1300),
    {...card('other',1,1250),test_scene_name:'其他用例'}];
  const other=card('b',3,1450);
  const report={frame:{items,baseline_items:[other]},overview:{operation_execution_coverage:{
    operation_index_coverage:[run('target','10','z'),run('target','2','a'),run('baseline','2','b')]}}};
  const {runs,owners}=buildCase(report,'用例');
  assert.deepEqual(runs.map(r=>r.display),['2','10','2']);
  assert.deepEqual(runs.map(r=>r.operations.length),[3,3,3]);
  assert.equal(owners.size,5);
  const current=owners.get(items[0]);
  assert.equal(current.op,runs[0].operations[2]);
  assert.equal(current.op,owners.get(items[1]).op);
  assert.notEqual(current.op,owners.get(items[2]).op);
  assert.equal(owners.get(other).run.side,'baseline');
  assert.equal(timeline(current.op),timeline(owners.get(items[1]).op));
  assert.deepEqual(timeline(current.op).marks.map(m=>m.at),[10,400]);
  assert.equal(timeline(runs[0].operations[1]).end,0);
});
test('saved drawing positions and baseline card links override analysis timing',()=>{
  const a=card('a',1,1999),b=card('b',1,1999);
  a.drawing_timeline={series_id:'pair',positions:[250,310]};
  const series={execution_id:'internal-2',baseline_source:'b',baseline_jank_cards:{310:b.frame_key},
    target:'250,100,1;900,25;',baseline:'310,95,1;',intervals:[],operation_duration_us:[1000,1000],
    events:{target:[[5,'click','',1]],baseline:[]}};
  const doc={frame:{items:[a],baseline_items:[b],drawing_series:{pair:series}},
    overview:{operation_execution_coverage:{operation_index_coverage:[run('target','2','a'),run('baseline','2','b')]}}};
  const {owners}=buildCase(doc,'用例');
  for(const [item,expected] of [[a,250],[b,310]]){
    const {op,ref}=owners.get(item);
    assert.deepEqual(timeline(op).marks.map(m=>m.at),[expected]);
    assert.equal(ref.at,expected);
  }
  assert.equal(timeline(owners.get(a).op).events[0][1],'click');
  // A baseline drop can be visible in more than one series. Replay the card's own clock.
  b.drawing_timeline={series_id:'pair',positions:[null,310]};
  doc.frame.drawing_series.other={...series,baseline_jank_cards:{420:b.frame_key},baseline:'420,95,1;'};
  const chosen=buildCase(doc,'用例').owners.get(b);
  assert.equal(chosen.ref.series,series);
  assert.deepEqual(timeline(chosen.op).marks.map(m=>m.at),[310]);
});
test('single version keeps unrecorded frames unknown and excludes the end boundary',()=>{
  const a=card('a',1,2000),b=card('a',1,1200);
  delete b.replay_clock.callback_us;
  const {owners}=buildCase({frame:{items:[a,b]}},'用例');
  assert.equal(timeline(owners.get(a).op).marks.length,0);
  assert.equal(owners.get(b).ref.at,undefined);
});
test('overview alignment can play without any jank cards',()=>{
  const lane={execution_id:'internal-2',target:{source_id:'a',start_ns:2000,end_ns:12000,
    events:[[1,'gesture','DispatchTouchEvent:up',0]],stages:[[0,10]]}};
  const row={test_scene_name:'用例',atom_scene_operation:'返回',operation_alignment:[lane]};
  const {runs}=buildCase({overview:{operation_execution_coverage:{operation_index_coverage:[run('target','2','a')]},
    operation_comparison:{rows:[row]}}},'用例');
  assert.equal(runs.length,1);
  const track=timeline(runs[0].operations[1]);
  assert.equal(track.end,10);
  assert.deepEqual(track.events,lane.target.events);
});
test('native user events retain layer, coordinate coverage, timing and gestures without an app table',()=>{
  for(const [platform,layer] of [['guest','host'],['harmony','harmony'],['android','android']]){
    const observed=platform!=='android';
    const raw={test_scene_name:'新应用',side:'target',source_id:'raw',platform,execution_id:'private-key',
      app_name:'any.pkg',operation_index:'1',atom_scene_operation:'拖动',start_ns:100000,end_ns:1100000,
      frames:'110,15;150,17;',stages:[[0,1000]],events:[
        [1,'input_delivery',layer,{},'owner',10],
        [2,'bounds',layer,{width:800,height:1200},'context',11],
        [4,'node_update',layer,{component:'SomePage'},'owner',13],
        [80,'scene_jank',layer,{max_frame_ms:68},'context',23]],
      gestures:observed?[['complete',layer,[[2,110,300],[47,110,140]]]]:[]};
    const coverage={operation_index_coverage:[{test_case_name:'新应用',side:'target',display_execution_id:'E1',
      source_ids:['raw'],operation_sequence:[[1,'拖动']]}]};
    const doc={frame:{user_operation_replays:[raw]},overview:{operation_execution_coverage:coverage}};
    const {runs}=buildCase(doc,'新应用');
    assert.equal(runs[0].operations.length,1);
    const track=timeline(runs[0].operations[0]);
    assert.equal(track.frames.length,2);
    assert.equal(track.end,1000);
    assert.equal(track.visual.contacts.length,observed?1:0);
    assert.equal(track.events[0][4],layer);
    assert.equal(track.marks.length,0);
    assert.equal(globalThis.PerfSageReplay.pageAt(track.visual,4)?.evidence,platform==='guest'?undefined:'SomePage');
  }
});


test('only launch-linked Stack nodes move the app, never sibling widgets or another layer',()=>{
  const scale=(t,id,from,to,layer='host')=>[t,'scale',layer,{tag:'Stack',node_id:id,from:[from,from],to:[to,to]},'context'];
  const raw={test_scene_name:'scene',source_id:'a',side:'target',atom_scene_operation:'open',
    start_ns:0,end_ns:5000000000,frames:'',gestures:[],events:[
      [0,'launch_from_icon','host',{},'package'],[10000,'starting_window_add','host',{},'context'],
      scale(11000,7,.15,1),[1200000,'performResume','guest',{},'owner'],
      scale(2300000,8,.25,1),scale(2400000,7,.2,1,'guest'),scale(3100000,7,1,.8)]};
  const {runs}=buildCase({frame:{user_operation_replays:[raw]}},'scene');
  const view=timeline(runs[0].operations[0]).visual;
  assert.deepEqual(view.transforms.map(e=>e[0]),[3100000]);
});

test('native replay joins only the reported jank on its callback clock, including the saved cause',()=>{
  const raw={side:'target',source_id:'a',test_scene_name:'用例',operation_index:'1',
    atom_scene_operation:'打开',app_name:'App',start_ns:1000000000,end_ns:5000000000,
    thread_id:88,frames:'160000,352000;160300,351700;900000,15000;',gestures:[],
    events:[[250000,'scene_jank','host',{max_frame_ms:120},'context',10]]};
  const item={...card('a',1,0),replay_clock:{source_id:'a',callback_us:1160000},
    target:{frame_duration_ms:346.599,root_cause:'测量高负载'}};
  const other={...item,replay_clock:{source_id:'a',thread_id:99,callback_us:1160300}};
  const report={frame:{user_operation_replays:[raw],items:[item,other]}};
  const {runs,owners}=buildCase(report,'用例');
  const op=runs[0].operations[0];
  assert.equal(owners.get(item).op,op);
  const {marks}=timeline(op);
  assert.deepEqual(marks.map(m=>m.at),[160000]);
  assert.equal(owners.get(other).ref.otherThread,true);
  assert.equal(marks[0].duration,346599);
  assert.equal(marks[0].card.target.root_cause,'测量高负载');
});

test('side by side follows saved operation alignment across executions, never a display ID alone',()=>{
  const target=run('target','2','a'), other=run('baseline','2','b'), paired=run('baseline','7','c');
  const lane={operation_ordinal:3,target:{source_id:'a',start_ns:0,end_ns:1000000},
    baseline:{source_id:'c',start_ns:0,end_ns:600000}};
  const row={test_scene_name:'用例',atom_scene_operation:'打开',operation_alignment:[lane]};
  const {runs}=buildCase({overview:{operation_execution_coverage:{operation_index_coverage:[target,other,paired]},
    operation_comparison:{rows:[row]}}},'用例');
  const [a,b,c]=runs.map(r=>r.operations[2]);
  const {counterpart}=globalThis.PerfSageReplay;
  assert.equal(counterpart(runs,a),c);
  assert.equal(counterpart(runs,c),a);
  assert.equal(counterpart(runs,b),undefined);
  assert.equal(counterpart(runs,runs[0].operations[0]),undefined);
  assert.equal(timeline(a).end,1000);
  assert.equal(timeline(c).end,600);
});

test('pre-roll exposes the recorded gesture without shifting frame or operation clocks',()=>{
  const raw={side:'target',source_id:'a',test_scene_name:'用例',operation_index:'1',
    atom_scene_operation:'打开',start_ns:1000000000,end_ns:2000000000,frames:'100000,40000;',
    prelude_start_us:-600000,context_launch_us:-340000,
    gestures:[['complete','host',[[-400000,50,71],[-350000,50,71]]]],
    events:[[-340000,'launch_from_icon','host',{},'context'],[-330000,'bounds','host',{width:100,height:150},'context']]};
  const item={...card('a',1,0),replay_clock:{source_id:'a',callback_us:1100000}};
  const {owners}=buildCase({frame:{user_operation_replays:[raw],items:[item]}},'用例');
  const track=timeline(owners.get(item).op);
  assert.equal(track.start,-600000);
  assert.equal(track.end,1000000);
  assert.equal(track.visual.launch,-340000);
  assert.equal(track.visual.contacts[0].a,-400000);
  assert.deepEqual(track.marks.map(m=>m.at),[100000]);
});

const {phaseGuide,convertTime,screenClock,frameDetail}=globalThis.PerfSageReplay;
test('shared event clock preserves backward context, both clocks and ambiguous boundaries',()=>{
  const lane=(offset,layer='host')=>({end:1000,visual:{
    bounds:{width:100,height:200},
    contacts:[{layer,state:'complete',a:-offset,b:0,coords:[[-offset,12,20],[0,13,21]]},
      {layer,state:'complete',a:offset,b:offset+50,coords:[[offset,11,60],[offset+50,11,20]]}],
    signals:[[300,'page_show',null,null,layer,{},'owner'],[400,'page_show',null,null,layer,{},'owner'],
      [500,'focus_change',null,null,layer,{},'context']] }});
  const map=phaseGuide(lane(100),lane(200));
  assert.deepEqual(map.map(p=>p.title),['点按','操作起点','向上滑动']);
  for(const key of ['a','b'])for(const t of [-500,-57,0,21,100,201,900]){
    assert.equal(convertTime(map,convertTime(map,t,key,'shared'),'shared',key),t);
  }
  assert.equal(phaseGuide(lane(100),lane(100,'guest')).length,1);
  const a={end:500,events:[[100,'resume'],[200,'pause']]};
  const b={end:500,events:[[100,'pause'],[200,'resume']]};
  assert.equal(phaseGuide(a,b).length,1);
});
test('later route delays do not stretch identical repeated input intervals',()=>{
  const lane=(end,layer='host')=>({end:1200,visual:{bounds:{width:100,height:200},
    contacts:[100,300,500].map(a=>({layer,state:'complete',a,b:a+100,coords:[[a,11,170],[a+100,11,20]]})),
    signals:[[end,'router_page',null,null,'host',{component:'LiveRoomPage'},'owner']]}});
  const map=phaseGuide(lane(1000),lane(800));
  assert.equal(convertTime(map,550,'shared','b'),550);
  assert.equal(convertTime(map,1000,'shared','b'),800);
  assert.equal(phaseGuide(lane(1000),lane(800,'guest')).length,2);
});

test('content waits for callback completion and skips intermediate updates during display gap',()=>{
  const track={completions:[[10],[30],[50]],holds:[{from:20,to:60,display:true}]};
  assert.equal(screenClock(track,8).content,-1);
  assert.equal(screenClock(track,59).content,10);
  assert.equal(screenClock(track,60).content,50);
  assert.equal(screenClock(track,60).gap,undefined);
  const op={run:{side:'target'},raw:{events:[],gestures:[],frames:'0,10;20,40;',start_ns:1000000,end_ns:1100000},
    cards:[{clock:{callback_us:1020,display_gap_us:[1010,1070]},card:{target:{}}}]};
  assert.deepEqual(timeline(op).holds,[{from:10,to:70,display:true}]);
});
test('only named owner dialog events supply an overlay candidate',()=>{
  const op={run:{side:'target'},cards:[],raw:{gestures:[],events:[
    [100,'performResume','android',{component:'app.Home'},'owner'],
    [120,'focus_change','android',{},'owner'],
    [140,'performResume','android',{component:'app.AlertDialog'},'context'],
    [160,'performResume','android',{component:'app.ConsentDialog'},'owner']
  ]}};
  const track=timeline(op);
  assert.deepEqual(track.visual.overlays,[track.life.at(-1)]);
  assert.equal(track.visual.overlays[0][0],160);
});
test('frame detail preserves original state order and uses recorded evidence only',()=>{
  const states=[{name:'running',value:5},{name:'io',value:12}];
  assert.equal(frameDetail({scheduler_states:states,frame_attribution:{admitted:[{group:'lock'}],
    blockers:[{thread_name:'worker',exclusive_us:3000}]}}),'锁等待 · IO 等待 12.0 ms · 阻塞线程 worker 3.0 ms');
  assert.equal(states[0].name,'running');
  assert.equal(frameDetail({}),'');
});

test('fingerless list scroll survives intervening layout and prefetch but expires between bursts',()=>{
  const {scrollAt}=globalThis.PerfSageReplay;
  const raw={gestures:[],events:[
    [0,'list_layout','android',{},'owner'],[100,'scroll','android',{},'owner'],
    [200,'prefetch','android',{},'owner'],[270100,'scroll','android',{},'owner'],
    [800000,'scroll','android',{},'context'],[900000,'scroll_by','harmony',{},'owner']
  ]};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(scrollAt(v,0),undefined);
  assert.equal(scrollAt(v,260000)[0],100);
  assert.equal(scrollAt(v,620099)[0],270100);
  assert.equal(scrollAt(v,620100),undefined);
  assert.equal(scrollAt(v,800000),undefined);
  assert.equal(scrollAt(v,900000)[1],'scroll_by');
});

test('unknown scroll rolls rows up, stays put between bursts and follows a downward touch',()=>{
  const {scrollPosition}=globalThis.PerfSageReplay;
  const raw={gestures:[['complete','android',[[900000,41,30],[1100000,40,110]]]],
    events:[0,260000,1000000].map(t=>[t,'scroll','android',{},'owner'])};
  const [up,down]=timeline({run:{side:'target'},cards:[],raw}).visual.travel;
  assert.equal(up.direction,0);
  assert.ok(scrollPosition(up,300000)>scrollPosition(up,200000));
  assert.equal(scrollPosition(up,700000),scrollPosition(down,1000000));
  assert.ok(scrollPosition(down,1200000)<scrollPosition(down,1000000));
});

test('illustrative cold launch does not fabricate input evidence or turn a resume into a launch',()=>{
  const view=events=>timeline({run:{side:'target'},cards:[],raw:{gestures:[],events}});
  const activity=[500000,'activityStart','android',{},'owner'];
  const track=view([[110000,'input_dispatch','android',{action:'0'},'context'],
    [300000,'bind','android',{},'owner'],activity,[700000,'queue_buffer','android',{},'owner']]);
  assert.equal(track.visual.demoTap,undefined);
  assert.equal(track.visual.start,300000);
  assert.equal(track.visual.ready,700000);
  assert.equal(track.visual.launch,undefined);
  assert.equal(track.visual.contacts.length,0);
  assert.equal(view([activity]).visual.start,undefined);
  assert.equal(view([[0,'ability_start','harmony',{},'owner']]).start,0);
});
test('system swipes follow measured coordinates and same-layer animations only',()=>{
  const raw={gestures:[['complete','harmony',[[100,10,99],[200,20,59]]]],
    events:[[0,'bounds','harmony',{width:80,height:100},'context'],
      [201,'animation_start','harmony',{scene:'GESTURE_TO_RECENTS'},'context'],
      [202,'animation_start','guest',{scene:'CLEAR_1_RECENT_ANI'},'context']]};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(v.drags[0].type,'recents');
  assert.deepEqual(globalThis.PerfSageReplay.fingerPosition(v.drags[0],150),[15,79]);
});

test('touch trails follow the finger clock, rewind, fade, and omit taps',()=>{
  const {touchTrail}=globalThis.PerfSageReplay;
  const bounds={width:328,height:680};
  const c={a:0,b:200000,coords:[[0,100,500],[100000,120,400],[200000,200,300]]};
  assert.equal(touchTrail(c,bounds,-1),null);
  assert.equal(touchTrail(c,bounds,150000).points,'50,250 60,200 80,175');
  assert.deepEqual(touchTrail(c,bounds,50000).tip,[55,225]);
  assert.equal(touchTrail(c,bounds,540000).opacity,.5);
  assert.equal(touchTrail(c,bounds,700000),null);
  assert.equal(touchTrail({...c,coords:[[0,100,500],[200000,101,499]]},bounds,200000),null);
});

test('card draw bounds alone never create floating widgets over a launcher',()=>{
  const samples=[[0,70,295,1122,523,1000,1]];
  const raw={gestures:[],events:[[100,'launch_from_icon','harmony',{},'package']],
    rs_surfaces:[['display','1',[[0,0,0,1260,2844,1000,0]]],['card','2',samples],['window','3',samples]]};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.deepEqual(v.surfaces,[raw.rs_surfaces[2]]);
});

test('launch keeps the open viewport through a late RS expansion and an internal lifecycle handoff',()=>{
  const events=[
    [100000,'launch_from_icon','harmony',{},'package'],
    [120000,'starting_window_add','harmony',{},'context'],
    [400000,'page_show','harmony',{},'owner'],
    [850000,'ability_stop','harmony',{},'owner'],
    [1250000,'ability_resume','harmony',{},'owner']
  ];
  const window=['candidate','2',[[620000,200,300,100,200,20],[690000,0,0,600,1200,1000]]];
  const render=()=>timeline({run:{side:'target'},cards:[],raw:{platform:'harmony',gestures:[],events,
    rs_surfaces:[['display','1',[[0,0,0,600,1200,1000]]],window]}});
  const track=render();
  assert.equal(track.visual.skipOpeningUntil,690000);
  assert.equal(globalThis.PerfSageReplay.surfaceAt(window,620000)[5],20);
  assert.equal(track.handoffs.size,1);
  events.splice(4,0,[910000,'surface_focus','harmony',{scene:'SCBDesktop'},'context']);
  assert.equal(render().handoffs.size,0);
  window[2][0][0]=250000;
  assert.equal(render().visual.skipOpeningUntil,undefined);
});

test('short video home uses a static poster without borrowing the peer playback evidence',()=>{
  const {illustratedPage}=globalThis.PerfSageReplay;
  const profile=globalThis.PerfSageArtwork.lookup('com.ss.android.ugc.aweme');
  const observed={kind:'video',source:{kind:'video_output',i:2}};
  const baseline=illustratedPage(profile,{kind:'list',component:'MainActivity'});
  assert.equal(illustratedPage(profile,observed),observed);
  assert.equal(baseline.kind,observed.kind);
  assert.equal(baseline.poster,true);
  assert.equal(baseline.source,undefined);
  assert.equal(illustratedPage(profile,{kind:'chat'}).kind,'chat');
  assert.equal(illustratedPage(profile,{kind:'web'}).kind,'web');
  assert.equal(illustratedPage(profile,{kind:'list',component:'消息'}).kind,'list');
});

test('one display decision prevents RS from appearing before launch or restoring an exited page',()=>{
  const {phoneStateAt}=globalThis.PerfSageReplay;
  for(const platform of ['harmony','guest','android']){
    const layer=platform==='guest'?'host':platform;
    const events=[[100000,'launch_from_icon',layer,{},'package'],
      [120000,'starting_window_add',layer,{},'context'],
      [300000,'page_show',platform,{},'owner'],
      platform==='android'?[900000,'system_interaction',layer,{scene:'LAUNCHER_APP_CLOSE_TO_HOME',duration_us:100000},'context']:
        [1000000,'surface_focus',layer,{scene:'SCBDesktop'},'context']];
    if(platform==='guest')events.push([1030000,'performResume','guest',{component:'Main'},'owner']);
    const rs=[['display',1,[[0,0,0,600,1200,1000]]],['candidate',2,[
      [0,0,0,600,1200,1000],[520000,0,0,600,1200,1000],[1050000,0,0,600,1200,1000]]]];
    const make=surfaces=>timeline({run:{side:'target'},cards:[],raw:{platform,events,gestures:[],
      start_ns:0,end_ns:1600000000,rs_surfaces:surfaces}});
    const a=make(rs),b=make([]);
    const view=(track,t)=>{
      const s=phoneStateAt(track,t);
      return s.recent?'tasks':!s.page&&s.home?'home':s.splash?'launch':'app';
    };
    for(const [t,expected] of [[0,'home'],[160000,'launch'],[530000,'app'],[1050000,'home'],[530000,'app'],[0,'home']]){
      assert.equal(view(a,t),expected);
      assert.equal(view(b,t),expected);
    }
    assert.equal(phoneStateAt(a,1050000).windows.length,0);
    assert.equal(phoneStateAt(a,530000).windows.length,1);
  }
});

test('a measured shrinking window completes over home without drawing a second launcher sheet',()=>{
  const {phoneStateAt}=globalThis.PerfSageReplay;
  const raw={platform:'harmony',gestures:[],events:[
    [10000,'animation_start','harmony',{scene:'LAUNCHER_APP_SWIPE_TO_HOME'},'context'],
    [45000,'surface_focus','harmony',{scene:'SCBDesktop'},'context']],
    rs_surfaces:[['display','d',[[0,0,0,500,1000,1000]]],['candidate','a',[
      [0,0,0,500,1000,1000],[60000,20,40,400,800,900],[130000,80,100,100,200,100]]]]};
  const track=timeline({run:{side:'target'},cards:[],raw});
  assert.equal(phoneStateAt(track,12000).panel,undefined);
  const mid=phoneStateAt(track,60000);
  assert.ok(mid.home&&mid.page&&mid.primary);
  assert.equal(mid.primary.opacity,.9);
  const after=phoneStateAt(track,231000);
  assert.ok(after.home&&!after.page&&!after.primary);
});

test('task exits and repeated focus samples are stable under backwards seeks',()=>{
  const {phoneStateAt}=globalThis.PerfSageReplay;
  const raw={platform:'harmony',gestures:[],start_ns:0,end_ns:2300000000,events:[
    [100,'system_interaction','harmony',{scene:'ENTER_RECENT'},'context'],
    [350000,'animation_start','harmony',{scene:'EXIT_RECENT_2_HOME_ANI'},'context'],
    ...[700000,920000,1230000].map(t=>[t,'surface_focus','harmony',{scene:'SCBControlCenter'},'context']),
    [1450000,'surface_focus','harmony',{scene:'SCBDesktop'},'context']]};
  const t=timeline({run:{side:'target'},raw,cards:[]});
  assert.equal(phoneStateAt(t,1400000).panel.at,700000);
  assert.equal(phoneStateAt(t,1450000).panel,undefined);
  assert.equal(phoneStateAt(t,920000).panel.at,700000);
  assert.ok(phoneStateAt(t,550000).desktop);
  assert.ok(phoneStateAt(t,349999).recent);
  assert.equal(t.visual.checkpoint.device.desktop,true);
});

test('guest content uses only a unique launch-linked host viewport',()=>{
  const host=['window','5',[[250000,100,20,180,410,120,8]]];
  const raw={platform:'guest',gestures:[],events:[[100,'launch_from_icon','host',{},'package']],
    rs_surfaces:[['display','2',[[0,0,0,600,1200,1000,1]]],host]};
  const view=()=>timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(view().primary,host);
  raw.events[0][2]='guest';
  assert.equal(view().primary,null);
  raw.events[0][2]='host';
  raw.rs_surfaces.push(['window','6',host[2]]);
  assert.equal(view().primary,null);
});

test('a short RS fade reaches transparent smoothly without changing the evidence sample',()=>{
  const {motionRect,surfaceAt}=globalThis.PerfSageReplay;
  const surface=['candidate','1',[[0,0,0,500,1000,1000],[20000,0,0,500,1000,0]]];
  assert.equal(motionRect(surface,10000)[5],500);
  assert.equal(surfaceAt(surface,10000)[5],1000);
  assert.equal(motionRect(surface,20000),undefined);
  assert.equal(motionRect(surface,5000)[5],750);
});

test('RS geometry is source-local and expires without future or hidden draws',()=>{
  const display=['display','1',[[0,0,0,1000,2000,1000,1]]];
  const window=['candidate','9007199254740993',[[100,-50,200,700,1400,650,2],[130000,0,0,300,300,0,3]]];
  const raw={gestures:[],events:[],rs_surfaces:[display,window]};
  const view=()=>timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(view().primary,window);
  const {surfaceAt}=globalThis.PerfSageReplay;
  assert.equal(surfaceAt(window,99),undefined);
  assert.deepEqual(surfaceAt(window,100),window[2][0]);
  assert.equal(surfaceAt(window,100101),undefined);
  assert.equal(surfaceAt(window,130000),undefined);
  raw.rs_surfaces.push(['candidate','3',[]]);
  assert.equal(view().primary,null);
  assert.equal(view().tasks.length,0);
});

test('component work and generic animation ends do not select system screens',()=>{
  const raw={gestures:[],events:[
    [10,'node_update','harmony',{component:'SCBNegativeScreen'},'owner'],
    [20,'node_update','harmony',{component:'FormComponent'},'owner'],
    [30,'animation_end','harmony',{scene:'START_APP_ANI_FORM'},'context'],
    [40,'animation_start','harmony',{scene:'LAUNCHER_APP_LAUNCH_FROM_ICON'},'context'],
    [50,'surface_focus','harmony',{scene:'SCBNegativeScreen'},'context'],
    [60,'system_interaction','harmony',{scene:'Systemui:TracestartDropdownPanel'},'context']]};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.deepEqual(v.actions.map(a=>a.view),['icon','feed','panel']);
  assert.equal(v.actions[1].at,50);
});

test('a host task closes on the host exit and does not absorb a guest startup',()=>{
  const raw={gestures:[],events:[
    [5,'animation_start','host',{scene:'GESTURE_TO_RECENTS'},'context'],
    [10,'system_interaction','host',{scene:'ENTER_RECENT'},'context'],
    [20,'system_interaction','guest',{scene:'LAUNCHER_APP_LAUNCH_FROM_WIDGET'},'context'],
    [25,'system_interaction','guest',{scene:'LAUNCHER_APP_LAUNCH_FROM_RECENTS'},'context'],
    [30,'system_interaction','host',{scene:'EXIT_RECENT'},'context']]};
  const v=timeline({run:{side:'target'},cards:[],raw}).visual;
  assert.equal(v.tasks.length,1);
  assert.equal(v.tasks[0].confirmedAt,10);
  assert.equal(v.tasks[0].end,30);
  assert.equal(v.actions[2].view,'widget');
});

test('pause needs a low-motion tail and an observed task scene on the same layer',()=>{
  const view=(scene,layer='harmony',lastY=504)=>{
    const raw={gestures:[['complete','harmony',[[0,200,990],[120000,200,500],[180000,201,502],[230000,201,lastY]]]],
      events:[[0,'bounds','harmony',{width:500,height:1000},'context'],
        [235000,'animation_start',layer,{scene},'context'],
        [900000,'animation_start',layer,{scene:'GESTURE_TO_HOME'},'context']]};
    return timeline({run:{side:'target'},cards:[],raw}).visual;
  };
  const task=view('GESTURE_TO_RECENTS').tasks[0];
  assert.equal(task.begin,120000);
  assert.equal(task.recents.b-task.begin,110000);
  assert.equal(task.end,900000);
  assert.equal(view('GESTURE_TO_HOME').tasks.length,0);
  assert.equal(view('GESTURE_TO_RECENTS','guest').drags[0].type,'unbound');
  assert.equal(view('GESTURE_TO_RECENTS','harmony',410).tasks[0].recents.hold,undefined);
});
test('a task clear cannot identify an app from a neighboring window or stop alone',()=>{
  const view=(node,scope)=>{
    const raw={gestures:[],events:[
      [0,'launch_from_icon','harmony',{},'package'],[1,'starting_window_add','harmony',{},'context'],
      [2,'scale','harmony',{tag:'Stack',node_id:10,from:[.2,.2],to:[1,1]},'context'],
      [700000,'animation_start','harmony',{scene:'GESTURE_TO_RECENTS'},'context'],
      [900000,'animation_start','harmony',{scene:'CLEAR_1_RECENT_ANI'},'context'],
      [910000,'scale','harmony',{tag:'Stack',node_id:node,from:[.6,.6],to:[.3,.3]},'context'],
      [920000,'ability_stop','harmony',{},scope]]};
    return timeline({run:{side:'target'},cards:[],raw}).visual.tasks[0].removesApp;
  };
  assert.equal(view(10,'owner'),true);
  assert.equal(view(11,'owner'),false);
  assert.equal(view(10,'context'),false);
});

test('guest short video follows host vertical motion only with guest evidence, once per swipe',()=>{
  const raw={platform:'guest',app_name:'com.ss.android.ugc.aweme.lite',
    rs_surfaces:[['display',1,[[0,0,0,500,1000,1000]]]],start_ns:0,end_ns:3000000000,
    gestures:[['complete','host',[[100000,250,850],[400000,250,150]]],
      ['complete','host',[[900000,250,150],[1200000,250,850]]]]};
  const view=(events,patch={})=>timeline({run:{side:'target'},cards:[],raw:{...raw,...patch,events}}).visual;
  const scroll=t=>[t,'scroll','guest',{},'owner'];
  const events=[scroll(210000),scroll(440000),[960000,'input_delivery','guest',{},'owner']];
  const v=view(events),pos=(v,t)=>pageOffset(v,pageAt(v,t),t).clip;
  assert.equal(v.profile.name,'抖音极速版');
  assert.equal(v.motion.swipes.length,0);
  assert.deepEqual(v.drags.map(x=>x.type),['unbound','unbound']);
  assert.deepEqual([1500000,1050000,820000,250000,0].map(t=>pos(v,t)),[0,.65,1,.35,0]);
  assert.equal(view([]).motion.turns.length,0);
  assert.equal(view([[210000,'scroll','host',{},'owner']]).motion.turns.length,0);
  assert.equal(view([[210000,'scroll','guest',{},'context']]).motion.turns.length,0);
  assert.equal(view(events,{app_name:'com.tencent.mm'}).motion.turns.length,0);
  const noFinger=view([scroll(100000),scroll(350000),scroll(1100000)],{gestures:[]});
  assert.deepEqual([1600000,900000,400000,0].map(t=>pos(noFinger,t)),[2,1,.5,0]);
  assert.equal(noFinger.contacts.length,0);
});

test('Android and guest app actions drive one estimated turn without borrowing system channels',()=>{
  for(const platform of ['android','guest']){
    const sequence=(actions,kind='input_dispatch',matched=1)=>actions.map((action,i)=>
      [10000+i*50000,kind,platform,{action,app_channel:matched},kind==='input_delivery'?'owner':'context']);
    const view=(events,gestures=[])=>timeline({run:{side:'target'},cards:[],raw:{
      platform,events,gestures,app_name:'com.ss.android.ugc.aweme.lite',start_ns:0,end_ns:1e9,
      rs_surfaces:[['display',1,[[0,0,0,500,1000,1000]]]]}}).visual;
    const up=sequence(['0','2','1']);
    const owner=sequence(['ACTION_DOWN','ACTION_MOVE','ACTION_UP'],'input_delivery');
    const v=view([...up,...owner,[125000,'scroll',platform,{},'owner']].sort((a,b)=>a[0]-b[0]));
    assert.equal(v.motion.turns.length,1);
    assert.equal(v.contacts.length,0);
    assert.equal(pageOffset(v,undefined,60000).clip,0); // first MOVE
    assert.equal(pageOffset(v,undefined,85000).clip,.5);
    assert.equal(view(owner).motion.turns.length,1);
    assert.equal(view(sequence(['DOWN','MOVE','UP'],'input_dispatch',0)).motion.turns.length,0);
    for(const actions of [['0','1'],['0','2','3'],['DOWN','MOVE'],['0','261','2','1']])
      assert.equal(view(sequence(actions)).motion.turns.length,0);
    if(platform==='guest'){
      const down=view(up,[['complete','host',[[0,200,120],[120000,200,800]]]]);
      assert.equal(pageOffset(down,undefined,400000).clip,-1);
      const cancelled=sequence(['0','2','3']);
      cancelled.splice(1,0,[30000,'input_delivery','guest',{},'owner']);
      assert.equal(view(cancelled,[['complete','host',[[0,200,120],[120000,200,800]]]]).motion.turns.length,0);
      assert.equal(view(up,[['complete','host',[[0,20,120],[120000,400,120]]]]).motion.turns.length,0);
    }
  }
});

test('mini program illustration follows the selected app, child process and back stack across cuts',()=>{
  for(const platform of ['harmony','android','guest']){
    const rows=['启动微信','下滑调出最近小程序页面','点击示例小程序','点击菜单','点击人气TOP','点击第一个商品','上划两次下滑两次','返回微信首页','下滑调出最近小程序','点击另一家小程序','点击到店取','向下滑动浏览三次','返回上一层','返回微信主页面','上滑退出微信'];
    const raws=rows.map((name,i)=>({
      test_scene_name:'微信',side:'target',execution_id:1,source_id:'s',operation_index:i,platform,
      app_name:i<2||i===7||i===8||i>=13?'com.tencent.mm':'com.tencent.mm:appbrand0',
      atom_scene_operation:name,thread_id:i<2?1:2,start_ns:i*1e9,end_ns:(i+1)*1e9,
      frames:'0,10000,0;340000,10000,0;',events:i===0?[[900000,'surface_focus',platform==='guest'?'host':platform,{scene:'SCBDesktop'},'context']]:
        [[320000,'text_click',platform,{},'owner']],gestures:[]}));
    const noise={...raws[2],thread_id:9,app_name:'com.ss.android.ugc.aweme',frames:'0,10000,1;10000,10000,1;30000,10000,1;'};
    const {runs}=buildCase({frame:{user_operation_replays:[noise,...raws]}},'微信');
    const ops=runs[0].operations;
    assert.equal(ops[2].raw.thread_id,2);
    assert.equal(timeline(ops[2]).marks.length,0);
    const at=(i,t=800000)=>phoneStateAt(timeline(ops[i]),t);
    assert.equal(at(12).mini.title,'另一家');
    assert.equal(at(2,310000).mini.view,'最近小程序');
    assert.equal(at(2).mini.title,'示例');
    assert.equal(at(3).desktop,false);
    assert.deepEqual(ops.map((_,i)=>at(i).mini?.view),[undefined,'最近小程序','小程序','菜单','人气TOP','商品详情','商品详情',undefined,'最近小程序','小程序','到店取','到店取','小程序',undefined,undefined]);
  }
});

test('only owner mini program routes can open an illustration and current host focus wins',()=>{
  const raw={platform:'guest',app_name:'com.tencent.mm:appbrand2',gestures:[],start_ns:0,end_ns:1e9};
  const route=[420000,'performResume','guest',{component:'com.tencent.mm.plugin.appbrand.ui.AppBrandUI2'},'owner'];
  const screen=(events,t=700000,extra={})=>phoneStateAt(timeline({run:{side:'target'},cards:[],
    raw:{...raw,events,...extra}}),t);
  assert.equal(screen([route],410000).mini,undefined);
  assert.equal(screen([route]).mini.view,'小程序');
  assert.equal(screen([[...route.slice(0,4),'context']]).mini,undefined);
  assert.equal(screen([[0,'performResume','host',route[3],'owner']]).mini,undefined);
  assert.equal(screen([route],700000,{application_identity:{name:'',basis:'conflict'}}).mini,undefined);
  assert.equal(screen([],700000,{atom_scene_operation:'点击菜单'}).mini,undefined);
  const home=[550000,'surface_focus','host',{scene:'SCBDesktop'},'context'];
  assert.equal(screen([route,home]).desktop,true);
  assert.equal(screen([route,home]).mini,undefined);
});

test('a different producer with a drawing series cannot supply mini program jank',()=>{
  const raw={source_id:'s',test_scene_name:'case',execution_id:1,side:'target',thread_id:5,
    operation_index:1,atom_scene_operation:'点击示例小程序',app_name:'com.tencent.mm',platform:'android',
    start_ns:0,end_ns:1e9,gestures:[],events:[[310000,'text_click','android',{},'owner']]};
  const other={...raw,thread_id:8,app_name:'com.ss.android.ugc.aweme',frames:'0,50000,1;'};
  // Both apps can host the same program. Identical owner clicks alone cannot
  // identify the host. An owner-scoped route breaks the tie below.
  for(const records of [[raw,other],[other,raw]]){
    const {runs}=buildCase({frame:{user_operation_replays:records}},'case');
    const track=timeline(runs[0].operations[0]);
    assert.equal(track.visual.profile,undefined);
    assert.equal(phoneStateAt(track,400000).mini,undefined);
  }
  raw.events=[...raw.events,[370000,'performResume','android',{component:'AppBrandUI2'},'owner']];
  const card={test_scene_name:'case',atom_scene_operation:raw.atom_scene_operation,operation_ordinal:1,
    replay_clock:{source_id:'s',thread_id:8},drawing_timeline:{series_id:'other',positions:[0]}};
  const {runs,owners}=buildCase({frame:{user_operation_replays:[other,raw],items:[card],
    drawing_series:{other:{execution_id:1,target:other.frames}}}},'case');
  const track=timeline(runs[0].operations[0]);
  assert.equal(track.visual.profile.name,'微信');
  assert.equal(owners.get(card).ref.otherThread,true);
  assert.equal(track.marks.length,0);
  assert.equal(phoneStateAt(track,400000).mini.title,'示例');
});

const miniHosts=['com.tencent.mm','com.eg.android.AlipayGphone','com.ss.android.ugc.aweme','com.baidu.searchbox','com.smile.gifmaker'];
function miniFlow(app,platform,steps,scene='购物流程'){
  const rows=steps.flatMap(([name,events=[],extra={}],i)=>{
    const raw={test_scene_name:scene,side:'target',execution_id:4,source_id:'s',operation_index:i,
      app_name:app,thread_id:5,platform,start_ns:i*1e9,end_ns:(i+1)*1e9,
      atom_scene_operation:name,events,gestures:[],...extra};
    return [raw,{...raw,app_name:'unknown',thread_id:9,events:[],frames:'0,20000,1;'}];
  });
  return buildCase({frame:{user_operation_replays:rows}},scene).runs[0].operations;
}
test('five hosts use one mini stack across main and private processes on three platforms',()=>{
  for(const app of miniHosts)for(const platform of ['harmony','android','guest']){
    const touch=[[240000,'text_click',platform,{},'owner']];
    const ops=miniFlow(app,platform,[
      ['打开最近小程序',touch],['点击示例小程序',touch,{app_name:app+':worker',thread_id:8}],
      ['点击菜单',touch],['点击第一个商品',touch],['返回上一层',touch],['退出小程序',touch]]);
    const at=(i,t=600000)=>phoneStateAt(timeline(ops[i]),t);
    assert.equal(at(4).mini?.view,'菜单',app+' '+platform);
    assert.equal(at(1,200000).mini.view,'最近小程序');
    assert.equal(at(1).mini.title,'示例');
    assert.equal(at(3).mini.view,'商品详情');
    assert.equal(at(5).mini,undefined);
    assert.equal(timeline(ops[3]).marks.length,0);
  }
});

test('resolved private processes select their parent artwork without guessing a mini page',()=>{
  for(const app of miniHosts)for(const platform of ['harmony','android','guest']){
    const name=app+':worker7',observed=name.slice(-15);
    const identity={app_name:observed,application_identity:{name,observed,basis:'framework_suffix'}};
    const touch=[[240000,'text_click',platform,{},'owner']];
    const ops=miniFlow(app,platform,[['首页',touch,identity],['打开示例小程序',touch,identity],['点击菜单',touch,identity]]);
    const at=i=>phoneStateAt(timeline(ops[i]),600000);
    assert.equal(at(0).mini,undefined);
    assert.equal(at(1).mini?.title,'示例',app+' '+platform);
    assert.equal(at(2).mini?.view,'菜单');
  }
});

test('owner route boundaries and connected mini pages are seekable within a single operation',()=>{
  const route=(us,component,from)=>[us,'nav_destination','harmony',{component,from},'owner'];
  const [op]=miniFlow(miniHosts[1],'harmony',[['浏览',[
    route(100000,'MiniProgramPage','HomePage'),route(300000,'ProductDetailPage','MiniProgramPage'),
    route(510000,'MiniProgramPage','ProductDetailPage'),route(780000,'HomePage','MiniProgramPage')]]]);
  const track=timeline(op);
  assert.deepEqual([900000,610000,400000,220000,0].map(t=>phoneStateAt(track,t).mini?.view),
    [undefined,'小程序','商品详情','小程序',undefined]);
});

test('a mini stack cannot follow a different host, an ambiguous identity or an ordinary web page',()=>{
  const ops=miniFlow(miniHosts[0],'android',[['打开示例小程序'],['点击菜单',[],{app_name:miniHosts[1],frames:'0,1;400000,1;'}]]);
  assert.equal(phoneStateAt(timeline(ops[1]),600000).mini,undefined);
  for(const component of ['WebView','AppBrandUI2','MyMiniProgramPage','MenuActivity']){
    const raw={app_name:miniHosts[2],platform:'android',gestures:[],events:[[100,'performResume','android',{component},'owner']]};
    const track=timeline({run:{side:'target'},raw,cards:[]});
    assert.equal(phoneStateAt(track,900000).mini,undefined);
  }
});

test('script prefixes do not select a host or a page and alternative verbs share the same navigation',()=>{
  const prefix='微信-打开最近小程序-应用内操作-点击商品-';
  for(const host of miniHosts){
    const steps=['点开「山海」智能小程序','选择线下自提入口','回退到上一级','进入在线挂号','转到下一页','退回上层'];
    const ops=miniFlow(host,'android',steps.map((name,i)=>[prefix+(i+10)+'、 '+name]));
    const pages=ops.map(op=>phoneStateAt(timeline(op),800000).mini);
    assert.equal(pages[0].title,'山海');
    assert.deepEqual(pages.map(p=>p.view),['小程序','到店取','小程序','预约','预约','小程序']);
    assert.equal(ops[0].name,prefix+'10、 '+steps[0]);
  }
});

test('short script steps, free-form objects and ordinary host pages remain distinct',()=>{
  const ops=miniFlow(miniHosts[2],'harmony',[['1、访问云朵小程序'],['2、轻触春季专区'],
    ['3、单击购物袋'],['4、离开小程序'],['点击示例小程序-未知-页面-5、点击菜单']]);
  const pages=ops.map(op=>phoneStateAt(timeline(op),800000).mini);
  assert.equal(pages[1].label,'春季专区');
  assert.equal(pages[2].view,'购物车');
  assert.equal(pages[3],undefined);
  assert.equal(pages[4],undefined);
});

function scriptTracks(app,names,patch={}){
  const rows=names.map((name,i)=>({test_scene_name:'脚本',side:'target',source_id:'s',execution_id:4,
    operation_index:i,atom_scene_operation:name,app_name:app,platform:'harmony',thread_id:2,
    start_ns:i*1e9,end_ns:(i+1)*1e9,gestures:[],events:[],...patch[i]}));
  return buildCase({frame:{user_operation_replays:rows}},'脚本').runs[0].operations.map(timeline);
}

test('foreground follows navigation, not alternating decoder, control and WebView updates',()=>{
  for(const platform of ['harmony','android','guest']){
    const route=platform==='harmony'?'nav_destination':'performResume';
    const events=[[0,route,platform,{component:'MainActivity'},'owner'],
      [130000,'node_update',platform,{component:'EmbeddedWebView'},'owner'],
      [700000,route,platform,{component:'ArticleWebPage'},'owner']];
    const media_tracks=[['video_output',3,[[100000,1],[300000,3],[500000,5],[800000,8]]],
      ['web_draw',6,[[200000,2],[400000,4],[600000,6]]]];
    const [t]=scriptTracks('快手',['浏览'],{0:{platform,events,media_tracks}});
    for(const us of [110000,210000,310000,410000,610000,810000,210000]){
      const p=phoneStateAt(t,us).pageState;
      assert.equal(p.kind,us<700000?'video':'web');
      if(us===210000)assert.equal(p.embeddedWeb.line,2);
    }
    const [plain]=scriptTracks('example.app',['浏览'],{0:{platform,media_tracks}});
    assert.equal(phoneStateAt(plain,410000).pageState.kind,'video');
  }
});

test('a gap in media samples freezes the picture without claiming playback or navigating',()=>{
  const media_tracks=[['video_render',1,[[10000,1]]],['web_draw',2,[[870000,2]]]];
  const [t]=scriptTracks('example.app',['浏览'],{0:{media_tracks,events:[
    [0,'nav_destination','harmony',{component:'MainPage'},'owner']]}});
  const held=phoneStateAt(t,900000).pageState;
  assert.equal(held.kind,'video');
  assert.equal(held.source,undefined);
  assert.equal(held.embeddedWeb.line,2);
});

test('use measured intervals, resolving only missing directions from a matching operation count',()=>{
  for(const platform of ['android','guest']){
    const events=[10000,620000].flatMap(t=>['0','2','1'].map((action,i)=>
      [t+i*50000,'input_dispatch',platform,{action,app_channel:1},'context']));
    const replay=name=>scriptTracks('快手',[name],{0:{platform,events}})[0].visual;
    const v=replay('上滑1次，下滑1次');
    assert.deepEqual(v.motion.turns.map(([,m])=>[m.a,m.b,m.step]),[[10000,110000,1],[620000,720000,-1]]);
    assert.equal(v.scrollHint,undefined);
    assert.equal(pageOffset(v,null,400000).clip,1);
    assert.equal(pageOffset(v,null,900000).clip,0);
    assert.equal(replay('下滑三次').motion.turns.some(([,m])=>m.namedDirection),false);
  }
});

test('guest MOMO uses dispatch timing for illustrated swipes and centered taps, never measured contacts',()=>{
  const send=(at,action)=>[at,'input_dispatch','guest',{action,app_channel:1,window_key:8},'context',at];
  const events=[send(100000,'DOWN'),send(200000,'MOVE'),send(400000,'UP'),send(600000,'DOWN'),send(700000,'UP')];
  const view=(label,events)=>scriptTracks('momo',[label],{0:{platform:'guest',events}})[0].visual;
  const v=view('下滑两次',events);
  assert.deepEqual(v.motion.turns.map(([,g])=>[g.a,g.move,g.b,g.step]),[[100000,200000,400000,-1]]);
  assert.equal(pageOffset(v,null,150000).rows,0);
  assert.equal(pageOffset(v,null,300000).rows,-1.5);
  assert.equal(pageOffset(v,null,450000).rows,-3);
  assert.equal(v.gestureHints[0][1].illustration,-1);
  assert.equal(v.gestureHints[1][1].illustration,0);
  assert.equal(v.contacts.length,0);
  assert.equal(v.scrollHint,undefined);
  assert.ok(view('上滑两次',[send(10000,'MOVE')]).scrollHint);
  assert.equal(view('点击消息',events.slice(3)).gestureHints[0][1].illustration,0);
  assert.equal(view('上滑一次',[[1,'scroll','guest',{},'owner'],...events]).scrollHint,undefined);
});

test('owner delivery coordinates beat a conflicting scroll label without borrowing notify or host positions',()=>{
  const events=[0,2,1].map((action,i)=>[10000+i*100000,'input_delivery','guest',
    {action,x:10,y:20+i*100},'owner',i]);
  const view=events=>scriptTracks('momo',['上滑一次'],{0:{platform:'guest',events}})[0].visual;
  const v=view(events);
  assert.equal(v.gestureHints[0][1].basis,'delivery');
  assert.equal(v.motion.turns[0][1].step,-1);
  assert.equal(v.scrollHint,undefined);
  const both=view(events.flatMap(([at,,,p])=>[
    [at-1000,'input_dispatch','guest',{action:p.action,app_channel:1,window_key:3},'context'],
    [at,'input_delivery','guest',p,'owner']]));
  assert.deepEqual(both.gestureHints.map(([,g])=>g.basis),['delivery']);
  assert.deepEqual(both.motion.turns.map(([,g])=>g.step),[-1]);
  const horizontal=view(events.map(([t,k,l,p,s],i)=>[t,k,l,{...p,x:i*200,y:20},s]));
  assert.equal(horizontal.motion.turns.length,0);
  assert.equal(horizontal.scrollHint,undefined);
  assert.equal(view(events.map(e=>[e[0],'input_notify','guest',e[3],'context'])).gestureHints.length,0);
  assert.equal(view(events.map(e=>[e[0],e[1],'host',e[3],'owner'])).gestureHints.length,0);
});

test('completed callback samples motion at frame start and never imports later input',()=>{
  for(const platform of ['harmony','android','guest']){
    const [t]=scriptTracks('快手',['滑动'],{0:{platform,frames:'0,130000;150000,20000;'}});
    const at=us=>phoneStateAt(t,us).motionAt;
    assert.deepEqual([129999,130000,169999,170000,130000].map(at),[-1,0,0,150000,0]);
  }
});

test('a mismatched launch label or package cannot trigger a desktop tap or a phase anchor',()=>{
  for(const platform of ['harmony','android','guest']){
    const app='com.ss.android.ugc.aweme',layer=platform==='guest'?'host':platform;
    const start=(name,events=[])=>scriptTracks(app,[name],{0:{platform,events}})[0];
    for(const t of [start('启动另一应用'),start('启动直播'),start('启动抖音',[
      [50000,'launch_from_icon',layer,{package:'another.app'},'owner']])]){
      assert.equal(t.visual.launch,undefined);
      assert.equal(t.visual.launchHint,undefined);
      assert.equal(t.start,0);
    }
    const good=start('浏览',[[50000,'launch_from_icon',layer,{package:app},'package']]);
    assert.equal(good.visual.launch,50000);
    assert.equal(good.visual.icon,undefined);
  }
});

test('playlist changes follow selected song and repeated skips, measured clicks win over script counts',()=>{
  const names=['1、首页浏览，上滑2次，下滑2次，重复2次','2、点击每日推荐查看歌单','3、点击播放第一首歌曲','4、点击下一首，重复5次','5、点击暂停播放','6、返回音乐主界面','7、滑动返回Home页'];
  for(const app of ['网易云','QQ音乐','酷狗音乐']){
    const tracks=scriptTracks(app,names);
    const at=(i,t=900000)=>phoneStateAt(tracks[i],t);
    assert.equal(at(4).script.view,'暂停');
    assert.equal(at(4).script.index,5);
    assert.equal(at(3,180000).script.index,1);
    assert.equal(at(5).script,undefined);
    assert.equal(at(6).desktop,true);
    const rows=t=>pageOffset(tracks[0].visual,null,t).rows;
    assert.deepEqual([0,250000,500000,750000,1000000].map(rows),[0,6,0,6,0]);
    const clicks=[120000,600000].map(t=>[t,'text_click','harmony',{},'owner']);
    const measured=scriptTracks(app,names,{3:{events:clicks}});
    assert.equal(phoneStateAt(measured[3],800000).script.index,2);
    assert.equal(measured[3].visual.points.filter(e=>e[1]==='contact').length,0);
  }
});

test('search and live illustration have their own lifetime, no synthetic media, contacts or routes',()=>{
  for(const app of ['抖音极速版','快手']){
    const names=['启动'+app,'点击搜索框，进入搜索页面','输入示例关键字','点击搜索，进入搜索结果页',
      '点击直播，进入直播间','滑动浏览直播页面，上滑5次，下滑5次','返回'+app+'主界面','滑动返回Home页'];
    const tracks=scriptTracks(app,names);
    const state=(i,t=800000)=>phoneStateAt(tracks[i],t);
    assert.equal(state(2).script.query,'示例关键字');
    assert.equal(state(3).script.view,'搜索结果');
    assert.equal(state(4).script.view,'直播间');
    assert.equal(state(5).pageState?.source,undefined);
    assert.equal(pageOffset(tracks[5].visual,null,500000).clip,5);
    assert.equal(pageOffset(tracks[5].visual,null,1000000).clip,0);
    assert.equal(state(6).script,undefined);
    assert.equal(state(7).desktop,true);
    assert.equal(tracks[5].visual.points.length,0);
  }
});

test('short video labels change feed, topics, author and comments independently of the host',()=>{
  const actions=['点击推荐，切换到推荐页面','上滑5次，下滑5次浏览推荐页','点击热点，切换到热点页面',
    '点击的第1个热点视频播放','点击up主头像，查看up主信息','上滑5次，下滑5次浏览up主页',
    '点击up主迪哥视频播放','点击查看适配右侧的评论','返回应用主页面'];
  const expected=['推荐','推荐','热点','视频','作者主页','作者主页','视频','评论',undefined];
  for(const app of ['抖音极速版','快手','哔哩哔哩']){
    const tracks=scriptTracks(app,actions);
    assert.deepEqual(tracks.map(t=>phoneStateAt(t,900000).script?.view),expected);
    assert.equal(phoneStateAt(tracks[7],100000).script.view,'视频');
    assert.equal(phoneStateAt(tracks[5],800000).script.kind,'list');
    assert.equal(phoneStateAt(tracks[7],800000).script.back.view,'视频');
  }
});

test('dispatch and delivery time one action, ordinary foreground transitions drop the illustration',()=>{
  const events=[[50000,'input_dispatch','guest',{action:'1',app_channel:1},'context'],
    [120000,'input_delivery','guest',{action:'1'},'owner'],[220000,'input_delivery','guest',{action:'UP'},'owner']];
  const tracks=scriptTracks('QQ音乐',['播放第2首','点击下一首，重复5次','浏览'],{
    0:{platform:'guest'},1:{platform:'guest',events},
    2:{platform:'guest',events:[[260000,'performResume','guest',{component:'MainActivity'},'owner']]}});
  assert.equal(phoneStateAt(tracks[1],90000).script.index,1);
  assert.equal(phoneStateAt(tracks[1],300000).script.index,3);
  assert.equal(phoneStateAt(tracks[2],400000).script,undefined);
});

test('real motion and application identity barriers override label suggestions',()=>{
  const [track]=scriptTracks('抖音',['上滑5次，下滑5次'],{0:{events:[[100000,'scroll','harmony',{},'owner']]}});
  assert.equal(track.visual.scrollHint,undefined);
  const ops=scriptTracks('支付宝',['打开商店小程序','进入商品分类','点击购物车'],{
    1:{application_identity:{name:'',basis:'conflict'}}});
  assert.equal(phoneStateAt(ops[1],900000).mini,undefined);
  assert.equal(phoneStateAt(ops[2],900000).mini,undefined);
});

test('Chinese scroll counts move only the illustration and keep the original operation clock',()=>{
  const [track]=scriptTracks('快手',['上划两次下滑两次，循环两轮']);
  assert.equal(track.end,1000000);
  assert.equal(track.visual.contacts.length,0);
  assert.equal(pageOffset(track.visual,null,250000).clip,2);
  assert.equal(pageOffset(track.visual,null,500000).clip,0);
  assert.equal(pageOffset(track.visual,null,750000).clip,2);
});

test('embedded WebView output cannot navigate away from the active content between operations',()=>{
  for(const [app,action,view] of [['快手','进入直播间','直播间'],['抖音','点开直播','直播间'],['QQ音乐','播放第一首','播放']]){
    for(const platform of ['harmony','android','guest']){
      const media_tracks=[['web_draw',7,[[200000,31]]],['web_visible',7,[[400000,32]]]];
      const next=scriptTracks(app,[action,'向上滑动'],{0:{platform},1:{platform,media_tracks}})[1];
      assert.equal(phoneStateAt(next,100000).splash,false);
      for(const us of [650000,250000,650000]){
        const state=phoneStateAt(next,us);
        assert.equal(state.script?.view,view);
        assert.notEqual(state.pageState?.kind,'web');
        assert.equal(state.pageState.embeddedWeb.line,us<400000?31:32);
      }
    }
  }
});
test('only the illustration can bridge an unrecorded gap on the same application track',()=>{
  const next=patch=>scriptTracks('快手',['进入直播间','继续浏览'],{1:{start_ns:1100000000,...patch}})[1];
  assert.equal(phoneStateAt(next({}),300000).script?.view,'直播间');
  for(const patch of [{source_id:'other'},{thread_id:9},{operation_index:3},{app_name:'网易云'},
    {application_identity:{basis:'conflict',name:''}}])
    assert.equal(phoneStateAt(next(patch),300000).script,undefined);
});
test('foreground web navigation wins, while embedded draws keep the measured video source',()=>{
  const media_tracks=[['video_output',3,[[100000,41]]],['web_draw',6,[[200000,42],[500000,43]]]];
  const events=[[400000,'nav_destination','harmony',{component:'ArticleWebPage'},'owner']];
  const t=scriptTracks('抖音',['进入直播间','打开详情'],{1:{media_tracks,events}})[1];
  const page=phoneStateAt(t,300000);
  assert.equal(page.pageState.source.kind,'video_output');
  assert.equal(page.pageState.embeddedWeb.kind,'web_draw');
  assert.equal(phoneStateAt(t,600000).script,undefined);
  assert.equal(phoneStateAt(t,600000).pageState.kind,'web');
});
test('launch and desktop evidence beat volume on both producer and recording selection',()=>{
  const base={test_scene_name:'脚本',side:'target',source_id:'s',execution_id:4,operation_index:1,
    atom_scene_operation:'启动快手',app_name:'快手',platform:'harmony',thread_id:2,
    start_ns:0,end_ns:1e9,gestures:[],events:[],frames:'100,30;200,30;300,30;'};
  const desktop=[5000,'surface_focus','harmony',{scene:'SCBDesktop'},'context'];
  const entry=[440000,'launch_from_icon','harmony',{package:'快手'},'package'];
  const select=rows=>buildCase({frame:{user_operation_replays:rows}},'脚本').runs[0].operations[0];
  for(const source_id of ['s','other']){
    const target={...base,source_id,thread_id:9,events:[desktop,entry],frames:'700000,60;'};
    const op=select([base,target]);
    assert.equal(op.raw.thread_id,9);
    assert.equal(timeline(op).visual.launch,440000);
    assert.equal(select([base,{...target,events:[desktop]}]).raw.thread_id,9);
    assert.equal(select([base,{...target,events:[[100,'launch_from_icon','harmony',{package:'other'},'owner']]}]).raw.thread_id,2);
    const home=[base,{...target,events:[desktop]}].map(r=>({...r,atom_scene_operation:'返回桌面'}));
    assert.equal(select(home).raw.thread_id,9);
  }
});

test('operation name alone cannot manufacture a launch or pre-roll',()=>{
  for(const platform of ['android','guest','harmony']){
    for(const stages of [[],[[350000,900000]]]){
      const [t]=scriptTracks('快手',['1、打开快手'],{0:{platform,stages,frames:'480000,10000;'}});
      const first=stages[0]?.[0]??480000;
      assert.equal(t.start,0);
      assert.equal(t.visual.launchHint,undefined);
      assert.equal(t.visual.start,undefined);
      assert.equal(phoneStateAt(t,first-1).desktop,true);
      assert.equal(phoneStateAt(t,first).page,true);
      assert.equal(phoneStateAt(t,first).splash,false);
      assert.equal(phoneStateAt(t,0).page,false);
    }
    const [empty]=scriptTracks('快手',['启动快手'],{0:{platform}});
    assert.equal(empty.visual.start,undefined);
    assert.equal(empty.start,0);
    const [active]=scriptTracks('快手',['启动快手'],{0:{platform,frames:'500000,20000;',
      events:[[50000,'performResume',platform,{},'owner']]}});
    assert.equal(active.visual.launchHint,undefined);
    assert.equal(active.visual.start,undefined);
  }
});

test('cold start evidence allows an illustrated desktop without adding measured contacts or launch anchors',()=>{
  for(const platform of ['android','guest','harmony']){
    const events=[[0,'bind',platform,{},'owner'],[10000,'activityStart',platform,{},'owner']];
    const [t]=scriptTracks('快手',['1、启动快手'],{0:{platform,events}});
    assert.ok(t.start<0);
    assert.equal(phoneStateAt(t,t.start).desktop,true);
    assert.equal(phoneStateAt(t,t.start).page,false);
    assert.equal(phoneStateAt(t,800000).page,true);
    assert.equal(t.visual.launch,undefined);
    assert.equal(t.visual.contacts.length,0);
    assert.equal(t.end,1000000);
    assert.equal(t.visual.signals.length,events.length);
    const [resume]=scriptTracks('快手',['恢复前台'],{0:{platform,events:[[0,'performResume',platform,{},'owner']]}});
    assert.equal(resume.start,0);
    assert.equal(resume.visual.launchHint,undefined);
  }
});

test('home to app illustration clears inherited desktop, without masking later measured home focus',()=>{
  const desktop=[900000,'surface_focus','harmony',{scene:'SCBDesktop'},'context'];
  const tracks=scriptTracks('快手',['回桌面','启动应用','继续浏览'],{0:{events:[desktop]},1:{frames:'400000,20000;'},2:{events:[desktop]}});
  assert.equal(phoneStateAt(tracks[1],tracks[1].start).desktop,true);
  assert.equal(phoneStateAt(tracks[1],700000).page,true);
  assert.equal(phoneStateAt(tracks[2],400000).page,true);
  assert.equal(phoneStateAt(tracks[2],950000).desktop,true);
  assert.equal(scriptTracks('微信',['启动示例小程序'])[0].visual.launchHint,undefined);
});
test('a music or live page keeps its foreground when an embedded web control draws',()=>{
  const media_tracks=[['web_draw',7,[[200000,37]]]];
  const control=[100000,'node_update','harmony',{component:'EmbeddedWebView'},'owner'];
  for(const [app,component,expected] of [['QQ音乐','MusicPage','music'],['抖音','LiveRoomPage','video']]){
    const [first,next]=scriptTracks(app,['浏览','滑动'],{
      0:{events:[[0,'nav_destination','harmony',{component},'owner']]},
      1:{events:[control],media_tracks}});
    const page=phoneStateAt(next,300000).pageState;
    assert.equal(globalThis.PerfSageReplay.illustratedPage(first.visual.profile,page).kind,expected);
    assert.equal(page.embeddedWeb.line,37);
  }
});

test('a chart from a different thread cannot displace the only pair of application page tracks',()=>{
  const {counterpart,frameOperation,pageComparison}=globalThis.PerfSageReplay;
  const bound={source_id:'b',thread_id:22,start_ns:0,end_ns:1e9};
  const a={side:'target',platform:'harmony',test_scene_name:'launch',execution_id:4,operation_index:1,
    atom_scene_operation:'open',source_id:'a',thread_id:11,start_ns:0,end_ns:1e9,
    frames:'40000,10000;',events:[],gestures:[],page_evidence:{routes:[],features:[]}};
  const b={...a,...bound,side:'baseline'};
  a.page_comparison={peer:bound,status:'unknown',target_only:[],baseline_only:[]};
  const item={test_scene_name:'launch',atom_scene_operation:'open',operation_ordinal:1,
    replay_clock:{source_id:'a',thread_id:99},drawing_timeline:{series_id:'system',positions:[0,0]}};
  const system={execution_id:4,target_tid:99,baseline_tid:98,target_source:'a',baseline_source:'b',
    target:'0,80000,1;',baseline:'0,50000,1;',operation_duration_us:[1e6,1e6]};
  const lane={execution_id:4,operation_ordinal:1,target:{source_id:'a',thread_id:11},baseline:bound};
  const {owners,runs}=buildCase({frame:{user_operation_replays:[b,a],items:[item],drawing_series:{system}},
    overview:{operation_comparison:{rows:[{...a,operation_alignment:[lane]}]}}},'launch');
  const selected=owners.get(item),op=selected.op;
  assert.equal(pageComparison(op,counterpart(runs,op))?.status,'unknown');
  assert.deepEqual(timeline(op).frames,[[40000,10000]]);
  assert.equal(timeline(op).marks.length,0);
  const chart=frameOperation(selected);
  assert.equal(chart.raw,undefined);
  assert.equal(timeline(chart).marks[0].at,0);
  assert.equal(pageComparison(chart,counterpart(runs,chart)),undefined);
});

test('drawing card supplies its baseline frames even with no separate baseline replay or jank card',()=>{
  const a=card('target-a',1,1200);
  a.drawing_timeline={series_id:'paired',positions:[200,420]};
  const series={execution_id:'internal-1',baseline_source:'base-b',baseline_tid:17,
    target:'200,100,1;',baseline:'120,70;420,55,1;',operation_duration_us:[1000,900],
    intervals:[{target:[[0,1000]],baseline:[[0,900]]}],events:{target:[],baseline:[[12,'resume','',1]]}};
  const {owners,runs}=buildCase({frame:{items:[a],drawing_series:{paired:series}}},'用例');
  const peer=globalThis.PerfSageReplay.counterpart(runs,owners.get(a).op);
  assert.equal(peer?.run.side,'baseline');
  assert.equal(peer.source,'base-b');
  assert.equal(peer.raw,undefined);
  assert.equal(timeline(peer).end,900);
  assert.deepEqual(timeline(peer).frames,[[120,70],[420,55,1]]);
  assert.deepEqual(timeline(peer).stages,[[0,900]]);
  assert.deepEqual(timeline(peer).events,series.events.baseline);
  assert.equal(timeline(peer).marks[0].at,420);
  assert.equal(globalThis.PerfSageReplay.counterpart(runs,peer),owners.get(a).op);
});
test('a paired frame uses its own source and thread even when a different application owns the main replay',()=>{
  const a=card('a',1,1250),b=card('a',1,1470);
  const data={frame:{items:[a,b],drawing_series:{},user_operation_replays:[]}};
  for(const [i,item] of [a,b].entries()){
    const id='s'+i;
    item.drawing_timeline={series_id:id,positions:[250+i*220,200]};
    item.replay_clock.thread_id=10+i;
    data.frame.drawing_series[id]={target:(250+i*220)+',80,1;',baseline:'200,60;',baseline_source:'b'+i,
      baseline_tid:20+i,execution_id:4,operation_duration_us:[1000,1000]};
    for(const side of ['target','baseline']){
      const raw={test_scene_name:'用例',atom_scene_operation:'打开',operation_index:1,side,platform:'android',
        start_ns:1000000,end_ns:2000000,source_id:side==='target'?'a':'b'+i,execution_id:side==='target'?4:6+i,
        thread_id:(side==='target'?10:20)+i,gestures:[],events:[],frames:'1,10;2,10;'};
      data.frame.user_operation_replays.push(raw);
      if(side==='baseline')data.frame.user_operation_replays.push({...raw,thread_id:99,frames:'1,10;2,10;3,10;'});
    }
  }
  const {owners,runs}=buildCase(data,'用例');
  for(const [i,item] of [a,b].entries()){
    const selected=owners.get(item);
    const current=globalThis.PerfSageReplay.frameOperation(selected);
    const peer=globalThis.PerfSageReplay.counterpart(runs,current);
    assert.equal(current.raw.thread_id,10+i);
    assert.equal(peer.raw.thread_id,20+i);
    assert.equal(peer.run.id,6+i);
    assert.equal(peer.series,current.series);
    assert.equal(peer.source,'b'+i);
    assert.deepEqual(timeline(current).marks.map(x=>x.at),[250+i*220]);
    assert.equal(timeline(peer).frames[0][0],200);
  }
});

test('VRI corroborates the resumed root only on the application layer, until the matching callback finishes',()=>{
  for(const platform of ['android','guest']){
    const events=[[0,'performResume',platform,{component:'MusicPage'},'owner'],
      [110000,'performResume',platform,{component:'ArticleWebPage'},'owner'],
      [115000,'draw',platform,{},'owner'],[210000,'draw',platform,{activity_draw:1},'owner']];
    const track=patch=>scriptTracks('example.app',['浏览'],{0:{platform,events:patch,frames:'0,10000;110000,30000;205000,30000;'}})[0];
    const t=track(events);
    for(const us of [140000,234999,235000,140000])
      assert.equal(phoneStateAt(t,us).pageState.kind,us<235000?'music':'web');
    assert.equal(phoneStateAt(track(events.slice(0,3)),140000).pageState.kind,'web');
  }
});
test('app focus and draw can release desktop on Harmony, a host cannot resume its guest',()=>{
  for(const platform of ['harmony','guest']){
    const layer=platform==='guest'?'host':platform;
    const events=[[0,'surface_focus',layer,{scene:'SCBDesktop'},'context'],
      [210000,'surface_focus',layer,{scene:'AppWindow',node:'1',focus_line:4},'context']];
    const [t]=scriptTracks('example.app',['浏览'],{0:{platform,events}});
    assert.equal(phoneStateAt(t,205000).desktop,true);
    assert.equal(phoneStateAt(t,220000).desktop,platform==='guest');
  }
});

test('separated list bursts support label directions without fabricating contacts',()=>{
  for(const platform of ['harmony','android','guest']){
    const events=[10000,520000].map(at=>[at,'scroll',platform,{},'owner']);
    const [t]=scriptTracks('QQ音乐',['上滑一次，下滑一次'],{0:{platform,events}});
    const v=t.visual;
    assert.equal(v.contacts.length,0);
    assert.equal(v.scrollHint,undefined);
    assert.ok(pageOffset(v,null,400000).rows>0);
    assert.equal(pageOffset(v,null,900000).rows,0);
  }
});

test('inflating feed children is not gallery navigation, an actual gallery route still wins',()=>{
  for(const platform of ['harmony','android','guest']){
    const route=platform==='harmony'?'nav_destination':'performResume';
    const events=[[0,route,platform,{component:'HomeActivity'},'owner'],
      [110000,'view_type',platform,{component:'PhotosGestureLayout'},'owner'],
      [520000,route,platform,{component:'GalleryPage'},'owner']];
    const [t]=scriptTracks('快手',['浏览'],{0:{platform,events}});
    const skin=us=>illustratedPage(t.visual.profile,phoneStateAt(t,us).pageState).kind;
    assert.equal(pageAt(t.visual,330000).feature,'PhotosGestureLayout');
    assert.deepEqual([100000,330000,600000,330000].map(skin),['video','video','gallery','video']);
  }
});

test('list illustrations use verified times and only assign unambiguous directions',()=>{
  for(const platform of ['android','guest']){
    const events=[10000,620000].flatMap(t=>['0','2','1'].map((action,i)=>
      [t+i*50000,'input_dispatch',platform,{action,app_channel:1},'context']));
    const replay=name=>scriptTracks('QQ音乐',[name],{0:{platform,events}})[0].visual;
    const v=replay('上滑一次下滑一次');
    assert.deepEqual([20000,85000,400000,640000,900000].map(t=>pageOffset(v,null,t).rows),[0,1.5,3,3,0]);
    assert.equal(v.contacts.length,0);
    assert.deepEqual(replay('上滑三次').motion.turns.map(([,g])=>g.step),[1,1]);
    assert.equal(replay('上滑两次下滑一次').motion.turns.length,0);
    assert.equal(replay('浏览').motion.turns.length,0);
  }
});

test('unrelated controls and background outputs cannot displace an established route',()=>{
  for(const platform of ['harmony','android','guest']){
    const route=platform==='harmony'?'nav_destination':'performResume';
    for(const [component,expected] of [['MusicPage','music'],['GalleryPage','gallery'],['ChatPage','chat'],
      ['MapPage','map'],['ArticleWebPage','web'],['VideoPage','video']]){
      const events=[[0,route,platform,{component},'owner']];
      for(const first of ['web_draw','video_output','preview_output']){
        const media_tracks=[first,...['web_draw','video_output','preview_output'].filter(x=>x!==first)]
          .map((kind,i)=>[kind,3+i,[[100000+i*100000,i+1]]]);
        const [t]=scriptTracks('org.example.product',['浏览'],{0:{platform,events,media_tracks}});
        for(const us of [50000,110000,210000,310000,110000])
          assert.equal(phoneStateAt(t,us).pageState.kind,expected,platform+' '+component+' '+first);
      }
    }
    for(const component of ['GalleryPage','VideoView','AlbumSet','TrackList','MapWidget','ChatPage']){
      const events=[[0,route,platform,{component:'MainPage'},'owner'],
        [50000,'draw',platform,{},'owner'],[110000,'view_type',platform,{component},'owner']];
      const [t]=scriptTracks('org.example.product',['浏览'],{0:{platform,events}});
      assert.equal(phoneStateAt(t,210000).pageState.kind,'list');
    }
  }
});

test('explicit foreground evidence wins over callback volume only within one recording',()=>{
  for(const platform of ['harmony','android','guest']){
    const row={source_id:'s',test_scene_name:'mixed',execution_id:5,side:'target',platform,
      gestures:[],start_ns:0,end_ns:1e9,operation_index:1,atom_scene_operation:'浏览'};
    const background={...row,thread_id:10,app_name:'example.background',frames:'0,5000;15000,5000;30000,5000;',
      events:[[500,'draw',platform,{},'owner']]};
    const primary={...row,thread_id:20,app_name:'example.content',frames:'1000,10000;',
      application_identity:{name:'example.content',basis:'observed',observed:'example.content'},
      events:platform==='harmony'?[[4000,'surface_focus',platform,{scene:'AppWindow',node:'3',focus_line:4},'context']]:
        [[4000,'input_focus',platform,{package:'example.content',state:'true'},'context']]};
    const pick=rows=>buildCase({frame:{user_operation_replays:rows}},'mixed').runs[0].operations[0];
    for(const rows of [[background,primary],[primary,background]]){
      const op=pick(rows);
      assert.equal(op.raw,primary);
      assert.deepEqual(timeline(op).frames,[[1000,10000]]);
    }
    for(const events of [[],[[4000,'draw',platform,{activity_draw:1},'owner']],
        [[4000,'input_focus',platform,{package:'example.other',state:'true'},'context']],
        [[4000,'input_focus',platform,{package:'example.content',state:'false'},'context']],
        [[4000,'draw','host',{activity_draw:1},'owner']],
        [[4000,'draw',platform,{activity_draw:1},'context']]]){
      assert.equal(pick([background,{...primary,events}]).raw,background);
    }
  }
});

test('foreground label needs explicit window focus, not an icon name, host input or an unqualified focus callback',()=>{
  const name='org.sample.reader',identity={basis:'observed',name,observed:name};
  for(const platform of ['android','guest']){
    const events=[[50000,'performResume',platform,{component:'ReaderActivity'},'owner'],
      [100000,'draw',platform,{activity_draw:1},'owner'],
      [200000,'focus_change',platform,{state:''},'owner'],
      [300000,'focus_change',platform,{state:'true'},'owner'],
      [400000,'focus_change',platform,{state:'false'},'owner']];
    const track=patch=>scriptTracks(name,['启动应用'],{0:{platform,application_identity:identity,events,...patch}})[0];
    const t=track({});
    assert.deepEqual([200000,300000,400000,330000].map(us=>phoneStateAt(t,us).foreground?.name),
      [undefined,name,undefined,name]);
    assert.equal(phoneStateAt(track({events:events.filter(e=>e[1]!=='draw')}),350000).foreground,undefined);
    assert.equal(phoneStateAt(track({application_identity:{basis:'conflict',name:''}}),350000).foreground,undefined);
    if(platform==='guest')assert.equal(phoneStateAt(track({events:events.map(e=>[e[0],e[1],'host',e[3],e[4]])}),350000).foreground,undefined);
  }
});
test('missing focus still identifies the replay track without granting it foreground',()=>{
  const {applicationBadge}=globalThis.PerfSageReplay;
  const name='com.tencent.qqmusic';
  for(const platform of ['android','guest','harmony']){
    const input=platform==='harmony'?'text_click':'input_delivery';
    const sample=extra=>scriptTracks(name,['浏览'],{0:{platform,frames:'100,100;',application_identity:{name,basis:'observed'},
      events:[[50,input,platform,{},'context',1],[300,input,platform,{},'owner',42]],...extra}})[0];
    const t=sample({});
    const badge=(t,us)=>applicationBadge(phoneStateAt(t,us),us);
    const suffix=platform==='guest'?'（客体）':'';
    assert.deepEqual([0,199,200,300,220].map(us=>badge(t,us).text),
      ['回放应用','回放应用','绘制应用','本步输入','绘制应用'].map(s=>s+'：QQ音乐'+suffix));
    assert.match(badge(t,300).title,/Trace 行 42/);
    assert.equal(badge(t,300).known,false);
    assert.equal(phoneStateAt(t,300).foreground,undefined);
    assert.deepEqual(t.visual.foreground,[]);
    const noFrames=sample({frames:''});
    assert.equal(badge(noFrames,200).text,'当前前台：未确认');
    assert.equal(badge(noFrames,300).text,'本步输入：QQ音乐'+suffix);
    if(platform==='guest'){
      const host=sample({events:[[20,input,'host',{},'owner']]});
      assert.equal(badge(host,300).text,'绘制应用：QQ音乐（客体）');
    }
    for(const extra of [{application_identity:{name:'',basis:'conflict'}},
      {application_identity:{name,basis:'declared',observed:''}},{stage_basis:'system_events'}])
      assert.equal(badge(sample(extra),300).text,platform==='guest'&&!extra.stage_basis?'客体应用未识别':'当前前台：未确认');
    assert.equal(badge(sample({application_identity:undefined}),300).text,'报告应用：QQ音乐'+suffix);
  }
});

test('verified 15-byte identities and legacy exact matches are not arbitrary comm suffixes',()=>{
  for(const [name,basis,expected] of [['com.tencent.mqq','short_name','QQ'],['com.immomo.momo','short_name','陌陌'],
      ['homs.vassistant','short_name','系统助手'],['org.demo.reader','verified_package','org.demo.reader'],
      ['.tencent.wechat','short_name',undefined],['org.demo.reader','short_name',undefined],
      ['com.tencent.mqq','conflict',undefined],['com.tencent.wechat','framework_suffix','微信']]){
    const [t]=scriptTracks(name,['浏览'],{0:{application_identity:{name,basis},frames:'0,10;',
      events:[[20,'surface_focus','harmony',{scene:'AppWindow',node:'9',focus_line:1},'context',2]]}});
    assert.equal(phoneStateAt(t,10).foreground,undefined);
    assert.equal(phoneStateAt(t,20).foreground?.name,expected);
  }
});

test('recents animation identifies a system scene without claiming focus or a guest app',()=>{
  const {applicationBadge}=globalThis.PerfSageReplay;
  for(const [platform,layer,scene] of [['guest','host','GESTURE_TO_RECENTS'],['harmony','harmony','GESTURE_TO_RECENTS'],
      ['android','android','LAUNCHER_APP_SWIPE_TO_RECENTS']]){
    const [t]=scriptTracks('com.tencent.mqq',['上滑'],{0:{platform,stage_basis:'system_events',
      events:[[100,'system_interaction',layer,{scene},'context',15]]}});
    const s=phoneStateAt(t,500);
    assert.equal(s.foreground,undefined);
    assert.equal(applicationBadge(s,500).text,'系统场景：多任务');
  }
});

test('same-step application route uses timed focus only, retaining return trips and source lines',()=>{
  const a='com.tencent.mqq',b='com.tencent.wechat';
  const focus=(at,pkg)=>[at,'input_focus','android',{package:pkg,state:'true'},'context',at+1];
  const [t]=scriptTracks(a,['跳转'],{0:{platform:'android',application_identity:{name:a,basis:'verified_package'},
    events:[focus(20,a),focus(30,a),focus(70,b),focus(90,a)]}});
  assert.deepEqual(t.appRoute.map(x=>[x.at,x.name,x.line]),[[20,'QQ',21],[70,'微信',71],[90,'QQ',91]]);
  assert.equal(phoneStateAt(t,50).foreground.package,a);
  assert.equal(phoneStateAt(t,80).foreground.package,b);
});

test('a legacy drawing series names only its own card, never the operation or another thread',()=>{
  const op={app:'com.tencent.qqmusic',run:{side:'baseline'},series:{baseline:'0,1000;'},
    cards:[{otherThread:true,clock:{},card:{app_name:'com.tencent.qqmusic'}},
      {position:0,clock:{},card:{app_name:'com.tencent.mm'}}]};
  const t=timeline(op),s=phoneStateAt(t,500);
  assert.equal(globalThis.PerfSageReplay.applicationBadge(s,500).text,'报告应用：微信');
  assert.equal(s.foreground,undefined);
});

test('guest dispatcher evidence is visible alongside host focus, with separate window loss',()=>{
  const {applicationBadge}=globalThis.PerfSageReplay;
  const name='com.tencent.qqmusic',platform='guest';
  const focus=(at,state,window_key)=>[at,'input_focus',platform,{package:name,state,window_key},'context',at];
  const [t]=scriptTracks(name,['浏览'],{0:{platform,application_identity:{name,basis:'window_owner'},
    focus_context:[[-20,'surface_focus','host',{scene:'SCBDesktop'},10]],
    events:[focus(100,'true',1),focus(200,'true',2),focus(300,'false',1),focus(400,'false',2)]}});
  for(const at of [50,100,300,400,250]){
    const s=phoneStateAt(t,at),badge=applicationBadge(s,at);
    assert.equal(s.foreground.name,'桌面');
    assert.equal(t.visual.coveredAt(at),true);
    assert.equal(badge.text,at>=100&&at<400?'宿主：桌面 · 客体：QQ音乐':'当前前台：桌面');
    if(at===300)assert.match(badge.title,/客体.*Trace 行 200/);
  }
});

test('system focus masks background controls, media and scrolling without deleting trace facts',()=>{
  const name='org.sample.reader';
  const focus=(t,scene)=>[t,'surface_focus','harmony',{scene,node:'1',focus_line:21},'context',22];
  const events=[focus(50000,'SCBDesktop'),[60000,'view_type','harmony',{component:'VideoView'},'owner'],
    [70000,'scroll','harmony',{},'owner'],focus(150000,'AppWindow'),focus(220000,'SCBControlCenter'),
    focus(270000,'SCBDesktop')];
  const media_tracks=[['web_draw',8,[[110000,13]]]];
  const [t]=scriptTracks(name,['浏览'],{0:{events,media_tracks,application_identity:{name,observed:name,basis:'observed'}}});
  assert.deepEqual([55000,180000,230000,300000,180000].map(us=>phoneStateAt(t,us).foreground?.name),
    ['桌面',name,'控制中心','桌面',name]);
  assert.equal(t.visual.signals.length,events.length);
  assert.equal(t.visual.media.length,1);
  assert.equal(t.visual.scrolls.length,0);
  assert.equal(phoneStateAt(t,180000).pageState,undefined);
});

test('dispatcher focus is per layer and replay side, including unrelated loss and background app noise',()=>{
  for(const platform of ['android','guest']){
    const channel=(at,pkg,state,layer=platform)=>[at,'input_focus',layer,{state,package:pkg},'context',31];
    const app='org.alpha.reader',other='org.beta.reader';
    const events=[channel(5000,app,'true'),channel(10000,other,'true','host'),
      channel(11000,other,'false'),channel(15000,other,'true'),channel(70000,other,'false')];
    const [t]=scriptTracks(app,['浏览'],{0:{platform,events,application_identity:{name:app,basis:'observed',observed:app},
      media_tracks:[['web_draw',3,[[25000,32]]]]}});
    assert.deepEqual([0,5000,12000,15000,80000,5000].map(us=>phoneStateAt(t,us).foreground?.name),
      [undefined,app,app,other,undefined,app]);
    assert.equal(phoneStateAt(t,35000).pageState,undefined);
  }
});

test('guest focus cannot displace an observed host desktop until a host transition',()=>{
  const app='org.alpha.reader',platform='guest';
  const events=[[100,'surface_focus','host',{scene:'SCBDesktop'},'context'],
    [200,'input_focus','guest',{state:'true',package:app},'context'],
    [300,'system_interaction','guest',{scene:'OPEN_APP'},'context'],
    [400,'input_focus','guest',{state:'true',package:app},'context'],
    [500,'system_interaction','host',{scene:'OPEN_APP'},'context'],
    [600,'input_focus','guest',{state:'true',package:app},'context']];
  const [t]=scriptTracks(app,['浏览'],{0:{platform,events}});
  assert.deepEqual([220,420,520,620].map(us=>phoneStateAt(t,us).foreground?.name),
    ['桌面','桌面',undefined,app]);
});

test('foreground, artwork and callback clock switch together within a recording in either seek direction',()=>{
  for(const platform of ['android','guest','harmony']){
    const a='com.tencent.qqmusic',b='com.tencent.mm';
    const row={source_id:'s',test_scene_name:'switch',execution_id:4,side:'target',platform,gestures:[],
      start_ns:0,end_ns:1e9,operation_index:1,atom_scene_operation:'切换'};
    const channel=(at,pkg,state)=>[at,'input_focus',platform,{package:pkg,state},'context'];
    const surface=(at,scene,tid)=>[at,'surface_focus',platform,{scene,node:String(tid),focus_line:34},'context'];
    const track=(pkg,tid,frames)=>({...row,thread_id:tid,app_name:pkg,frames,
      application_identity:{name:pkg,observed:pkg,basis:'observed'},
      events:platform==='harmony'?(pkg===a?[surface(5000,'AppWindow',tid),surface(195000,'AppBlur',tid),surface(600000,'AppWindow',tid)]:
        [surface(200000,'AppWindow',tid),surface(590000,'AppBlur',tid)]):
        [channel(5000,a,'true'),channel(195000,a,'false'),channel(200000,b,'true'),channel(590000,b,'false'),channel(600000,a,'true')]});
    const one=track(a,10,'0,8000;80000,5000;640000,5000;'),two=track(b,20,'250000,20000;');
    const pick=rows=>timeline(buildCase({frame:{user_operation_replays:rows}},'switch').runs[0].operations[0]);
    for(const basis of ['input','focus']){
      const selected={...two,producer_basis:basis};
      for(const rows of [[one,selected],[selected,one]]){
        const op=buildCase({frame:{user_operation_replays:rows}},'switch').runs[0].operations[0];
        assert.equal(op.raw.thread_id,20);
        const view=timeline(op);
        assert.equal(phoneStateAt(view,100000).foreground.name,'QQ音乐');
        assert.equal(phoneStateAt(view,400000).foreground.name,'微信');
      }
    }
    for(const rows of [[one,two],[two,one],[{...one,frames:'80000,5000;640000,5000;'},{...two,frames:'210000,1000;220000,1000;250000,20000;'}]]){
      const t=pick(rows);
      for(const [us,name,clock] of [[100000,'QQ音乐',80000],[400000,'微信',250000],[800000,'QQ音乐',640000],[400000,'微信',250000]]){
        const state=phoneStateAt(t,us);
        assert.equal(state.foreground?.name,name);
        assert.equal(state.displayTrack.visual.profile.name,name);
        assert.equal(state.motionAt,clock);
        assert.equal(state.unbound,false);
      }
      assert.deepEqual(require('../tools/audit_user_replay.cjs')(rows).reasons,{});
    }
    for(const patch of [{source_id:'another'},{start_ns:1000},{side:'baseline'},{execution_id:6}]){
      const t=pick([one,{...two,...patch}]);
      assert.notEqual(phoneStateAt(t,400000).displayTrack?.visual.profile?.name,'微信');
    }
    if(platform!=='harmony'){
      assert.ok(phoneStateAt(pick([one]),400000).unbound);
      assert.ok(require('../tools/audit_user_replay.cjs')([one]).reasons.focus_without_producer);
    }
  }
});

test('window loss and motion stay attached to the dispatch recipient, even inside the same package',()=>{
  for(const platform of ['android','guest']){
    const app='com.ss.android.ugc.aweme';
    const focus=(us,key,state)=>[us,'input_focus',platform,{window_key:key,state,package:app},'context'];
    const send=(us,key,action)=>[us,'input_dispatch',platform,{action,window_key:key,app_channel:1},'context'];
    const events=[focus(0,1,'true'),focus(5000,2,'true'),focus(6000,1,'false'),
      send(10000,2,'DOWN'),send(50000,1,'MOVE'),send(100000,2,'UP')];
    const [t]=scriptTracks(app,['浏览'],{0:{platform,events,application_identity:{name:app,basis:'observed'}}});
    assert.equal(phoneStateAt(t,70000).foreground.window,2);
    assert.equal(t.visual.inputs.length,2);
    assert.equal(t.visual.motion.turns.length,0);
  }
});

test('unrouted web output remains local even when no page has been identified',()=>{
  for(const platform of ['android','harmony','guest']){
    const media_tracks=[[platform==='harmony'?'web_visible':'web_draw',7,[[10000,31],[40000,32]]]];
    const [t]=scriptTracks('org.generic.viewer',['浏览'],{0:{platform,media_tracks}});
    for(const at of [1000,100000,990000]){
      const state=phoneStateAt(t,at);
      assert.notEqual(state.pageState?.kind,'web');
      assert.equal(state.waiting,false);
      if(at===100000)assert.equal(state.pageState.embeddedWeb.line,32);
    }
  }
});

test('independent captures never compare clocks or import an input window, peer or stale lifecycle',()=>{
  const name='org.sample.reader',platform='android',application_identity={name,basis:'observed'};
  const focus=(at,state)=>[at,'input_focus',platform,{package:name,state,window_key:4},'context',14];
  const next=(patch={})=>scriptTracks(name,['打开','浏览'],{
    0:{platform,application_identity,events:[focus(90000,'true')]},
    1:{platform,application_identity,source_id:'new',thread_id:42,...patch}})[1];
  for(const start_ns of [0,1e9,2e9,3e9,100e9]){
    const t=next({start_ns,end_ns:start_ns+1e9,events:[focus(200000,'true')]});
    const first=phoneStateAt(t,100000).foreground;
    assert.equal(first.name,name);
    assert.equal(first.reference,true);
    assert.equal(first.window,undefined);
    assert.equal(first.line,undefined);
    assert.equal(t.visual.coveredAt(100000),false);
    assert.ok(!phoneStateAt(t,210000).foreground.reference);
  }
  assert.equal(phoneStateAt(next({events:[focus(10,'false')]}),200000).foreground,undefined);
  assert.equal(phoneStateAt(next({application_identity:{name:'org.other.reader',basis:'observed'}}),200000).foreground,undefined);
  assert.equal(phoneStateAt(next({operation_index:3}),200000).foreground,undefined);
});

test('a pre-operation focus checkpoint changes no playable time and is invalidated by a recorded loss',()=>{
  for(const platform of ['android','guest','harmony']){
    const name='org.sample.reader',application_identity={name,basis:'observed'};
    const gain=platform==='harmony'?['surface_focus',platform,{scene:'AppWindow',node:'33',focus_line:1},2]:
      ['input_focus',platform,{package:name,state:'true'},2];
    const loss=platform==='harmony'?['surface_focus',platform,{scene:'AppBlur'},3]:
      ['input_focus',platform,{package:name,state:'false'},3];
    const sample=ctx=>scriptTracks(name,['浏览'],{0:{platform,application_identity,focus_context:ctx}})[0];
    const t=sample([[-700000,...gain]]);
    assert.equal(phoneStateAt(t,0).foreground.name,name);
    assert.equal(t.start,0);
    assert.equal(t.events.length,0);
    assert.equal(phoneStateAt(sample([[-700000,...gain],[-2000,...loss]]),0).foreground,undefined);
  }
});

test('first open and reopening use the same complete track when the only card belongs to another thread',()=>{
  const a={test_scene_name:'switch',source_id:'s',execution_id:4,side:'target',platform:'android',gestures:[],
    start_ns:0,end_ns:1e9,operation_index:1,atom_scene_operation:'browse',thread_id:10,
    frames:'0,7000;80000,5000;640000,5000;',events:[],app_name:'org.demo.primary'};
  const card={test_scene_name:'switch',atom_scene_operation:'browse',operation_ordinal:1,
    replay_clock:{thread_id:20,source_id:'s',start_us:0,callback_us:250000},target:{frame_duration_ms:27}};
  for(const extra of [[],[{...a,thread_id:20,frames:'250000,27000;'}]]){
    const {runs,owners}=buildCase({frame:{user_operation_replays:[a,...extra],items:[card]}},'switch');
    const op=runs[0].operations[0],selected=owners.get(card);
    for(let i=0;i<2;i++){
      assert.ok(selected.ref.otherThread);
      assert.equal(op.cards.find(c=>!c.otherThread),undefined);
      assert.equal(timeline(op).frames.length,3);
      assert.equal(timeline(op).marks.length,0);
      if(extra.length){
        const view=timeline(globalThis.PerfSageReplay.frameOperation(selected));
        assert.deepEqual(view.frames,[[250000,27000]]);
        assert.deepEqual(view.marks.map(m=>m.at),[250000]);
      }
    }
  }
});

test('page handoffs preserve package focus and an explicit loss retains only a historical label',()=>{
  for(const platform of ['harmony','android','guest']){
    const name='org.window.viewer',application_identity={name,basis:'observed'};
    const gain=platform==='harmony'?['surface_focus',platform,{scene:'AppWindow',node:'4',focus_line:1}]:
      ['input_focus',platform,{package:name,state:'true',window_key:1}];
    const loss=platform==='harmony'?['surface_focus',platform,{scene:'AppBlur'}]:
      ['input_focus',platform,{package:name,state:'false',window_key:1}];
    const events=[[100,...gain,'context'],[200,platform==='harmony'?'ability_pause':'performPause',platform,{},'owner'],
      [300,platform==='harmony'?'ability_stop':'performStop',platform,{},'owner'],[400,...loss,'context']];
    const [t]=scriptTracks(name,['浏览'],{0:{platform,events,application_identity}});
    for(const at of [120,220,320,430,220,430]){
      const s=phoneStateAt(t,at);
      assert.equal(s.foreground?.name,at<400?name:undefined);
      assert.equal(s.lastForeground?.name,at>=400?name:undefined);
      assert.equal(t.visual.coveredAt(at),false);
    }
  }
});

test('a launcher transition retains the prior name without claiming the new window',()=>{
  const events=[[100,'surface_focus','harmony',{scene:'AppWindow',node:'4',focus_line:1},'context'],
    [200,'system_interaction','harmony',{scene:'CLOSE_APP'},'context']];
  const name='org.window.viewer';
  const [t]=scriptTracks(name,['浏览'],{0:{platform:'harmony',events,application_identity:{name,basis:'observed'}}});
  const s=phoneStateAt(t,300);
  assert.equal(s.foreground,undefined);
  assert.equal(s.lastForeground.name,name);
  assert.equal(s.lastForeground.switching,true);
});

test('a guest package hint can select artwork but a component cannot grant focus or override the host',()=>{
  const name='com.tencent.qqmusic',application_identity={name,basis:'guest_component',observed:'main'};
  const events=[[100,'performResume','guest',{component:name+'.feature.Player'},'owner'],
    [500,'draw','guest',{activity_draw:1},'owner'],[1000,'focus_change','guest',{state:'true'},'owner'],
    [5000,'input_focus','guest',{package:name,state:'true'},'context']];
  const [t]=scriptTracks('main',['浏览'],{0:{platform:'guest',events,application_identity}});
  assert.equal(t.visual.profile.name,'QQ音乐');
  assert.equal(phoneStateAt(t,3000).foreground,undefined);
  assert.equal(phoneStateAt(t,6000).foreground.name,'QQ音乐');
});

test('client window identity survives a PID change without creating a focus event',()=>{
  for(const platform of ['guest','android']){
    const name='org.reader.mobile.news',application_identity={name,basis:'window_owner',observed:name.slice(-15)};
    const focus=[100,'input_focus',platform,{package:name,state:'true',window_key:9},'context',17];
    const [first,second]=scriptTracks(name,['进入','浏览'],{
      0:{platform,application_identity,thread_id:180,events:[focus]},
      1:{platform,application_identity,thread_id:237,source_id:'second',events:[]}});
    assert.equal(phoneStateAt(first,50).foreground,undefined);
    assert.equal(phoneStateAt(first,200).foreground.window,9);
    const previous=phoneStateAt(second,200).foreground;
    assert.equal(previous.package,name);
    assert.equal(previous.reference,true);
    assert.equal(previous.window,undefined);
  }
});

test('independent producers share only an exact replay step, in either direction',()=>{
  const {counterpart}=globalThis.PerfSageReplay;
  for(const platform of ['android','guest','harmony']){
    const t={platform,side:'target',test_scene_name:'checkout',execution_id:'11',operation_index:3,
      atom_scene_operation:'share',app_name:'org.first',thread_id:100,source_id:'t',
      frames:'0,12000;',start_ns:0,end_ns:1000000000,events:[],gestures:[]};
    const b={...t,side:'baseline',execution_id:11,app_name:'org.other',thread_id:200,source_id:'b'};
    function runs(...rest){
      return buildCase({frame:{user_operation_replays:[t,...rest]}},t.test_scene_name).runs;
    }
    const both=runs(b,{...b,operation_index:5});
    for(const [i,raw] of [[0,b],[1,t]]){
      const peer=counterpart(both,both[i].operations[0]);
      assert.equal(peer.stepOnly,true);
      assert.equal(peer.raw,raw);
      assert.equal(peer.lane,undefined);
      assert.equal(peer.series,undefined);
    }
    for(const patch of [{execution_id:'12'},{execution_id:''},{operation_index:4},{operation_index:null},
                         {atom_scene_operation:'return'},{platform:platform==='guest'?'harmony':'guest'}]){
      const group=runs({...b,...patch});
      assert.equal(counterpart(group,group[0].operations[0]),undefined);
    }
    const ambiguous=runs(b,{...b,source_id:'other'});
    assert.equal(counterpart(ambiguous,ambiguous[0].operations[0]),undefined);
  }
});

test('application changes keep the focus clock, direction and measured contact separate',()=>{
  const {applicationMotion}=globalThis.PerfSageReplay;
  for(const platform of ['harmony','android','guest']){
    const a='org.alpha.music',b='org.beta.store';
    const base={source_id:'one',test_scene_name:'handoff',execution_id:2,platform,side:'target',
      start_ns:0,end_ns:1600000000,operation_index:1,atom_scene_operation:'浏览',
      rs_surfaces:[['display',1,[[0,0,0,1000,2000,1000,1]]]],frames:'0,3000;910000,3000;'};
    const focus=(t,pkg,gain)=>platform==='harmony'?
      [t,'surface_focus',platform,{scene:gain?'AppWindow':'AppBlur',node:pkg===a?'1':'2',focus_line:t},'context']:
      [t,'input_focus',platform,{package:pkg,state:String(gain)},'context'];
    const make=(name,i)=>({...base,app_name:name,thread_id:10+i,application_identity:{name,basis:'observed'},
      gestures:[],events:platform==='harmony'?(i?[focus(780000,b,true)]:[focus(1000,a,true),focus(770000,a,false)]):
        [focus(1000,a,true),focus(770000,a,false),focus(780000,b,true)]});
    const from=make(a,0),to=make(b,1);
    const load=rows=>timeline(buildCase({frame:{user_operation_replays:rows}},'handoff').runs[0].operations[0]);
    const gesture=(x,y,scope)=>['complete',platform,[[500000,x,600],[720000,y,600]],null,scope];
    for(const [x,y,dir] of [[1,501,1],[999,499,-1]]){
      const old={...from,gestures:[gesture(x,y,'owner')]};
      const track=load([old,to]);
      const middle=applicationMotion(track,610000);
      assert.equal(middle.change.kind,'edge');
      assert.equal(middle.direction,dir);
      assert.ok(Math.abs(middle.progress-.25)<.001);
      assert.equal(phoneStateAt(track,610000).foreground.package,a);
      assert.equal(phoneStateAt(track,771000).foreground,undefined);
      assert.equal(phoneStateAt(track,780000).foreground.package,b);
      assert.ok(applicationMotion(track,940000).progress>middle.progress);
      assert.equal(applicationMotion(track,1200000),undefined);
      assert.deepEqual(applicationMotion(track,610000),middle);
      assert.equal(applicationMotion(load([old]),810000),undefined);
    }
    const bg={...from,gestures:[gesture(1,500,'context')]};
    assert.equal(applicationMotion(load([bg,to]),800000).change.kind,'fade');
    const system=[720000,'system_interaction',platform==='guest'?'host':platform,
      {scene:'LAUNCHER_QUICK_SWITCH',duration_us:280000},'context'];
    const track=load([from,{...to,events:[...to.events,system]}]);
    assert.equal(applicationMotion(track,810000).change.kind,'switch');
    assert.equal(applicationMotion(track,810000).change.basis,'系统动效');
    assert.equal(applicationMotion(track,1060000),undefined);
  }
});

test('a separate capture can carry an illustration without carrying focus, gesture, or timing',()=>{
  const {applicationMotion}=globalThis.PerfSageReplay;
  const make=(name,n,command,start)=>({app_name:name,source_id:'source'+n,operation_index:n,
    platform:'android',test_scene_name:'flow',execution_id:8,side:'target',thread_id:n,
    application_identity:{name,basis:'observed'},atom_scene_operation:command,start_ns:start,
    end_ns:start+1e9,frames:'0,8000;',gestures:[],events:[]});
  for(const start of [0,1e9,3e9,1000e9]){
    const a=make('org.example.alpha',1,'浏览',0);
    for(const [command,kind] of [['返回上一个应用','back'],['跳转到外部应用','jump'],['切换任务','switch'],['继续浏览','fade']]){
      const b=make('org.example.beta',2,command,start);
      const load=(row)=>timeline(buildCase({frame:{user_operation_replays:[a,row]}},'flow').runs[0].operations.at(-1));
      const t=load(b);
      assert.equal(applicationMotion(t,100000).change.kind,kind);
      assert.equal(applicationMotion(t,100000).change.drag,undefined);
      assert.equal(phoneStateAt(t,100000).foreground,undefined);
      assert.equal(t.end,1000000);
      assert.equal(load({...b,operation_index:3}).changes.length,0);
      assert.equal(load({...b,application_identity:a.application_identity}).changes.length,0);
    }
  }
});
