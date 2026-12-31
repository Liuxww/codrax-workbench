// One lazy view per case. All timings below are in microseconds on the saved operation clock.
globalThis.PerfSageReplay=(()=>{
  const artwork=globalThis.PerfSageArtwork;
  const cache=new WeakMap();
  const compare=new Intl.Collator('zh-CN',{numeric:true}).compare;
  const seconds=us=>(us<0?'操作前 ':'')+(Math.abs(us)/1e6).toFixed(3)+' s';
  const label=run=>run.display!=null?'执行 ID '+run.display:
    run.capture?'原始采集 '+run.capture:'执行 ID 未提供';

  function sameRecording(prev,op,b){
    const a=prev?.raw;
    return a&&b&&a.source_id&&a.source_id===b.source_id&&a.platform===b.platform&&
          a.execution_id!=null&&a.execution_id!==''&&a.execution_id===b.execution_id&&
          prev.ordinal!=null&&+op.ordinal===+prev.ordinal+1&&
          a.start_ns<a.end_ns&&b.start_ns<b.end_ns;
  }
  function adjacent(prev,op,b){
    return sameRecording(prev,op,b)&&prev.raw.end_ns===b.start_ns;
  }
  // Same script boundary as operation_story.operation_intent. The prefix
  // describes the test, not the action. Never replace the business key.
  function operationText(name){
    const text=(name||'').trim();
    const step=/(?:^|-)\d+、\s*(.+)$/s.exec(text);
    return step?step[1]:text.replace(/^_+|_(?:转场|启动|应用内操作)$/g,'');
  }
  function miniHost(raw){
    // A catalogue-only comm suffix can decorate a screen, never select a producer.
    if(raw.application_identity?.basis==='short_name')return;
    const id=raw.application_identity?raw.application_identity.name:raw.app_name;
    return artwork.lookup(id?.split(':',1)[0])?.miniHost;
  }
  function exitsMini(text,host){
    return /(?:关闭|退出|离开).*小程序|返回桌面/.test(text)||
      /返回|回到|退回|启动|退出/.test(text)&&text.includes(host)&&!text.includes('小程序');
  }
  function matchesLaunch(raw,[at,kind,layer,p,scope]){
    if(kind!=='launch_from_icon')return false;
    const app=raw.application_identity?raw.application_identity.name:raw.app_name;
    if(raw.application_identity&&!app||p.package&&p.package!==app)return false;
    return scope==='package'||at===raw.context_launch_us||
      scope==='owner'&&!!p.package&&(raw.platform!=='guest'||layer==='guest');
  }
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
      if(ordinal==='')ordinal=null;
      const matches=run.operations.filter(op=>op.name===name&&
        (ordinal==null||op.ordinal==null||String(op.ordinal)===String(ordinal)));
      let slot=matches.length===1?matches[0]:null;
      if(!slot){
        slot={name,ordinal,candidates:[]};
        run.operations.push(slot);
      }
      slot.ordinal??=ordinal;
      if(arguments.length===3)return;
      let op=slot.candidates.find(c=>c.source===source);
      if(!op){
        op={run,name,source,app,cards:[],raws:[],tracks:[]};
        slot.candidates.push(op);
      }
      op.app||=app;
      return op;
    }
    for(const row of coverage){
      if(row.test_case_name!==scene)continue;
      const run=owner(row.side,null,row.test_case_execution_id,row.display_execution_id,row.capture_label);
      for(const sid of row.source_ids||[])bySource.set(row.side+':'+sid,run);
      for(const [ordinal,name] of row.operation_sequence||[])operation(run,name,ordinal);
    }
    function owner(side,sid,id,display,capture){
      const key=side+':'+sid;
      const known=sid&&bySource.get(key);
      if(known&&(id==null||known.id==null||String(known.id)===String(id)))return known;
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
          // Older lanes without an ordinal cannot distinguish repeated names.
          // Keep these in the overview, never append a phantom step.
          if(lane.operation_ordinal==null&&run.operations.filter(x=>x.name===row.atom_scene_operation).length>1)continue;
          const op=operation(run,row.atom_scene_operation,lane.operation_ordinal,track.source_id,row.app_name);
          op.tracks.push({track,lane});
        }
      }
    }
    for(const raw of frame.user_operation_replays||[]){
      if(raw.test_scene_name!==scene)continue;
      const run=owner(raw.side,raw.source_id,raw.execution_id);
      const ordinal=raw.operation_index==null||raw.operation_index===''?null:raw.operation_index;
      const op=operation(run,raw.atom_scene_operation,ordinal,raw.source_id,raw.app_name);
      op.raws.push(raw);
    }
    const baseline=new Map();
    for(const series of Object.values(frame.drawing_series||{})){
      for(const [us,key] of Object.entries(series.baseline_jank_cards||{}))baseline.set(key,[series,+us]);
    }
    for(const [side,items] of [['target',frame.items],['baseline',frame.baseline_items]]){
      for(const card of items||[]){
        if(card.test_scene_name!==scene)continue;
        const clock=card.replay_clock||{},binding=card.drawing_timeline;
        const [series,position]=binding
          ? [frame.drawing_series?.[binding.series_id],binding.positions[side==='target'?0:1]]
          : side==='baseline'?baseline.get(card.frame_key)||[]:[];
        const sid=clock.source_id||card.target?.source_id||(side==='baseline'?series?.baseline_source:null);
        const execution=side==='baseline'?bySource.get('baseline:'+sid)?.id:series?.execution_id;
        const run=owner(side,sid,execution,card.display_execution_id,card.capture_label);
        run.display??=card.display_execution_id;
        run.capture??=card.capture_label;
        const op=operation(run,card.atom_scene_operation||'未绑定操作',card.operation_ordinal,sid,card.app_name);
        const ref={card,position,clock};
        op.cards.push(ref);
        owners.set(card,{run,op,ref});
        if(series){
          ref.series=series;
          op.series=series;
          if(side==='target'&&series.baseline_source&&series.baseline){
            // The drawing chart can be the only saved baseline, including
            // operations without a jank card. Its execution need not be the target ID.
            const other=owner('baseline',series.baseline_source,null);
            if(card.operation_ordinal==null&&other.operations.filter(x=>x.name===op.name).length>1)continue;
            const peer=operation(other,op.name,card.operation_ordinal,series.baseline_source,card.app_name);
            peer.series??=series;
          }
        }
      }
    }
    for(const run of runs){
      // One business step can have multiple recordings and multiple producers.
      // Keep each clock intact. Never attach a card to another recording's frames.
      run.operations.sort((a,b)=>(a.ordinal??Infinity)-(b.ordinal??Infinity));
      const scores=new Map(),priorBySource=new Map();
      for(const slot of run.operations)for(const op of slot.candidates){
        op.ordinal=slot.ordinal;
        op.candidates=slot.candidates;
        const prior=priorBySource.get(op.source);
        const text=operationText(op.name);
        const hint=text.includes('小程序');
        const desktopStep=/启动|打开|返回\s*桌面/.test(text);
        op.entryRank=0;
        let bestRank=-1,bestHost,bestForeground=false,bestPrimary=false;
        for(const raw of op.raws){
          const host=miniHost(raw);
          let rank=0;
          if(host){
            const continued=prior?.host===host&&adjacent(prior,op,raw);
            let interaction=false;
            // A single producer already in a labelled chain needs no ranking scan.
            const route=(op.raws.length>1||!hint&&!continued)&&raw.events?.some(e=>{
              if(e[0]<0||e[4]!=='owner'||raw.platform==='guest'&&e[2]!=='guest')return false;
              if(e[1]==='text_click'||e[1]==='input_delivery'||e[1]==='system_interaction'&&e[3].scene==='ACE_CLICK')interaction=true;
              return pageEvidence.has(e[1])&&artwork.miniRoute(host,e[3].component);
            });
            // Route evidence outranks text. Prefer the named host over a
            // background producer only for a mini-program operation chain.
            if(route||hint||continued){
              const relevance=text.includes(host)?4:continued?3:scene.startsWith(host)?2:1;
              rank=(route?10:0)+2*relevance+Number(interaction);
            }
          }
          // Count once, without allocating a frame array.
          let n=0;
          const frames=raw.frames||'';
          for(let i=frames.indexOf(';');i>=0;i=frames.indexOf(';',i+1))n++;
          // A VRI draw can time a launch but cannot identify the focused producer.
          const app=op.raws.length>1&&n>0&&replayPackage(raw);
          const foreground=!!app&&raw.events.some(([us,kind,layer,p])=>
            us>=0&&layer===raw.platform&&(layer==='harmony'?
              kind==='surface_focus'&&p.scene==='AppWindow'&&p.node&&p.focus_line!=null:
              kind==='input_focus'&&p.state==='true'&&p.package===app));
          // Preserve the shared operation choice when several apps gained
          // focus. Subsequent switches still follow their own Trace events.
          const primary=n>0&&(raw.producer_basis==='input'||raw.producer_basis==='focus');
          const desktop=raw.events?.some(([at,kind,layer,p])=>at>=0&&kind==='surface_focus'&&
            p.scene==='SCBDesktop'&&layer===(raw.platform==='guest'?'host':raw.platform));
          const launch=(desktopStep||desktop)&&raw.events?.some(e=>matchesLaunch(raw,e));
          const entryRank=(launch?2:0)+(desktop?1:0);
          if(entryRank<op.entryRank||entryRank===op.entryRank&&
             (bestPrimary&&!primary||bestPrimary===primary&&bestForeground&&!foreground))continue;
          const preferred=entryRank>op.entryRank||primary!==bestPrimary||foreground!==bestForeground||rank>bestRank;
          if(preferred){
            bestHost=host;
            op.ambiguousHost=false;
          }else if(rank>0&&rank===bestRank&&host!==bestHost)op.ambiguousHost=true;
          if(preferred||rank===bestRank&&n>op.frameCount){
            op.entryRank=entryRank;
            op.raw=raw;op.frameCount=n;bestRank=rank;bestForeground=foreground;bestPrimary=primary;
          }
        }
        if(bestRank>0&&!op.ambiguousHost){
          op.miniHost=bestHost;
          if(!exitsMini(text,bestHost))
            priorBySource.set(op.source,{raw:op.raw,ordinal:op.ordinal,host:bestHost});
        }
        // Classify the clock before any entry point chooses a default card.
        // Opening a timeline must not change the result of a later open.
        for(const ref of op.cards){
          const tid=ref.clock.thread_id??ref.series?.[run.side+'_tid'];
          if(op.raw?.thread_id!=null&&tid!=null&&String(tid)!==String(op.raw.thread_id))ref.otherThread=true;
        }
        if(op.raw&&op.series){
          if(run.side==='baseline'&&op.series.baseline_tid!=null){
            if(String(op.series.baseline_tid)!==String(op.raw.thread_id))op.series=undefined;
          }else if(op.raws.length>1||op.cards.some(ref=>ref.series===op.series&&ref.otherThread)){
            op.series=op.cards.find(ref=>ref.series&&!ref.otherThread&&
              String(ref.clock.thread_id??ref.series[run.side+'_tid'])===String(op.raw.thread_id))?.series;
          }
        }
        const compatible=op.tracks.filter(({track})=>!op.raw||
          (op.raw.thread_id===track.thread_id&&
           (track.start_ns==null||op.raw.start_ns==null||track.start_ns===op.raw.start_ns)));
        const best=compatible.sort((a,b)=>Number(!!b.track.main)-Number(!!a.track.main)||
          (b.track.frames||0)-(a.track.frames||0))[0];
        if(best)Object.assign(op,best);
        op.frameCount=Math.max(op.frameCount||0,op.track?.frames||0);
        op.quality=op.frameCount||op.raw?.gestures?.length||op.raw?.events?.length||op.series?2:op.cards.length||op.raw?1:0;
        if(!op.source)continue;
        const score=scores.get(op.source)||{source:op.source,coverage:0,frames:0};
        score.coverage+=Number(op.quality===2);
        score.frames+=op.frameCount;
        scores.set(op.source,score);
      }
      run.sourceCount=scores.size;
      run.primarySource=[...scores.values()].sort((a,b)=>b.coverage-a.coverage||b.frames-a.frames||
        compare(a.source,b.source))[0]?.source;
      run.operations=run.operations.map(slot=>{
        const best=slot.candidates.sort((a,b)=>b.quality-a.quality||
          b.entryRank-a.entryRank||
          Number(b.source===run.primarySource)-Number(a.source===run.primarySource)||
          b.frameCount-a.frameCount||compare(a.source,b.source))[0];
        return best||{run,name:slot.name,ordinal:slot.ordinal,cards:[]};
      });
      // Only adjacent cuts share measured state. Within this case/run a
      // discontinuity can carry a labelled page reference, never a window.
      // A missing step cannot supply a gesture, clock or focus.
      for(let i=1;i<run.operations.length;i++){
        const prev=run.operations[i-1],op=run.operations[i],a=prev.raw,b=op.raw;
        if(a&&b&&a.platform===b.platform&&a.execution_id!=null&&a.execution_id!==''&&
           String(a.execution_id)===String(b.execution_id)&&prev.ordinal!=null&&+op.ordinal>+prev.ordinal&&
           (a.source_id!==b.source_id||b.start_ns>a.end_ns||+op.ordinal!==+prev.ordinal+1)){
          op.discontinuous=true;
          if(replayPackage(b)&&replayPackage(a)===replayPackage(b))op.pagePrevious=prev;
        }
        // Separate recordings have independent clocks. Keep a labelled
        // reference only; never compare their timestamps or transfer windows.
        if(a&&b&&a.source_id!==b.source_id){
          if(a.side===b.side&&a.platform===b.platform&&a.execution_id!=null&&a.execution_id!==''&&
             String(a.execution_id)===String(b.execution_id)&&prev.ordinal!=null&&+op.ordinal===+prev.ordinal+1&&
             replayPackage(b))op.referencePrevious=prev;
          continue;
        }
        if(!sameRecording(prev,op,b)||a.end_ns>b.start_ns)continue;
        if(a.end_ns===b.start_ns)op.devicePrevious=prev;
        else if(b.start_ns-a.end_ns<=b.focus_lookback_us*1000)op.focusPrevious=prev;
        const app=a.application_identity?.name??a.app_name;
        if(a.thread_id>0&&a.thread_id===b.thread_id&&app&&app===(b.application_identity?.name??b.app_name)){
          // A gap may carry the illustration, never measured controls or window state.
          if(op.devicePrevious)op.previous=prev;
          else op.scriptPrevious=prev;
        }
      }
    }
    runs.sort((a,b)=>a.side!==b.side?(a.side==='target'?-1:1):compare(label(a),label(b)));
    return {runs,owners};
  }

  // Opening a specific drawing chart must not change the default producer
  // used by case playback. Keep its frames, marks and controls on one clock.
  function drawingOperation(op,series,tid){
    const sameThread=row=>tid==null||String(row?.thread_id)===String(tid);
    const raw=sameThread(op.raw)?op.raw:op.raws.find(sameThread);
    const cards=op.cards.filter(ref=>ref.series?ref.series===series:sameThread(ref.clock));
    if(series===op.series&&raw===op.raw&&cards.length===op.cards.length&&
       (!op.track||sameThread(op.track)))return op;
    const view={run:op.run,source:op.source,ordinal:op.ordinal,name:op.name,app:op.app,
      series,raw,raws:raw?[raw]:[],cards:cards.map(ref=>({...ref,otherThread:false}))};
    if(op.track&&sameThread(op.track))view.track=op.track;
    if(raw&&raw===op.raw){
      view.devicePrevious=op.devicePrevious;
      view.focusPrevious=op.focusPrevious;
      view.referencePrevious=op.referencePrevious;
      view.pagePrevious=op.pagePrevious;
      view.discontinuous=op.discontinuous;
      view.previous=op.previous;
      view.scriptPrevious=op.scriptPrevious;
      view.miniHost=op.miniHost;
      view.ambiguousHost=op.ambiguousHost;
    }
    return view;
  }
  function frameOperation({op,ref}){
    if(!ref.series?.baseline&&!(ref.otherThread&&op.raws.some(r=>
        String(r.thread_id)===String(ref.clock.thread_id)&&r.start_ns===op.raw.start_ns&&r.end_ns===op.raw.end_ns)))return op;
    return drawingOperation(op,ref.series,ref.clock.thread_id??
      (op.run.side==='baseline'?ref.series.baseline_tid:undefined));
  }
  // A saved alignment or series takes precedence over operation-only playback.
  function counterpart(runs,op){
    if(!op)return;
    const candidates=runs.filter(r=>r.side!==op.run.side).flatMap(r=>r.operations).flatMap(o=>o.candidates||[o]).filter(o=>
      o.name===op.name&&(o.ordinal==null||op.ordinal==null||String(o.ordinal)===String(op.ordinal)));
    const series=op.series;
    if(series?.baseline&&op.run.side==='target'){
      const peers=candidates.filter(o=>series.baseline_source&&o.source===series.baseline_source);
      if(peers.length===1)return drawingOperation(peers[0],series,series.baseline_tid);
      // No unambiguous recording for gestures. Use only the saved chart.
      return {run:{side:'baseline'},name:op.name,ordinal:op.ordinal,app:op.app,
        source:series.baseline_source,series,cards:[]};
    }
    if(series&&op.run.side==='baseline'){
      const owners=candidates.filter(o=>o.cards?.some(c=>c.series===series));
      if(owners.length===1)return frameOperation({op:owners[0],ref:owners[0].cards.find(c=>c.series===series)});
    }
    const peers=candidates.filter(o=>op.lane&&op.lane===o.lane||series&&series===o.series);
    if(peers.length===1&&timeline(peers[0]).end)return peers[0];

    // Two recordings of the same business step can have unrelated producers.
    // Keep their own clocks and layouts. A display ID or list position is not evidence.
    const independent=o=>o.raw?.platform&&o.raw.execution_id!=null&&o.raw.execution_id!==''&&
      o.raw.operation_index!=null&&o.raw.operation_index!==''&&o.name&&
      !o.series?.baseline&&!(o.lane?.target&&o.lane?.baseline);
    if(peers.length||!independent(op))return;
    const others=candidates.filter(o=>independent(o)&&o.raw.platform===op.raw.platform&&
      String(o.raw.execution_id)===String(op.raw.execution_id)&&
      String(o.raw.operation_index)===String(op.raw.operation_index));
    if(others.length===1&&timeline(others[0]).end)return {...others[0],stepOnly:true};
  }
  const slowEnd=m=>m.at+Math.min(180000,Math.max(m.duration||0,90000));
  const slowRange=m=>[Math.min(m.at,m.displayFrom??m.at),Math.max(slowEnd(m),m.displayTo??m.at)];
  function timeline(op){
    if(op.timeline)return op.timeline;
    // A direct jump uses the same checkpoints as continuous playback.
    // Cache only presentation facts for preceding operations, not frame lanes.
    if(op.raw&&!op.visual){
      const pending=[];
      for(let cursor=op;cursor&&!cursor.visual;cursor=cursor.devicePrevious||cursor.focusPrevious||cursor.referencePrevious||cursor.scriptPrevious||cursor.pagePrevious)pending.push(cursor);
      while(pending.length){
        const current=pending.pop();
        const prior=current.devicePrevious?.visual.checkpoint;
        const profile=current.ambiguousHost?undefined:artwork.forOperation(current.raw,current.app);
        const text=current.sharedForeground?'':operationText(current.name||current.raw.atom_scene_operation);
        const target=text.match(/^(?:(?:冷|温|热)?启动|打开)\s*(.*)$/)?.[1];
        const launchLabel=target!=null&&!current.ambiguousHost&&
          (!current.raw.application_identity||current.raw.application_identity.name)&&
          (!target||/^(应用|app)$/i.test(target)||profile&&artwork.lookup(target)===profile||
           target===(current.raw.application_identity?.name||current.raw.app_name))&&
          !current.raw.events.some(e=>e[1]==='launch_from_icon');
        const raw=current.raw;
        // Only equivalent operation clocks can share a device. A second
        // recording or a shifted cut remains an independent candidate.
        if(current.raws?.length>1)current.peers=current.raws.filter(r=>r!==raw&&r.source_id===raw.source_id&&
          r.platform===raw.platform&&r.side===raw.side&&r.execution_id===raw.execution_id&&
          r.start_ns===raw.start_ns&&r.end_ns===raw.end_ns&&r.thread_id!==raw.thread_id&&replayPackage(r));
        const priorPage=current.pagePrevious?.visual.checkpoint.page;
        current.visual=presentation(raw,current.previous?prior:prior?.device,profile,text,current,priorPage);
        if(!current.visual.systemLaunch){
          current.visual.profile=profile;
          const v=current.visual;
          const namedLaunch=launchLabel&&(v.inferred||v.systemOnly);
          if(launchLabel&&v.launch==null&&!v.systemOnly&&!v.tasks.length&&
             !v.actions.some(a=>/FROM_RECENTS?/.test(a.scene))){
            if(namedLaunch)v.launchHint=true;
            else if(!v.focus.some(([at])=>at>=0)&&!v.foreground.some(([at,f])=>f&&!f.reference&&(at>=0||f.package))){
              // The first drawing interval can time a placeholder, never a launch anchor.
              const side=current.run.side;
              const first=current.track?.stages?.[0]??current.series?.intervals?.find(i=>i[side]?.length)?.[side][0]??raw.stages?.[0];
              const frames=current.series?.[side]||raw.frames;
              v.desktopUntil=first?.[0]??(frames?parseInt(frames,10):undefined);
            }
            if((v.launchHint||v.desktopUntil!=null)&&v.focus[0]?.[0]===-Infinity){
              v.focus.shift();
              v.checkpoint.device.desktop=v.focus.at(-1)?.[1];
            }
          }
          if(current.miniHost||(!current.raws&&profile?.miniHost&&miniHost(current.raw)))
            miniProgram(current,text,!namedLaunch&&current.devicePrevious?.visual.profile?.miniHost===profile.miniHost?prior?.mini:undefined);
          if(profile&&!current.visual.mini)
            appPages(current,text,namedLaunch||v.launch!=null?undefined:(current.previous||current.scriptPrevious)?.visual.checkpoint.script);
          if(text&&profile)motionHints(current,text);
        }
      }
    }
    const side=op.run.side,series=op.series,track=op.track;
    const raw=op.raw,visual=op.visual;
    const frames=(series?.[side]||raw?.frames||'').split(';').filter(Boolean).map(point=>point.split(',').map(Number));
    const stages=track?.stages?.length?track.stages:series?.intervals?.length?
      series.intervals.flatMap(interval=>interval[side]||[]):raw?.stages||[];
    const events=[...(series?.events?.[side]||track?.events||[]),...(visual?.points||[])].sort((a,b)=>a[0]-b[0]);
    const life=events.filter(e=>e[6]!=='context'&&pageKinds.has(e[1])&&
      (raw?.platform!=='guest'||e[4]==='guest'));
    // Component teardown during an in-app handoff does not close the
    // whole window. A desktop transition or a new launch breaks the handoff.
    const handoffs=new Set();
    for(let i=0;visual&&i+1<life.length;i++){
      const stop=life[i],next=life[i+1];
      if(!['ability_stop','performStop','stop'].includes(stop[1])||stop[4]!==next[4]||
         !['ability_resume','performResume','activityResume','resume','page_show'].includes(next[1]))continue;
      if(!visual.focus.some(([at,desktop])=>desktop&&at>=stop[0]&&at<=next[0])&&
         !visual.actions.some(a=>a.at>=stop[0]&&a.at<=next[0]&&
           (a.view==='home'||['CLOSE_APP','OPEN_APP','LAUNCHER_APP_LAUNCH_FROM_ICON'].includes(a.scene))))handoffs.add(stop);
    }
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
      if(ref.otherThread)continue;
      const callback=ref.clock.callback_us??ref.card.target?.frame_timing?.callback_start_ns/1000;
      const at=ref.position??Math.floor(callback-origin);
      if(!(at>=0&&at<end))continue;
      ref.at=at;
      const hit=marks.get(at)||{at,duration:Math.round((ref.card.target?.frame_duration_ms||0)*1000)};
      hit.card=ref.card;
      if(ref.clock.display_gap_us&&origin!=null)hit.gap=ref.clock.display_gap_us;
      marks.set(at,hit);
    }
    const completions=frames.map(([at,d])=>[at+d,at]).sort((a,b)=>a[0]-b[0]);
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
    const prelude=op.devicePrevious?0:Math.min(raw?.prelude_start_us??0,0);
    const start=visual?.launchHint&&visual.start<=prelude?visual.start-240000:prelude;
    op.timeline={completions,holds,start,end,events,frames,stages,life,handoffs,visual,marks:[...marks.values()].sort((a,b)=>a.at-b.at)};
    if(raw){op.timeline.raw=raw;op.timeline.package=replayPackage(raw);}
    // The label belongs to this track only. Legacy reports can name a
    // drawing series, but cannot establish a foreground or a package.
    if(!visual?.systemOnly){
      const pkg=op.timeline.package;
      const input=pkg&&visual.inputs.find(e=>e[4]===raw.platform&&e[1]!=='input_dispatch');
      const reported=raw?raw.app_name:op.cards.find(ref=>!ref.otherThread)?.card.app_name;
      const id=pkg||(!raw?.application_identity&&reported);
      if(id&&(frames.length||input))op.timeline.replayApp={name:artwork.lookup(id)?.name||id,id,input};
    }
    if(op.peers?.length){
      const tracks=new Map(),needed=new Set(visual.foreground.map(([,f])=>f?.package).filter(Boolean));
      for(const peer of op.peers){
        const app=replayPackage(peer);
        if(app===op.timeline.package||!needed.has(app))continue;
        if(tracks.has(app)){tracks.set(app,null);continue;}
        const peerCards=op.cards.filter(c=>c.clock.thread_id===peer.thread_id)
          .map(c=>({...c,otherThread:false}));
        const alt={raw:peer,run:op.run,ordinal:op.ordinal,app:peer.app_name,cards:peerCards,
          series:peerCards.find(c=>c.series)?.series,sharedForeground:visual.foreground};
        // Do not project the primary producer's script onto a different app.
        // Each peer retains its own page, frame completions and media.
        tracks.set(app,timeline(alt));
      }
      if(tracks.size)op.timeline.peers=tracks;
    }
    if(visual&&!op.sharedForeground){
      op.timeline.changes=applicationChanges(op,op.timeline);
      // The observed route is independent of whether both producers have
      // artwork or frames. Only the final pre-roll state can seed the step.
      const route=[];
      for(const [at,front] of visual.foreground){
        if(at<0)route.length=0;
        const focused=front?.guest||front;
        if(!focused?.package||front.reference||at>=end||route.at(-1)?.package===focused.package)continue;
        route.push({at:Math.max(0,at),package:focused.package,line:focused.line,
          name:artwork.lookup(focused.package)?.name||focused.package});
      }
      if(route.length>1)op.timeline.appRoute=route;
    }
    // Event coverage, never a similarity score or a display-frame estimate.
    const v=visual,geo=v?.geometry;
    const pageSignalsHere=v?.clues.filter(([at])=>at>=0)||[];
    const confirmed=pageSignalsHere.some(([,e])=>e.confirmed);
    const gestures=raw?.gestures?.filter(g=>g[2].at(-1)?.[0]>=0)||[];
    const linked=new Set();
    for(const c of v?.contacts||[]){
      if(c.b<0||c.state!=='complete')continue;
      if(c.type&&c.type!=='unbound'||v.inputs.some(e=>e[4]===c.layer&&e[0]>=c.a&&e[0]<=c.b+120000)||
         v.actions.some(a=>a.layer===c.layer&&a.at>=c.a&&a.at<=c.b+120000))linked.add(c);
    }
    const frameEvents=raw?.events.filter(([at,k,l,,scope])=>at>=0&&at<end&&scope==='owner'&&l===raw.platform&&
      (pageSignals.has(k)||['node_update','active_range','scroll_by','scroll','scale','translate','bounds','render_task'].includes(k)))||[];
    const completed=completions.filter(([t])=>t<=end).at(-1)?.[0];
    const geometryMapped=geo?.mapped||0,geometryTotal=geo?.total||0;
    const contextNodes=geo?.updates.filter(([,s])=>!s.owner).length||0;
    const framesCovered=frameEvents.filter(([at])=>at<=completed).length;
    const percent=(n,d)=>d?Math.round(n/d*100):null;
    const ratio=(n,d)=>d?n+'/'+d+' ('+percent(n,d)+'%)':'—';
    const appResolved=!!op.timeline.package;
    const pageLevel=confirmed?'已确认':pageSignalsHere.length?'有线索':'无';
    const hints=v?.gestureHints.length||0;
    op.timeline.fidelity={appResolved,system:!!v?.systemOnly,pageEvidence:pageSignalsHere.length,pageLevel,
      geometryMapped,geometryTotal,contextNodes,geometryPercent:percent(geometryMapped,geometryTotal),
      gestureLinked:linked.size,gestureTotal:gestures.length,gestureHints:hints,gesturePercent:percent(linked.size,gestures.length),
      frames:frames.length,framesCovered,frameEvents:frameEvents.length,framePercent:percent(framesCovered,frameEvents.length),
      label:['应用 '+(v?.systemOnly?'系统场景':appResolved?'已识别':'未识别'),'页面 '+pageLevel,
        '节点状态 '+ratio(geometryMapped,geometryTotal)+(contextNodes?' · 上下文 '+contextNodes:''),'手势关联 '+ratio(linked.size,gestures.length)+(hints?' · 示意 '+hints:''),
        '帧 '+frames.length+' · 事件覆盖 '+ratio(framesCovered,frameEvents.length)].join('　')};
    return op.timeline;
  }

  // Presentation only. A change of producer never establishes focus. Across
  // recordings reuse only the last illustration, never input or timestamps.
  function applicationChanges(op,track){
    const v=track.visual,changes=[];
    const previous=op.devicePrevious||op.focusPrevious||op.referencePrevious;
    if(!previous&&!track.peers?.size)return changes;
    const prior=previous?.visual?.checkpoint.device.foreground;
    const hints=operationText(op.name).match(/返回|退回|切回|切换|跳转|唤起|拉起/g)||[];
    let from=prior?.package,priorOp=previous,loss,begin=track.start;
    if(!from&&previous&&hints.length)from=replayPackage(previous.raw);
    const lane=pkg=>pkg===track.package?track:track.peers?.get(pkg);
    function add(at,to){
      const origin=priorOp?undefined:lane(from);
      const next=lane(to);
      if(!from||!to||from===to||!next||(!priorOp&&!origin)||at<track.start||at>=track.end)return;
      // Desktop launches and the recent-task deck already have their own animation.
      if((v.launchHint||v.launch!=null)&&at<=v.opened||v.tasks.some(q=>q.begin<=at&&at<=q.end))return;
      const old=origin?.visual;
      const near=a=>a.at>=begin&&a.at<=at&&a.until>=at&&
        /^(PREDICTIVE_BACK_CROSS_TASK|BACK_PANEL_ARROW|LAUNCHER_QUICK_SWITCH|LAUNCHER_APP_LAUNCH_FROM_RECENTS?)$/.test(a.scene);
      const scene=old?.actions.findLast(near)||next.visual.actions.findLast(near);
      const hint=hints[changes.length];
      const width=old?.bounds?.width;
      const drag=width&&scene?.view!=='cards'&&old.contacts.findLast(c=>{
        if(c.scope!=='owner'||c.layer!==old.platform||c.state!=='complete'||c.coords.length<2||
           c.a<begin||c.b>at||at-c.b>240000)return false;
        const [,x,y]=c.coords[0],[,endX,endY]=c.coords.at(-1);
        const dx=endX-x;
        return Math.abs(dx)>Math.max(.12*width,1.5*Math.abs(endY-y))&&
          (dx>0?x<.08*width:x>.92*width);
      });
      const kind=scene?(scene.view==='back'?'back':'switch'):
        drag?'edge':/返回|退回/.test(hint)?'back':/切换|切回/.test(hint)?'switch':hint?'jump':'fade';
      const direction=drag?Math.sign(drag.coords.at(-1)[1]-drag.coords[0][1]):1;
      const start=priorOp?track.start:Math.max(begin,drag?.a??loss??at);
      const last=changes.at(-1)?.[1];
      if(last)last.end=Math.min(last.end,start);
      changes.push([start,{at,from,priorOp,kind,direction,drag,width,
        sample:(loss??at)-1,end:Math.min(track.end,at+Math.min(460000,scene?.duration||320000)),
        label:scene?.label||({back:'返回',switch:'切换任务',edge:'侧滑切换',jump:'应用跳转',fade:'应用切换'})[kind],
        basis:scene?'系统动效':drag?'触点':hint?'操作名':'画面'}]);
    }
    for(const [at,front] of v.foreground){
      if(!front){loss??=at;continue;}
      const pkg=front.package;
      if(at>=track.start&&pkg&&!front.reference)add(at,pkg);
      if(pkg!==from||at>=track.start){priorOp=undefined;begin=Math.max(track.start,at);}
      from=pkg;loss=undefined;
    }
    if(previous&&!v.foreground.length){
      // Only the artwork changed. Without a focus receipt this is a neutral
      // page transition and must not supply input or alter the front label.
      from=prior?.package||replayPackage(previous.raw);
      add(0,track.package);
    }
    return changes;
  }

  function measuredWindow(state){
    if(!state.primary)return false;
    const [,x,y,w,h]=state.primary.rect;
    const {width,height}=state.displayTrack.visual.display;
    return x!==0||y!==0||w!==width||h!==height||state.primary.opacity!==1;
  }
  // Rendering and acceptance inspect the same outgoing page, including the
  // true absence of a usable previous producer. Never promote it to focus.
  function departure(track,c){
    if(c.departure!==undefined)return c.departure;
    const old=c.priorOp?timeline(c.priorOp):track;
    const stamp=c.priorOp?old.end-1:c.sample;
    const prev=phoneStateAt(old,stamp),shown=prev.displayTrack;
    return c.departure=shown.package!==c.from||prev.unbound||!prev.page||prev.recent||
      measuredWindow(prev)||prev.splash?null:{stamp,prev,shown};
  }
  function applicationMotion(track,t,phone){
    const list=track.changes;
    const c=list?.[lastAt(list,t)-1]?.[1];
    if(!c||t>=c.end||phone&&(phone.recent||phone.desktop||measuredWindow(phone)||phone.measured))return;
    const p=t<c.at?0:(t-c.at)/(c.end-c.at);
    const ease=p*p*(3-2*p);
    const {drag,width,direction}=c;
    const pull=drag?Math.min(.45,Math.abs(fingerPosition(drag,t)[0]-drag.coords[0][1])/width):0;
    const progress=pull+(1-pull)*ease;
    const live=phone&&drag&&t<=c.sample&&phone.displayTrack.package===c.from;
    const outgoing=phone&&!live?departure(track,c):undefined;
    if(outgoing===null)return;
    return {change:c,progress,ease,direction,live,outgoing};
  }

  const pointTitles={
    class_descriptor:'类描述符（未确认调用）',component_type:'组件类型记录',preload_call:'预加载调用',
    fragment_onCreate:'Fragment 创建',fragment_onCreateView:'Fragment 创建视图',
    fragment_onStart:'Fragment 启动',fragment_onResume:'Fragment 恢复',fragment_onPause:'Fragment 暂停',
    fragment_onStop:'Fragment 停止',fragment_onDestroyView:'Fragment 销毁视图',fragment_onDestroy:'Fragment 销毁',
    fragment_hidden_changed:'Fragment 隐藏状态变化',fragment_visible_hint:'Fragment 可见性提示',
    fragment_request:'Fragment 事务请求',selection_request:'请求选中',page_selected:'分页选中回调',
    tab_selected:'标签选中回调',destination_changed:'导航目的地变化',destination_shown:'目的地显示',
    destination_hidden:'目的地隐藏',content_request:'内容加载请求',unnamed_route:'未具名路由',
    unnamed_load:'未具名加载请求',window_visibility:'窗口可见性通知',
    onWindowStageCreate:'窗口阶段创建',onWindowStageWillDestroy:'窗口阶段即将销毁',
    onWindowStageDestroy:'窗口阶段销毁',click_gesture:'点击手势识别',pan_gesture:'拖动手势识别',input_receive:'输入接收',
    router_main:'主页面',router_page:'页面路由',nav_destination:'导航目标',route_load:'请求加载',
    navigation_main:'导航入口',navigation:'导航变化',activity_restart:'重新启动页面',
    text_click:'文本节点点击回调',touch_listener:'控件收到触摸',
    modal_visible:'模态页进入完成',modal_removed:'模态页退出完成',
    field_focus:'输入框获得焦点',custom_keyboard_close:'关闭自定义键盘',
    activity_destroy:'销毁页面',activity_intent:'收到新请求',
    activity_create:'创建页面',view_type:'布局类型',
    system_interaction:'系统交互',
    surface_focus:'窗口焦点',input_focus:'输入窗口焦点',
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
  // Only exact interaction identifiers can select a system illustration.
  // A node update, generic animation end or arbitrary CUJ tag is never an action.
  const interactionNames=new Map(Object.entries({
    ACE_CLICK:['框架识别点击'],ACE_LONG_PRESS:['框架识别长按'],ACE_PAN:['框架识别拖动'],
    ACE_SWIPE:['框架识别滑动'],ACE_PINCH:['框架识别捏合'],ACE_ROTATE:['框架识别旋转'],
    ACE_FLING:['惯性滚动'],ACE_SPRING:['列表回弹'],
    IME_REQUEST_SHOW:['请求显示输入法'],IME_REQUEST_HIDE:['请求隐藏输入法'],
    IME_ANIMATION:['输入法动画 · 方向未确认'],
    WMS_FLOATING:['收到悬浮窗模式','window'],WMS_PIP:['收到画中画模式','pip'],
    WMS_SPLIT:['收到分屏模式','split'],WMS_FULLSCREEN:['收到全屏模式'],
    WMS_OTHER_MODE:['窗口模式变更'],WMS_DRAG_BOUNDS:['窗口移动或缩放','window'],
    WMS_KEYBOARD_BOUNDS:['浮动键盘布局','keys'],
    SCBNegativeScreen:['负一屏焦点','feed'],
    SCBGlobalSearch:['全局搜索焦点','drawer'],
    SCBDesktop:['桌面焦点'],
    SCBControlCenter:['控制中心焦点','quick'],
    SCBNotificationPanel:['通知面板焦点','shade'],
    status_bar_control_center:['控制中心焦点','quick'],
    status_bar_notification_panel:['通知面板焦点','shade'],
    'NOTIFICATION_SHADE_EXPAND_COLLAPSE':['通知栏展开或收起','shade'],
    'NOTIFICATION_SHADE_SCROLL_FLING':['通知列表滚动','shade'],
    'NOTIFICATION_SHADE_ROW_EXPAND':['通知行展开','shade'],
    'NOTIFICATION_SHADE_ROW_SWIPE':['通知侧滑','shade'],
    'NOTIFICATION_SHADE_QS_EXPAND_COLLAPSE':['快捷设置展开或收起','quick'],
    'NOTIFICATION_SHADE_QS_SCROLL_SWIPE':['快捷设置滑动','quick'],
    'LAUNCHER_APP_LAUNCH_FROM_RECENTS':['从最近任务启动','cards'],
    'LAUNCHER_APP_LAUNCH_FROM_ICON':['图标启动动效','icon'],
    'LAUNCHER_APP_CLOSE_TO_HOME':['返回桌面动效','home'],
    'LAUNCHER_APP_CLOSE_TO_PIP':['收入画中画','pip'],
    'LAUNCHER_QUICK_SWITCH':['快速切换任务','cards'],
    'NOTIFICATION_HEADS_UP_APPEAR':['横幅出现','shade'],
    'NOTIFICATION_HEADS_UP_DISAPPEAR':['横幅消失','shade'],
    'NOTIFICATION_ADD':['新增通知','shade'],
    'NOTIFICATION_REMOVE':['移除通知','shade'],
    'NOTIFICATION_APP_START':['从通知启动','shade'],
    'LOCKSCREEN_PASSWORD_APPEAR':['锁屏验证界面出现','lock'],
    'LOCKSCREEN_PATTERN_APPEAR':['锁屏验证界面出现','lock'],
    'LOCKSCREEN_PIN_APPEAR':['锁屏验证界面出现','lock'],
    'LOCKSCREEN_PASSWORD_DISAPPEAR':['锁屏验证界面消失','lock'],
    'LOCKSCREEN_PATTERN_DISAPPEAR':['锁屏验证界面消失','lock'],
    'LOCKSCREEN_PIN_DISAPPEAR':['锁屏验证界面消失','lock'],
    'LOCKSCREEN_TRANSITION_FROM_AOD':['退出常亮显示','lock'],
    'LOCKSCREEN_TRANSITION_TO_AOD':['进入常亮显示','lock'],
    'LAUNCHER_OPEN_ALL_APPS':['打开应用抽屉','drawer'],
    'LAUNCHER_ALL_APPS_SCROLL':['应用抽屉滚动','drawer'],
    'LAUNCHER_APP_LAUNCH_FROM_WIDGET':['小组件启动动效','widget'],
    'SETTINGS_PAGE_SCROLL':['设置页滚动'],
    'LOCKSCREEN_UNLOCK_ANIMATION':['解锁动效','lock'],
    'SHADE_APP_LAUNCH_FROM_HISTORY_BUTTON':['从通知历史启动','shade'],
    'SHADE_APP_LAUNCH_FROM_MEDIA_PLAYER':['从媒体面板启动','shade'],
    'SHADE_APP_LAUNCH_FROM_QS_TILE':['从快捷开关启动','quick'],
    'SHADE_APP_LAUNCH_FROM_SETTINGS_BUTTON':['从设置入口启动','shade'],
    'STATUS_BAR_APP_LAUNCH_FROM_CALL_CHIP':['从通话入口启动','popup'],
    'PIP_TRANSITION':['画中画转场','pip'],
    'WALLPAPER_TRANSITION':['壁纸转场','home'],
    'USER_SWITCH':['用户切换','popup'],
    'SPLASHSCREEN_AVD':['启动画面'],
    'SPLASHSCREEN_EXIT_ANIM':['启动画面退出'],
    'SCREEN_OFF':['息屏','lock'],
    'SCREEN_OFF_SHOW_AOD':['息屏常亮','lock'],
    'ONE_HANDED_ENTER_TRANSITION':['单手模式进入','device'],
    'ONE_HANDED_EXIT_TRANSITION':['单手模式退出','device'],
    'UNFOLD_ANIM':['展开设备','device'],
    'SUW_LOADING_TO_SHOW_INFO_WITH_ACTIONS':['引导页加载'],
    'SUW_SHOW_FUNCTION_SCREEN_WITH_ACTIONS':['引导页切换'],
    'SUW_LOADING_TO_NEXT_FLOW':['引导页跳转'],
    'SUW_LOADING_SCREEN_FOR_STATUS':['引导页提示'],
    'SPLIT_SCREEN_ENTER':['进入分屏','split'],
    'SPLIT_SCREEN_EXIT':['退出分屏','split'],
    'LOCKSCREEN_LAUNCH_CAMERA':['锁屏相机','lock'],
    'SPLIT_SCREEN_RESIZE':['分屏调整','split'],
    'SETTINGS_SLIDER':['设置滑块','setting'],
    'TAKE_SCREENSHOT':['截图动效','capture'],
    'VOLUME_CONTROL':['音量调节','slider'],
    'BIOMETRIC_PROMPT_TRANSITION':['生物认证弹窗','popup'],
    'SETTINGS_TOGGLE':['设置开关','toggle'],
    'SHADE_DIALOG_OPEN':['系统面板弹窗','popup'],
    'USER_DIALOG_OPEN':['用户弹窗','popup'],
    'TASKBAR_EXPAND':['任务栏展开'],
    'TASKBAR_COLLAPSE':['任务栏收起'],
    'SHADE_CLEAR_ALL':['清空通知','shade'],
    'LAUNCHER_UNLOCK_ENTRANCE_ANIMATION':['解锁进入桌面','home'],
    'LOCKSCREEN_OCCLUSION':['锁屏遮挡','lock'],
    'RECENTS_SCROLLING':['最近任务滚动','cards'],
    'LAUNCHER_APP_SWIPE_TO_RECENTS':['滑向最近任务','cards'],
    'LAUNCHER_CLOSE_ALL_APPS_SWIPE':['滑动关闭抽屉','drawer'],
    'LAUNCHER_CLOSE_ALL_APPS_TO_HOME':['抽屉返回桌面','home'],
    'LOCKSCREEN_CLOCK_MOVE_ANIMATION':['锁屏时钟移动','lock'],
    'LAUNCHER_OPEN_SEARCH_RESULT':['启动搜索结果','drawer'],
    'LAUNCHER_APP_CLOSE_TO_HOME_FALLBACK':['返回桌面动效','home'],
    'IME_INSETS_SHOW_ANIMATION':['键盘弹出','keys'],
    'IME_INSETS_HIDE_ANIMATION':['键盘收起','keys'],
    'SPLIT_SCREEN_DOUBLE_TAP_DIVIDER':['双击分隔线','split'],
    'LAUNCHER_UNFOLD_ANIM':['桌面展开动效','home'],
    'PREDICTIVE_BACK_CROSS_ACTIVITY':['跨页面返回预览','back'],
    'PREDICTIVE_BACK_CROSS_TASK':['跨任务返回预览','back'],
    'PREDICTIVE_BACK_HOME':['返回桌面预览','back'],
    'BACK_PANEL_ARROW':['返回箭头','back'],
    'LAUNCHER_CLOSE_ALL_APPS_BACK':['返回关闭抽屉','drawer'],
    'LAUNCHER_SEARCH_QSB_WEB_SEARCH':['桌面搜索','drawer'],
    'LAUNCHER_LAUNCH_APP_PAIR_FROM_WORKSPACE':['桌面启动应用对','split'],
    'LAUNCHER_LAUNCH_APP_PAIR_FROM_TASKBAR':['任务栏启动应用对','split'],
    'LAUNCHER_SAVE_APP_PAIR':['保存应用对','split'],
    'LAUNCHER_ALL_APPS_SEARCH_BACK':['退出抽屉搜索','drawer'],
    'LAUNCHER_TASKBAR_ALL_APPS_CLOSE_BACK':['关闭任务栏抽屉','drawer'],
    'LAUNCHER_TASKBAR_ALL_APPS_SEARCH_BACK':['退出任务栏搜索','drawer'],
    'LAUNCHER_WIDGET_PICKER_CLOSE_BACK':['退出组件选择','widget'],
    'LAUNCHER_WIDGET_PICKER_SEARCH_BACK':['退出组件搜索','widget'],
    'LAUNCHER_WIDGET_BOTTOM_SHEET_CLOSE_BACK':['收起组件面板','widget'],
    'LAUNCHER_WIDGET_EDU_SHEET_CLOSE_BACK':['收起组件引导','widget'],
    'LAUNCHER_PRIVATE_SPACE_LOCK':['隐私空间上锁','lock'],
    'LAUNCHER_PRIVATE_SPACE_UNLOCK':['隐私空间解锁','lock'],
    'DESKTOP_MODE_MAXIMIZE_WINDOW':['窗口最大化','window'],
    'FOLD_ANIM':['折叠设备','device'],
    'DESKTOP_MODE_RESIZE_WINDOW':['窗口调整','window'],
    'DESKTOP_MODE_ENTER_APP_HANDLE_DRAG_HOLD':['拖住窗口手柄','window'],
    'DESKTOP_MODE_ENTER_MODE_APP_HANDLE_MENU':['窗口手柄菜单','window'],
    'DESKTOP_MODE_EXIT_MODE':['退出窗口模式','window'],
    'DESKTOP_MODE_MINIMIZE_WINDOW':['窗口最小化','window'],
    'DESKTOP_MODE_DRAG_WINDOW':['拖动窗口','window'],
    'STATUS_BAR_LAUNCH_DIALOG_FROM_CHIP':['状态栏弹窗','popup'],
    'LAUNCHER_KEYBOARD_QUICK_SWITCH_OPEN':['打开任务切换','cards'],
    'LAUNCHER_KEYBOARD_QUICK_SWITCH_CLOSE':['关闭任务切换','cards'],
    'LAUNCHER_KEYBOARD_QUICK_SWITCH_APP_LAUNCH':['键盘切换应用','cards'],
    'DESKTOP_MODE_ENTER_APP_HANDLE_DRAG_RELEASE':['松开窗口手柄','window'],
    'DESKTOP_MODE_EXIT_MODE_ON_LAST_WINDOW_CLOSE':['关闭最后窗口','window'],
    'DESKTOP_MODE_SNAP_RESIZE':['窗口贴边','window'],
    'DESKTOP_MODE_UNMAXIMIZE_WINDOW':['窗口还原','window'],
    'GESTURE_TO_RECENTS':['滑向最近任务','cards'],
    'GESTURE_TO_HOME':['回桌面动效','home'],
    'ENTER_RECENT':['进入最近任务','cards'],
    'EXIT_RECENT':['退出最近任务'],
    'EXIT_RECENT_2_HOME_ANI':['从最近任务回桌面','home'],
    'CLOSE_DESKTOP_FOLDER':['关闭桌面文件夹','folder'],
    'CLOSE_FOLDER_ANI':['文件夹收起','folder'],
    'OPEN_APP':['打开应用'],
    'CLOSE_APP':['关闭应用界面'],
    '[Recent]startRecentFollowing':['多任务跟手'],
    '[Recent]IntoRecent':['进入多任务动效'],
    'CLEAR_1_RECENT_ANI':['移除单张任务动效','cards'],
    'RECENT_REALIGN_ANI':['任务卡片补位','cards'],
    'LAUNCHER_APP_SWIPE_TO_HOME':['上滑回桌面','home'],
    'LAUNCHER_APP_BACK_TO_HOME':['返回桌面','home'],
    'LAUNCHER_APP_LAUNCH_FROM_RECENT':['从最近任务启动','cards'],
    // In-page motion has no independent system surface.
    'APP_SWIPER_SCROLL':['页面滑动'],
    'APP_SWIPER_FLING':['翻页惯性'],
    'APP_LIST_FLING':['列表惯性滑动'],
    'APP_TAB_SWITCH':['标签切换'],
    'LAUNCHER_OVER_SCROLL':['桌面越界滑动','bounce'],
    'LAUNCHER_SPRINGBACK_SCROLL':['桌面回弹','bounce'],
    'L:TracestartAppCenter':['应用中心入口','drawer'],
    'L:TracestartRecents':['最近任务入口','cards'],
    'L:TracestartSettings':['设置入口'],
    'L:TraceopenFolder':['打开文件夹','folder'],
    'L:TraceopenFolderDialog':['文件夹对话框','folder'],
    'L:TraceclearAllMissions':['清空任务请求','cards'],
    'L:TracestartAppAnimation':['打开应用动效'],
    'L:TracecloseAppAnimation':['关闭应用动效'],
    'Systemui:TracestartDropdownPanel':['下拉系统面板','panel'],
    'Systemui:TraceclickCapsuleEvent':['点击胶囊','popup'],
    'Systemui:TraceclickNotificationEvent':['点击通知','shade'],
    'Systemui:TracestartVolumePanel':['音量面板','slider'],
  }));
  function interactionTimeline(signals,modes){
    const actions=[];
    const tracks=new Map(),ime=new Map();
    for(const [at,kind,,,layer,params,scope,line] of signals){
      if(kind!=='system_interaction'&&kind!=='animation_start'&&kind!=='surface_focus')continue;
      const {scene,duration_us}=params;
      if(kind!=='system_interaction'&&/^(ACE_|IME_REQUEST_|IME_ANIMATION$|WMS_)/.test(scene))continue;
      if(kind==='animation_start'&&(/^(SCB|status_bar_|Systemui:|L:Trace)/.test(scene)||
         ['ENTER_RECENT','EXIT_RECENT','OPEN_APP','CLOSE_APP','CLOSE_DESKTOP_FOLDER'].includes(scene)))continue;
      const entry=interactionNames.get(scene);
      if(!entry)continue;
      let [label,view]=entry;
      const windowKey=layer+'/'+params.window_id;
      if(scene.startsWith('WMS_')&&!params.rect){
        if(scope!=='owner')continue;
        if(view&&params.window_id!=null)modes.set(windowKey,scene);
        else modes.delete(windowKey);
        tracks.delete(windowKey);
      }
      if(scene==='WMS_DRAG_BOUNDS'||scene==='WMS_KEYBOARD_BOUNDS'){
        const keyboard=scene==='WMS_KEYBOARD_BOUNDS';
        // A system session is not an RS node. Only bind drag updates to an
        // earlier mode from the same layer and persistent id of the owner.
        if(!keyboard&&modes.get(windowKey)!=='WMS_FLOATING')continue;
        if(!keyboard)label='悬浮窗移动或缩放';
        const key=keyboard?'ime/'+windowKey:windowKey;
        const prev=tracks.get(key);
        const sample=[at,...params.rect,1000,line];
        if(prev&&at-prev.rects[2].at(-1)[0]<=150000){
          prev.rects[2].push(sample);
          prev.until=at+150000;
          continue;
        }
        const action={at,layer,scene,label,view,line,scope,kind,windowKey:keyboard?null:windowKey,until:at+150000,
          rects:[view,params.window_id,[sample]]};
        actions.push(action);
        tracks.set(key,action);
        continue;
      }
      if(scene==='IME_INSETS_SHOW_ANIMATION'||scene==='IME_INSETS_HIDE_ANIMATION'){
        const shown=ime.get(layer);
        if(shown)shown.until=at;
        ime.delete(layer);
      }
      // A close callback can occur without the corresponding panel ever
      // appearing in the capture. Keep its label, never open a new overlay.
      const closing=view&&/HIDE|COLLAPSE$|CLOSE|EXIT|DISAPPEAR|LOCKSCREEN_UNLOCK/.test(scene)&&
        !scene.endsWith('EXPAND_COLLAPSE')&&view!=='pip'&&view!=='home';
      if(closing){
        const prev=actions.findLast(a=>a.layer===layer&&(a.view||a.scene==='SCBDesktop'||
          a.scene.startsWith('WMS_')||a.scene==='OPEN_APP'||a.scene==='CLOSE_APP'));
        if(prev?.view!==view||prev.closing||prev.until<at)view=undefined;
      }
      // Display duration is illustrative. Do not extend the measured operation.
      // A WMS mode callback measures client work, not the duration of the transition.
      actions.push({at,layer,scene,label,view,line,scope,kind,closing,
        windowKey:scene.startsWith('WMS_')&&params.window_id!=null?windowKey:null,duration:scene.startsWith('WMS_')?360000:duration_us||360000,
        until:at+Math.max(520000,duration_us||0)});
      if(scene==='IME_INSETS_SHOW_ANIMATION')ime.set(layer,actions.at(-1));
    }
    return actions;
  }
  function paintInteraction(panel,visual,t,{panel:action,measured,cue}){
    panel.hidden=!action;
    if(!action)return cue;
    const {at,until,view,scene}=action;
    if(panel.dataset.view!==view){
      panel.dataset.view=view;
      panel.firstElementChild.innerHTML=artwork.system(view);
    }
    const el=panel.firstElementChild;
    panel.classList.toggle('positioned',!!measured);
    if(!action.rects&&el.style.width)el.style.cssText='';
    if(action.rects){
      const [,x,y,w,h]=measured;
      const {width,height}=visual.display;
      // Preserve the measured origin and size. Clip at the phone boundary.
      Object.assign(el.style,{transform:'none',left:x/width*100+'%',top:y/height*100+'%',right:'auto',bottom:'auto',
        width:w/width*100+'%',height:h/height*100+'%'});
      panel.style.opacity=1;
      return cue;
    }
    const q=Math.min(1,(t-at)/action.duration);
    const reverse=action.closing;
    let u=reverse?(1-q)**2:1-(1-q)**3;
    // An identified panel can follow its own drag. A drag never identifies a panel.
    const panelDrag=action.kind==='surface_focus'||scene.endsWith('EXPAND_COLLAPSE')||
      scene==='Systemui:TracestartDropdownPanel'||scene==='LAUNCHER_OPEN_ALL_APPS';
    if(visual.bounds&&panelDrag&&['quick','shade','panel','feed','drawer'].includes(view)){
      const c=visual.contacts.findLast(c=>c.state==='complete'&&c.layer===action.layer&&c.a<=at&&at<=c.b&&c.coords.length>1);
      if(c){
        const [x,y]=fingerPosition(c,t),first=c.coords[0];
        const dx=(x-first[1])/visual.bounds.width,dy=(y-first[2])/visual.bounds.height;
        const delta=view==='feed'?dx:view==='drawer'?-dy:dy;
        const across=view==='feed'?dy:dx;
        if(Math.abs(delta)>Math.abs(across)){
          const progress=Math.min(1,Math.abs(delta));
          const settle=1-Math.min(1,Math.max(0,t-c.b)/180000);
          u=delta>0?1-(1-progress)*settle**2:(1-progress)*settle**2;
        }
      }
    }
    artwork.pose(el,view,scene,u);
    const drag=view==='window'&&visual.bounds&&scene.includes('DRAG')&&
      visual.contacts.findLast(c=>c.state==='complete'&&c.layer===action.layer&&c.a<=t&&c.b>=at&&c.coords.length>1);
    if(drag){
      const [x,y]=fingerPosition(drag,t);
      el.style.transform='translate('+(x-drag.coords[0][1])/visual.bounds.width*164+'px,'+
        (y-drag.coords[0][2])/visual.bounds.height*340+'px)';
    }
    panel.style.opacity=Math.min(reverse?1-q:1,(until-t)/95000);
    return cue;
  }
  // RS observations are per surface. Never infer split-screen or z-order
  // from overlapping rectangles, or carry a stale draw through a later task.
  function surfaceAt(surface,t){
    const samples=surface[2],p=samples[lastAt(samples,t)-1];
    if(!p||t-p[0]>100000||!p[5])return;
    return p;
  }
  // Interpolate only short adjacent draws of the same visible surface.
  // The evidence readout continues to use the original, preceding sample.
  function motionRect(surface,t){
    const a=surfaceAt(surface,t);
    const samples=surface[2],i=lastAt(samples,t),b=samples[i];
    if(!a){
      // Desktop widgets may stop drawing while stationary. Hold only between
      // draws of this node, never past an explicit hide or the end of its track.
      if(surface[0]==='card'&&b&&samples[i-1]?.[5])return samples[i-1];
      return;
    }
    if(!b||b[0]-a[0]>85000)return a;
    const u=(t-a[0])/(b[0]-a[0]);
    return a.map((v,i)=>i>0&&i<6?v+(b[i]-v)*u:v);
  }
  function paintSurfaces(screen,visual,t,{windows,primary,desktop:onDesktop},page,deck,home){
    const plane=screen.querySelector('.replay-surfaces');
    const {width,height}=visual.display;
    for(const tile of plane.children)tile.hidden=true;
    for(const draw of windows){
      const {i,rect,opacity}=draw;
      const [,x,y,w,h,,line]=rect;
      if(draw===primary){
        page.style.opacity=opacity;
        page.style.transform='translate('+((x+w/2)/width*100-50)+'%,'+((y+h/2)/height*100-50)+'%) scale('+w/width+','+h/height+')';
        continue;
      }
      const tile=plane.children[i];
      tile.hidden=false;
      Object.assign(tile.style,{left:x/width*100+'%',top:y/height*100+'%',
        width:w/width*100+'%',height:h/height*100+'%',opacity});
      tile.title='RS '+visual.surfaces[i][1]+' · '+x+', '+y+' · '+w+' × '+h+' · Trace 行 '+line;
    }
    deck.classList.toggle('measured',!!windows.length);
    const drag=onDesktop&&visual.drags.findLast(c=>c.type==='desktop'&&c.a<=t&&t<c.b+220000&&
      Math.abs(c.coords.at(-1)[1]-c.coords[0][1])>Math.abs(c.coords.at(-1)[2]-c.coords[0][2]));
    const offset=desktopOffset(visual,t,drag);
    home.style.setProperty('--desktop-shift',offset*164+'px');
    const occupied=[];
    for(const [i,layout] of visual.desktopCards.entries()){
      const tile=home.firstElementChild.children[i];
      const {surface:s,left,initial}=layout;
      const p=motionRect(s,t);
      // A redraw is not a creation event. Keep the layout between draws,
      // but never carry a visible card through an explicit zero alpha.
      const sample=p||s[2][lastAt(s[2],t)-1]||layout.prior||(initial?s[2][0]:null);
      tile.hidden=!sample?.[5];
      if(tile.hidden)continue;
      const [,x,y,w,h]=visual.desktopTrack?s[2][0]:sample;
      const l=sample===layout.prior?sample[1]:visual.desktopTrack?left:x;
      // Nested ArkTSCardNodes may describe the same area. Avoid drawing
      // two illustrative widgets at the same centre; retain both raw tracks.
      tile.hidden=occupied.some(([min,top,r,b])=>l+w/2>min&&l+w/2<r&&y+h/2>top&&y+h/2<b);
      if(tile.hidden)continue;
      occupied.push([l,y,l+w,y+h]);
      Object.assign(tile.style,{left:100*l/width+'%',top:100*y/height+'%',
        width:100*w/width+'%',height:100*h/height+'%',opacity:sample[5]/1000});
    }
    if(visual.desktopCards.length){
      for(const item of home.querySelectorAll('.desktop-item')){
        const x=parseFloat(item.style.left)/100*width,y=parseFloat(item.style.top)/100*height;
        item.hidden=occupied.some(([l,top,r,b])=>x>l-width*.07&&x<r+width*.07&&y>top-height*.04&&y<b+height*.04);
      }
    }
  }
  function desktopOffset(visual,t,drag){
    const {width}=visual.display;
    const s=visual.desktopTrack?.surface;
    if(s){
      const p=motionRect(s,t)||s[2][lastAt(s[2],t)-1];
      if(p){
        const offset=(p[1]-s[2][0][1])/width;
        if(t>p[0]+100000){
          const edge=visual.actions.findLast(a=>a.at<=t&&t<a.until&&a.at>p[0]&&a.view==='bounce');
          if(edge){
            const widget=visual.widgets.find(w=>surfaceAt(w,t)&&w[2][0][0]>p[0]&&
              w[2][0][1]>=0&&w[2][0][1]+w[2][0][3]<=width);
            if(widget)return offset+(motionRect(widget,t)[1]-widget[2][0][1])/width;
          }
        }
        return offset;
      }
    }
    return drag?(fingerPosition(drag,t)[0]-drag.coords[0][1])/width*
      Math.min(1,(drag.b+220000-t)/220000):0;
  }
  // Build page history once, in event order. Keep creation and route requests
  // distinct from navigation, and never borrow the host UI for a guest page.
  const pageEvidence=new Set(['router_main','router_page','nav_destination','performResume','activityResume']);
  const pageSignals=new Set([...pageEvidence,'route_load','ability_start','ability_resume','page_show']);
  const pageComponent=leaf=>/^[a-z_$][\w$]*(?:Page(?:Wrapper)?|Activity|Fragment|Ability|View)\d*$/i.test(leaf)&&
    !/^(?:Image|Text|List|Scroll|Recycler|Surface|Texture|Web|View|Preview)View$/i.test(leaf);
  // Independent of sampling order. Scroll estimates stop at navigation cuts;
  // measured active ranges still take precedence in the renderer.
  function pageMotion(motion,t){
    const {travel,swipes}=motion;
    const burst=travel[lastAt(travel,t)-1]?.[1];
    let rows=burst?scrollPosition(burst,t):0;
    if(motion.offsets?.length){
      const measured=motion.offsets[lastAt(motion.offsets,t)-1];
      if(measured)rows+=measured[1];
    }
    const drag=swipes[lastAt(swipes,t)-1]?.[1];
    const turn=motion.turns[lastAt(motion.turns,t)-1]?.[1];
    let clip=0;
    if(turn){
      const {a,b,index,step}=turn;
      if(turn.coords){
        const dy=(turn.coords[0][2]-fingerPosition(turn,t)[1])/turn.height;
        const settle=Math.min(1,Math.max(0,t-b)/180000);
        clip=index+step+(Math.max(-1,Math.min(1,dy))-step)*(1-settle)**3;
      }else{
        const begin=turn.move??a;
        const progress=t>=b?1:Math.max(0,(t-begin)/(b-begin));
        clip=index+step*progress*progress*(3-2*progress);
      }
    }
    if(motion.listTurns)rows=3*clip;
    if(!drag)return {rows,clip};
    const {b,height,base,coords}=drag;
    const fraction=(coords[0][2]-fingerPosition(drag,t)[1])/height;
    const replaced=travel[lastAt(travel,Math.min(t,b))-1]?.[1];
    rows+=base+fraction*340/46+drag.begin-(replaced?scrollPosition(replaced,Math.min(t,b)):0);
    return {rows,clip};
  }
  function pageOffset(visual,state,t){
    if(state?.modal)return state.modal.offset;
    const pos=pageMotion(visual.motion,t);
    const hint=visual.scrollHint;
    if(hint&&t>=0){
      const progress=Math.min(hint.cycles,t/hint.span*hint.cycles);
      const cycle=Math.floor(progress),at=(progress-cycle)*hint.total;
      const [start,sign,base]=hint.steps[lastAt(hint.steps,at)-1];
      const x=at-Math.floor(at),u=x*x*(3-2*x);
      const amount=cycle*hint.rows+base+sign*(Math.floor(at)-start+u);
      pos.rows+=3*amount;
      pos.clip+=amount;
    }
    // A simulated page starts at its own origin. Do not import the host
    // feed's scroll position into a playlist, mini program or search page.
    if(state?.mini||state?.script)return pos;
    const offset=state?.offset||visual.motion.offset;
    return {rows:pos.rows+offset.rows,clip:pos.clip+offset.clip};
  }
  function pageHistory(signals,platform,checkpoint,motion,span,coveredAt,priorPage){
    // Immutable stack entries allow a backward seek without undoing mutations.
    // Creating/inflating an Activity prepares controls, but cannot display it.
    const steps=[];
    let page=checkpoint?.page,pending=checkpoint?.pending,stopped=checkpoint?.stopped;
    const clues=[],components=new Set();
    let loading=checkpoint?.loading;
    if(!page&&priorPage?.component)page={component:priorPage.component,kind:priorPage.kind,
      reference:true,pictures:0,evidence:'',feature:'',search:false,tabs:false};
    // Same-named activities have no instance token. Invalidate saved state on
    // destruction, and only resume the immediately stopped activity by name.
    const clearTransient=x=>({...x,modal:undefined,field:undefined});
    const sameActivity=(a,b)=>a===b||a&&!a.includes('.')&&a===b?.split('.').at(-1);
    motion.offset=checkpoint?.offset||{rows:0,clip:0};
    const save=(entry,t)=>{
      const pos=pageMotion(motion,t);
      const base=entry?.offset||motion.offset;
      return {rows:base.rows+pos.rows,clip:Math.round(base.clip+pos.clip)};
    };
    if(page){
      page={...page,inherited:true,since:-Infinity,offset:motion.offset};
      steps.push([-Infinity,page]);
    }
    const empty=()=>({kind:'list',component:'',feature:'',evidence:'',pictures:0,search:false,tabs:false});
    let drawn=page?-Infinity:undefined;
    for(const [us,event,,,layer,params,scope,line] of signals){
      if(scope!=='owner'||(platform==='guest'&&layer!=='guest'))continue;
      if((event==='view_type'||event==='node_update'||event==='active_range'||event==='render_task'||
          event==='modal_visible'||event==='field_focus')&&coveredAt(us))continue;
      const rawName=params.component||'';
      const leafName=rawName.split(/[./]/).at(-1);
      const candidate=event==='node_update'&&rawName&&(components.has(rawName)||pageComponent(leafName));
      if(event==='route_load'&&rawName)loading=rawName;
      // The outgoing page may hide after the incoming load request.
      if(event==='ability_stop'||event==='page_hide'&&params.component===loading)loading=undefined;
      const shown=event==='page_show'&&(rawName||loading);
      const routeName=shown||rawName;
      if(pageSignals.has(event)||candidate){
        const confirmed=!!(shown||pageEvidence.has(event)&&rawName);
        if(confirmed||event==='route_load')components.add(routeName);
        const last=clues.at(-1)?.[1];
        if(!last||last.event!==event||last.name!==routeName)
          clues.push([us,{event,name:routeName,line,confirmed}]);
        if(confirmed)loading=undefined;
      }
      if(event==='draw'||event==='page_show'||event==='first_frame_report'){
        drawn=us;
        if(!shown)continue;
      }
      if(event==='activity_destroy'){
        const name=params.component;
        if(!name)continue;
        if(stopped?.component===name)stopped=undefined;
        if(sameActivity(pending?.created,name))pending=undefined;
        if(page?.component===name){
          page=undefined;steps.push([us,null]);
        }else if(page?.parent){
          // A destroyed ancestor cannot supply a later back-navigation snapshot.
          let prior=page.parent;
          while(prior&&prior.component!==name)prior=prior.parent;
          if(prior)page={...page,parent:null};
        }
        continue;
      }
      if(event==='modal_visible'||event==='modal_removed'||event==='field_focus'||event==='custom_keyboard_close'){
        if(event==='custom_keyboard_close'&&(page?.field==null||page.field!==params.node_id))continue;
        if(event==='modal_removed'&&!page?.modal||event==='modal_visible'&&page?.modal)continue;
        const base=page||empty();
        if(event==='modal_visible'){
          page={...base,modal:{offset:save(base,us),line},field:undefined};
        }else if(event==='modal_removed'){
          const pos=pageMotion(motion,us),saved=page.modal.offset;
          page={...clearTransient(base),offset:{rows:saved.rows-pos.rows,clip:saved.clip-pos.clip}};
        }else page={...base,field:event==='field_focus'?params.node_id:undefined};
        page={...page,layer,line,inherited:false};
        steps.push([us,page]);
        continue;
      }
      if(event==='performPause'||event==='page_hide'||event==='ability_pause'){
        if(page&&(page.modal||page.field!=null)&&(!params.component||params.component===page.component)){
          page=clearTransient(page);steps.push([us,page]);
        }
        continue;
      }
      if(event==='ability_stop'||event==='performStop'||event==='stop'){
        if(pending?.created&&sameActivity(pending.created,params.component))pending=undefined;
        if(!params.component||params.component===page?.component){
          stopped=event==='performStop'&&params.component&&page?
            {...clearTransient(page),offset:save(page,us)}:undefined;
          page=undefined;if(!params.component)pending=undefined;
          steps.push([us,null]);
        }
        continue;
      }
      if(event==='activity_create'){
        stopped=undefined;
        pending={...empty(),created:params.component};
        continue;
      }
      const name=routeName,leaf=name.split(/[./]/).at(-1);
      const route=!!shown||pageEvidence.has(event)&&name;
      const control=event==='view_type'||event==='node_update';
      const range=event==='active_range'&&params.first!=null&&params.last>=params.first;
      const picture=event==='render_task'&&!pending&&page?.kind==='gallery'&&page.pictures<21;
      if(!route&&!control&&!range&&!picture)continue;
      if(page?.modal&&!route&&!pending)continue;
      let next=pending||page||empty();
      if(route){
        const changed=page?.component!==name;
        const connected=!params.from||params.from===page?.component;
        const root=event==='router_main'||!connected;
        if(root&&page?.component&&!pending)next=empty();
        if(pending){
          const created=pending.created;
          const same=sameActivity(created,name);
          next=!created||same?pending:empty();
          pending=undefined;
        }else if(!page&&event==='performResume'&&stopped?.component===name){
          next=stopped;
        }else if(changed&&page?.component){
          // Reuse an observed predecessor only on a compatible navigation.
          // A route name alone does not prove the OS popped a particular task.
          let prior=root?null:page.parent;
          // Only an explicit connected route may skip intermediate pages.
          if(params.from&&!root)while(prior&&prior.component!==name)prior=prior.parent;
          next=prior?.component===name?prior:empty();
        }
        stopped=undefined;
        if(changed||root||next!==page){
          const restored=next!==page&&next.component===name&&!root;
          const parent=root?null:restored?next.parent:changed&&page?.component?
            {...clearTransient(page),offset:page.modal?.offset||save(page,us)}:next.parent;
          const pos=pageMotion(motion,us);
          const offset={rows:(restored?next.offset.rows:0)-pos.rows,clip:(restored?next.offset.clip:0)-pos.clip};
          next={...next,parent,offset,component:name,since:us,inherited:false};
        }
      }
      // Package namespaces and generic image controls say nothing about a page.
      const hint=/Map(?:Widget|Page|View|Root|Tab)|NavigationMap|GeoMap/i.test(leaf)?'map':
        /Gallery|Photo(?:s|Grid|Page|Picker)|Album(?:Set|Grid|Page)|CameraRoll/i.test(leaf)?'gallery':
        /Music|Lyric|SongList|TrackList|AudioPlayer|MiniBar.*Button/i.test(leaf)?'music':
        /Chat|Conversation|Messenger|MessageList/i.test(leaf)?'chat':
        /CameraPreview|CameraView$/.test(leaf)?'camera':
        webRoute(leaf)&&route?'web':
        /Video(?:Feed|View|Player|Page)|ShortVideo/i.test(leaf)?'video':
        /ImageCard|FeedItem|PictureView/i.test(leaf)?'feed':'';
      const search=next.search||!!route&&/^Search(Results?)?(Activity|Fragment|Page)?$/i.test(leaf)||control&&/Search(?:Bar|View|Box|Field|Input)/i.test(leaf);
      const tabs=next.tabs||control&&/Tab(?:Bar|Page|Host|Layout)|BottomNav/i.test(leaf);
      // Child creation can suggest an initial layout, not replace an already
      // drawn window. This also covers a page carried from the prior operation.
      const childOfVisiblePage=control&&!pending&&page&&!page.reference&&drawn>=(page.since??-Infinity);
      const feature=!childOfVisiblePage&&hint&&(!next.feature||next.kind==='feed'||hint!=='feed'&&route)?name:next.feature;
      const evidence=candidate?name:next.evidence||(control?name:'');
      if(!range&&!picture&&next===page&&feature===page.feature&&search===page.search&&
         tabs===page.tabs&&evidence===page.evidence)continue;
      next={...next,inherited:false,reference:!route&&next.reference,componentHint:route?undefined:candidate?name:next.componentHint,layer,line,evidence,search,tabs,feature,kind:feature!==next.feature?hint:next.kind,
        pictures:next.pictures+Number(!!picture),range:range?params:next.range,rangeAt:range?us:next.rangeAt};
      if(pending){pending=next;continue;}
      page=next;
      steps.push([us,page]);
    }
    let progressive=false;
    for(let i=steps.length-1;i>=0;i--){
      const current=steps[i][1],next=steps[i+1]?.[1];
      if(!current)continue;
      if(current.component!==next?.component||current.kind!==next?.kind)progressive=false;
      progressive||=current.pictures>0;
      current.progressive=progressive;
    }
    return {steps,page,pending,stopped,loading,clues,offset:save(page,span)};
  }
  function pageAt(visual,t){
    return visual?.pages[lastAt(visual.pages,t)-1]?.[1];
  }
  const mediaLabels={video_output:'视频缓冲到达',video_render:'视频送显请求',audio_write:'音频写入',
    audio_start:'音频启动请求',audio_stop:'音频暂停或停止',player_start:'播放请求',player_stop:'播放停止或暂停',
    preview_output:'预览渲染',preview_start:'预览回调开始',preview_end:'预览回调结束',preview_candidate:'相机预览候选',
    web_draw:'网页绘制',web_layout:'网页布局',web_visible:'网页可见回调',web_hidden:'网页隐藏',map_output:'地图渲染'};
  // Surfaces have their own cadence. A submitted buffer is not a display fence.
  const liveRoute=name=>/^(Live(Room|Stream)?(Activity|Page|Fragment)?|直播间?)$/i.test(name?.split(/[./]/).at(-1));
  const webRoute=name=>/(?:WebView|WebPage|WebContainer|Browser|Web)(?:Activity|Page|Fragment|UI)?$/i.test(name);
  function mediaAt(visual,t,content,life){
    const base=pageAt(visual,content);
    if(!visual?.media?.length||life&&['performPause','performStop','ability_pause','ability_stop','page_hide','pause','stop'].includes(life[1])&&
       (!life[5]?.component||life[5].component===base?.component))return base;
    const last={};
    for(const [kind,tid,samples] of visual.media){
      const i=lastAt(samples,kind.startsWith('web_')?content:t);
      if(!i)continue;
      const [us,line,request,worker]=samples[i-1];
      if(visual.coveredAt?.(us)&&!['player_stop','audio_stop','preview_end','web_hidden'].includes(kind))continue;
      if(!last[kind]||us>last[kind].us)last[kind]={kind,tid:worker||tid,us,line,request,i};
    }
    const newer=(x,y)=>x&&(!y||x.us>y.us);
    const recent=(point,until,clock=t)=>point&&clock-point.us<until;
    let source,kind;
    const show=(key,point)=>{
      if(newer(point,source)){source=point;kind=key;}
    };
    // Decoder and WebView callbacks are independent of foreground navigation.
    // Keep the last picture across sparse samples, without extending playback.
    const routedWeb=webRoute(base?.component);
    const routedKind=base?.component&&base.feature===base.component&&base.kind;
    const video=newer(last.video_output,last.video_render)?last.video_output:last.video_render;
    const playing=!routedWeb&&(!routedKind||routedKind==='video'||routedKind==='feed')&&
      newer(video,last.player_stop)&&!(base?.since>video.us)&&
      (!life||life[0]<=video.us);
    if(playing&&recent(video,800000))show('video',video);
    if(!routedKind||routedKind==='camera'){
      if(recent(last.preview_output,800000)&&newer(last.preview_output,last.preview_end))show('camera',last.preview_output);
      if(newer(last.preview_start,last.preview_end))show('camera',last.preview_start);
      if(recent(last.preview_candidate,300000)&&newer(last.preview_candidate,last.preview_end))show('camera',last.preview_candidate);
    }
    // A player can draw an embedded WebView (e.g. a comment overlay).
    // Its render clock is not a foreground navigation or a video frame.
    // Web output witnesses only a child surface. Require a routed page
    // to replace the full illustration, even if no prior content is known.
    const embedded=!routedWeb;
    const webDraw=recent(last.web_draw,800000,content)&&newer(last.web_draw,last.web_hidden)?last.web_draw:null;
    const webVisible=newer(last.web_visible,last.web_hidden)?last.web_visible:null;
    const web=newer(webDraw,webVisible)?webDraw:webVisible;
    if(web&&!embedded&&!(base?.since>web.us))show('web',web);
    if(recent(last.map_output,900000)&&base?.kind==='map')show('map',last.map_output);
    const audio=recent(last.audio_write,250000)&&newer(last.audio_write,last.audio_stop)?last.audio_write:null;
    // Expiry of the output cue is not a navigation event. With no underlying
    // page, freeze only the most recent illustration, never the evidence.
    if(!source&&playing&&base)return {...base,kind:'video',heldFrame:video.i,audio,embeddedWeb:web};
    if(!source&&!base){
      const frame=[last.video_output,last.video_render,last.preview_output,last.preview_candidate]
        .reduce((p,v)=>newer(v,p)?v:p,undefined);
      if(frame&&(!life||life[0]<=frame.us)){
        const skin=frame.kind.startsWith('video_')?'video':'camera';
        const stop=skin==='video'?last.player_stop:last.preview_end;
        if(newer(frame,stop))return {kind:skin,heldFrame:frame.i,audio,embeddedWeb:embedded?web:null};
      }
    }
    if(embedded&&web)return {...base,kind:kind||base?.kind||'list',source,audio,embeddedWeb:web};
    if(!source&&!audio)return base;
    return {...base,kind:kind||base?.kind||'list',source,audio};
  }
  // A route leaf or an operation object can select an illustration inside an
  // established container. Neither creates a Trace event or identifies a control.
  const miniViews=[
    [/热销|人气|畅销|排行|销量榜|^Ranking$/i,'人气TOP','点单'],
    [/自提|自取|到店取|取餐|^Pickup$/i,'到店取','点单'],
    [/菜单|点单|点餐|餐单|^Menu$/i,'菜单','点单'],
    [/门店|店铺列表|^Stores?$/i,'门店','点单'],
    [/购物车|购物袋|^Cart$/i,'购物车','购物'],
    [/订单|^Orders?$/i,'订单'],
    [/分类|类目|^Categories$/i,'分类','购物'],
    [/乘车码|公交码|地铁码|^RideCode$/i,'乘车码','出行'],
    [/公交|地铁|出行|路线|车票|^Transit$/i,'出行','出行'],
    [/预约|挂号|^Appointment$/i,'预约','服务'],
    [/办事|办理|服务|^Services?$/i,'服务','服务'],
    [/商品详情|产品详情|商品|单品|菜品|餐品|饮品|^(?:Product|Item|Goods)Detail$/i,'商品详情']
  ];
  function miniPage(base,object){
    const match=miniViews.find(([pattern])=>pattern.test(object));
    const view=match?.[1]||'功能页',label=match?'':object.slice(0,20);
    if(base.view===view&&(base.label||'')===label)return base;
    return {view,label,category:match?.[2]||base.category,title:base.title,back:base};
  }
  const stepNumber=s=>s==='两'?2:Number(s)||'零一二三四五六七八九十'.indexOf(s);
  const repetitions=name=>Math.max(1,stepNumber(name.match(/(?:重复|循环|连续)\s*(\d{1,2}|[一二两三四五六七八九十])\s*(?:次|遍|轮)/)?.[1]));
  function motionHints({visual:v,raw},text){
    const span=(raw.end_ns-raw.start_ns)/1000;
    if(!(span>0)||v.systemOnly||v.tasks.length)return;
    if(/(?:返回|回到|退回)\s*(?:home页?|桌面)/i.test(text)&&!v.focus.length&&!v.launch&&
       !v.signals.some(e=>e[1]==='surface_focus'||pageEvidence.has(e[1]))){
      v.homeHint=v.contacts.at(-1)?.b??span*.7;
      v.checkpoint.mini=v.checkpoint.script=undefined;
    }
    if(v.homeHint!=null||v.contacts.length||v.ranges.length||v.scrolls.length||v.travel.length||
       v.motion.turns.length||v.gestureHints.some(([,g])=>g.coords.length>1))return;
    v.scrollHint=v.motion.plan;
  }
  function scrollPlan(text,span){
    if(!/[上下]/.test(text))return;
    const steps=[];
    let total=0,rows=0;
    for(const m of text.matchAll(/(?:向|往)?([上下])(?:划|滑)(?:动)?(?:浏览)?\s*(\d{1,2}|[一二两三四五六七八九十])?\s*(?:次|遍)?/g)){
      const n=Math.max(1,stepNumber(m[2])),sign=m[1]==='上'?1:-1;
      steps.push([total,sign,rows]);total+=n;rows+=sign*n;
    }
    if(total)return {steps,total,rows,span,cycles:repetitions(text)};
  }
  // Use one stream for timing. A dispatch, delivery and framework click
  // for a single action must not advance the illustration three times.
  function actionTimes(v){
    const times=[];
    for(const e of v.inputs){
      if(e[0]>=0&&e[1]==='text_click'&&e[6]==='owner'&&(v.platform!=='guest'||e[4]==='guest'))times.push(e[0]);
    }
    if(!times.length)for(const c of v.contacts){
      if(c.state==='complete'&&c.a>=0&&(v.platform!=='guest'||c.layer==='guest')&&
         Math.hypot(c.coords[0][1]-c.coords.at(-1)[1],c.coords[0][2]-c.coords.at(-1)[2])<12)times.push(c.b);
    }
    for(const kind of ['input_delivery','input_dispatch']){
      if(times.length)break;
      for(const e of v.inputs){
        if(e[1]===kind&&e[0]>=0&&(v.platform!=='guest'||e[4]==='guest')&&
           (kind==='input_delivery'?e[6]==='owner':e[5].app_channel)&&
           /^(?:1|UP|ACTION_UP)$/.test(e[5].action))times.push(e[0]);
      }
    }
    return times;
  }
  function appPages({raw,visual:v},text,previous){
    const isMusic=v.profile.type==='music';
    const videoApp=['short','movie','feed'].includes(v.profile.type);
    const search=/搜索框|搜索栏|搜索页|搜索按钮|搜索结果|搜一搜|点击搜索|执行搜索|发起搜索/.test(text);
    const input=previous?.view==='搜索'&&text.match(/(?:输入|键入|填入)(?:搜索词|关键词)?[\s:：]*(.+?)(?:[，,。]|$)/);
    const open=/(?:点击|轻触|点开|选择|进入|切换|打开|点进|观看|查看|播放)/.test(text);
    let destination;
    if(videoApp&&open&&!input){
      if(/评论|留言|回复区/.test(text))destination='评论';
      else if(/直播间|直播/.test(text))destination='直播间';
      else if(/视频|作品|短片/.test(text)&&!/头像/.test(text))destination='视频';
      else if(/头像|(?:作者|博主|主播|创作者|用户|up主)(?:的)?(?:信息|主页|资料|空间)/i.test(text))destination='作者主页';
      else if(/热点|热门|热榜|热搜/.test(text))destination='热点';
      else if(/推荐|精选/.test(text))destination='推荐';
    }
    if(!previous&&!isMusic&&!search&&!destination)return;
    const playlist=/歌单|每日推荐|专辑|歌曲列表/.test(text);
    const back=/返回|退回|回到|后退/.test(text);
    const pause=/暂停|停止播放/.test(text);
    const skip=/下一(?:首|曲)|切歌/.test(text)?1:/上一(?:首|曲)/.test(text)?-1:0;
    const play=/播放|听歌|继续收听/.test(text);
    const musicAction=isMusic&&(playlist||play||pause||skip);
    if(!previous&&!musicAction&&!search&&!destination)return;
    const history=previous?[[-Infinity,previous]]:[];
    let page=previous;
    if(back||musicAction||search||input||destination){
      const span=(raw.end_ns-raw.start_ns)/1000;
      const times=actionTimes(v);
      const count=isMusic&&skip?Math.min(repetitions(text),times.length||Infinity):1;
      const selected=text.match(/第\s*(\d{1,2}|[一二两三四五六七八九十])\s*(?:首|曲)/);
      for(let i=0;i<count;i++){
        const at=times[i]??span*(i+.5)/count;
        if(back)page=/主界面|主页面|首页|应用主页/.test(text)||text.includes(v.profile.name)?undefined:page?.back;
        else if(input)page={...page,query:input[1].trim().slice(0,24)};
        else if(destination){
          const list=destination==='热点'||destination==='作者主页'||destination==='推荐'&&v.profile.type!=='short';
          const cover=destination==='评论'?page?.cover:destination==='视频'?
            (page?.view==='作者主页'?3:1):0;
          page={view:destination,kind:list?'list':'video',cover,back:page};
        }else if(search){
          const results=/搜索结果/.test(text)||page?.view==='搜索'&&!/搜索框|搜索栏/.test(text);
          page={view:results?'搜索结果':'搜索',kind:'list',query:page?.query,back:page};
        }else if(playlist&&!play&&!skip)page={view:/推荐/.test(text)?'每日推荐':'歌单'};
        else{
          const index=selected?stepNumber(selected[1])-1:Math.max(0,(page?.index??0)+skip);
          page={view:pause?'暂停':'播放',index,back:page?.index!=null?page.back:page};
        }
        history.push([at,page]);
      }
    }
    // A real page transition ends any stale label-based illustration.
    for(const [at,observed] of v.pages){
      if(at<0||observed?.since!==at||!observed.component)continue;
      const leaf=observed.component.split(/[./]/).at(-1);
      if(!webRoute(leaf)&&!/^(?:Home|Launcher|Main)(?:Activity|UI|Page)$/.test(leaf))continue;
      if(at>=history.at(-1)[0]){
        history.push([at,undefined]);
        page=undefined;
      }
    }
    v.script=history;
    if(!v.checkpoint.device.desktop)v.checkpoint.script=page;
  }
  function miniProgram(op,name,previous){
    const {raw,visual:v}=op;
    const host=v.profile.miniHost;
    const local=e=>e[6]==='owner'&&(raw.platform!=='guest'||e[4]==='guest');
    const recent=/(?:最近(?:使用过?|访问)?|常用|历史|我的)的?小程序|小程序(?:列表|面板|中心)/.test(name);
    const action=name.match(/(?:点击|点开|点进|轻触|单击|选中|选择|打开|进入|启动|跳转(?:到|至)?|切换(?:到|至)?|访问|查看|点按|展开)[\s：:「“【]*(.+)/);
    const object=action?.[1].split(/[，,。；;]/,1)[0].replace(/(?:按钮|选项|入口|页面)?[」”】\s]*$/,'');
    const opening=object?.match(/^(.*?)(?:智能|轻量)?小程序/);
    const titleHint=opening?.[1].replace(/[」”】\s]+$/,'').trim();
    const returning=/返回|后退|回到|退回|回退/.test(name);
    const exit=exitsMini(name,host);
    const history=previous?[[-Infinity,previous]]:[];
    let page=previous,entry,click;
    const change=(at,next,basis)=>{
      if(next===page)return;
      history.push([at,next,basis,next&&page?.back===next]);
      page=next;
    };
    // Reuse only ordered, owner-scoped visible routes. Requests, creation,
    // host overlays and WebView draws alone cannot establish a container.
    for(const e of v.signals){
      if(!local(e)||e[0]<0)continue;
      const [at,kind,,,,params]=e;
      if(kind==='text_click'||kind==='system_interaction'&&params.scene==='ACE_CLICK')click??=at;
      if(!pageEvidence.has(kind)||!params.component)continue;
      const leaf=params.component.split(/[./]/).at(-1);
      const view=artwork.miniRoute(host,leaf);
      if(view){
        if(page?.component===leaf&&(!opening||page.title===titleHint))continue;
        const title=view==='小程序'?titleHint:undefined;
        if(page?.back?.component===leaf)change(at,page.back,'路由');
        else change(at,{view,title,component:leaf,origin:params.from,back:page},'路由');
        entry??=at;
      }else if(page){
        if(page.back?.component===leaf&&params.from===page.component)change(at,page.back,'路由');
        else if(page.origin===leaf||kind==='router_main'||artwork.panelFor(v.profile,leaf)||
           /^(?:Home|Main|Launcher)(?:Activity|Page|UI)$/.test(leaf))change(at,undefined,'路由');
        else if(params.from&&params.from===page.component&&page.view!=='最近小程序'){
          const dest=leaf.replace(/(?:Page|Screen|Activity)$/,'');
          const next=miniPage(page,dest);
          if(next!==page)change(at,{...next,component:leaf},'路由');
        }else if(kind==='performResume'&&page.component&&page.component!==leaf)
          change(at,undefined,'路由');
      }
    }
    if(!history.length&&!opening&&!recent)return;
    const contact=v.contacts.find(c=>c.state==='complete'&&c.a>=0&&(raw.platform!=='guest'||c.layer==='guest'));
    const span=(raw.end_ns-raw.start_ns)/1000;
    if(!history.length||history.at(-1)[0]===-Infinity){
      const at=click??actionTimes(v)[0]??(recent?contact?.b:undefined)??span*.35;
      let next=page;
      if(exit)next=undefined;
      else if(returning)next=/小程序(?:主页面|主页|首页)/.test(name)?{view:'小程序',title:page?.title}:page?.back;
      else if(recent)next={view:'最近小程序'};
      else if(opening)next={view:'小程序',title:titleHint,back:page};
      else if(page&&page.view!=='最近小程序'&&object&&!/滑动|滑浏览|上划|下划/.test(object))
        next=miniPage(page,object);
      change(at,next,'操作名');
    }
    if(!history.length)return;
    const input=v.inputs.find(e=>local(e)||e[5].app_channel&&(raw.platform!=='guest'||e[4]==='guest'));
    if(v.focus[0]?.[0]===-Infinity&&(click!=null||entry!=null||input||v.scrolls.length||contact&&raw.platform!=='guest'))
      v.focus.shift();
    v.mini=history;
    v.checkpoint.device.desktop=v.focus.at(-1)?.[1];
    if(!v.checkpoint.device.desktop)v.checkpoint.mini=page;
  }

  // Display focus is independent of the selected drawing thread and artwork.
  function replayPackage(raw){
    const id=raw.application_identity;
    const app=id?.name?.split(':')[0];
    // Older checkpoints marked every 15-byte comm as short. An exact
    // catalogue entry can confirm that spelling, never expand a suffix.
    const exact=id?.basis==='short_name'&&id.name?.length===15&&id.name===app&&
      (id.verified===true||artwork.lookup(app)&&artwork.lookup(app)===artwork.forOperation(raw));
    return app&&app.includes('.')&&!app.startsWith('.')&&
      (exact||id.basis==='verified_package'||id.basis==='observed'||id.basis==='window_owner'||id.basis==='framework_suffix'||id.basis==='guest_process'||id.basis==='guest_component'||
       id.basis==='declared'&&id.observed?.length===15&&id.name.endsWith(id.observed))?app:undefined;
  }
  // Only a package-bearing dispatcher event or corroborated owner evidence
  // can name an app. An activity resume, route or VRI draw alone cannot.
  function foregroundHistory(raw,signals,device,op){
    const app=replayPackage(raw);
    const history=[];
    let active,last,drawn=false,gained=false;
    const set=(e,name,pkg)=>{
      // Retain the last observation for the caption, never as permission
      // to route input, choose a peer or mask another surface after loss.
      if(!name&&active)last={name:active.name,layer:active.layer,
        switching:e[1]==='launch_from_icon'||e[1]==='system_interaction',
        lost:e[1]==='input_focus'||e[1]==='focus_change'||e[5].scene==='AppBlur'};
      const next=name?{name,package:pkg,layer:e[4],line:e[7],focusLine:e[5].focus_line,
        window:e[5].window_key??e[5].node,basis:e[1],prior:e[0]<0}:undefined;
      if(next?.name===active?.name&&next?.package===active?.package&&next?.layer===active?.layer&&
          next?.window===active?.window&&next?.prior===active?.prior&&!active?.reference)return;
      active=next;
      history.push([e[0],next,next?undefined:last]);
    };
    const show=(e,pkg)=>set(e,artwork.lookup(pkg)?.name||pkg,pkg);
    const prev=op.devicePrevious||op.focusPrevious;
    const inherited=device?.foreground||op.focusPrevious?.visual.checkpoint.device.foreground;
    if(inherited&&(!inherited.reference||inherited.package===app)){
      // Android channel ordinals are local to the projection, never to the run.
      active={...inherited,prior:true,window:inherited.layer==='harmony'?inherited.window:undefined};
      if(active.guest)active.guest={...active.guest,window:undefined};
      history.push([-Infinity,active]);
    }
    const previous=op.referencePrevious?.visual.checkpoint.device;
    const prior=previous?.foreground;
    if(prior?.package&&prior.package===app&&!raw.focus_context?.length){
      // A previous observation supplies context to the reader, never
      // foreground evidence, input ownership or a producer selection.
      active={name:prior.name,package:app,layer:prior.layer,reference:true};
      history.push([-Infinity,active]);
    }
    if(!active){
      last=device?.lastForeground||op.focusPrevious?.visual.checkpoint.device.lastForeground||previous?.lastForeground;
      if(last)history.push([-Infinity,undefined,last]);
    }
    const gap=prev?(prev.raw.end_ns-raw.start_ns)/1000:-Infinity;
    let observations=signals;
    if(raw.focus_context&&!op.devicePrevious){
      const context=raw.focus_context.filter(e=>e[0]>=gap).map(([at,kind,layer,p,line])=>
        [at,kind,'',null,layer,p,'context',line]);
      observations=context.concat(signals.filter(e=>e[0]>=0));
    }
    if(op.peers?.length){
      const extra=[];
      // RS application focus is qualified per producer. Dispatcher focus
      // is already device-wide and is repeated on the Android tracks.
      for(const peer of op.peers){
        if(peer.platform!=='harmony')continue;
        for(const [at,kind,layer,p,scope,line] of peer.events)
          if(kind==='surface_focus'&&layer==='harmony'&&(p.scene==='AppWindow'||p.scene==='AppBlur'))
            extra.push([at,kind,'',null,layer,p,scope,line,replayPackage(peer)]);
      }
      if(extra.length)observations=observations.concat(extra).sort((a,b)=>a[0]-b[0]||a[7]-b[7]);
    }
    for(const e of observations){
      const [,kind,,,layer,p,scope,,peer]=e;
      const local=layer===raw.platform&&scope==='owner';
      if(active?.layer==='host'&&layer==='guest'){
        // The host still owns the screen. Keep the guest dispatcher's
        // separate observation for the caption only.
        if(kind==='input_focus'){
          const guest=active.guest;
          if(p.state==='true'){
            active={...active,guest:{package:p.package,window:p.window_key,line:e[7]}};
          }else if(guest?.package===p.package&&
            (guest.window==null||p.window_key==null||guest.window===p.window_key)){
            active={...active,guest:undefined};
          }else continue;
          history.push([e[0],active]);
        }
        continue;
      }
      if(kind==='surface_focus'&&(raw.platform==='harmony'&&layer==='harmony'||raw.platform==='guest'&&layer==='host')){
        if(p.scene==='AppWindow'){
          if(layer==='harmony'&&p.node&&p.focus_line!=null){
            if(peer||app)show(e,peer||app);
            else if(active){
              active=last=undefined;
              history.push([e[0],undefined]);
            }
          }
        }else if(p.scene==='AppBlur'){
          if(layer==='harmony'&&active?.package===(peer||app))set(e);
        }else{
          const title=interactionNames.get(p.scene)?.[0];
          if(title?.endsWith('焦点')){
            set(e,title.slice(0,-2));
            gained=drawn=false;
          }
        }
      }else if(kind==='input_focus'&&layer===raw.platform&&(layer==='android'||layer==='guest')){
        if(p.state==='true')show(e,p.package);
        else if(active?.package===p.package&&
          (active.window==null||p.window_key==null||active.window===p.window_key))set(e);
        gained=drawn=false;
      }else if(kind==='launch_from_icon'||kind==='system_interaction'&&
        ['OPEN_APP','CLOSE_APP','ENTER_RECENT','EXIT_RECENT','LAUNCHER_APP_LAUNCH_FROM_RECENT','LAUNCHER_APP_LAUNCH_FROM_RECENTS'].includes(p.scene)){
        set(e);gained=drawn=false;
      }else if(local&&['performResume','performPause','performStop','ability_pause','ability_stop'].includes(kind)){
        // Activity/ability handoff inside the package is not a focus loss.
        // A stopped fallback without a dispatcher or RS witness is weaker.
        if((kind==='performStop'||kind==='ability_stop')&&active?.package===app&&
           active?.window==null&&active?.basis!=='input_focus')set(e);
        gained=drawn=false;
      }else if(local&&app&&(layer==='android'||layer==='guest')){
        if(kind==='draw'&&p.activity_draw)drawn=true;
        else if(kind==='focus_change'&&['true','1','false','0'].includes(p.state)){
          gained=p.state==='true'||p.state==='1';
          if(!gained&&active?.package===app&&active.basis!=='input_focus')set(e);
        }else continue;
        if(gained&&drawn&&raw.application_identity.basis!=='guest_component'&&(!active||active.reference))show(e,app);
      }
    }
    return history;
  }
  // Node ids are local to a producer. RS sizes do not identify a UI list
  // item. Retain only explicit parent edges and never use a future snapshot.
  function nodeTimeline(raw,coveredAt){
    const nodes=new Map(),updates=[],items=[],cards=[];
    let total=0,mapped=0;
    const key=(layer,producer,id)=>layer+'/'+producer+'/'+id;
    for(const [at,kind,layer,p,scope,line] of raw.events){
      if(at<0)continue;
      const shape=kind==='scale'||kind==='translate'||kind==='bounds';
      const owner=scope==='owner'&&layer===raw.platform;
      if(shape)total++;
      if(!shape&&(!owner||!['render_task','node_update'].includes(kind)))continue;
      if(p.node_id==null||owner&&coveredAt(at))continue;
      const producer=owner?'owner':p.producer;
      // Old unscoped records get individual cards, never cross-process joins.
      const id=key(layer,producer??('event'+total),p.node_id);
      const series=nodes.get(id)||[];
      const previous=series.at(-1)?.[1];
      const state={...previous,at,id,layer,owner,node:p.node_id,tag:p.tag||p.component||previous?.tag,line};
      if(p.parent_id!=null&&p.parent_id!==p.node_id)state.parent=key(layer,producer,p.parent_id);
      if(shape){
        if(kind==='bounds'){
          if(!(p.width>0&&p.height>0))continue;
          state.width=p.width;
          state.height=p.height;
        }else{
          if(!Array.isArray(p.to)||p.to.length<2||!p.to.slice(0,2).every(Number.isFinite))continue;
          state[kind]=p.to;
        }
        updates.push([at,state]);
        mapped++;
      }else if(kind==='render_task')items.push([at,id]);
      else if(previous&&previous.tag===state.tag&&previous.parent===state.parent)continue;
      if(owner&&/(?:ListItem|GridItem|Card)\d*$/i.test(state.tag||'')&&!previous?.card){
        state.card=true;
        cards.push([at,id]);
      }
      series.push([at,state]);
      nodes.set(id,series);
    }
    return {nodes,updates,items,cards,total,mapped};
  }
  function nodeAt(geometry,id,t){
    let node=geometry.nodes.get(id);
    node=node?.[lastAt(node,t)-1]?.[1];
    if(!node)return;
    let [x,y]=node.translate||[0,0],[sx,sy]=node.scale||[1,1];
    const seen=new Set([id]);
    for(let parent=node.parent;parent&&!seen.has(parent);){
      seen.add(parent);
      const rows=geometry.nodes.get(parent);
      const state=rows?.[lastAt(rows,t)-1]?.[1];
      if(!state)break;
      const [px,py]=state.translate||[0,0],[a,b]=state.scale||[1,1];
      x=x*a+px;y=y*b+py;sx*=a;sy*=b;
      parent=state.parent;
    }
    return {...node,x,y,sx,sy};
  }
  function paintNodes(root,visual,t,content){
    const geometry=visual?.geometry;
    root.hidden=!geometry?.updates.length;
    if(root.hidden)return;
    const used=new Set();
    for(let i=lastAt(geometry.updates,t)-1;i>=0&&used.size<3;i--){
      const [at,s]=geometry.updates[i];
      if(used.has(s.id)||s.owner&&at>content)continue;
      const n=nodeAt(geometry,s.id,s.owner?content:t);
      const slot=root.children[used.size],tile=slot.firstElementChild;
      used.add(s.id);
      slot.hidden=false;
      const label=(n.owner?'应用':layers[n.layer]+'上下文')+' · '+(n.tag||'节点')+' '+n.node;
      slot.lastElementChild.textContent=label;
      slot.title=[label,n.width&&n.width+' × '+n.height,'位移 '+n.x+', '+n.y,'缩放 '+n.sx+', '+n.sy,
        n.line!=null&&'Trace 行 '+n.line].filter(Boolean).join(' · ');
      tile.style.width=n.width?Math.max(3,Math.min(44,n.width*42/(visual.bounds?.width||n.width)))+'px':'26px';
      tile.style.height=n.height?Math.max(3,Math.min(26,n.height*24/(visual.bounds?.height||n.height)))+'px':'16px';
      tile.style.transform='translate('+n.x*42/(visual.bounds?.width||164)+'px,'+n.y*24/(visual.bounds?.height||340)+'px) scale('+n.sx+','+n.sy+')';
    }
    for(let i=used.size;i<3;i++)root.children[i].hidden=true;
    root.hidden=!used.size;
  }
  function presentation(raw,checkpoint,profile,text,op,priorPage){
    const points=[],signals=[],sizes=new Map(),transforms=[];
    const seen=new Set(),surfacesSeen=new Map();
    for(const row of raw.events){
      const [at,kind,layer,params,scope,line]=row;
      if(checkpoint&&at<0)continue;
      // An owner's process may launch a different package. Only a package
      // match (including the native prelude match) establishes the target.
      if(kind==='launch_from_icon'&&!matchesLaunch(raw,row))continue;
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
      if(kind==='surface_focus'){
        // The compositor repeats the same observation on successive draws.
        // Keep raw receipts. Desktop refreshes cannot restart a launch.
        // Panel refreshes, on the other hand, extend panel visibility.
        const prev=surfacesSeen.get(layer);
        surfacesSeen.set(layer,{at,scene:params.scene,node:params.node});
        if(prev&&prev.scene===params.scene&&prev.node===params.node&&at-prev.at<500000&&
           params.scene==='SCBDesktop')continue;
      }
      const title=pointTitles[kind]||({bind:'绑定应用',navigation:'导航'})[kind];
      if(!title)continue;
      const event=[at,kind,'',null,layer,params,scope,line];
      signals.push(event);
      const key=layer+kind+(kind==='view_type'?params.component:'');
      if(!seen.has(key)||pageKinds.has(kind)||kind==='focus_change'||kind==='starting_window_remove'||
         pageEvidence.has(kind)||kind==='activity_create'||kind==='route_load'||
         kind==='surface_focus'||kind==='system_interaction'||kind==='animation_start'||kind==='animation_end'||kind==='scene_jank')points.push(event);
      seen.add(key);
    }
    const contacts=[];
    let maxX=0,maxY=0;
    for(const [state,layer,samples,window,scope] of raw.gestures){
      if(!samples.length||checkpoint&&samples.at(-1)[0]<0)continue;
      const coords=samples.filter(p=>p[1]!=null&&p[2]!=null);
      const a=samples[0][0],b=samples.at(-1)[0];
      const kind=state==='complete'?'contact':state;
      points.push([a,kind,'',null,layer,{},'context']);
      for(const [,x,y] of coords){maxX=Math.max(x,maxX);maxY=Math.max(y,maxY);}
      if(coords.length)contacts.push({a,b,coords,layer,state,window,scope});
    }
    // Allocate DOM slots by simultaneous touches, including the trail decay.
    const slots=[];
    for(const c of contacts){
      const slot=slots.find(s=>s.at(-1)[1].b+500000<=c.a);
      if(slot)slot.push([c.a,c]);
      else slots.push([[c.a,c]]);
    }
    const observed=(raw.rs_surfaces||[]).find(s=>s[0]==='display')?.[2][0];
    const display=observed&&{width:observed[3],height:observed[4]};
    // ArkTSCardNode also draws offscreen and for system chrome. Its bounds
    // alone do not establish a visible widget on the current launcher page.
    const surfaces=display?raw.rs_surfaces.filter(s=>s[0]==='candidate'||s[0]==='window'):[];
    const candidates=surfaces.filter(s=>s[0]==='candidate');
    const bounds=display&&display.width>=maxX&&display.height>=maxY?display:Array.from(sizes.values()).filter(x=>x.width>=maxX&&x.height>=maxY)
      .sort((x,y)=>y.n-x.n||y.width*y.height-x.width*x.height)[0];
    const entry=signals.find(e=>e[1]==='launch_from_icon');
    const launch=entry?.[0];
    const local=e=>e[6]==='owner'&&(raw.platform!=='guest'||e[4]==='guest');
    const openingCandidates=candidates.length>1&&launch!=null?
      candidates.filter(s=>s[2][0]?.[0]>=launch&&s[2][0][0]-launch<=250000):candidates;
    // On a mixed trace the RS viewport belongs to the host. Only illustrate
    // a unique opening near a package-linked host launch, never a guest window ID.
    const hostLaunch=raw.platform==='guest'&&signals.some(e=>e[1]==='launch_from_icon'&&
      e[4]==='host'&&e[0]===launch&&(e[6]==='package'||e[0]===raw.context_launch_us));
    const hostWindows=hostLaunch?surfaces.filter(s=>s[0]==='window'&&s[2][0]?.[0]>=launch&&
      s[2][0][0]-launch<500000&&s[2][0][5]<1000):[];
    const primary=openingCandidates.length===1?openingCandidates[0]:hostWindows.length===1?hostWindows[0]:null;
    // A cold process start can illustrate a launch, but cannot prove a launcher tap.
    // Keep the illustration out of the measured contact stream and phase anchors.
    const bind=signals.find(e=>e[1]==='bind'&&local(e));
    const startup=signals.find(e=>local(e)&&(e[1]==='ability_start'||
      (e[1]==='activityStart'&&bind&&bind[4]===e[4]&&bind[0]<=e[0])));
    const modes=new Map(launch==null?checkpoint?.modes:undefined);
    const actions=interactionTimeline(signals,modes);
    // A mode has a session lifetime. Only the entrance animation is timed.
    // Keep independent window histories so a keyboard cannot end a split or PiP.
    const panels=[],sessions=new Map(),activeWindows=new Map();
    const systemOnly=raw.stage_basis==='system_events';
    let iconLaunch;
    if(launch==null&&checkpoint?.windows)for(const [key,previous] of checkpoint.windows){
      if(previous.rects&&(display?.width!==checkpoint.device.width||display?.height!==checkpoint.device.height))continue;
      const action={...previous,at:-(previous.duration||0)};
      sessions.set(key,[[-Infinity,action]]);
      activeWindows.set(key,action);
    }
    for(const action of actions){
      const key=action.windowKey;
      if(key){
        if(!sessions.has(key))sessions.set(key,[]);
        const prior=activeWindows.get(key);
        if(action.rects&&!prior)continue;
        if(action.view&&prior?.scene===action.scene&&!action.rects)continue;
        if(action.view)activeWindows.set(key,action);
        else activeWindows.delete(key);
        sessions.get(key).push([action.at,action]);
        continue;
      }
      if(action.scene==='SCBDesktop'||action.scene==='CLOSE_APP'){
        for(const [id,prior] of activeWindows)if(prior.layer===action.layer){
          sessions.get(id).push([action.at,null]);
          activeWindows.delete(id);
          modes.delete(id);
        }
      }
      if(!action.view&&action.scene!=='SCBDesktop'&&!action.scene.startsWith('WMS_')&&
         action.scene!=='OPEN_APP'&&action.scene!=='CLOSE_APP')continue;
      const prior=panels.at(-1)?.[1];
      // Harmony reports the launch animation and OPEN_APP separately.
      // Keep both timestamps, but use one opening instead of an icon overlay.
      if(systemOnly&&launch==null&&raw.platform==='harmony'&&action.scene==='OPEN_APP'&&
         prior?.scene==='LAUNCHER_APP_LAUNCH_FROM_ICON'&&prior.layer===action.layer&&
         action.at<prior.until)iconLaunch??=prior;
      // Consecutive RS focus samples extend a single panel, not its entrance.
      if(action.kind==='surface_focus'&&prior?.kind===action.kind&&prior.scene===action.scene&&
         prior.layer===action.layer&&action.at<prior.until){
        prior.until=action.until;
      }else panels.push([action.at,action.kind==='surface_focus'?{...action}:action]);
    }
    // An unowned full-screen window shrinking into the desktop can move
    // the placeholder already on screen. Do not bind it to a guest app.
    let closingWindow;
    if(raw.platform!=='guest'&&surfaces.length===1){
      const s=surfaces[0],last=s[2].at(-1);
      if(last[3]<display.width&&last[4]<display.height){
        const full=s[2].findLast(p=>p[3]===display.width&&p[4]===display.height&&p[5]>0);
        if(full&&actions.some(a=>a.scene==='SCBDesktop'&&a.at>=full[0]&&a.at<=last[0]))closingWindow=s;
      }
    }
    // Focus is independent of an app's pause callback and of RS geometry.
    const device=checkpoint?.device||checkpoint;
    const foreground=op.sharedForeground||foregroundHistory(raw,signals,device,op);
    const app=replayPackage(raw);
    const frontAt=us=>foreground[lastAt(foreground,us)-1]?.[1];
    const coveredAt=us=>{
      const front=frontAt(us);
      return !!front&&!front.reference&&(!front.package||!!app&&front.package!==app);
    };
    const sameScreen=display&&device?.width===display.width&&device.height===display.height;
    const focus=device?.desktop?[[-Infinity,true]]:[];
    const drawWaits=[];
    let resume;

    const displayLayer=e=>raw.platform!=='guest'||e[4]==='host';
    for(const e of signals){
      if(local(e)&&e[1]==='performResume')resume=e[0];
      if(local(e)&&e[1]==='draw'&&e[5].activity_draw&&resume!=null){
        drawWaits.push([resume,e[0]]);
        resume=undefined;
      }
      if(e[1]==='surface_focus'&&e[5].scene==='AppWindow'&&e[4]==='harmony'&&raw.platform==='harmony')
        focus.push([e[0],false]);
      else if(e[1]==='surface_focus'&&e[5].scene==='SCBDesktop'&&displayLayer(e))
        focus.push([e[0],true]);
      else if(e===entry||displayLayer(e)&&local(e)&&['ability_resume','page_show','performResume'].includes(e[1])||
          displayLayer(e)&&e[1]==='system_interaction'&&['OPEN_APP','LAUNCHER_APP_LAUNCH_FROM_ICON',
            'LAUNCHER_APP_LAUNCH_FROM_RECENT','LAUNCHER_APP_LAUNCH_FROM_RECENTS'].includes(e[5].scene))focus.push([e[0],false]);
      else if(displayLayer(e)&&e[4]==='android'&&e[1]==='system_interaction'&&e[5].duration_us>0&&
          ['LAUNCHER_APP_CLOSE_TO_HOME','LAUNCHER_APP_CLOSE_TO_HOME_FALLBACK'].includes(e[5].scene)&&
          e[0]+e[5].duration_us<=(raw.end_ns-raw.start_ns)/1000)
        focus.push([e[0]+e[5].duration_us,true]);
    }
    const desktopEvidence=launch!=null||focus.some(f=>f[1]);
    const widgets=display&&desktopEvidence?raw.rs_surfaces.filter(s=>s[0]==='card'&&s[2][0][3]<display.width*.99):[];
    // Reuse only the last visible rectangle, never the previous sample stream.
    // Keep it separate from the measured RS tracks and geometry readout.
    const priorCards=sameScreen&&desktopEvidence?device.cards:null;
    let desktopTrack;
    if(widgets.length&&actions.some(a=>a.scene==='APP_SWIPER_SCROLL')){
      for(const surface of widgets){
        const first=surface[2][0];
        const inside=x=>x>=0&&x+first[3]<=display.width;
        for(const sample of surface[2]){
          if(!inside(first[1])&&!inside(sample[1]))continue;
          const dx=sample[1]-first[1];
          if(Math.abs(dx)>display.width/2&&Math.abs(dx)>(desktopTrack?.distance||0))
            desktopTrack={surface,distance:Math.abs(dx),side:-Math.sign(dx)};
        }
      }
    }
    const inferred=launch==null&&startup&&!actions.some(a=>a.kind!=='surface_focus'&&a.at<=startup[0]&&startup[0]-a.at<1500000)&&!signals.some(e=>e[0]<startup[0]&&e[6]==='owner'&&
      ['page_show','performResume','buffer_available','queue_buffer'].includes(e[1]));
    const origin=inferred?(startup[1]==='activityStart'?bind[0]:startup[0]):launch;
    const start=signals.find(e=>e[0]>=origin&&e[0]-origin<500000&&(!entry||e[4]===entry[4])&&
      (e[1]==='starting_window_add'||(e[1]==='animation_start'&&/LAUNCH|START/.test(e[5].scene))))?.[0]??origin;
    const ready=signals.find(e=>e[0]>=origin&&local(e)&&
      ['buffer_available','queue_buffer','page_show','first_frame_report'].includes(e[1]))?.[0];
    const taps=launch==null?[]:contacts.filter(c=>c.layer===entry[4]&&c.b<=origin&&origin-c.b<300000&&c.state==='complete'&&
      Math.hypot(c.coords.at(-1)[1]-c.coords[0][1],c.coords.at(-1)[2]-c.coords[0][2])<12);
    const icon=taps.length===1?taps[0]:undefined;
    // A Stack can also be a widget or a sibling in the task switcher.
    // Follow only the opening transform's node on its own layer.
    const opening=signals.find(e=>e[0]>=origin&&e[0]-origin<500000&&e[1]==='starting_window_add'&&
      (!entry||e[4]===entry[4]));
    const windowMotion=[],openingMotion={};
    const animation=signals.find(e=>e[0]>=start&&e[0]-start<100000&&e[1]==='animation_start'&&
      (!opening||e[4]===opening[4])&&/LAUNCH|START/i.test(e[5].scene));
    const finish=animation&&signals.find(e=>e[0]>animation[0]&&e[1]==='animation_end'&&
      e[4]===animation[4]&&e[5].scene===animation[5].scene);
    const opened=finish?.[0]??start+340000;
    const samples=primary?.[2],firstDraw=samples?.[0];
    let skipOpeningUntil;
    if(start!=null&&firstDraw?.[0]>opened&&firstDraw[5]<1000){
      const full=samples.find(s=>s[5]===1000&&s[3]>=display.width&&s[4]>=display.height);
      if(full&&firstDraw[3]<full[3]&&firstDraw[4]<full[4]&&
         !actions.some(a=>a.at>=start&&a.at<=full[0]&&
           (a.scene==='CLOSE_APP'||a.scene==='SCBDesktop'||a.view==='window'||a.view==='pip'||a.view==='split')))
        skipOpeningUntil=full[0];
    }
    if(opening){
      const nodes=new Map();
      for(const command of transforms){
        const [at,kind,params,layer]=command;
        if(layer!==opening[4]||at<opening[0]||params.node_id==null)continue;
        if(!nodes.has(kind)&&at-opening[0]<100000&&params.to[0]===(kind==='scale'?1:0)){
          nodes.set(kind,params.node_id);openingMotion[kind]=command;
          continue; // The desktop-to-window transition already renders this command.
        }
        if(nodes.get(kind)===params.node_id&&params.producer===openingMotion[kind]?.[2].producer&&at>=opened)windowMotion.push(command);
      }
    }
    // Suppress background UI hints at their own timestamps. Never erase
    // the recorded signal, frame, input or marker from the saved timeline.
    const ranges=signals.filter(e=>local(e)&&!coveredAt(e[0])&&e[1]==='active_range'&&e[5].first!=null&&e[5].last>=e[5].first);
    const lists=signals.filter(e=>local(e)&&!coveredAt(e[0])&&['list_layout','create_view','scroll','prefetch','reach_end'].includes(e[1]));
    const overlays=signals.filter(e=>local(e)&&!coveredAt(e[0])&&e[5].component&&
      /(?:Dialog|Popup|Sheet)(?:Activity|Page|View)?$/i.test(e[5].component)&&
      ['performResume','performPause','performStop','node_update'].includes(e[1]));
    const interrupted=(a,b,key)=>foreground.some(([t,f])=>t>a&&t<=b&&(!f||f.window!==key));
    const inputs=signals.filter(e=>{
      if(coveredAt(e[0]))return false;
      if(e[1]!=='input_dispatch')return local(e)&&['input_delivery','touch_listener','text_click'].includes(e[1]);
      if(e[4]!==raw.platform)return false;
      const observation=foreground[lastAt(foreground,e[0])-1];
      const front=observation?.[1];
      if(!front&&observation?.[2]?.lost)return false;
      const sameWindow=front?.window!=null&&front.window===e[5].window_key&&!front.reference;
      if(front?.window!=null&&!front.reference&&!sameWindow)return false;
      return !!e[5].app_channel||!!(sameWindow&&app&&front.package===app);
    });
    // Hints never enter measured contacts, phase anchors or touch counts.
    // Pair each recipient separately. Notify has no application recipient.
    const gestureHints=[],open=new Map(),blocked=[],delivery=[];
    const measuredNear=(a,b,layer)=>contacts.some(c=>c.layer===layer&&c.a<=b+120000&&c.b>=a-120000);
    for(const e of inputs){
      const [at,kind,,,layer,p,,line]=e;
      const dispatch=kind==='input_dispatch';
      if(!dispatch&&p.action==null)delivery.push(e);
      if(!dispatch&&kind!=='input_delivery')continue;
      const key=dispatch?p.window_key??'dispatch':'delivery';
      const action=String(p.action).replace(/^ACTION_/,'').toUpperCase();
      if(action==='DOWN'||action==='0')open.set(key,{a:at,coords:[],layer,line,window:p.window_key});
      const seq=open.get(key);
      if(!seq)continue;
      if(Number.isFinite(p.x)&&Number.isFinite(p.y))seq.coords.push([at,p.x,p.y]);
      if(action==='MOVE'||action==='2')seq.move??=at;
      else if(action!=='DOWN'&&action!=='0'){
        open.delete(key);
        if(!['UP','1'].includes(action)||dispatch&&interrupted(seq.a,at,p.window_key)){
          blocked.push([seq.a,at]);
          continue;
        }
        if(measuredNear(seq.a,at,layer))continue;
        const first=seq.coords[0],last=seq.coords.at(-1);
        // An action-only dispatch proves timing, not a tap target or direction.
        const drag=seq.coords.length>1?Math.hypot(last[1]-first[1],last[2]-first[2])>=12:seq.move!=null;
        const hint={...seq,b:at,type:!first?'input':drag?'drag':'tap',basis:dispatch?'dispatch':'delivery'};
        if(!first&&!drag)hint.illustration=0;
        // The receiver and dispatcher can report the same gesture.
        const lastHint=gestureHints.at(-1)?.[1];
        if(lastHint&&lastHint.b>seq.a&&lastHint.basis!==hint.basis){
          if(lastHint.coords.length>hint.coords.length||lastHint.coords.length===hint.coords.length&&!dispatch)continue;
          gestureHints.pop();
        }
        gestureHints.push([seq.a,hint]);
      }
    }
    for(const a of actions){
      if(!['ACE_CLICK','ACE_FLING','GESTURE_TO_RECENTS','APP_SWIPER_SCROLL'].includes(a.scene)||
         measuredNear(a.at,a.at,a.layer)||gestureHints.some(([,g])=>g.type!=='input'&&g.layer===a.layer&&a.at>=g.a-120000&&a.at<=g.b+120000))continue;
      if(a.scope==='owner'&&coveredAt(a.at))continue;
      gestureHints.push([a.at,{a:a.at,b:a.at+(a.duration||240000),type:a.scene==='ACE_CLICK'?'tap':'drag',
        basis:a.scene,layer:a.layer,line:a.line,coords:[]}]);
    }
    gestureHints.sort((a,b)=>a[0]-b[0]);
    const scrolls=signals.filter(e=>local(e)&&!coveredAt(e[0])&&(e[1]==='scroll'||e[1]==='scroll_by'||
      (e[1]==='system_interaction'&&e[5].scene==='ACE_FLING')||
      (e[1]==='animation_start'&&e[5].scene==='APP_LIST_FLING')||
      (e[1]==='system_interaction'&&e[5].scene==='SETTINGS_PAGE_SCROLL')));
    // Scene markers select the system interaction. A slow upward drag alone
    // must never turn a home gesture or an app scroll into a task switch.
    // Only a confirmed task switch survives a cut. Do not replay the entry
    // animation or the previous finger, or assume which card is being cleared.
    const tasks=start==null&&device?.recent?[{...device.recent,end:Infinity}]:[];
    for(const [at,kind,,,layer,params] of signals){
      if(raw.platform==='guest'&&layer!=='host')continue;
      if(kind!=='animation_start'&&kind!=='system_interaction')continue;
      const scene=params.scene||'';
      if(scene==='GESTURE_TO_RECENTS'||scene==='ENTER_RECENT'||scene==='LAUNCHER_APP_SWIPE_TO_RECENTS'){
        const current=tasks.findLast(q=>q.layer===layer&&q.end===Infinity);
        if(!current)tasks.push({at,layer,end:Infinity,confirmedAt:scene==='ENTER_RECENT'?at:Infinity});
        else if(scene==='ENTER_RECENT')current.confirmedAt=at;
      }else{
        const task=tasks.findLast(task=>task.layer===layer&&task.end===Infinity);
        if(!task)continue;
        if(scene==='CLEAR_1_RECENT_ANI'&&task.clear==null)task.clear=at;
        if(['GESTURE_TO_HOME','EXIT_RECENT','EXIT_RECENT_2_HOME_ANI','LAUNCHER_APP_LAUNCH_FROM_RECENT',
          'LAUNCHER_APP_LAUNCH_FROM_RECENTS','LAUNCHER_APP_LAUNCH_FROM_ICON','LAUNCHER_APP_CLOSE_TO_HOME',
          'LAUNCHER_APP_SWIPE_TO_HOME','LAUNCHER_APP_BACK_TO_HOME','OPEN_APP'].includes(scene)){
          task.end=at;
          task.toHome=scene.includes('HOME');
        }
      }
    }
    for(const task of tasks)if(task.toHome&&task.end!==Infinity)
      focus.push([task.end,true]);
    if(launch!=null&&start>launch)focus.push([start,false]);
    focus.sort((a,b)=>a[0]-b[0]);
    const drags=[];
    for(const c of contacts){
      if(!bounds||c===icon||c.coords.length<2)continue;
      const first=c.coords[0],last=c.coords.at(-1);
      if(Math.hypot(last[1]-first[1],last[2]-first[2])<12)continue;
      const near=at=>at>=c.a&&at<=c.b+120000;
      const complete=c.state==='complete';
      const task=complete&&first[2]-last[2]>Math.abs(first[1]-last[1])&&
        tasks.findLast(q=>q.layer===c.layer&&c.a<q.end&&(near(q.at)||near(q.clear)));
      const home=complete&&actions.some(a=>a.layer===c.layer&&near(a.at)&&
        ['GESTURE_TO_HOME','LAUNCHER_APP_SWIPE_TO_HOME'].includes(a.scene));
      const swiper=actions.find(a=>a.layer===c.layer&&near(a.at)&&a.scene==='APP_SWIPER_SCROLL');
      const desktop=swiper&&swiper.scope!=='owner'&&
        (focus[lastAt(focus,c.a)-1]?.[1]||c.b<=launch||desktopTrack&&desktopEvidence);
      const linked=complete&&!coveredAt(c.a)&&c.scope!=='context'&&(raw.platform!=='guest'||c.layer==='guest')&&
        (scrolls.some(e=>e[4]===c.layer&&near(e[0]))||ranges.some(e=>e[4]===c.layer&&near(e[0]))||
         swiper?.scope==='owner'||actions.some(a=>a.layer===c.layer&&near(a.at)&&a.scene==='ACE_PAN'));
      const type=task?(near(task.clear)?'dismiss':'recents'):home?'home':desktop&&complete?'desktop':linked?'content':'unbound';
      // A recognized two-finger gesture must not also scroll the list as two
      // independent swipes before recognition or after either contact ends.
      if(!task&&actions.some(a=>a.layer===c.layer&&a.at>=c.a&&a.at<=c.b&&
        (a.scene==='ACE_PINCH'||a.scene==='ACE_ROTATE')&&contacts.some(other=>
          other!==c&&other.layer===c.layer&&other.a<=a.at&&a.at<=other.b)))continue;
      c.type=type;
      const drag={...c,type};
      if(task){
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
    const offsets=[];
    let distance=0;
    for(const [at,kind,,,layer,p] of scrolls){
      if(kind!=='scroll_by'||!Number.isFinite(p.offset))continue;
      distance+=p.offset;
      offsets.push([at,distance*340/(bounds?.height||340)/46,p.node_id,layer]);
    }
    const travel=[];
    for(const [at,,,,layer,params] of scrolls){
      if(Number.isFinite(params.offset))continue;
      // A fling and its measured deltas describe one motion. Later independent
      // callbacks still drive their own burst, including after a zero offset.
      const nearby=offsets[lastAt(offsets,at+350000)-1];
      if(nearby&&nearby[0]>=at-350000)continue;
      const contact=contacts.findLast(c=>c.state==='complete'&&c.layer===layer&&c.a<=at&&at<=c.b+250000&&
        (!c.type||c.type==='content'));
      const hint=!contact&&gestureHints.findLast(([a,g])=>g.layer===layer&&g.type==='drag'&&
        g.coords.length>1&&a<=at&&at<=g.b+250000)?.[1];
      const first=(contact||hint)?.coords[0],last=(contact||hint)?.coords.at(-1);
      const dy=first?last[2]-first[2]:0;
      const direction=Math.abs(dy)>=12&&Math.abs(dy)>Math.abs(last[1]-first[1])?Math.sign(dy):0;
      const prev=travel.at(-1);
      if(prev&&at<=prev.end&&(at===prev.start||!direction||prev.direction===direction)){
        prev.end=at+350000;
      }else{
        if(prev)prev.end=Math.min(prev.end,at);
        travel.push({start:at,end:at+350000,base:prev?scrollPosition(prev,prev.end):0,direction});
      }
    }
    // Store card positions in the launcher's scrolling coordinate space.
    // A node first drawn during a swipe already includes the page translation.
    // Reconstruct the initial background from the first desktop transition,
    // never from a later swipe or a new card fading in. This is presentation
    // only: surfaceAt still reports no evidence before the first draw.
    const boundary=start!=null?Math.min(opened,primary?.[2][0][0]??Infinity):
      closingWindow?.[2].at(-1)[0]??-Infinity;
    const firstSwipe=actions.find(a=>a.scene==='APP_SWIPER_SCROLL')?.at??Infinity;
    const desktopPage=sameScreen?device.desktopPage:0;
    const desktopCards=widgets.map(surface=>{
      const [at,x,,,,alpha]=surface[2][0];
      const offset=desktopTrack?desktopOffset({display,desktopTrack,widgets,actions},at):0;
      const initial=alpha===1000&&at<=boundary&&at<firstSwipe;
      const prior=priorCards?.get(surface[1]);
      return {surface,left:x-offset*display.width,initial,prior};
    });
    const cards=new Map();
    if(display&&desktopEvidence){
      const dx=desktopTrack?desktopOffset({display,desktopTrack,widgets,actions},Infinity)*display.width:0;
      for(const {surface,left} of desktopCards){
        const sample=surface[2].at(-1),x=desktopTrack?left+dx:sample[1];
        if(sample[5]&&x<display.width&&x+sample[3]>0)
          cards.set(surface[1],[0,x,...sample.slice(2)]);
      }
      if(priorCards&&!desktopTrack){
        const updated=new Set(widgets.map(s=>s[1]));
        for(const [id,sample] of priorCards){
          if(updated.has(id))continue;
          desktopCards.push({surface:['card',id,[sample]],left:sample[1],initial:true});
          cards.set(id,sample);
        }
      }
    }
    // Timing-only list callbacks may use script directions only with an
    // unambiguous one-for-one match. Coordinates and measured ranges win.
    const span=(raw.end_ns-raw.start_ns)/1000;
    const plan=profile&&scrollPlan(text,span);
    const sign=i=>plan.steps[lastAt(plan.steps,i%plan.total)-1][1];
    const short=profile?.type==='short';
    if(plan&&!short&&!contacts.length&&!ranges.length&&travel.length===plan.total*plan.cycles){
      for(const [i,burst] of travel.entries()){
        burst.namedDirection=true;
        burst.direction=-sign(i);
        if(i)burst.base=scrollPosition(travel[i-1],travel[i-1].end);
      }
    }
    const indexed=travel.map(b=>[b.start,b]);
    const swipes=[];
    let base=0;
    for(const drag of drags){
      if(drag.type!=='content'||drag.a<swipes.at(-1)?.[1].b)continue;
      const measured=offsets[lastAt(offsets,drag.b+120000)-1];
      if(measured&&measured[0]>=drag.a)continue;
      const first=drag.coords[0],last=drag.coords.at(-1);
      const dy=first[2]-last[2];
      if(Math.abs(dy)<=Math.abs(first[1]-last[1]))continue;
      const {a,b}=drag;
      const at=us=>{
        const burst=indexed[lastAt(indexed,us)-1]?.[1];
        return burst?scrollPosition(burst,us):0;
      };
      const begin=at(a),height=bounds.height;
      const step=Math.abs(dy)>=height*.15?Math.sign(dy):0;
      swipes.push([a,{...drag,base,begin,height,step}]);
      base+=dy/height*340/46+begin-at(b);
    }
    // A list without scroll callbacks may use a vertical operation plan.
    const listTurns=!!plan&&!short&&!offsets.length&&!contacts.length&&!ranges.length&&!travel.length;
    let turns=[];
    if(short||listTurns){
      const sequences=[];
      for(const [a,g] of gestureHints){
        if(g.basis!=='dispatch'&&g.basis!=='delivery')continue;
        if(g.coords.length<2){
          if(g.move!=null&&g.b>a)sequences.push([a,{a,b:g.b,move:g.move,layer:g.layer,step:1,simulated:true,hint:g}]);
          else blocked.push([a,g.b]);
          continue;
        }
        const first=g.coords[0],last=g.coords.at(-1);
        const dy=first[2]-last[2];
        if(g.type!=='drag'||Math.abs(dy)<=Math.abs(last[1]-first[1]))blocked.push([a,g.b]);
        else{
          const height=bounds?.height;
          const step=height&&Math.abs(dy)<height*.15?0:Math.sign(dy);
          sequences.push([a,{...g,coords:height?g.coords:undefined,height,step,move:g.coords[1][0]}]);
        }
      }
      sequences.sort((x,y)=>x[0]-y[0]);
      const overlaps=(events,a,b)=>events[lastAt(events,b)-1]?.[0]>=a;
      if(raw.platform==='guest'&&bounds)for(const c of drags){
        if(c.layer!=='host'||c.type!=='unbound'||c.state!=='complete')continue;
        const {a,b,coords}=c,first=coords[0],last=coords.at(-1);
        const dy=first[2]-last[2];
        if(Math.abs(dy)<=Math.abs(first[1]-last[1])||focus[lastAt(focus,a)-1]?.[1]||
           !overlaps(scrolls,a,b+120000)&&!overlaps(delivery,a,b)&&
           !sequences.some(([,seq])=>seq.a<b&&seq.b>a&&seq.move<=b+120000))continue;
        if(contacts.some(other=>other.coords!==coords&&other.a<b&&other.b>a)||
           blocked.some(([start,end])=>start<b&&end>a))continue;
        const height=bounds.height;
        turns.push([a,{a,b,coords,height,step:Math.abs(dy)>=height*.15?Math.sign(dy):0,host:true}]);
      }
      turns.push(...swipes);
      // Action-only sequences supply timing. A measured
      // contact wins, including a horizontal swipe, a cancellation or Home.
      let lastEnd=-Infinity,contactIndex=0;
      for(const [a,seq] of sequences){
        while(contactIndex<contacts.length&&contacts[contactIndex].b<a)contactIndex++;
        if(a<lastEnd||contacts[contactIndex]?.a<=seq.b||focus[lastAt(focus,a)-1]?.[1]||
           blocked.some(([start,end])=>start<seq.b&&end>a))continue;
        turns.push([a,seq]);lastEnd=seq.b;
      }
      // One turn per scroll burst without a bound contact. Do not add a
      // second turn for inertia, or turn a horizontal/system gesture upward.
      let cursor=0;
      for(const burst of travel){
        const {start:a,end:b}=burst;
        while(cursor<contacts.length&&contacts[cursor].b+250000<a)cursor++;
        if(contacts[cursor]?.a<=b||b<=a||
           sequences.some(([,seq])=>seq.a<b&&seq.b+250000>=a))continue;
        turns.push([a,{a,b,step:-(burst.direction||-1),simulated:true}]);
      }
      turns.sort((x,y)=>x[0]-y[0]);
      // Resolve direction only. Never stretch measured gestures across the
      // operation, or match a partial sequence to a guessed script ordinal.
      if(plan&&(turns.length===plan.total*plan.cycles||listTurns&&plan.steps.length===1)&&
         turns.every(([,turn],i)=>turn.simulated||turn.step===sign(i))){
        for(const [i,[,turn]] of turns.entries())if(turn.simulated){
          turn.step=sign(i);
          turn.namedDirection=true;
        }
      }else if(listTurns)turns=turns.filter(([,turn])=>!turn.simulated);
      let index=0;
      for(const [,turn] of turns){
        turn.index=index;index+=turn.step;
        if(turn.hint&&!turn.hint.coords.length)turn.hint.illustration=turn.step;
      }
    }
    const motion={travel:indexed,swipes,turns,plan,listTurns,offsets};
    const context=!checkpoint&&start==null&&raw.page_context?.map(([at,k,l,p,n])=>[at,k,'',null,l,p,'owner',n]);
    const {steps:pages,page,pending,stopped,loading,clues,offset}=pageHistory(context?.length?context.concat(signals):signals,
      raw.platform,start==null?checkpoint:null,motion,span,coveredAt,start==null?priorPage:null);
    const openTask=tasks.findLast(q=>q.end===Infinity&&q.confirmedAt!==Infinity);
    const recent=openTask&&{layer:openTask.layer,at:openTask.at-span,confirmedAt:openTask.confirmedAt-span};
    modes.clear();
    for(const [key,action] of activeWindows){
      modes.set(key,action.rects?'WMS_FLOATING':action.scene);
      if(!action.rects)continue;
      const [view,id,points]=action.rects;
      activeWindows.set(key,{...action,rects:[view,id,[[0,...points.at(-1).slice(1)]]]});
    }
    const nextDevice={foreground:foreground.at(-1)?.[1],lastForeground:foreground.at(-1)?.[2],desktop:focus.at(-1)?.[1],recent,cards,width:display?.width,height:display?.height,
      desktopPage:desktopPage+(desktopTrack?.side||0)};
    const systemLaunch=systemOnly&&actions.find(a=>a.kind!=='surface_focus'&&
      (raw.platform!=='guest'||a.layer==='host')&&
      (a===iconLaunch||
       ['LAUNCHER_APP_LAUNCH_FROM_RECENT','LAUNCHER_APP_LAUNCH_FROM_RECENTS'].includes(a.scene)));
    // A single expanding surface can drive geometry, never the app identity.
    const expanding=systemLaunch&&surfaces.filter(s=>{
      const first=s[2][0],last=s[2].at(-1);
      if(systemLaunch.view==='icon'&&first[0]<systemLaunch.at)return false;
      return first[0]<=systemLaunch.at+500000&&last[0]>=systemLaunch.at&&first[3]<last[3]&&
        last[3]===display.width&&last[4]===display.height&&last[5]>0;
    });
    const systemWindow=expanding?.length===1?expanding[0]:null;
    // Keep the task deck up until the first draw of the entering window.
    const exit=systemWindow&&systemLaunch.view==='cards'&&tasks.find(q=>q.layer===systemLaunch.layer&&q.end===systemLaunch.at);
    if(exit)exit.visibleUntil=Math.max(exit.end,systemWindow[2][0][0]);
    const compose=signals.find(e=>local(e)&&e[1]==='compose')?.[0];
    const removed=signals.find(e=>e[1]==='starting_window_remove'&&e[0]>=start&&(!entry||e[4]===entry[4]))?.[0];
    const media=(raw.media_tracks||[]).slice().sort((a,b)=>a[2][0][0]-b[2][0][0]);
    return {platform:raw.platform,points,signals,clues,gestureHints,geometry:nodeTimeline(raw,coveredAt),discontinuous:op.discontinuous,foreground,coveredAt:foreground.length?coveredAt:null,drawWaits,actions,panels,pages,media,compose,removed,display,skipOpeningUntil,surfaces,widgets,desktopCards,desktopTrack,primary,closingWindow,contacts,slots,bounds,travel,drags,tasks,focus,systemOnly,systemLaunch,systemWindow,desktopPage,motion,sessions:[...sessions.values()],checkpoint:{page,loading,pending,stopped,offset,modes,windows:activeWindows,device:nextDevice},inferred,transforms:windowMotion,launch,start,ready,icon,inputs,openingMotion,opened,ranges,lists,scrolls,overlays};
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
  // The recognizer supplies the gesture class, not the zoom factor.
  // Measure relative motion only while both fingers are sampled on its layer.
  function twoFingerPose(visual,t){
    if(!visual.bounds||visual.contacts.length<2)return;
    const pair=visual.contacts.filter(c=>c.a<=t&&t<=c.b);
    if(pair.length!==2||pair[0].layer!==pair[1].layer||pair[0].layer==='host')return;
    const start=Math.max(pair[0].a,pair[1].a);
    const gesture=visual.actions.findLast(a=>a.at>=start&&a.at<=t&&a.layer===pair[0].layer&&
      (a.scene==='ACE_PINCH'||a.scene==='ACE_ROTATE'));
    if(!gesture)return;
    const [[x,y],[u,v]]=pair.map(c=>fingerPosition(c,start));
    const [[a,b],[c,d]]=pair.map(contact=>fingerPosition(contact,t));
    const distance=Math.hypot(u-x,v-y);
    if(!distance)return;
    const origin=(x+u)*50/visual.bounds.width+'% '+(y+v)*50/visual.bounds.height+'%';
    const transform=gesture.scene==='ACE_PINCH'?'scale('+Math.hypot(c-a,d-b)/distance+')':
      'rotate('+(Math.atan2(d-b,c-a)-Math.atan2(v-y,u-x))+'rad)';
    const dx=(a+c-x-u)*50/visual.bounds.width,dy=(b+d-y-v)*50/visual.bounds.height;
    return {origin,transform:dx||dy?'translate('+dx+'%,'+dy+'%) '+transform:transform};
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
    return t<=c.b?(t-c.a>=500000?'持续按住':'手指按下'):c.state==='complete'?'手指抬起':c.state==='cancelled'?'触摸取消':'触摸记录中断';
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
      if(visual?.launch!=null)add('launch:'+visual.platform,visual.launch,'图标启动');
      // Use actual callback completion, never an estimated end of the animation.
      if(visual?.launch!=null&&visual.ready!=null){
        const first=track.completions?.find(([at])=>at>=visual.ready);
        if(first)add('draw:'+visual.platform,first[0],'首个内容回调完成');
      }
      for(const c of visual?.contacts||[]){
        if(c.state!=='complete'||!visual.bounds)continue;
        const a=c.coords[0],b=c.coords.at(-1),dx=b[1]-a[1],dy=b[2]-a[2];
        const move=Math.max(Math.abs(dx),Math.abs(dy))>=12;
        if(c.coords.length<2&&c!==visual.icon)continue;
        const label=move?gestureLabel(c,c.b).replace('触点向','向').replace('移动','滑动'):c.b-c.a>=500000?'按住':'点按';
        const key=c===visual.icon?'icon':label+':'+Math.floor(a[1]*3/visual.bounds.width)+':'+Math.floor(a[2]*3/visual.bounds.height);
        add(c.layer+':'+key,c.a,label);
        // Equal input intervals must not drift when a later route is slower.
        // Require the same layer, direction, start/end cells and both timestamps.
        if(move&&c.b>c.a){
          const matching=[c.layer,key,Math.floor(b[1]*3/visual.bounds.width),
            Math.floor(b[2]*3/visual.bounds.height),c.a,c.b].join(':');
          add(matching+':down',c.a,label);
          add(matching+':up',c.b,label+'结束');
        }
      }
      let buffer=false;
      for(const [at,kind,,,layer,params,scope] of visual?.signals||track.events||[]){
        if(scope==='context'||at<0)continue;
        const key=[layer,kind,params?.component||''].join(':');
        if(scope==='owner'&&(kind==='modal_visible'||kind==='modal_removed')){
          add(key,at,pointTitles[kind]);
        }else if(scope==='owner'&&params?.component&&['router_page','router_main','nav_destination'].includes(kind)){
          add([key,params.from||'',params.route_key||'',params.from_key||''].join(':'),at,'页面切换');
        }else if(kind==='buffer_available'&&!buffer){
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
    // Merge coincident markers, then exclude both ends of any crossing.
    pairs.sort((x,y)=>x.a-y.a||x.b-y.b);
    const unique=pairs.filter((p,i)=>!i||p.a!==pairs[i-1].a||p.b!==pairs[i-1].b);
    const after=[];
    let min=Infinity,max=-Infinity;
    for(let i=unique.length-1;i>=0;i--){
      after[i]=min;
      min=Math.min(min,unique[i].b);
    }
    const anchors=unique.filter(({a,b},i)=>{
      const valid=b>max&&b<after[i]&&a!==unique[i-1]?.a&&a!==unique[i+1]?.a;
      max=Math.max(max,b);
      return valid;
    });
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
    let lo=0,i=anchors.length;
    while(lo<i){
      const mid=(lo+i)>>>1;
      if(anchors[mid][from]>time)i=mid;
      else lo=mid+1;
    }
    const p=anchors[Math.max(0,i-1)];
    if(!i||i===anchors.length)return time-p[from]+p[to];
    const q=anchors[i];
    return Math.round(p[to]+(time-p[from])*(q[to]-p[to])/(q[from]-p[from]));
  }
  function screenClock(track,t){
    // Fingers and system transitions stay on the input clock while app content stalls.
    const gap=track.holds?.findLast(h=>h.from<=t&&t<h.to);
    const at=gap?gap.from-1:t;
    const i=lastAt(track.completions||[],at);
    let content=i?track.completions[i-1][0]:track.completions?.length?Math.min(at,-1):at;
    // The old window can complete frames after resume. Keep its page until
    // the first draw of the resumed Activity, only when that draw is known.
    const waits=track.visual?.drawWaits;
    const wait=waits?.length&&waits[lastAt(waits,content)-1];
    const pendingDraw=!!wait&&content<wait[1];
    if(pendingDraw)content=wait[0]-1;
    // A completed callback bounds the estimate. It cannot show a finger
    // position reached after its input phase. This is not a present fence.
    const motionAt=i&&!pendingDraw?track.completions[i-1][1]??content:content;
    return {at,content,motionAt,gap,pendingDraw};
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
  // Compare only the physical clocks bound by the analysis. Step-only playback
  // and an alternate producer must not inherit another track's comparison.
  function pageComparison(op,peer){
    if(!peer||op.stepOnly||peer.stepOnly)return;
    const [target,baseline]=op.run.side==='target'?[op.raw,peer.raw]:[peer.raw,op.raw];
    const comparison=target?.page_comparison;
    if(!comparison||!target.page_evidence||!baseline?.page_evidence)return;
    if(['source_id','thread_id','start_ns','end_ns'].every(k=>comparison.peer[k]===baseline[k]))
      return comparison;
  }
  function transitionTitle(step,name){
    const action={first:'首次记录',switch:'切换',revisit:'再次出现',resume:'恢复',repeat:'重复记录',recreate:'同名重新创建'}[step.kind];
    const origin=step.basis==='pause'?step.from+' 暂停或停止后，':step.basis==='previous'?'上次记录 '+step.from+'，':'';
    const destination=step.basis==='explicit'&&step.from?step.from+' → '+name:name;
    const activation={create:'创建',restart:'重新启动',start:'启动'}[step.activation];
    return [origin+action+' '+destination,activation].filter(Boolean).join(' · ');
  }
  function illustratedPage(profile,observed){
    // A category poster is not evidence of video playback. Only measured
    // output advances the video. Keep routed panels and other media intact.
    const route=observed?.component?.split(/[./]/).at(-1);
    if(observed?.kind==='list'&&!observed.feature&&!observed.source&&!observed.search&&
       pageComponent(route||observed.componentHint||'')&&!artwork.panelFor(profile,observed.component)&&
       !liveRoute(route)&&
       !(profile?.type==='short'&&/^(?:Main|Home)(?:Activity|Page)$/.test(route)))
      return {...observed,kind:'neutral'};
    if(profile?.type==='short'&&liveRoute(route)&&
       ['list','feed','video'].includes(observed.kind))return {...observed,kind:'video',live:true,poster:!observed.source};
    // An inflated child (photos, messages, etc.) can belong to the current
    // feed. Retain its evidence, but do not promote it to a full-screen route.
    const childOnly=observed?.feature&&observed.feature!==observed.component&&
      !observed.source&&!observed.heldFrame;
    if(profile?.type==='short'&&(!observed||observed.kind==='list'||childOnly)&&
       !observed?.search&&!artwork.panelFor(profile,observed?.component))
      return {...observed,kind:'video',poster:true};
    const fallback=['gallery','map'].includes(profile?.type)?profile.type:'list';
    if(!observed)return profile?.shortcuts?{kind:fallback}:null;
    return observed.kind==='list'&&!observed.feature&&fallback!=='list'?
      {...observed,kind:fallback}:observed;
  }
  function viewportAt(visual,t,recent){
    // A task card can slide in from either edge before the callback.
    const next=!recent&&visual.tasks.find(q=>q.begin>t);
    if(recent||next){
      const visible=visual.surfaces.filter(s=>{
        if(s[0]!=='candidate'||!surfaceAt(s,t))return false;
        if(recent)return true;
        const [,x,,w]=s[2][0];
        return (x+w<=0||x>=visual.display.width)&&surfaceAt(s,next.begin);
      });
      if(visible.length===1)return visible[0];
    }
    return visual.primary;
  }
  // Resolve the display once per sampled instant. Renderers only apply this
  // decision. A measured rectangle cannot grant focus or revive a closed app.
  function phoneStateAt(track,t){
    const history=track.visual?.foreground;
    const observation=history?.[lastAt(history,t)-1];
    const active=observation?.[1];
    const primaryPackage=track.package;
    const peer=active?.package&&!active.reference&&track.peers?.get(active.package);
    const unbound=!!(active?.package&&!active.reference&&!peer&&primaryPackage&&primaryPackage!==active.package);
    if(peer)track=peer;
    const v=track.visual;
    const {content,motionAt,at,gap,pendingDraw}=screenClock(track,t);
    const life=track.life[lastAt(track.life,at)-1];
    const recent=v?.tasks.findLast(q=>q.begin<=t&&t<(q.visibleUntil??q.end));
    const focus=v?.focus[lastAt(v.focus,t)-1];
    const returning=!recent&&v?.tasks.findLast(q=>q.toHome&&q.end<=t&&t<q.end+180000&&
      !(focus?.[0]>q.end&&!focus[1])&&!(v.launch>=q.end&&v.launch<=t));
    const before=t<v?.desktopUntil||(v?.launch!=null||v?.launchHint)&&t<v.start;
    const desktop=!recent&&(before||!!focus?.[1]||t>=v?.homeHint);
    const unknownTask=!recent&&!desktop&&v?.systemLaunch?.at<=t;
    const waiting=!!(v?.media.length&&!v.signals.length&&!v.contacts.length&&
      v.script?.[0]?.[0]!==-Infinity&&!v.pages[0]?.[1]?.inherited&&
      t<v.media[0][2][0][0]&&/^(preview_candidate|preview_output|video_output|video_render)$/.test(v.media[0][0]));
    const awaitingDraw=v?.start!=null&&
      (pendingDraw&&!pageAt(v,content)||content<v.start&&track.completions.length&&track.completions.at(-1)[0]>=v.start);
    const splash=!recent&&!desktop&&(unknownTask||!!waiting||!!awaitingDraw||
      (v?.start!=null&&at<Math.max(v.ready??0,v.opened)));
    const pageState=mediaAt(v,pendingDraw?content:gap?.display?at:t,content,
      pendingDraw?track.life[lastAt(track.life,content)-1]:life);
    const closed=life&&['ability_stop','performStop','stop'].includes(life[1])&&
      !track.handoffs.has(life)&&(!life[5]?.component||!pageState?.component||life[5].component===pageState.component);
    const background=!recent&&(closed||['ability_pause','pause','performPause'].includes(life?.[1]));
    // A component stop without any destination is not proof of home.
    const leave=!recent&&closed&&v?.launch!=null&&life[0]>=v.launch?Math.min(1,(at-life[0])/210000):0;
    const viewport=v?.display&&(viewportAt(v,t,recent)||v.closingWindow||(!recent&&v.systemWindow));
    const first=v?.primary?.[2][0];
    const pending=first&&v.start!=null&&t>=v.start&&t<first[0]&&first[0]<=v.opened&&first[5]<1000;
    const removed=recent?.removesApp&&t>=recent.exit;
    const windows=[];
    let primary;
    if(v?.display&&!before&&!pending){
      for(const [i,surface] of v.surfaces.entries()){
        if(!recent&&surface!==viewport)continue;
        if(surface===viewport&&(removed||leave===1||(!recent&&surface===v.primary&&t<v.skipOpeningUntil)))continue;
        const rect=motionRect(surface,t);
        if(!rect)continue;
        const [stamp,x,y,w,h,alpha]=rect;
        if(x>=v.display.width||y>=v.display.height||x+w<=0||y+h<=0)continue;
        // Only a measured closing transition may remain over the launcher.
        if(desktop&&surface!==v.closingWindow)continue;
        const tail=rect===surface[2].at(-1)&&alpha<1000?1-(t-stamp)/100000:1;
        const draw={i,rect,opacity:alpha/1000*tail};
        if(surface===viewport)primary=draw;
        windows.push(draw);
      }
    }
    const taskPlaceholder=recent&&!primary&&(windows.length||v.systemOnly||
      v.primary&&t>v.primary[2].at(-1)[0]+100000);
    const page=!removed&&!pending&&!taskPlaceholder&&leave<1&&(!desktop||!!primary)&&
      !(v?.systemWindow&&t<v.systemWindow[2][0][0]&&!recent);
    const home=desktop||v?.launch!=null||!!v?.launchHint||!!pending||!!(primary&&viewport===v.closingWindow)||
      (!recent&&v?.systemLaunch?.view==='icon');
    const latest=v?.actions.findLast(a=>a.at<=t);
    const cue=latest&&t<latest.until&&latest.scene!=='SCBDesktop'?latest.label:'';
    let panel=v?.panels[lastAt(v.panels,t)-1]?.[1];
    if(!panel?.view||recent||t>=panel.until||
       panel.view==='home'||(desktop&&panel.view==='bounce')||
       (panel.view==='cards'&&(unknownTask||returning))||
       (panel.view==='icon'&&(v.start!=null||panel===v.systemLaunch))||
       (panel.scope==='owner'&&desktop&&panel.at<focus?.[0]))panel=undefined;
    const measured=panel?.rects&&v.display&&(motionRect(panel.rects,t)||
      panel.rects[2][lastAt(panel.rects[2],t)-1]);
    if(panel?.rects&&!measured)panel=undefined;
    const floating=[];
    if(v&&!recent&&!desktop&&!splash&&!closed)for(const history of v.sessions){
      const action=history[lastAt(history,t)-1]?.[1];
      if(!action?.view)continue;
      const rect=action.rects&&v.display&&(motionRect(action.rects,t)||action.rects[2][lastAt(action.rects[2],t)-1]);
      if(action.rects&&!rect)continue;
      floating.push({panel:{...action,until:Infinity},measured:rect});
    }
    const visible=page&&!splash&&!recent&&!background;
    const miniStep=visible&&v?.mini?v.mini[lastAt(v.mini,content)-1]:undefined;
    const script=visible&&v?.script?v.script[lastAt(v.script,content)-1]?.[1]:undefined;
    const mini=miniStep?.[1];
    const foreground=recent&&t>=recent.confirmedAt?{name:'多任务',layer:recent.layer}:active;
    return {content,motionAt,at,gap,life,foreground,lastForeground:foreground?undefined:observation?.[2],displayTrack:track,unbound,
      pageState:unbound?undefined:pageState,mini:unbound?undefined:mini,miniStep,script:unbound?undefined:script,
      background,leave,desktop,home,page,splash,waiting,unknownTask,
      recent,returning,viewport,windows,primary,panel,measured,cue,floating};
  }
  function applicationBadge(phone,t){
    const {foreground:front,lastForeground:prior,displayTrack:track}=phone;
    if(phone.recent&&t>=phone.recent.at&&t<phone.recent.confirmedAt&&!front?.package)
      return {text:'系统场景：多任务',title:'最近任务切换动效，尚未确认进入多任务',known:false};
    if(front){
      const guest=front.guest;
      const text=guest?'宿主：'+front.name+' · 客体：'+(artwork.lookup(guest.package)?.name||guest.package):
        '当前前台：'+front.name+(front.reference?'（沿用）':front.layer==='guest'?'（客体）':'');
      const title=front.reference?'同一执行的上一操作记录 · 本段未重新确认焦点':
        [front.package,layers[front.layer],front.prior?'沿用同录制中先前已确认的焦点':'',
          front.focusLine?'焦点行 '+front.focusLine:'',front.line?'Trace 行 '+front.line:'',
          guest&&'客体焦点 '+guest.package+(guest.line?' · Trace 行 '+guest.line:'')].filter(Boolean).join(' · ');
      return {text,title,known:!front.reference};
    }
    if(track.visual?.systemOnly&&track.visual.actions.length){
      const action=track.visual.actions.findLast(a=>a.at<=t&&a.at>=0);
      const label=action?.view==='home'?'桌面':action?.view==='cards'?'多任务':action?.label;
      return {text:'系统场景：'+(label||'系统交互'),known:false,
        title:[layers[action?.layer],action?.label,action?.line&&'Trace 行 '+action.line,'无应用绘制轨道'].filter(Boolean).join(' · ')};
    }
    if(prior)return {text:'当前前台：'+(prior.lost||prior.switching?'切换中 · 原'+prior.name:prior.name+'（沿用）'),
      title:prior.lost?'已失焦，等待下一窗口获焦':prior.switching?'系统切换中，尚未确认新窗口':'尚未确认新的前台，保留上次观测',known:false};
    const app=track.replayApp;
    if(!app&&track.raw?.platform==='guest'&&!track.package)
      return {text:'客体应用未识别',title:'缺少可唯一对应的客体进程、恢复组件或输入焦点证据',known:false};
    const input=app?.input?.[0]<=t?app.input:undefined;
    if(!app||!track.frames.length&&!input)return {text:'当前前台：未确认',title:'未记录可确认前台应用的焦点证据',known:false};
    const source=!track.package?'报告应用':input?'本步输入':track.completions[0][0]<=t?'绘制应用':'回放应用';
    return {text:source+'：'+app.name+(track.raw?.platform==='guest'?'（客体）':''),
      title:[app.id,layers[track.raw?.platform],input&&pointTitles[input[1]],input?.[7]&&'Trace 行 '+input[7],
        '本步回放轨道，未确认前台焦点'].filter(Boolean).join(' · '),known:false};
  }
  function paintPhone(screen,track,t,event,phone){
    const visual=track.visual;
    const page=screen.querySelector('.replay-page');
    const dt=event?t-event[0]:Infinity;
    const motion=event?.[2]?.match(/^DispatchTouchEvent:(up|down|left|right)/)?.[1];
    const dx=motion==='left'?-1:motion==='right'?1:0,dy=motion==='up'?-1:motion==='down'?1:0;
    const delta=Math.min(1,dt/320000);
    const touches=visual?.slots.map(s=>s[lastAt(s,t)-1]?.[1])||[];
    const active=touches.filter(c=>c&&t<=c.b+135000).sort((a,b)=>b.a-a.a);
    const {recent,returning,life,at,content,motionAt,gap,waiting,unknownTask,leave,pageState:observedPage}=phone;
    const holding=recent?.recents?.hold!=null&&t<recent.recents.b;
    const deck=screen.querySelector('.replay-tasks');
    deck.hidden=!recent&&!returning;
    if(returning){
      deck.style.opacity=1-(t-returning.end)/180000;
      deck.querySelector('b').style.opacity=deck.querySelector('span').style.opacity=1;
      deck.querySelector('i').hidden=false;
    }
    const hint=visual?.gestureHints[lastAt(visual.gestureHints,t)-1]?.[1];
    const showHint=hint&&t<hint.b+(hint.type==='input'?350000:135000)&&!active.length;
    const ghost=screen.parentElement.querySelector('.replay-inferred');
    const hasPosition=showHint&&hint.coords[0]?.[0]<=t;
    const illustrated=showHint&&hint.illustration!=null&&!recent&&!phone.desktop;
    ghost.hidden=!illustrated&&(!hasPosition||!visual.bounds);
    if(illustrated){
      const progress=hint.move==null||t<=hint.move?0:t>=hint.b?1:(t-hint.move)/(hint.b-hint.move);
      ghost.style.left='50%';
      ghost.style.top=(hint.illustration?50+hint.illustration*(24-48*progress):50)+'%';
      ghost.title='按输入时序示意 · 实际位置未知';
    }else if(!ghost.hidden){
      const [x,y]=fingerPosition(hint,t);
      ghost.style.left=x*100/visual.bounds.width+'%';
      ghost.style.top=y*100/visual.bounds.height+'%';
      ghost.title=(hint.basis==='delivery'?'接收':'派发')+'坐标示意 · Trace 行 '+hint.line;
    }
    const dots=screen.parentElement.querySelectorAll('.replay-touch');
    for(const [i,dot] of dots.entries()){
      const point=active[i];
      dot.hidden=!point||!visual.bounds;
      if(dot.hidden)continue;
      const [x,y]=fingerPosition(point,t);
      dot.style.left=(x/visual.bounds.width*100)+'%';
      dot.style.top=(y/visual.bounds.height*100)+'%';
      const lift=Math.max(0,(point.a-t)/100000,(t-point.b)/135000);
      dot.style.opacity=1-lift;
      dot.style.transform='translateY('+(-12*lift)+'px) scale('+(1+lift*.18)+')';
      dot.classList.toggle('pressed',t>=point.a&&t<=point.b);
      const held=holding&&point.coords===recent.recents.coords;
      dot.classList.toggle('holding',held);
      if(held)dot.style.setProperty('--held',360*(t-recent.begin)/(recent.recents.b-recent.begin)+'deg');
    }
    for(const svg of screen.parentElement.querySelectorAll('.replay-trail')){
      const contact=touches[svg.dataset.contact];
      const trail=contact&&contact.coords.length>1&&touchTrail(contact,visual.bounds,t);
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
    const identity=page.querySelector('.replay-page-identity');
    // Launcher control updates belong to the desktop behind a closing
    // unowned window. They must not replace its contents mid-transition.
    const placeholder=visual?.closingWindow&&!visual.primary&&!visual.profile&&t<=visual.closingWindow[2].at(-1)[0]+100000&&
      !observedPage?.source&&!observedPage?.audio;
    // Existing layout hints control motion only, never the page title.
    const script=phone.script;
    let state;
    if(placeholder)state={kind:'list'};
    else if(script&&!observedPage?.modal&&(!observedPage?.source||script.kind==='video'&&observedPage.kind==='video')){
      state={...observedPage,kind:script.kind||'music',script,live:script.view==='直播间',
        poster:script.kind==='video'&&!observedPage?.source,search:false,tabs:false};
    }else if(phone.mini&&(!observedPage?.source||observedPage.kind==='web')&&!observedPage?.modal){
      state={...observedPage,kind:'list',mini:phone.mini,search:false,tabs:false};
    }else state=illustratedPage(visual?.profile,observedPage);
    const captionLine=screen.closest('.replay-lane').querySelector('.replay-page-source');
    // Only a route on the displayed track can name the page. Keep operation
    // hints, control updates and the other version's layout out of this label.
    const component=placeholder?'':observedPage?.component||'';
    const pageName=component.split(/[./]/).at(-1);
    const basis=!pageName?'':observedPage.reference?'上步页面参考':observedPage.inherited?'延续上段':
      visual.platform==='guest'?'客体 Activity · 业务页未确认':
      visual.platform==='android'?'Activity · 业务页未确认':/View$/.test(pageName)?'导航组件名':'最近路由';
    const label=identity.querySelector('.replay-page-name');
    const text=pageName||'页面未确认';
    if(label.textContent!==text)label.textContent=text;
    if(label.title!==component)label.title=component;
    const source=identity.querySelector('.replay-page-basis');
    if(source.textContent!==basis)source.textContent=basis;
    const evidence=state?.feature!==state?.component&&state?.feature||state?.evidence;
    const output=state?.source||state?.audio||state?.embeddedWeb;
    const left=phone.desktop||recent||phone.background;
    const app=identity.querySelector('.replay-app-name').textContent;
    // Navigation may precede the first completed frame. Show the event in
    // the caption without advancing the app content clock during a stall.
    const pending=phone.splash&&!phone.unbound&&!placeholder&&pageAt(visual,t)?.component;
    const route=pending?pending.split(/[./]/).at(-1):pageName;
    const clue=visual?.clues[lastAt(visual.clues,t)-1]?.[1];
    const context=left?'离开前页面':pending?'启动期间记录':basis;
    captionLine.textContent=[app,route&&context,route,
      state?.modal?'模态页':null,state?.field!=null?'输入框焦点':null,
      output?mediaLabels[output.kind]+' × '+output.i:null,state?.embeddedWeb?'同期 WebView':null,
      state?.heldFrame?'无新画面点位，保留上一帧':null].filter(Boolean).join(' · ');
    if(clue&&!clue.confirmed&&clue.name!==route)
      captionLine.textContent=[captionLine.textContent,pointTitles[clue.event],clue.name].filter(Boolean).join(' · ');
    if(visual?.discontinuous)captionLine.textContent='上下文未知 · '+captionLine.textContent;
    if(visual?.scrollHint)captionLine.textContent+=' · 滑动按操作名示意';
    if(t<visual?.desktopUntil)captionLine.textContent='桌面阶段示意 · 等待应用绘制';
    if(t>=visual?.homeHint)captionLine.textContent='返回桌面 · 操作名示意';
    captionLine.title=state?[state.component,evidence,output?'线程 '+output.tid:null,(output?.line??state.line)!=null?'Trace 行 '+(output?.line??state.line):null,
      output?.request?'同期相机服务请求行 '+output.request+'，未确认会话归属':null].filter(Boolean).join(' · '):'';
    if(clue?.line!=null)captionLine.title+=' · '+pointTitles[clue.event]+' Trace 行 '+clue.line;
    const pause=screen.querySelector('.replay-pause');
    pause.hidden=!gap;
    if(gap)pause.textContent=(gap.display?'显示信号间隔':'模拟停顿')+' '+((t-gap.from)/1000).toFixed(0)+' ms';
    const card=page.querySelector('.replay-overlay');
    card.hidden=true;
    // Foreground callbacks describe content, not a new window animation.
    let zoom=1;
    let shift='';
    const home=screen.querySelector('.replay-home'),splash=screen.querySelector('.replay-splash');
    home.hidden=!phone.home;
    home.querySelector('strong').hidden=!visual?.launchHint&&(!visual?.icon||!visual?.bounds);
    page.style.opacity=String(1-leave);
    page.classList.toggle('background',!!phone.background);
    page.classList.toggle('in-tasks',!!recent);
    page.hidden=!phone.page;
    splash.hidden=!phone.splash;
    const caption=splash.querySelector('span');
    if(phone.splash)splash.querySelector('.replay-launch-route').textContent=pending?route:'';
    caption.textContent=unknownTask?(visual.systemLaunch.view==='icon'?'图标启动 · 缺少应用绘制帧':'从最近任务打开 · 应用未确认'):
      waiting?'等待首个画面点位':
      visual?.removed<=t||t>=visual?.opened?'等待应用内容信号':'启动窗口';
    if(visual){
      if(visual.homeHint!=null&&t>=visual.homeHint-220000&&t<visual.homeHint){
        const u=1-(visual.homeHint-t)/220000;
        home.hidden=false;
        zoom=1-.65*u;
        page.style.opacity=1-u*u;
      }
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
      if(visual.launch!=null||visual.launchHint){
        const icon=home.querySelector('strong'),coords=visual.icon?.coords[0];
        const x=coords&&visual.bounds?coords[1]/visual.bounds.width*100:38;
        const y=coords&&visual.bounds?coords[2]/visual.bounds.height*100:56;
        icon.style.left=x+'%';icon.style.top=y+'%';
        icon.classList.toggle('pressed',!!visual.icon&&t>=visual.icon.a&&t<=visual.icon.b);
        if(t>=visual.start&&t<visual.opened){
          page.style.opacity*=Math.min(1,(t-visual.start)/95000);
          const {scale,translate}=visual.openingMotion;
          const remaining=command=>Math.min(1,(visual.opened-t)/Math.max(1,visual.opened-(command?.[0]??visual.start)))**3;
          zoom=1- (1-(scale?.[2].from[0]??.13))*remaining(scale);
          const vx=coords||visual.launchHint&&!translate?x-50:translate&&visual.bounds?translate[2].from[0]/visual.bounds.width*100:0;
          const vy=coords||visual.launchHint&&!translate?y-50:translate&&visual.bounds?translate[2].from[1]/visual.bounds.height*100:0;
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
        }
      }
      const range=state?.range;
      const since=state?.since??-Infinity;
      const list=visual.lists[lastAt(visual.lists,content)-1];
      const burst=visual.travel.findLast(b=>b.start<=motionAt&&b.start>=since);
      const offsetIndex=lastAt(visual.motion.offsets,content)-1;
      const measured=visual.motion.offsets[offsetIndex]?.[0]>=since?visual.motion.offsets[offsetIndex]:null;
      const listMotion=state?.kind!=='map'&&(range||list?.[0]>=since||burst||measured);
      const overlay=visual.overlays[lastAt(visual.overlays,at)-1];
      // A widget update alone is insufficient to assert a dialog was shown.
      if(state?.modal){
        card.hidden=false;card.textContent='模态页';
      }else if(overlay&&overlay[1]==='performResume'&&life===overlay&&content>=overlay[0]){
        card.hidden=false;card.textContent=overlay[5].component.split('.').at(-1);
      }
      const pose=!state?.modal&&twoFingerPose(visual,motionAt);
      const drags=state?.modal?[]:visual.drags.filter(c=>c.type==='content'&&c.a>=since&&c.a<=motionAt&&!(pose&&motionAt<=c.b));
      const simulate=listMotion&&!range&&(!!burst||drags.length>0||visual.motion.listTurns||!!measured);
      const offset=pageOffset(visual,state,measured?content:motionAt);
      // The feed offset already includes the finger displacement, even
      // before the first scroll callback. Do not pan it a second time.
      const feed=state?.kind==='video'&&visual.profile?.type==='short'&&(!state.live||!!state.script);
      const anchor=range&&measured&&visual.motion.offsets[lastAt(visual.motion.offsets,state.rangeAt)-1];
      const position=range?(measured&&measured[0]>=state.rangeAt?measured[1]-(anchor?.[1]||0):0):offset.rows;
      let panX=0,panY=0;
      for(const drag of drags){
        const [x,y]=fingerPosition(drag,motionAt);
        const dx=(x-drag.coords[0][1])/visual.bounds.width;
        const dy=(y-drag.coords[0][2])/visual.bounds.height;
        if((!feed&&!simulate&&!measured)||Math.abs(dy)<Math.abs(dx)){
          const settle=Math.max(0,1-Math.max(0,motionAt-drag.b)/260000);
          panX+=dx*164*settle;panY+=dy*340*settle;
        }
      }
      identity.style.transformOrigin=pose?.origin||'';
      identity.style.transform=pose?.transform||'';
      if(!pose&&state?.mini){
        const remaining=Math.max(0,1-(content-phone.miniStep[0])/200000)**3;
        if(remaining)identity.style.transform=state.mini.view==='最近小程序'?
          'translateY('+(-24*remaining)+'%)':'translateX('+((phone.miniStep[3]?-1:1)*24*remaining)+'%)';
      }
      if(!pose&&(panX||panY))identity.style.transform+=' translate('+panX+'px,'+panY+'px)';
      const spring=visual.actions.findLast(a=>a.scene==='ACE_SPRING'&&a.at<=motionAt&&motionAt<a.until);
      if(spring&&!pose){
        const drag=drags.findLast(c=>c.layer===spring.layer&&Math.abs(c.b-spring.at)<200000);
        if(drag){
          const [x,y]=fingerPosition(drag,drag.b),u=(motionAt-spring.at)/(spring.until-spring.at);
          const k=13*Math.sin(2*Math.PI*u)*(1-u)**2;
          identity.style.transform='translate('+k*Math.sign(x-drag.coords[0][1])+'px,'+k*Math.sign(y-drag.coords[0][2])+'px)';
        }
      }
      // Slide the same white page through a full-height feed turn. A swipe
      // changes the content offset but cannot name a new destination.
      const fraction=feed?offset.clip-Math.floor(offset.clip):0;
      identity.classList.toggle('turning',!!fraction);
      identity.style.translate=fraction?'0 '+(-100*fraction)+'%':'';
      const indicator=page.querySelector('.replay-scroll-motion');
      let shiftY=-position*46;
      // The active range is an index, not a pixel measurement.
      if(range){
        const i=lastAt(visual.ranges,content)-1,prev=visual.ranges[i-1];
        const jump=visual.ranges[i]?.[5]===range&&prev&&range.parent_id===prev[5].parent_id?range.first-prev[5].first:0;
        shiftY+=Math.sign(jump)*36*Math.max(0,1-(content-(visual.ranges[i]?.[0]??content))/180000);
      }
      indicator.hidden=!!feed||!shiftY;
      indicator.style.backgroundPositionY=shiftY+'px';
    }else{
      identity.classList.remove('turning');
      identity.style.translate='';
      page.querySelector('.replay-scroll-motion').hidden=true;
      identity.style.transform='translate('+dx*delta*20+'px,'+dy*delta*42+'px)';
    }
    page.style.transform=shift+' scale('+(zoom*(1-.22*leave))+')';
    if(visual?.display)paintSurfaces(screen,visual,t,phone,page,deck,home);
    const observed=phone.windows.length;
    deck.querySelector('span').textContent=observed?'RS · '+observed+' 个窗口':'界面示意';
    const scrolling=scrollAt(visual,t);
    const turns=visual?.motion.turns;
    const turn=turns?.[lastAt(turns,t)-1]?.[1];
    const movement=scrolling&&visual.travel.findLast(b=>b.start<=t);
    const cue=screen.querySelector('.replay-action');
    const input=visual?.inputs[lastAt(visual.inputs,t)-1];
    cue.title=input&&t-input[0]<350000?[layers[input[4]],pointTitles[input[1]],input[5].component,
      input[5].event_id!=null?'事件 '+input[5].event_id:null,input[5].node_id!=null?'节点 '+input[5].node_id:null,
      'Trace 行 '+input[7]].filter(Boolean).join(' · '):'';
    const systemPanel=screen.querySelector('.replay-system:not(.replay-session)');
    const layersOnScreen=screen.getElementsByClassName('replay-session');
    for(let i=0;i<phone.floating.length;i++){
      if(i===layersOnScreen.length){
        const layer=document.createElement('div');
        layer.className='replay-system replay-session';
        layer.append(document.createElement('section'));
        systemPanel.before(layer);
      }
      paintInteraction(layersOnScreen[i],visual,t,phone.floating[i]);
    }
    for(let i=phone.floating.length;i<layersOnScreen.length;i++)layersOnScreen[i].hidden=true;
    const interaction=paintInteraction(systemPanel,visual,t,phone);
    const inferredLabel=!showHint?'':illustrated?
      (hint.illustration===0?'中心点击 · ':'')+'按输入时序示意 · 位置未知':
      hint.type==='input'?
      '按下'+(t>=hint.move?'→移动':'')+(t>=hint.b?'→抬起':'')+' · 位置未知':
      (hint.type==='tap'?'点击':'滑动')+'示意 · '+
      (hasPosition?(visual.bounds?hint.basis==='delivery'?'接收坐标':'派发坐标':'有坐标，缺少尺寸'):'位置未知');
    cue.textContent=holding?'上滑停顿 · '+Math.round((t-recent.begin)/1000)+' ms':
      recent&&t>=recent.at&&t<(recent.dismiss?.a??recent.clear??recent.end)?(t>=recent.confirmedAt?'已进入多任务':'多任务动效'):
      recent&&t>=recent.exit?'任务移除动效结束':
      recent&&recent.clear!=null&&t>=recent.clear&&t<recent.exit?'移除一张任务卡片':
      active.length&&active[0].type==='recents'?'上滑进入最近任务':
      active.length&&active[0].type==='dismiss'?'上滑移除任务卡片':
      active[0]?.type==='home'?'上滑回桌面':
      interaction?interaction:
      turn?.simulated&&t<=turn.b&&(visual.motion.listTurns||state?.kind==='video'&&!state.live)?
        (turn.namedDirection?(turn.step>0?'上滑':'下滑')+' · 方向按操作名示意':'方向未知 · 上滑示意'):
      visual?.scrollHint&&t>=0?'滑动时间与方向按操作名示意':
      turn?.host&&t<=turn.b&&state?.kind==='video'&&!state.live?'宿主滑动 · 画面联动示意':
      active.filter(c=>c.a<=t&&t<=c.b).length>1?'多指触摸':
      active.length?gestureLabel(active[0],t)+(active[0].type==='unbound'?' · 目标未知':''):
      visual?.launchHint&&t<visual.opened&&!visual.icon?'桌面启动示意':
      visual?.inferred&&t>=visual.start&&t<visual.opened?'启动 · 入口未确认':
      scrolling&&Number.isFinite(scrolling[5].offset)?'请求滚动 · '+scrolling[5].offset+'（位移示意）':
      scrolling?(scrolling[1]==='scroll_by'?'请求滚动':'列表滚动')+
        (movement?.namedDirection?(movement.direction<0?' · 上滑示意':' · 下滑示意'):movement?.direction?' · 跟随触点':' · 方向未知，上滑示意'):
      input&&t-input[0]<350000?(input[1]==='touch_listener'?input[5].component+' 收到触摸':
        input[1]==='text_click'?'文本节点点击回调':
        showHint?'':input[1]==='input_dispatch'?'输入派发':'收到输入 · 位置未知'):'';
    if(inferredLabel){
      cue.textContent=[cue.textContent,inferredLabel].filter(Boolean).join(' · ');
      cue.title=layers[hint.layer]+' · '+(hint.basis==='dispatch'?'输入派发起点':hint.basis==='delivery'?'输入接收起点':hint.basis)+' · Trace 行 '+hint.line;
    }
    const keyboard=phone.panel?.view==='keys';
    cue.style.bottom=keyboard||visual?.bounds&&active.some(c=>c.coords[0][2]>.72*visual.bounds.height)?'63%':'';
    const taskStatus=recent&&cue.textContent==='已进入多任务';
    cue.hidden=!cue.textContent||taskStatus;
    return cue.textContent;
  }
  function eventName([,kind,meaning,,layer,params]){
    if(kind==='system_interaction'||kind==='surface_focus'||kind==='animation_start'){
      const name=interactionNames.get(params?.scene);
      if(name)return name[0];
    }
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
  const playable=o=>o.series||o.raw||o.track||o.cards.length;
  // Operations have independent clocks. Advance only after both lanes finish.
  function nextCaseOperation(runs,run,index,acrossRuns){
    for(let i=runs.indexOf(run);i<runs.length;i++){
      const candidate=runs[i];
      if(candidate.side!==run.side||(!acrossRuns&&candidate!==run))break;
      const ops=candidate.operations;
      for(let j=candidate===run?index+1:0;j<ops.length;j++){
        if(playable(ops[j]))return ops[j];
      }
    }
  }
  function reviewOperation(runs,item){
    const hits=runs.filter(r=>r.side===item.side&&r.id===item.executionId)
      .flatMap(r=>r.operations).filter(o=>o.source===item.source&&o.ordinal===item.ordinal&&o.name===item.name);
    return hits.length===1?hits[0]:undefined;
  }
  function open(report,item,scope){
    const scene=scope==='review'?item.scene:item.test_scene_name;
    if(!cache.has(report))cache.set(report,new Map());
    const cases=cache.get(report);
    if(!cases.has(scene))cases.set(scene,buildCase(report,scene));
    const {runs,owners}=cases.get(scene);
    const selected=scope==='frame'?owners.get(item):null;
    const dialog=document.createElement('dialog');
    dialog.className='user-replay';
    dialog.setAttribute('aria-label','用户操作回放');
    dialog.innerHTML=`<header><strong>用户操作回放</strong><span></span><button type="button" class="pager-btn">关闭</button></header>
      <div class="replay-choices"><select aria-label="版本"></select><select aria-label="执行 ID"></select><select aria-label="操作"></select><button type="button" class="pager-btn replay-auto" aria-pressed="false" hidden>自动切换执行 ID</button><button type="button" class="pager-btn replay-mode" hidden></button></div>
      <strong class="replay-reference" hidden></strong>
      <div class="replay-reading" hidden></div>
      <details class="replay-evidence" hidden>
        <summary><strong></strong><span></span></summary>
        <div class="replay-evidence-grid"></div>
        <div class="replay-evidence-key"></div>
      </details>
      <div class="replay-note" hidden></div>
      <div class="replay-sync" hidden></div><div class="replay-lanes">
      <section class="replay-lane"><div class="replay-heading"></div><div class="replay-body">
        <div class="replay-device"><div class="replay-foreground"></div><div class="replay-shell"><div class="replay-screen">
          <div class="replay-home" hidden><div></div><strong></strong></div>
          <div class="replay-system" hidden><section></section></div>
          <div class="replay-tasks" hidden><b>最近任务</b><span>界面示意</span>
            <div class="task-neighbor"></div><div class="task-next"></div><i>×</i></div>
          <div class="replay-surfaces"></div>
          <div class="replay-page">
            <div class="replay-viewport">
              <div class="replay-page-identity"><div class="replay-app-name"></div><div class="replay-page-name"></div><div class="replay-page-basis"></div></div>
            </div>
            <div class="replay-scroll-motion" hidden></div>
            <div class="replay-cadence"><span></span><div><i></i></div></div>
            <div class="replay-overlay" hidden></div>
            <div class="replay-splash" hidden><strong></strong><div class="replay-launch-name"></div><div class="replay-launch-route"></div><span>启动中</span></div>
          </div><div class="replay-pause" hidden></div><div class="replay-alert" hidden></div><div class="replay-action" hidden></div></div><div class="replay-contacts"></div><div class="replay-inferred" hidden></div></div>
          <small></small></div>
        <div class="replay-info"><strong class="replay-time"></strong><small></small><div class="replay-route" hidden></div><h3></h3><p></p>
          <div class="replay-page-source"></div><div class="replay-geometry"></div>
          <div class="replay-nodes" hidden aria-label="节点变换示意，位置未确认">${'<div><i></i><span></span></div>'.repeat(3)}</div>
          <div class="replay-fidelity"></div><div class="replay-detail"></div><div class="replay-scenes"></div><div class="replay-phases"></div>
          <div class="replay-chart"><canvas width="1100" height="146"></canvas><i></i></div>
          <div class="replay-janks"></div><div class="replay-key"></div><div class="replay-markers"></div>
        </div>
      </div></section></div>
      <footer><button type="button" class="pager-btn">播放</button><button type="button" class="pager-btn">从头播放</button>
      <input aria-label="操作进度" type="range" min="0" step="1" value="0"><output></output>
      <select aria-label="播放速度"><option>手势、滚动与卡顿帧慢放</option><option>原速</option><option>2 倍速</option></select></footer>`;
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
    const selectedTimes=new WeakMap();
    const versions=['target','baseline'].filter(s=>runs.some(r=>r.side===s));
    const matches=x=>x.name===item.atom_scene_operation&&
      (item.operation_ordinal==null||String(x.ordinal)===String(item.operation_ordinal));
    const continuous=scope==='case',auto=$('.replay-auto');
    auto.onclick=()=>auto.setAttribute('aria-pressed',String(auto.getAttribute('aria-pressed')!=='true'));
    const review=scope==='review'?reviewOperation(runs,item):null;
    const preferred=scope==='review'?review?.run:selected?.run||runs.find(r=>scope==='operation'&&r.operations.some(x=>matches(x)&&playable(x)))||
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
      auto.hidden=!continuous||group.length<2;
      execution.onchange=()=>changeRun(group[execution.selectedIndex],continuous?null:op);
      changeRun(initial,continuous?null:previousOp);
    }
    function changeRun(next,previousOp){
      run=next;
      const ops=run.operations;
      const wanted=ops.includes(previousOp)?previousOp:previousOp?ops.find(x=>x.name===previousOp.name&&String(x.ordinal)===String(previousOp.ordinal))||
        ops.find(x=>x.name===previousOp.name):scope==='operation'?ops.find(matches):null;
      const initial=choose(operation,ops,(x,j)=>(continuous?'连播 '+(j+1)+'/'+ops.length+' · ':'')+
        (x.ordinal!=null?'#'+x.ordinal:'操作 '+(j+1))+' · '+x.name,
        wanted||ops.find(playable));
      operation.onchange=()=>load(ops[operation.selectedIndex]);
      load(initial);
    }
    function advance(){
      if(!dialog.open)return;
      const next=nextCaseOperation(runs,run,operation.selectedIndex,auto.getAttribute('aria-pressed')==='true');
      if(!next)return;
      if(next.run!==run){
        execution.selectedIndex=runs.filter(r=>r.side===run.side).indexOf(next.run);
        changeRun(next.run,next);
      }else{
        operation.selectedIndex=run.operations.indexOf(next);
        load(next);
      }
    }
    function load(next){
      cancelAnimationFrame(raf);
      op=selected&&next?.candidates?.includes(selected.op)?selected.op:next;
      const current=selected&&op===selected.op?frameOperation(selected):op;
      const main=current?timeline(current):null;
      const ref=selected&&op===selected.op?current.cards.find(c=>c.card===selected.ref.card):op?.cards.find(c=>!c.otherThread);
      const peer=main?.end&&!ref?.otherThread?counterpart(runs,current):null;
      const paired=!!peer&&compareBoth;
      const comparison=paired?pageComparison(current,peer):null;
      const warning=$('.replay-reference');
      warning.hidden=!!comparison||versions.length<2||!compareBoth;
      warning.textContent=warning.hidden?'':!peer?'仅作参考，未找到对应的另一侧操作，不能比较性能':
        peer.stepOnly?'仅作参考，操作步骤相同，未确认两侧操作对应':'仅作参考，缺少与本次操作绑定的页面对照';
      const note=$('.replay-note');
      note.hidden=versions.length<2&&!peer;
      note.textContent=paired?'按操作起点同步 · 任一侧遇到卡顿帧时两侧同步慢放 · 同一时刻不代表已匹配同一帧':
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
        let track=o===op?main:o?timeline(o):null;
        if(!track||reference?.otherThread)track={end:0,marks:[],events:[],frames:[],stages:[],life:[]};
        if(!track.end&&reference){
          const duration=Math.round(reference.card.target?.frame_duration_ms*1000);
          if(duration>0)track={...track,end:duration,local:true,marks:[{at:0,duration,card:reference.card}]};
        }
        // A confirmed frame need not have its own card. Supplement this
        // view only, leaving the cached timeline and display signals intact.
        const frames=comparison?.comparability?.frames?.[o.run.side];
        if(frames?.length){
          const points=new Map(track.marks.map(m=>[m.at,m]));
          for(const {start_us:at,end_us} of frames)
            if(!points.has(at))points.set(at,{at,duration:end_us-at});
          track={...track,marks:[...points.values()].sort((a,b)=>a.at-b.at)};
        }
        const focus=o&&o===selected?.op?(track.local?0:reference.at):null;
        return {root,op:o,track,ref:reference,focus};
      });
      start=Math.min(...views.map(v=>v.track.start||0));
      if(start<0){
        note.hidden=false;
        note.textContent='浅紫区为操作前的上下文或模拟启动前奏，不计入操作耗时。'+(paired?'两侧按操作零点同步，非逐帧配对。':'');
      }
      if(paired&&peer.stepOnly){
        note.textContent='同一执行、同一步骤 · 仅按操作起点并排，未确认阶段或帧对应'+(start<0?' · 浅紫为操作前':'');
      }
      const anchors=paired&&!peer.stepOnly&&!comparison?.comparability?.reference_only?phaseGuide(views[0].track,views[1].track):[];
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
      renderPageEvidence(comparison);
      marks=views.flatMap(v=>v.track.marks.map(m=>{
        const [a,b]=slowRange(m);
        return {at:v.toShared(a),until:v.toShared(b)};
      })).sort((a,b)=>a.at-b.at);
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
      else if(continuous)raf=requestAnimationFrame(advance);
    }
    function renderPageEvidence(comparison){
      const panel=$('.replay-evidence'),grid=$('.replay-evidence-grid'),reading=$('.replay-reading');
      const interpretation=comparison?.interpretation,verdict=comparison?.comparability;
      const first=verdict?.first??interpretation?.first??{};
      reading.replaceChildren();
      reading.hidden=!interpretation&&!verdict;
      reading.scrollTop=0;
      panel.open=false;
      grid.replaceChildren();
      panel.hidden=!views.some(v=>v.track.raw?.page_evidence);
      if(panel.hidden){
        if(views.length===2)$('.replay-note').textContent+=' · 未保存页面对照证据';
        return;
      }
      const paired=views.length===2;
      panel.querySelector('summary strong').textContent=paired?'查看对照证据':'查看页面证据';
      const hasOnly=comparison&&(comparison.target_only.length||comparison.baseline_only.length);
      const reason=verdict?.reason??comparison?.divergence_kind;
      const origin=reason==='origin';
      const divergenceIndices={target:comparison?.divergence_index,
        baseline:comparison?.baseline_divergence_index??comparison?.divergence_index};
      let divergenceLabel=origin?'来源分歧':'首处分歧';
      if(origin||reason==='destination'){
        const [left,right]=views.map(v=>{
          const index=divergenceIndices[v.op.run.side],proof=v.track.raw.page_evidence;
          return origin?proof.transitions[index].from:proof.routes[index][2];
        });
        if(left===right)divergenceLabel+='（同名，路径不同）';
      }
      const legacy={
        different_route:origin?'记录的来源页面不同':'记录的页面路径有分歧',
        same_route:'记录的页面路径相同'+(hasOnly?' · 组件加载可能不同':''),
        incomplete:'路径记录不完整，无法判断是否分歧',
        unknown:'页面记录不足，无法判断',
        incomparable:'应用身份不支持对照'
      };
      panel.querySelector('summary span').textContent=!reading.hidden?'':paired?
        (comparison?legacy[comparison.status]+' · 仅作参考，性能可比性未核验':'仅并排参考，未绑定页面对照'):'本次操作的主线程记录';
      const legend=['本步主线程的切换、绘制和组件记录无法确认实际画面'];
      if(interpretation&&['target','baseline'].some(side=>interpretation[side+'_refs'].some(([group])=>group==='media_tracks')))
        legend.push('媒体记录来自应用进程，仅供判断场景');
      const progress=comparison?.progress;
      if(progress){
        const target=views.find(v=>v.op.run.side==='target');
        const name=target.track.raw.page_evidence.routes[progress.index][2];
        legend.push((name||'共同路由')+' 距操作起点，目标 '+seconds(progress.target_us)+' / 基线 '+seconds(progress.baseline_us));
      }
      if(interpretation)legend.push('带星号的记录为解读依据');
      if(hasOnly)legend.push('橙色仅单侧记录，另一侧可能漏采');
      if(progress)legend.push('时刻差不能直接判为性能回退');
      if(comparison?.target_outside?.length||comparison?.baseline_outside?.length)
        legend.push('灰色虚线超出共同范围，不参与差异判断');
      const [a,b]=views.map(v=>v.track.raw);
      if(a&&b&&a.end_ns-a.start_ns!==b.end_ns-b.start_ns)legend.push('两侧采集窗口长度不同');
      $('.replay-evidence-key').textContent=legend.join(' · ');
      for(const view of views){
        const {op,track,toShared}=view;
        const raw=track.raw,side=op.run.side,proof=raw?.page_evidence;
        const column=document.createElement('div');
        column.dataset.side=side;
        const cap=document.createElement('div');
        cap.className='replay-evidence-cap';
        const heading=document.createElement('b');
        const source=proof?[raw.application_identity?.name,'TID '+raw.thread_id,raw.source_id].filter(Boolean).join(' · '):'';
        const label=[side==='target'?'目标':'基线',layers[raw?.platform]].filter(Boolean).join(' · ');
        heading.textContent=label+' · '+(proof?'TID '+raw.thread_id+' · '+(raw.application_identity?.name||'应用未确认'):'未保存证据');
        heading.title=source;
        cap.append(heading);
        column.append(cap);
        grid.append(column);
        if(!proof)continue;
        const points={};
        view.evidenceButtons=points;
        const only=new Set(comparison?.[side+'_only']);
        const outside=new Set(comparison?.[side+'_outside']);
        view.recentRoute=document.createElement('span');
        cap.append(view.recentRoute);
        const groups=[['routes',proof.transitions?'切换时间线':'路径',proof.routes]];
        if(proof.observations?.length){
          const detail=document.createElement('details'),summary=document.createElement('summary');
          detail.className='replay-evidence-lifecycle';
          summary.textContent='页面与线程记录 · '+proof.observations.length+' 条';
          detail.append(summary);
          column.append(detail);
          const listed=points.observations=[];
          const show=index=>{
            const [ns,kind,name,line,layer,marker,pid,tid,role,end,fields]=proof.observations[index];
            const at=ns/1000;
            const caption=[kind==='render_task'?'节点渲染任务':pointTitles[kind]||kind,name,
              fields.position!=null?'位置 '+fields.position:'',fields.state,fields.action,
              role==='drawing'?'绘制线程':role==='other'?'其他线程':'线程角色未知','TID '+tid,
              (ns/1e6).toFixed(6)+' ms'].filter(Boolean).join(' · ');
            const button=buttons(detail,caption,()=>{
              seek(toShared(at));
              const frames=raw.analysis_frames?.filter(([,begin,stop])=>begin<=ns&&ns<stop);
              const location=frames?.length?' · 分析帧 '+frames.map(([id])=>id).join('、'):'';
              heading.textContent=label+' · '+caption+location;
              heading.title=[button.title,...(frames||[]).map(([id,begin,stop])=>
                '分析帧 '+id+' ['+begin+', '+stop+') ns')].join(' · ');
            });
            button.title=[raw.source_id,layers[layer], 'marker PID '+marker,'PID '+(pid??'未知'),
              caption,end==null?'':('结束偏移 '+end+' ns'),'记录 '+line].filter(Boolean).join(' · ');
            listed[index]=button;
          };
          for(const [group,index] of interpretation?.[side+'_refs']||[])if(group==='observations')show(index);
          let cursor=0;
          const more=buttons(detail,'显示后续记录',()=>{
            const stop=Math.min(cursor+40,proof.observations.length);
            for(;cursor<stop;cursor++)if(!listed[cursor])show(cursor);
            if(cursor===proof.observations.length)more.remove();
            else detail.append(more);
          });
          detail.ontoggle=()=>{if(detail.open&&!cursor)more.click();};
        }
        if(proof.lifecycle?.length)groups.push(['lifecycle','生命周期与绘制',proof.lifecycle]);
        groups.push(['features','组件',proof.features]);
        const media=interpretation?.[side+'_refs'].filter(([group])=>group==='media_tracks')||[];
        if(media.length)groups.push(['media_tracks','媒体',media.map(([,i])=>{
          const [kind,tid,[[at,line]]]=raw.media_tracks[i];
          return [at,kind,mediaLabels[kind],line,tid,i];
        })]);
        for(const [group,title,records] of groups){
          const row=document.createElement(group==='lifecycle'?'details':'div');
          row.className='replay-evidence-'+group;
          points[group]=[];
          if(group==='routes'){
            view.routeButtons=row.children;
            row.classList.toggle('timeline',!!proof.transitions);
          }
          if(group==='lifecycle'){
            const summary=document.createElement('summary');
            summary.textContent=title+' · '+records.length+' 条';
            row.append(summary);
          }else row.append(title);
          if(!records.length)row.append('未记录');
          records.forEach(([at,kind,name,line,tid,stream],index)=>{
            const type=pointTitles[kind]||mediaLabels[kind]||kind;
            const step=group==='routes'&&proof.transitions?.[index];
            const draw=step&&step.draw!=null&&proof.lifecycle[step.draw];
            const divergence=verdict?first[side]?.[0]===group&&first[side][1]===index:
              group==='routes'&&index===divergenceIndices[side];
            const solo=group==='features'&&only.has(index);
            const unpaired=group==='features'&&outside.has(index);
            const caption=step?transitionTitle(step,name):group==='lifecycle'?[type,name].filter(Boolean).join(' · '):name||type;
            const text=(divergence?divergenceLabel+' · ':'')+caption+
              (group==='routes'||group==='lifecycle'?' · '+seconds(at):'')+(draw?' · 绘制 '+seconds(draw[0]):'');
            const position=(at/1000).toFixed(3)+' ms'+(line?' · Trace 行 '+line:'');
            const owner=tid?[raw.application_identity.name,'TID '+tid,raw.source_id].join(' · '):source;
            const info=[owner,type,caption!==type&&caption,position,step?.from_line&&'来源行 '+step.from_line,
              draw&&'绘制行 '+draw[3],divergence?divergenceLabel:unpaired?'超出共同范围':solo?'仅本侧记录':''].filter(Boolean).join(' · ');
            const b=buttons(row,text,()=>{
              seek(toShared(at));
              heading.textContent=label+(tid?' · TID '+tid:'')+' · '+position+' · '+(name||type);
              heading.title=info;
            });
            points[group][stream??index]=b;
            b.title=info;
            b.setAttribute('aria-label','定位到'+info);
            b.classList.toggle('solo',solo);
            b.classList.toggle('outside',unpaired);
            b.classList.toggle('divergence',divergence);
          });
          column.append(row);
        }
      }
      if(reading.hidden)return;
      // References are indices into this lane's saved events. Never seek on
      // the other recording's clock, including in phase-aligned playback.
      const referenceOnly=verdict?.reference_only!==false;
      const title=document.createElement('strong');
      title.textContent=!verdict?'仅作参考，性能可比性未核验':referenceOnly&&verdict.level!=='incomparable'?
        '仅作参考，未确认两侧操作对应':verdict.title;
      title.dataset.level=verdict?.level||'unknown';
      const note=document.createElement('small');
      const located=Object.keys(first).length>0;
      note.textContent='据 Trace 推断，实际画面未核实'+(verdict&&located?' · 时间相对各侧操作起点，先后关系不能证明因果':'');
      title.append(note);
      reading.append(title);
      const line=(key,label,text)=>{
        const row=document.createElement('div'),name=document.createElement('b');
        name.textContent=label;
        row.className='replay-reading-'+key;
        row.append(name,text);
        reading.append(row);
        return row;
      };
      const difference=line('difference',located?'首次差异':'差异',(verdict||interpretation).difference);
      for(const view of views){
        const side=view.op.run.side;
        if(!first[side])continue;
        const [group,index]=first[side];
        const [at]=view.track.raw.page_evidence[group][index];
        const text=(side==='target'?'目标':'基线')+' '+(verdict?at/1000+' ms':seconds(at));
        const point=view.evidenceButtons[group][index];
        const jump=buttons(difference,text,()=>point.click());
        jump.title='定位首次观测到的差异 · '+point.title;
        jump.setAttribute('aria-label','定位首次观测到的差异，'+text);
      }
      if(verdict){
        const scope=referenceOnly?(verdict.stages.length?'仅可核对'+verdict.stages.join('、')+'等事件':'两侧记录仅作参考')+
          '，不能跨版本对比阶段耗时或归因。':verdict.scope;
        line('scope','可比阶段',scope);
        if(!located)line('explanation','卡顿时序','没有定位到差异点，无法判断与卡顿帧的先后。');
        else for(const view of views){
          const {op,track,focus,toShared}=view,side=op.run.side;
          const timing=document.createElement('span');
          timing.setAttribute('aria-live','polite');
          const row=line('timing',side==='target'?'目标':'基线',timing);
          row.dataset.side=side;
          if(!first[side]){
            timing.textContent='未定位本侧差异，无法判断与卡顿帧的先后';
            continue;
          }
          const frames=verdict.frames?.[side]||[];
          const longest=frames.reduce((a,b)=>!a||b.end_us-b.start_us>a.end_us-a.start_us?b:a,null);
          const showFrame=at=>{
            // null means operation playback. An unlocated selected card
            // has no offset and must not borrow the longest frame.
            const frame=at===null?longest:frames.find(f=>f.start_us===at);
            if(!frame){
              timing.textContent=at===null?'没有已确认的卡顿帧，无法判断先后':'所选帧未匹配到本侧证据，无法判断先后';
              return;
            }
            const {start_us,end_us,gap_us,relation}=frame;
            timing.textContent={
              before:'差异在帧开始前 '+gap_us/1000+' ms',
              inside:'差异在帧内',
              after:'差异在帧结束后 '+gap_us/1000+' ms，不能解释该帧卡顿',
              boundary:'帧边界不确定，无法判断先后'
            }[relation];
            const label=(at===null?'最长卡顿帧 ':'所选卡顿帧 ')+start_us/1000+'–'+end_us/1000+' ms';
            buttons(timing,label,()=>seek(toShared(start_us)));
            if(frame.crosses_end)timing.append('（帧尾超出操作范围）');
          };
          showFrame(selectedTimes.get(track.raw)??focus);
          view.selectFrame=at=>{
            selectedTimes.set(track.raw,at);
            showFrame(at);
          };
        }
      }
      if(!interpretation)return;
      const agent=document.createElement('strong');
      agent.textContent='Agent 场景解读';
      reading.append(agent);
      for(const view of views){
        const side=view.op.run.side;
        const row=line(side,side==='target'?'目标':'基线',interpretation[side]);
        const refs=interpretation[side+'_refs'].map(([group,index])=>view.evidenceButtons[group][index]);
        for(const point of refs)point.classList.add('cited');
        if(refs.length)buttons(row,'核对依据',()=>{
          panel.open=true;
          refs[0].closest('details').open=true;
          refs[0].click();
          refs[0].focus();
        }).setAttribute('aria-label',side==='target'?'核对目标依据':'核对基线依据');
      }
      if(verdict&&interpretation.difference!==verdict.difference)line('explanation','场景差异',interpretation.difference);
      // Legacy reports have no measured scope. A model observation must
      // never broaden the stages in a saved comparison.
      if(!verdict)line('impact','性能对比',interpretation.impact);
    }
    function renderDevice(root,op,track,ref){
      const $=s=>root.querySelector(s);
      const visual=track.visual;
      root.shownTrack=track;
      const fidelity=$('.replay-fidelity');
      const evidenceKind=visual?.platform==='harmony'?'本步路由':visual?.platform==='guest'?'本步客体 Activity':'本步 Activity';
      fidelity.textContent=track.fidelity?.label.replace('页面 ',evidenceKind+' ')||'';
      fidelity.title='节点按可建立状态的尺寸、位移、缩放事件统计，含独立上下文示意。手势按原始触摸段关联，推断不计入。帧覆盖按本步应用界面事件之后有已完成回调的比例统计，不能证明实际显示。— 表示无样本。';
      const plane=$('.replay-surfaces');
      $('.replay-geometry').hidden=!visual?.primary;
      $('.replay-page-source').hidden=!visual;
      plane.replaceChildren();
      for(const [role] of visual?.surfaces||[]){
        const tile=document.createElement('div');tile.hidden=true;tile.dataset.role=role;plane.append(tile);
      }
      $('.replay-device small').textContent=!visual&&op?.series?'仅保存帧、阶段与时间轴事件':ref?.otherThread?'仅当前帧 · 与操作主线程不同':track.local?'仅当前帧 · 缺少完整操作时序':
        op?.ambiguousHost?'小程序宿主不确定 · 仅展示所选轨道':visual?.systemOnly?'系统事件 · 无应用绘制帧 · 界面示意':
        visual?.primary?.[0]==='window'?'宿主 RS 候选窗口 · 客体页面':
        visual?.primary?'RS 矩形实测 · 窗口归属推测':
        visual?.bounds&&visual.contacts.length?'实测触点 · 尺寸推算':
        visual?.contacts.length?'缺少窗口尺寸 · 仅标触摸时刻':'无可定位触点';
      const profile=visual?visual.profile:artwork.forOperation(op?.raw,op?.app||scene);
      const icon=artwork.desktop($('.replay-home'),visual,profile);
      const title=visual?.systemLaunch?(visual.systemLaunch.view==='icon'?'应用':'任务'):
        op?.ambiguousHost?'应用':profile?.name||track.raw?.app_name||op?.app||scene||'应用';
      for(const el of [$('.replay-home strong'),$('.replay-splash strong')]){
        el.style.background=profile?.color||'';
        if(icon>=0)el.innerHTML=artwork.glyph(icon);
        else el.textContent=title.includes('.')?title.split('.').at(-1).slice(0,2):title.slice(0,2);
      }
      $('.replay-contacts').replaceChildren();
      for(let i=0;i<(visual?.slots.length||0);i++){
        const dot=document.createElement('span');dot.className='replay-touch';dot.hidden=true;
        dot.innerHTML='<svg viewBox="0 0 64 102"><path d="M32 99Q30 87 14 73L2 56Q0 47 9 49L19 56 9 14Q8 6 15 6Q20 6 22 14L28 35Q32 29 39 35Q44 32 50 39Q57 37 59 47Q65 67 57 80L60 94" fill="#ffdbb7" stroke="#bc7859" stroke-width="1.5"/><path d="M13 16Q13 8 18 12L20 19 15 20" fill="#ffefe4"/></svg>';
        $('.replay-contacts').append(dot);
      }
      if(visual?.bounds)visual.slots.forEach((slot,i)=>{
        if(!slot.some(([,c])=>c.coords.length>1))return;
        $('.replay-contacts').insertAdjacentHTML('beforeend',`<svg class="replay-trail" data-contact="${i}" viewBox="0 0 164 340" preserveAspectRatio="none" aria-hidden="true"
          fill="none" stroke-linecap="round" stroke-linejoin="round">
          <polyline stroke="white" stroke-width="5.5"/><polyline stroke="#225eef" stroke-width="3"/>
          <circle r="4" fill="#00a79a" stroke="white" stroke-width="1.6"/>
          <path d="M-7 -5 L0 0 -7 5" stroke="#225eef" stroke-width="3"/>
        </svg>`);
      });
      const app=track.raw?.application_identity?track.raw.application_identity.name:track.raw?.app_name||op?.app;
      const name=visual?.systemOnly?'系统场景':op?.ambiguousHost?'应用未确认':
        visual?.profile?.name||track.replayApp?.name||app||'应用未确认';
      $('.replay-app-name').textContent=$('.replay-launch-name').textContent=name;
    }
    function renderLane({root,op,track,ref,focus,toShared,selectFrame},span){
      const $=s=>root.querySelector(s),canvas=$('canvas'),ctx=canvas.getContext('2d');
      const owner=op?.run||run;
      root.dataset.side=owner.side;
      $('.replay-heading').textContent=(owner.side==='target'?'目标':'基线')+'　'+label(owner)+'　·　'+
        seconds(track.end)+'　·　'+track.marks.length+' 个卡顿帧标记'+
        (owner.sourceCount>1&&op?.source?' · '+(op.source===owner.primarySource?'主录制':'其他录制'):'');
      canvas.onclick=e=>seek(Math.min(toShared(track.end),start+span*e.offsetX/canvas.clientWidth));
      const visual=track.visual;
      renderDevice(root,op,track,ref);
      $('.replay-detail').hidden=!track.marks.some(m=>frameDetail(m.card?.target))&&!(focus!=null&&frameDetail(item.target));
      const {marks,events,frames,stages,end}=track;
      if(track.appRoute){
        const route=$('.replay-route');
        route.hidden=false;
        route.textContent=(track.raw.platform==='guest'?'客体应用':'应用切换')+' · '+track.appRoute.map(x=>x.name).join(' → ');
        route.title=track.appRoute.map(x=>seconds(x.at)+' '+x.package+(x.line?' · Trace 行 '+x.line:'')).join('\n');
      }
      $('.replay-info small').textContent=[platformName[op?.raw?.platform],views.length===1?label(owner):'',frames.length?frames.length+' 个绘制回调':track.local?'仅当前帧':visual?.systemOnly?'仅系统事件':'未保存完整帧序列',
        events.length+' 个事件'].filter(Boolean).join(' · ');
      $('.replay-phases').replaceChildren();
      stages.forEach(([a,b],j)=>{
        const btn=buttons($('.replay-phases'),'绘制段 '+(j+1),()=>seek(toShared(a)));
        btn.title=seconds(a)+' – '+seconds(b);
      });
      const box=$('.replay-markers');box.replaceChildren();
      const scenes=$('.replay-scenes');scenes.replaceChildren();
      for(const [kind,tid,samples] of visual?.media||[]){
        const [us,line,request,worker]=samples[0];
        const stamp=kind.startsWith('web_')?track.completions.find(p=>p[0]>=us)?.[0]??us:us;
        const b=buttons(scenes,mediaLabels[kind]+' '+seconds(us),()=>seek(toShared(stamp)));
        b.title='线程 '+(worker||tid)+' · Trace 行 '+line+' · '+samples.length+' 个采样点'+
          (request?' · 同期相机请求行 '+request+'，未确认会话归属':'');
        b.className='media-link';
      }
      let lastPage='';
      for(const e of visual?.signals||[]){
        if(['modal_visible','modal_removed','field_focus','custom_keyboard_close','activity_intent','activity_destroy'].includes(e[1])&&e[6]==='owner'&&
           (op.raw?.platform!=='guest'||e[4]==='guest')){
          const b=buttons(scenes,pointTitles[e[1]]+' '+seconds(e[0]),()=>seek(toShared(e[0])));
          b.title=[layers[e[4]],e[5].component,e[5].node_id!=null?'节点 '+e[5].node_id:null,'Trace 行 '+e[7]].filter(Boolean).join(' · ');
          b.className='page-link';
        }
        if(!pageSignals.has(e[1])||e[6]!=='owner'||!e[5].component||e[1]+e[5].component===lastPage||
          op.raw?.platform==='guest'&&e[4]!=='guest')continue;
        lastPage=e[1]+e[5].component;
        const time=track.completions.find(p=>p[0]>=e[0])?.[0]??e[0];
        const b=buttons(scenes,(e[1]==='route_load'?'请求加载 · ':'')+e[5].component.split('.').at(-1)+' '+seconds(e[0]),()=>seek(toShared(time)));
        b.title=[layers[e[4]],pointTitles[e[1]],e[5].from,lastPage,'Trace 行 '+e[7]].filter(Boolean).join(' · ');
        b.className='page-link';
      }
      for(const a of visual?.actions||[]){
        if(a.scene==='SCBDesktop')continue;
        const b=buttons(scenes,a.label+' '+seconds(a.at),()=>seek(toShared(a.at)));
        b.dataset.at=a.at;
        b.title=layers[a.layer]+' · '+a.scene+' · Trace 行 '+a.line+' · 界面示意';
      }
      const janks=$('.replay-janks');
      janks.replaceChildren();
      for(const mark of marks){
        const selected=mark.at===focus;
        const b=buttons(janks,(selected?'当前帧 ':'卡顿帧 ')+seconds(mark.at),()=>{
          selectFrame?.(mark.at);
          seek(toShared(mark.at));
        });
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
        (marks.length?'红色为卡顿帧 · ':'')+(track.holds?.some(h=>h.display)?'显示信号间隔，应用关联仅供参考':'以回调模拟停顿，非实测上屏')+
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
    // Render the departing page once at its last observed position. The layer
    // contains no cloned input, focus badge, frame markers or system chrome.
    function paintChange(root,screen,track,t,phone,owner){
      if(!track.changes?.length)return;
      const page=screen.querySelector('.replay-page');
      page.style.translate=page.style.scale='';
      const motion=applicationMotion(track,t,phone);
      const c=motion?.change;
      if(root.departure?.change!==c){
        root.departure?.page?.remove();
        root.departure=undefined;
      }
      if(!c)return;
      const {progress:p,ease:u,direction:d}=motion;
      const cue=screen.querySelector('.replay-action');
      const label=c.label+' · '+c.basis+'示意';
      if(motion.live){
        // Never sample the release frame while the finger is still moving.
        if(root.departure?.page)root.departure.page.hidden=true;
        page.style.translate=d*105*p+'% 0';
        page.style.scale=String(1-.1*p);
        cue.hidden=false;
        cue.textContent=label;
        return label;
      }
      if(!root.departure){
        const {stamp,prev,shown}=motion.outgoing;
        root.departure={change:c};
        const copy=template.cloneNode(true);
        renderDevice(copy,c.priorOp||owner,shown);
        const screenCopy=copy.querySelector('.replay-screen');
        paintPhone(screenCopy,shown,stamp,shown.events[lastAt(shown.events,stamp)-1],prev);
        const out=screenCopy.querySelector('.replay-page');
        out.classList.add('replay-departure');
        out.setAttribute('aria-hidden','true');
        out.style.cssText='position:absolute;inset:0;pointer-events:none;box-shadow:0 0 12px #0d1c3840';
        screen.append(out);
        root.departure.page=out;
      }
      const out=root.departure.page;
      if(!out)return;
      const back=c.kind==='back'||c.kind==='edge',switching=c.kind==='switch';
      const x=back?d*105*p:switching?-106*u:c.kind==='jump'?-20*u:0;
      const incoming=back?-d*16:switching?106:c.kind==='jump'?100:0;
      const scale=switching?1-.12*Math.sin(Math.PI*u):1;
      out.hidden=false;
      out.style.transform='translateX('+x+'%) scale('+(back?1-.1*p:scale)+')';
      // Keep text opaque on both sides of a push. Reveal the next
      // page softly when no direction or task animation was recorded.
      if(c.kind==='jump')out.style.clipPath='inset(0 '+80*u+'% 0 0)';
      if(c.kind==='fade'){
        const edge=120*(1-u);
        out.style.maskImage='linear-gradient(90deg,#000 '+(edge-20)+'%,transparent '+edge+'%)';
      }
      page.style.translate=incoming*(1-u)+'% 0';
      page.style.scale=String(scale);
      if(t<c.at&&phone.displayTrack.package===c.from)page.style.opacity='0';
      cue.hidden=false;
      cue.textContent=label;
      return label;
    }

    function paintLane(view,t,span){
      const {root,op,track,ref,focus,toShared}=view;
      if(view.routeButtons){
        const routes=track.raw.page_evidence.routes;
        const index=lastAt(routes,t)-1;
        const route=view.routeButtons[index];
        if(route!==view.lastRoute){
          view.lastRoute?.removeAttribute('aria-current');
          route?.setAttribute('aria-current','true');
          view.lastRoute=route;
          view.recentRoute.textContent=route?'最近路由 · '+routes[index][2].split('.').at(-1):'';
          view.recentRoute.title=route?.title||'';
        }
      }
      const $=s=>root.querySelector(s);
      const {end,marks,events,stages,frames}=track;
      const current=t<end&&marks.findLast(m=>(m.displayFrom<=t&&t<m.displayTo)||(m.at<=t&&t<m.at+Math.max(90000,m.duration||0)));
      const event=events[lastAt(events,t)-1];
      const stage=stages.findIndex(s=>s[0]<=t&&t<s[1]);
      const name=event&&((event[6]==='context'?'上下文 · ':'')+(layers[event[4]]?layers[event[4]]+' · ':'')+eventName(event));
      const phone=phoneStateAt(track,t);
      const shown=phone.displayTrack;
      if(root.shownTrack!==shown)renderDevice(root,op,shown,ref);
      const front=phone.foreground,badge=$('.replay-foreground');
      const caption=applicationBadge(phone,t);
      if(badge.textContent!==caption.text)badge.textContent=caption.text;
      badge.classList.toggle('known',caption.known);
      badge.title=caption.title;
      const screen=$('.replay-screen');
      const activeEvent=shown===track?event:shown.events[lastAt(shown.events,t)-1];
      const gesture=paintPhone(screen,shown,t,activeEvent,phone);
      const change=paintChange(root,screen,track,t,phone,op);
      const action=change||gesture;
      if(phone.unbound&&!change)screen.dataset.missing=front.name;
      else delete screen.dataset.missing;
      if(phone.unbound||shown!==track){
        const source=$('.replay-page-source');
        source.hidden=false;
        source.textContent=phone.unbound?'已确认焦点 · 缺少对应应用轨道':
          (source.textContent?source.textContent+' · ':'')+'帧图保留原线程';
      }
      paintNodes($('.replay-nodes'),shown.visual,t,phone.content);
      const geometry=$('.replay-geometry'),primary=phone.viewport;
      geometry.hidden=!primary;
      const rect=primary&&surfaceAt(primary,t);
      geometry.textContent=rect?'RS　('+rect[1]+', '+rect[2]+')　'+rect[3]+' × '+rect[4]+' px　α '+rect[5]/1000:'';
      geometry.title=rect?'候选窗口节点 '+primary[1]+' · Trace 行 '+rect[6]:'';
      const here=focus!=null&&current?.at===focus;
      const cause=(here?item:current?.card)?.target?.root_cause;
      const slowed=current&&playing&&speed.selectedIndex===0&&t<Math.max(slowEnd(current),current.displayTo??current.at);
      const alert=$('.replay-alert');
      alert.hidden=!current;
      if(current)alert.textContent=slowed?'卡顿帧 · 8 倍慢放':'卡顿帧 '+seconds(current.at);
      const info=$('.replay-info');
      info.classList.toggle('problem',Boolean(current));
      $('h3').textContent=!end?'缺少操作时间范围':current?(here?'当前帧 · ':'')+'卡顿帧 '+seconds(current.at):
        t===end?'本次操作播放完成':action||name||op.name;
      $('h3').title=$('h3').textContent;
      $('.replay-info p').textContent=!end?'仅保留了目录或帧卡，无法确定完整操作时序。':
        current?[cause||'未保存该帧根因',current.duration?('帧长 '+(current.duration/1000).toFixed(2)+' ms'):'',
          stage>=0?'绘制段 '+(stage+1):'',slowed?'慢放 8 倍':''].filter(Boolean).join(' · '):
        track.visual?.launchHint&&t<track.visual.opened?'按操作名示意 · 未确认启动入口':
        track.visual?.launch!=null&&t<track.visual.opened?'启动包名匹配 · 未确认点击目标':
        t<0?'操作前的采集上下文 · 不计入操作耗时与卡顿帧统计':
        track.visual?.inferred&&t<track.visual.opened?'启动过程示意 · 入口未确认':
        $('.replay-tasks.measured:not([hidden])')?'RS 绘制矩形 · 内容与层叠次序为示意':
        action&&track.visual?.tasks.some(q=>q.begin<=t&&t<q.end)?'多任务动效来自 Trace · 相邻卡片与布局为示意':
        phone.primary&&shown.visual.systemLaunch?.view==='icon'?'RS 窗口矩形实测 · 缺少应用绘制帧':
        action&&track.visual.contacts.length?'触点来自 Trace · 手指起落与页面为示意':
        selected&&selected.op===op&&focus==null?'已定位操作，缺少当前帧在操作中的位置。':
        event?.[1]==='input_dispatch'&&event[5]?.app_channel?'输入派发至应用通道 · 未确认控件消费':
        event?.[6]==='context'?'上下文事件，未确认归属当前应用':
        stage>=0?'绘制段 '+(stage+1)+' · '+seconds(stages[stage][0])+' – '+seconds(stages[stage][1]):
        events.length?'按已保存的事件时间回放':'未保存手势，按已有帧时间回放';
      const active=$('.replay-phases').children;
      const scene=track.visual?.actions.findLast(a=>a.at<=t&&a.scene!=='SCBDesktop');
      for(const b of $('.replay-scenes').children)
        b.classList.toggle('active',!!scene&&scene.at===Number(b.dataset.at)&&t<scene.until);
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
      const scrolling=speed.selectedIndex===0&&views.some(v=>{
        const ui=v.track.visual,at=v.toLocal(t);
        if(scrollAt(ui,at))return true;
        const turns=ui?.motion.turns,turn=turns?.[lastAt(turns,at)-1]?.[1];
        return turn?.simulated&&at<=turn.b;
      });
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
      else if(continuous)advance();
    }
    toggle.onclick=()=>{
      if(playing){seek(t);return;}
      if(t>=end&&continuous){changeRun(run,null);return;}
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
      changeSide(preferred,review||selected?.op);
      if(review){
        const view=views.find(v=>v.op===review);
        seek(view.toShared(item.us));
        $('header span').textContent=scene+' · 验收定位 '+seconds(item.us);
      }
    }
    dialog.showModal();
  }
  // Export the existing event vocabulary, never accept arbitrary Trace strings
  // as enum values when producing a de-identified regression case.
  const knownScene=s=>interactionNames.has(s)||s==='AppWindow'||s==='AppBlur';
  const knownSignal=k=>typeof k==='string'&&(Object.hasOwn(pointTitles,k)||pageKinds.has(k)||
    ['scale','translate','bounds','bind','navigation'].includes(k));
  const knownMedia=k=>typeof k==='string'&&Object.hasOwn(mediaLabels,k);
  return {nodeAt,knownScene,knownSignal,knownMedia,open,reviewOperation,buildCase,timeline,frameOperation,counterpart,phaseGuide,convertTime,screenClock,phoneStateAt,applicationBadge,applicationMotion,slowRange,pageOffset,frameDetail,scrollAt,scrollPosition,fingerPosition,touchTrail,surfaceAt,motionRect,pageAt,mediaAt,twoFingerPose,desktopOffset,nextCaseOperation,illustratedPage,pageComparison};
})();
