// One lazy view per case. All timings below are in microseconds on the saved operation clock.
globalThis.PerfSageReplay=(()=>{
  const cache=new WeakMap();
  const compare=new Intl.Collator('zh-CN',{numeric:true}).compare;
  const seconds=us=>(us<0?'操作前 ':'')+(Math.abs(us)/1e6).toFixed(3)+' s';
  const label=run=>run.display!=null?'执行 ID '+run.display:
    run.capture?'原始采集 '+run.capture:'执行 ID 未提供';

  function buildCase(report,scene){
    const {overview={},frame={}}=report;
    const runs=[],owners=new Map(),bySource=new Map();
    const coverage=overview.operation_execution_coverage?.operation_index_coverage||[];
    function addRun(side,id,display,capture){
      const run={side,id,display,capture,operations:[]};
      runs.push(run);
      return run;
    }
    function operation(run,name,ordinal,source,app){
      const matches=run.operations.filter(op=>op.name===name&&
        (ordinal==null||op.ordinal==null||String(op.ordinal)===String(ordinal))&&
        (!app||!op.app||op.app===app||(source&&op.source===source))&&(!source||!op.source||source===op.source));
      let op=matches.length===1?matches[0]:null;
      if(!op){
        op={run,name,cards:[]};
        run.operations.push(op);
      }
      op.ordinal??=ordinal;
      op.app||=app;
      op.source||=source;
      return op;
    }
    for(const row of coverage){
      if(row.test_case_name!==scene)continue;
      const run=addRun(row.side,row.test_case_execution_id,row.display_execution_id,row.capture_label);
      for(const sid of row.source_ids||[])bySource.set(row.side+':'+sid,run);
      for(const [ordinal,name] of row.operation_sequence||[])operation(run,name,ordinal);
    }
    function owner(side,sid,id,display,capture){
      const key=side+':'+sid;
      if(sid&&bySource.has(key))return bySource.get(key);
      const candidates=runs.filter(r=>r.side===side&&(
        id!=null?String(r.id)===String(id):display!=null?String(r.display)===String(display):
        capture&&r.capture===capture));
      const run=candidates.length===1?candidates[0]:addRun(side,id,display,capture);
      if(sid)bySource.set(key,run);
      return run;
    }
    for(const row of overview.operation_comparison?.rows||[]){
      if(row.test_scene_name!==scene)continue;
      for(const lane of row.operation_alignment||[]){
        for(const side of ['target','baseline']){
          const track=lane[side];
          if(!track)continue;
          const run=owner(side,track.source_id,lane.execution_id);
          const op=operation(run,row.atom_scene_operation,lane.operation_ordinal,track.source_id,row.app_name);
          if(!op.track||track.main){op.track=track;op.lane=lane;}
        }
      }
    }
    for(const raw of frame.user_operation_replays||[]){
      if(raw.test_scene_name!==scene)continue;
      const run=owner(raw.side,raw.source_id,raw.execution_id);
      const ordinal=raw.operation_index==null||raw.operation_index===''?null:raw.operation_index;
      const op=operation(run,raw.atom_scene_operation,ordinal,raw.source_id,raw.app_name);
      if(!op.raw||raw.thread_id===op.track?.thread_id)op.raw=raw;
    }
    const baseline=new Map();
    for(const series of Object.values(frame.drawing_series||{})){
      for(const [us,key] of Object.entries(series.baseline_jank_cards||{}))baseline.set(key,[series,+us]);
    }
    for(const [side,items] of [['target',frame.items],['baseline',frame.baseline_items]]){
      for(const card of items||[]){
        if(card.test_scene_name!==scene)continue;
        const clock=card.replay_clock||{},binding=card.drawing_timeline;
        const [series,position]=side==='target'?
          [frame.drawing_series?.[binding?.series_id],binding?.positions?.[0]]:baseline.get(card.frame_key)||[];
        const sid=clock.source_id||card.target?.source_id||(side==='baseline'?series?.baseline_source:null);
        const run=owner(side,sid,series?.execution_id,card.display_execution_id,card.capture_label);
        run.display??=card.display_execution_id;
        run.capture??=card.capture_label;
        const op=operation(run,card.atom_scene_operation||'未绑定操作',card.operation_ordinal,sid,card.app_name);
        const ref={card,position,clock};
        op.cards.push(ref);
        owners.set(card,{run,op,ref});
        if(series){
          op.series=series;
          if(side==='target'&&series.baseline_source){
            const other=bySource.get('baseline:'+series.baseline_source);
            const peer=other?.operations.find(x=>x.name===op.name&&x.source===series.baseline_source);
            if(peer&&!peer.series)peer.series=series;
          }
        }
      }
    }
    for(const run of runs){
      run.operations.sort((a,b)=>(a.ordinal??Infinity)-(b.ordinal??Infinity));
    }
    runs.sort((a,b)=>a.side!==b.side?(a.side==='target'?-1:1):compare(label(a),label(b)));
    return {runs,owners};
  }

  // Pair only on a saved alignment or a shared drawing series, never by display order.
  function counterpart(runs,op){
    if(!op)return;
    const peers=runs.filter(r=>r.side!==op.run.side).flatMap(r=>r.operations).filter(o=>
      o.name===op.name&&(o.ordinal==null||op.ordinal==null||String(o.ordinal)===String(op.ordinal))&&
      (op.lane&&op.lane===o.lane||op.series&&op.series===o.series));
    if(peers.length===1&&timeline(peers[0]).end)return peers[0];
  }
  const slowEnd=m=>m.at+Math.min(180000,Math.max(m.duration||0,90000));
  function timeline(op){
    if(op.timeline)return op.timeline;
    const side=op.run.side,series=op.series,track=op.track;
    const raw=op.raw,visual=raw?presentation(raw):null;
    const frames=(series?.[side]||raw?.frames||'').split(';').filter(Boolean).map(point=>point.split(',').map(Number));
    const stages=track?.stages?.length?track.stages:series?.intervals?.length?
      series.intervals.flatMap(interval=>interval[side]||[]):raw?.stages||[];
    const events=[...(series?.events?.[side]||track?.events||[]),...(visual?.points||[])].sort((a,b)=>a[0]-b[0]);
    const life=events.filter(e=>e[6]!=='context'&&pageKinds.has(e[1]));
    const clock=op.cards.find(x=>x.clock.start_us!=null)?.clock;
    const bounds=track?.start_ns!=null?track:raw;
    const origin=bounds?.start_ns!=null?bounds.start_ns/1000:clock?.start_us;
    const span=bounds?.end_ns!=null?(bounds.end_ns-bounds.start_ns)/1000:
      clock?clock.end_us-clock.start_us:0;
    let end=series?.operation_duration_us?.[side==='target'?0:1]||span||stages.at(-1)?.[1]||0;
    if(frames.length)end=Math.max(end,frames.at(-1)[0]+1);
    const marks=new Map(frames.filter(p=>p[2]===1).map(p=>[p[0],{at:p[0],duration:p[1]}]));
    for(const ref of op.cards){
      // Background producers may share the operation label and clock.
      if(ref.position==null&&raw?.thread_id!=null&&ref.clock.thread_id!=null&&
          ref.clock.thread_id!==raw.thread_id){
        ref.otherThread=true;
        continue;
      }
      const callback=ref.clock.callback_us??ref.card.target?.frame_timing?.callback_start_ns/1000;
      const at=ref.position??Math.floor(callback-origin);
      if(!(at>=0&&at<end))continue;
      ref.at=at;
      const hit=marks.get(at)||{at,duration:Math.round((ref.card.target?.frame_duration_ms||0)*1000)};
      hit.card=ref.card;
      if(ref.clock.display_gap_us&&origin!=null)hit.gap=ref.clock.display_gap_us;
      marks.set(at,hit);
    }
    const completions=frames.map(([at,d])=>[at+d]).sort((a,b)=>a[0]-b[0]);
    const holds=[];
    for(const m of marks.values()){
      const timing=m.card?.target?.frame_timing;
      const callback=frames[lastAt(frames,m.at)-1];
      const duration=timing?.callback_end_ns>timing?.callback_start_ns?
        (timing.callback_end_ns-timing.callback_start_ns)/1000:callback?.[0]===m.at?callback[1]:m.duration;
      const gap=m.gap;
      if(gap){
        m.displayFrom=gap[0]-origin;m.displayTo=gap[1]-origin;
        holds.push({from:m.displayFrom,to:m.displayTo,display:true});
      }
      else if(duration>0)holds.push({from:m.at,to:m.at+duration,display:false});
    }
    holds.sort((a,b)=>a.from-b.from);
    op.timeline={completions,holds,start:Math.min(raw?.prelude_start_us??0,visual?.demoTap?visual.demoTap.a-150000:0),end,events,frames,stages,life,visual,marks:[...marks.values()].sort((a,b)=>a.at-b.at)};
    return op.timeline;
  }
  const pointTitles={
    input_notify:'系统收到输入',input_dispatch:'输入派发',input_delivery:'应用收到输入',
    launch_from_icon:'从桌面启动',ability_start:'应用启动',ability_resume:'应用进入前台',
    ability_pause:'应用退到后台',ability_stop:'应用停止',first_frame_report:'系统首帧标记',
    activityStart:'开始启动页面',activityResume:'进入恢复流程',activityPause:'开始暂停',
    activityStop:'开始停止',performStart:'启动页面',performResume:'恢复页面',performPause:'暂停页面',
    performStop:'停止页面',focus_change:'焦点变化',visibility:'可见性变化',
    starting_window_add:'启动窗口出现',starting_window_remove:'移除启动窗口',
    animation_start:'动效开始',animation_end:'动效结束',page_show:'页面显示',page_hide:'页面隐藏',
    active_range:'列表活动区变化',render_task:'图片绘制任务',image_loaded:'图片加载成功',
    decode_start:'开始解码',thumbnail_query:'查询缩略图',compose:'Compose 更新',inflate:'创建视图',
    node_update:'组件更新',scroll:'列表滚动',scroll_by:'请求滚动',reach_end:'到达末尾',
    create_view:'创建列表项',list_layout:'列表布局',layout:'布局',draw:'窗口绘制',
    render_frame:'渲染任务',draw_layer:'绘制图层',buffer_available:'缓冲区可用',queue_buffer:'缓冲提交',
    scene_jank:'场景统计上报',prefetch:'列表预取',contact:'触摸',cancelled:'触摸取消',incomplete:'残缺触摸'
  };
  const layers={host:'宿主',guest:'客体',harmony:'鸿蒙',android:'安卓'};
  const platformName={harmony:'鸿蒙',android:'Android',aosp:'Android',guest:'卓易通'};
  const pageKinds=new Set(['ability_resume','ability_pause','ability_stop','page_show','page_hide',
    'activityResume','performResume','performPause','performStop','launch_from_icon','start','resume','pause','stop']);
  function presentation(raw){
    const points=[],signals=[],sizes=new Map(),images=[],components=[],transforms=[];
    const seen=new Set();
    for(const [at,kind,layer,params,scope,line] of raw.events){
      if(kind==='bounds'){
        const {width,height}=params;
        if(width>0&&height>0){
          const key=width+'x'+height,entry=sizes.get(key)||{width,height,n:0};
          entry.n++;sizes.set(key,entry);
        }
        continue;
      }
      if(kind==='translate'||kind==='scale'){
        if(params.tag==='Stack')transforms.push([at,kind,params,layer]);
        continue;
      }
      if(kind==='render_task')images.push([at]);
      if(kind==='node_update'&&params.component)components.push([at,params.component]);
      const title=pointTitles[kind]||({bind:'绑定应用',navigation:'导航'})[kind];
      if(!title)continue;
      const event=[at,kind,'',null,layer,params,scope,line];
      signals.push(event);
      const key=layer+kind;
      if(!seen.has(key)||pageKinds.has(kind)||kind==='focus_change'||kind==='starting_window_remove'||
         kind==='animation_start'||kind==='animation_end'||kind==='scene_jank')points.push(event);
      seen.add(key);
    }
    const contacts=[];
    let maxX=0,maxY=0;
    for(const [state,layer,samples] of raw.gestures){
      if(!samples.length)continue;
      const coords=samples.filter(p=>p[1]!=null&&p[2]!=null);
      const a=samples[0][0],b=samples.at(-1)[0];
      const kind=state==='complete'?'contact':state;
      points.push([a,kind,'',null,layer,{},'context']);
      for(const [,x,y] of coords){maxX=Math.max(x,maxX);maxY=Math.max(y,maxY);}
      if(coords.length)contacts.push({a,b,coords,layer,state});
    }
    const bounds=Array.from(sizes.values()).filter(x=>x.width>=maxX&&x.height>=maxY)
      .sort((x,y)=>y.n-x.n||y.width*y.height-x.width*x.height)[0];
    const launch=raw.context_launch_us??signals.find(e=>e[1]==='launch_from_icon'&&e[6]!=='context')?.[0];
    // A cold process start can illustrate a launch, but cannot prove a launcher tap.
    // Keep the illustration out of the measured contact stream and phase anchors.
    const bind=signals.find(e=>e[1]==='bind'&&e[6]==='owner');
    const startup=signals.find(e=>e[6]==='owner'&&(e[1]==='ability_start'||
      (e[1]==='activityStart'&&bind&&bind[4]===e[4]&&bind[0]<=e[0])));
    const inferred=launch==null&&startup&&!signals.some(e=>e[0]<startup[0]&&e[6]==='owner'&&
      ['page_show','performResume','buffer_available','queue_buffer'].includes(e[1]));
    const origin=inferred?(startup[1]==='activityStart'?bind[0]:startup[0]):launch;
    const start=signals.find(e=>e[0]>=origin&&e[0]-origin<500000&&
      (e[1]==='starting_window_add'||(e[1]==='animation_start'&&/LAUNCH|START/.test(e[5].scene))))?.[0]??origin;
    const ready=signals.find(e=>e[0]>=origin&&e[6]!=='context'&&
      ['buffer_available','queue_buffer','page_show','first_frame_report'].includes(e[1]))?.[0];
    const icon=contacts.findLast(c=>c.b<=origin&&origin-c.b<300000&&c.state==='complete'&&
      Math.hypot(c.coords.at(-1)[1]-c.coords[0][1],c.coords.at(-1)[2]-c.coords[0][2])<12);
    const down=signals.findLast(e=>e[0]<=origin&&origin-e[0]<500000&&e[1]==='input_dispatch'&&e[5].action==='0');
    const demoTap=start!=null&&(!icon||!bounds)&&!contacts.some(c=>c.a<=start&&c.b>=start-200000)?
      {a:down?.[0]??start-110000,b:start,x:38,y:42}:null;
    // A Stack can also be a widget or a sibling in the task switcher.
    // Follow only the opening transform's node on its own layer.
    const opening=signals.find(e=>e[0]>=origin&&e[1]==='starting_window_add');
    const windowMotion=[],openingMotion={};
    const animation=signals.find(e=>e[0]>=start&&e[0]-start<100000&&e[1]==='animation_start'&&
      (!opening||e[4]===opening[4])&&/LAUNCH|START/i.test(e[5].scene));
    const finish=animation&&signals.find(e=>e[0]>animation[0]&&e[1]==='animation_end'&&
      e[4]===animation[4]&&e[5].scene===animation[5].scene);
    const opened=finish?.[0]??start+340000;
    if(opening){
      const nodes=new Map();
      for(const command of transforms){
        const [at,kind,params,layer]=command;
        if(layer!==opening[4]||at<opening[0]||params.node_id==null)continue;
        if(!nodes.has(kind)&&at-opening[0]<100000&&params.to[0]===(kind==='scale'?1:0)){
          nodes.set(kind,params.node_id);openingMotion[kind]=command;
          continue; // The desktop-to-window transition already renders this command.
        }
        if(nodes.get(kind)===params.node_id&&at>=opened)windowMotion.push(command);
      }
    }
    const ranges=signals.filter(e=>e[1]==='active_range'&&e[5].first!=null&&e[5].last>=e[5].first);
    const lists=signals.filter(e=>['list_layout','create_view','scroll','prefetch','reach_end'].includes(e[1]));
    const overlays=signals.filter(e=>e[6]==='owner'&&e[5].component&&
      /(?:Dialog|Popup|Sheet)(?:Activity|Page|View)?$/i.test(e[5].component)&&
      ['performResume','performPause','performStop','node_update'].includes(e[1]));
    const inputs=signals.filter(e=>['input_dispatch','input_delivery'].includes(e[1]));
    const scrolls=signals.filter(e=>e[6]!=='context'&&(e[1]==='scroll'||e[1]==='scroll_by'));
    // Scene markers select the system interaction. A slow upward drag alone
    // must never turn a home gesture or an app scroll into a task switch.
    const tasks=[];
    for(const [at,kind,,,layer,params] of signals){
      if(kind!=='animation_start')continue;
      const scene=params.scene||'';
      if(scene==='GESTURE_TO_RECENTS'){
        tasks.push({at,layer,end:Infinity});
      }else{
        const task=tasks.findLast(task=>task.layer===layer&&task.end===Infinity);
        if(!task)continue;
        if(scene==='CLEAR_1_RECENT_ANI'&&task.clear==null)task.clear=at;
        if(/TO_HOME|TO_DESKTOP|RECENTS?_TO_APP|LAUNCH_FROM_ICON/.test(scene))task.end=at;
      }
    }
    const drags=[];
    for(const c of contacts){
      if(!bounds||c===icon||c.coords.length<2)continue;
      const first=c.coords[0],last=c.coords.at(-1);
      if(Math.hypot(last[1]-first[1],last[2]-first[2])<12)continue;
      const near=at=>at>=c.a&&at<=c.b+120000;
      const task=tasks.findLast(q=>q.layer===c.layer&&(near(q.at)||near(q.clear)));
      const type=!task?'content':near(task.clear)?'dismiss':'recents';
      const drag={...c,type};
      if(task&&c.state==='complete'&&last[2]<first[2]){
        task[type]=drag;
        // A low-motion tail within 0.6% of the viewport marks a visible pause.
        // The observed samples and the original lift time remain unchanged.
        if(type==='recents'){
          let i=c.coords.length-1;
          while(i>0&&Math.hypot((c.coords[i-1][1]-last[1])/bounds.width,
                (c.coords[i-1][2]-last[2])/bounds.height)<=.006)i--;
          if(i>0&&last[0]-c.coords[i][0]>=80000)drag.hold=c.coords[i][0];
        }
      }
      drags.push(drag);
    }
    for(const task of tasks){
      const {at,clear,layer}=task;
      task.begin=task.recents?.hold??at;
      task.exit=clear==null?Infinity:signals.find(e=>e[1]==='animation_end'&&e[4]===layer&&e[0]>clear&&
        e[0]<task.end&&e[5].scene==='RECENT_REALIGN_ANI')?.[0]??clear+250000;
      // Only animate the app card away when the tracked launch node also
      // shrinks during removal and the owning application actually stops.
      task.removesApp=clear!=null&&windowMotion.some(([t,k,p,l])=>l===layer&&k==='scale'&&
        t>=clear&&t<task.exit&&p.to[0]<p.from[0])&&signals.some(e=>e[6]==='owner'&&
        e[4]===layer&&e[1]==='ability_stop'&&e[0]>=clear&&e[0]<Math.min(task.end,clear+500000));
    }
    // Build simulated travel once per burst so seeking produces the same viewport.
    const travel=[];
    for(const [at,,,,layer] of scrolls){
      const contact=contacts.findLast(c=>c.layer===layer&&c.a<=at+50000&&at<=c.b+250000);
      const first=contact?.coords[0],last=contact?.coords.at(-1);
      const dy=contact?last[2]-first[2]:0;
      const direction=Math.abs(dy)>=12&&Math.abs(dy)>Math.abs(last[1]-first[1])?Math.sign(dy):0;
      const prev=travel.at(-1);
      if(prev&&at<=prev.end&&(at===prev.start||!direction||prev.direction===direction)){
        prev.end=at+350000;
      }else{
        if(prev)prev.end=Math.min(prev.end,at);
        travel.push({start:at,end:at+350000,base:prev?scrollPosition(prev,prev.end):0,direction});
      }
    }
    return {points,signals,components,images,contacts,bounds,travel,drags,tasks,demoTap,inferred,transforms:windowMotion,launch,start,ready,icon,inputs,openingMotion,opened,ranges,lists,scrolls,overlays};
  }
  // The saved RV Scroll stream coalesces callbacks in 250 ms buckets.
  // Distances are in simulated rows. Ease into motion and coast to a stop.
  function scrollPosition(burst,t){
    const duration=burst.end-burst.start;
    const elapsed=Math.min(duration,Math.max(0,t-burst.start));
    const ramp=Math.min(85000,duration/3),coast=Math.min(260000,duration/2);
    const tail=Math.max(0,elapsed-duration+coast);
    const travel=elapsed<ramp?elapsed*elapsed/(2*ramp):elapsed-ramp/2-tail*tail/(2*coast);
    return burst.base-(burst.direction||-1)*travel/135000;
  }
  function scrollAt(visual,t){
    if(!visual)return;
    const point=visual.scrolls[lastAt(visual.scrolls,t)-1];
    if(point&&t-point[0]<350000)return point;
  }
  function fingerPosition(c,t){
    const j=lastAt(c.coords,t),a=c.coords[Math.max(0,j-1)],b=c.coords[j]||a;
    const r=Math.max(0,Math.min(1,(t-a[0])/(b[0]-a[0]||1)));
    return [a[1]+(b[1]-a[1])*r,a[2]+(b[2]-a[2])*r];
  }
  // Rebuild from the lane clock so pause, reverse seeks and slow motion show the same path.
  function touchTrail(c,bounds,t){
    if(t<c.a||t>=c.b+500000)return null;
    const project=(x,y)=>[164*x/bounds.width,340*y/bounds.height];
    const points=[];
    const end=lastAt(c.coords,t);
    for(let i=0;i<end;i++)points.push(project(c.coords[i][1],c.coords[i][2]));
    const tip=project(...fingerPosition(c,t));
    points.push(tip);
    const [x,y]=points[0];
    if(!points.some(p=>Math.hypot(p[0]-x,p[1]-y)>=2))return null;
    const tail=points.findLast(p=>Math.hypot(tip[0]-p[0],tip[1]-p[1])>=6);
    const angle=tail?Math.atan2(tip[1]-tail[1],tip[0]-tail[0])*180/Math.PI:null;
    return {points:points.join(' '),x,y,tip,angle,opacity:Math.min(1,(c.b+500000-t)/320000)};
  }
  function gestureLabel(c,t){
    if(t<c.a)return '准备触摸';
    const first=c.coords[0],last=c.coords[Math.max(0,lastAt(c.coords,t)-1)];
    const x=last[1]-first[1],y=last[2]-first[2];
    if(Math.max(Math.abs(x),Math.abs(y))>=12)
      return '触点向'+(Math.abs(y)>=Math.abs(x)?y<0?'上':'下':x<0?'左':'右')+'移动';
    return t<=c.b?'手指按下':c.state==='complete'?'手指抬起':c.state==='cancelled'?'触摸取消':'触摸记录中断';
  }
  function lastAt(list,t){
    let lo=0,hi=list.length;
    while(lo<hi){
      const mid=(lo+hi)>>>1;
      if(list[mid][0]<=t)lo=mid+1;
      else hi=mid;
    }
    return lo;
  }
  // Align presentation only. No frame matching or report durations are changed.
  function phaseGuide(left,right){
    function landmarks(track){
      const entries=new Map();
      const add=(key,at,title)=>{
        // A repeated anchor cannot be disambiguated by its ordinal alone.
        entries.set(key,entries.has(key)?null:{at,title});
      };
      const visual=track.visual;
      if(visual?.launch!=null)add('launch',visual.launch,'图标启动');
      for(const c of visual?.contacts||[]){
        if(c.state!=='complete'||!visual.bounds)continue;
        const a=c.coords[0],b=c.coords.at(-1),dx=b[1]-a[1],dy=b[2]-a[2];
        const move=Math.max(Math.abs(dx),Math.abs(dy))>=12;
        if(c.coords.length<2&&c!==visual.icon)continue;
        const label=move?gestureLabel(c,c.b).replace('触点向','向').replace('移动','滑动'):c.b-c.a>=500000?'按住':'点按';
        const key=c===visual.icon?'icon':label+':'+Math.floor(a[1]*3/visual.bounds.width)+':'+Math.floor(a[2]*3/visual.bounds.height);
        add(c.layer+':'+key,c.a,label);
      }
      let buffer=false;
      for(const [at,kind,,,layer,params,scope] of visual?.signals||track.events||[]){
        if(scope==='context'||at<0)continue;
        const key=[layer,kind,params?.component||''].join(':');
        if(kind==='buffer_available'&&!buffer){
          add(key,at,'首次缓冲可用');buffer=true;
        }else if(['performResume','performPause','ability_resume','ability_pause','page_show','page_hide','focus_change','resume','pause'].includes(kind)){
          add(key,at,pointTitles[kind]||eventName([at,kind]));
        }
      }
      return entries;
    }
    const a=landmarks(left),b=landmarks(right);
    const pairs=[{a:0,b:0,title:'操作起点'}];
    for(const [key,x] of a){
      const y=b.get(key);
      if(!x||!y||x.at*y.at<=0||x.at>=left.end||y.at>=right.end)continue;
      pairs.push({a:x.at,b:y.at,title:x.title});
    }
    pairs.sort((x,y)=>x.a-y.a);
    const anchors=pairs.filter((p,i)=>!pairs.some((q,j)=>i!==j&&(p.a-q.a)*(p.b-q.b)<=0));
    const zero=anchors.findIndex(p=>!p.a);
    anchors[zero].shared=0;
    // Use the longer interval for each stage. Never compress a slow stage.
    for(const step of [-1,1]){
      for(let j=zero+step;anchors[j];j+=step){
        const prev=anchors[j-step],p=anchors[j];
        p.shared=prev.shared+step*Math.max(Math.abs(p.a-prev.a),Math.abs(p.b-prev.b));
      }
    }
    return anchors;
  }
  function convertTime(anchors,time,from,to){
    const i=anchors.findIndex(p=>p[from]>time);
    const p=anchors[i<0?anchors.length-1:Math.max(0,i-1)];
    if(i<=0)return time-p[from]+p[to];
    const q=anchors[i];
    return Math.round(p[to]+(time-p[from])*(q[to]-p[to])/(q[from]-p[from]));
  }
  function screenClock(track,t){
    // Fingers and system transitions stay on the input clock while app content stalls.
    const gap=track.holds?.findLast(h=>h.from<=t&&t<h.to);
    const at=gap?gap.from-1:t;
    const i=lastAt(track.completions||[],at);
    const content=i?track.completions[i-1][0]:track.completions?.length?Math.min(at,-1):at;
    return {at,content,gap};
  }
  function frameDetail(target){
    if(!target)return '';
    const states=target.scheduler_threads?.find(x=>x.role==='main')?.metrics||target.scheduler_states||[];
    const labels={running:'CPU 运行',runnable:'等待调度',io:'IO 等待',sleep:'睡眠',d:'不可中断'};
    const major=states.filter(x=>labels[x.name]&&(x.duration_ms??x.value)>0)
      .sort((x,y)=>(y.duration_ms??y.value)-(x.duration_ms??x.value))[0];
    const data=target.frame_information?.frame_attribution||target.frame_attribution;
    const blocker=data?.blockers?.filter(x=>x.thread_name&&x.exclusive_us>0).sort((a,b)=>b.exclusive_us-a.exclusive_us)[0];
    const first=data?.admitted?.[0];
    const domain=({gpu:'GPU',io:'IO',memory:'内存',lock:'锁等待',cpu:'CPU'})[first?.group];
    const fn=first?.function;
    return [domain,major&&labels[major.name]+' '+Number(major.duration_ms??major.value).toFixed(1)+' ms',
      blocker?'阻塞线程 '+blocker.thread_name+' '+(blocker.exclusive_us/1000).toFixed(1)+' ms':fn].filter(Boolean).join(' · ');
  }
  function paintPhone(screen,track,t,event,op){
    const visual=track.visual;
    const page=screen.querySelector('.replay-page'),cells=screen.querySelector('.replay-cells');
    const dt=event?t-event[0]:Infinity;
    const motion=event?.[2]?.match(/^DispatchTouchEvent:(up|down|left|right)/)?.[1];
    const dx=motion==='left'?-1:motion==='right'?1:0,dy=motion==='up'?-1:motion==='down'?1:0;
    const delta=Math.min(1,dt/320000);
    const active=visual?.contacts.filter(c=>c.a-100000<=t&&t<=c.b+135000)||[];
    const demo=visual?.demoTap;
    const showingTap=demo&&t>=demo.a-100000&&t<=demo.b+125000&&!active.length;
    const recent=visual?.tasks.findLast(q=>q.begin<=t&&t<q.end);
    const holding=recent?.recents?.hold!=null&&t<recent.recents.b;
    const deck=screen.querySelector('.replay-tasks');
    deck.hidden=!recent;
    const dots=screen.parentElement.querySelectorAll('.replay-touch');
    for(const [i,dot] of dots.entries()){
      const point=active[i]||(i===0&&showingTap?demo:null);
      dot.hidden=!point||(point!==demo&&!visual.bounds);
      if(dot.hidden)continue;
      const [x,y]=point===demo?[demo.x,demo.y]:fingerPosition(point,t);
      dot.style.left=(point===demo?x:x/visual.bounds.width*100)+'%';
      dot.style.top=(point===demo?y:y/visual.bounds.height*100)+'%';
      const lift=Math.max(0,(point.a-t)/100000,(t-point.b)/135000);
      dot.style.opacity=1-lift;
      dot.style.transform='translateY('+(-12*lift)+'px) scale('+(1+lift*.18)+')';
      dot.classList.toggle('pressed',t>=point.a&&t<=point.b);
      const held=holding&&point.coords===recent.recents.coords;
      dot.classList.toggle('holding',held);
      if(held)dot.style.setProperty('--held',360*(t-recent.begin)/(recent.recents.b-recent.begin)+'deg');
    }
    for(const svg of screen.parentElement.querySelectorAll('.replay-trail')){
      const contact=visual.contacts[svg.dataset.contact];
      const trail=touchTrail(contact,visual.bounds,t);
      svg.style.display=trail?'block':'none';
      if(!trail)continue;
      svg.style.opacity=trail.opacity;
      const [edge,line,origin,arrow]=svg.children;
      edge.setAttribute('points',trail.points);
      line.setAttribute('points',trail.points);
      origin.setAttribute('cx',trail.x);origin.setAttribute('cy',trail.y);
      arrow.style.display=t>=contact.b&&trail.angle!=null?'block':'none';
      if(trail.angle!=null)arrow.setAttribute('transform','translate('+trail.tip+') rotate('+trail.angle+')');
    }
    const {content,at,gap}=screenClock(track,t);
    const life=track.life[lastAt(track.life,at)-1];
    const pause=screen.querySelector('.replay-pause');
    pause.hidden=!gap;
    if(gap)pause.textContent=(gap.display?'显示信号间隔':'模拟停顿')+' '+((t-gap.from)/1000).toFixed(0)+' ms';
    const card=page.querySelector('.replay-overlay');
    card.hidden=true;
    // Foreground callbacks describe content, not a new window animation.
    let zoom=1;
    let shift='';
    const home=screen.querySelector('.replay-home'),splash=screen.querySelector('.replay-splash');
    home.hidden=visual?.start==null;
    const closed=life?.[1]==='ability_stop'||life?.[1]==='page_hide'||life?.[1]==='stop';
    const background=life?.[1]==='ability_pause'||life?.[1]==='pause'||life?.[1]==='performPause';
    const leave=!recent&&(background||closed)?Math.min(1,(at-life[0])/210000):0;
    page.style.opacity=String(1-leave);
    page.classList.toggle('background',!recent&&(background||closed));
    page.classList.toggle('in-tasks',!!recent);
    page.hidden=(!home.hidden&&t<visual.start)||leave===1;
    splash.hidden=home.hidden||at>=(Math.max(visual.ready??0,visual.opened));
    if(!visual){page.dataset.layout='';for(const el of page.querySelectorAll('.replay-search,.replay-tabs'))el.hidden=true;}
    const caption=screen.querySelector('.replay-splash span');
    caption.textContent=visual?.signals.some(e=>e[1]==='starting_window_remove'&&e[0]<=t)?'等待应用内容':'启动窗口';
    if(visual){
      const current=lastAt(visual.transforms,t);
      for(let i=current-1,done=new Set();i>=0&&done.size<2;i--){
        const [at,kind,{from,to}]=visual.transforms[i];
        if(done.has(kind))continue;
        done.add(kind);
        const next=visual.transforms.slice(i+1).find(c=>c[1]===kind);
        const duration=next?Math.min(180000,next[0]-at):180000;
        const ease=1-(1-Math.min(1,(t-at)/duration))**3;
        const v=from.map((a,k)=>a+(to[k]-a)*ease);
        if(kind==='scale')zoom=v[0];
        else if(visual.bounds)shift='translate('+v[0]/visual.bounds.width*100+'%,'+v[1]/visual.bounds.height*100+'%)';
      }
      if(!home.hidden){
        const icon=home.querySelector('strong'),coords=visual.icon?.coords[0];
        const x=coords&&visual.bounds?coords[1]/visual.bounds.width*100:demo?.x??50;
        const y=coords&&visual.bounds?coords[2]/visual.bounds.height*100:demo?.y??50;
        icon.style.left=x+'%';icon.style.top=y+'%';
        icon.classList.toggle('pressed',t>=(demo||visual.icon)?.a&&t<visual.start);
        if(t>=visual.start&&t<visual.opened){
          const {scale,translate}=visual.openingMotion;
          const remaining=command=>Math.min(1,(visual.opened-t)/Math.max(1,visual.opened-(command?.[0]??visual.start)))**3;
          zoom=1- (1-(scale?.[2].from[0]??.13))*remaining(scale);
          const vx=coords||demo?x-50:translate&&visual.bounds?translate[2].from[0]/visual.bounds.width*100:0;
          const vy=coords||demo?y-50:translate&&visual.bounds?translate[2].from[1]/visual.bounds.height*100:0;
          shift='translate('+(vx*remaining(translate))+'%,'+(vy*remaining(translate))+'%)';
        }
      }
      // System gestures move the task window. App gestures update only on completed frames.
      const entering=visual.tasks.findLast(q=>q.recents&&q.recents.a<=t&&t<q.recents.b);
      if(entering){
        const drag=entering.recents,[x,y]=fingerPosition(drag,t),first=drag.coords[0];
        const dx=(x-first[1])/visual.bounds.width,dy=(y-first[2])/visual.bounds.height;
        if(!visual.transforms.length)zoom=1+Math.max(-.32,dy*1.7);
        const tx=dx+(first[1]/visual.bounds.width-.5)*(1-zoom);
        const ty=dy+(first[2]/visual.bounds.height-.5)*(1-zoom);
        shift='translate('+(tx*100)+'%,'+(ty*100)+'%)';
      }
      if(recent){
        const {at,begin,clear,exit,dismiss,removesApp}=recent;
        const ease=u=>1-(1-Math.max(0,Math.min(1,u)))**3;
        const enter=ease((t-at)/270000);
        const progress=clear!=null?Math.max(0,Math.min(1,(t-clear)/(exit-clear))):0;
        if(!removesApp&&clear!=null&&t>=clear){
          const lastScale=visual.transforms.findLast(e=>e[0]<clear&&e[1]==='scale');
          zoom=lastScale?.[2].to[0]??.62;
        }
        const target=dismiss?dismiss.coords[0][1]/visual.bounds.width-.5:0;
        const side=target<0?-1:1;
        const offset=side*Math.max(0,Math.abs(target)-.28);
        const x=removesApp?offset:dismiss?-side*.21:0;
        deck.querySelector('i').hidden=holding;
        deck.querySelector('b').style.opacity=deck.querySelector('span').style.opacity=enter;
        const card=deck.querySelector('.task-neighbor');
        const after=deck.querySelector('.task-next');
        deck.style.opacity=ease((t-begin)/180000);
        const move=ease(progress);
        const from=removesApp?x-side*.69:x+side*.69;
        card.style.left=(50+100*from*(removesApp?1-move:1))+'%';
        after.style.left=(50+100*(removesApp?from*(1-move)-side*.69:side*.69))+'%';
        card.style.opacity=enter;
        after.style.opacity=removesApp?enter:move;
        if(!entering){
          const startX=recent.recents?(recent.recents.coords.at(-1)[1]-recent.recents.coords[0][1])/visual.bounds.width:0;
          let dx=0,dy=0;
          if(dismiss&&t>=dismiss.a){
            const [px,py]=fingerPosition(dismiss,t);
            dx=(px-dismiss.coords[0][1])/visual.bounds.width;
            dy=(py-dismiss.coords[0][2])/visual.bounds.height;
          }
          const lift=dy-progress*progress*1.15;
          if(!removesApp){
            card.style.transform='translate(-50%,'+(lift*160)+'%)';
            card.style.opacity=enter*(1-move);
          }else card.style.transform='translateX(-50%)';
          const tx=removesApp?x+dx:x*(1-move);
          shift='translate('+((startX*(1-enter)+tx*enter)*100)+'%,'+(removesApp?lift*100:0)+'%)';
          if(!visual.transforms.length)zoom=1-.38*enter;
          if(removesApp&&progress===1)page.hidden=true;
        }
      }
      const count=lastAt(visual.components,content),pictures=lastAt(visual.images,content);
      const range=visual.ranges[lastAt(visual.ranges,content)-1]?.[5];
      const list=visual.lists[lastAt(visual.lists,content)-1];
      const burst=visual.travel.findLast(b=>b.start<=content);
      const components=[...new Set(visual.components.slice(0,count).map(c=>c[1]))];
      const has=pattern=>components.some(name=>pattern.test(name));
      const kind=has(/Map(?:Widget|Page|View)/i)?'map':range||list||burst?'list':pictures?'gallery':
        visual.signals.some(e=>e[1]==='compose'&&e[0]<=content)?'compose':'content';
      page.dataset.layout=kind;
      const header=page.querySelector('.replay-hero');
      const component=life?.[5]?.component?.split('.').at(-1);
      header.textContent=component||({map:'地图视图',list:'列表视图',gallery:'图片视图',compose:'Compose 页面',content:'应用页面'})[kind];
      const search=page.querySelector('.replay-search'),tabs=page.querySelector('.replay-tabs');
      search.hidden=!has(/SearchBar|SearchBox/i);
      tabs.hidden=!has(/TabBar|TabPage|BottomNavigation/i);
      const overlay=visual.overlays[lastAt(visual.overlays,at)-1];
      // A widget update alone is insufficient to assert a dialog was shown.
      if(overlay&&overlay[1]==='performResume'&&life===overlay&&content>=overlay[0]){
        card.hidden=false;card.textContent=overlay[5].component.split('.').at(-1);
      }
      const signal=visual.signals[lastAt(visual.signals,at)-1];
      const shown=range?'活动项 '+range.first+' – '+range.last:signal?
        (signal[6]==='context'?'上下文 · ':layers[signal[4]]+' · ')+eventName(signal).slice(0,12):'等待事件';
      screen.querySelector('.replay-activity').textContent=shown;
      const slots=cells.children;
      const drags=visual.drags.filter(c=>c.type==='content'&&c.a<=content);
      const simulate=kind==='list'&&!range&&(visual.travel.length>0||drags.length>0);
      cells.classList.toggle('scrolling',simulate);
      let position=simulate&&burst?scrollPosition(burst,content):0;
      let panX=0,panY=0;
      for(const drag of drags){
        const [x,y]=fingerPosition(drag,content);
        const dx=(x-drag.coords[0][1])/visual.bounds.width;
        const dy=(y-drag.coords[0][2])/visual.bounds.height;
        if(simulate&&Math.abs(dy)>=Math.abs(dx)){
          // Replace simulated travel while a measured drag owns this interval.
          const until=Math.min(drag.b,content);
          for(const b of visual.travel)if(b.start<until&&b.end>drag.a)
            position-=scrollPosition(b,until)-scrollPosition(b,drag.a);
          position-=dy*340/46;
        }else{
          const settle=Math.max(0,1-Math.max(0,content-drag.b)/260000);
          panX+=dx*164*settle;panY+=dy*340*settle;
        }
      }
      const surface=page.querySelector('.replay-surface');
      surface.style.transform=panX||panY?'translate('+panX+'px,'+panY+'px)':'';
      const row=Math.floor(position);
      const labels=components.filter(n=>!/SearchBar|TabBar|Root$|Container$|Map(?:Widget|Page|View)/i.test(n));
      for(let j=0;j<slots.length;j++){
        const cell=slots[j];
        cell.hidden=!!range&&j>range.last-range.first;
        const index=row+j;
        const label=range?'#'+(range.first+j)+'  '+(labels[j]||'列表项'):labels[index]||'';
        if(cell.textContent!==label)cell.textContent=label;
        cell.classList.toggle('pictured',pictures>index&&index>=0);
        if(simulate&&cell.dataset.index!==String(index)){
          cell.dataset.index=index;
          cell.style.setProperty('--tile-hue',String((index*71+211)%360));
          cell.style.setProperty('--line-width',(48+(index*17%30))+'%');
        }
      }
      // The active range is an index, not a pixel measurement.
      if(range){
        const i=lastAt(visual.ranges,content)-1,prev=visual.ranges[i-1];
        const jump=prev&&range.parent_id===prev[5].parent_id?range.first-prev[5].first:0;
        cells.style.transform='translateY('+(Math.sign(jump)*36*Math.max(0,1-(content-visual.ranges[i][0])/180000))+'px)';
      }else cells.style.transform=simulate?'translateY('+((row-position)*46)+'px)':'';
    }else{
      cells.classList.remove('scrolling');
      cells.style.transform='translate('+dx*delta*20+'px,'+dy*delta*42+'px)';
    }
    page.style.transform=shift+' scale('+(zoom*(1-.22*leave))+')';
    const scrolling=scrollAt(visual,t);
    const direction=scrolling&&visual.travel.findLast(b=>b.start<=t)?.direction;
    const input=visual?.inputs[lastAt(visual.inputs,t)-1];
    const cue=screen.querySelector('.replay-action');
    cue.textContent=holding?'上滑停顿 · '+Math.round((t-recent.begin)/1000)+' ms':
      recent&&t>=recent.at&&t<(recent.dismiss?.a??recent.clear??recent.end)?'已进入多任务':
      recent&&t>=recent.exit?'任务卡片已移除':
      recent&&recent.clear!=null&&t>=recent.clear&&t<recent.exit?'移除一张任务卡片':
      showingTap?'模拟点击 · 启动应用':
      active.length&&visual.drags.some(c=>c.coords===active[0].coords&&c.type==='recents')?'上滑进入最近任务':
      active.length&&visual.drags.some(c=>c.coords===active[0].coords&&c.type==='dismiss')?'上滑移除任务卡片':
      active.length?gestureLabel(active[0],t):
      visual?.inferred&&t<visual.start?'模拟桌面 · 等待启动':
      scrolling?(scrolling[1]==='scroll'?'列表滚动':'请求滚动')+(direction?' · 跟随触点':' · 模拟上滑'):
      input&&t-input[0]<350000?'收到输入 · 位置未知':'';
    cue.style.bottom=visual?.bounds&&active.some(c=>c.coords[0][2]>.72*visual.bounds.height)?'75%':'';
    const taskStatus=recent&&['已进入多任务','任务卡片已移除'].includes(cue.textContent);
    cue.hidden=!cue.textContent||taskStatus;
    return cue.textContent;
  }
  function eventName([,kind,meaning,,layer,params]){
    if(layer){
      const title=pointTitles[kind]||({bind:'绑定应用',navigation:'导航'})[kind]||kind;
      return title+(params?.component?' · '+params.component.split('.').at(-1):'');
    }
    const motion=meaning?.match(/^DispatchTouchEvent:(\w+)/)?.[1];
    return ({up:'向上滑动',down:'向下滑动',left:'向左滑动',right:'向右滑动',stationary:'原地触摸',return:'触点返回'})[motion]||
      ({MSG_WINDOW_FOCUS_CHANGED:'窗口焦点变化',MSG_DISPATCH_APP_VISIBILITY:'窗口可见性变化'})[meaning]||
      ({click:'点击',gesture:'触摸手势',swipe:'滑动',resume:'恢复前台',launch:'启动',bind:'应用绑定',
        start:'启动',pause:'暂停',stop:'停止',navigation:'导航',window_focus:'窗口焦点变化'})[kind]||
      (kind.startsWith('animation_start')?'动效开始':kind.startsWith('animation_end')?'动效结束':meaning||kind);
  }
  function open(report,item,scope){
    const scene=item.test_scene_name;
    if(!cache.has(report))cache.set(report,new Map());
    const cases=cache.get(report);
    if(!cases.has(scene))cases.set(scene,buildCase(report,scene));
    const {runs,owners}=cases.get(scene);
    const selected=scope==='frame'?owners.get(item):null;
    const dialog=document.createElement('dialog');
    dialog.className='user-replay';
    dialog.setAttribute('aria-label','用户操作回放');
    dialog.innerHTML=`<header><strong>用户操作回放</strong><span></span><button type="button" class="pager-btn">关闭</button></header>
      <div class="replay-choices"><select aria-label="版本"></select><select aria-label="执行 ID"></select><select aria-label="操作"></select><button type="button" class="pager-btn replay-mode" hidden></button></div>
      <div class="replay-note" hidden></div><div class="replay-sync" hidden></div><div class="replay-lanes">
      <section class="replay-lane"><div class="replay-heading"></div><div class="replay-body">
        <div class="replay-device"><div class="replay-shell"><div class="replay-screen">
          <div class="replay-home" hidden><div>${'<i></i>'.repeat(20)}</div><strong></strong></div>
          <div class="replay-tasks" hidden><b>最近任务</b><span>界面示意</span>
            <div class="task-neighbor"></div><div class="task-next"></div><i>×</i></div>
          <div class="replay-page"><div class="replay-overlay" hidden></div><div class="replay-splash" hidden><strong></strong><span>启动中</span></div><b></b><div class="replay-search" hidden>⌕　搜索</div><div class="replay-surface"><div class="replay-hero"></div><div class="replay-tabs" hidden>●　　　 ○　　　 ○</div>
          <div class="replay-cadence"><span></span><div><i></i></div></div><div class="replay-activity"></div><div class="replay-viewport"><div class="replay-cells">${'<i></i>'.repeat(6)}</div></div></div></div><div class="replay-pause" hidden></div><div class="replay-alert" hidden></div><div class="replay-action" hidden></div></div><div class="replay-contacts"></div></div>
          <small>模拟页面 · 按已记录的回调更新</small></div>
        <div class="replay-info"><strong class="replay-time"></strong><small></small><h3></h3><p></p>
          <div class="replay-detail"></div><div class="replay-phases"></div>
          <div class="replay-chart"><canvas width="1100" height="146"></canvas><i></i></div>
          <div class="replay-janks"></div><div class="replay-key"></div><div class="replay-markers"></div>
        </div>
      </div></section></div>
      <footer><button type="button" class="pager-btn">播放</button><button type="button" class="pager-btn">从头播放</button>
      <input aria-label="操作进度" type="range" min="0" step="1" value="0"><output></output>
      <select aria-label="播放速度"><option>手势、滚动与丢帧慢放</option><option>原速</option><option>2 倍速</option></select></footer>`;
    document.body.append(dialog);
    const $=s=>dialog.querySelector(s);
    $('header span').textContent=scene||'未提供用例';
    $('header button').onclick=()=>dialog.close();
    const [version,execution,operation,speed]=dialog.querySelectorAll('select');
    const [toggle,restart]=dialog.querySelectorAll('footer button');
    const slider=$('input'),mode=$('.replay-mode'),lanes=$('.replay-lanes');
    const template=$('.replay-lane').cloneNode(true);
    const buttons=(parent,text,handler)=>{
      const b=document.createElement('button');
      b.type='button';b.textContent=text;b.onclick=handler;parent.append(b);return b;
    };
    const choose=(element,list,title,current)=>{
      element.replaceChildren(...list.map((x,i)=>new Option(title(x,i),String(i))));
      element.selectedIndex=current?list.indexOf(current):0;
      element.disabled=list.length<2;
      return list[element.selectedIndex];
    };
    let run,op,t=0,playing=false,raf,previous,start,end,views,marks,compareBoth=true;
    let byPhase=true;
    const versions=['target','baseline'].filter(s=>runs.some(r=>r.side===s));
    const matches=x=>x.name===item.atom_scene_operation&&(!item.app_name||!x.app||x.app===item.app_name);
    const playable=o=>o.series||o.raw||o.track||o.cards.length;
    const preferred=selected?.run||runs.find(r=>scope==='operation'&&r.operations.some(x=>matches(x)&&playable(x)))||
      runs.find(r=>scope==='operation'&&r.operations.some(matches))||
      runs.find(r=>r.operations.some(playable))||runs[0];
    const available=preferred&&(scope!=='operation'||preferred.operations.some(matches));
    if(!available){
      $('.replay-body').textContent='未找到对应的执行或操作记录，无法回放。';
      $('footer').hidden=true;
      $('.replay-choices').hidden=true;
    }
    function changeSide(wanted,previousOp){
      const group=runs.filter(r=>r.side===versions[version.selectedIndex]);
      const initial=choose(execution,group,label,wanted);
      execution.onchange=()=>changeRun(group[execution.selectedIndex],op);
      changeRun(initial,previousOp);
    }
    function changeRun(next,previousOp){
      run=next;
      const ops=run.operations;
      const wanted=ops.includes(previousOp)?previousOp:previousOp?ops.find(x=>x.name===previousOp.name&&String(x.ordinal)===String(previousOp.ordinal))||
        ops.find(x=>x.name===previousOp.name):scope==='operation'?ops.find(matches):null;
      const initial=choose(operation,ops,(x,j)=>(x.ordinal!=null?'#'+x.ordinal:'操作 '+(j+1))+' · '+x.name,
        wanted||ops.find(playable));
      operation.onchange=()=>load(ops[operation.selectedIndex]);
      load(initial);
    }
    function load(next){
      cancelAnimationFrame(raf);
      op=next;
      const ref=op===selected?.op?selected?.ref:op?.cards.find(c=>!c.otherThread);
      const main=op?timeline(op):null;
      const peer=main?.end&&!ref?.otherThread?counterpart(runs,op):null;
      const paired=!!peer&&compareBoth;
      const note=$('.replay-note');
      note.hidden=versions.length<2;
      note.textContent=paired?'按操作起点同步 · 任一侧丢帧时两侧同步慢放 · 同一时刻不代表已匹配同一帧':
        peer?'仅显示当前版本':'未找到已对齐的另一侧操作，仅显示当前版本';
      mode.hidden=!peer;
      mode.textContent=paired?'仅看当前版本':'并排对比';
      mode.onclick=()=>{compareBoth=!compareBoth;load(op);};
      dialog.classList.toggle('paired',paired);
      lanes.replaceChildren();
      const ops=paired?(run.side==='target'?[op,peer]:[peer,op]):[op];
      views=ops.map(o=>{
        const root=template.cloneNode(true);
        lanes.append(root);
        const reference=o===op?ref:o===selected?.op?selected.ref:null;
        let track=o?timeline(o):null;
        if(!track||reference?.otherThread)track={end:0,marks:[],events:[],frames:[],stages:[],life:[]};
        if(!track.end&&reference){
          const duration=Math.round(reference.card.target?.frame_duration_ms*1000);
          if(duration>0)track={...track,end:duration,local:true,marks:[{at:0,duration,card:reference.card}]};
        }
        const focus=o&&o===selected?.op?(track.local?0:reference.at):null;
        return {root,op:o,track,ref:reference,focus};
      });
      start=Math.min(...views.map(v=>v.track.start||0));
      if(start<0){
        note.hidden=false;
        note.textContent='浅紫区为操作前的上下文或模拟启动前奏，不计入操作耗时。'+(paired?'两侧按操作零点同步，非逐帧配对。':'');
      }
      const anchors=paired?phaseGuide(views[0].track,views[1].track):[];
      const aligned=byPhase&&anchors.length>1;
      const sync=$('.replay-sync');
      sync.replaceChildren();sync.hidden=anchors.length<2;
      if(!sync.hidden){
        buttons(sync,aligned?'切换到原始时间':'切换到阶段对齐',()=>{
          const local=views.find(v=>v.op===op).toLocal(t),resume=playing;
          byPhase=!byPhase;load(op);
          seek(views.find(v=>v.op===op).toShared(local));
          if(resume&&t<end)toggle.click();
        }).className='replay-sync-mode';
        if(aligned){
          note.textContent='按共同事件分段对齐 · 阶段间等比例调整播放速度，卡片保留原始时间 · 同阶段不等于同帧'+(start<0?' · 浅紫为操作前':'');
          for(const point of anchors){
            const delta=Number(((point.a-point.b)/1000).toFixed(1));
            const button=buttons(sync,point.title+(delta?' '+(delta>0?'+':'')+delta.toFixed(1)+' ms':''),()=>seek(point.shared));
            button.title='目标 '+seconds(point.a)+' / 基线 '+seconds(point.b)+' · 差值为两侧相对操作起点的偏移之差';
            button.dataset.at=point.shared;
          }
        }
      }
      views.forEach((v,i)=>{
        const key=i?'b':'a';
        v.toShared=aligned?at=>convertTime(anchors,at,key,'shared'):at=>at;
        v.toLocal=aligned?at=>convertTime(anchors,at,'shared',key):at=>at;
      });
      start=Math.min(...views.map(v=>v.toShared(v.track.start||0)));
      end=Math.max(...views.map(v=>v.toShared(v.track.end)));
      marks=views.flatMap(v=>v.track.marks.map(m=>({at:v.toShared(Math.min(m.at,m.displayFrom??m.at)),until:v.toShared(Math.max(slowEnd(m),m.displayTo??m.at))}))).sort((a,b)=>a.at-b.at);
      for(const view of views)renderLane(view,end-start);
      const focused=views.find(v=>v.focus!=null);
      const focus=focused?.toShared(focused.focus);
      slider.min=start;slider.max=end;
      slider.disabled=toggle.disabled=restart.disabled=!end;
      const hasInput=views.some(v=>v.track.visual?.contacts.length||v.track.visual?.start!=null);
      t=start<0||hasInput?start:focus!=null?Math.max(0,focus-650000):0;
      playing=!!end;
      previous=performance.now();paint();
      if(playing)raf=requestAnimationFrame(tick);
    }
    function renderLane({root,op,track,ref,focus,toShared},span){
      const $=s=>root.querySelector(s),canvas=$('canvas'),ctx=canvas.getContext('2d');
      const owner=op?.run||run;
      root.dataset.side=owner.side;
      $('.replay-heading').textContent=(owner.side==='target'?'目标':'基线')+'　'+label(owner)+'　·　'+
        seconds(track.end)+'　·　'+track.marks.length+' 处丢帧';
      canvas.onclick=e=>seek(Math.min(toShared(track.end),start+span*e.offsetX/canvas.clientWidth));
      const visual=track.visual;
      $('.replay-device small').textContent=ref?.otherThread?'仅当前帧 · 与操作主线程不同':track.local?'仅当前帧 · 缺少完整操作时序':
        visual?.bounds&&visual.contacts.length?'实测触点 · 尺寸推算 · 模拟页面':
        visual?.contacts.length?'缺少窗口尺寸 · 仅标触摸时刻':'模拟页面 · 无可定位触点';
      const title=scene||op?.app||'应用';
      $('.replay-home strong').textContent=$('.replay-splash strong').textContent=
        title.includes('.')?title.split('.').at(-1).slice(0,2):title.slice(0,2);
      $('.replay-contacts').replaceChildren();
      for(let i=0;i<(visual?.contacts.length||0)+(visual?.demoTap?1:0);i++){
        const dot=document.createElement('span');dot.className='replay-touch';dot.hidden=true;
        dot.innerHTML='<svg viewBox="0 0 64 102"><path d="M32 99Q30 87 14 73L2 56Q0 47 9 49L19 56 9 14Q8 6 15 6Q20 6 22 14L28 35Q32 29 39 35Q44 32 50 39Q57 37 59 47Q65 67 57 80L60 94" fill="#ffdbb7" stroke="#bc7859" stroke-width="1.5"/><path d="M13 16Q13 8 18 12L20 19 15 20" fill="#ffefe4"/></svg>';
        $('.replay-contacts').append(dot);
      }
      if(visual?.bounds)visual.contacts.forEach((contact,i)=>{
        if(contact.coords.length<2)return;
        $('.replay-contacts').insertAdjacentHTML('beforeend',`<svg class="replay-trail" data-contact="${i}" viewBox="0 0 164 340" preserveAspectRatio="none" aria-hidden="true"
          fill="none" stroke-linecap="round" stroke-linejoin="round">
          <polyline stroke="white" stroke-width="5.5"/><polyline stroke="#225eef" stroke-width="3"/>
          <circle r="4" fill="#00a79a" stroke="white" stroke-width="1.6"/>
          <path d="M-7 -5 L0 0 -7 5" stroke="#225eef" stroke-width="3"/>
        </svg>`);
      });
      $('.replay-activity').textContent='';
      for(const cell of $('.replay-cells').children){cell.textContent='';cell.className='';}
      const {marks,events,frames,stages,end}=track;
      $('.replay-page b').textContent=op?.app||scene||'应用';
      $('.replay-hero').textContent=op?.name||'未记录操作';
      $('.replay-info small').textContent=[platformName[op?.raw?.platform],views.length===1?label(owner):'',frames.length?frames.length+' 个绘制回调':'未保存完整帧序列',
        events.length+' 个事件'].filter(Boolean).join(' · ');
      $('.replay-phases').replaceChildren();
      stages.forEach(([a,b],j)=>{
        const btn=buttons($('.replay-phases'),'绘制段 '+(j+1),()=>seek(toShared(a)));
        btn.title=seconds(a)+' – '+seconds(b);
      });
      const box=$('.replay-markers');box.replaceChildren();
      const janks=$('.replay-janks');
      janks.replaceChildren();
      for(const mark of marks){
        const selected=mark.at===focus;
        const b=buttons(janks,(selected?'当前帧 ':'丢帧 ')+seconds(mark.at),()=>seek(toShared(mark.at)));
        b.className=selected?'current':'jank';
        b.title=mark.card?.target?.root_cause||'定位至问题帧';
      }
      janks.scrollLeft=0;
      const chosen=janks.querySelector('.current');
      if(chosen)janks.scrollLeft=chosen.offsetLeft;
      if(track.start<0)buttons(box,'操作起点 0.000 s',()=>seek(0));
      for(const event of events){
        const layer=layers[event[4]],scope=event[6]==='context'?' · 上下文':'';
        const b=buttons(box,(layer?layer+' · ':'')+eventName(event)+' '+seconds(event[0]),()=>seek(toShared(event[0])));
        b.title=event[1]+scope+(event[7]?' · Trace 行 '+event[7]:'');
      }
      $('.replay-key').textContent=track.local?'仅有帧长记录 · 本段不代表完整操作':
        (marks.length?'红色为丢帧 · ':'')+(track.holds?.some(h=>h.display)?'显示信号间隔，应用关联仅供参考':'以回调模拟停顿，非实测上屏')+
        (op?.raw?.platform==='guest'?' · 宿主与客体未确认同帧':'');
      ctx.clearRect(0,0,canvas.width,canvas.height);
      if(end){
        const x=at=>(toShared(at)-start)/span*canvas.width;
        if(start<0){
          ctx.fillStyle='#ece6ff';ctx.fillRect(0,0,x(0),146);
          ctx.fillStyle='#7657bd';ctx.fillRect(x(0),0,3,146);
        }
        if(toShared(end)-start<span){
          ctx.fillStyle='#e2e7ef';
          ctx.fillRect(x(end),0,canvas.width-x(end),146);
        }
        ctx.fillStyle='#6694fc';
        for(const [a,d] of frames)ctx.fillRect(x(a),146,2,-Math.min(145,4+Math.log1p(d/1000)*22));
        for(const m of marks){
          ctx.fillStyle='rgba(220,73,62,.18)';
          ctx.fillRect(x(m.at),0,x(m.at+(m.duration||0))-x(m.at),146);
          ctx.fillStyle='#dc493e';
          ctx.fillRect(Math.min(x(m.at),canvas.width-5),0,5,146);
        }
        if(focus!=null){
          ctx.strokeStyle='#9b281b';ctx.lineWidth=3;ctx.strokeRect(x(focus)-6,2,16,141);
        }
      }
    }
    function paintLane({root,op,track,focus,toShared},t,span){
      const $=s=>root.querySelector(s);
      const {end,marks,events,stages,frames}=track;
      const current=t<end&&marks.findLast(m=>(m.displayFrom<=t&&t<m.displayTo)||(m.at<=t&&t<m.at+Math.max(90000,m.duration||0)));
      const event=events[lastAt(events,t)-1];
      const stage=stages.findIndex(s=>s[0]<=t&&t<s[1]);
      const name=event&&((event[6]==='context'?'上下文 · ':'')+(layers[event[4]]?layers[event[4]]+' · ':'')+eventName(event));
      const action=paintPhone($('.replay-screen'),track,t,event,op);
      const here=focus!=null&&current?.at===focus;
      const cause=(here?item:current?.card)?.target?.root_cause;
      const slowed=current&&playing&&speed.selectedIndex===0&&t<Math.max(slowEnd(current),current.displayTo??current.at);
      const alert=$('.replay-alert');
      alert.hidden=!current;
      if(current)alert.textContent=slowed?'丢帧 · 8 倍慢放':'丢帧 '+seconds(current.at);
      const info=$('.replay-info');
      info.classList.toggle('problem',Boolean(current));
      $('h3').textContent=!end?'缺少操作时间范围':current?(here?'当前帧 · ':'')+'丢帧 '+seconds(current.at):
        t===end?'本次操作播放完成':action||name||op.name;
      $('.replay-info p').textContent=!end?'仅保留了目录或帧卡，无法确定完整操作时序。':
        current?[cause||'未保存该帧根因',current.duration?('帧长 '+(current.duration/1000).toFixed(2)+' ms'):'',
          stage>=0?'绘制段 '+(stage+1):'',slowed?'慢放 8 倍':''].filter(Boolean).join(' · '):
        t<0&&track.visual?.demoTap?'模拟启动前奏 · 不计入操作耗时':
        t<0?'操作前的采集上下文 · 不计入操作耗时与丢帧统计':
        track.visual?.demoTap&&t<track.visual.opened?'启动过程示意 · 桌面点击位置未经 Trace 确认':
        action&&track.visual?.tasks.some(q=>q.begin<=t&&t<q.end)?'多任务动效来自 Trace · 相邻卡片与布局为示意':
        action&&track.visual.contacts.length?'触点来自 Trace · 手指起落与页面为示意':
        selected&&selected.op===op&&focus==null?'已定位操作，缺少当前帧在操作中的位置。':
        event?.[6]==='context'?'上下文事件，未确认归属当前应用':
        stage>=0?'绘制段 '+(stage+1)+' · '+seconds(stages[stage][0])+' – '+seconds(stages[stage][1]):
        events.length?'按已保存的事件时间回放':'未保存手势，按已有帧时间回放';
      const active=$('.replay-phases').children;
      for(let j=0;j<active.length;j++)active[j].classList.toggle('active',j===stage);
      // A presentation cue driven solely by observed callback starts, not a scroll estimate.
      const lo=lastAt(frames,t);
      const stamp=lo?frames[lo-1][0]:0;
      $('.replay-cadence').hidden=!frames.length;
      $('.replay-cadence span').textContent=lo?'绘制回调 '+lo+' / '+frames.length:'等待绘制回调';
      $('.replay-cadence i').style.transform='translateX('+((stamp/1e6)%1)*400+'%)';
      $('.replay-screen').classList.toggle('problem',!!current);
      $('.replay-chart i').style.left=(span?(toShared(t)-start)/span*100:0)+'%';
      $('.replay-time').textContent=seconds(t);
      $('.replay-detail').textContent=current?frameDetail((here?item:current.card)?.target):'';
    }
    function paint(){
      for(const view of views)paintLane(view,Math.min(view.toLocal(t),view.track.end),end-start);
      const steps=Array.from($('.replay-sync').querySelectorAll('[data-at]'));
      const active=steps.findLast(b=>Number(b.dataset.at)<=t);
      for(const b of steps)b.classList.toggle('active',b===active);
      slider.value=t;
      $('output').textContent=seconds(t)+' / '+seconds(end);
      toggle.textContent=playing?'暂停':t===end?'重播':'播放';
    }
    function seek(at){
      cancelAnimationFrame(raf);playing=false;t=Math.min(end,Math.max(start,at));paint();
    }
    function tick(now){
      const slow=speed.selectedIndex===0&&marks.some(m=>t>=m.at-50000&&t<m.until);
      const gesture=speed.selectedIndex===0&&views.some(v=>v.track.visual?.contacts.some(c=>t>=v.toShared(c.a-110000)&&t<=v.toShared(c.b+140000)));
      const scrolling=speed.selectedIndex===0&&views.some(v=>scrollAt(v.track.visual,v.toLocal(t)));
      const launch=speed.selectedIndex===0&&views.some(v=>{
        const ui=v.track.visual,local=v.toLocal(t);
        return ui?.start!=null&&local>=ui.start-450000&&local<ui.opened;
      });
      const hold=speed.selectedIndex===0&&views.some(v=>{
        const local=v.toLocal(t);
        return v.track.visual?.tasks.some(q=>q.recents?.hold!=null&&q.begin<=local&&local<q.recents.b);
      });
      const rate=slow?0.125:hold?0.14:gesture?0.24:launch?0.4:scrolling?0.5:speed.selectedIndex===2?2:1;
      // Enter the slow segment even after a long browser frame.
      const next=t+Math.max(0,now-previous)*1000*rate;
      const crossed=speed.selectedIndex===0&&marks.find(m=>t<m.at&&m.at<=next);
      t=Math.min(end,crossed?crossed.at:next);
      previous=now;playing=t<end;paint();
      if(playing)raf=requestAnimationFrame(tick);
    }
    toggle.onclick=()=>{
      if(playing){seek(t);return;}
      if(t>=end)t=start;
      playing=true;previous=performance.now();raf=requestAnimationFrame(tick);
    };
    restart.onclick=()=>{seek(start);toggle.click();};
    slider.oninput=()=>seek(+slider.value);
    dialog.onclose=()=>{cancelAnimationFrame(raf);dialog.remove();};
    if(available){
      choose(version,versions,s=>s==='baseline'?'基线':'目标',preferred.side);
      version.onchange=()=>{
        const group=runs.filter(r=>r.side===versions[version.selectedIndex]);
        changeSide(group.find(r=>r.id!=null&&r.id===run.id)||group.find(r=>r.operations.some(x=>x.name===op?.name)),op);
      };
      changeSide(preferred,selected?.op);
    }
    dialog.showModal();
  }
  return {open,buildCase,timeline,counterpart,phaseGuide,convertTime,screenClock,frameDetail,scrollAt,scrollPosition,fingerPosition,touchTrail};
})();
