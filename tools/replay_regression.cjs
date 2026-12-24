// Keep a replayable structural fixture. Only explicit enums and numeric
// geometry/timing cross this boundary. No application strings, route names,
// input text, paths, report cards, screenshots or original source identities.
const {createHash}=require('node:crypto');
const digest=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
function redact(frame){
  const rows=frame.user_operation_replays;
  const {knownSignal,knownScene,knownMedia}=globalThis.PerfSageReplay;
  const names=new Map(),origins=new Map();
  function id(domain,key){
    if(key==null)return undefined;
    if(!names.has(domain))names.set(domain,new Map());
    const map=names.get(domain);
    if(!map.has(String(key)))map.set(String(key),map.size+1);
    return map.get(String(key));
  }
  const pkg=x=>x?'qa.application.p'+id('app',x.split(':')[0]):undefined;
  const number=n=>Number.isFinite(n)?n:undefined;
  const layer=x=>['guest','host','harmony','android'].includes(x)?x:undefined;
  const scope=x=>['context','owner','package'].includes(x)?x:undefined;
  const line=x=>id('line',x);
  const tid=x=>id('tid',x);
  function params(p){
    const q={};
    for(const k of ['duration_us','width','height','first','last','activity_draw','app_channel','x','y','dx','dy','offset','distance','progress'])
      if(Number.isFinite(p[k])||typeof p[k]==='boolean')q[k]=p[k];
    for(const k of ['window_key','window_id','node','node_id','parent_id','producer','event_id','frame_id','subject_pid'])
      if(p[k]!=null)q[k]=id(k==='subject_pid'?'tid':k==='node_id'||k==='parent_id'?'node':k,p[k]);
    if(p.focus_line!=null)q.focus_line=line(p.focus_line);
    if(p.package)q.package=pkg(p.package);
    if(p.component)q.component='Page'+id('component',p.component);
    if(typeof p.from==='string')q.from='Page'+id('component',p.from);
    if(knownScene(p.scene))q.scene=p.scene;
    if(['true','false','1','0'].includes(p.state))q.state=p.state;
    if(['0','1','2','3','down','up','move','cancel','ACTION_DOWN','ACTION_MOVE','ACTION_UP','ACTION_CANCEL'].includes(p.action))q.action=p.action;
    if(p.tag==='Stack')q.tag='Stack';
    for(const k of ['from','to','rect'])if(Array.isArray(p[k]))q[k]=p[k].map(number);
    return q;
  }
  for(const r of rows)origins.set(r.source_id,Math.min(origins.get(r.source_id)??Infinity,r.start_ns));
  const clockFrames=text=>(text||'').split(';').filter(Boolean)
    .map(x=>x.split(',').map(n=>number(Number(n))).join(',')+';').join('');
  const operationName=(operation='')=>{
    const cues=operation.match(/返回|退回|切回|切换|跳转|唤起|拉起|上滑|下滑|点击|启动/g)||[];
    return 'Step '+id('operation',operation)+' '+cues.join(' ');
  };
  const cleanRows=rows.map(r=>{
    const app=pkg(r.application_identity?.name||r.app_name),basis=r.application_identity?.basis;
    const events=[];
    for(const [at,k,l,p,s,n] of r.events)if(knownSignal(k)&&layer(l)){
      const clean=params(p);
      if(['system_interaction','surface_focus','animation_start','animation_end'].includes(k)&&!clean.scene)continue;
      events.push([number(at),k,l,clean,scope(s),line(n)]);
    }
    const origin=origins.get(r.source_id);
    const row={
      test_scene_name:'Case '+id('scene',r.test_scene_name),execution_id:id('execution',r.execution_id),
      operation_index:r.operation_index!=null&&Number.isSafeInteger(+r.operation_index)?+r.operation_index:undefined,
      atom_scene_operation:operationName(r.atom_scene_operation||''),
      source_id:'trace-'+id('source',r.source_id),side:r.side==='baseline'?'baseline':'target',
      thread_id:tid(r.thread_id),app_name:app,platform:layer(r.platform),
      start_ns:r.start_ns-origin,end_ns:r.end_ns-origin,
      prelude_start_us:number(r.prelude_start_us),context_launch_us:number(r.context_launch_us),
      focus_lookback_us:number(r.focus_lookback_us),
      producer_basis:['input','focus','declared','volume'].includes(r.producer_basis)?r.producer_basis:undefined,
      stage_basis:['single_drawing','operation_alignment','system_events'].includes(r.stage_basis)?r.stage_basis:undefined,
      stages:r.stages?.map(([start,end,index,n,matched])=>[number(start),number(end),number(index),number(n),matched===true]),
      frames:clockFrames(r.frames),
      page_context:r.page_context?.filter(e=>knownSignal(e[1])&&layer(e[2]))
        .map(([t,k,l,p,n])=>[number(t),k,l,params(p),line(n)]),
      events,focus_context:r.focus_context?.filter(e=>knownSignal(e[1])&&layer(e[2]))
        .map(([t,k,l,p,n])=>[number(t),k,l,params(p),line(n)]),
      gestures:r.gestures.filter(x=>layer(x[1])).map(([state,l,samples,window,s])=>[
        ['complete','partial','cancelled','incomplete'].includes(state)?state:'partial',l,
        samples.map(([t,x,y,n])=>[number(t),number(x),number(y),line(n)]),id('window_key',window),scope(s)]),
      rs_surfaces:r.rs_surfaces?.filter(x=>['window','display','candidate','card'].includes(x[0]))
        .map(([role,node,points])=>[role,String(id('node',node)),points.map(([t,x,y,w,h,a,n])=>
          [number(t),number(x),number(y),number(w),number(h),number(a),line(n)])]),
      media_tracks:r.media_tracks?.filter(x=>knownMedia(x[0])).map(([k,thread,points])=>
        [k,tid(thread),points.map(([t,n,request,worker])=>[number(t),line(n),line(request),tid(worker)])])
    };
    if(r.application_identity)row.application_identity={name:r.application_identity.name?app:undefined,
      basis:['observed','window_owner','verified_package','system_scene','framework_suffix','guest_process','guest_component','declared','short_name'].includes(basis)?basis:'unknown'};
    return row;
  });
  // Keep only the data the player uses to bind card clocks. The raw replay
  // sequence alone can omit all jank bits when a drawing series is present.
  const binding={drawing_series:{}};
  for(const [key,series] of Object.entries(frame.drawing_series||{})){
    const baseline_jank_cards={};
    for(const [at,k] of Object.entries(series.baseline_jank_cards||{}))
      if(Number.isFinite(+at))baseline_jank_cards[+at]=id('card',k);
    binding.drawing_series[id('series',key)]={
      target:clockFrames(series.target),baseline:clockFrames(series.baseline),
      operation_duration_us:series.operation_duration_us?.map(number),
      execution_id:id('execution',series.execution_id),baseline_tid:tid(series.baseline_tid),
      baseline_source:series.baseline_source?'trace-'+id('source',series.baseline_source):undefined,
      baseline_jank_cards};
  }
  for(const field of ['items','baseline_items'])if(frame[field]){
    binding[field]=frame[field].flatMap(card=>{
      const clock=card.replay_clock,chart=card.drawing_timeline;
      if(!clock||!origins.has(clock.source_id))return [];
      const offset=origins.get(clock.source_id)/1000;
      const relative=us=>Number.isFinite(us)?us-offset:undefined;
      return [{frame_key:id('card',card.frame_key),test_scene_name:'Case '+id('scene',card.test_scene_name),
        atom_scene_operation:operationName(card.atom_scene_operation||''),
        operation_ordinal:card.operation_ordinal!=null?number(+card.operation_ordinal):undefined,
        target:{frame_duration_ms:number(card.target?.frame_duration_ms)},
        replay_clock:{source_id:'trace-'+id('source',clock.source_id),thread_id:tid(clock.thread_id),
          start_us:relative(clock.start_us),end_us:relative(clock.end_us),callback_us:relative(clock.callback_us),
          display_gap_us:clock.display_gap_us?.map(relative)},
        drawing_timeline:chart?{series_id:id('series',chart.series_id),positions:chart.positions?.map(number)}:undefined}];
    });
  }
  return {rows:cleanRows,binding};
}
function snapshot({rows,binding},audit){
  const hash=createHash('sha256');
  const result=audit({frame:{...binding,user_operation_replays:rows}},{deep:true,observe:(us,s)=>hash.update(JSON.stringify([us,s]))});
  return {states:hash.digest('hex'),operations:result.operations,checks:result.counts,coverage:result.coverage,
    steps:result.steps.map(s=>[s.frames,s.janks,s.transitions,s.samples,s.status,s.reasons,s.us])};
}
function fixture(input,audit,original=audit(input,{deep:false})){
  const data=globalThis.PerfSageReplayQuality.reportOf(input);
  const sample=JSON.parse(JSON.stringify(redact(data.frame)));
  const expected=snapshot(sample,audit);
  const differences=['operations','slowMarks','transition','gesture','hostGesture','guestGesture'].filter(key=>
    key==='operations'?expected.operations!==original.operations:expected.coverage[key]!==original.coverage[key]);
  if(differences.length)throw new Error('Redaction changed replay coverage: '+differences.join(', '));
  return {schema:'replay-regression/1',...sample,expected};
}
function verify(file,audit){
  if(file.schema!=='replay-regression/1')throw new Error('Expected replay-regression/1');
  const actual=snapshot(file,audit);
  const changed=Object.keys(actual).filter(k=>digest(actual[k])!==digest(file.expected[k]));
  return {ok:!changed.length,changed,operations:actual.operations};
}
module.exports={fixture,verify};
