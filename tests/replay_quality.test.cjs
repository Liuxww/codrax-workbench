const test=require('node:test');
const assert=require('node:assert/strict');
const audit=require('../tools/audit_user_replay.cjs');
const {fixture,verify}=require('../tools/replay_regression.cjs');
const QA=globalThis.PerfSageReplayQuality;
const replay=globalThis.PerfSageReplay;

function row(platform='android',patch={}){
  return {source_id:'private-recording',side:'target',execution_id:'private-id',
    test_scene_name:'private-case',atom_scene_operation:'private-action',operation_index:1,
    thread_id:11321,app_name:'private.alpha',application_identity:{name:'private.alpha',basis:'observed'},
    platform,start_ns:90000000000,end_ns:91000000000,frames:'0,5000;310000,80000,1;450000,10000;',
    gestures:[],events:[],...patch};
}
function pair(platform){
  const a='private.alpha',b='private.beta';
  const focus=(t,name,on)=>platform==='harmony'?
    [t,'surface_focus',platform,{scene:on?'AppWindow':'AppBlur',node:name,focus_line:761234},'context',761235]:
    [t,'input_focus',platform,{state:String(on),package:name},'context',761236];
  const common=[focus(0,a,true),focus(499000,a,false),focus(500000,b,true)];
  return [a,b].map((name,i)=>row(platform,{app_name:name,thread_id:11321+i,
    application_identity:{name,basis:'observed'},events:platform==='harmony'?(i?common.slice(2):common.slice(0,2)):common}));
}
for(const platform of ['harmony','android','guest']){
  test(platform+' distinguishes a real handoff from an absent producer',()=>{
    const rows=pair(platform);
    for(const deep of [false,true]){
      const r=audit(rows,{deep});
      assert.equal(r.operations,1);
      assert.equal(r.coverage.appSwitch,1);
      assert.equal(r.coverage.transition,1);
      assert.equal(r.coverage.slowMarks,1);
      assert.deepEqual(r.reasons,{});
      const gap=audit([rows[0]],{deep});
      if(platform!=='harmony'){
        assert.equal(gap.counts.gap,1);
        assert.equal(gap.issues[0].reason,'focus_without_producer');
        assert.equal(gap.issues[0].us,500000);
      }
    }
  });
  test(platform+' replay-only fixture has stable aliases and detects behavior drift',()=>{
    const rows=pair(platform);
    rows[0].events.push([510000,'performResume',platform,{component:'private-route',text:'private-text'},'owner',761238],
      [530000,'system_interaction',platform,{scene:'private-secret'},'owner',761239]);
    rows[0].gestures=[['complete',platform,[[10,50,110,761248],[20,70,80,761249]],'private-window','owner']];
    const original=JSON.stringify(rows);
    const saved=fixture(rows,audit);
    assert.equal(JSON.stringify(rows),original);
    assert.doesNotMatch(JSON.stringify(saved),/private|76123|76124|90000000000|11321/);
    assert.equal(saved.expected.coverage.transition,1);
    assert.equal(verify(JSON.parse(JSON.stringify(saved)),audit).ok,true);
    saved.rows[0].frames='0,5000;';
    saved.rows[1].frames='0,5000;';
    const diff=verify(saved,audit);
    assert.equal(diff.ok,false);
    assert.ok(diff.changed.includes('steps'));
  });
}
test('event fidelity separates mapped context, owner frames, inferred input and real touches',()=>{
  const raw=row('harmony',{events:[
    [12,'route_load','harmony',{component:'HalfPage60'},'owner',1],
    [14,'page_show','harmony',{},'owner',2],
    [17,'scale','harmony',{tag:'Column',node_id:2,producer:4,to:[.8,.8]},'context',3],
    [19,'system_interaction','harmony',{scene:'ACE_CLICK'},'owner',4],
    [700000,'scroll_by','harmony',{node_id:8,offset:2.5},'owner',5]]});
  const step=audit([raw]).steps[0];
  assert.equal(step.fidelity.geometryTotal,1);
  assert.equal(step.fidelity.geometryMapped,1);
  assert.equal(step.fidelity.contextNodes,1);
  assert.equal(step.fidelity.gestureHints,1);
  assert.equal(step.fidelity.gestureLinked,0);
  assert.equal(step.fidelity.gesturePercent,null);
  assert.equal(step.fidelity.framePercent,67);
  assert.equal(step.fidelity.pageLevel,'已确认');
  assert.equal(step.fidelity.appResolved,true);
  assert.equal(step.focus,false);
  const sample=fixture([raw],audit);
  assert.equal(sample.rows[0].events.at(-1)[3].offset,2.5);
  assert.equal(verify(sample,audit).ok,true);
});

test('identity audit separates unresolved tracks, system scenes and confirmed application routes',()=>{
  const sample=patch=>audit([row('guest',patch)]).steps[0];
  const short=sample({application_identity:{name:'.tencent.wechat',basis:'short_name'}});
  assert.equal(short.identity,'unresolved');
  assert.equal(short.app,undefined);
  const system=sample({stage_basis:'system_events',thread_id:null,frames:'',
    application_identity:{name:'',basis:'system_scene'},events:[[1,'surface_focus','host',{scene:'SCBDesktop'},'context']]});
  assert.equal(system.identity,'system');
  const step=audit(pair('android')).steps[0];
  assert.equal(step.app,'private.alpha → private.beta');
  assert.equal(step.identity,'resolved');
  assert.deepEqual(step.appRoute.map(x=>x.at),[0,500000]);
});

test('recording boundary carries a rendered illustration only, never a new focus',()=>{
  const a=row('android',{events:[[0,'input_focus','android',{state:'true',package:'private.alpha'},'context']]});
  for(const start of [1,2e9,9e12]){
    const b=row('android',{source_id:'other',operation_index:2,start_ns:start,end_ns:start+1e9,
      application_identity:{name:'private.beta',basis:'observed'},atom_scene_operation:'返回'});
    const r=audit([a,b]);
    assert.equal(r.coverage.handoffIllustration,1);
    assert.equal(r.steps[1].focus,false);
    assert.equal(r.reasons.focus_without_producer,undefined);
  }
});
test('Harmony icon animation and OPEN_APP share an unowned expanding system window',()=>{
  const display=['display','screen',[[0,0,0,500,1000,1000]]];
  const samples=[[147837,60,400,100,200,29],[207837,0,0,500,1000,1000]];
  const window=['window','w',samples];
  const events=[[4000,'surface_focus','harmony',{scene:'SCBDesktop'},'context'],
    [29000,'launch_from_icon','harmony',{package:'org.example'},'context'],
    [98502,'animation_start','harmony',{scene:'LAUNCHER_APP_LAUNCH_FROM_ICON'},'context',81],
    [99666,'system_interaction','harmony',{scene:'OPEN_APP'},'context',82]];
  const raw=row('harmony',{stage_basis:'system_events',frames:'',thread_id:null,app_name:'',
    application_identity:{basis:'system_scene',name:''},events,rs_surfaces:[display,window]});
  const build=r=>replay.timeline({run:{side:'target'},cards:[],raw:r});
  const t=build(raw),at=us=>replay.phoneStateAt(t,us);
  assert.deepEqual(t.visual.actions.slice(-2).map(a=>[a.at,a.line]),[[98502,81],[99666,82]]);
  assert.equal(t.visual.launch,undefined);
  assert.equal(t.fidelity.appResolved,false);
  for(const us of [98501,98502,99665,99666,147836]){
    assert.equal(at(us).panel,undefined);
    assert.equal(at(us).home,true);
    assert.equal(at(us).page,false);
  }
  assert.equal(at(147837).splash,true);
  assert.deepEqual(at(147837).primary.rect,samples[0]);
  assert.equal(at(177837).primary.rect[3],300);
  assert.equal(at(207837).primary.rect[3],500);
  assert.equal(at(98502).panel,undefined);
  assert.equal(build({...raw,rs_surfaces:[display,window,['window','other',samples]]}).visual.systemWindow,null);
  const unrelated={...raw,events:[...events.slice(0,-1),[99666,'system_interaction','harmony',{scene:'CLOSE_APP'},'context']]};
  assert.equal(replay.phoneStateAt(build(unrelated),98502).panel.view,'icon');
  for(const deep of [false,true]){
    assert.deepEqual(audit([raw],{deep}).reasons,{system_launch_only:1});
    assert.equal(audit([unrelated],{deep}).reasons.check_window_flash,1);
  }
});

for(const platform of ['android','guest']){
  test(platform+' preserves coordinate-free dispatch timing without claiming a measured gesture',()=>{
    const send=(us,action,id=2)=>[us,'input_dispatch',platform,{action,window_key:id,app_channel:1},'context',us];
    const focus=(us,state)=>[us,'input_focus',platform,{package:'private.alpha',state,window_key:2},'context'];
    const down=send(1000,'0'),move=send(4000,'2'),up=send(78000,'1');
    const build=events=>row(platform,{events:[focus(0,'true'),...events]});
    const track=r=>replay.timeline({run:{side:'target'},cards:[],raw:r});
    const raw=build([down,[2500,'input_delivery',platform,{},'owner',45],move,send(5000,'MOVE'),up,
      send(320000,'DOWN'),send(397000,'UP')]);
    const t=track(raw);
    assert.deepEqual(t.visual.gestureHints.map(([a,h])=>[a,h.move,h.b,h.type,h.coords]),[
      [1000,4000,78000,'input',[]],[320000,undefined,397000,'input',[]]]);
    assert.equal(t.visual.contacts.length,0);
    assert.equal(t.fidelity.gestureLinked,0);
    assert.equal(t.fidelity.gestureHints,2);
    assert.deepEqual(audit([raw]).reasons,{input_without_position:1});
    for(const events of [[down,move,send(78000,'CANCEL')],[down,move,send(78000,'UP',3)],
        [down,move,focus(5000,'false'),focus(6000,'true'),up],[down,move]]){
      assert.equal(track(build(events)).visual.gestureHints.length,0);
    }
  });
}

test('host contacts never count as guest callbacks or a guest gesture',()=>{
  const data=row('guest',{rs_surfaces:[['display','d',[[0,0,0,800,1200,1000,1]]]],
    gestures:[['complete','host',[[100,50,110],[200,70,80]],1,'owner']],
    events:[[480000,'input_delivery','guest',{},'owner',166]]});
  const r=audit([data]);
  assert.equal(r.coverage.hostGesture,1);assert.equal(r.coverage.guestGesture,0);
  assert.equal(r.steps[0].contacts,0);
  assert.deepEqual(r.issues.map(x=>[x.status,x.reason,x.us,x.line]),[['gap','input_without_position',480000,166]]);
});
test('a full swipe without page evidence is a gap, a tap or cancelled swipe is not',()=>{
  const r=row('harmony',{rs_surfaces:[['display','d',[[0,0,0,800,1200,1000,1]]]],
    gestures:[['complete','harmony',[[100,50,1000],[210000,50,90]],null,'owner']]});
  assert.equal(audit([r]).reasons.unbound_swipe,1);
  r.gestures[0][0]='cancelled';
  assert.equal(audit([r]).reasons.unbound_swipe,undefined);
  r.gestures[0][0]='complete';r.gestures[0][2][1][2]=995;
  assert.equal(audit([r]).reasons.unbound_swipe,undefined);
});
test('selection never falls back to a different execution, source, side or operation',()=>{
  const a=row(),b={...a,side:'baseline',source_id:'baseline'};
  const report={frame:{user_operation_replays:[a,b,{...a,source_id:'again',execution_id:'new'}]}};
  const result=audit(report);
  const {runs}=replay.buildCase(report,a.test_scene_name);
  assert.equal(result.paired,0);assert.equal(result.coverage.stepOnly,1);
  const item=result.steps.find(s=>s.side==='baseline');
  assert.equal(replay.reviewOperation(runs,item).raw,b);
  for(const field of ['source','ordinal','executionId','side','name'])
    assert.equal(replay.reviewOperation(runs,{...item,[field]:'wrong'}),undefined);
  assert.equal(replay.reviewOperation([...runs,...runs],item),undefined);
});
for(const platform of ['harmony','guest','android']){
  test(platform+' separates step-only playback, timeline pairing and bound page evidence',()=>{
    const kind=platform==='harmony'?'router_page':'performResume';
    const track=(name,patch={})=>row(platform,{...patch,
      events:[[4000,kind,platform,{component:name},'owner',4]],
      page_evidence:{routes:[[4000,kind,name,4]],features:[]}});
    const a=track('privateA'),b=track('privateB',{side:'baseline',source_id:'other',thread_id:17});
    const lane=({source_id,thread_id,start_ns,end_ns})=>({source_id,thread_id,start_ns,end_ns});
    a.page_comparison={peer:lane(b),status:'different_route',target_only:[],baseline_only:[]};
    const report={frame:{user_operation_replays:[a,b]}};
    const only=audit(report);
    assert.equal(only.paired,0);
    assert.equal(only.coverage.stepOnly,1);
    assert.equal(only.pageComparison.different_route,0);
    assert.equal(only.steps[0].pair,'step');
    assert.equal(only.steps[0].pageComparison,undefined);
    report.overview={operation_comparison:{rows:[{test_scene_name:a.test_scene_name,
      atom_scene_operation:a.atom_scene_operation,operation_alignment:[{target:lane(a),baseline:lane(b),
        execution_id:a.execution_id,operation_ordinal:1}]}]}};
    for(const deep of [true,false]){
      const bound=audit(report,{deep});
      assert.equal(bound.paired,1);
      assert.equal(bound.coverage.stepOnly,0);
      assert.equal(bound.counts.clean,2);
      assert.equal(bound.pageComparison.different_route,1);
      assert.equal(bound.steps.find(s=>s.side==='target').pageComparison,'different_route');
      assert.equal(bound.steps.find(s=>s.side==='baseline').pageComparison,undefined);
    }
    a.page_comparison.peer.start_ns++;
    const mismatch=audit(report);
    assert.equal(mismatch.paired,1);
    assert.equal(mismatch.pageComparison.different_route,0);
    assert.equal(mismatch.pageComparison.unavailable,1);
    delete a.page_comparison;
    assert.deepEqual(audit(report).pageComparison,mismatch.pageComparison);
  });
}
test('explicit coverage holes stay in the denominator and are not playable',()=>{
  const a=row();
  const report={frame:{user_operation_replays:[a]},overview:{operation_execution_coverage:{
    operation_index_coverage:[{test_case_name:a.test_scene_name,test_case_execution_id:a.execution_id,
      source_ids:[a.source_id],side:'target',operation_sequence:[[1,a.atom_scene_operation],[2,'missing']]}]}}};
  const r=audit(report);
  assert.equal(r.operations,2);
  assert.equal(r.reasons.missing_replay,1);
  assert.equal(r.steps[QA.samples(r,1)[0]].ordinal,2);
});
test('sampling is bounded, deterministic and gives confirmed errors priority',()=>{
  const r=audit([row('android',{events:Array.from({length:500},(_,i)=>
    [i*1000,'performResume','android',{component:'Page'+i},'owner'])})],{deep:false});
  assert.equal(r.coverage.limited,1);assert.equal(r.samples,144);
  const steps=Array.from({length:200},(_,i)=>({...r.steps[0],status:i===199?'error':'clean'}));
  assert.equal(QA.samples({steps})[0],199);
  assert.equal(QA.samples({steps}).length,12);
  assert.deepEqual(QA.samples({steps}),QA.samples({steps}));
});
test('saved timing errors, hard cuts and seek differences fail independently',()=>{
  // Isolate a faulty renderer so the test does not overwrite process globals.
  const fs=require('node:fs'),vm=require('node:vm');
  const code=fs.readFileSync(require.resolve('../static/replay_quality.js'),'utf8');
  const run=patch=>{
    const env={PerfSageReplay:{...replay,...patch}};
    vm.runInNewContext(code,env);
    return env.PerfSageReplayQuality.audit(pair('android'),{deep:true});
  };
  assert.equal(run({slowRange:m=>[m.at+1,m.at+2]}).reasons.invalid_slow_window,1);
  assert.equal(run({applicationMotion:()=>undefined}).reasons.check_hard_cut,1);
  let count=0;
  assert.equal(run({pageOffset:(...args)=>({...replay.pageOffset(...args),rows:count++})}).reasons.seek_mismatch,1);
});

test('redaction keeps card-only jank clocks and system-only launches',()=>{
  const a=row('harmony',{frames:'0,5000;100000,80000;450000,10000;'});
  const b=row('harmony',{stage_basis:'system_events',operation_index:2,atom_scene_operation:'private-launch',
    frames:'',events:[[75000,'system_interaction','harmony',{scene:'OPEN_APP'},'owner',761234]]});
  const input={frame:{user_operation_replays:[a,b],items:[{frame_key:'private-card',operation_ordinal:1,
    test_scene_name:a.test_scene_name,atom_scene_operation:a.atom_scene_operation,
    target:{frame_duration_ms:80,details:'private-detail'},
    replay_clock:{source_id:a.source_id,thread_id:a.thread_id,start_us:90000000,end_us:91000000,callback_us:90100000}}]}};
  const original=audit(input);
  assert.equal(original.coverage.slowMarks,1);
  assert.equal(original.reasons.system_launch_only,1);
  const saved=fixture(input,audit);
  assert.doesNotMatch(JSON.stringify(saved),/private|761234|90100000|11321/);
  assert.equal(saved.expected.coverage.slowMarks,1);
  assert.equal(saved.expected.steps[1][5].includes('system_launch_only'),true);
  assert.ok(verify(JSON.parse(JSON.stringify(saved)),audit).ok);
});

test('empty observed tracks count toward strict batch gaps even without a timed finding',()=>{
  const data=[row('android',{frames:''})];
  const r=audit(data);
  assert.equal(r.steps[0].insufficient,true);
  assert.equal(r.counts.gap,1);
  assert.equal(r.passPercent,0);
  assert.equal(r.flagged,1);
});
