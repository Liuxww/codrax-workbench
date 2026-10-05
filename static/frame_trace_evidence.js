/* Frame-key-bound evidence, not a standalone Trace explorer. */
globalThis.PerfSageFrameTraceEvidence=(()=>{
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=v=>Number(v).toFixed(2);let serial=0;
  const startupWindows=new Map();
  function cropStartup(w,region){
    const pad=Math.max(2,(region.end_ms-region.start_ms)*.15);
    const lo=Math.max(0,region.start_ms-pad),hi=Math.min(w.duration_ms,region.end_ms+pad);
    const tracks=(w.tracks||[]).map(t=>({...t,events:t.events.filter(e=>e.end_ms>lo&&e.start_ms<hi)
      .map(e=>({...e,start_ms:Math.max(e.start_ms,lo)-lo,end_ms:Math.min(e.end_ms,hi)-lo,
        clipped:e.clipped||e.start_ms<lo||e.end_ms>hi}))})).filter(t=>t.events.length);
    return {...w,duration_ms:hi-lo,axis_origin_ms:lo,tracks,
      evidence_events:region.evidence_events||(w.evidence_events||[]).filter(e=>!region.label||e.label===region.label),
      selected_cause:region.label||'',
      overview_phases:(w.overview_phases||[]).filter(p=>p.end_ms>lo&&p.start_ms<hi)
        .map(p=>({...p,start_ms:Math.max(p.start_ms,lo)-lo,end_ms:Math.min(p.end_ms,hi)-lo})),
      milestones:(w.milestones||[]).filter(p=>p.time_ms>=lo&&p.time_ms<=hi)
        .map(p=>({...p,time_ms:p.time_ms-lo})),
      milestones:(w.milestones||[]).filter(m=>m.time_ms>=lo&&m.time_ms<=hi).map(m=>({...m,time_ms:m.time_ms-lo})),
      relations:(w.relations||[]).filter(r=>r.source_ms>=lo&&r.source_ms<=hi&&r.target_ms>=lo&&r.target_ms<=hi)
        .map(r=>({...r,source_ms:r.source_ms-lo,target_ms:r.target_ms-lo}))};
  }
  function startupView(w,label){
    if(!w)return '';
    const key='startup-focus-'+(++serial),regions=w.focus_regions||[];
    startupWindows.set(key,w);
    const x=t=>180+Number(t)/Math.max(.01,w.duration_ms)*920;
    const bands=(items,y,phase=false)=>items.map((s,i)=>{
      const width=Math.max(.6,x(s.end_ms)-x(s.start_ms));
      const detail=`${s.label} · 启动后 ${fmt(s.start_ms)}～${fmt(s.end_ms)} ms · 耗时 ${fmt(s.end_ms-s.start_ms)} ms`;
      const action=` data-startup-stage="${key}" data-stage-index="${phase?'phase:':''}${i}" tabindex="0" role="button" aria-pressed="false" aria-label="${esc(detail)}" style="cursor:pointer"`;
      return `<g${action}><title>${esc(detail)}</title><rect x="${x(s.start_ms)}" y="${y}" width="${width}" height="22" rx="2" fill="${['#7cabc0','#64ac8c','#9c9ebd'][i%3]}"/>${phase||width>65?`<text x="${x(s.start_ms)+4}" y="${y+15}" font-size="11">${esc(phase?s.label:s.label.slice(0,Math.floor(width/12)))}</text>`:''}</g>`;
    }).join('');
    const statuses=w.phase_status||['响应','首帧','完成'].map(label=>({label,duration_ms:null}));
    const phases=`<div class="startup-phase-status">${statuses.map(p=>`<div title="${esc(p.definition||'')}"><strong>${esc(p.label)}</strong><span>${p.duration_ms==null?'未观测':fmt(p.duration_ms)+' ms'}</span></div>`).join('')}</div>`;
    // Unknown milestones have no measurable width. Show their named status
    // above, not an empty bar that resembles a measured startup phase.
    const observed=w.overview_phases||[];
    const phaseRow=observed.length?`<text x="5" y="35" font-size="13">启动阶段</text>${bands(observed,20,true)}`:
      '<text x="180" y="35" font-size="12" fill="#65758b">响应、首帧、完成：送显及完成边界未确认</text>';
    const overview=`<svg style="width:100%;min-width:650px" viewBox="0 0 1140 105" role="img" aria-label="启动全程概览">${phaseRow}<text x="5" y="68" font-size="13">执行流程</text>${bands(w.overview_stages||[],53)}<text x="180" y="98" font-size="11">0 ms</text><text x="1100" y="98" text-anchor="end" font-size="11">${fmt(w.duration_ms)} ms</text></svg>`;
    const initial=regions[0]||{start_ms:0,end_ms:Math.min(150,w.duration_ms)};
    const buttons=regions.map((r,i)=>`<button type="button" class="startup-focus-button" data-startup-focus="${key}" data-region="${i}" aria-pressed="${i===0}" title="${esc(r.label)}">${esc(r.label)} · ${fmt(r.duration_ms)} ms</button>`).join('');
    const picker=observed.length||(w.overview_stages||[]).length?`<label class="startup-stage-picker">阶段／流程 <select data-startup-stage-picker="${key}" aria-label="选择启动阶段或执行流程"><option value="">查看全部</option>${observed.map((s,i)=>`<option value="phase:${i}">${esc(s.label)} · ${fmt(s.start_ms)}～${fmt(s.end_ms)} ms</option>`).join('')}${(w.overview_stages||[]).map((s,i)=>`<option value="${i}">${esc(s.label)} · ${fmt(s.start_ms)}～${fmt(s.end_ms)} ms</option>`).join('')}</select></label><div class="startup-stage-detail" aria-live="polite">点击阶段或流程块查看对应问题；过小的块可通过上方列表选择。</div>`:'';
    return `<div data-startup-focus-panel="${key}">${phases}<div style="overflow:auto">${overview}</div>${picker}<div class="startup-focus-options">${buttons}</div><div class="startup-focus-local">${windowView(cropStartup(w,initial),'局部放大 · '+fmt(initial.start_ms)+' ～ '+fmt(initial.end_ms)+' ms',true)}</div>${windowView(w,'完整时序（按需展开）',false)}</div>`;
  }
  function sliceLanes(events){
    const lanes=new Map(),ends=[];
    const ordered=[...events].sort((a,b)=>Number(a.start_ms)-Number(b.start_ms)||
      Number(b.end_ms)-Number(b.start_ms)-(Number(a.end_ms)-Number(a.start_ms))||
      Number(a.depth||0)-Number(b.depth||0));
    if(events.some(event=>event.parent_event_id)){
      const byId=new Map(events.map(event=>[String(event.id),event]));
      const groups=new Map();
      function ancestry(event){
        const chain=[event],seen=new Set([String(event.id)]);
        let current=event;
        while(current.parent_event_id){
          const parent=byId.get(String(current.parent_event_id));
          if(!parent||seen.has(String(parent.id))||Number(parent.start_ms)>Number(current.start_ms)+1e-6||
             Number(parent.end_ms)<Number(current.end_ms)-1e-6)break;
          chain.unshift(parent);seen.add(String(parent.id));current=parent;
        }
        return chain;
      }
      for(const event of ordered){
        const chain=ancestry(event),root=chain[0];
        if(!groups.has(root))groups.set(root,[]);
        groups.get(root).push({event,depth:chain.length-1});
      }
      for(const [root,items] of [...groups.entries()].sort((a,b)=>Number(a[0].start_ms)-Number(b[0].start_ms))){
        const localEnds=[],localLanes=new Map();
        for(const {event,depth} of items.sort((a,b)=>a.depth-b.depth||Number(a.event.start_ms)-Number(b.event.start_ms))){
          const start=Number(event.start_ms),end=Math.max(start,Number(event.end_ms));
          let lane=depth;
          while(localEnds[lane]!=null&&localEnds[lane]>start+1e-6)lane++;
          localEnds[lane]=end;localLanes.set(event,lane);
        }
        const start=Number(root.start_ms),end=Number(root.end_ms);
        let base=0;
        while(localEnds.some((_,offset)=>ends[base+offset]!=null&&ends[base+offset]>start+1e-6))base++;
        for(let offset=0;offset<localEnds.length;offset++)ends[base+offset]=end;
        for(const {event} of items)lanes.set(event,base+localLanes.get(event));
      }
      return {lanes,height:Math.max(1,ends.length)*22};
    }
    for(const event of ordered){
      const start=Number(event.start_ms),end=Math.max(start,Number(event.end_ms));
      let lane=Math.max(0,Math.min(24,Number(event.depth)||0));
      while(ends[lane]!=null&&ends[lane]>start+1e-6)lane++;
      ends[lane]=end;lanes.set(event,lane);
    }
    return {lanes,height:Math.max(1,ends.length)*22};
  }
  function windowView(w,label,open){
    if(!w)return '';
    const id='frame-evidence-'+(++serial),duration=Math.max(.01,w.duration_ms),x=t=>180+t/duration*920;
    let y=35,pieces=[],anchors=new Map();
    if(w.source_kind==='startup_trace_facts'){
      pieces.push('<text x="5" y="49" font-size="13">启动阶段</text>');
      const phases=w.overview_phases||[];
      for(const p of phases){
        const detail=`${p.label}：${fmt(p.start_ms+(w.axis_origin_ms||0))} ～ ${fmt(p.end_ms+(w.axis_origin_ms||0))} ms`;
        pieces.push(`<g data-frame-trace-detail="${esc(detail)}" tabindex="0" role="button"><rect x="${x(p.start_ms)}" y="35" width="${Math.max(.6,x(p.end_ms)-x(p.start_ms))}" height="20" fill="none" stroke="#65758b"/><text x="${x(p.start_ms)+4}" y="49" font-size="11">${esc(p.label)}</text><title>${esc(detail)}</title></g>`);
      }
      if(!phases.length)pieces.push('<text x="180" y="49" font-size="11">响应 / 首帧 / 完成：边界未观测</text>');
      y=75;
    }
    const evidence=new Map(),tone=rank=>rank===2?'#b66d00':rank===3?'#6951a5':'#c92539';
    for(const item of w.evidence_events||[]){const key=String(item.id),old=evidence.get(key);
      evidence.set(key,{label:old?old.label+'；'+item.label:item.label,
        rank:Math.min(old?.rank??3,Number(item.rank||1))});}
    const evidenceRelations=new Set((w.evidence_relations||[]).map(String));
    const wakeupChain=w.evidence_kind==='wakeup_chain';
    // Counters are not function spans. Hide them in every evidence view,
    // including older payloads that mixed print C markers into slice tracks.
    const displayTracks=[];
    for(const track of w.tracks||[]){
      if(['counter','async'].includes(track.kind)||String(track.thread_key||'').startsWith('async:'))continue;
      const events=(track.events||[]).filter(event=>!['S','F','C'].includes(event.marker_type)&&
        !['S','F','C'].includes(event.ph)&&!['counter','async'].includes(event.kind)&&!event.async_marker&&
        !/^\s*(?:H:\s*)?(?:print\s*:?\s*[SFC]\b|[SFC]\s*\|)/.test(String(event.name||'')));
      if(events.length)displayTracks.push({...track,events});
    }
    const byThread=new Map();
    for(const track of displayTracks){if(!byThread.has(track.thread_key))byThread.set(track.thread_key,[]);byThread.get(track.thread_key).push(track);}
    const threadRank=key=>{const index=(w.thread_order||[]).indexOf(key);return index<0?Number.MAX_SAFE_INTEGER:index;};
    const orderedThreads=[...byThread.entries()].sort((a,b)=>
      (a[0]===String(w.main_thread_key)?-1:0)-(b[0]===String(w.main_thread_key)?-1:0)||
      threadRank(a[0])-threadRank(b[0]));
    orderedThreads.forEach(([key,tracks])=>{
      anchors.set(key,y+10);
      const fullName=tracks[0].thread_name;
      const nameParts=fullName.split(' · TID ');
      const nameLines=w.source_kind==='startup_trace_facts'?
        [...(nameParts[0].match(/.{1,23}/gu)||['']),...(nameParts[1]?['TID '+nameParts[1]]:[])]:[fullName];
      pieces.push(`<text x="5" y="${y+13}" font-size="13" font-weight="600"><title>${esc(fullName)}</title>${nameLines.map((line,i)=>`<tspan x="5" dy="${i?16:0}">${esc(line)}</tspan>`).join('')}</text>`);
      tracks.sort((a,b)=>a.kind==='state'?-1:b.kind==='state'?1:0).forEach(track=>{
        const layout=track.kind==='slice'?sliceLanes(track.events||[]):null;
        const height=track.kind==='state'||track.kind==='wakeup'?24:layout?layout.height:Math.max(1,...track.events.map(e=>e.depth+1))*22;
        track.events.forEach(e=>{
          const yy=y+(track.kind==='state'||track.kind==='wakeup'?0:(layout?layout.lanes.get(e):e.depth)*22),color=track.kind==='wakeup'?'#c92539':track.kind==='dependency'?'#9c75c3':track.kind==='slice'?'#7cabc0':e.name==='Running'?'#64ac8c':/^R/.test(e.name)?'#e0aa56':'#b5bdc9';
          const key=evidence.get(String(e.id));
          const outlineEvidence=key&&(!wakeupChain||(w.source_kind==='startup_trace_facts'&&w.selected_cause));
          const point=track.kind==='wakeup';
          const origin=w.axis_origin_ms||0;
          const text=`${key?'关键证据 · '+key.label+'；':''}${tracks[0].thread_name} · ${e.name}：${point?fmt(e.start_ms+origin)+' ms':fmt(e.start_ms+origin)+' ～ '+fmt(e.end_ms+origin)+' ms；窗口内耗时 '+fmt(e.end_ms-e.start_ms)+' ms'}${e.open_end?'；事件结束未知':e.clipped?'；事件被窗口截断':''}`;
          const width=Math.max(.6,(e.end_ms-e.start_ms)/duration*920);
          if(point&&wakeupChain)return;
          pieces.push(`<g data-frame-trace-detail="${esc(text)}" tabindex="0" role="button" aria-label="${esc(text)}" opacity="${evidence.size && !key ? 0.48 : 1}">${point?`<circle cx="${x(e.start_ms)}" cy="${yy+9}" r="5" fill="${color}"/>`:`<rect x="${x(e.start_ms)}" y="${yy}" width="${width}" height="18" rx="2" fill="${color}" ${outlineEvidence?`stroke="${tone(key.rank)}" stroke-width="3"`:''}/>`}<title>${esc(text)}</title>${!wakeupChain&&!point&&key&&width>11?`<circle cx="${x(e.start_ms)+5}" cy="${yy+5}" r="3" fill="${tone(key.rank)}"/>`:''}${!point&&width>70?`<text x="${x(e.start_ms)+3}" y="${yy+13}" font-size="10" ${key&&wakeupChain&&!outlineEvidence?`font-weight="700" fill="${tone(key.rank)}"`:''} pointer-events="none">${esc(e.name.slice(0,Math.floor(width/7)-1))}</text>`:''}</g>`);
        });y+=height+4;
      });y+=25;
    });
    const arrow=[];
    (w.relations||[]).forEach((r,j)=>{
      if(!anchors.has(r.source_thread)||!anchors.has(r.target_thread))return;
      const a=x(r.source_ms),b=x(r.target_ms),sy=anchors.get(r.source_thread),ty=anchors.get(r.target_thread),bend=15+j*8;
      const kind=r.kind==='wakeup'?'调度唤醒':'事件关联',detail=`${kind}：${r.label}；${fmt(r.source_ms+(w.axis_origin_ms||0))} → ${fmt(r.target_ms+(w.axis_origin_ms||0))} ms；依据 ${r.evidence_id}`;
      const key=evidenceRelations.has(String(r.id));
      arrow.push(`<path d="M ${a} ${sy} C ${a+bend} ${sy},${b+bend} ${ty},${b} ${ty}" fill="none" stroke="${key?'#c92539':r.kind==='wakeup'?'#744ca0':'#1d657d'}" stroke-width="${key?4:2}" ${r.kind==='flow'?'stroke-dasharray="5 3"':''} marker-end="url(#${id})" data-frame-trace-detail="${esc(detail)}" tabindex="0" role="button" aria-label="${esc(detail)}"><title>${esc(detail)}</title></path>`);
    });
    let axis='';for(let i=0;i<=6;i++)axis+=`<text x="${x(duration*i/6)}" y="18" text-anchor="middle" font-size="10">${fmt(duration*i/6+(w.axis_origin_ms||0))} ms</text><line x1="${x(duration*i/6)}" x2="${x(duration*i/6)}" y1="27" y2="${y}" stroke="#e8edf2"/>`;
    for(const mark of w.milestones||[])axis+=`<line x1="${x(mark.time_ms)}" x2="${x(mark.time_ms)}" y1="27" y2="${y}" stroke="#7a8797" stroke-dasharray="5 4"><title>${esc(mark.label)} · ${fmt(mark.time_ms)} ms</title></line><text x="${x(mark.time_ms)}" y="30" font-size="10" text-anchor="${mark.time_ms>duration*.85?'end':'start'}">${esc(mark.label)}</text>`;
    const focus=w.focus&&!wakeupChain?`<rect x="${x(w.focus.start_ms)}" y="28" width="${(w.focus.end_ms-w.focus.start_ms)/duration*920}" height="${y-28}" fill="#fff1d6" opacity=".6"/>`:'';
    const intervalBoundary=w.source_kind==='fence_window_cohort'&&w.focus?
      `<line x1="${x(w.focus.start_ms)}" x2="${x(w.focus.start_ms)}" y1="27" y2="${y}" stroke="#bd7a22" stroke-width="2" stroke-dasharray="5 4"/>`:'';
    const unavailable=Object.values(w.relation_extraction||{}).includes('unavailable');
    const causes=w.evidence_causes||[];
    const legend=causes.length?causes.map(item=>`<span class="frame-trace-cause"><i style="border-color:${tone(Number(item.rank))}"></i><strong>${esc(item.rank)}. ${esc(item.title)}</strong></span>`).join('')
      :`<span class="frame-trace-cause"><i></i><strong>${esc(w.evidence_cause||'关键证据')}</strong></span>`;
    return `<details class="frame-trace-side" ${open?'open':''}><summary>${label}${w.source_kind==='startup_trace_facts'&&label==='完整时序（按需展开）'?'':' · '+(wakeupChain?'唤醒链':w.source_kind==='fence_window_cohort'?'区间及前序关键线程时序':'关键线程时序')}${evidence.size?` <span class="frame-trace-key-count">${wakeupChain?evidenceRelations.size+' 条唤醒关系':evidence.size+' 处关键事件'}</span>`:''}</summary>${w.source_kind==='fence_window_cohort'?'<div class="frame-trace-key-label">前序区间　│　观测区间（浅黄）</div>':''}${evidence.size?`<div class="frame-trace-key-label">${legend}<span>${wakeupChain?'红线为逐级唤醒关系；彩色函数名对应补充根因':w.source_kind==='fence_window_cohort'?'红框标记绘帧、Buffer 提交及间隔超过2帧的 PresentFence':'彩色边框对应编号根因，其余为上下文'}</span></div>`:''}<div style="overflow:auto"><svg style="width:100%;min-width:800px" viewBox="0 0 1140 ${y}" role="img" aria-label="${label}线程等待与关联事件"><defs><marker id="${id}" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6" fill="#475569"/></marker></defs>${axis}${focus}${intervalBoundary}${pieces.join('')}${arrow.join('')}</svg></div><p>${w.source_kind==='fence_window_cohort'?'同轴展示已观测的绘帧、Buffer 提交与 PresentFence 等待；无打点不等于线程未活动。':w.relations?.length?`已提取 ${w.relations.length} 条关联；点击连线看依据。`:'未取得可验证的线程关联事件，仅展示同期轨道，不绘制阻塞箭头。'}${unavailable?' 部分关联表不可用。':''}${w.truncated||w.relations_truncated?' 达到提取上限，图中证据不完整。':''}</p></details>`;
  }
  function render(frame){const evidence=frame.trace_evidence;if(!evidence)return '';
    if(evidence.startup)return `<section class="frame-trace-evidence"><h4>${esc(evidence.title)}</h4><div class="startup-timeline-legend"><span style="--c:#64ac8c">Running</span><span style="--c:#e0aa56">Runnable</span><span style="--c:#b5bdc9">等待</span><span style="--c:#7cabc0">函数调用栈</span><span style="--c:#c92539">关键耗时与唤醒关系</span></div>${startupView(evidence.target,evidence.single_group?'启动过程':'启动记录')}<p class="frame-trace-detail">点击函数、状态或关联线查看证据。</p></section>`;
    const cohort=evidence.target?.source_kind==='fence_window_cohort';
    return `<section class="frame-trace-evidence"><h4>${esc(evidence.title||'支撑本帧结论的 Trace 证据')}</h4><p>${esc(evidence.description||'根据本帧结论筛选的原始 Trace 片段')}</p><p>${cohort?'绿色 Running · 橙色 Runnable · 灰色等待 · 蓝色函数；虚线分隔前序与观测区间。':(evidence.target?.evidence_kind==='wakeup_chain'?'灰色为主线程等待 · 紫色为依赖线程等待 · 红线为逐级唤醒关系。连线证明观测到唤醒，不单独证明锁归属。':'绿色 Running · 橙色 Runnable · 灰色等待 · 蓝色函数；浅黄为关注区间。虚线为事件关联，实线为调度唤醒，均不单独证明锁归属。')+'两版本时间轴独立。'}</p>${windowView(evidence.target,cohort?'当前 Trace':'目标版本',true)}${windowView(evidence.baseline,'基线版本',false)}<p class="frame-trace-detail">点击函数、状态或关联线查看证据。</p></section>`;
  }
  if(typeof document!=='undefined'){
    const filterStageProblems=(panel,stage)=>{
      const article=panel.closest('article');if(!article)return;
      let count=0;
      article.querySelectorAll('[data-startup-problem-start]').forEach(item=>{
        if(item.dataset.startupProblemStart==null)return;
        const visible=!stage||(Number(item.dataset.startupProblemEnd)>stage.start_ms&&Number(item.dataset.startupProblemStart)<stage.end_ms);
        item.hidden=!visible;if(visible)count++;
      });
      const status=article.querySelector('[data-startup-problem-status]');
      if(status){status.hidden=!stage;status.textContent=stage?(count?'当前阶段／流程的问题':'该阶段／流程未提取到具体问题'):'';}
    };
    const selectStage=(node,key,index)=>{
      const w=startupWindows.get(key),isPhase=String(index).startsWith('phase:');
      const stage=isPhase?w?.overview_phases?.[Number(String(index).slice(6))]:w?.overview_stages?.[Number(index)];if(!stage)return;
      const panel=node.closest('[data-startup-focus-panel]');
      panel.startupSelection=stage;
      filterStageProblems(panel,stage);
      const candidates=(w.focus_regions||[]).map((r,i)=>({region:r,index:i,overlap:Math.min(r.end_ms,stage.end_ms)-Math.max(r.start_ms,stage.start_ms)}))
        .filter(r=>r.overlap>0).sort((a,b)=>b.overlap-a.overlap);
      const selected=candidates[0];
      panel.querySelectorAll('[data-startup-focus]').forEach(button=>{
        const region=w.focus_regions?.[Number(button.dataset.region)];
        button.hidden=!region||region.end_ms<=stage.start_ms||region.start_ms>=stage.end_ms;
        button.setAttribute('aria-pressed',String(!!selected&&Number(button.dataset.region)===selected.index));
      });
      const region=selected?selected.region:stage;
      panel.querySelector('.startup-focus-local').innerHTML=windowView(cropStartup(w,region),'局部放大 · '+fmt(region.start_ms)+' ～ '+fmt(region.end_ms)+' ms',true);
      const phases=(w.overview_phases||[]).filter(p=>p.end_ms>stage.start_ms&&p.start_ms<stage.end_ms).map(p=>p.label);
      panel.querySelector('.startup-stage-detail').textContent=`${!isPhase&&phases.length?phases.join(' / ')+' · ':''}${stage.label} · 启动后 ${fmt(stage.start_ms)}～${fmt(stage.end_ms)} ms · 耗时 ${fmt(stage.end_ms-stage.start_ms)} ms`;
      panel.querySelector('[data-startup-stage-picker]').value=String(index);
      panel.querySelectorAll('[data-startup-stage]').forEach(g=>{
        const selected=String(g.dataset.stageIndex)===String(index);
        g.setAttribute('aria-pressed',String(selected));
        g.querySelector('rect').setAttribute('stroke',selected?'#2f6fed':'none');
        g.querySelector('rect').setAttribute('stroke-width',selected?'2':'0');
      });
    };
    const inspectStage=e=>{
      const node=e.target.closest('[data-startup-stage]');if(!node)return;
      if(e.type==='keydown'){if(!['Enter',' '].includes(e.key))return;e.preventDefault();}
      selectStage(node,node.dataset.startupStage,node.dataset.stageIndex);
    };
    document.addEventListener('click',inspectStage);document.addEventListener('keydown',inspectStage);
    document.addEventListener('change',e=>{
      const picker=e.target.closest('[data-startup-stage-picker]');
      if(picker&&picker.value!=='')selectStage(picker,picker.dataset.startupStagePicker,picker.value);
      else if(picker){
        const panel=picker.closest('[data-startup-focus-panel]');filterStageProblems(panel,null);
        panel.startupSelection=null;
        panel.querySelectorAll('[data-startup-focus]').forEach(button=>{button.hidden=false;button.setAttribute('aria-pressed',String(Number(button.dataset.region)===0));});
        const w=startupWindows.get(picker.dataset.startupStagePicker),region=w?.focus_regions?.[0]||{start_ms:0,end_ms:Math.min(150,w.duration_ms)};
        panel.querySelector('.startup-focus-local').innerHTML=windowView(cropStartup(w,region),'局部放大 · '+fmt(region.start_ms)+' ～ '+fmt(region.end_ms)+' ms',true);
        panel.querySelectorAll('[data-startup-stage]').forEach(g=>{g.setAttribute('aria-pressed','false');g.querySelector('rect').setAttribute('stroke','none');});
        panel.querySelector('.startup-stage-detail').textContent='点击阶段或流程块查看对应问题；过小的块可通过上方列表选择。';
      }
    });
    document.addEventListener('click',e=>{
      const button=e.target.closest('[data-startup-focus]');if(!button)return;
      const w=startupWindows.get(button.dataset.startupFocus),region=w?.focus_regions?.[Number(button.dataset.region)];
      if(!region)return;
      const panel=button.closest('[data-startup-focus-panel]');
      const visibleRegion=region;
      panel.querySelector('.startup-focus-local').innerHTML=windowView(cropStartup(w,visibleRegion),'局部放大 · '+fmt(visibleRegion.start_ms)+' ～ '+fmt(visibleRegion.end_ms)+' ms',true);
      panel.querySelectorAll('[data-startup-focus]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
    });
    const inspect=e=>{if(e.type==='keydown'&&!['Enter',' '].includes(e.key))return;const node=e.target.closest('[data-frame-trace-detail]');if(!node)return;if(e.type==='keydown')e.preventDefault();node.closest('.frame-trace-evidence').querySelector('.frame-trace-detail').textContent=node.dataset.frameTraceDetail;};
    document.addEventListener('click',inspect);document.addEventListener('keydown',inspect);
  }
  return {render};
})();
