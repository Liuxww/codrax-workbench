/* Frame-key-bound evidence, not a standalone Trace explorer. */
globalThis.PerfSageFrameTraceEvidence=(()=>{
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=v=>Number(v).toFixed(2);let serial=0;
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
    const evidence=new Map(),tone=rank=>rank===2?'#b66d00':rank===3?'#6951a5':'#c92539';
    for(const item of w.evidence_events||[]){const key=String(item.id),old=evidence.get(key);
      evidence.set(key,{label:old?old.label+'；'+item.label:item.label,
        rank:Math.min(old?.rank??3,Number(item.rank||1))});}
    const evidenceRelations=new Set((w.evidence_relations||[]).map(String));
    const wakeupChain=w.evidence_kind==='wakeup_chain';
    const byThread=new Map();
    for(const track of w.tracks||[]){if(!byThread.has(track.thread_key))byThread.set(track.thread_key,[]);byThread.get(track.thread_key).push(track);}
    const orderedThreads=[...byThread.entries()].sort((a,b)=>
      (a[0]===String(w.main_thread_key)?-1:0)-(b[0]===String(w.main_thread_key)?-1:0));
    orderedThreads.forEach(([key,tracks])=>{
      anchors.set(key,y+10);pieces.push(`<text x="5" y="${y+13}" font-size="13" font-weight="600">${esc(tracks[0].thread_name)}</text>`);
      tracks.sort((a,b)=>a.kind==='state'?-1:b.kind==='state'?1:0).forEach(track=>{
        const layout=track.kind==='slice'?sliceLanes(track.events||[]):null;
        const height=track.kind==='state'||track.kind==='wakeup'?24:layout?layout.height:Math.max(1,...track.events.map(e=>e.depth+1))*22;
        track.events.forEach(e=>{
          const yy=y+(track.kind==='state'||track.kind==='wakeup'?0:(layout?layout.lanes.get(e):e.depth)*22),color=track.kind==='wakeup'?'#c92539':track.kind==='dependency'?'#9c75c3':track.kind==='slice'?'#7cabc0':e.name==='Running'?'#64ac8c':/^R/.test(e.name)?'#e0aa56':'#b5bdc9';
          const key=evidence.get(String(e.id));
          const point=track.kind==='wakeup';
          const text=`${key?'关键证据 · '+key.label+'；':''}${tracks[0].thread_name} · ${e.name}：${point?fmt(e.start_ms)+' ms':fmt(e.start_ms)+' ～ '+fmt(e.end_ms)+' ms；窗口内耗时 '+fmt(e.end_ms-e.start_ms)+' ms'}${e.open_end?'；事件结束未知':e.clipped?'；事件被窗口截断':''}`;
          const width=Math.max(.6,(e.end_ms-e.start_ms)/duration*920);
          if(point&&wakeupChain)return;
          pieces.push(`<g data-frame-trace-detail="${esc(text)}" tabindex="0" role="button" aria-label="${esc(text)}" opacity="${evidence.size && !key ? 0.48 : 1}">${point?`<circle cx="${x(e.start_ms)}" cy="${yy+9}" r="5" fill="${color}"/>`:`<rect x="${x(e.start_ms)}" y="${yy}" width="${width}" height="18" rx="2" fill="${color}" ${key&&!wakeupChain?`stroke="${tone(key.rank)}" stroke-width="3"`:''}/>`}<title>${esc(text)}</title>${!wakeupChain&&!point&&key&&width>11?`<circle cx="${x(e.start_ms)+5}" cy="${yy+5}" r="3" fill="${tone(key.rank)}"/>`:''}${!point&&width>70?`<text x="${x(e.start_ms)+3}" y="${yy+13}" font-size="10" ${key&&wakeupChain?`font-weight="700" fill="${tone(key.rank)}"`:''} pointer-events="none">${esc(e.name.slice(0,Math.floor(width/7)-1))}</text>`:''}</g>`);
        });y+=height+4;
      });y+=25;
    });
    const arrow=[];
    (w.relations||[]).forEach((r,j)=>{
      if(!anchors.has(r.source_thread)||!anchors.has(r.target_thread))return;
      const a=x(r.source_ms),b=x(r.target_ms),sy=anchors.get(r.source_thread),ty=anchors.get(r.target_thread),bend=15+j*8;
      const kind=r.kind==='wakeup'?'调度唤醒':'事件关联',detail=`${kind}：${r.label}；${fmt(r.source_ms)} → ${fmt(r.target_ms)} ms；依据 ${r.evidence_id}`;
      const key=evidenceRelations.has(String(r.id));
      arrow.push(`<path d="M ${a} ${sy} C ${a+bend} ${sy},${b+bend} ${ty},${b} ${ty}" fill="none" stroke="${key?'#c92539':r.kind==='wakeup'?'#744ca0':'#1d657d'}" stroke-width="${key?4:2}" ${r.kind==='flow'?'stroke-dasharray="5 3"':''} marker-end="url(#${id})" data-frame-trace-detail="${esc(detail)}" tabindex="0" role="button" aria-label="${esc(detail)}"><title>${esc(detail)}</title></path>`);
    });
    let axis='';for(let i=0;i<=6;i++)axis+=`<text x="${x(duration*i/6)}" y="18" text-anchor="middle" font-size="10">${fmt(duration*i/6)} ms</text><line x1="${x(duration*i/6)}" x2="${x(duration*i/6)}" y1="27" y2="${y}" stroke="#e8edf2"/>`;
    const focus=w.focus&&!wakeupChain?`<rect x="${x(w.focus.start_ms)}" y="28" width="${(w.focus.end_ms-w.focus.start_ms)/duration*920}" height="${y-28}" fill="#fff1d6" opacity=".6"/>`:'';
    const intervalBoundary=w.source_kind==='fence_window_cohort'&&w.focus?
      `<line x1="${x(w.focus.start_ms)}" x2="${x(w.focus.start_ms)}" y1="27" y2="${y}" stroke="#bd7a22" stroke-width="2" stroke-dasharray="5 4"/>`:'';
    const unavailable=Object.values(w.relation_extraction||{}).includes('unavailable');
    const causes=w.evidence_causes||[];
    const legend=causes.length?causes.map(item=>`<span class="frame-trace-cause"><i style="border-color:${tone(Number(item.rank))}"></i><strong>${esc(item.rank)}. ${esc(item.title)}</strong></span>`).join('')
      :`<span class="frame-trace-cause"><i></i><strong>${esc(w.evidence_cause||'关键证据')}</strong></span>`;
    return `<details class="frame-trace-side" ${open?'open':''}><summary>${label} · ${wakeupChain?'唤醒链':w.source_kind==='fence_window_cohort'?'区间及前序关键线程时序':'关键线程时序'}${evidence.size?` <span class="frame-trace-key-count">${wakeupChain?evidenceRelations.size+' 条唤醒关系':evidence.size+' 处关键事件'}</span>`:''}</summary>${w.source_kind==='fence_window_cohort'?'<div class="frame-trace-key-label">前序区间　│　观测区间（浅黄）</div>':''}${evidence.size?`<div class="frame-trace-key-label">${legend}<span>${wakeupChain?'红线为逐级唤醒关系；彩色函数名对应补充根因':w.source_kind==='fence_window_cohort'?'红框标记绘帧、Buffer 提交和 PresentFence 等待':'彩色边框对应编号根因，其余为上下文'}</span></div>`:''}<div style="overflow:auto"><svg style="width:100%;min-width:800px" viewBox="0 0 1140 ${y}" role="img" aria-label="${label}线程等待与关联事件"><defs><marker id="${id}" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6" fill="#475569"/></marker></defs>${axis}${focus}${intervalBoundary}${pieces.join('')}${arrow.join('')}</svg></div><p>${w.source_kind==='fence_window_cohort'?'同轴展示已观测的绘帧、Buffer 提交与 PresentFence 等待；无打点不等于线程未活动。':w.relations?.length?`已提取 ${w.relations.length} 条关联；点击连线看依据。`:'未取得可验证的线程关联事件，仅展示同期轨道，不绘制阻塞箭头。'}${unavailable?' 部分关联表不可用。':''}${w.truncated||w.relations_truncated?' 达到提取上限，图中证据不完整。':''}</p></details>`;
  }
  function render(frame){const evidence=frame.trace_evidence;if(!evidence)return '';
    const cohort=evidence.target?.source_kind==='fence_window_cohort';
    return `<section class="frame-trace-evidence"><h4>${esc(evidence.title||'支撑本帧结论的 Trace 证据')}</h4><p>${esc(evidence.description||'根据本帧结论筛选的原始 Trace 片段')}</p><p>${cohort?'绿色 Running · 橙色 Runnable · 灰色等待 · 蓝色函数；虚线分隔前序与观测区间。':(evidence.target?.evidence_kind==='wakeup_chain'?'灰色为主线程等待 · 紫色为依赖线程等待 · 红线为逐级唤醒关系。连线证明观测到唤醒，不单独证明锁归属。':'绿色 Running · 橙色 Runnable · 灰色等待 · 蓝色函数；浅黄为关注区间。虚线为事件关联，实线为调度唤醒，均不单独证明锁归属。')+'两版本时间轴独立。'}</p>${windowView(evidence.target,cohort?'当前 Trace':'目标版本',true)}${windowView(evidence.baseline,'基线版本',false)}<p class="frame-trace-detail">点击函数、状态或关联线查看证据。</p></section>`;
  }
  if(typeof document!=='undefined'){
    const inspect=e=>{if(e.type==='keydown'&&!['Enter',' '].includes(e.key))return;const node=e.target.closest('[data-frame-trace-detail]');if(!node)return;if(e.type==='keydown')e.preventDefault();node.closest('.frame-trace-evidence').querySelector('.frame-trace-detail').textContent=node.dataset.frameTraceDetail;};
    document.addEventListener('click',inspect);document.addEventListener('keydown',inspect);
  }
  return {render};
})();
