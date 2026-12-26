// Same presentation audit for standalone reports and offline batch acceptance.
// No access to Trace readers, matching or cause decisions.
globalThis.PerfSageReplayQuality=(()=>{
  const {buildCase,timeline,phoneStateAt,pageOffset,illustratedPage,counterpart,pairedLayouts,
    applicationMotion,slowRange}=globalThis.PerfSageReplay;
  const checks={
    duplicate_step:['error','同一执行内步骤重复'],
    foreground_artwork_mismatch:['error','已确认前台与显示应用冲突'],
    invalid_motion:['error','画面位移无效'],
    seek_mismatch:['error','反向定位与顺播状态不同'],
    invalid_slow_window:['error','丢帧未落在慢放区间'],
    invalid_transition:['error','应用过渡方向或进度异常'],
    check_paired_layout:['review','同路由双侧布局不同'],
    check_short_route:['review','路由短暂切回'],
    check_short_transition:['review','画面短暂切回'],
    check_same_route_switch:['review','同路由素材反复切换'],
    check_relaunch:['review','应用画面重新进入启动页'],
    unbound_swipe:['gap','有划动轨迹，缺少页面滚动依据'],
    check_touch_direction:['review','列表位移与触点不一致'],
    check_window_flash:['review','悬浮窗或面板短暂闪现'],
    check_hard_cut:['review','应用交接未看到过渡'],
    check_card_clock:['review','帧卡与操作丢帧位置不同'],
    unrouted_web_takeover:['review','网页缺少路由依据'],
    empty_display:['review','设备未显示页面或桌面'],
    system_launch_only:['gap','有启动动效，缺少应用绘制帧'],
    input_without_position:['gap','有应用输入回调，缺少可定位触点'],
    missing_replay:['gap','操作缺少回放轨道'],
    focus_without_producer:['gap','焦点已确认，缺少对应应用画面'],
    missing_pair:['gap','双侧报告缺少可对照步骤']
  };
  const levels=['error','review','gap','clean'];
  const labels={error:'一致性错误',review:'待复核',gap:'证据不足',clean:'未发现异常'};
  function reportOf(input){
    const body=input.analysis||input;
    if(body.frame)return body;
    return {frame:Array.isArray(body)?{user_operation_replays:body}:body,overview:body.overview,report_layout:body.report_layout};
  }
  // Index once by scene. Never walk every frame card for every case.
  function groups({frame,overview={}}){
    const cases=new Map();
    function group(key){
      if(!cases.has(key))cases.set(key,{frame:{user_operation_replays:[],items:[],baseline_items:[],drawing_series:{}},
        overview:{operation_comparison:{rows:[]},operation_execution_coverage:{operation_index_coverage:[]}}});
      return cases.get(key);
    }
    for(const r of frame.user_operation_replays||[])group(r.test_scene_name).frame.user_operation_replays.push(r);
    for(const r of overview.operation_execution_coverage?.operation_index_coverage||[])
      group(r.test_case_name).overview.operation_execution_coverage.operation_index_coverage.push(r);
    for(const r of overview.operation_comparison?.rows||[])if(r.operation_alignment?.length)
      group(r.test_scene_name).overview.operation_comparison.rows.push(r);
    const baseline=new Map();
    for(const [id,series] of Object.entries(frame.drawing_series||{}))
      for(const key of Object.values(series.baseline_jank_cards||{}))baseline.set(key,id);
    for(const field of ['items','baseline_items'])for(const card of frame[field]||[]){
      if(!card.test_scene_name)continue;
      const selected=group(card.test_scene_name).frame;
      selected[field].push(card);
      const id=card.drawing_timeline?.series_id??(field==='baseline_items'?baseline.get(card.frame_key):null);
      if(id!=null&&frame.drawing_series?.[id])selected.drawing_series[id]=frame.drawing_series[id];
    }
    return cases;
  }

  function* inspect(input,{deep=false,observe}={}){
    const report=reportOf(input);
    const rows=report.frame.user_operation_replays;
    if(!Array.isArray(rows)||!rows.length)throw new Error('No user_operation_replays in input');
    const coverage={gesture:0,touchTarget:0,route:0,control:0,media:0,window:0,focus:0,appFocus:0,referenceOnly:0,
      multipleApps:0,web:0,appSwitch:0,transition:0,gestureTransition:0,systemTransition:0,
      handoffIllustration:0,hostGesture:0,guestGesture:0,slowMarks:0,limited:0,stepOnly:0};
    const result={hasCards:Array.isArray(report.frame.items),operations:0,targets:0,samples:0,paired:0,flagged:0,coverage,reasons:{},issues:[],steps:[],
      counts:{error:0,review:0,gap:0,clean:0},mode:deep?'deep':'boundary'};
    const cases=groups(report);
    result.cases=cases.size;
    const pairedReport=report.report_layout?.has_baseline||rows.some(r=>r.side==='baseline');
    for(const [scene,group] of cases){
      const {runs}=buildCase(group,scene);
      for(const run of runs){
        const seen=new Set();
        let last;
        for(const op of run.operations){
          const track=timeline(op),v=track.visual;
          const step={scene,side:run.side,execution:run.display??run.id,executionId:run.id,ordinal:op.ordinal,
            name:op.name,source:op.source,platform:track.raw?.platform,app:track.replayApp?.name||track.package,
            identityBasis:track.raw?.application_identity?.basis,appRoute:track.appRoute,fidelity:track.fidelity,
            start:track.start,end:track.end,us:0,status:'clean',reasons:[],frames:track.frames.length,
            janks:track.marks.length,transitions:0,contacts:0,focus:false,samples:0};
          const flag=(reason,us,line)=>{
            if(step.reasons.includes(reason))return;
            const status=checks[reason][0];
            if(levels.indexOf(status)<levels.indexOf(step.status)){
              step.status=status;step.us=us;
            }
            step.reasons.push(reason);
            result.reasons[reason]=(result.reasons[reason]||0)+1;
            result.issues.push({reason,scene,side:run.side,execution:step.execution,ordinal:op.ordinal,
              source:op.source,us,line,status,step:result.operations});
          };
          const key=JSON.stringify([op.ordinal,op.name]);
          if(seen.has(key))flag('duplicate_step',0);
          seen.add(key);
          const peer=run.side==='target'&&counterpart(runs,op);
          if(run.side==='target')result.targets++;
          if(peer){
            result.paired++;
            if(peer.stepOnly)coverage.stepOnly++;
            step.pair=peer.stepOnly?'step':'timeline';
            const other=timeline(peer).visual;
            const layouts=v&&other?pairedLayouts(v,other):[];
            for(const [name,kind] of layouts){
              for(const side of [v,other]){
                const page=side.pages.find(([,x])=>x?.component===name)?.[1];
                if(page&&!page.search&&illustratedPage(side.profile,page,layouts)?.kind!==kind)
                  flag('check_paired_layout',side===v?page.since:0,page.line);
              }
            }
          }else if(run.side==='target'&&pairedReport)flag('missing_pair',0);
          if(!v)flag('missing_replay',0);
          else {
            const consecutive=last&&op.ordinal!=null&&last.ordinal!=null&&+op.ordinal===+last.ordinal+1&&
              op.raw?.platform===last.platform&&run.id!=null;
            yield; // Return control after building this timeline, before probing its boundaries.
            yield* inspectStep(track,op,step,flag,coverage,deep,observe,consecutive?last:null);
          }
          step.reasons.sort((a,b)=>levels.indexOf(checks[a][0])-levels.indexOf(checks[b][0]));
          result.steps.push(step);
          result.counts[step.status]++;
          result.operations++;
          result.samples+=step.samples;
          if(step.status!=='clean')result.flagged++;
          last=step;
          yield result.operations;
        }
      }
    }
    result.unpairedTargets=pairedReport?result.targets-result.paired:0;
    result.passPercent=result.operations?Math.round(10000*result.counts.clean/result.operations)/100:null;
    return result;
  }
  function audit(input,options){
    const work=inspect(input,options);
    let out;
    do{out=work.next();}while(!out.done);
    return out.value;
  }
  function* inspectStep(track,op,step,flag,coverage,deep,observe,last){
    const v=track.visual;
    const lanes=[track,...(track.peers?.values()||[])].filter(Boolean);
    const kinds=new Set(),layers=new Set(),points=new Set([track.start,0,track.end]);
    const add=t=>{if(Number.isFinite(t)&&t>=track.start&&t<=track.end)points.add(t);};
    const around=t=>{add(t-1);add(t);};
    const frontPackages=new Set();
    for(const [t,f] of v.foreground){
      around(t);
      if(f?.package&&!f.reference)frontPackages.add(f.package);
    }
    for(const lane of lanes){
      const ui=lane.visual;
      for(const e of ui.signals){
        if(e[6]==='owner'&&e[4]===ui.platform)kinds.add(e[1]);
        if(deep)add(e[0]);
      }
      // Node commands and gesture hints have separate per-event coverage.
      // Keep presentation probes on the existing frame and input clock.
      for(const c of ui.contacts){
        if(c.state!=='complete')continue;
        layers.add(c.layer);
        if(c.scope!=='context'&&c.layer===ui.platform)step.contacts++;
        add(c.a);add(c.b);
      }
      let prior,name,at;
      for(const [t,page] of ui.pages){
        add(t);
        if(!page?.component||page.reference){name=prior=undefined;continue;}
        if(name===page.component)continue;
        if(page.component===prior&&t-at<80000)flag('check_short_route',at);
        prior=name;name=page.component;at=t;
      }
      for(const a of ui.actions){around(a.at);add(a.until);}
      for(const q of ui.tasks){around(q.begin);around(q.visibleUntil??q.end);}
      for(const [, ,samples] of ui.media)if(samples.length){
        add(samples[0][0]);add(samples.at(-1)[0]);
        if(deep)for(const [t] of samples)add(t);
      }
      for(const surface of ui.surfaces){
        let visible;
        for(const [t,,,,,alpha] of surface[2]){
          if(visible!==(alpha>0))around(t);
          visible=alpha>0;
        }
      }
      for(const series of [ui.focus,ui.script,ui.mini,ui.motion.turns,lane.life])for(const [t] of series||[])add(t);
      if(deep)for(const [t] of lane.events)add(t);
    }
    const observed={
        gesture:layers.size,hostGesture:v.platform==='guest'&&layers.has('host'),guestGesture:v.platform==='guest'&&layers.has('guest'),
        touchTarget:kinds.has('touch_listener')||kinds.has('text_click'),
        route:['router_main','router_page','nav_destination','performResume','ability_resume'].some(k=>kinds.has(k)),
        control:kinds.has('view_type')||kinds.has('node_update'),media:lanes.some(l=>l.visual.media.length),
        window:v.sessions.length||kinds.has('modal_visible')||v.primary,focus:kinds.has('field_focus'),
        appFocus:frontPackages.size,referenceOnly:!frontPackages.size&&v.foreground.some(([,f])=>f?.reference),
        multipleApps:lanes.length>1,web:v.media.some(m=>m[0].startsWith('web_')),appSwitch:frontPackages.size>1
    };
    for(const field in observed)if(observed[field])coverage[field]++;
    step.focus=frontPackages.size>0;
    step.system=!!v.systemOnly;
    step.identity=step.system?'system':track.package?'resolved':step.app?'reported':'unresolved';
    if(step.system)step.app='系统场景';
    else if(step.appRoute)step.app=step.appRoute.map(x=>x.name).join(' → ');
    const opening=v.actions.find(a=>a.scene==='OPEN_APP');
    if(opening&&v.systemOnly&&!step.frames)flag('system_launch_only',opening.at,opening.line);
    for(const drag of v.drags){
      if(drag.type!=='unbound'||drag.state!=='complete'||drag.scope!=='owner'||drag.layer!==v.platform||
         !v.bounds||v.systemOnly||v.tasks.length||v.actions.some(a=>a.at<=drag.b&&a.until>=drag.a&&a.view))continue;
      const [,x,y]=drag.coords[0],[,endX,endY]=drag.coords.at(-1);
      if(Math.abs(y-endY)>Math.max(.15*v.bounds.height,Math.abs(endX-x))&&
         !v.motion.turns.some(([,turn])=>turn.a<=drag.b&&turn.b>=drag.a))flag('unbound_swipe',drag.a);
    }
    const delivered=v.signals.find(e=>e[1]==='input_delivery'&&e[4]===v.platform&&e[6]==='owner');
    if(delivered&&(!v.bounds||!step.contacts))flag('input_without_position',delivered[0],delivered[7]);
    step.layers=[...layers];
    step.owner=track.package;
    if(!track.frames.length&&!layers.size&&!v.signals.length&&!v.media.length&&!v.surfaces.length){
      if(step.status==='clean')step.status='gap';
      step.insufficient=true;
    }
    step.diagnostic=step.system?'系统动效':v.platform==='guest'&&layers.has('host')&&!layers.has('guest')?'仅宿主触点':step.contacts?'触点轨迹':delivered?'输入回调':'绘制与事件';
    const markedFrames=new Set(track.frames.filter(x=>x[2]===1).map(x=>x[0]));
    for(const ref of op.cards){
      if(ref.otherThread)continue;
      if(ref.at==null||markedFrames.size&&!markedFrames.has(ref.at))flag('check_card_clock',ref.at??0);
    }
    const savedMarks=new Set(track.marks.map(m=>m.at));
    for(const at of markedFrames)if(!savedMarks.has(at))flag('invalid_slow_window',at);
    for(const m of track.marks){
      const [a,b]=slowRange(m);
      if(!(a<=m.at&&m.at<b&&m.at>=track.start&&m.at<track.end))flag('invalid_slow_window',m.at);
      else coverage.slowMarks++;
      add(m.at);add(a);add(b);
    }
    for(const [start,c] of track.changes||[]){
      around(start);around(c.at);add(c.end);
      const middle=Math.floor((c.at+c.end)/2);
      add(middle);
      const motion=applicationMotion(track,middle,phoneStateAt(track,middle));
      if(!motion||motion.change!==c)continue;
      if(!(motion.progress>0&&motion.progress<1&&Math.abs(motion.direction)===1))flag('invalid_transition',middle);
      coverage.transition++;step.transitions++;
      if(c.drag)coverage.gestureTransition++;
      if(c.basis==='系统动效')coverage.systemTransition++;
      if(c.priorOp)coverage.handoffIllustration++;
      step.highlight??=middle;
    }
    // A bounded diagnostic sweep is opt-in only. Normal reports probe event
    // boundaries and disclose any cap instead of sampling at display rate.
    if(deep){
      const stride=Math.max(16667,Math.ceil((track.end-track.start)/1800));
      for(let t=track.start;t<track.end;t+=stride)add(t);
    }
    let times=[...points].sort((a,b)=>a-b);
    if(!deep&&times.length>144){
      step.omitted=times.length-144;coverage.limited++;
      times=Array.from({length:144},(_,i)=>times[Math.round(i*(times.length-1)/143)]);
    }
    const history=[];
    let previous,prior,changed,lastSkin,priorSkin,component,lastPanel,panelAt,lastFront=last?.lastFront;
    const snapshot=t=>{
      const s=phoneStateAt(track,t),active=s.displayTrack,ui=active.visual,front=s.foreground;
      const motion=applicationMotion(track,t,s);
      const owner=active.package;
      if(s.unbound&&!motion)flag('focus_without_producer',t,front?.line);
      else if(!s.unbound&&front?.package&&!front.reference&&owner&&front.package!==owner)
        flag('foreground_artwork_mismatch',t,front.line);
      if(s.pageState?.kind==='web'&&!s.pageState.component)flag('unrouted_web_takeover',t,s.pageState.line);
      const p=pageOffset(ui,s.pageState,s.motionAt);
      const kind=s.recent?'tasks':s.page?s.splash?'launch':'app':s.home?'home':'blank';
      const skin=kind==='app'&&(s.mini?'mini':s.script?.view||illustratedPage(ui.profile,s.pageState)?.kind);
      const panel=[s.panel?.view,...s.floating.map(x=>x.panel.windowKey)].join('/');
      return {kind,component:s.pageState?.component,panel,rect:s.primary?.rect,rows:p.rows,clip:p.clip,
        modal:s.pageState?.modal?.line,field:s.pageState?.field,skin,owner,pkg:front?.package,window:front?.window,
        reference:!!front?.reference,thread:active.raw?.thread_id,clock:s.motionAt,unbound:s.unbound,
        change:motion?.change.kind,progress:motion?.progress,measured:!!s.primary};
    };
    for(const t of times){
      const state=snapshot(t),{kind,skin,panel}=state;
      if(kind==='app'&&!state.unbound&&state.pkg&&!state.reference){
        if(lastFront&&lastFront!==state.pkg&&!state.change&&!state.measured&&
           (!previous||previous==='app')&&!v.tasks.length&&!step.omitted&&v.launch==null&&!v.launchHint)
          flag('check_hard_cut',t);
        lastFront=state.pkg;
      }else if(kind!=='app'||state.unbound&&!state.change)lastFront=undefined;
      const route=JSON.stringify([state.owner,state.component]);
      if(kind!=='app'||component!==route){lastSkin=priorSkin=undefined;component=route;}
      if(skin&&skin!==lastSkin){
        if(skin===priorSkin)flag('check_same_route_switch',t);
        priorSkin=lastSkin;lastSkin=skin;
      }
      if(kind!==previous){
        if(kind==='blank'&&!state.change)flag('empty_display',t);
        if(kind==='launch'&&previous==='app'&&!state.change)flag('check_relaunch',t);
        if(kind===prior&&t-changed<80000)flag('check_short_transition',changed);
        prior=previous;previous=kind;changed=t;
      }
      if(lastPanel!==panel){
        if(lastPanel&&t-panelAt<80000&&panelAt>track.start)flag('check_window_flash',panelAt);
        lastPanel=panel;panelAt=t;
      }
      if(!Number.isFinite(state.rows+state.clip))flag('invalid_motion',t);
      if(deep)history.push(JSON.stringify(state));
      if(observe)observe(t,state);
      if(++step.samples%32===0)yield;
    }
    step.lastFront=lastFront;
    if(deep)for(let i=times.length-1;i>=0;i--){
      if(history[i]!==JSON.stringify(snapshot(times[i]))){flag('seek_mismatch',times[i]);break;}
      if(i%32===0)yield;
    }
    for(const lane of lanes)for(const [,drag] of lane.visual.motion.swipes){
      const [a,b]=[drag.coords[0],drag.coords.at(-1)];
      const start=phoneStateAt(track,drag.a),end=phoneStateAt(track,drag.b);
      if(start.displayTrack!==lane||end.displayTrack!==lane||!start.page||!end.page||
         start.pageState?.component!==end.pageState?.component||start.pageState?.modal||end.pageState?.modal||
         end.pageState?.range||end.motionAt<=start.motionAt)continue;
      const delta=pageOffset(lane.visual,end.pageState,end.motionAt).rows-pageOffset(lane.visual,start.pageState,start.motionAt).rows;
      if(delta*(a[2]-b[2])<=0)flag('check_touch_direction',drag.a);
    }
    if(step.status==='clean')step.us=step.highlight??track.marks[0]?.at??
      (v.contacts.length?Math.max(track.start,Math.floor((v.contacts[0].a+v.contacts[0].b)/2)):Math.max(0,Math.floor(track.end/2)));
  }
  // Rank distinct evidence classes first; do not let repeated failures from
  // one execution consume the entire review budget.
  function samples(result,limit=12){
    const priority=s=>s.transitions?0:s.janks?1:s.contacts?2:3;
    const ranked=result.steps.map((s,i)=>i).sort((a,b)=>{
      const x=result.steps[a],y=result.steps[b];
      return levels.indexOf(x.status)-levels.indexOf(y.status)||priority(x)-priority(y)||y.janks-x.janks||a-b;
    });
    const picked=[],seen=new Set();
    for(const status of levels){
      const group=ranked.filter(i=>result.steps[i].status===status);
      for(const distinct of [true,false])for(const i of group){
        if(picked.length>=limit)return picked;
        const s=result.steps[i];
        const key=JSON.stringify([s.platform,s.side,s.reasons[0]||s.diagnostic,priority(s)]);
        if(picked.includes(i)||distinct&&seen.has(key))continue;
        picked.push(i);seen.add(key);
      }
    }
    return picked;
  }
  return {reportOf,inspect,audit,samples,labels,levels,checks};
})();
