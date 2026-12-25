/* Standalone frame handoff. Read the same saved evidence as the thumbnail, on demand. */
globalThis.PerfSageEvidenceSheet=(()=>{
  const trace=globalThis.PerfSageFrameTraceEvidence;
  const ms=n=>Number(n).toFixed(3)+' ms';
  const red='#c92539',ink='#18212f',muted='#52647a';
  const legend=[['Running','#64ac8c'],['Runnable','#e0aa56'],['等待','#b5bdc9'],['调用栈','#7cabc0'],['时长差',red]];
  function pairing({item,frames,side,candidate,comparison}){
    const reverse=side==='baseline'||item.comparison_direction==='baseline_to_target';
    const match=item.baseline_match,review=item.matching_review?.decision;
    const confirmed=frames[1]&&!candidate&&match?.matched&&!match.reference_only&&
      match.codrax_context?.baseline_frame_confirmed!==false&&(!review||review==='retain')&&
      !comparison?.window_basis_changed&&comparison?.status!=='trace_truncated'&&
      !['matching_review_withdrawn','incompatible_frame_scope'].includes(item.difference_investigation?.status);
    const status=candidate?'候选预览 · 仅供参考':!frames[1]?'单侧证据':confirmed?'已确认匹配':'仅供参考 · 未确认对应';
    const labels=reverse?['基线','目标']:['目标','基线'];
    const delta=confirmed&&comparison?.status==='measured'&&Number.isFinite(comparison.duration_us)
      ?comparison.duration_us/1000:null;
    return {labels,status,delta,confirmed:!!confirmed};
  }

  function matchingLock(locks,selected){
    const matches=locks?.filter(l=>l.role===selected.role&&l.lock_group[0]===selected.lock_group[0]&&
      l.lock_group[1]===selected.lock_group[1]);
    return matches?.length===1?matches[0]:null;
  }

  // The saved dependency and its observed wakeup own the highlight. Never
  // infer a blocker from a nearby transact call or an unbound scheduler event.
  function binderEvidence(w,row){
    if(!w.coverage_complete)return;
    const marks=w.evidence_relation_marks.filter(m=>m.kind==='wakeup'&&m.source_id===w.source_id&&
      String(m.source_thread)===String(row.root_cause_thread_id)&&String(m.target_thread)===String(row.thread_id));
    if(marks.length!==1)return;
    const [mark]=marks;
    const edge=w.relations?.find(r=>r.id===mark.id&&r.kind===mark.kind&&r.source_id===mark.source_id&&
      r.source_thread===mark.source_thread&&r.target_thread===mark.target_thread);
    if(edge?.source_anchor_status!=='observed'||edge.target_anchor_status!=='observed')return;
    const events=(kind,tid)=>w.tracks.filter(t=>t.kind===kind&&t.thread_id===tid&&(t.source_id||w.source_id)===w.source_id)
      .flatMap(t=>t.events.filter(e=>(e.source_id||w.source_id)===w.source_id));
    const wait=events('state',row.thread_id).find(e=>e.id===edge.target_event_id&&e.name==='Sleep');
    if(!wait||wait.clipped||wait.open_end||wait.end_ms!==edge.target_ms)return;
    const calls=events('slice',row.thread_id).filter(e=>/^transact\b/.test(e.name)&&!e.clipped&&!e.open_end&&
      e.start_ms<=wait.start_ms&&e.end_ms>=wait.end_ms);
    if(calls.length!==1||!w.tracks.some(t=>t.thread_role==='main'&&t.thread_id===row.thread_id))return;
    const [call]=calls;
    const worker=events('state',row.root_cause_thread_id);
    if(!worker.some(e=>e.id===edge.source_event_id))return;
    const runnable=worker.filter(e=>e.name==='Runnable'&&e.start_ms<wait.end_ms&&e.end_ms>wait.start_ms);
    if(!runnable.length)return;
    // Clip the visible boxes to the original wait. The figure in the
    // headline always comes from the original measured contribution.
    for(const event of [call,wait,...runnable]){
      const ready=event.name==='Runnable';
      const start_ms=ready?Math.max(wait.start_ms,event.start_ms):event.start_ms;
      const end_ms=ready?Math.min(wait.end_ms,event.end_ms):event.end_ms;
      w.evidence_events.push({id:event.id,thread_id:ready?row.root_cause_thread_id:row.thread_id,
        source_id:w.source_id,label:event.name,rank:row.rank,ranges:[{start_ms,end_ms}]});
    }
    w.evidence_relations=[edge.id];
    return {call:ms(call.end_ms-call.start_ms),sleep:ms(wait.end_ms-wait.start_ms),
      wake:ms(edge.target_ms),segments:runnable.length};
  }

  function project(w,frame,rows,issue,index,confirmed){
    if(!w)return null;
    if(!issue)return rows?trace.attributionWindow(w,frame,rows):w;
    if(!issue.difference){
      if(index!==issue.selected)return null;
      if(issue.row)return trace.attributionWindow(w,frame,[issue.row]);
    }
    const binding=issue.row?.traceBinding;
    if(confirmed&&binding?.lock){
      const book=frame.frame_attribution||frame.frame_information?.frame_attribution;
      const lock=matchingLock(book?.lock_groups,binding.lock);
      if(lock)return trace.attributionWindow(w,frame,[{root_cause:lock.title,attribution_group:'lock',traceBinding:{lock}}]);
    }
    // A delta does not own single-frame call indices. Bind only a unique
    // function in this side's own ledger, then let the native marks locate it.
    const selected=binding?.fn;
    if(confirmed&&selected?.name&&selected.role){
      const local=(rows||[]).filter(r=>{
        const fn=r.traceBinding?.fn;
        return fn?.role===selected.role&&fn.name===selected.name&&(fn.raw_name||fn.name)===(selected.raw_name||selected.name)&&
          fn.group_name===selected.group_name;
      });
      if(local.length===1)return trace.attributionWindow(w,frame,local);
    }
    // Legacy ranks are local to a side. Never carry a displayed rank across frames.
    const matches=(frame.analysis_results||[]).filter(r=>r.root_cause===issue.name);
    const own=index===issue.selected;
    const rank=own?issue.rank:null;
    const keep=e=>!issue.difference&&rank!=null&&String(e.rank)===String(rank)&&
      (e.label||e.title)===issue.name;
    const projected={...w,evidence_events:(w.evidence_events||[]).filter(keep),
      evidence_causes:(w.evidence_causes||[]).filter(keep),evidence_relations:[],
      evidence_relation_marks:(w.evidence_relation_marks||[]).filter(keep)};
    const row=matches.find(r=>String(r.rank)===String(rank));
    if(own&&!issue.difference&&row?.root_cause_scope==='blocking_dependency'&&row.root_cause_id==='cpu_scheduling_delay'&&
        issue.name.includes('transact')&&issue.description?.includes('覆盖 1 段 Sleep'))
      projected.binder=binderEvidence(projected,row);
    return projected;
  }

  // A cold-start test names the application under test. The frame itself can be
  // produced by another process, such as the launcher or keyboard.
  const coldStart=/^(.+)_(容器重启后冷启动|终端重启后冷启动|应用后台销毁后冷启动)(?:_DH)?$/;
  function activity(card){
    const test=card.test_scene_name||'',raw=card.atom_scene_operation||'';
    const cold=test.match(coldStart);
    const app=cold?.[1]||card.frame_application_label||card.app_name||'未记录';
    const scene=cold?.[2]||test;
    const op=raw.startsWith(test+'—')?raw.slice(test.length+1):raw;
    // Historical synthetic capture segments are not separate user actions.
    const useScene=cold&&(!op||op.endsWith('（构造）'));
    const action=useScene?scene:op||'未绑定操作';
    const context=scene!==action?scene:'';
    return {app,action,context,fromCase:!!cold,operationKey:useScene?scene:raw};
  }

  function impact(cards,current,name,side,firstOnly,difference,rows,cluster,key){
    const basis=(side==='target'?'目标':'基线')+(difference?'差异':firstOnly?'首因':'帧')+' · '+name;
    const unavailable={summary:'当前报告缺少可统计的独立帧证据。',details:[],basis};
    if(!cards?.length||!name||name==='原因待确认')return unavailable;
    const groups=new Map(),apps=new Set(),seen=new Set(),wanted=cluster(name);
    const selected=activity(current);
    const byCase=selected.fromCase&&cards.every(c=>coldStart.test(c.test_scene_name));
    const currentApp=byCase?selected.app:current.app_name;
    const currentKey=JSON.stringify([currentApp,current.test_scene_name,selected.operationKey]);
    let count=0,total=0;
    for(const c of cards){
      const id=c.frame_key||c.observation_id?key(c):c;
      if(seen.has(id))continue;
      const evidence=rows(c);
      if(!evidence?.length)continue;
      seen.add(id);
      const app=byCase?c.test_scene_name.match(coldStart)[1]:c.app_name;
      if(app)apps.add(app);
      const n=c.frame_count??1;
      total+=n;
      if(!(firstOnly?evidence.slice(0,1):evidence).some(r=>cluster(r.root_cause)===wanted))continue;
      const info=activity(c),k=JSON.stringify([app,c.test_scene_name,info.operationKey]);
      if(!groups.has(k))groups.set(k,{app,activity:info,op:info.operationKey,count:0,here:k===currentKey});
      groups.get(k).count+=n;
      count+=n;
    }
    if(!total)return unavailable;
    const list=[...groups.values()].sort((a,b)=>Number(b.here)-Number(a.here)||b.count-a.count);
    const otherOps=list.filter(g=>!g.here&&g.op);
    const otherApps=new Set(list.filter(g=>g.app&&g.app!==currentApp).map(g=>g.app));
    const here=groups.get(currentKey)?.count||0;
    const details=list.map(g=>(g.here?'当前 · ':'')+[g.app,g.activity.action,g.activity.context].filter(Boolean).join(' / ')+'　'+g.count+' 帧');
    const examples=otherOps.slice(0,3).map(g=>{
      const {action,context}=g.activity;
      const extra=context!==selected.context||action===selected.action?context:'';
      return [g.app!==currentApp&&g.app,action,extra].filter(Boolean).join(' · ')+' '+g.count+' 帧';
    });
    const coverage=apps.size>1&&currentApp
      ?(otherApps.size?'其他 '+otherApps.size+' 个应用也有同类问题（'+[...otherApps].slice(0,4).join('、')+(otherApps.size>4?'等':'')+'）。':'报告内其他应用未出现同类问题。')+
        (byCase?'（应用按用例名推断）':'')
      :'未覆盖其他应用。';
    const operationScope=(selected.operationKey?'当前操作占 '+here+' 帧':'当前帧未绑定操作')+
      (examples.length?'，另涉及 '+otherOps.length+' 个操作（'+(otherOps.length>examples.length?'包括':'')+examples.join('、')+'）':'')+'。';
    const summary=(side==='target'?'目标侧 ':'基线侧 ')+total+' 帧中有 '+count+' 帧出现'+
      (difference?'同类差异':firstOnly?'相同首因':'同类问题')+'。'+operationScope+coverage;
    const applications=new Map();
    for(const g of list){
      if(!applications.has(g.app))applications.set(g.app,{name:g.app||'未记录',operations:[],count:0});
      const entry=applications.get(g.app);
      entry.operations.push([g.activity.context,g.activity.action].filter(Boolean).join(' · ')+'（'+g.count+' 帧）');
      entry.count+=g.count;
    }
    const bound=list.filter(g=>g.op).length;
    const line=count?[currentApp&&apps.size>1&&applications.size+' 个应用',bound&&bound+' 个操作',
      count+' 帧'+(selected.operationKey?'（当前操作 '+here+' 帧）':''),
      apps.size===1&&'仅覆盖当前应用'].filter(Boolean).join('　·　'):summary;
    const explanation=(side==='target'?'目标':'基线')+'侧当前分区共 '+total+' 帧有分析结论，同类问题按帧去重。'+
      (byCase?'应用按测试用例名归类。':'')+(list.length>bound?'部分帧未绑定操作。':'');
    return {summary,details,basis,line,apps:[...applications.values()],explanation};
  }

  // The regular frame thumbnail may show the reported frame delta only.
  function markDifferences(container,windows,pair,scale){
    if(!pair.delta||!windows.every(w=>w?.tracks?.length))return;
    const [a,b]=windows.map(w=>w.duration_ms);
    if(Math.abs(a-b-pair.delta)>=.001)return;
    const i=pair.delta>0?0:1;
    const chart=container.querySelectorAll('.frame-trace-evidence svg')[i];
    if(!chart)return;
    const rect=document.createElementNS(chart.namespaceURI,'rect');
    for(const [key,value] of Object.entries({x:180+920*Math.min(a,b)/scale,y:21,
      width:920*Math.abs(pair.delta)/scale,height:4,fill:red,'pointer-events':'none'}))rect.setAttribute(key,value);
    chart.append(rect);
    const caption=container.querySelector('.frame-trace-evidence h4');
    if(caption){
      const line=document.createElement('p');
      line.textContent=pair.labels[i]+'帧多用 '+ms(Math.abs(pair.delta));caption.after(line);
    }
  }

  // A sheet points at the intervals already bound to this result. A load
  // or wait delta is not an interval at the end of a wall-clock slice.
  function pointAtDifference(layer,metric,index,label){
    const longer=index?metric.delta<0:metric.delta>0;
    const color=longer?red:'#2259bc';
    const marks=layer.querySelectorAll('rect[data-frame-trace-cause-rank]');
    if(!marks.length)return;
    const group=document.createElementNS(layer.namespaceURI,'g');
    group.setAttribute('pointer-events','none');
    group.setAttribute('data-difference-pointer',longer?'longer':'peer');
    const arrows=[];
    for(const mark of marks){
      mark.setAttribute('stroke',color);
      const x=Number(mark.getAttribute('x'))+Number(mark.getAttribute('width'))/2;
      const y=Number(mark.getAttribute('y'));
      if(y===35){
        arrows.push('M'+x+' '+(y-1)+'l-10 -15h7v-5h6v5h7Z');
      }else{
        arrows.push('M'+x+' '+(y+20)+'l-11 17h8v6h6v-6h8Z');
      }
    }
    group.innerHTML='<path d="'+arrows.join(' ')+'" fill="'+color+'" stroke="white" stroke-linejoin="round" stroke-width="1.5"/>';
    // An aggregate for multiple marks belongs to the caption, never to
    // one individual slice. Only use an empty lane for an inline label.
    if(marks.length===1&&Number(marks[0].getAttribute('y'))>35){
      const mark=marks[0];
      const x=Number(mark.getAttribute('x'))+Number(mark.getAttribute('width'))/2;
      const y=Number(mark.getAttribute('y'))+20;
      const center=Math.max(320,Math.min(978,x));
      const lanes=Array.from(layer.querySelectorAll('[data-spot]>rect:first-child'))
        .filter(r=>Number(r.getAttribute('x'))<center+140&&Number(r.getAttribute('x'))+Number(r.getAttribute('width'))>center-140);
      let dy=42;
      const limit=Math.min(178,Number(layer.dataset.height)-y-45);
      while(dy<=limit&&lanes.some(r=>Number(r.getAttribute('y'))<y+dy+46&&Number(r.getAttribute('y'))+18>y+dy-5))dy+=11;
      if(dy<=limit){
        group.innerHTML+='<path d="M'+x+' '+(y+16)+'V'+(y+dy+1)+'" stroke="'+color+'" stroke-width="4"/>'+
          '<rect x="'+(center-136)+'" y="'+(y+dy)+'" width="272" height="41" rx="7" fill="'+color+'"/>'+
          '<text x="'+center+'" y="'+(y+dy+28)+'" text-anchor="middle" font-size="21" font-weight="700" fill="white"></text>';
        group.lastElementChild.textContent=longer?metric.metric+' +'+ms(Math.abs(metric.delta)):label+' '+ms(index?metric.baseline:metric.target);
      }
    }
    layer.append(group);
  }

  function shareURL(href,route,state){
    const url=new URL(href);
    const artifact=url.searchParams.get('sheet_artifact'),revision=url.searchParams.get('sheet_revision');
    const params=new URLSearchParams({...route,sheet:JSON.stringify(state)});
    if(artifact&&revision){
      url.pathname='/reports/'+encodeURIComponent(artifact);
      url.search='';
      params.set('revision',revision);
    }
    url.hash=params.toString();
    return url.href;
  }

  // The clicked report row owns both the conclusion and its measurements.
  function handoff(input,windows,includePeer,focus,heading,note){
    const {labels,status}=pairing(input);
    const {item,frames,issue,versions,impact}=input;
    const indexes=includePeer?[0,1]:[issue?.selected||0];
    const {app,action,context,fromCase}=activity(item);
    const subject=frames[issue?.selected||0];
    const evidenceStatus=[context&&'用例　'+context,issue&&(issue.difference?'两帧差异分析':'单帧根因'),includePeer&&status].filter(Boolean).join(' · ');
    const identity=[evidenceStatus,
      subject.vsync_id!=null?'VSync '+subject.vsync_id:''].filter(Boolean).join(' · ');
    const editions=indexes.map(i=>{
      const value=versions?.[labels[i]==='目标'?'target_version_name':'baseline_version_name'];
      const label=labels[i]+'版本';
      if(value&&!['target','baseline','当前数据','目标版本','基线版本'].includes(value)&&!value.includes('.ftrace'))
        return label+'　'+value;
      // Offline reports retain their original Trace URL. Online reports
      // carry just the version prefix after local links have been removed.
      const token=frames[i].trace_url?.split('/').pop().match(/^(\d+(?:\.\d+)*)(?:版本|%E7%89%88%E6%9C%AC)_/i);
      const saved=frames[i].trace_version_label||(token&&token[1]+' 版');
      return label+'　'+(saved?saved+'（Trace 文件名）':'未记录');
    }).join('　 /　 ');
    const positions=indexes.map(i=>{
      const f=frames[i],w=windows[i];
      const frame=[labels[i]+'版本',f.vsync_id!=null?'VSync '+f.vsync_id:f.frame_display_name].filter(Boolean).join('  ·  ');
      return {frame,start:Number.isFinite(w?.start_ns)?'窗口起点 '+w.start_ns+' ns':'',index:i};
    });
    const title=issue?.name||input.initial;
    const detail=issue?.description||issue?.row?.evidence||'';
    const observation=heading&&heading!==title?'原结论　'+title:'';
    const selected=focus?labels[focus.index]+'标记　'+focus.name+'（'+ms(focus.end-focus.start)+'，TID '+focus.tid+'）':'';
    const scope=impact.line||impact.summary;
    const fields=[[fromCase?'测试应用':'应用',app],['操作',action],['问题',heading||title]];
    const brief={fields,identity,editions,evidenceStatus,title:heading||title,defaultTitle:title,observation,detail,selected,scope,note,positions};
    brief.message=[fields.map(([label,value])=>label+'　'+value).join('　｜　'),editions,identity,
      '影响　'+[detail,observation].filter(Boolean).join(' '),selected,note,'影响范围　'+scope,
      ...positions.map(p=>p.frame)].filter(Boolean).join('\n');
    return brief;
  }

  // The same text is used for the recipient page, clipboard message and PNG.
  const readerStyle=`
  .sheet-tools[hidden]{display:none}
  .handoff{font:16px/1.7 "Microsoft YaHei",Arial,sans-serif;color:#26374c;padding:24px 30px 0;background:white;overflow-wrap:anywhere}
  .handoff .scene{display:flex;gap:12px;align-items:baseline;flex-wrap:wrap;font-size:19px;line-height:1.45;color:#244675}
  .handoff .scene span{color:#9badc6}
  .handoff .scene .editions{font-size:15px;color:#395679;border-left:1px solid #ccd9ea;padding-left:16px;margin-left:4px;font-weight:600}
  .handoff h2{font-size:21px;line-height:1.45;font-weight:700;margin:10px 0 8px;color:#15263d}
  .handoff h2 em{font-style:normal;color:#be3344;white-space:nowrap}
  .handoff p{font-size:16px;line-height:1.7;margin:0}
  .handoff p:empty{display:none}
  .handoff .reach{margin:16px 0 0;background:#f4f8ff;border:1px solid #e6eefb;border-radius:8px;overflow:hidden}
  .handoff .reach summary{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px 18px;padding:10px 15px;font-size:15px;color:#203956;cursor:pointer;list-style:none}
  .handoff .reach b{color:#2254be}
  .handoff .reach summary:after{content:"展开明细  ﹀";margin-left:auto;font-size:13px;color:#245cd8}
  .handoff .reach[open] summary:after{content:"收起明细  ︿"}
  .handoff .reach table{width:100%;border-collapse:collapse;font-size:14px;background:white}
  .handoff .reach :is(th,td){text-align:left;padding:8px 16px;border:0;border-top:1px solid #e6eefb}
  .handoff .reach :is(th,td):last-child{text-align:right;white-space:nowrap}
  .handoff .reach p{padding:9px 15px;font-size:13px;color:#536981}
  .handoff .caption{display:flex;align-items:center;justify-content:space-between;gap:4px 14px;flex-wrap:wrap;margin:18px 0 10px}
  .handoff .where{font-size:13px;color:#62778c;display:flex;flex-wrap:wrap;gap:8px 18px}
  .handoff .where a{display:inline;background:none;font-size:14px;border:0;color:#245cd8;padding:0;margin:0 0 0 6px}
  @media(max-width:650px){.handoff{padding:16px 15px 0}.handoff .scene,.handoff h2{font-size:17px}.handoff p{font-size:15px}}
  .trace-sheet{font:14px/1.6 "Microsoft YaHei",Arial,sans-serif;color:#415572;padding:0 18px 14px}
  .trace-sheet .trace-options,.trace-sheet .trace-colors{display:flex;align-items:center;flex-wrap:wrap;gap:7px 15px}
  .trace-sheet .trace-options{padding:9px 12px;background:#f6f9fd;border:1px solid #dfe7f0;border-radius:8px 8px 0 0;font-size:13px}
  .trace-sheet .trace-options label{display:flex;align-items:center;gap:4px;color:#265aba;cursor:pointer}
  .trace-sheet .trace-options input{margin:0;accent-color:#2463dc}
  .trace-sheet .trace-scale{margin-right:auto;color:#546987}.trace-sheet .trace-colors{margin:10px 0}
  .trace-sheet .trace-colors i{display:inline-block;background:var(--tone);width:10px;height:10px;border-radius:2px;margin-right:5px}
  .trace-sheet .trace-panes{overflow-x:auto;overscroll-behavior-x:contain;border:1px solid #dfe7f0;border-top:none;border-radius:0 0 8px 8px}
  .trace-sheet .trace-stack{min-width:1000px}
  .trace-sheet:has([data-enlarge]:checked) .trace-stack{width:175%;min-width:1750px}
  .trace-sheet .trace-pane+.trace-pane{border-top:2px solid #ccd9ea}
  .trace-sheet .trace-pane>svg{width:100%;display:block;overflow:hidden}
  .trace-sheet .trace-info{padding:7px 12px;font-size:13px;color:#566983}
  .trace-sheet .trace-records{margin:8px 12px;overflow-wrap:anywhere}
  .trace-sheet .trace-records summary{cursor:pointer;color:#245cd8}
  .trace-sheet .trace-records p{font-size:13px;line-height:1.65;margin:8px 0}
  .trace-sheet .trace-events{max-height:270px;overflow:auto;font:13px/1.6 Consolas,"Microsoft YaHei",monospace}
  .trace-sheet .trace-events div{border-top:1px solid #e2eaf4;padding:4px 0}
  .trace-sheet .side-caption{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:2px 10px;padding:7px 12px;background:#f6f8fb;font-size:13px;color:#243957}
  .trace-sheet .trace-pane:first-child .side-caption{background:#eff5ff}
  .trace-sheet .side-caption strong{font-size:14px;color:#182b46}
  .trace-sheet .side-caption .longer{color:#bf293f}
  .trace-sheet:has([data-detail]:checked) .trace-pane:not(.zoomed),
  .trace-sheet:not(:has([data-detail]:checked)) .trace-pane.zoomed{display:none!important}
  @media screen{
    /* A pair shares the space left by the brief. Keep all lanes and use
       the same horizontal scale even when the track depths differ. */
    .sheet-export:has([data-together]:checked),.evidence-sheet[open]:has([data-together]:checked){
      display:flex;flex-direction:column;width:98vw;max-width:min(98vw,1800px);height:calc(100dvh - 20px);
      max-height:calc(100dvh - 20px);margin:auto;box-sizing:border-box;overflow:auto}
    .sheet-export:has([data-together]:checked){margin:10px auto}
    .sheet-export:has([data-together]:checked)>footer{display:none}
    .evidence-sheet:has([data-together]:checked) :is(.sheet-body,.sheet-preview){display:flex;flex-direction:column;flex:1;min-height:0}
    :is(.sheet-export,.evidence-sheet):has([data-together]:checked) .handoff{padding:14px 22px 0}
    :is(.sheet-export,.evidence-sheet):has([data-together]:checked) .handoff h2{margin:4px 0}
    :is(.sheet-export,.evidence-sheet):has([data-together]:checked) .handoff .reach{margin-top:9px}
    :is(.sheet-export,.evidence-sheet):has([data-together]:checked) .handoff .caption{margin:9px 0 6px}
    .trace-sheet:has([data-together]:checked){display:flex;flex-direction:column;flex:1;min-height:260px;padding:0 14px 6px}
    .trace-sheet:has([data-together]:checked) .trace-options{padding:5px 12px}
    .trace-sheet:has([data-together]:checked) .trace-panes{flex:1;min-height:0;overflow:auto}
    .trace-sheet:has([data-together]:checked) .trace-stack{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));grid-template-rows:auto minmax(0,1fr);height:100%;min-width:0;container-type:inline-size}
    .trace-sheet:has([data-together]:checked) .trace-pane{display:grid;grid-row:1/3;grid-template-rows:subgrid;min-height:0;border-top:0}
    .trace-sheet:has([data-together]:checked) .trace-pane:nth-child(even){border-left:1px solid #ccd9ea}
    .trace-sheet:has([data-together]:checked) .trace-pane>svg{height:100%;min-height:0;max-height:var(--natural-height)}
    .trace-sheet:has([data-together]:checked) .trace-records{margin:4px 12px}
    .trace-sheet:has([data-together]:checked) .trace-info{padding:3px 12px}
    .trace-sheet:has([data-together]:checked):has([data-enlarge]:checked) .trace-stack{width:200%;min-width:1900px;grid-template-rows:auto auto;height:auto}
    .trace-sheet:has([data-together]:checked):has([data-enlarge]:checked) .trace-pane>svg{height:auto;flex:none}
    .trace-sheet:has([data-together]:checked) svg [data-wide-label]{font-size:17px}
    @media(max-height:820px){
      :is(.sheet-export,.evidence-sheet):has([data-together]:checked)>:is(header,footer){padding-block:6px}
      :is(.sheet-export,.evidence-sheet):has([data-together]:checked) .handoff{padding-top:8px}
      :is(.sheet-export,.evidence-sheet):has([data-together]:checked) .handoff .reach summary{padding-block:5px}
      :is(.sheet-export,.evidence-sheet):has([data-together]:checked) .handoff p{font-size:15px;line-height:1.5}
    }
  }
  @media print{.trace-sheet .trace-options label{display:none}.trace-sheet .trace-stack{width:100%!important;min-width:0!important}.trace-sheet .trace-pane{max-height:none!important;overflow:visible!important}}
  `;
  function reader(svg,links){
    const {brief,impact}=svg;
    const el=document.createElement('article');
    el.className='handoff';
    el.innerHTML=`<style>${readerStyle}</style>
      <div class="scene"><strong></strong><span>/</span><strong></strong><span class="editions"></span></div>
      <h2></h2><div class="account"><p class="detail"></p><p class="observation"></p>
        <p class="selection"></p><p class="note"></p></div>
      <details class="reach"><summary><b>影响范围</b><span></span></summary></details>
      <div class="caption"><b>Trace 证据</b><span class="where"></span></div>`;
    const fill=(selector,value)=>{el.querySelector(selector).textContent=value;};
    const scenario=el.querySelectorAll('.scene strong');
    scenario[0].textContent=brief.fields[0][1];scenario[1].textContent=brief.fields[1][1];
    fill('.editions',brief.editions);
    fill('h2',brief.title);
    fill('.detail',brief.detail);fill('.observation',brief.observation);
    const value=brief.detail.match(/(?:影响时长|累计阻塞贡献)\s*[+−-]?\d+(?:\.\d+)? ms/);
    if(value){
      const key=document.createElement('b');
      key.style.color=red;key.textContent=value[0];
      el.querySelector('.detail').replaceChildren(brief.detail.slice(0,value.index),key,brief.detail.slice(value.index+value[0].length));
    }
    fill('.selection',brief.selected);fill('.note',brief.note);
    fill('.reach span',brief.scope);
    const reach=el.querySelector('.reach');
    if(impact.apps?.length){
      const table=document.createElement('table');
      table.innerHTML='<thead><tr><th>应用</th><th>涉及操作</th><th>帧数</th></tr></thead>';
      const tbody=table.createTBody();
      for(const app of impact.apps){
        const tr=tbody.insertRow();
        for(const value of [app.name,app.operations.join('、'),app.count])tr.insertCell().textContent=value;
      }
      reach.append(table);
    }
    const basis=document.createElement('p');
    basis.textContent=[impact.basis,impact.explanation].filter(Boolean).join('。');
    reach.append(basis);
    const where=el.querySelector('.where');
    for(const p of brief.positions){
      if(!links[p.index])continue;
      const group=document.createElement('span');
      group.innerHTML=links[p.index];
      for(const a of group.querySelectorAll('a')){
        if(brief.positions.length>1)a.textContent=a.textContent.replace('打开 Trace','打开'+p.frame.slice(0,2)+' Trace');
      }
      if(group.querySelector('a'))where.append(group);
    }
    if(!where.childElementCount)where.textContent='未提供原始 Trace 链接';
    return el;
  }

  // HTML and PNG use exactly the same windowView nodes. Keep each side's original
  // coordinate system and all its tracks, including the relation endpoints.
  function tracePanel(svg){
    const panel=document.createElement('section');
    panel.className='trace-sheet';
    panel.innerHTML=`<div class="trace-options"><span class="trace-scale"></span>
      <label><input type="checkbox" data-enlarge>放大轨道</label></div>
      <div class="trace-panes"><div class="trace-stack"></div></div>`;
    panel.querySelector('.trace-scale').textContent=svg.brief.legend;
    const options=panel.querySelector('.trace-options');
    const paired=svg.brief.positions.length===2;
    if(paired){
      if(svg.brief.selected)options.insertAdjacentHTML('beforeend','<label><input type="checkbox" data-detail checked>只看选中时段</label>');
      options.insertAdjacentHTML('beforeend','<label title="取消勾选可上下展开两帧"><input type="checkbox" data-together checked>左右同屏</label>');
    }
    const stack=panel.querySelector('.trace-stack');
    const records=svg.records;
    for(const chart of svg.querySelectorAll('[data-chart]')){
      if(paired&&!chart.querySelector('[data-annotation]'))continue;
      chart.removeAttribute('transform');
      const pane=document.createElement('div');
      pane.className='trace-pane';
      const plot=document.createElementNS(svg.namespaceURI,'svg');
      plot.setAttribute('font-family',svg.getAttribute('font-family'));
      if(paired&&chart.hasAttribute('data-zoom'))pane.classList.add('zoomed');
      const offset=paired?39:0;
      const height=Number(chart.dataset.height)-offset;
      plot.setAttribute('viewBox','0 '+(Number(chart.dataset.top)+offset)+' 1140 '+height);
      if(paired){
        const strip=document.createElement('div');
        strip.className='side-caption';
        const label=document.createElement('b'),metric=document.createElement('strong');
        label.textContent=chart.querySelector(':scope > text').textContent;
        const mark=chart.querySelector('[data-annotation]');
        metric.textContent=pane.classList.contains('zoomed')?'同一相对时段 · 调用未必对应':mark.textContent;
        if(mark.getAttribute('fill')===red)metric.className='longer';
        strip.append(label,metric);pane.append(strip);
        plot.style.setProperty('--natural-height',(height/1140*62.5)+'cqw');
        plot.setAttribute('preserveAspectRatio','none');
        for(const spot of chart.querySelectorAll('[data-spot]')){
          const label=spot.querySelector(':scope > text');
          if(label&&Number(spot.querySelector('rect').getAttribute('width'))>label.textContent.length*9+20)
            label.setAttribute('data-wide-label','');
        }
      }
      plot.setAttribute('aria-label',chart.dataset.chart);
      plot.append(chart);pane.append(plot);stack.append(pane);
    }
    if(svg.coverage){
      const line=document.createElement('div');
      line.className='trace-info';line.textContent=svg.coverage;panel.append(line);
    }
    const details=document.createElement('details');
    details.className='trace-records';
    const summary=document.createElement('summary');
    summary.textContent='查看图例、原始记录和时间位置';
    const colors=document.createElement('div');
    colors.className='trace-colors';
    for(const [label,tone] of legend){
      const key=document.createElement('span');
      key.innerHTML='<i style="--tone:'+tone+'"></i>'+label;
      colors.append(key);
    }
    details.append(summary,colors);
    for(const p of svg.brief.positions){
      const position=document.createElement('p');
      position.textContent=[p.frame,p.start].filter(Boolean).join('　');
      details.append(position);
    }

    const events=document.createElement('div');
    events.className='trace-events';
    // These are displayed event bounds, not additive root-cause contributions.
    for(const r of records){
      const line=document.createElement('div');
      line.textContent=r.side+' #'+r.order+' · TID '+r.tid+' · '+ms(r.start)+' – '+ms(r.end)+'　'+r.name;
      events.append(line);
    }
    details.append(events);panel.append(details);
    return panel;
  }

  function sheet(input,windows,focus,heading,note,includePeer){
    const {frames,issue}=input;
    const pair=pairing(input);
    const {labels}=pair;
    const root=document.createElementNS('http://www.w3.org/2000/svg','svg');
    root.setAttribute('font-family','Microsoft YaHei, Arial, sans-serif');
    add('rect',{width:'100%',height:'100%',fill:'white'});
    function add(tag,attrs){
      const el=document.createElementNS(root.namespaceURI,tag);
      for(const [key,val] of Object.entries(attrs))el.setAttribute(key,val);
      root.append(el);return el;
    }
    function text(x,y,value,size=14,color=ink,weight=400){
      add('text',{x,y,fill:color,'font-size':size,'font-weight':weight}).textContent=value;
    }
    let y=0;
    function paragraph(value,size,color,weight){
      if(!value)return;
      const ctx=document.createElement('canvas').getContext('2d');
      ctx.font=weight+' '+size+'px Microsoft YaHei, Arial';
      let line='',width=0;
      for(const c of value){
        const step=ctx.measureText(c).width;
        if(c==='\n'||width+step>1090){
          text(22,y,line,size,color,weight);y+=size+8;line='';width=0;
          if(c==='\n')continue;
        }
        line+=c;width+=step;
      }
      if(line){text(22,y,line,size,color,weight);y+=size+8;}
    }
    const indexes=includePeer?[0,1]:[issue?.selected||0];
    const scale=Math.max(.01,...indexes.map(i=>windows[i]?.duration_ms||0));
    function chart(index,region){
      const w=windows[index],f=frames[index],label=labels[index];
      const name=[label,f.vsync_id!=null?'VSync '+f.vsync_id:f.frame_display_name,
        Number.isFinite(f.frame_duration_ms)&&'帧耗时 '+ms(f.frame_duration_ms)].filter(Boolean).join('   ·   ');
      add('rect',{x:0,y,width:1140,height:34,fill:label==='目标'?'#f4f8ff':'#f7f8fa'});
      text(20,y+22,name,14,ink,700);
      const note=add('text',{x:1118,y:y+22,'font-size':14,'font-weight':600,'text-anchor':'end',fill:ink,'data-annotation':index});
      if(!region&&w?.binder){
        const {call,sleep,wake}=w.binder;
        note.textContent='transact '+call+'　·　主线程休眠 '+sleep+'　·　'+wake+' 唤醒';
      }
      y+=39;
      if(!w?.tracks?.length||region&&region.start_ms>=w.duration_ms){
        paragraph(region?'该侧没有覆盖此时段。':'该侧未保存 Trace 轨道。',14,muted,400);return;
      }
      const width=region?region.end_ms-region.start_ms:scale;
      const tmp=document.createElement('template');
      tmp.innerHTML=trace.sheetView(w,width,region);
      const svg=tmp.content.querySelector('svg');
      const height=svg.viewBox.baseVal.height;
      // One coordinate system and one watermark for the entire sheet.
      const layer=add('g',{transform:'translate(0 '+y+')','data-side':index,'data-height':height,'data-origin':region?.start_ms||0});
      layer.append(...svg.childNodes);
      if(!region&&w.binder){
        const count=w.binder.segments;
        // Use the actual y coordinates of these scheduler slices, leaving
        // the complete call tree and the accepted wakeup arrow untouched.
        const boxes=Array.from(layer.querySelectorAll('[data-spot]')).filter(spot=>
          JSON.parse(spot.dataset.spot)[2]==='Runnable'&&spot.querySelector('[data-frame-trace-evidence-range]'));
        if(boxes.length&&boxes.length===count){
          const running=boxes.map(spot=>spot.querySelector('[data-frame-trace-evidence-range]'));
          const left=Math.min(...running.map(el=>Number(el.getAttribute('x'))));
          const right=Math.max(...running.map(el=>Number(el.getAttribute('x'))+Number(el.getAttribute('width'))));
          const row=y+Number(running[0].getAttribute('y'));
          const t=issue.description.match(/累计阻塞贡献 ([\d.]+ ms)/)?.[1];
          add('path',{d:'M'+left+' '+(row+22)+'v5H'+right+'v-5',fill:'none',stroke:red,'stroke-width':1.6});
          text(Math.min(785,Math.max(180,(left+right)/2-137)),Math.max(row+45,y+height+10),count+' 段就绪等待'+(t?'　·　报告记录调度延迟 '+t:''),14,red,700);
          y+=42;
        }
      }
      if(focus&&focus.index===index){
        const {start,end}=focus,origin=region?.start_ms||0;
        const left=180+920*(start-origin)/width,right=180+920*(end-origin)/width;
        add('rect',{x:left,y:y+27,width:Math.max(1,right-left),height:height-27,
          fill:red,'fill-opacity':.06,stroke:red,'stroke-dasharray':'4 3','pointer-events':'none'});
        for(const spot of layer.querySelectorAll('[data-spot]')){
          if(spot.dataset.frameTraceEvent!==focus.id||spot.dataset.frameTraceSource!==focus.source||
            spot.dataset.frameTraceThread!==focus.thread||spot.dataset.frameTraceRefkind!==focus.kind)continue;
          const box=spot.querySelector('rect');
          box.setAttribute('stroke',red);
          box.setAttribute('stroke-width','2.5');
        }
      }
      y+=height+12;
      if(!region&&issue&&!layer.querySelector('[data-frame-trace-cause-rank]'))
        paragraph('该侧仅展示线程上下文，未定位所选问题的具体事件。',12,muted,400);
    }
    function draw(index,region){
      const top=y,first=root.childElementCount;
      chart(index,region);
      const group=add('g',{'data-chart':labels[index]+'帧','data-top':top,'data-height':y-top});
      group.append(...Array.from(root.children).slice(first,-1));
      if(region)group.setAttribute('data-zoom','');
    }
    const chartIndex=root.childElementCount;
    for(const i of indexes)draw(i);
    const charts=add('g',{});
    charts.append(...Array.from(root.children).slice(chartIndex,-1));
    const fullHeight=y;
    y=36;
    const records=[];
    for(const chart of charts.querySelectorAll('[data-chart]')){
      const events=[];
      for(const spot of chart.querySelectorAll('[data-spot]:has([data-frame-trace-cause-rank])')){
        const [start,end,name,tid]=JSON.parse(spot.dataset.spot);
        events.push({side:chart.dataset.chart,start,end,name,tid});
      }
      events.sort((a,b)=>a.start-b.start);
      events.forEach((event,i)=>records.push({...event,order:i+1}));
    }
    root.records=records;
    const brief=handoff(input,windows,includePeer,focus,heading,note);
    root.brief=brief;
    root.impact=input.impact;
    const metric=issue?.difference&&includePeer&&pair.confirmed&&issue.row?.comparison_tables?.[0]?.rows?.[0];
    if(metric?.unit==='ms'&&[metric.target,metric.baseline,metric.delta].every(Number.isFinite)){
      for(const note of charts.querySelectorAll('[data-annotation]')){
        const i=Number(note.dataset.annotation);
        const value=i?metric.baseline:metric.target;
        note.textContent=metric.metric+'　'+ms(value);
        if(i?metric.delta<0:metric.delta>0)note.setAttribute('fill',red);
        const layer=note.parentNode.querySelector('[data-side]');
        if(layer&&metric.delta)pointAtDifference(layer,metric,i,labels[i]);
      }
    }
    brief.legend=[brief.evidenceStatus,includePeer&&pair.confirmed&&'同一时间刻度',
      charts.querySelector('[data-difference-pointer]')&&'箭头指向原结论关联片段',
      windows[issue?.selected||0]?.binder&&'红框标出调用、休眠和关联线程的就绪等待','单位 ms'].filter(Boolean).join(' · ');
    paragraph(brief.fields[0][1]+'  /  '+brief.fields[1][1],19,'#244675',700);
    paragraph(brief.editions,15,muted,600);
    y+=6;
    paragraph(brief.title,21,ink,700);
    y+=4;
    paragraph(brief.detail,18,ink,500);
    paragraph(brief.observation,18,ink,500);
    paragraph(brief.selected,16,muted,500);
    paragraph(brief.note,16,ink,500);
    y+=8;
    paragraph('影响范围',16,'#245cd8',700);
    paragraph(brief.scope,17,ink,500);
    y+=8;
    add('path',{d:'M22 '+y+' H1118',stroke:'#dfe6ee'});
    y+=30;
    paragraph('Trace 证据　'+brief.legend,16,ink,600);
    for(const p of brief.positions)paragraph([p.frame,p.start].filter(Boolean).join('　'),14,ink,500);
    y+=10;
    let x=22;
    for(const [label,color] of legend){
      add('rect',{x,y:y-11,width:12,height:12,rx:2,fill:color});text(x+18,y,label,13,muted);x+=145;
    }
    y+=15;
    // PNG keeps both frame windows on one row. The interactive reader
    // moves each chart into its own SVG with its original coordinates.
    function placePair(first,second,top){
      first.setAttribute('transform','translate(0 '+top+') scale(.5) translate(0 '+(-Number(first.dataset.top))+')');
      second.setAttribute('transform','translate(570 '+top+') scale(.5) translate(0 '+(-Number(second.dataset.top))+')');
      y=top+Math.max(Number(first.dataset.height),Number(second.dataset.height))/2;
    }
    if(includePeer)placePair(charts.firstElementChild,charts.lastElementChild,y);
    else{
      charts.setAttribute('transform','translate(0 '+y+')');
      y+=fullHeight;
    }
    if(focus&&indexes.includes(focus.index)){
      const {index,start,end,name,tid}=focus;
      const pad=Math.max(.5,(end-start)*.4);
      const top=y,first=root.childElementCount;
      y+=22;
      paragraph('选中片段  ·  '+labels[index]+' TID '+tid+'  ·  '+name+'  ·  '+ms(end-start),16,red,700);
      paragraph(ms(start)+' – '+ms(end)+'。下图对照窗口内相对位置，不代表内部调用一一对应。',13,muted,400);
      const headingGroup=add('g',{'data-chart':'选中片段','data-top':top,'data-height':y-top,'data-zoom':''});
      headingGroup.append(...Array.from(root.children).slice(first,-1));
      const region={start_ms:Math.max(0,start-pad),end_ms:Math.min(scale,end+pad)};
      const startY=y;
      for(const i of indexes)draw(i,region);
      if(includePeer)placePair(root.lastElementChild.previousElementSibling,root.lastElementChild,startY);
    }
    const partial=indexes.filter(i=>windows[i]?.truncated||windows[i]?.relations_truncated||
      windows[i]?.tracks?.some(t=>t.omitted_state_count||t.coverage?.complete===false));
    if(partial.length){
      root.coverage=partial.map(i=>labels[i]).join('、')+'侧只保存了部分事件或状态。空白区间不代表线程没有活动。';
      paragraph(root.coverage,13,muted,400);
    }
    root.setAttribute('viewBox','0 0 1140 '+y);
    return root;
  }

  async function png(svg){
    const img=new Image(),canvas=document.createElement('canvas');
    const height=svg.viewBox.baseVal.height;
    const scale=Math.min(svg.brief.positions.length===2?3:2,16000/height);
    canvas.width=Math.ceil(1140*scale);canvas.height=Math.ceil(height*scale);
    const clone=svg.cloneNode(true);
    clone.style.removeProperty('display');
    clone.setAttribute('width',canvas.width);clone.setAttribute('height',canvas.height);
    img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(clone));
    await img.decode();
    canvas.getContext('2d').drawImage(img,0,0);
    return new Promise((resolve,reject)=>canvas.toBlob(blob=>blob?resolve(blob):reject(new Error('图片编码失败'))));
  }

  async function open(input){
    const {item,frames,issue}=input;
    const dialog=document.createElement('dialog');
    dialog.className='evidence-sheet';
    dialog.setAttribute('aria-label','传递问题');
    dialog.innerHTML=`<header><strong>codrax workbench　/　问题传递</strong>
      <button type="button" data-edit>编辑说明</button>
      <button type="button" data-message disabled>复制问题描述</button>
      <button type="button" data-link disabled>复制传递链接</button>
      <button type="button" data-close aria-label="关闭">×</button></header>
      <div class="sheet-fields" hidden><input aria-label="证据单标题" maxlength="160">
      <input aria-label="补充说明" maxlength="400" placeholder="补充问题或影响（选填）">
      <label><input type="checkbox" data-peer checked> 双侧对照</label></div>
      <textarea data-url rows="2" hidden readonly aria-label="传递内容"></textarea>
      <div role="status">正在读取已保存的 Trace 证据…</div>
      <div class="sheet-body"><div class="sheet-summary"></div><div class="sheet-preview"></div>
      <div class="sheet-tools"><div class="sheet-links"></div>
      </div></div>
      <footer><button type="button" data-trace disabled>定位 Trace 轨道</button>
      <button type="button" data-clear hidden>取消片段</button>
      <button type="button" data-export hidden disabled>导出独立证据单</button>
      <button type="button" data-copy>复制图片</button>
      <button type="button" data-save>下载 PNG</button></footer>`;
    document.body.append(dialog);
    const find=s=>dialog.querySelector(s);
    const [title,note]=dialog.querySelectorAll('.sheet-fields input');
    const peer=find('[data-peer]'),clear=find('[data-clear]'),status=find('[role=status]');
    const copy=find('[data-copy]'),save=find('[data-save]'),panel=find('.sheet-preview');
    const initial=issue?.name||item.test_scene_name||'整帧分析';
    input.initial=initial;
    const {restore}=input;
    const jump=find('[data-trace]'),body=find('.sheet-body'),fields=find('.sheet-fields');
    find('[data-edit]').onclick=()=>{fields.hidden=!fields.hidden;if(!fields.hidden)title.focus();};
    title.value=String(restore?.title||'').slice(0,160);
    note.value=String(restore?.note||'').slice(0,400);
    peer.checked=!!frames[1]&&(issue?issue.difference:restore?.peer!==false);
    const url=find('[data-url]'),link=find('[data-link]');
    const local=location.protocol==='file:';
    const standalone=find('[data-export]');
    if(local){link.textContent='复制本机链接';standalone.hidden=false;}
    peer.parentElement.hidden=!frames[1]||!!issue;
    find('[data-close]').onclick=()=>dialog.close();
    const loadId=new URLSearchParams(location.search).get('load_id');
    dialog.onclose=()=>{
      dialog.remove();
      if(parent!==window)parent.postMessage({type:'perfsage.sheet-closed',load_id:loadId},'*');
    };
    copy.disabled=save.disabled=true;
    if(restore){
      dialog.classList.add('received');
      find('[data-close]').textContent='查看原帧';
      find('[data-close]').setAttribute('aria-label','查看原帧');
    }
    dialog.showModal();
    if(parent!==window)parent.postMessage({type:'perfsage.sheet-opened',load_id:loadId},'*');
    let evidence;
    try{evidence=await input.load();}
    catch(error){status.textContent='读取证据失败，请关闭后重试。'+error.message;return;}
    if(!dialog.open)return;
    const {confirmed,labels}=pairing(input);
    const windows=frames.map((frame,i)=>frame&&project(evidence?.[i?'baseline':'target'],frame,input.rows[i],issue,i,confirmed));
    let focus=null,brief;
    const message=find('[data-message]');

    jump.onclick=()=>{body.scrollTop=panel.offsetTop;};
    function redraw(){
      clear.hidden=!focus;
      url.hidden=true;
      find('.sheet-links').innerHTML=!frames[1]&&input.links[1]?'<span>'+labels[1]+'　'+input.links[1]+'</span>':'';
      find('.sheet-tools').hidden=!find('.sheet-links a');
      const svg=sheet(input,windows,focus,title.value,note.value,peer.checked);
      brief=svg.brief;
      title.placeholder=brief.defaultTitle;
      find('.sheet-summary').replaceChildren(reader(svg,input.links));
      const zoom=panel.querySelector('[data-enlarge]')?.checked;
      const together=panel.querySelector('[data-together]')?.checked;
      panel.replaceChildren(tracePanel(svg));
      if(zoom)panel.querySelector('[data-enlarge]').checked=true;
      if(together!=null&&panel.querySelector('[data-together]'))panel.querySelector('[data-together]').checked=together;
      status.textContent='';
    }
    peer.onchange=clear.onclick=()=>{focus=null;redraw();};
    title.oninput=note.oninput=redraw;
    function selectSpot(spot){
      if(Number(spot.closest('[data-side]').dataset.origin)){
        const d=spot.dataset;
        const source=panel.querySelector('[data-side="'+spot.closest('[data-side]').dataset.side+'"]');
        spot=[...source.querySelectorAll('[data-spot]')].find(el=>el.dataset.frameTraceEvent===d.frameTraceEvent&&
          el.dataset.frameTraceSource===d.frameTraceSource&&el.dataset.frameTraceThread===d.frameTraceThread&&
          el.dataset.frameTraceRefkind===d.frameTraceRefkind)||spot;
      }
      const svg=spot.closest('[data-side]');
      const [start,end,name,tid]=JSON.parse(spot.dataset.spot);
      const index=Number(svg.dataset.side);
      if(end<=start)return;
      const origin=Number(svg.dataset.origin);
      focus={index,start:start+origin,end:end+origin,name,tid,id:spot.dataset.frameTraceEvent,spot:spot.dataset.spot,
        source:spot.dataset.frameTraceSource,thread:spot.dataset.frameTraceThread,kind:spot.dataset.frameTraceRefkind};
    }
    panel.onclick=event=>{
      event.stopPropagation();
      const spot=event.target.closest('[data-spot]');
      if(!spot)return;
      selectSpot(spot);
      redraw();
      if(!panel.querySelector('[data-together]:checked'))body.scrollTop=body.scrollHeight;
    };
    panel.onkeydown=event=>{
      if(event.key!=='Enter'&&event.key!==' ')return;
      event.stopPropagation();
      event.preventDefault();
      event.target.dispatchEvent(new MouseEvent('click',{bubbles:true}));
    };
    redraw();
    if(restore?.focus){
      const match=[...panel.querySelectorAll('[data-spot]')].find(s=>{
        const d=s.dataset;
        return JSON.stringify([Number(s.closest('[data-side]').dataset.side),d.frameTraceEvent,d.frameTraceSource,d.frameTraceThread,d.frameTraceRefkind,d.spot])===JSON.stringify(restore.focus);
      });
      if(match)selectSpot(match);
      redraw();
      if(!match)status.textContent='未定位链接中的标记片段，已展示原问题。';
    }
    message.disabled=jump.disabled=standalone.disabled=link.disabled=copy.disabled=save.disabled=false;
    function download(blob,extension){
      const a=document.createElement('a');
      a.href=URL.createObjectURL(blob);a.download='codrax-'+(frames[0].vsync_id??'frame')+'.'+extension;
      a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    }
    standalone.onclick=()=>{
      const svg=sheet(input,windows,focus,title.value,note.value,peer.checked);
      const tracks=tracePanel(svg);
      for(const el of tracks.querySelectorAll('[tabindex]')){
        el.removeAttribute('tabindex');el.removeAttribute('role');
        for(const key of Object.keys(el.dataset))delete el.dataset[key];
      }
      const tools=find('.sheet-tools').cloneNode(true);
      const summary=reader(svg,input.links);
      for(const anchor of [...tools.querySelectorAll('a'),...summary.querySelectorAll('a')]){
        if(['file:','http:','https:'].includes(anchor.protocol))anchor.href=anchor.href;
        else anchor.removeAttribute('href');
      }
      if(!tools.querySelector('a'))tools.hidden=true;
      const html='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>问题证据单 · codrax workbench</title>'+
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\'">'+
        '<meta name="viewport" content="width=device-width,initial-scale=1">'+
        '<style>html{background:#f4f7fb}body{font:14px/1.7 Microsoft YaHei,Arial,sans-serif;margin:28px auto;max-width:1250px;color:#18212f;background:white;border:1px solid #dfe7f0;border-radius:12px;overflow:hidden}header{color:#245cd8;font-weight:600;padding:15px 28px;border-bottom:1px solid #e1e8f1}a,summary{color:#245cd8;cursor:pointer;text-decoration:none}a:hover{text-decoration:underline}.sheet-links,.sheet-tools,body>details{padding:10px 30px}.sheet-links{padding:0 0 20px;display:flex;gap:24px;flex-wrap:wrap}.sheet-distribution{white-space:pre-line;padding:10px;background:#f8faff;overflow-wrap:anywhere}.sheet-links a{padding:6px 10px;border:1px solid #cbdaf5;border-radius:6px}footer{margin-top:12px;padding:12px 30px;background:#fafbfd;color:#63768e;font-size:13px}</style>'+
        '<body class="sheet-export"><header>codrax workbench　/　问题传递</header>'+summary.outerHTML+tracks.outerHTML+tools.outerHTML+
        '<footer>原始 Trace 需要访问对应的本地文件。此页仅包含所选问题的证据。</footer>';
      download(new Blob([html],{type:'text/html;charset=utf-8'}),'html');
      status.textContent='可直接传递导出的 HTML，内含图、问题分布和原始链接，不含 Trace 文件。';
    };
    message.onclick=link.onclick=async event=>{
      const asMessage=event.currentTarget===message;
      const state={...input.locator,peer:peer.checked};
      if(title.value)state.title=title.value;
      if(note.value)state.note=note.value;
      if(focus)state.focus=[focus.index,focus.id,focus.source,focus.thread,focus.kind,focus.spot];
      const href=shareURL(location.href,input.route,state);
      url.value=asMessage?brief.message+(local?'':'\n查看证据 '+href):href;
      url.hidden=false;url.select();
      const hint=local?(asMessage?'请附上独立证据单。':'仅本机相同路径可用。'):
        (asMessage?'已附证据链接。':'')+'持链接可免登录查看证据单和原报告。';
      try{
        if(parent===window&&navigator.clipboard?.writeText)await navigator.clipboard.writeText(url.value);
        else if(!document.execCommand('copy'))throw new Error();
        url.hidden=true;
        status.textContent=(asMessage?'问题描述已复制。':'链接已复制。')+hint;
      }catch{status.textContent='请按 Ctrl+C 复制已选内容。'+hint;}
    };
    copy.onclick=save.onclick=async event=>{
      const copying=event.currentTarget===copy;
      const svg=sheet(input,windows,focus,title.value,note.value,peer.checked);
      status.textContent='正在生成图片…';
      try{
        const image=png(svg);
        if(copying&&navigator.clipboard?.write&&globalThis.ClipboardItem){
          try{
            await navigator.clipboard.write([new ClipboardItem({'image/png':image})]);
            status.textContent='已复制图片，可直接粘贴。';return;
          }catch{ /* The embedded report may not have clipboard permission. */ }
        }
        const blob=await image;
        if(copying||window.parent!==window){
          const img=new Image();
          const reader=new FileReader();
          reader.onload=()=>{img.src=reader.result;panel.replaceChildren(img);body.scrollTop=panel.offsetTop-body.offsetTop;};
          reader.readAsDataURL(blob);
          status.textContent='请右键下方图片复制或另存。修改标题可恢复预览。';
        }else{
          download(blob,'png');
          status.textContent='已请求下载 PNG。';
        }
      }catch(error){status.textContent='图片生成失败。'+error.message;}
    };
  }
  return {open,pairing,project,impact,shareURL,markDifferences,handoff};
})();
