/* Offline bounded Trace viewer. No network, eval, or external dependencies. */
(() => {
  const windows = REPORT_DATA.local_trace_windows || {};
  if (!Object.keys(windows).length) return;
  const style = document.createElement('style');
  style.textContent = `.lt-launch{position:fixed;bottom:18px;right:24px;z-index:1000;background:#164e63;color:white;border:0;border-radius:8px;padding:10px 16px;cursor:pointer}.lt-dialog{width:min(1400px,94vw);max-height:92vh;border:1px solid #cbd5e1;border-radius:12px;padding:22px;background:white;color:#0f172a}.lt-dialog::backdrop{background:#0f172a99}.lt-toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:12px 0}.lt-toolbar button,.lt-toolbar select,.lt-toolbar input{padding:6px;border:1px solid #cbd5e1;border-radius:5px}.lt-toolbar input{width:90px}.lt-note{color:#64748b;font-size:13px;margin:8px 0}.lt-evidence{border-left:3px solid #0891b2;padding:8px 12px;line-height:1.8;background:#f0f9ff}.lt-canvas{overflow:auto;border:1px solid #e2e8f0;max-height:52vh}.lt-canvas svg{min-width:850px;width:100%;display:block;user-select:none}.lt-details{padding:12px;background:#f8fafc;white-space:pre-wrap;line-height:1.6}.lt-event{cursor:pointer}.lt-event:hover{stroke:#0f172a;stroke-width:2}`;
  document.head.append(style);
  const dialog=document.createElement('dialog');dialog.className='lt-dialog';document.body.append(dialog);
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=v=>Number(v).toFixed(2);
  let key=Object.keys(windows)[0], version='target', lo=0, hi=1;
  function open(k){key=k||key;lo=0;hi=windows[key][version]?.duration_ms||32;render();if(!dialog.open)dialog.showModal();}
  document.addEventListener('click',e=>{const b=e.target.closest('[data-local-trace-key]');if(b&&windows[b.dataset.localTraceKey])open(b.dataset.localTraceKey);});
  function render(){
    const entry=windows[key], w=entry[version];
    dialog.innerHTML=`<div class="lt-toolbar"><h2 style="margin:0;flex:1">${esc(entry.title)}</h2><button data-do="close">关闭</button></div><p class="lt-note">${esc(entry.description||'局部原始事件；未绘制的轨道不代表没有相关活动。')}</p><div class="lt-evidence">${[['什么问题',entry.problem],['为什么',entry.why],['如何处理',entry.action]].filter(x=>x[1]).map(x=>`<div><b>${x[0]}：</b>${esc(x[1])}</div>`).join('')}</div><div class="lt-toolbar"><select data-role="window">${Object.entries(windows).map(([k,v])=>`<option value="${esc(k)}" ${k===key?'selected':''}>${esc(v.title)}</option>`).join('')}</select><select data-role="version"><option value="target" ${version==='target'?'selected':''}>目标版本</option><option value="baseline" ${version==='baseline'?'selected':''}>基线版本</option></select><label>起点 ms <input data-role="lo" type="number" min="0" step="0.01" value="${fmt(lo)}"></label><label>终点 ms <input data-role="hi" type="number" step="0.01" value="${fmt(hi)}"></label><button data-do="apply">查看区间</button><button data-do="in">放大</button><button data-do="out">缩小</button><button data-do="left">←</button><button data-do="right">→</button><button data-do="reset">完整窗口</button></div><div class="lt-note">绿色 Running · 橙色 Runnable · 灰色 Sleep · 紫色 D · 蓝色函数。浅红背景为关注区间。点击切片查看详情，拖动空白区域框选时间。两版本时间轴独立。</div><div class="lt-canvas"></div><div class="lt-details">点击函数或线程状态查看时间证据。</div>`;
    dialog.querySelector('[data-do="close"]').onclick=()=>dialog.close();
    dialog.querySelector('[data-role="window"]').onchange=e=>{key=e.target.value;lo=0;hi=windows[key][version]?.duration_ms||32;render();};
    dialog.querySelector('[data-role="version"]').onchange=e=>{version=e.target.value;lo=0;hi=windows[key][version]?.duration_ms||32;render();};
    if(!w){dialog.querySelector('.lt-canvas').textContent='该版本未提供局部 Trace，不能恢复时序。';return;}
    const setRange=(a,b)=>{const length=Math.min(w.duration_ms,Math.max(.01,b-a));lo=Math.max(0,Math.min(w.duration_ms-length,a));hi=lo+length;render();};
    dialog.querySelectorAll('[data-do]').forEach(b=>{if(b.dataset.do==='close')return;b.onclick=()=>{const span=hi-lo,mid=(lo+hi)/2;switch(b.dataset.do){case 'apply':{const a=Number(dialog.querySelector('[data-role="lo"]').value),z=Number(dialog.querySelector('[data-role="hi"]').value);if(Number.isFinite(a)&&Number.isFinite(z)&&z>a)setRange(a,z);break;}case 'in':setRange(mid-span/4,mid+span/4);break;case 'out':setRange(mid-span,mid+span);break;case 'left':setRange(lo-span/2,hi-span/2);break;case 'right':setRange(lo+span/2,hi+span/2);break;default:setRange(0,w.duration_ms);}};});
    const width=1200,left=205,plot=975,x=t=>left+(t-lo)/(hi-lo)*plot;
    let y=34, pieces=[], indexed=[];
    w.tracks.forEach(track=>{
      const depth=Math.max(0,...track.events.map(e=>e.depth||0)),height=(depth+1)*23+12;
      pieces.push(`<text x="8" y="${y+16}" font-size="12" fill="#334155">${esc(track.thread_name).slice(0,90)}</text><text x="8" y="${y+31}" font-size="10" fill="#64748b">${track.kind==='state'?'调度状态':'函数'} · ${esc(track.thread_key)}</text><line x1="0" x2="1200" y1="${y+height}" y2="${y+height}" stroke="#e2e8f0"/>`);
      track.events.filter(e=>e.end_ms>lo&&e.start_ms<hi).forEach(e=>{const a=x(Math.max(lo,e.start_ms)),b=x(Math.min(hi,e.end_ms)),yy=y+(e.depth||0)*23;const color=track.kind==='slice'?'#7ca9ce':e.name==='Running'?'#62b79a':/^R/.test(e.name)?'#e8b35e':/^D/.test(e.name)?'#af94c9':'#b8c1cc';const idx=indexed.push({e,track})-1;
        pieces.push(`<g class="lt-event" data-event="${idx}"><rect x="${a}" y="${yy}" width="${Math.max(.5,b-a)}" height="20" rx="2" fill="${color}"/><title>${esc(e.name)}</title>${b-a>40?`<text pointer-events="none" x="${a+4}" y="${yy+14}" font-size="11">${esc(e.name.slice(0,Math.floor((b-a-8)/7)))}</text>`:''}</g>`);});y+=Math.max(48,height);
    });
    let axis='';for(let i=0;i<=8;i++){const t=lo+(hi-lo)*i/8;axis+=`<line x1="${x(t)}" x2="${x(t)}" y1="28" y2="${y}" stroke="#e2e8f0"/><text x="${x(t)}" y="18" text-anchor="middle" font-size="11">${fmt(t)}</text>`;}
    const focus=w.focus,a=focus?Math.max(lo,focus.start_ms):0,b=focus?Math.min(hi,focus.end_ms):0;
    dialog.querySelector('.lt-canvas').innerHTML=`<svg viewBox="0 0 ${width} ${y+8}" xmlns="http://www.w3.org/2000/svg">${axis}${focus&&b>a?`<rect x="${x(a)}" y="28" width="${x(b)-x(a)}" height="${y-28}" fill="#fee2e2" opacity=".55"/>`:''}${pieces.join('')}</svg>`;
    const details=dialog.querySelector('.lt-details');
    if(w.truncated||w.missing_tracks?.length||w.unsupported_event_count)details.textContent=`已提取 ${w.event_count} 个事件。${w.truncated?'达到事件上限，当前不是完整轨道。 ':''}${w.missing_tracks?.length?'缺失轨道：'+w.missing_tracks.join(', '):''}${w.unsupported_event_count?' 不支持/未配对事件：'+w.unsupported_event_count:''}`;
    const svg=dialog.querySelector('svg');svg.onclick=e=>{const g=e.target.closest('[data-event]');if(!g)return;const {e:v,track}=indexed[Number(g.dataset.event)];details.textContent=`${track.thread_name} · ${track.kind==='state'?'状态':'函数'}：${v.name}\n窗口内：${fmt(v.start_ms)} ～ ${fmt(v.end_ms)} ms；可见耗时：${fmt(v.end_ms-v.start_ms)} ms\n完整事件耗时：${v.open_end?'结束时间未知':fmt(v.duration_ms)+' ms'}${v.clipped?'（被查询窗口截断）':''}`;};
    let down=null;const time=e=>{const r=svg.getBoundingClientRect();return lo+(((e.clientX-r.left)/r.width*width-left)/plot)*(hi-lo);};
    svg.onpointerdown=e=>{if(!e.target.closest('[data-event]')&&time(e)>=lo){down=time(e);svg.setPointerCapture(e.pointerId);}};
    svg.onpointerup=e=>{if(down===null)return;const end=time(e),start=down;down=null;if(Math.abs(end-start)>(hi-lo)*.01)setRange(Math.min(start,end),Math.max(start,end));};
  }
})();
