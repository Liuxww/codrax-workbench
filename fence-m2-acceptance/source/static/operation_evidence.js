/* Operation evidence: recorded frame spans, not reconstructed inner Trace. */
globalThis.PerfSageOperationEvidence = (() => {
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const n=v=>Number.isFinite(Number(v))?Number(v):0,fmt=v=>n(v).toFixed(2);
  function handling(pair, keys=null){
    const advice=(pair.handling_advice||[]).filter(a=>!keys||(a.frame_keys||[]).some(k=>keys.has(k)));
    return advice.length?advice.slice(0,3).map(a=>`${a.title}：${a.actions.join('；')}（关联 ${a.frame_keys.length} 个操作内样本；不代表本区间全部帧的根因）`).join('。'):
      '该范围尚无通过帧标识关联的具体处理建议，不能仅凭连续长帧判定重复绘制、资源等待或责任线程。';
  }
  function render(pair){
    const isCase=pair.scope==='test_case';
    const sides=[pair.target||{},pair.baseline||{}], names=['目标','基线'];
    const fullDuration=Math.max(0,...sides.map(s=>n(s.operation_duration_ms)));
    const evidenceEnd=Math.max(0,...sides.flatMap(s=>(s.timeline?.points||[]).map(p=>n(p.t_ms)+n(p.cost_ms))),...sides.flatMap(s=>(s.timeline_events||[]).map(e=>Math.max(n(e.t_ms),n(e.end_ms)))));
    const max=evidenceEnd>0?Math.ceil(evidenceEnd*1.03*100)/100:Math.max(1,fullDuration);
    const x=t=>170+Math.min(max,Math.max(0,n(t)))/max*1000;
    let y=36,svg=[],buttons=[];
    sides.forEach((s,side)=>{
      const points=[...(s.timeline?.points||[])].sort((a,b)=>n(a.t_ms)-n(b.t_ms));
      const index=new Map(points.map(p=>[p.index,p]));
      const regions=isCase?(s.evidence_regions||[]):(s.consecutive_overrun_runs||[]).slice().sort((a,b)=>b.length-a.length).slice(0,3).map(r=>{
        const a=index.get(r.start_index),b=index.get(r.end_index);
        return a&&b?{...r,start:n(a.t_ms),end:n(b.t_ms)+n(b.cost_ms)}:null;
      }).filter(Boolean);
      const top=y,lanes=[],blocks=[];
      points.forEach(p=>{let lane=lanes.findIndex(end=>end<=n(p.t_ms));if(lane<0)lane=lanes.length;lanes[lane]=n(p.t_ms)+n(p.cost_ms);
        const color=p.is_jank?'#c75d52':n(p.cost_ms)>16.67?'#d7a85e':'#769eae';
        blocks.push(`<rect x="${x(p.t_ms)}" y="${y+lane*20}" width="${Math.max(.7,n(p.cost_ms)/max*1000)}" height="16" rx="2" fill="${color}" ${p.is_display===false?'stroke="#47386b" stroke-width="2" stroke-dasharray="3 2"':''}><title>${esc(p.frame_key)} · 开始 ${fmt(p.t_ms)} ms · 耗时 ${fmt(p.cost_ms)} ms · ${p.is_jank?'丢帧':'未丢帧'} · ${p.is_display===false?'未送显':p.is_display===true?'送显':'送显未知'}</title></rect>`);
      });
      svg.push(`<text x="8" y="${y+13}" font-size="13">${names[side]} · 帧</text>`,...blocks);
      y+=Math.max(28,lanes.length*20+10);
      if(isCase){
        svg.push(`<text x="8" y="${y+12}" font-size="10">操作定位／数据覆盖</text>`);
        (s.operation_spans||[]).forEach(span=>svg.push(`<rect x="${x(span.start)}" y="${y}" width="${Math.max(1,(span.end-span.start)/max*1000)}" height="16" fill="#dce7ef"><title>第${span.ordinal}步 ${esc(span.name)} · ${fmt(span.start)} ～ ${fmt(span.end)} ms</title></rect><text x="${x(span.start)+2}" y="${y+12}" font-size="10">${span.ordinal}</text>`));y+=28;
      }
      const events=s.timeline_events||[],tracks=new Map();
      events.forEach(e=>{const kind=['input','click','swipe'].includes(e.status)?'交互':'生命周期／事件';const key=kind+' · '+(e.thread_name||'未知线程');if(!tracks.has(key))tracks.set(key,[]);tracks.get(key).push(e);});
      tracks.forEach((values,label)=>{
        svg.push(`<text x="8" y="${y+12}" font-size="10">${esc(label.slice(0,24))}</text>`);
        values.forEach(e=>svg.push(`<rect x="${x(e.t_ms)}" y="${y}" width="${Math.max(2,(n(e.end_ms)-n(e.t_ms))/max*1000)}" height="12" fill="#5b8d7c"><title>${esc(e.thread_name)} · ${esc(e.status)} · ${fmt(e.t_ms)} ～ ${fmt(e.end_ms)} ms</title></rect>`));y+=23;
      });
      if(!events.length){svg.push(`<text x="170" y="${y+12}" font-size="11" fill="#64748b">未提供交互／生命周期事件</text>`);y+=23;}
      regions.forEach((r,j)=>{
        const id=side+'-'+j;
        svg.push(`<rect class="op-evidence-region" data-region="${id}" x="${x(r.start)}" y="${top-4}" width="${Math.max(1,x(r.end)-x(r.start))}" height="${y-top}" fill="#f59e0b" opacity="0" pointer-events="none" stroke="#b45309"/>`);
        const inside=points.filter(p=>n(p.t_ms)>=r.start&&n(p.t_ms)<r.end);
        const stats=s.timeline?.sampled?'轨道已抽样，不计算该区间全量帧数。':`该区间按帧开始时间计入 ${inside.length} 帧，其中丢帧 ${inside.filter(p=>p.is_jank).length} 帧、超16.67ms ${inside.filter(p=>n(p.cost_ms)>16.67).length} 帧。`;
        const nearby=events.filter(e=>n(e.t_ms)<r.end&&n(e.end_ms)>=r.start).map(e=>`${e.thread_name||'未知线程'} ${e.status}`);
        const why=isCase?r.why:`${names[side]}在 ${fmt(r.start)} ～ ${fmt(r.end)} ms 出现连续 ${r.length} 帧超16.67ms。${stats}${nearby.length?' 同期事件：'+[...new Set(nearby)].join('、')+'。':' 此区间未提供重叠事件。'}时间重叠不是因果证明。`;
        const action=isCase?r.action:handling(pair,new Set(inside.map(p=>p.frame_key)));
        buttons.push(`<button type="button" data-op-region="${id}" data-why="${esc(why)}" data-action="${esc(action)}">${isCase?esc(r.label):`${names[side]}连续 ${r.length} 帧超16.67ms · ${fmt(r.start)} ms`}</button>`);
      });
      svg.push(`<line x1="0" x2="1190" y1="${y+5}" y2="${y+5}" stroke="#dbe4ed"/>`);y+=30;
    });
    let axis='';for(let i=0;i<=8;i++)axis+=`<text x="${x(max*i/8)}" y="20" text-anchor="middle" font-size="11">${fmt(max*i/8)} ms</text><line x1="${x(max*i/8)}" x2="${x(max*i/8)}" y1="27" y2="${y}" stroke="#eef2f6"/>`;
    return `<section class="operation-evidence-timeline"><h4>${isCase?'用例级结论的时间证据':'哪些时间段支撑这个操作的问题'}</h4><p>显示范围 0 ～ ${fmt(max)} ms，按最后一个帧／事件自动确定并留少量边距；完整范围 ${fmt(fullDuration)} ms。未显示的尾部不能解释为没有活动。</p><p>时间块宽度为帧耗时；红色：丢帧，金色：非丢帧但超16.67ms，蓝色：其余帧，紫色虚线边框：未送显。重叠帧错层显示，不代表不同线程。</p><div class="op-evidence-buttons">${buttons.join('')||(isCase?'当前配对范围无丢帧差值，不生成劣化区间。':'未发现可定位的连续超16.67ms区段；抽样缺少端点时不猜测位置。')}<button type="button" data-op-reset>清除高亮</button></div><p class="op-evidence-why">${isCase?esc(pair.conclusion):'点击上方区段，查看对应时间证据。'}</p><p class="op-evidence-action"></p><div style="overflow-x:auto"><svg style="min-width:900px;width:100%" viewBox="0 0 1200 ${y}" role="img" aria-label="${isCase?'用例级':'操作级'}帧和事件证据时间轴">${axis}${svg.join('')}</svg></div><p>${isCase?'每侧以本次执行最早的已提供操作为时间原点，按真实开始时间放置全部已配对操作；保留中间间隔。操作仅用于定位，未覆盖时段不推断帧活动。':'两版本使用各自操作起点，'}不表示逐帧配对；空白不直接判为异常，丢帧数仅来自丢帧表。${sides.some(s=>s.timeline?.sampled)?'帧轨道已抽样，不能用可见时间块数代替全量统计。':''}事件来自每个操作最多200条的提取结果；缺失事件不推断生命周期持续状态。完整统计见下方详情。</p></section>`;
  }
  if(typeof document!=='undefined')document.addEventListener('click',e=>{
    const button=e.target.closest('[data-op-region],[data-op-reset]');if(!button)return;
    const host=button.closest('.operation-evidence-timeline');if(!host)return;
    host.querySelectorAll('[data-region]').forEach(r=>r.setAttribute('opacity',r.dataset.region===button.dataset.opRegion?'.22':'0'));
    host.querySelector('.op-evidence-why').textContent=button.dataset.why||'点击上方区段，查看对应时间证据。';
    host.querySelector('.op-evidence-action').textContent=button.dataset.action?'处理方向：'+button.dataset.action:'';
  });
  function mergeTrial(rows){
    const valid=rows.every(p=>['target','baseline'].every(side=>p[side]?.operation_start_us!=null&&Number.isFinite(Number(p[side].operation_start_us))&&Number.isFinite(Number(p[side].operation_duration_ms))));
    if(!valid)return null;
    const deltas=rows.map(p=>({p,delta:n(p.target.jank_count)-n(p.baseline.jank_count)}));
    const increases=deltas.filter(v=>v.delta>0).sort((a,b)=>b.delta-a.delta);
    const changes=increases.length?increases:deltas.filter(v=>v.delta<0).sort((a,b)=>a.delta-b.delta);
    const target=rows.reduce((sum,p)=>sum+n(p.target.jank_count),0),base=rows.reduce((sum,p)=>sum+n(p.baseline.jank_count),0),total=target-base;
    const lead=changes[0];
    const conclusion=`本次执行已配对范围：目标丢帧 ${target}，基线 ${base}，差值 ${total>0?'+':''}${total} 帧。${lead?`${increases.length?'新增丢帧最多':'丢帧减少最多'}的区间在第${lead.p.target.operation_ordinal}步“${lead.p.target.operation_name}”，差值 ${lead.delta>0?'+':''}${lead.delta} 帧。`:'各配对区间丢帧数相同，不代表其他性能指标没有变化。'}`;
    const merged={scope:'test_case',conclusion};
    for(const side of ['target','baseline']){
      const origin=Math.min(...rows.map(p=>Number(p[side].operation_start_us)));
      const result={timeline:{points:[],sampled:false},timeline_events:[],operation_spans:[],evidence_regions:[],operation_duration_ms:0};
      const events=new Map();
      rows.forEach((p,ordinalIndex)=>{
        const s=p[side],offset=(Number(s.operation_start_us)-origin)/1000,end=offset+n(s.operation_duration_ms);
        result.operation_duration_ms=Math.max(result.operation_duration_ms,end);
        result.operation_spans.push({start:offset,end,ordinal:s.operation_ordinal??p.target.operation_ordinal,name:s.operation_name??p.target.operation_name});
        result.timeline.sampled ||= Boolean(s.timeline?.sampled);
        (s.timeline?.points||[]).forEach(f=>result.timeline.points.push({...f,index:`${ordinalIndex}:${f.index}`,t_ms:offset+n(f.t_ms)}));
        (s.timeline_events||[]).forEach(e=>{const event={...e,t_ms:offset+n(e.t_ms),end_ms:offset+n(e.end_ms)};events.set(JSON.stringify([event.t_ms,event.end_ms,event.thread_name,event.status]),event);});
        const rank=changes.slice(0,3).findIndex(v=>v.p===p);
        if(rank>=0){
          const change=changes[rank],scopeName=`第${p.target.operation_ordinal}步“${p.target.operation_name}”`;
          const why=`${scopeName}是本次用例执行中${increases.length?'新增丢帧':'丢帧减少'}的第${rank+1}个主要来源：目标 ${p.target.jank_count}，基线 ${p.baseline.jank_count}，差值 ${change.delta>0?'+':''}${change.delta} 帧。高亮仅定位该证据区间，操作名称不等于根因。`;
          const hasLifecycle=(s.timeline_events||[]).some(e=>['start','resume','pause','stop'].includes(e.status));
          const action=handling(p);
          result.evidence_regions.push({start:offset,end,label:`${side==='target'?'目标':'基线'} · ${scopeName} · 差值 ${change.delta>0?'+':''}${change.delta}`,why,action});
        }
      });
      result.timeline.points.sort((a,b)=>a.t_ms-b.t_ms);
      result.timeline_events=[...events.values()].sort((a,b)=>a.t_ms-b.t_ms);
      result.operation_spans.sort((a,b)=>a.start-b.start);
      merged[side]=result;
    }
    return merged;
  }
  function renderTrials(pairs){
    const trials=new Map();
    pairs.forEach(p=>{
      const tid=String(p.target?.trial_id??'未知执行');
      if(!trials.has(tid))trials.set(tid,[]);
      trials.get(tid).push(p);
    });
    return `<section class="case-trial-evidence"><h4>用例问题的时间证据</h4><p>每个 trial 一张用例级图，展示丢帧变化集中在哪里。操作仅作为轨道上的定位标记，不拆成独立图。</p>${[...trials].map(([trial,rows],index)=>{
      const merged=mergeTrial(rows);
      return `<details class="application-data case-trial" ${index===0?'open':''}><summary>测试执行 ${esc(trial)} · 用例级证据</summary>${merged?render(merged):'<p>缺少操作的真实开始时间或时长，无法放置用例级时序；不按操作序号拼接。请补充原始时间字段。</p>'}</details>`;
    }).join('')}</section>`;
  }
  return {render,renderTrials,mergeTrial,handling};
})();
