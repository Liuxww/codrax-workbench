/* Frame-key-bound evidence, not a standalone Trace explorer. */
globalThis.PerfSageFrameTraceEvidence=(()=>{
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=v=>Number(v).toFixed(2);let serial=0;
  function runningPriority(e,origin){
    if(!/^running$/i.test(e.name))return '';
    // Startup zooms can crop a saved event again; show only visible priority spans.
    const spans=(e.priority_segments||[]).map(s=>({...s,
      start_ms:Math.max(e.start_ms,s.start_ms),end_ms:Math.min(e.end_ms,s.end_ms)}))
      .filter(s=>s.end_ms>s.start_ms);
    const value=s=>Number.isFinite(s.priority)?String(s.priority):'未记录';
    const values=new Set(spans.map(value));
    if(!spans.length)return '；调度优先级：未记录';
    if(values.size===1)return '；调度优先级：'+value(spans[0]);
    return '；调度优先级：'+spans.map(s=>`${fmt(s.start_ms+origin)} ～ ${fmt(s.end_ms+origin)} ms：${value(s)}`).join('；');
  }
  function causeTitle(value){
    return String(value??'').replace(/(^|，)([^，]+)高负载/g,(_,separator,raw)=>{
      if(Array.from(raw).length<=15||/^(?:(?:构建|复用构建|更新|创建|布局|渲染更新|测量) .*(?:组件|节点|任务)|(?:UI|组件重新渲染|组件出现回调).*（.*）|.+组件(?:状态更新|复用构建|测量|布局|渲染更新))$/u.test(raw))return separator+raw+'高负载';
      // Strip a C++ signature/namespace for display only, never for identity.
      let name=raw;
      if(raw.includes('::'))name=raw.split('(')[0].trim().split('::').pop().trim().split(/\s+/).pop();
      const chars=Array.from(name);
      return separator+(chars.length>15?chars.slice(0,14).join('')+'…':name)+'高负载';
    });
  }
  const startupWindows=new Map();
  const startupSupport=w=>w?.source_kind==='startup_trace_facts'||w?.preview_profile==='startup_support_evidence/1';
  const lazyEvidence=new Map();
  async function decompressEvidence(encoded){
    if(typeof DecompressionStream!=='function')throw new Error('当前浏览器不支持解压报告证据，请使用新版浏览器');
    const bytes=Uint8Array.from(atob(encoded),char=>char.charCodeAt(0));
    const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Response(stream).json();
  }
  function savedEvidence(key,decode=value=>value){
    if(lazyEvidence.has(key)){
      const cached=lazyEvidence.get(key);lazyEvidence.delete(key);lazyEvidence.set(key,cached);return cached;
    }
    const node=typeof document!=='undefined'?document.getElementById(key):null;
    if(!node)throw new Error('报告证据数据缺失');
    const value=node.type==='application/gzip'
      ? decompressEvidence(node.textContent)
      : decode(JSON.parse(node.textContent));
    lazyEvidence.set(key,value);
    while(lazyEvidence.size>8)lazyEvidence.delete(lazyEvidence.keys().next().value);
    return value;
  }
  function unpackEvidence(evidence){
    if(!evidence)return evidence;
    let result=evidence;
    for(const side of ['target','baseline']){
      const window=evidence[side];
      if(!window?.evidence_events?.some(mark=>Array.isArray(mark.events)))continue;
      if(result===evidence)result={...evidence};
      result[side]={...window,evidence_events:window.evidence_events.flatMap(mark=>{
        if(!Array.isArray(mark.events))return [mark];
        const {events,...common}=mark;
        return events.map(event=>({...common,...event}));
      })};
    }
    return result;
  }
  function resolveEvidence(frame){
    const value=frame.trace_evidence,key=value?._codrax_lazy_evidence;
    return key?savedEvidence(key,resolveWindows):resolveWindows(value);
  }
  function resolveWindows(evidence){
    if(!evidence)return evidence;
    const targetKey=evidence.target?._codrax_lazy_window;
    const baselineKey=evidence.baseline?._codrax_lazy_window;
    if(!targetKey&&!baselineKey)return unpackEvidence(evidence);
    const target=targetKey?savedEvidence(targetKey):evidence.target;
    const baseline=baselineKey?savedEvidence(baselineKey):evidence.baseline;
    if(target?.then||baseline?.then){
      return Promise.all([target,baseline]).then(([target,baseline])=>
        unpackEvidence({...evidence,target,baseline}));
    }
    return unpackEvidence({...evidence,target,baseline});
  }
  function cropStartup(w,region){
    const pad=region.phase_overview?0:Math.max(2,(region.end_ms-region.start_ms)*.15);
    const lo=Math.max(0,region.start_ms-pad),hi=Math.min(w.duration_ms,region.end_ms+pad);
    const tracks=(w.tracks||[]).map(t=>({...t,events:t.events.filter(e=>e.end_ms>lo&&e.start_ms<hi)
      .map(e=>({...e,start_ms:Math.max(e.start_ms,lo)-lo,end_ms:Math.min(e.end_ms,hi)-lo,
        ...(e.priority_segments&&{priority_segments:e.priority_segments.map(s=>({...s,
          start_ms:s.start_ms-lo,end_ms:s.end_ms-lo}))}),
        clipped:e.clipped||e.start_ms<lo||e.end_ms>hi})),
      omitted_state_ranges:(t.omitted_state_ranges||[]).filter(s=>s.end_ms>lo&&s.start_ms<hi)
        .map(s=>({start_ms:Math.max(s.start_ms,lo)-lo,end_ms:Math.min(s.end_ms,hi)-lo}))})).filter(t=>t.events.length);
    const supplySpans=spans=>(spans||[]).filter(s=>s.end_ms>lo&&s.start_ms<hi).map(s=>({...s,
      start_ms:Math.max(s.start_ms,lo)-lo,end_ms:Math.min(s.end_ms,hi)-lo,
      clipped:s.clipped||s.start_ms<lo||s.end_ms>hi}));
    return {...w,duration_ms:hi-lo,axis_origin_ms:lo,tracks,
      supply_bands:(w.supply_bands||[]).map(b=>({...b,segments:supplySpans(b.segments),unknown:supplySpans(b.unknown)})),
      evidence_events:(region.evidence_events||(w.evidence_events||[]).filter(e=>!region.label||e.label===region.label))
        .map(mark=>mark.ranges?({...mark,ranges:mark.ranges.map(range=>({
          start_ms:Math.max(range.start_ms,lo)-lo,end_ms:Math.min(range.end_ms,hi)-lo}))
          .filter(range=>range.end_ms>range.start_ms)}):mark),
      selected_cause:region.label||'',
      evidence_relation_marks:(w.evidence_relation_marks||[]).filter(mark=>
        !region.label||(mark.label===region.label&&(region.rank==null||mark.rank===region.rank))),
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
    w={...w,overview_phases:(w.overview_phases||[]).map(p=>p.status==='boundary_not_observed'?
      {...p,label:'阶段未确认'}:p)};
    const key='startup-focus-'+(++serial),regions=w.focus_regions||[];
    startupWindows.set(key,w);
    const x=t=>180+Number(t)/Math.max(.01,w.duration_ms)*920;
    const bands=(items,y,phase=false)=>items.map((s,i)=>{
      const left=Math.max(180,Math.min(1100,x(s.start_ms))),right=Math.max(left,Math.min(1100,x(s.end_ms)));
      const width=Math.min(1100-left,Math.max(.6,right-left));
      const clip=`${key}-${phase?'phase':'flow'}-${i}-label`;
      const detail=`${s.label} · 启动后 ${fmt(s.start_ms)}～${fmt(s.end_ms)} ms · 耗时 ${fmt(s.end_ms-s.start_ms)} ms`;
      const unknown=phase&&s.status==='boundary_not_observed';
      const action=unknown?'':` data-startup-stage="${key}" data-stage-index="${phase?'phase:':''}${i}" tabindex="0" role="button" aria-pressed="false" aria-label="${esc(detail)}" style="cursor:pointer"`;
      return `<g${action}><title>${esc(detail)}</title><rect x="${left}" y="${y}" width="${width}" height="22" rx="2" fill="${unknown?'#d5dbe3':['#7cabc0','#64ac8c','#9c9ebd'][i%3]}"/>${phase||width>65?`<clipPath id="${clip}"><rect x="${left+2}" y="${y}" width="${Math.max(0,width-4)}" height="22"/></clipPath><text x="${left+4}" y="${y+15}" font-size="11" clip-path="url(#${clip})">${esc(phase?s.label:s.label.slice(0,Math.floor(width/12)))}</text>`:''}</g>`;
    }).join('');
    const phases=`<div class="startup-phase-status">${['响应','首帧','完成'].map((label,i)=>{
      const p=w.phase_status?.[i]||{};
      const endpointOnly=p.status==='observed_from_start'||!!p.time_origin;
      const missing=endpointOnly||p.duration_ms==null;
      const endpoint=endpointOnly&&p.duration_ms!=null?
        `<small>${esc(p.time_origin)}至${esc(p.label)} · ${fmt(p.duration_ms)} ms</small>`:'';
      return `<div title="${esc(p.definition||'')}"><strong>${label}</strong><span>${missing?'边界未观测':fmt(p.duration_ms)+' ms'}</span>${endpoint}${missing&&p.reason?`<small>${esc(p.reason)}</small>`:''}</div>`;
    }).join('')}</div>`;
    const phaseRanges=w.overview_phases;
    const phaseRow=`<text x="5" y="35" font-size="13">启动阶段</text>${phaseRanges.length?bands(phaseRanges,20,true):
      '<text x="180" y="35" font-size="12" fill="#65758b">阶段边界未观测</text>'}`;
    const overview=`<svg style="width:100%;min-width:650px" viewBox="0 0 1140 105" role="img" aria-label="启动全程概览">${phaseRow}<text x="5" y="68" font-size="13">执行流程</text>${bands(w.overview_stages||[],53)}<text x="180" y="98" font-size="11">0 ms</text><text x="1100" y="98" text-anchor="end" font-size="11">${fmt(w.duration_ms)} ms</text></svg>`;
    const initial={start_ms:0,end_ms:w.duration_ms};
    const buttons=regions.map((r,i)=>`<button type="button" class="startup-focus-button" data-startup-focus="${key}" data-region="${i}" aria-pressed="false" title="${esc(r.label)}${r.evidence_binding==='scope_only'?'；整段估算，未保存逐事件定位，图中仅展示上下文':w.process_phase_model?'；保留原根因整段度量，阶段内仅关联实际调用区间':''}">${r.thread_name?esc(r.thread_name)+' · ':''}${esc(causeTitle(r.label))} · ${r.evidence_binding==='scope_only'?'整段估算 ':w.process_phase_model?'整段 ':''}${fmt(r.duration_ms)} ms</button>`).join('');
    const phaseOptions=phaseRanges.map((s,i)=>s.status==='boundary_not_observed'?'':`<option value="phase:${i}">${esc(s.label)} · ${fmt(s.start_ms)}～${fmt(s.end_ms)} ms</option>`).join('');
    const picker=phaseOptions||(w.overview_stages||[]).length?`<label class="startup-stage-picker">阶段／流程 <select data-startup-stage-picker="${key}" aria-label="选择启动阶段或执行流程"><option value="">查看全部</option>${phaseOptions}${(w.overview_stages||[]).map((s,i)=>`<option value="${i}">${esc(s.label)} · ${fmt(s.start_ms)}～${fmt(s.end_ms)} ms</option>`).join('')}</select></label><div class="startup-stage-detail" aria-live="polite"></div>`:'';
    return `<div data-startup-focus-panel="${key}">${phases}<div style="overflow:auto">${overview}</div>${picker}<div class="startup-focus-options">${buttons}</div><div class="startup-focus-local">${windowView(startupPhaseView(w,initial,null),'完整启动过程 · 0.00 ～ '+fmt(w.duration_ms)+' ms',true)}</div>${windowView(w,w.preview_profile==='startup_support_evidence/1'?'支撑证据时序（按需展开）':'完整时序（按需展开）',false)}</div>`;
  }
  function startupPhaseView(w,stage,panel){
    const article=panel?.closest('article');
    const recorded=(w.comparison_side==='baseline'?[]:[...(article?.querySelectorAll('[data-startup-cause-title]')||[])]).filter(node=>node.dataset.startupCauseTitle)
      .map(node=>({label:node.dataset.startupCauseTitle,thread_name:node.dataset.startupCauseThread,
        rank:Number(node.dataset.startupCauseRank||1),
        evidence_binding:node.dataset.startupCauseBinding,
        impact_ms:Number(node.dataset.startupCauseImpact||0),
        start_ms:Number(node.dataset.startupProblemStart),end_ms:Number(node.dataset.startupProblemEnd),
        ranges:node.dataset.startupProblemRanges?JSON.parse(node.dataset.startupProblemRanges):null,
        evidence_events:(w.focus_regions||[]).filter(r=>r.label===node.dataset.startupCauseTitle).flatMap(r=>r.evidence_events||[]),
        evidence_relations:(w.focus_regions||[]).filter(r=>r.label===node.dataset.startupCauseTitle).flatMap(r=>r.evidence_relations||[])}));
    const impact=r=>Number(r.impact_ms??r.duration_ms??0);
    const causes=(recorded.length?recorded:w.focus_regions||[]).filter(r=>overlapsStartup(r,stage)&&impact(r)>0)
      .sort((a,b)=>(a.rank||1)-(b.rank||1)||impact(b)-impact(a)||a.start_ms-b.start_ms).slice(0,3);
    const nativeSupport=w.preview_profile==='startup_support_evidence/1';
    const cropped=cropStartup(w,{...stage,phase_overview:true,evidence_events:nativeSupport?(w.evidence_events||[]):
      causes.filter(r=>r.evidence_binding!=='scope_only').flatMap(r=>r.evidence_events||[]),label:''});
    return {...cropped,selected_cause:'',evidence_events:cropped.evidence_events,
      evidence_relations:[...new Set([...(nativeSupport?w.evidence_relations||[]:[]),...causes.flatMap(r=>r.evidence_relations||[])])],
      phase_cause_regions:causes.filter(r=>r.evidence_binding!=='scope_only').flatMap(r=>(r.ranges?.length?r.ranges:[r]).filter(span=>overlapsStartup(span,stage))
        .map(span=>({...r,start_ms:Math.max(span.start_ms,stage.start_ms)-cropped.axis_origin_ms,
          end_ms:Math.min(span.end_ms,stage.end_ms)-cropped.axis_origin_ms})))};
  }
  function overlapsStartup(region,stage){
    return (region.ranges?.length?region.ranges:[region]).some(r=>r.end_ms>stage.start_ms&&r.start_ms<stage.end_ms);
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
  function previewSelection(w){
    const selection=w.preview_selection;
    if(selection==null)return null;
    if(selection.schema!=='native-preview-selection/1'||selection.authoritative!==true||
      typeof selection.source_id!=='string'||!selection.source_id||
      (w.source_id&&String(w.source_id)!==selection.source_id)||
      !['fixed_thread_ids','causal_thread_ids'].every(field=>Array.isArray(selection[field])&&
        selection[field].every(tid=>Number.isSafeInteger(tid)&&tid>=0))||
      !Array.isArray(selection.relation_ids)||selection.relation_ids.some(id=>typeof id!=='string'||!id))
      throw new Error('Invalid native preview selection');
    return selection;
  }
  function selectedPreview(w){
    const selection=previewSelection(w);if(!selection)return w;
    const source=selection.source_id,allowed=new Set([...selection.fixed_thread_ids,...selection.causal_thread_ids].map(String));
    const selected=new Set(selection.relation_ids);
    const tracks=(w.tracks||[]).filter(track=>allowed.has(String(track.thread_id??track.thread_key))&&
      String(track.source_id||source)===source).map(track=>({...track,events:(track.events||[]).filter(event=>
        String(event.source_id||source)===source&&String(event.thread_id??track.thread_id??track.thread_key)===String(track.thread_id??track.thread_key))}));
    const relations=(w.relations||[]).filter(edge=>selected.has(String(edge.id))&&
      String(edge.source_id||source)===source&&allowed.has(String(edge.source_thread))&&allowed.has(String(edge.target_thread)));
    return {...w,source_id:source,tracks,relations,evidence_relations:relations.map(edge=>edge.id),
      relation_display:'native_selection_only',event_count:tracks.reduce((sum,track)=>sum+track.events.length,0)};
  }
  function rawRootRelation(w,relation){
    if(w.context_kind!=='requested_window_raw_facts')return true;
    return !!w.source_id&&String(relation.source_id||'')===String(w.source_id)&&
      ['wakeup','lock_owner','ipc'].includes(relation.kind)&&
      (w.evidence_relations||[]).map(String).includes(String(relation.id));
  }
  function majorRelations(w,tracks){
    if(previewSelection(w))return (w.relations||[]).filter(relation=>
      tracks.has(relation.source_thread)&&tracks.has(relation.target_thread)).map(relation=>({...relation,
        count:1,marked:true,members:[relation],source_start_ms:relation.source_ms,source_end_ms:relation.source_ms,
        target_start_ms:relation.target_ms,target_end_ms:relation.target_ms}));
    const explicit=new Set((w.evidence_relations||[]).map(String));
    const context=new Set((w.selection_relations||[]).map(String));
    // Markers highlight saved facts; they do not limit the bounded frame
    // context. Startup's explicit cause picker keeps its existing focus mode.
    const constrained=startupSupport(w)&&Object.prototype.hasOwnProperty.call(w,'evidence_events');
    const available=(w.relations||[]).filter(r=>rawRootRelation(w,r)&&tracks.has(r.source_thread)&&tracks.has(r.target_thread)&&
      (!constrained||explicit.has(String(r.id))||(r.kind==='flow'&&context.has(String(r.id||r.evidence_id)))));
    if(w.context_kind==='requested_window_raw_facts')return available.map(r=>({...r,count:1,
      marked:explicit.has(String(r.id)),members:[r],source_start_ms:r.source_ms,source_end_ms:r.source_ms,
      target_start_ms:r.target_ms,target_end_ms:r.target_ms}));
    const waitSpan=r=>{
      const states=(tracks.get(r.target_thread)||[]).filter(t=>t.kind==='state').flatMap(t=>t.events);
      return states.filter(e=>/^(sleep|s|d|io|uninterruptible)$/i.test(e.name)&&e.start_ms<r.target_ms&&Math.abs(e.end_ms-r.target_ms)<=1e-6)
        .sort((a,b)=>b.end_ms-a.end_ms)[0];
    };
    const main=String(w.main_thread_key??tracks.keys().next().value);
    // Actual recorded edges only; co-occurrence never creates a relationship.
    const connected=new Set(w.context_kind==='requested_window_raw_facts'?tracks.keys():[main]);
    for(const edge of available)if(edge.kind==='flow'&&context.has(String(edge.id||edge.evidence_id))){
      connected.add(String(edge.source_thread));connected.add(String(edge.target_thread));
    }
    for(let depth=0;depth<8;depth++){
      let changed=false;
      for(const r of available)if(connected.has(String(r.source_thread))||connected.has(String(r.target_thread))){
        for(const key of [r.source_thread,r.target_thread])if(!connected.has(String(key))){connected.add(String(key));changed=true;}
      }
      if(!changed)break;
    }
    const grouped=new Map(),gap=Math.max(.5,Number(w.duration_ms)*.008);
    for(const r of [...available].sort((a,b)=>a.source_ms-b.source_ms)){
      if(!connected.has(String(r.source_thread))||!connected.has(String(r.target_thread)))continue;
      const key=JSON.stringify([r.kind,r.source_thread,r.target_thread]);
      if(!grouped.has(key))grouped.set(key,[]);
      const groups=grouped.get(key),last=groups.at(-1),span=waitSpan(r);
      const marked=explicit.has(String(r.id));
      if(last&&r.source_ms-last.source_end_ms<=gap&&Math.abs(r.target_ms-last.target_end_ms)<=gap){
        last.source_end_ms=Math.max(last.source_end_ms,r.source_ms);last.target_end_ms=Math.max(last.target_end_ms,r.target_ms);
        last.count++;last.marked ||= marked;last.members.push(r);
        last.impact_ms+=span?span.end_ms-span.start_ms:0;
      }else groups.push({...r,count:1,marked,members:[r],impact_ms:span?span.end_ms-span.start_ms:0,
        source_start_ms:r.source_ms,source_end_ms:r.source_ms,target_start_ms:r.target_ms,target_end_ms:r.target_ms});
    }
    // Keep each thread-pair visible, rather than only two wakes for the main.
    return [...grouped.values()].flatMap(groups=>groups.sort((a,b)=>Number(b.marked)-Number(a.marked)||b.impact_ms-a.impact_ms||b.count-a.count).slice(0,2))
      .sort((a,b)=>a.source_ms-b.source_ms);
  }
  function wakeupThreadRanks(w,threads,relations){
    const ranks=new Map(),main=String(w.main_thread_key??threads.keys().next().value);
    const incoming=new Map();
    for(const group of relations)for(const edge of group.members||[group]){
      if(edge.kind!=='wakeup')continue;
      const target=String(edge.target_thread);
      if(!incoming.has(target))incoming.set(target,[]);
      incoming.get(target).push(edge);
    }
    for(const edges of incoming.values())edges.sort((a,b)=>b.target_ms-a.target_ms||b.source_ms-a.source_ms);
    // Most recent main-thread wake first, followed by its recorded upstream
    // wakes. A later wake cannot be the predecessor of an earlier one.
    const pending=[{key:main,time:Infinity}];
    while(pending.length){
      const {key,time}=pending.pop();
      if(ranks.has(key))continue;
      ranks.set(key,ranks.size);
      const edges=(incoming.get(key)||[]).filter(edge=>edge.target_ms<=time);
      for(let index=edges.length-1;index>=0;index--){
        const edge=edges[index];pending.push({key:String(edge.source_thread),time:edge.source_ms});
      }
    }
    return ranks;
  }
  function conclusionFocus(w){
    if(startupSupport(w)&&w.startup_root_relations_only){
      const relationKey=edge=>JSON.stringify([edge.id,edge.source_id||w.source_id,edge.kind,
        String(edge.source_thread),String(edge.target_thread)]);
      const owned=new Set((w.evidence_relation_marks||[]).map(relationKey));
      const relations=(w.relations||[]).filter(edge=>
        !['wakeup','lock_owner','ipc'].includes(edge.kind)||owned.has(relationKey(edge)));
      w={...w,relations,evidence_relations:relations.filter(edge=>owned.has(relationKey(edge))).map(edge=>edge.id)};
    }
    if(previewSelection(w))return selectedPreview(w);
    if(!w)return w;
    // Restore the original frame view: render the already bounded native
    // functions, scheduler states and observed edges before adding highlights.
    // Startup conclusion views retain their established evidence focus;
    // ordinary frames and Fence retain their bounded original context.
    if(!startupSupport(w))return w;
    // Legacy payloads without any conclusion-marker contract cannot safely
    // identify which contextual track supports a conclusion.
    if(!Object.prototype.hasOwnProperty.call(w,'evidence_events'))return {...w,focus_unavailable:true};
    const phaseMarks=(w.phase_cause_regions||[]).flatMap(region=>region.evidence_events||[]);
    const marks=new Set([...(w.evidence_events||[]),...(w.selection_events||[]),...phaseMarks].map(item=>String(item.id)));
    const explicit=new Set((w.evidence_relations||[]).map(String));
    const context=new Set((w.selection_relations||[]).map(String));
    const main=String(w.main_thread_key??'');
    const keepThreads=new Set(main?[main]:[]),needed=new Set(marks);
    for(const band of w.supply_bands||[])if(band.schema==='saved-supply-band/1'&&
      String(band.source_id)===String(w.source_id)&&band.segments?.length)keepThreads.add(String(band.thread_id));
    for(const track of w.tracks||[]){
      const name=String(track.raw_thread_name||track.thread_name||'').replace(/ · TID \d+$/,'');
      const scoped=(w.phase_cause_regions||[]).some(region=>region.thread_name&&region.thread_name!=='主线程'&&region.thread_name===name);
      if(scoped||(track.events||[]).some(event=>marks.has(String(event.id))))keepThreads.add(String(track.thread_key));
    }
    const relations=(w.relations||[]).filter(edge=>((edge.kind==='wakeup'||edge.kind==='lock_owner'||edge.kind==='ipc')&&
      explicit.has(String(edge.id)))||
      (edge.kind==='flow'&&context.has(String(edge.id||edge.evidence_id))));
    for(const edge of relations){
      keepThreads.add(String(edge.source_thread));keepThreads.add(String(edge.target_thread));
      if(edge.source_event_id)needed.add(String(edge.source_event_id));
      if(edge.target_event_id)needed.add(String(edge.target_event_id));
    }
    const tracks=[];
    for(const track of w.tracks||[]){
      if(!keepThreads.has(String(track.thread_key)))continue;
      // Keep the recorded ancestry of selected calls, without restoring all
      // unrelated functions that happened to overlap the displayed interval.
      const byId=new Map((track.events||[]).map(event=>[String(event.id),event]));
      for(const event of track.events||[]){
        if(!needed.has(String(event.id)))continue;
        let parent=event.parent_event_id;const visited=new Set();
        while(parent!=null&&!visited.has(String(parent))&&byId.has(String(parent))){
          visited.add(String(parent));needed.add(String(parent));parent=byId.get(String(parent)).parent_event_id;
        }
      }
      const events=track.kind==='state'?(track.events||[]):(track.events||[]).filter(event=>needed.has(String(event.id))||
        (track.kind==='wakeup'&&relations.some(edge=>String(edge.source_thread)===String(track.thread_key)&&Math.abs(edge.source_ms-event.start_ms)<=1e-6)));
      if(events.length)tracks.push({...track,events});
    }
    return {...w,tracks,relations,focus_omitted_tracks:Math.max(0,(w.tracks||[]).length-tracks.length),
      focus_omitted_relations:Math.max(0,(w.relations||[]).length-relations.length)};
  }
  // Reuse the existing event outlines, track selection and legend for this side's single-frame TOP.
  function attributionWindow(w,frame,rows){
    const book=frame.frame_attribution||frame.frame_information?.frame_attribution;
    if(!book||!rows||startupSupport(w)||w.source_kind==='fence_window_cohort')return w;
    const origin=w.start_ns/1000,ranges=book.trace_ranges_us||[];
    const preview=selectedPreview(w),events=[],causes=[],tracks=preview.tracks||[];
    const wakes=(preview.relations||[]).filter(e=>e.kind==='wakeup'&&(e.source_id||w.source_id)===book.source_id);
    const byWake=new Map(wakes.filter(e=>e.source_lines).map(e=>
      [[e.target_thread,e.source_thread,...e.source_lines].join(':'),e]));
    const wakeMarks=new Map(),supplyMarks=new Map();
    let boundWakes=false;
    const ready=book.ready_ranges_us||(book.scheduler||[]).flatMap(s=>{
      if(s.parts_intervals_us)return s.parts_intervals_us.map(([p,l,r])=>[s.entry,p,s.thread_id,l,r]);
      const parts=Object.keys(s.parts_us||{});
      return parts.length>1?[]:[[s.entry,parts[0]||s.reason,s.thread_id,s.start_us,s.end_us]];
    });
    for(const [index,row] of rows.entries()){
      const rank=index+1,group=row.attribution_group;
      const {fn,role,lock,worker,part,workerFn,workerRemainder}=row.traceBinding||{};
      const cause={rank,title:row.root_cause,unlocated:true};
      causes.push(cause);
      if(!book.source_id||book.source_id!==w.source_id||!Number.isFinite(origin))continue;
      const mark=(tid,spans,names,detail='',lane=group==='supply'?'supply':'state',byCall=null)=>{
        if(!spans.length||tid==null)return;
        const kind=lane==='supply'?'state':lane;
        for(const track of tracks){
          if(track.kind!==kind||track.thread_id!==tid||(track.source_id||w.source_id)!==book.source_id)continue;
          for(const e of track.events||[]){
            const intervals=byCall?byCall.get(e.source_call_index):names.includes(e.name)?spans:null;
            if(!intervals||(e.source_id||w.source_id)!==book.source_id||
                (e.thread_id??tid)!==tid||e.id==null)continue;
            const hits=[];
            for(const [a,b] of intervals){
              const start_ms=Math.max(0,e.start_ms,(a-origin)/1000);
              const end_ms=Math.min(w.duration_ms,e.end_ms,(b-origin)/1000);
              if(end_ms>start_ms)hits.push({start_ms,end_ms});
            }
            if(!hits.length)continue;
            if(lane==='supply'){
              // State events bound the visible interval. The numbered evidence belongs to the supply lane.
              if(!supplyMarks.has(tid))supplyMarks.set(tid,new Map());
              const marks=supplyMarks.get(tid);
              if(!marks.has(rank))marks.set(rank,{rank,label:cause.title,ranges:[]});
              marks.get(rank).ranges.push(...hits);
            }else events.push({id:e.id,thread_id:tid,source_id:book.source_id,refkind:e.refkind??track.refkind,single_frame:true,
              label:[cause.title,byCall?e.name:detail].filter(Boolean).join(' · '),rank,ranges:hits});
            cause.unlocated=false;
          }
        }
      };
      const markStates=(records,names,detail)=>{
        const byThread=new Map();
        for(const [,,tid,a,b] of records){
          if(!byThread.has(tid))byThread.set(tid,[]);
          byThread.get(tid).push([a,b]);
        }
        for(const [tid,spans] of byThread)mark(tid,spans,names,detail);
      };
      const markWorker=(peer,waiter,key,lockSpans)=>{
        const owner=book.entry_blockers?.[group]?.find(b=>b.thread_id===peer.thread_id&&
          b.waiting_thread_id===waiter&&b.incarnation===peer.incarnation);
        if(!owner)return;
        const tid=peer.thread_id;
        const intersect=(spans,bounds)=>spans.flatMap(([l,r])=>bounds.filter(([a,b])=>a<r&&b>l)
          .map(([a,b])=>[Math.max(l,a),Math.min(r,b)]));
        const bounds=lockSpans?intersect(owner.intervals_us,lockSpans):owner.intervals_us;
        const select=(records,g,p)=>records.filter(r=>r[0]===g&&r[1]===p&&r[2]===tid).map(r=>r.slice(3,5));
        let spans=select(ready,group,key),names=['Runnable','Runnable (Preempted)'],supply=false;
        const waiterOnly=key==='wakeup_unobserved'||key==='relation_only';
        if(waiterOnly){
          // The measured interval belongs to the waiter. Never synthesize a worker state.
          spans=select(ranges,group,key);
          if(key==='relation_only')spans.push(...select(ranges,group,'sleep'),...select(ranges,group,'d'));
        }else if(key==='active_sleep'){
          names=['Sleep'];
          spans=select(ranges,group,key);
        }else if(!spans.length){
          names=key==='io_wait'?['Io']:['Running'];
          supply=key!=='load'&&key!=='io_wait';
          spans=supply?select(ranges,'worker_supply',key==='lower_capacity'?'cluster':key):select(ranges,group,key==='load'?'running':'io');
        }
        const detail='关联线程 '+(owner.thread_name||'')+'（TID '+tid+'）';
        let intervals=spans.length?intersect(spans,bounds):bounds;
        if(workerFn){
          // Pool members have distinct source-call indices. Resolve the
          // selected group on this thread before marking the wait and wake.
          let call=workerFn;
          if(worker.members){
            const matches=peer.functions.filter(f=>f.name===(workerFn.group_name||workerFn.name)&&f.path===workerFn.path);
            if(matches.length!==1)return;
            call=matches[0];
          }
          if(!call.execution_windows_us)return;
          let windows=call.execution_windows_us;
          if(worker.members&&workerFn.group_name){
            const keys=new Set(workerFn.remaining_members||[workerFn.name]);
            windows=windows.filter((_,i)=>keys.has(call.execution_member_names?.[i]||
              (call.load_members?.length===1?call.load_members[0].name:null)));
          }
          intervals=windows;
        }else if(workerRemainder){
          // The remainder excludes every attributed call, including groups
          // below the display threshold, not just the other four TOP rows.
          const known=peer.functions.filter(f=>!f.work_wrapper).flatMap(f=>f.execution_windows_us).sort((a,b)=>a[0]-b[0]);
          const gaps=[];
          let index=0;
          for(const [start,end] of intervals){
            let cursor=start;
            while(index<known.length&&known[index][0]<end){
              const [l,r]=known[index++];
              if(l>cursor)gaps.push([cursor,l]);
              cursor=Math.max(cursor,r);
            }
            if(cursor<end)gaps.push([cursor,end]);
          }
          intervals=gaps;
        }
        if(spans.length&&!waiterOnly)mark(tid,intervals,names,detail,supply?'supply':'state');
        if(!lockSpans&&!supply)mark(waiter,intervals,group==='d'?['D']:['Sleep'],detail+(spans.length?'':' · 关联区间'));
        const keepPath=path=>{
          for(const edge of path){
            if(!wakeMarks.has(edge))wakeMarks.set(edge,new Map());
            wakeMarks.get(edge).set(rank,{id:edge.id,kind:edge.kind,source_id:book.source_id,
              source_thread:edge.source_thread,target_thread:edge.target_thread,rank,label:cause.title});
          }
        };
        if(owner.wake_paths){
          boundWakes=true;
          for(const [start,end,...refs] of owner.wake_paths){
            if(!intervals.some(([a,b])=>a<end&&start<b))continue;
            const path=refs.map(ref=>byWake.get(ref.join(':')));
            if(path.every(e=>e&&e.source_anchor_status!=='unavailable'&&e.target_anchor_status!=='unavailable'))
              keepPath(path);
            else cause.incomplete_wake_path=true;
          }
        }else if(preview.preview_selection){
          // Older cards saved only the selected wake records. Follow a unique
          // continuous chain covering this contribution, never a nearby wake.
          for(const [a,b] of intervals){
            const path=[];
            let current=String(tid),stamp=(b-origin)/1000;
            while(current!==String(waiter)){
              const next=wakes.filter(e=>String(e.source_thread)===current&&e.source_ms>=stamp&&!path.includes(e)&&
                (e.wait_start_ns!=null?e.wait_start_ns<=a*1000:
                  String(e.target_thread)===String(waiter)&&e.source_line!=null&&book.waits?.some(wait=>
                    wait.entry===group&&wait.thread_id===waiter&&wait.source_lines?.[1]===e.source_line&&
                    wait.start_us<=a&&wait.end_us>=b)));
              if(next.length!==1)break;
              path.push(next[0]);current=String(next[0].target_thread);stamp=next[0].target_ms;
            }
            if(current===String(waiter))keepPath(path);
          }
        }
      };
      if(fn){
        const tid=fn.thread_id??frame.scheduler_threads?.find(t=>[fn.role,'rs_'+fn.role].includes(t.role))?.thread_id;
        const calls=fn.execution_windows_us;
        if(fn.execution_call_indices){
          // A group can contain different addresses, component IDs or nested calls.
          // Each exclusive span belongs to exactly one original invocation.
          const byCall=new Map();
          fn.execution_call_indices.forEach((id,i)=>{
            if(!byCall.has(id))byCall.set(id,[]);
            byCall.get(id).push(calls[i]);
          });
          mark(tid,calls,null,'','slice',byCall);
        }else if(calls){
          mark(tid,calls,[fn.raw_name],fn.raw_name,'slice');
        }else if(fn.raw_name){
          const matches=tracks.filter(t=>t.kind==='slice'&&t.thread_id===tid)
            .flatMap(t=>t.events).filter(e=>e.name===fn.raw_name);
          if(matches.length===fn.calls)mark(tid,[[origin,origin+w.duration_ms*1000]],[fn.raw_name],'调用区间','slice');
        }
      }else if(lock){
        const spans=lock.intervals_us||(book.waits||[]).filter(v=>v.thread_id===lock.thread_id&&
          JSON.stringify(v.lock_group)===JSON.stringify(lock.lock_group)).map(v=>[v.start_us,v.end_us]);
        const lead=lock.leader;
        mark(lock.thread_id,spans,['Sleep','D'],[lock.lock_group[1],lead?.thread_name&&'关联线程 '+lead.thread_name].filter(Boolean).join(' · '));
        if(lead?.thread_id!=null)markWorker(lead,lock.thread_id,lead.mechanism,spans);
      }else if(worker){
        for(const member of worker.members||[worker])
          markWorker(member,member.waiting_thread_id,part.replace(/^blocker_/,''));
      }else if(group==='sleep'||group==='d'){
        markStates(ranges.filter(r=>r.length===5&&r[0]===group&&r[1]===part),group==='sleep'?['Sleep']:['D']);
      }else if(group==='supply'){
        markStates(ready.filter(r=>r[0]===group&&r[1]===part),['Runnable','Runnable (Preempted)']);
        markStates(ranges.filter(r=>r[0]===group&&r[1]===(part==='lower_capacity'?'cluster':part)),['Running']);
      }else if(group==='io'){
        for(const io of book.io_details||[]){
          const spans=book.trace_ranges_us?ranges.filter(r=>r[0]==='io'&&r[2]===io.thread_id).map(r=>r.slice(3)):
            [[origin,origin+w.duration_ms*1000]];
          mark(io.thread_id,spans,['Io']);
        }
      }else if(group==='trace_truncated'||(group==='unresolved'&&(part==='missing'||part==='unknown'))){
        const gaps=[];
        for(const [g,p,tid,l,r] of ranges){
          if(g!==group||p!==part||!tracks.some(t=>t.thread_id===tid&&t.events?.length))continue;
          const start_ms=Math.max(0,(l-origin)/1000),end_ms=Math.min(w.duration_ms,(r-origin)/1000);
          if(end_ms>start_ms)gaps.push({source_id:w.source_id,thread_id:tid,start_ms,end_ms});
        }
        if(gaps.length)Object.assign(cause,{range_only:true,ranges:gaps,unlocated:false});
      }else if(group==='load'||part==='running_unscaled'){
        markStates(ranges.filter(r=>r[0]==='load'&&(!role||r[1]===role)),['Running'],'执行上下文');
      }
    }
    // Harmony UI has no fixed renderer. RS uses the observed cycle on this side,
    // including older previews where its thread was a dependency.
    const visible=new Set(events.map(e=>String(e.thread_id)));
    for(const tid of supplyMarks.keys())visible.add(String(tid));
    if(w.main_thread_key!=null)visible.add(String(w.main_thread_key));
    const harmonyUI=book.domain==='ui'&&['harmony','openharmony','ohos'].includes(book.platform||frame.platform);
    if(book.domain==='rs'&&book.observed_renderer)visible.add(String(book.observed_renderer.thread_id));
    for(const t of [...tracks,...(frame.scheduler_threads||[])]){
      const role=t.thread_role??t.role;
      if(role==='main'||role==='rs_main'||(!harmonyUI&&(role==='render'||role==='rs_render')))
        visible.add(String(t.thread_id??t.thread_key));
    }
    for(const cause of causes)for(const range of cause.ranges||[])visible.add(String(range.thread_id));
    // A relay can transfer all of its time upstream and have no TOP of its own.
    const relations=(preview.relations||[]).filter(r=>wakeMarks.has(r)||
      ((!boundWakes||r.kind!=='wakeup')&&(r.source_id||w.source_id)===book.source_id&&
        visible.has(String(r.source_thread))&&visible.has(String(r.target_thread))));
    const relationMarks=[];
    for(const [edge,marks] of wakeMarks){
      visible.add(String(edge.source_thread));visible.add(String(edge.target_thread));
      relationMarks.push(...marks.values());
    }
    return {...w,evidence_events:events,evidence_causes:causes,evidence_relation_marks:relationMarks,relations,
      main_thread_label:book.domain==='rs'?'RS 主线程':w.main_thread_label,
      tracks:tracks.filter(t=>visible.has(String(t.thread_id??t.thread_key))).map(t=>t.evidence_groups?{...t,evidence_groups:[]}:t),
      supply_marks:Object.fromEntries([...supplyMarks].map(([tid,marks])=>[tid,[...marks.values()]])),
      supply_bands:w.supply_bands?.filter(b=>visible.has(String(b.thread_id))).map(b=>b.label?b:{...b,label:'算力供给'})};
  }
  function windowView(w,label,open,sheetScale){
    if(!w)return '';
    w=conclusionFocus(w);
    const fenceContext=!startupSupport(w)&&(w.context_kind==='requested_window_raw_facts'||
      ['fence_chain_facts','fence_window_cohort'].includes(w.source_kind));
    const frameContext=!startupSupport(w);
    if(frameContext&&w.axis_origin_ms==null&&Number.isFinite(w.start_ns))w={...w,axis_origin_ms:w.start_ns/1e6};
    const id='frame-evidence-'+(++serial),duration=sheetScale||Math.max(.01,w.duration_ms),x=t=>180+t/duration*920;
    // A continuous single-frame group needs no artificial split every tenth of the axis.
    const singleFrame=!!w.supply_marks;
    const denseOutlines=spans=>{
      const groups=[];
      for(const span of spans.sort((a,b)=>a.left-b.left||a.right-b.right)){
        const previous=groups.at(-1);
        if(previous&&x(span.left)-x(previous.right)<=14&&(singleFrame||x(span.right)-x(previous.left)<=92)){
          previous.measured+=Math.max(0,span.right-Math.max(previous.right,span.left));
          previous.right=Math.max(previous.right,span.right);
          previous.members.push(span);
        }else groups.push({left:span.left,right:span.right,measured:span.right-span.left,members:[span]});
      }
      return groups;
    };
    let y=35,pieces=[],anchors=new Map(),eventLocations=new Map();
    if(w.supply_bands?.length)pieces.push(`<defs><pattern id="${id}-supply-unknown" width="6" height="6" patternUnits="userSpaceOnUse"><rect width="6" height="6" fill="#e8edf2"/><path d="M-1,1 L1,-1 M0,6 L6,0 M5,7 L7,5" stroke="#9aa9b8" stroke-width="1"/></pattern></defs>`);
    if(startupSupport(w)){
      pieces.push('<text x="5" y="49" font-size="13">启动阶段</text>');
      const phases=w.overview_phases||[];
      for(const p of phases){
        const detail=`${p.label}：${fmt(p.start_ms+(w.axis_origin_ms||0))} ～ ${fmt(p.end_ms+(w.axis_origin_ms||0))} ms`;
        pieces.push(`<g data-frame-trace-detail="${esc(detail)}" tabindex="0" role="button"><rect x="${x(p.start_ms)}" y="35" width="${Math.max(.6,x(p.end_ms)-x(p.start_ms))}" height="20" fill="none" stroke="#65758b"/><text x="${x(p.start_ms)+4}" y="49" font-size="11">${esc(p.label)}</text><title>${esc(detail)}</title></g>`);
      }
      if(!phases.length)pieces.push('<text x="180" y="49" font-size="11">响应 / 首帧 / 完成：边界未观测</text>');
      y=75;
    }
    const evidence=new Map(),tone=rank=>['#c92539','#b66d00','#6951a5','#1d657d','#237b57','#965473'][(Math.max(1,rank)-1)%6];
    const selections=new Map((w.selection_events||[]).map(item=>[String(item.id),item]));
    for(const item of w.evidence_events||[]){const id=String(item.id);if(!evidence.has(id))evidence.set(id,[]);
      if(!evidence.get(id).some(old=>JSON.stringify(old)===JSON.stringify(item)))evidence.get(id).push(item);}
    const evidenceRelations=new Set((w.evidence_relations||[]).map(String));
    const wakeupChain=w.evidence_kind==='wakeup_chain';
    // Counters are not function spans. Hide them in every evidence view,
    // including older payloads that mixed print C markers into slice tracks.
    const displayTracks=[];
    for(const track of w.tracks||[]){
      // Guest Fence presentation omits host RenderService context. Keep the
      // saved native membership and facts intact; Harmony views still show it.
      if(w.source_kind==='fence_window_cohort'&&['aosp','android','guest'].includes(w.frame_platform)&&
          /^render_service(?:\s*·\s*TID \d+)?$/i.test(String(track.raw_thread_name||track.thread_name||'').trim()))continue;
      if(['counter','async'].includes(track.kind)||String(track.thread_key||'').startsWith('async:'))continue;
      const events=(track.events||[]).filter(event=>!['S','F','C'].includes(event.marker_type)&&
        !['S','F','C'].includes(event.ph)&&!['counter','async'].includes(event.kind)&&!event.async_marker&&
        !/^\s*(?:H:\s*)?(?:print\s*:?\s*[SFC]\b|[SFC]\s*\|)/.test(String(event.name||'')));
      if(events.length||track.evidence_groups?.length)displayTracks.push({...track,events});
    }
    const scopeOf=(event,track)=>[String(event.source_id??track.source_id??w.source_id??''),
      String(event.thread_id??track.thread_id??track.thread_key??''),String(event.refkind??track.refkind??'')];
    const identities=new Map();
    for(const track of displayTracks)for(const event of track.events){const id=String(event.id);
      if(!identities.has(id))identities.set(id,new Map());identities.get(id).set(JSON.stringify(scopeOf(event,track)),scopeOf(event,track));}
    const evidenceFor=(event,track)=>{
      const scope=scopeOf(event,track),matches=(evidence.get(String(event.id))||[]).filter(mark=>{
        const declared=[mark.source_id??w.source_id,mark.thread_id,mark.refkind];
        const compatible=other=>declared.every((value,i)=>value==null||String(value)===other[i]);
        return compatible(scope)&&[...(identities.get(String(event.id))?.values()||[])].filter(compatible).length===1;
      });
      if(!matches.length)return null;
      const marks=matches.slice().sort((a,b)=>Number(a.rank||1)-Number(b.rank||1));
      return {marks,rank:Number(marks[0].rank||1),label:[...new Set(marks.map(mark=>mark.label))].join('；')};
    };
    const markedIdentities=new Set();
    for(const track of displayTracks)for(const event of track.events)if(evidenceFor(event,track))
      markedIdentities.add(JSON.stringify([...scopeOf(event,track),String(event.id)]));
    const evidenceCount=markedIdentities.size+displayTracks.reduce((n,track)=>
      n+(track.evidence_groups||[]).reduce((count,group)=>count+group.ranges.length,0),0);
    const byThread=new Map();
    for(const track of displayTracks){if(!byThread.has(track.thread_key))byThread.set(track.thread_key,[]);byThread.get(track.thread_key).push(track);}
    // Explain the retained evidence tracks; their scheduler context is intact.
    const roles=new Map(),mainKey=String(w.main_thread_key??'');
    const mainRole=String(w.main_thread_label||'应用主线程');
    const pipelineLabels={render:'RenderThread 绘制',render_thread:'RenderThread 绘制',
      producer:'Buffer 生产',flush:'Buffer 提交',acquire:'Buffer 消费',acquire_queue:'Buffer 消费',
      composition:'合成处理',commit:'合成提交',present_fence:'Present Fence 等待'};
    for(const [key,tracks] of byThread){
      const ranks=new Set((w.supply_marks?.[key]||[]).map(mark=>mark.rank));
      if(tracks.some(t=>t.thread_role==='rs_render'))roles.set(key,'RS 渲染线程');
      for(const track of tracks)for(const event of track.events){
        const selection=selections.get(String(event.id));
        if(selection?.purpose==='pipeline_context')roles.set(key,'流水线上下文（非根因） · '+(pipelineLabels[selection.role]||'已观测流水线片段'));
        const mark=evidenceFor(event,track);if(mark)for(const item of mark.marks)ranks.add(Number(item.rank||1));
        for(const region of w.phase_cause_regions||[])if((region.evidence_events||[]).some(item=>String(item.id)===String(event.id)))ranks.add(region.rank||1);
      }
      if(ranks.size)roles.set(key,'根因 '+[...ranks].sort().join('、')+' 的证据');
    }
    const recordedThreadName=key=>{
      const tracks=byThread.get(key)||[];
      const name=String(tracks.find(t=>t.raw_thread_name)?.raw_thread_name||tracks[0]?.thread_name||'');
      const raw=name.replace(/ · TID \d+$/,'');
      return !raw||raw===String(key)||/^线程\s*\d+$/.test(raw)?'<...>':raw;
    };
    const threadName=key=>recordedThreadName(key)+(/^\d+$/.test(String(key))?`(tid:${key})`:'');
    const displayedRelations=majorRelations(w,byThread);
    const relationNotes=new Map();
    for(const relation of displayedRelations){
      if(!byThread.has(relation.source_thread)||!byThread.has(relation.target_thread))continue;
      const kind=relation.kind==='wakeup'?'唤醒':relation.kind==='lock_owner'?'锁持有关系':relation.kind==='ipc'?'IPC请求':'事件关联';
      const note=`${threadName(relation.source_thread)} → ${threadName(relation.target_thread)}：${kind}，${fmt(relation.source_ms+(w.axis_origin_ms||0))} → ${fmt(relation.target_ms+(w.axis_origin_ms||0))} ms`;
      for(const key of [relation.source_thread,relation.target_thread]){
        if(!relationNotes.has(key))relationNotes.set(key,new Set());
        relationNotes.get(key).add(note);
      }
    }
    const threadRank=key=>{const index=(w.thread_order||[]).indexOf(key);return index<0?Number.MAX_SAFE_INTEGER:index;};
    const wakeRanks=startupSupport(w)||['fence_chain_facts','fence_window_cohort'].includes(w.source_kind)?new Map():wakeupThreadRanks(w,byThread,displayedRelations);
    const orderedThreads=[...byThread.entries()].sort((a,b)=>
      (a[0]===String(w.main_thread_key)?-1:0)-(b[0]===String(w.main_thread_key)?-1:0)||
      (wakeRanks.get(String(a[0]))??Number.MAX_SAFE_INTEGER)-(wakeRanks.get(String(b[0]))??Number.MAX_SAFE_INTEGER)||
      threadRank(a[0])-threadRank(b[0]));
    orderedThreads.forEach(([key,tracks])=>{
      const threadTop=y;
      let supplyDrawn=false;
      anchors.set(key,y+10);
      const fullName=threadName(key);
      const nameLines=(singleFrame||sheetScale)&&/^\d+$/.test(key)?
        [...recordedThreadName(key).match(/.{1,16}/gu),`TID ${key}`]:fullName.match(/.{1,23}/gu)||[''];
      pieces.push(`<text data-frame-trace-thread="${esc(key)}" x="5" y="${y+13}" font-size="13" font-weight="600"><title>${esc(fullName)}</title>${nameLines.map((line,i)=>`<tspan x="5" dy="${i?16:0}">${esc(line)}</tspan>`).join('')}</text>`);
      const notes=[...(relationNotes.get(key)||[])];
      const rawLimited=w.context_kind==='requested_window_raw_facts'&&tracks.some(track=>track.kind==='slice'&&track.calls_truncated);
      const rawAncestorGap=w.context_kind==='requested_window_raw_facts'&&tracks.some(track=>track.kind==='slice'&&track.ancestor_gap);
      const role=[key===mainKey?mainRole:roles.get(key)||(!notes.length?'同期上下文':''),...notes,
        rawLimited?'调用已限量；未展示不代表不存在':'',rawAncestorGap?'部分真实祖先超出预算，层级有缺口':''].filter(Boolean).join('；');
      const roleLines=((key===mainKey?mainRole:roles.get(key)||(notes.length?'主要唤醒链':'同期上下文')).match(/.{1,17}/gu)||[]).slice(0,2);
      if(rawLimited)roleLines.push('调用已限量');
      if(rawAncestorGap)roleLines.push('祖先有缺口');
      if(role)pieces.push(`<text x="5" y="${y+13+nameLines.length*16}" font-size="10" fill="#64748b" data-frame-trace-detail="${esc(role)}" tabindex="0" role="button"><title>${esc(role)}</title>${roleLines.map((line,i)=>`<tspan x="5" dy="${i?14:0}">${esc(line)}</tspan>`).join('')}</text>`);
      tracks.sort((a,b)=>a.kind==='state'?-1:b.kind==='state'?1:0).forEach(track=>{
        const layout=track.kind==='slice'?sliceLanes(track.events||[]):null;
        const height=track.kind==='state'||track.kind==='wakeup'?24:layout?layout.height:Math.max(1,...track.events.map(e=>e.depth+1))*22;
        // Aggregate only display outlines. Saved states, evidence ranges and
        // relation endpoints remain exact, including states inside the gaps.
        const denseGroups=new Map(),mergedMarks=new Map(),mergedHighlights=[];
        if(track.kind==='state')for(const event of track.events){
          for(const mark of evidenceFor(event,track)?.marks||[]){
            if(!mark.single_frame&&!/(?:IO阻塞|I\/O阻塞|CPU调度延迟)/i.test(String(mark.label)))continue;
            const groupKey=JSON.stringify([...scopeOf(event,track),Number(mark.rank||1),mark.label]);
            if(!denseGroups.has(groupKey))denseGroups.set(groupKey,[]);
            for(const range of mark.ranges||[event]){
              const left=Math.max(event.start_ms,range.start_ms),right=Math.min(event.end_ms,range.end_ms);
              if(right>left)denseGroups.get(groupKey).push({event,mark,left,right});
            }
          }
        }
        const firstBox=new Map();
        for(const spans of denseGroups.values()){
          for(const group of denseOutlines(spans)){
            const rank=group.members[0].mark.rank;
            if(singleFrame&&(!firstBox.has(rank)||group.left<firstBox.get(rank)))firstBox.set(rank,group.left);
            if(group.members.length===1)continue;
            mergedHighlights.push(group);
            for(const span of group.members){
              if(!mergedMarks.has(span.event))mergedMarks.set(span.event,new Map());
              if(!mergedMarks.get(span.event).has(span.mark))mergedMarks.get(span.event).set(span.mark,new Set());
              mergedMarks.get(span.event).get(span.mark).add(span.left+':'+span.right);
            }
          }
        }
        if(track.kind==='state')for(const span of track.omitted_state_ranges||[]){
          const left=Math.max(0,span.start_ms),right=Math.min(duration,span.end_ms);
          if(right<=left)continue;
          const detail=`细碎调度状态已省略；本轨共省略 ${track.omitted_state_count} 段、${fmt(track.omitted_state_ns/1e6)} ms；不代表 Unknown`;
          pieces.push(`<rect data-frame-trace-omitted="true" x="${x(left)}" y="${y}" width="${Math.max(.2,x(right)-x(left))}" height="18" fill="#cbd5e1" fill-opacity=".4" data-frame-trace-detail="${esc(detail)}" tabindex="0" role="button"><title>${esc(detail)}</title></rect>`);
        }
        track.events.forEach(e=>{
          const yy=y+(track.kind==='state'||track.kind==='wakeup'?0:(layout?layout.lanes.get(e):e.depth)*22),color=track.kind==='wakeup'?'#c92539':track.kind==='dependency'?'#9c75c3':track.kind==='slice'?'#7cabc0':e.name==='Running'?'#64ac8c':/^R/.test(e.name)?'#e0aa56':'#b5bdc9';
          const key=evidenceFor(e,track);
          const selection=selections.get(String(e.id));
          const outlineEvidence=!!key&&key.marks.some(mark=>!mark.ranges);
          const point=track.kind==='wakeup';
          const origin=w.axis_origin_ms||0;
          const text=`${selection?(selection.purpose==='pipeline_context'&&!key?'流水线上下文（非根因） · ':'命中事件 · ')+selection.label+'；':''}${key?'关键证据 · '+key.label+'；':''}${fullName} · ${e.name}：${point?fmt(e.start_ms+origin)+' ms':fmt(e.start_ms+origin)+' ～ '+fmt(e.end_ms+origin)+' ms；窗口内耗时 '+fmt(e.end_ms-e.start_ms)+' ms'}${e.open_end?'；事件结束未知':e.clipped?'；事件被窗口截断':''}${track.kind==='state'?runningPriority(e,origin):''}`;
          const width=Math.max(.6,(e.end_ms-e.start_ms)/duration*920);
          eventLocations.set(e,yy+9);
          const highlights=[];
          for(const [markIndex,mark] of (key?.marks||[]).entries()){
            // The execution ranges prove attribution. Outline the original call once,
            // without changing its exclusive Running evidence or joining sibling calls.
            const call=track.kind==='slice'&&mark.single_frame;
            const rank=Number(mark.rank||1),ranges=call?[e]:mark.ranges||[e];
            for(const range of ranges){
              const left=Math.max(e.start_ms,range.start_ms),right=Math.min(e.end_ms,range.end_ms);
              if(!(right>left)&&!point)continue;
              if(mergedMarks.get(e)?.get(mark)?.has(left+':'+right))continue;
              const stroke=tone(rank),badgeX=x(left)+1+(mark.ranges?0:markIndex*16),badgeY=yy+1;
              const detail=`${rank}. ${mark.label} · ${fmt(left+origin)}～${fmt(right+origin)} ms`;
              highlights.push(`<rect data-frame-trace-cause-rank="${rank}" data-frame-trace-evidence-range="${esc(e.id)}" x="${x(left)}" y="${yy+markIndex%3}" width="${Math.max(.6,x(right)-x(left))}" height="${18-markIndex%3*2}" rx="2" fill="none" stroke="${stroke}" stroke-width="3" pointer-events="none"><title>${esc(detail)}</title></rect>`);
              if(!firstBox.has(rank)||firstBox.get(rank)===left)highlights.push(`<g data-frame-trace-cause-badge="${rank}" pointer-events="none"><rect x="${badgeX}" y="${badgeY}" width="${String(rank).length*6+5}" height="12" rx="2" fill="${stroke}"/><text x="${badgeX+2}" y="${badgeY+10}" font-size="10" font-weight="700" fill="white">${rank}</text><title>${esc(detail)}</title></g>`);
            }
          }
          const labelOffset=key?Math.max(16,key.marks.length*16):0;
          const eventLabel=sheetScale&&!e.clipped&&width>labelOffset+7*(e.name.length+13)?
            e.name+'  '+(e.end_ms-e.start_ms).toFixed(3)+' ms':e.name;
          const role=track.kind==='slice'&&track.thread_role&&!point&&!e.clipped&&!e.open_end?track.thread_role:'';
          const spot=sheetScale?` data-spot="${esc(JSON.stringify([e.start_ms,e.end_ms,e.name,track.thread_id??track.thread_key]))}"`+
            (role?` data-call-role="${esc(role)}"`:''):'';
          pieces.push(`<g${spot} data-frame-trace-event="${esc(e.id??'')}" data-frame-trace-source="${esc(scopeOf(e,track)[0])}" data-frame-trace-thread="${esc(scopeOf(e,track)[1])}" data-frame-trace-refkind="${esc(scopeOf(e,track)[2])}" data-frame-trace-depth="${esc(e.depth??0)}" data-frame-trace-detail="${esc(text)}" tabindex="0" role="button" aria-label="${esc(text)}" opacity="${!sheetScale && evidence.size && !key && !selection ? 0.48 : 1}">${point?(wakeupChain?`<path d="M ${x(e.start_ms)} ${yy+2} L ${x(e.start_ms)} ${yy+16}" stroke="${color}" stroke-width="2"/>`:`<circle cx="${x(e.start_ms)}" cy="${yy+9}" r="5" fill="${color}"/>`):`<rect x="${x(e.start_ms)}" y="${yy}" width="${width}" height="18" rx="2" fill="${color}"/>`}<title>${esc(text)}</title>${highlights.join('')}${!point&&width>70+labelOffset?`<text x="${x(e.start_ms)+3+labelOffset}" y="${yy+13}" font-size="10" ${key&&wakeupChain&&!outlineEvidence?`font-weight="700" fill="${tone(key.rank)}"`:''} pointer-events="none">${esc(eventLabel.slice(0,Math.floor((width-labelOffset)/7)-1))}</text>`:''}</g>`);
        });
        // Place narrow groups first. Overlapping causes keep their own outlines and numbers.
        const badgePositions=[],badges=[];
        mergedHighlights.sort((a,b)=>(a.right-a.left)-(b.right-b.left));
        for(const group of mergedHighlights){
          const mark=group.members[0].mark,rank=Number(mark.rank||1),stroke=tone(rank),origin=w.axis_origin_ms||0;
          const detail=`${rank}. ${mark.label} · 合并 ${group.members.length} 处标记 · ${fmt(group.left+origin)}～${fmt(group.right+origin)} ms；证据区间合计 ${fmt(group.measured)} ms；中间其他调度状态保留`;
          const left=x(group.left),width=x(group.right)-left,badgeWidth=String(rank).length*6+5;
          const overlaps=other=>other!==group&&other.left<group.right&&other.right>group.left;
          const overlap=mergedHighlights.some(overlaps);
          // Only overlapping higher-priority causes need room for an outer box.
          const inset=overlap&&mark.single_frame?1.7*new Set(mergedHighlights.filter(overlaps)
            .map(other=>other.members[0].mark.rank).filter(r=>r<rank)).size:0;
          const gap=width>12?1.5:0;
          pieces.push(`<g data-frame-trace-merged-mark="${rank}" data-frame-trace-detail="${esc(detail)}" tabindex="0" role="button" aria-label="${esc(detail)}"><title>${esc(detail)}</title><rect data-frame-trace-cause-rank="${rank}" x="${left+gap}" y="${y+inset}" width="${Math.max(.6,width-2*gap)}" height="${18-2*inset}" rx="2" fill="none" stroke="${stroke}" stroke-width="${overlap?1.5:2}"/></g>`);
          if(firstBox.has(rank)&&firstBox.get(rank)!==group.left)continue;
          let badgeX=left+1;
          while(badgeX+2*badgeWidth+2<=left+width&&badgePositions.some(p=>Math.abs(p-badgeX)<badgeWidth+1))
            badgeX+=badgeWidth+2;
          badgePositions.push(badgeX);
          badges.push(`<g data-frame-trace-cause-badge="${rank}" pointer-events="none"><rect x="${badgeX}" y="${y+1}" width="${badgeWidth}" height="12" rx="2" fill="${stroke}"/><text x="${badgeX+2}" y="${y+11}" font-size="10" font-weight="700" fill="white">${rank}</text></g>`);
        }
        pieces.push(...badges);
        const packedGroups=track.evidence_groups||[];
        const eventsById=layout&&packedGroups.length?new Map(track.events.map(event=>[String(event.id),event])):null;
        for(const {rank,label,ranges} of packedGroups){
          const located=[];
          for(const [left,right,measured,count,members] of ranges){
            if(!layout){located.push({left,right,measured,count,lane:0});continue;}
            const latestByLane=new Map();
            for(const [eventId,start,end] of members||[]){
              const lane=layout.lanes.get(eventsById.get(String(eventId)));
              if(lane==null)continue;
              const latest=latestByLane.get(lane);
              if(latest&&(start-latest.right)/duration*920<=14){
                latest.measured+=Math.max(0,end-Math.max(latest.right,start));
                latest.right=Math.max(latest.right,end);
                latest.count++;
              }else{
                const span={left:start,right:end,measured:end-start,count:1,lane};
                latestByLane.set(lane,span);located.push(span);
              }
            }
          }
          for(const {left,right,measured,count,lane} of located){
            const rowY=y+lane*22;
            const origin=w.axis_origin_ms||0,stroke=tone(rank),badgeX=x(left)+1;
            const detail=`${rank}. ${label} · ${fmt(left+origin)}～${fmt(right+origin)} ms；${count>1?'合并 '+count+' 处标记，':''}证据区间合计 ${fmt(measured)} ms`;
            pieces.push(`<g data-frame-trace-merged-mark="${rank}" data-frame-trace-detail="${esc(detail)}" tabindex="0" role="button" aria-label="${esc(detail)}"><title>${esc(detail)}</title><rect data-frame-trace-cause-rank="${rank}" x="${x(left)}" y="${rowY}" width="${Math.max(.6,x(right)-x(left))}" height="18" rx="2" fill="none" stroke="${stroke}" stroke-width="3"/><rect x="${badgeX}" y="${rowY+1}" width="${String(rank).length*6+5}" height="12" rx="2" fill="${stroke}"/><text x="${badgeX+2}" y="${rowY+11}" font-size="10" fill="white">${rank}</text></g>`);
          }
        }
        y+=height+4;
        if(track.kind==='state'&&!supplyDrawn){
          supplyDrawn=true;
          const marks=w.supply_marks?.[key]||[];
          const bands=(w.supply_bands||[]).filter(band=>band.schema==='saved-supply-band/1'&&
            String(band.thread_id)===String(key)&&String(band.source_id)===String(w.source_id)&&
            !['限频','提频慢'].includes(band.label));
          if(!bands.length&&marks.length)bands.push({ranges_only:true});
          for(const [index,band] of bands.entries()){
            const rank=Number(band.rank||1),color=tone(rank),barY=y+14;
            if(band.ranges_only)pieces.push(`<g data-frame-trace-supply-band="${esc(key)}"><text x="180" y="${y+10}" font-size="11" font-weight="600" fill="#475569">算力供给 · 归因区间</text><rect x="180" y="${barY}" width="920" height="8" rx="2" fill="#f1f4f8"/>`);
            else pieces.push(`<g data-frame-trace-supply-band="${esc(key)}"><text x="180" y="${y+10}" font-size="11" font-weight="600" fill="${color}">${band.label?esc(band.label):esc(rank)+'. 算力供给'} · ${band.observation_only?'已保存频率证据':(band.impact_scope==='whole_startup'?'整段影响估算':'影响估算')+' '+fmt(band.total_impact_ms)+' ms'}</text><text x="1100" y="${y+10}" text-anchor="end" font-size="10" fill="#64748b">颜色越深，供给差距越大 · ${esc(band.aggregation_ms)} ms 聚合</text><rect x="180" y="${barY}" width="920" height="8" rx="2" fill="#f1f4f8"/>`);
            for(const segment of band.segments||[]){
              const ratio=Number(segment.compute_ratio),left=Math.max(0,segment.start_ms),right=Math.min(duration,segment.end_ms);
              if(!Number.isFinite(ratio)||ratio<0||ratio>1||!(right>left))continue;
              const strength=.12+.78*(1-ratio),rgb=[1,3,5].map(i=>Math.round(255+(parseInt(color.slice(i,i+2),16)-255)*strength));
              const frequency=value=>(Number(value)/1e6).toFixed(2)+' GHz';
              const range=segment.min_frequency!==segment.max_frequency?`（范围 ${frequency(segment.min_frequency)}～${frequency(segment.max_frequency)}）`:'';
              const detail=`${band.label||rank+'. 供给不足'}（模型估算） · CPU ${segment.cpu} · ${fmt(left+(w.axis_origin_ms||0))}～${fmt(right+(w.axis_origin_ms||0))} ms；平均频率 ${frequency(segment.frequency)}${range}；参考频率 ${frequency(segment.reference_frequency)}；核簇系数 ${Number(segment.compute_scale).toFixed(4)}；估算供给 ${(ratio*100).toFixed(1)}%；${segment.clipped?'原片段影响估算（已裁切显示）':'片段影响估算'} ${fmt(segment.estimated_impact_ms)} ms；合并 ${segment.samples} 段频点记录`;
              pieces.push(`<rect data-frame-trace-supply-segment="${esc(segment.cpu)}" data-frame-trace-detail="${esc(detail)}" x="${x(left)}" y="${barY}" width="${x(right)-x(left)}" height="8" rx="1" fill="rgb(${rgb.join(',')})" tabindex="0" role="button" aria-label="${esc(detail)}"><title>${esc(detail)}</title></rect>`);
            }
            for(const gap of band.unknown||[]){
              const left=Math.max(0,gap.start_ms),right=Math.min(duration,gap.end_ms);
              if(!(right>left))continue;
              const detail='Running 区间缺少频率证据，供给未知；未估算影响';
              pieces.push(`<rect data-frame-trace-supply-unknown="true" data-frame-trace-detail="${detail}" x="${x(left)}" y="${barY}" width="${x(right)-x(left)}" height="8" fill="url(#${id}-supply-unknown)" tabindex="0" role="button"><title>${detail}</title></rect>`);
            }
            if(index===0)for(const [i,mark] of marks.entries()){
              const stroke=tone(mark.rank),bx=176-16*(marks.length-i);
              const inset=marks.length===1?0:Math.min(1.6,3/(marks.length-1))*i;
              const label=esc(mark.rank+'. '+mark.label+' · '+fullName);
              pieces.push(`<g data-frame-trace-cause-badge="${mark.rank}" data-frame-trace-detail="${label}" role="button" tabindex="0" aria-label="${label}"><rect x="${bx}" y="${barY-2}" width="13" height="13" rx="2" fill="${stroke}"/><text x="${bx+6.5}" y="${barY+8}" text-anchor="middle" font-size="10" font-weight="700" fill="white">${mark.rank}</text><title>${label}</title></g>`);
              const spans=mark.ranges.map(r=>({left:r.start_ms,right:r.end_ms}));
              for(const group of denseOutlines(spans)){
                const left=x(group.left),right=x(group.right),origin=w.axis_origin_ms||0;
                const period=`${fmt(group.left+origin)}～${fmt(group.right+origin)} ms`;
                const detail=group.members.length>1
                  ?`${label} · 合并 ${group.members.length} 处标记 · ${period}；证据区间合计 ${fmt(group.measured)} ms`
                  :`${label} · ${period}`;
                pieces.push(`<rect data-frame-trace-supply-mark="${mark.rank}" data-supply-thread="${esc(key)}" data-frame-trace-cause-rank="${mark.rank}" x="${left}" y="${barY-1+inset}" width="${Math.max(.6,right-left)}" height="${10-2*inset}" rx="1" fill="none" stroke="${stroke}" stroke-width="${marks.length>1?1.5:2}" tabindex="0" role="button" aria-label="${detail}" data-frame-trace-detail="${detail}"><title>${detail}</title></rect>`);
              }
            }
            pieces.push('</g>');y+=30;
          }
        }
      });
      y=Math.max(y,threadTop+nameLines.length*16+roleLines.length*14+8);
      for(const cause of w.evidence_causes||[])if(cause.range_only&&!cause.unlocated)for(const range of cause.ranges||[]){
        if(String(range.thread_id)!==String(key)||String(range.source_id||'')!==String(w.source_id||''))continue;
        const left=Math.max(0,range.start_ms),right=Math.min(duration,range.end_ms);if(!(right>left))continue;
        pieces.push(`<rect data-frame-trace-cause-scope-range="${esc(cause.rank)}" x="${x(left)}" y="${threadTop}" width="${x(right)-x(left)}" height="${y-threadTop}" fill="none" stroke="${tone(Number(cause.rank))}"><title>${esc(cause.rank+'. '+cause.title)}</title></rect><g data-frame-trace-range-cause="${esc(cause.rank)}" pointer-events="none"><rect x="${x(left)+1}" y="${threadTop+1}" width="16" height="12" rx="2" fill="${tone(Number(cause.rank))}"/><text x="${x(left)+3}" y="${threadTop+11}" font-size="10" fill="white">${esc(cause.rank)}</text><title>${esc(cause.rank+'. '+cause.title)}</title></g>`);
      }
      y+=25;
    });
    const arrow=[];
    const endpoint=(relation,source)=>{
      const tid=source?relation.source_thread:relation.target_thread,stamp=source?relation.source_ms:relation.target_ms;
      const identity=source?relation.source_event_id:relation.target_event_id;
      const rawContext=w.context_kind==='requested_window_raw_facts';
      if(rawContext&&relation[source?'source_anchor_status':'target_anchor_status']!=='observed')return null;
      const own=(byThread.get(tid)||[]).flatMap(track=>track.events.filter(event=>
        (!rawContext||String(event.source_id||track.source_id||w.source_id||'')===String(relation.source_id||''))&&
        (relation.kind!=='wakeup'||(source?
          (track.kind==='state'&&!/^unknown$/i.test(event.name))||track.kind==='wakeup':
          (track.kind==='state'&&/^(sleep|s|d|io|uninterruptible)$/i.test(event.name))||
          (track.kind==='dependency'&&event.annotation_only===true)))));
      const bound=identity==null?null:own.find(event=>String(event.id)===String(identity)&&
        (relation.kind==='wakeup'&&!source?Math.abs(event.end_ms-stamp)<=1e-6:
          event.start_ms<=stamp+1e-6&&stamp<=event.end_ms+1e-6));
      if(bound)return eventLocations.get(bound);
      if(rawContext)return null;
      const events=(byThread.get(tid)||[]).filter(track=>track.kind==='state').flatMap(track=>track.events);
      const event=source?
        events.find(e=>e.start_ms<=stamp&&stamp<e.end_ms)||events.find(e=>Math.abs(e.end_ms-stamp)<=1e-6):
        events.find(e=>/^(sleep|s|d|io|uninterruptible)$/i.test(e.name)&&e.start_ms<stamp&&Math.abs(e.end_ms-stamp)<=1e-6);
      if(event)return eventLocations.get(event);
      // A known relation is not a located blocked-state endpoint. Keep its
      // evidence in the notes rather than pointing at a thread title.
      return relation.kind==='wakeup'?null:anchors.get(tid);
    };
    let unlocatedRelations=w.context_kind==='requested_window_raw_facts'?
      (w.unlocated_root_relations||0)+(w.relations||[]).filter(r=>rawRootRelation(w,r)&&(!byThread.has(r.source_thread)||!byThread.has(r.target_thread))).length:0;
    let renderedRelations=0;
    displayedRelations.forEach((r,j)=>{
      if(!anchors.has(r.source_thread)||!anchors.has(r.target_thread))return;
      const a=x(r.source_ms),b=x(r.target_ms),sy=endpoint(r,true),ty=endpoint(r,false),bend=12+j%3*6;
      if(sy==null||ty==null){unlocatedRelations++;return;}
      const kind=r.kind==='wakeup'?'调度唤醒':r.kind==='lock_owner'?'锁持有关系':'事件关联',detail=`${kind}：${r.label}；${fmt(r.source_ms+(w.axis_origin_ms||0))} → ${fmt(r.target_ms+(w.axis_origin_ms||0))} ms；${r.count>1?'合并 '+r.count+' 条相邻关联；':''}依据 ${r.members.map(m=>m.evidence_id||m.id).filter(Boolean).join('、')}`;
      const key=r.marked||evidenceRelations.has(String(r.id));
      const causeMarks=(w.evidence_relation_marks||[]).filter(mark=>(!w.startup_root_relations_only||mark.rank!==null)&&
        r.members.some(member=>String(member.id)===String(mark.id)&&String(member.source_id||w.source_id||'')===String(mark.source_id||'')&&
          member.kind===mark.kind&&String(member.source_thread)===String(mark.source_thread)&&String(member.target_thread)===String(mark.target_thread)));

      if(r.count>1)for(const [start,end,yy] of [[r.source_start_ms,r.source_end_ms,sy],[r.target_start_ms,r.target_end_ms,ty]]){
        arrow.push(`<rect x="${x(start)-2}" y="${yy-7}" width="${Math.max(4,x(end)-x(start)+4)}" height="14" rx="2" fill="none" stroke="#744ca0"><title>${esc(detail)}</title></rect>`);
      }
      const linked=singleFrame?causeMarks.map(mark=>`<desc data-frame-trace-relation-cause="${mark.rank}">${esc(mark.label)}</desc>`).join(''):'';
      const arrowDetail=esc(detail+(linked?'；关联根因 '+causeMarks.map(mark=>mark.rank).join('、'):''));
      arrow.push(`<path d="M ${a} ${sy} C ${a+bend} ${sy},${b+bend} ${ty},${b} ${ty}" fill="none" stroke="${causeMarks.length===1?tone(Number(causeMarks[0].rank||1)):key?'#c92539':r.kind==='wakeup'?'#744ca0':'#1d657d'}" stroke-width="${singleFrame?1.6:key?4:2}" ${r.kind==='flow'&&!fenceContext?'stroke-dasharray="5 3"':''} marker-end="url(#${id})" data-frame-trace-detail="${arrowDetail}" tabindex="0" role="button" aria-label="${arrowDetail}"><title>${arrowDetail}</title>${linked}</path>`);
      if(!singleFrame)for(const [index,mark] of causeMarks.entries()){
        const rank=Number(mark.rank||1),xx=(a+b)/2+index*16,yy=(sy+ty)/2;
        arrow.push(`<g data-frame-trace-relation-cause="${rank}" pointer-events="none"><rect x="${xx}" y="${yy-8}" width="${String(rank).length*6+6}" height="13" rx="2" fill="${tone(rank)}"/><text x="${xx+3}" y="${yy+2}" font-size="10" fill="white">${rank}</text><title>${esc(rank+'. '+mark.label)}</title></g>`);
      }
      renderedRelations++;
    });
    let axis='';for(let i=0;i<=6;i++)axis+=`<text x="${x(duration*i/6)}" y="18" text-anchor="middle" font-size="10">${fmt(duration*i/6+(w.axis_origin_ms||0))} ms</text><line x1="${x(duration*i/6)}" x2="${x(duration*i/6)}" y1="27" y2="${y}" stroke="#e8edf2"/>`;
    for(const mark of fenceContext?[]:w.milestones||[])axis+=`<line x1="${x(mark.time_ms)}" x2="${x(mark.time_ms)}" y1="27" y2="${y}" stroke="#7a8797" stroke-dasharray="5 4"><title>${esc(mark.label)} · ${fmt(mark.time_ms+(w.axis_origin_ms||0))} ms</title></line>${frameContext?'':`<text x="${x(mark.time_ms)}" y="30" font-size="10" text-anchor="${mark.time_ms>duration*.85?'end':'start'}">${esc(mark.label)}</text>`}`;
    const actualRange=w.analysis_range&&Number.isFinite(w.start_ns)?{
      start_ms:(w.analysis_range.start_ns-w.start_ns)/1e6,end_ms:(w.analysis_range.end_ns-w.start_ns)/1e6}:w.focus;
    const focus=actualRange&&(!wakeupChain||fenceContext)?`<rect data-frame-trace-analysis-range="true" x="${x(actualRange.start_ms)}" y="28" width="${(actualRange.end_ms-actualRange.start_ms)/duration*920}" height="${y-28}" fill="#fff1d6" opacity=".6"/>`:'';
    const unavailable=Object.values(w.relation_extraction||{}).includes('unavailable');
    const causes=w.evidence_causes||[];
    const supplyRanks=new Set((w.supply_bands||[]).filter(band=>band.schema==='saved-supply-band/1'&&!band.label&&
      String(band.source_id)===String(w.source_id)&&displayTracks.some(track=>track.kind==='state'&&
        String(track.thread_key)===String(band.thread_id))).map(band=>Number(band.rank)));
    const legend=causes.length?causes.map(item=>`<span class="frame-trace-cause"><i style="border-color:${tone(Number(item.rank))}"></i><strong>${esc(item.rank)}. ${esc(item.title)}${supplyRanks.has(Number(item.rank))?' · 模型估算细条':item.range_only?' · \u89c2\u6d4b\u533a\u95f4':item.unlocated?' · \u672a\u5b9a\u4f4d\u539f\u59cb\u4e8b\u4ef6':''}${item.incomplete_wake_path?' · 唤醒链未完整定位':''}</strong></span>`).join('')
      :`<span class="frame-trace-cause"><i></i><strong>${esc(w.evidence_cause||'关键证据')}</strong></span>`;
    const contextNote=w.io_context_compacted?' 依赖线程仅展示关键证据。':'';
    const footer=w.context_kind==='requested_window_raw_facts'?`${displayTracks.reduce((n,t)=>n+t.events.length,0)} 个原始事件 · ${renderedRelations?'展示 '+renderedRelations+' 条根因引用关系。':'根因未引用唤醒关系。'}${unlocatedRelations?' '+unlocatedRelations+' 条关系缺少可定位的事件端点。':''}${w.truncated||w.relations_truncated?' 已达到提取上限。':''}`:frameContext?`${displayTracks.reduce((n,t)=>n+t.events.length,0)} 个原始事件 · ${w.relations?.length?`展示 ${renderedRelations} 条主要关联（已提取 ${w.relations.length} 条）。`:'未观测到关联。'}${unlocatedRelations?` ${unlocatedRelations} 条关联缺少可定位的事件端点。`:''}${w.truncated||w.relations_truncated?' 已达到提取上限。':''}`:`${w.source_kind==='fence_window_cohort'?'':w.relations?.length?`展示 ${displayedRelations.length-unlocatedRelations} 条主要关联（已提取 ${w.relations.length} 条）。`:w.focus_omitted_relations?'':'未观测到线程关联。'}${unlocatedRelations?` ${unlocatedRelations} 条关联缺少可定位的事件端点。`:''}${unavailable?' 部分关联表不可用。':''}${w.truncated||w.relations_truncated?' 达到提取上限，图中证据不完整。':''}${w.focus_omitted_tracks||w.focus_omitted_relations?` 省略 ${w.focus_omitted_tracks} 条上下文轨道、${w.focus_omitted_relations} 条其他关系。`:''}${w.focus_unavailable?' 缺少结论标记。':''}${(w.pipeline_gaps||[]).map(gap=>' '+esc(gap)).join('')}`;
    return `<details class="frame-trace-side" ${open?'open':''}><summary>${label}${w.source_kind==='startup_trace_facts'&&label==='完整时序（按需展开）'?'':' · '+(w.context_kind==='requested_window_raw_facts'?'原始线程时序':wakeupChain?'关键线程时序':w.source_kind==='fence_window_cohort'?'区间及前序关键线程时序':'关键线程时序')}${evidenceCount?` <span class="frame-trace-key-count">${wakeupChain?displayedRelations.filter(r=>r.kind==='wakeup').length+' 条主要唤醒关系':evidenceCount+' 处关键事件'}</span>`:''}</summary>${w.selection_note?'<div class="frame-trace-key-label">'+esc(w.selection_note)+'</div>':''}${w.source_kind==='fence_window_cohort'&&w.context_kind!=='requested_window_raw_facts'?'<div class="frame-trace-key-label">前序区间　│　观测区间（浅黄）</div>':''}${evidenceCount||causes.length||evidenceRelations.size?`<div class="frame-trace-key-label">${legend}<span>${wakeupChain?'红线 · 唤醒关系':w.source_kind==='fence_window_cohort'?'实线框 · 结论证据':'彩色框 · 编号根因'}</span></div>`:''}<div style="overflow:auto"><svg style="width:100%;min-width:800px" viewBox="0 0 1140 ${y}" role="img" aria-label="${label}线程等待与关联事件"><defs><marker id="${id}" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6" fill="#475569"/></marker></defs>${axis}${focus}${pieces.join('')}${arrow.join('')}</svg></div><p title="${esc((w.pipeline_gaps||[]).join(' '))}">${footer}${contextNote}</p></details>`;
  }
  function render(frame,side='target'){
    const evidence=resolveEvidence(frame);
    return evidence?.then?evidence.then(value=>renderEvidence(value,side)):renderEvidence(evidence,side);
  }
  function renderEvidence(evidence,side,scale){
    if(!evidence)return '';
    if(evidence.startup)return `<section class="frame-trace-evidence"><h4>${esc(evidence.title)}</h4><div class="startup-timeline-legend"><span style="--c:#64ac8c">Running</span><span style="--c:#e0aa56">Runnable</span><span style="--c:#b5bdc9">等待</span><span style="--c:#7cabc0">函数调用栈</span><span style="--c:#c92539">关键耗时与唤醒关系</span></div>${startupView(evidence.target,evidence.single_group?'启动过程':'启动记录')}<p class="frame-trace-detail"></p></section>`;
    const cohort=evidence.target?.source_kind==='fence_window_cohort';
    const draw=(w,name)=>scale&&w?windowView({...w,axis_origin_ms:0},name,true,scale):windowView(w,name,true);
    return `<section class="frame-trace-evidence"><h4>${esc(evidence.title||'Trace缩略图')}</h4><p>${scale?'按各自窗口起点对齐 · ':''}绿色 Running · 橙色 Runnable · 灰色等待 · ${evidence.target?.evidence_kind==='wakeup_chain'?'紫色等待关系':'蓝色函数'}${cohort?' · 浅黄分析窗口':''}</p>${draw(evidence.target,cohort?'当前 Trace':side==='baseline'?'基线版本':'目标版本',true)}${draw(evidence.baseline,side==='baseline'?'目标版本 · 对应帧':'基线版本 · 对应帧',true)}<p class="frame-trace-detail"></p></section>`;
  }
  if(typeof document!=='undefined'){
    const filterStageProblems=(panel,stage,overview=false)=>{
      const article=panel.closest('article');if(!article)return;
      const w=startupWindows.get(panel.dataset?.startupFocusPanel);
      // Baseline coordinates cannot filter target-side cause intervals.
      // Link by the paired cause identity already projected on both charts.
      const labels=stage&&w?.comparison_side==='baseline'?
        (w.focus_regions||[]).filter(r=>r.end_ms>stage.start_ms&&r.start_ms<stage.end_ms).map(r=>r.label):null;
      article.querySelectorAll('[data-startup-problem-start]').forEach(item=>{
        if(item.dataset.startupProblemStart==null)return;
        const visible=labels?labels.includes(item.dataset.startupCauseTitle):
          !stage||overlapsStartup({start_ms:Number(item.dataset.startupProblemStart),end_ms:Number(item.dataset.startupProblemEnd),
            ranges:item.dataset.startupProblemRanges?JSON.parse(item.dataset.startupProblemRanges):null},stage);
        item.hidden=!visible;
      });
      const status=article.querySelector('[data-startup-problem-status]');
      if(status){status.hidden=true;status.textContent='';}
      if(typeof CustomEvent!=='undefined')article.dispatchEvent(new CustomEvent('startup-stage-selection',{bubbles:true,detail:{stage,overview,labels}}));
    };
    const showStartupOverview=(panel,w)=>{
      filterStageProblems(panel,null,true);
      panel.startupSelection=null;
      panel.querySelectorAll('[data-startup-focus]').forEach(button=>{button.hidden=false;button.setAttribute('aria-pressed','false');});
      panel.querySelector('.startup-focus-local').innerHTML=windowView(startupPhaseView(w,{start_ms:0,end_ms:w.duration_ms},panel),'完整启动过程 · 0.00 ～ '+fmt(w.duration_ms)+' ms',true);
    };
    document.addEventListener('startup-overview-request',e=>{
      const panel=e.target.querySelector('[data-startup-focus-panel]');if(!panel)return;
      const w=startupWindows.get(panel.dataset.startupFocusPanel);if(w)showStartupOverview(panel,w);
    });
    const selectStage=(node,key,index)=>{
      const w=startupWindows.get(key),isPhase=String(index).startsWith('phase:');
      const stage=isPhase?w?.overview_phases?.[Number(String(index).slice(6))]:w?.overview_stages?.[Number(index)];if(!stage)return;
      const panel=node.closest('[data-startup-focus-panel]');
      panel.startupSelection=stage;
      filterStageProblems(panel,stage,isPhase);
      const candidates=(w.focus_regions||[]).map((r,i)=>({region:r,index:i,overlap:Math.min(r.end_ms,stage.end_ms)-Math.max(r.start_ms,stage.start_ms)}))
        .filter(r=>r.overlap>0).sort((a,b)=>b.overlap-a.overlap);
      const phaseSelection=isPhase||!!w.process_phase_model;
      const selected=phaseSelection?null:candidates[0];
      panel.querySelectorAll('[data-startup-focus]').forEach(button=>{
        const region=w.focus_regions?.[Number(button.dataset.region)];
        button.hidden=!region||!overlapsStartup(region,stage);
        button.setAttribute('aria-pressed',String(!!selected&&Number(button.dataset.region)===selected.index));
      });
      const region=selected?selected.region:stage;
      panel.querySelector('.startup-focus-local').innerHTML=phaseSelection?
        windowView(startupPhaseView(w,stage,panel),'阶段全景 · '+stage.label+' · '+fmt(stage.start_ms)+' ～ '+fmt(stage.end_ms)+' ms',true):
        windowView(cropStartup(w,region),'局部放大 · '+fmt(region.start_ms)+' ～ '+fmt(region.end_ms)+' ms',true);
      const phases=(w.overview_phases||[]).filter(p=>p.status!=='boundary_not_observed'&&p.end_ms>stage.start_ms&&p.start_ms<stage.end_ms).map(p=>p.label);
      panel.querySelector('.startup-stage-detail').textContent=`${!isPhase&&phases.length?phases.join(' / ')+' · ':''}${stage.label} · 启动后 ${fmt(stage.start_ms)}～${fmt(stage.end_ms)} ms · 耗时 ${fmt(stage.end_ms-stage.start_ms)} ms`;
      if(stage.scheduler){
        const s=stage.scheduler;
        panel.querySelector('.startup-stage-detail').textContent+=s.status==='inconsistent'?' · 调度区间冲突，耗时未计算':
          ` · Running ${fmt(s.running_ns/1e6)} ms · Runnable ${fmt(s.runnable_ns/1e6)} ms · 等待 ${fmt((s.sleep_ns+s.uninterruptible_ns+s.io_ns)/1e6)} ms`+
          (s.status==='complete'?'':` · 未观测 ${fmt(s.unobserved_ns/1e6)} ms`);
      }
      panel.querySelector('[data-startup-stage-picker]').value=String(index);
      panel.querySelectorAll('[data-startup-stage]').forEach(g=>{
        const selected=String(g.dataset.stageIndex)===String(index);
        g.setAttribute('aria-pressed',String(selected));
        g.querySelector('rect').setAttribute('stroke',selected?'#2f6fed':'none');
        g.querySelector('rect').setAttribute('stroke-width',selected?'2':'0');
      });
      if(selected&&typeof CustomEvent!=='undefined')panel.dispatchEvent(new CustomEvent('startup-focus-selection',{bubbles:true,detail:selected.region}));
    };
    const inspectStage=e=>{
      const node=e.target.closest('[data-startup-stage]');if(!node)return;
      if(e.type==='keydown'){if(!['Enter',' '].includes(e.key))return;e.preventDefault();}
      selectStage(node,node.dataset.startupStage,node.dataset.stageIndex);
    };
    document.addEventListener('click',inspectStage);document.addEventListener('keydown',inspectStage);
    const inspectPhaseCause=e=>{
      const node=e.target.closest('[data-startup-phase-cause]');if(!node)return;
      if(e.type==='keydown'){if(!['Enter',' '].includes(e.key))return;e.preventDefault();}
      node.closest('article').dispatchEvent(new CustomEvent('startup-root-selection',{bubbles:true,detail:{
        label:node.dataset.startupPhaseCause,start_ms:Number(node.dataset.causeStart),end_ms:Number(node.dataset.causeEnd)}}));
    };
    document.addEventListener('click',inspectPhaseCause);document.addEventListener('keydown',inspectPhaseCause);
    document.addEventListener('change',e=>{
      const picker=e.target.closest('[data-startup-stage-picker]');
      if(picker&&picker.value!=='')selectStage(picker,picker.dataset.startupStagePicker,picker.value);
      else if(picker){
        const panel=picker.closest('[data-startup-focus-panel]');
        const w=startupWindows.get(picker.dataset.startupStagePicker);showStartupOverview(panel,w);
        panel.querySelectorAll('[data-startup-stage]').forEach(g=>{g.setAttribute('aria-pressed','false');g.querySelector('rect').setAttribute('stroke','none');});
        panel.querySelector('.startup-stage-detail').textContent='';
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
      if(typeof CustomEvent!=='undefined')panel.dispatchEvent(new CustomEvent('startup-focus-selection',{bubbles:true,detail:region}));
    });
    document.addEventListener('startup-root-selection',e=>{
      e.target.querySelectorAll('[data-startup-focus-panel]').forEach(panel=>{
      const w=startupWindows.get(panel.dataset.startupFocusPanel);if(!w)return;
      const requested=e.detail;
      const region=(w.focus_regions||[]).filter(r=>r.label===requested.label)
        .sort((a,b)=>Math.abs(a.start_ms-requested.start_ms)-Math.abs(b.start_ms-requested.start_ms))[0];
      if(!region){
        // Clear stale evidence from an earlier selection, but never borrow
        // another side's timestamps to manufacture a corresponding witness.
        panel.querySelector('.startup-focus-local').innerHTML=windowView(cropStartup(w,{
          start_ms:0,end_ms:w.duration_ms,phase_overview:true,evidence_events:[],label:''
        }),'本侧未定位对应证据 · 完整启动过程',true);
        panel.querySelectorAll('[data-startup-focus]').forEach(button=>button.setAttribute('aria-pressed','false'));
        return;
      }
      panel.querySelector('.startup-focus-local').innerHTML=windowView(cropStartup(w,region),'局部放大 · '+fmt(region.start_ms)+' ～ '+fmt(region.end_ms)+' ms',true);
      panel.querySelectorAll('[data-startup-focus]').forEach(button=>{
        const r=w.focus_regions?.[Number(button.dataset.region)];
        button.setAttribute('aria-pressed',String(r?.label===region.label));
      });
      if(typeof CustomEvent!=='undefined')panel.dispatchEvent(new CustomEvent('startup-focus-selection',{bubbles:true,detail:region}));
      });
    });
    const inspect=e=>{if(e.type==='keydown'&&!['Enter',' '].includes(e.key))return;const node=e.target.closest('[data-frame-trace-detail]');if(!node)return;if(e.type==='keydown')e.preventDefault();node.closest('.frame-trace-evidence').querySelector('.frame-trace-detail').textContent=node.dataset.frameTraceDetail;};
    document.addEventListener('click',inspect);document.addEventListener('keydown',inspect);
  }
  // Only collapsed, fully rendered panels count towards the page-local limit.
  const collapsed=new Set();
  function release(container){
    collapsed.delete(container);
    container.querySelectorAll('[data-startup-focus-panel]').forEach(panel=>
      startupWindows.delete(panel.dataset.startupFocusPanel));
    container.replaceChildren();
    delete container.dataset.thumbnailReady;
  }
  function collapse(panel){
    if(!panel.dataset.thumbnailReady){release(panel);return;}
    collapsed.add(panel);
    if(collapsed.size>4)release(collapsed.values().next().value);
  }
  return {render,renderEvidence,attributionWindow,causeTitle,resolveEvidence,savedEvidence,conclusionFocus,
    sheetView(w,scale,region){
      if(!region)return windowView({...w,axis_origin_ms:0},'',true,scale);
      const zoom=cropStartup(w,{...region,phase_overview:true,evidence_events:w.evidence_events});
      return windowView({...zoom,analysis_range:null,focus:null,supply_marks:null},'',true,scale);
    },
    release,collapse,reopen:panel=>collapsed.delete(panel),
    beginFramePage:()=>{startupWindows.clear();collapsed.clear();}};
})();
