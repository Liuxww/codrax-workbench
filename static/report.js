(() => {
  if (typeof emptyJankPlatform !== 'undefined' && emptyJankPlatform) return;
  // Restore shared ledgers before the first render, including baseline-only cards.
  for(const cards of [REPORT_DATA.frame?.items,REPORT_DATA.frame?.baseline_items,
                      Object.values(REPORT_DATA.frame?.candidate_details||{})]){
    for(const item of cards||[]){
      for(const side of ['target','baseline']){
        const info=item[side]?.frame_information;
        if(!info?.frame_attribution_ref)continue;
        const [list,index,owner]=info.frame_attribution_ref;
        info.frame_attribution=REPORT_DATA.frame[list][index][owner].frame_information.frame_attribution;
        delete info.frame_attribution_ref;
      }
    }
  }
  // Keep evidence projection/data generation intact. Flip this single switch
  // when the frame-level key-evidence UI is ready to be re-enabled.
const SHOW_FRAME_KEY_EVIDENCE = true;
const SHOW_OPTIMIZATION_SOLUTIONS = false;
  let frameUiReady=false;
  let operationSummaryReturn=null;
  let focusedReportFrame=null;
  const causeTitle=v=>globalThis.PerfSageFrameTraceEvidence.causeTitle(v);
  const displayNumber = v => v == null || v === '' ? '-' :
    Number.isFinite(Number(v)) ? String(Number(Number(v).toFixed(2))) : String(v);
  const esc = v => String(typeof v === 'number' ? displayNumber(v) : v ?? "")
    .replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;")
    .replaceAll('"',"&quot;").replaceAll("'","&#039;");
  const hostGeneration = (status,hasAnswer=false,inProgress=false) => {
    const active=['pending','queued','running','not_started','summarizing'].includes(status)||
      (inProgress===true&&!['succeeded','compared','failed','timed_out','cancelled'].includes(status));
    return {active,label:active?(hasAnswer?'部分结论已生成，其他结论生成中':'结论生成中'):
      ({succeeded:'分析完成',compared:'已完成对比',partial:'部分完成',inconclusive:'证据不足',not_investigated:'预分析',failed:'分析失败',timed_out:'分析失败（超时）',cancelled:'分析已取消'})[status]||'状态未确认'};
  };
  const codraxReportDocument = html => {
    const policy='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:">';
    const embeddedStyle='<style>:root{color-scheme:only light!important}'+
      '.codrax-report-deferred{content-visibility:auto;contain-intrinsic-size:auto 400px}</style>';
    html=html.replace(/<h1\b[^>]*>\s*问题\s*<\/h1>\s*<pre class="user-request">[\s\S]*?<\/pre>\s*/,'')
      .replace(/(<style\b[^>]*>)([\s\S]*?)(<\/style\s*>)/gi,(_,open,css,close)=>
        open+css.replace(/@media\s*\(\s*prefers-color-scheme\s*:\s*dark\s*\)/gi,'@media not all')+close);
    html=html.replace(/<(table|pre)\b[^>]*>[\s\S]*?<\/\1>/gi,block=>block.length>=16384
      ?'<div class="codrax-report-deferred">'+block+'</div>':block);
    const head=/^\s*(?:<!doctype\b[^>]*>\s*)?(?:<html\b[^>]*>\s*)?<head\b[^>]*>/i.exec(html);
    const doctype=/^\s*<!doctype\b[^>]*>/i.exec(html);
    const offset=head?.[0].length||doctype?.[0].length||0;
    return html.slice(0,offset)+policy+embeddedStyle+html.slice(offset);
  };
  const codraxReportMarkdown = text => text.replace(
    /^\s*# 问题[ \t]*\r?\n\s*```text codrax-user-request[^\r\n]*\r?\n[\s\S]*?^\s*```[ \t]*\r?\n\s*/m,'');
  const hasCodraxDocument = result => Boolean(result.answer_html||result.answer_html_ref);
  function deliverCodraxDocument(result, show, unavailable){
    if(result.answer_html){
      show(codraxReportDocument(result.answer_html));
      return;
    }
    Promise.resolve().then(()=>globalThis.PerfSageFrameTraceEvidence.savedEvidence(result.answer_html_ref))
      .then(html=>show(codraxReportDocument(html))).catch(error=>unavailable(error.message));
  }
  const uniq = values => [...new Set(values.filter(v => v !== null && v !== undefined && String(v).trim() !== ""))]
    .sort((a,b)=>String(a).localeCompare(String(b),"zh-CN"));
  const setOptions = (el, values, current, maxLabelLength=0, labelFor=null) => {
    if (!el) return;
    if (el.multiple && values.length === el.options.length &&
        values.every((value,index)=>String(value)===el.options[index].value)) return;
    el.innerHTML = (el.multiple?'':'<option value="">全部</option>') + values.map(v => {
      const text=labelFor?labelFor(v):v;
      const chars=Array.from(String(text));
      const label=maxLabelLength&&chars.length>maxLabelLength
        ? chars.slice(0,maxLabelLength-13).join('')+'…'+chars.slice(-12).join('') : text;
      return `<option value="${esc(v)}"${maxLabelLength?` title="${esc(text)}"`:''}>${esc(label)}</option>`;
    }).join("");
    setFrameSelection(el,el.multiple?current:current.filter(value=>values.includes(value)));
    if(maxLabelLength&&!el.multiple)el.title=el.value||'';
  };

  function selectedFrameValues(select){
    return select?.multiple ? Array.from(select.selectedOptions,option=>option.value)
      : select?.value ? [select.value] : [];
  }

  function setFrameSelection(select,values){
    if(!select.multiple){
      select.value=values[0]||'';
      return;
    }
    const selected=new Set(values);
    for(const option of select.options)option.selected=selected.has(option.value);
    syncFramePicker(select);
  }

  function renderFrameChoices(select){
    const picker=select.closest('.frame-filter-picker');
    const terms=picker.querySelector('input[type="search"]').value.toLowerCase().match(/\S+/g)||[];
    const choices=Array.from(select.options,(option,index)=>{
      const label=option.title||option.textContent;
      const text=label.toLowerCase();
      return terms.every(term=>text.includes(term))
        ? `<label><input type="checkbox" data-option-index="${index}" ${option.selected?'checked':''}><span>${esc(label)}</span></label>`
        : '';
    }).join('');
    picker.querySelector('.frame-filter-choices').innerHTML=choices||'<p role="status">没有匹配的选项</p>';
  }

  function syncFramePicker(select,redraw=true){
    const picker=select.closest('.frame-filter-picker');
    const summary=picker.querySelector('.frame-filter-selection');
    const selected=select.selectedOptions;
    const first=selected[0];
    summary.textContent=selected.length>1?`已选 ${selected.length} 项`:first?(first.title||first.textContent):'全部';
    summary.title=selected.length===1?summary.textContent:'';
    picker.querySelector('[data-clear-filter]').disabled=!selected.length;
    if(redraw&&picker.open)renderFrameChoices(select);
  }

  function bindFramePicker(select){
    const picker=select.closest('.frame-filter-picker');
    const search=picker.querySelector('input[type="search"]');
    const notify=()=>select.dispatchEvent(new Event('change',{bubbles:true}));
    search.addEventListener('input',()=>renderFrameChoices(select));
    picker.addEventListener('toggle',()=>{if(picker.open)renderFrameChoices(select);});
    picker.addEventListener('keydown',event=>{
      if(event.key==='Escape'&&picker.open){
        picker.open=false;
        picker.querySelector('summary').focus();
        event.preventDefault();
      }
    });
    picker.querySelector('.frame-filter-choices').addEventListener('change',event=>{
      select.options[event.target.dataset.optionIndex].selected=event.target.checked;
      syncFramePicker(select,false);
      notify();
    });
    picker.querySelector('[data-clear-filter]').addEventListener('click',()=>{
      setFrameSelection(select,[]);
      search.focus();
      notify();
    });
  }

  function focusReportFrame(key,fromOperationSummary=false,card=null,side='target',fromFinding=false){
    if(!key||!frs)return;
    switchFrameSide(side);
    // An evidence reference identifies one sample, independent of prior filters.
    if(frEvidence)frEvidence.checked=false;
    if(frCodrax)frCodrax.checked=false;
    if(fromFinding){
      // A previous preview (or a separate investigation window) is not the
      // saved baseline used by the operation's frame ledger.
      const options=baselineOptions(card,codraxBaseline(card,side));
      candidateSelections.set(card,Math.max(0,options.findIndex(option=>option.original)));
    }
    focusedReportFrame=card;
    frs.value=key;
    showPage('frame',fromOperationSummary);
  }

  // Page navigation
  const tabs = document.querySelectorAll("[data-page-target]");
  const pages = document.querySelectorAll(".report-page");
  function showPage(name,fromOperationSummary=false) {
    if(!fromOperationSummary&&operationSummaryReturn){
      operationSummaryReturn.discard();
      operationSummaryReturn=null;
    }
    const returnButton=document.getElementById('frameReturnToOperationSummary');
    if(returnButton)returnButton.hidden=!operationSummaryReturn;
    pages.forEach(p => p.classList.toggle("active", p.id === `page-${name}`));
    tabs.forEach(t => t.classList.toggle("active", t.dataset.pageTarget === name));
    // Online reports run in an opaque-origin sandbox where URL updates may
    // throw. Navigation and control initialization must still complete.
    try {
      if (history.replaceState) history.replaceState(null, "", `#${name}`);
    } catch (error) {
      if (error.name !== 'SecurityError') throw error;
    }
    if(name==='frame'&&frameUiReady)renderFrames();
  }
  function findReportFrame(keys,side,scope){
    const frame=REPORT_DATA.frame||{};
    const matches=card=>keys.includes(card.frame_key)&&
      frameComparisonKey(card)===frameComparisonKey(card,scope);
    return (side==='baseline'?frame.baseline_items:frame.items)?.find(matches);
  }
  function changedCodraxBaseline(record){
    const selected=record.codrax_frame_selection?.baseline;
    if(!selected)return null;
    const baselines=record.baseline_frames||[];
    const original=baselines[0];
    const same=baselines.length===1&&selected.source_id&&selected.source_id===original.source_id&&
      selected.thread_id===original.thread_id&&selected.vsync_id===original.vsync_id&&
      selected.end_ns===original.end_ns&&selected.start_ns>=original.start_ns;
    return same?null:selected;
  }
  function investigationPairLabel(record,hasBaseline){
    const target='目标 VSync '+(record.target_frame.vsync_id??'未记录');
    const selected=record.codrax_frame_selection?.baseline;
    const baselines=selected?[selected]:record.baseline_frames||[];
    const ids=baselines.map(frame=>frame.vsync_id??'未记录').join('、');
    if(!baselines.length)return hasBaseline?target+'（基线帧未记录）'+(record.context_basis==='operation_reference'?' · 参考窗口':''):target;
    if((record.codrax_frame_selection?.status??record.matching_review?.decision)==='reference_only')
      return target+' 对照基线 VSync '+ids;
    return target+' 对比基线 VSync '+ids;
  }
  tabs.forEach(t => t.addEventListener("click", () => showPage(t.dataset.pageTarget)));
  const sheetLink=location.hash.includes('sheet=')?new URLSearchParams(location.hash.slice(1)):null;
  const initial = sheetLink?'frame':location.hash.replace("#","") || (REPORT_DATA.frame?.evidence_preview_only?'frame':'overview');
  if (["overview","frame"].includes(initial)) showPage(initial);
  if(!['overview','frame'].includes(initial))showPage('overview');

  // Overview
  const ov = REPORT_DATA.overview || {};
  const versionSummaryFrame=document.querySelector('[data-fit-version-summary]');
  const executionByFrame=new Map();
  for(const row of ov.operation_comparison?.rows||[]){
    for(const check of row.execution_checks||[]){
      for(const key of check.refs)executionByFrame.set(key,check);
    }
  }
  if(executionByFrame.size){
    for(const item of REPORT_DATA.frame?.items||[]){
      const check=executionByFrame.get(item.frame_key);
      if(check)item.execution_check=check;
    }
  }
  if(versionSummaryFrame){
    window.addEventListener('message',event=>{
      if(event.source!==versionSummaryFrame.contentWindow||!event.data)return;
      const {type,height,offset}=event.data;
      if(!Number.isFinite(height)||height<=0)return;
      if(type!=='codrax-version-summary-height'&&type!=='codrax-scroll-version-evidence')return;
      versionSummaryFrame.style.height=Math.ceil(height)+'px';
      if(type==='codrax-scroll-version-evidence'&&Number.isFinite(offset)&&offset>=0&&offset<=height){
        const navBottom=document.querySelector('.top-nav')?.getBoundingClientRect().bottom||0;
        window.scrollBy(0,versionSummaryFrame.getBoundingClientRect().top+offset-navBottom-24);
      }
    });
    const measure=()=>versionSummaryFrame.contentWindow.postMessage({type:'codrax-measure-version-summary'},'*');
    versionSummaryFrame.addEventListener('load',measure);
    measure();
  }
  renderSingleRootCauseChart();
  renderApplicationDonutChart();

  function initCaseSequences(){
    const panel=document.getElementById('caseSequences');
    if(!panel)return;
    const cases=new Map();
    const records=ov.operation_execution_coverage.operation_index_coverage;
    for(const row of records){
      if(!cases.has(row.test_case_name))cases.set(row.test_case_name,[]);
      cases.get(row.test_case_name).push(row);
    }
    const compare=new Intl.Collator('zh-CN',{numeric:true}).compare;
    const identifier=row=>row.display_execution_id??row.capture_label??'';
    const picker=document.getElementById('sequenceCase');
    const filter=document.getElementById('sequenceFilter');
    const runs=document.getElementById('sequenceRuns');
    const prev=document.getElementById('sequencePrev');
    const next=document.getElementById('sequenceNext');
    const status=document.getElementById('sequencePage');
    document.getElementById('sequenceCount').textContent=`${cases.size} 个用例 · ${records.length} 条执行记录`;
    picker.innerHTML=[...cases.keys()].sort(compare).map(name=>`<option value="${esc(name)}">${esc(name)}</option>`).join('');
    let targets,baselines,page;
    function refresh(){
      const query=filter.value.trim().toLowerCase();
      const rows=cases.get(picker.value).filter(row=>identifier(row).toLowerCase().includes(query));
      rows.sort((a,b)=>compare(identifier(a),identifier(b))
        ||identifier(a).localeCompare(identifier(b)));
      targets=rows.filter(row=>row.side!=='baseline');
      baselines=rows.filter(row=>row.side==='baseline');
      page=0;
      render();
    }
    function render(){
      const total=Math.max(targets.length,baselines.length);
      prev.disabled=page===0;
      next.disabled=page+1>=total;
      status.textContent=`${total?page+1:0} / ${total}`;
      runs.innerHTML=[targets[page],baselines[page]].filter(Boolean).map(row=>{
        const steps=[],unknown=[];
        for(const [index,name] of row.operation_sequence){
          if(index==null)unknown.push(esc(name));
          else steps.push(`<li><b>${esc(index)}</b>${esc(name)}</li>`);
        }
        const side=REPORT_DATA.report_layout.has_baseline?(row.side==='baseline'?'基线':'目标'):'';
        const label=[side,row.selection_id?`组 ${row.selection_id}`:''].filter(Boolean).join(' · ');
        const gaps=row.index_status==='partial'?row.missing_ranges.map(([a,b])=>a===b?a:a+'–'+b).join('、'):'';
        return `<div class="sequence-run">
          <div><strong>${row.capture_label?'原始采集':'执行 ID'} ${esc(identifier(row)||'未提供')}</strong><small>${esc(label)}</small></div>
          <div>${steps.length?`<ol>${steps.join('')}</ol>`:''}
            ${!row.operation_sequence.length?'<span>缺少操作列表</span>':''}
            ${unknown.length?`<small>序号未知 · ${unknown.join('、')}</small>`:''}
            ${gaps?`<small>目录缺少序号 ${esc(gaps)}</small>`:''}</div>
        </div>`;
      }).join('')||'<p>没有匹配的执行 ID</p>';
    }
    prev.addEventListener('click',()=>{page--;render();});
    next.addEventListener('click',()=>{page++;render();});
    picker.addEventListener('change',()=>{filter.value='';refresh();});
    filter.addEventListener('input',refresh);
    refresh();
  }
  initCaseSequences();

  function executionCoverageLabel(item){
    const parts=['未绑定操作'];
    if(item.selection_id)parts.push('组 '+item.selection_id);
    if(item.frame_count!=null)parts.push(item.frame_count+' 帧');
    if(item.index_status==='missing_catalog')parts.push('缺少操作列表');
    if(item.index_status==='unknown')parts.push('操作序号信息不足');
    if(item.missing_ranges?.length){
      const ranges=item.missing_ranges.map(([a,b])=>a===b?String(a):a+'–'+b).join('、');
      parts.push(`目录覆盖 ${item.index_count??item.operation_indices.length}/${item.reference_count}，缺失操作序号 ${ranges}`);
    }
    const reason=({frame_outside_operation_intervals:'帧起点在操作窗口外',clock_anchor_unavailable:'缺少时钟锚点',
      operation_source_mismatch:'操作来源不匹配',ambiguous_operation:'操作窗口有歧义',
      multiple_operation_scopes:'涉及多个操作',frame_scope_unavailable:'帧范围不可用',
      operation_catalog_empty:'操作目录为空'})[item.reason];
    if(reason&&!(item.reason==='operation_catalog_empty'&&item.index_status==='missing_catalog'))parts.push(reason);
    return parts.join(' · ');
  }
  function operationCell(row,hasBaseline,link){
    if(row.unbound_executions?.length)return '未绑定操作';
    const name=link('operation',esc(row.atom_scene_operation));
    const startup=row.startup_state_comparison;
    if(!startup&&!row.atom_scene_operation?.includes('启动'))return name;
    const sides=hasBaseline?['target','baseline']:['target'];
    const marks=sides.map(side=>{
      const counts=startup?.counts?.[side];
      const states=[['cold','冷启动'],['warm','温启动'],['prelaunch','温启动（预启动）'],
        ['hot','热启动'],['warm_or_hot','温热无法区分'],['unknown','无法判定']]
        .filter(([key])=>counts?.[key]>0);
      const label=states.map(([key,text])=>states.length===1?text:`${text} ${esc(counts[key])} 次`).join('、')||'无记录';
      const kind=states.length===1?states[0][0]:'';
      return `<span class="startup-mark ${kind}">${side==='target'?'目标':'基线'} · ${label}</span>`;
    });
    if(hasBaseline&&startup?.status==='different')marks.push('<span class="startup-difference">启动条件不同</span>');
    return name+`<div class="operation-startup" title="按主线程生命周期点位推断。预启动依据鸿蒙 OnStart 内创建窗口的特征。多种状态分别列出记录数。">${marks.join('')}</div>`;
  }
  function initApplicationComparison(operations,hasBaseline,filter,openOperation,operationDialog,showStatistics){
    const body=document.getElementById('applicationComparisonRows');
    if(!body)return;
    const apps=ov.application_comparison.rows;
    const byId=new Map(operations.map(row=>[row.operation_id,row]));
    const pager=document.getElementById('applicationComparisonPager');
    const dialog=document.getElementById('applicationAnalysisDialog');
    const content=document.getElementById('applicationAnalysisBody');
    const total=ov.version_comparison.target_frame_count;
    const size=5,pages=Math.ceil(apps.length/size);
    let page=1,active,restore=false;
    const delta=n=>n==null?'—':n>0?'+'+n:String(n);
    const change=n=>`<span class="${n>0?'diff-positive':'diff-neutral'}"${n<0?' style="color:var(--success-text,#15803d)"':''}>${esc(delta(n))}</span>`;
    const label=a=>esc(a.app_name||'应用未识别')+(a.inferred?'（含推断）':'');
    const operation=link=>byId.get(link.operation_id);
    const cases=links=>new Set(links.map(link=>operation(link).test_scene_name)).size;
    function renderApps(){
      body.innerHTML=apps.slice((page-1)*size,page*size).map((a,i)=>{
        const index=(page-1)*size+i,links=a.operations;
        const up=links.filter(l=>l.frame_count_delta>0).length,down=links.filter(l=>l.frame_count_delta<0).length;
        const name=links.length?`<button type="button" class="app-analysis-link" data-app-filter="${index}" title="筛选下方操作">${label(a)}</button>`:label(a);
        const comparison=hasBaseline?`<td>${esc(a.baseline_count)}</td><td>${change(a.frame_count_delta)}</td><td>${a.frame_count_delta==null?'—':up+' / '+down}</td>`:
          `<td>${total?(100*a.target_count/total).toFixed(1)+'%':'—'}</td>`;
        return `<tr><td>${name}</td><td>${cases(links)}</td><td>${links.length}</td><td>${esc(a.target_count)}</td>${comparison}<td><button type="button" class="pager-btn" data-app-analysis="${index}">查看分析</button></td></tr>`;
      }).join('');
      pager.innerHTML=`<span class="muted">共 ${apps.length} 项 · 每页 ${size} 项</span><button type="button" class="pager-btn" data-app-page="-1" ${page===1?'disabled':''}>上一页</button><span class="pager-status">${page} / ${pages}</span><button type="button" class="pager-btn" data-app-page="1" ${page===pages?'disabled':''}>下一页</button>`;
    }
    function show(a){
      active=a;
      document.getElementById('applicationAnalysisTitle').textContent=(a.app_name||'应用未识别')+(hasBaseline?' · 应用差异分析':' · 应用丢帧分析');
      const links=a.operations,summary=a.application_summary,roots=a.roots||[];
      const opLink=i=>{
        const link=links[i],row=operation(link);
        const name=esc(row.atom_scene_operation.startsWith(row.test_scene_name)?row.atom_scene_operation:
          row.test_scene_name+' · '+row.atom_scene_operation);
        return row.operation_statistics||row.operation_evidence||row.agent_analysis?.status==='succeeded'||row.drawing_observations?.length
          ?`<button type="button" class="app-analysis-link" data-app-operation="${i}">${name}</button>`:name;
      };
      const ms=n=>n==null?'—':(n/1e6).toFixed(2);
      const table=(head,rows)=>`<div class="table-wrap"><table class="data-table"><thead><tr>${head.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
      const ranked=links.map((link,i)=>({...link,i})).sort((x,y)=>hasBaseline&&a.frame_count_delta!=null?
        y.frame_count_delta-x.frame_count_delta:y.target_count-x.target_count);
      const totals=hasBaseline
        ?`<strong>目标 ${a.target_count} 帧</strong> · <strong>基线 ${a.baseline_count} 帧</strong> · <strong>差值 ${change(a.frame_count_delta)}</strong>`
        :`<strong>本版丢帧 ${a.target_count} 帧</strong>`;
      const citations=sources=>[...new Set(sources.map(s=>s.operation))].map(opLink).join('、');
      const items=[];
      const addItem=(heading,text,support='',meta='')=>items.push(
        `<li><div class="op-core-heading"><h3><strong>${items.length+1}</strong><span>${heading}</span></h3>`+
        (meta?'<span>'+esc(meta)+'</span>':'')+'</div>'+
        `<div class="op-reading">${esc(text)}</div>${support}</li>`);
      let overview='';
      if(summary?.issues?.length){
        for(const issue of summary.issues){
          const counter=issue.counter_sources?.length;
          const support=`<details class="op-support"><summary>查看相关操作${counter?'与反例':''}</summary>`+
            `<div class="op-reading">相关操作 · ${citations(issue.sources)}`+
            (counter?'<p>反例与限制 · '+citations(issue.counter_sources)+'</p>':'')+'</div></details>';
          addItem(esc(issue.title),issue.text,support);
        }
      }else{
        const lead=ranked[0];
        const key=hasBaseline&&a.frame_count_delta!=null?'frame_count_delta':'target_count';
        const top=lead&&lead[key]>0?`${key==='target_count'?'丢帧':'净增'} ${lead[key]} 帧，居首`:'';
        let leadListed=false;
        for(const link of ranked.filter(l=>l.summarized).slice(0,3)){
          const revision=operation(link).operation_evidence.operation_summary;
          const text=revision.overview?.text||revision.reading_summary;
          if(!text)continue;
          if(link===lead)leadListed=true;
          addItem(opLink(link.i),text,'',link===lead?top:'');
        }
        if(top&&!leadListed)overview=`${opLink(lead.i)} ${top}。`;
        if(!items.length&&roots[0]?.target_frames)overview+=`预分析中，${esc(roots[0].title)} 涉及目标侧 ${roots[0].target_frames} 帧。`;
      }
      const warnings=[!a.coverage_complete?'部分丢帧未关联到操作。':'',a.inferred?'包含推断的应用归属。':'',
        !ov.application_comparison.count_comparison_available?'仅统计已分析范围。':'',
        links.some(l=>!l.whole_operation)?'跨应用操作仅统计本应用帧，链接打开完整操作。':'',
        summary?.reason?'应用总结未生成，以下展示已保存统计。':''].join('');
      const details=ranked.map(l=>{
        const c=l.coverage;
        const comparison=hasBaseline?`<td>${l.baseline_count}</td><td>${a.frame_count_delta==null?'—':change(l.frame_count_delta)}</td><td>${c?.common_executions??'—'}</td><td>${change(c?.comparable_delta)}</td><td>${c?.excluded_frames??'—'}</td>`:'';
        const status=!l.whole_operation?'部分归属':l.investigated?'已调查':l.summarized?'已总结':'统计';
        return `<tr><td>${opLink(l.i)}</td><td>${l.target_count}</td>${comparison}<td>${status}</td></tr>`;
      });
      const rootRows=roots.map(r=>`<tr><td>${esc(r.title)}</td><td>${r.operations.length}</td><td>${r.target_frames}</td><td>${ms(r.target_ns)}</td>${
        hasBaseline?`<td>${r.baseline_frames??'—'}</td><td>${ms(r.baseline_ns)}</td>`:''}</tr>`);
      content.innerHTML=`<section class="op-summary op-core"><div class="op-core-heading"><h2>应用总结</h2><div class="operation-statistics-totals">${totals}</div></div>
        ${warnings?'<p class="muted">'+warnings+'</p>':''}
        ${overview?'<p data-operation-overview>'+overview+'</p>':''}
        ${items.length?'<ol>'+items.join('')+'</ol>':overview?'':'<p>暂无可归纳的操作结论。</p>'}</section>
        <h2>辅助统计与快速分析</h2>
        <iframe id="applicationStatistics" title="应用辅助统计与快速分析" sandbox="allow-scripts"></iframe>`;
      const coverage=`<p class="muted">涉及 ${cases(links)} 个用例、${links.length} 项操作，${links.filter(l=>l.summarized).length} 项有可引用的总结，${links.filter(l=>l.investigated).length} 项有逐帧调查结果。</p>
        ${details.length?table(['用例 · 操作','目标丢帧',...(hasBaseline?['基线丢帧','原始差值','共同执行','同次差值','排除帧数']:[]),'分析'],details):''}`;
      const retained=roots.length?'<p class="muted">仅统计已保存的操作根因，同一帧可能涉及多项，累计影响可重叠。</p>'+
          table(['根因','涉及操作','目标帧数','目标影响 (ms)',...(hasBaseline?['基线帧数','基线影响 (ms)']:[])],rootRows):'';
      showStatistics(a,ranked,operation,coverage,retained,openLink);
      dialog.showModal();
      content.scrollTop=0;
    }
    pager.addEventListener('click',event=>{
      const button=event.target.closest('[data-app-page]');
      if(button){page+=Number(button.dataset.appPage);renderApps();}
    });
    body.addEventListener('click',event=>{
      const target=event.target.closest('button');
      if(target?.dataset.appAnalysis!=null)show(apps[target.dataset.appAnalysis]);
      if(target?.dataset.appFilter!=null)filter(apps[target.dataset.appFilter]);
    });
    function openLink(index){
      dialog.close();
      restore=true;
      openOperation(operation(active.operations[index]));
    }
    content.addEventListener('click',event=>{
      const button=event.target.closest('[data-app-operation]');
      if(button)openLink(button.dataset.appOperation);
    });
    operationDialog.addEventListener('close',()=>{
      if(restore&&!operationSummaryReturn&&!operationDialog.open){restore=false;dialog.showModal();}
    });
    document.getElementById('applicationAnalysisClose').onclick=()=>dialog.close();
    dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
    renderApps();
  }
  function initOperationComparison(){
    const body=document.getElementById('operationComparisonRows');
    const pager=document.getElementById('operationComparisonPager');
    if(!body||!pager)return;
    // A case with only system events may have no jank row or frame card.
    const replayCases=new Map();
    for(const raw of REPORT_DATA.frame?.user_operation_replays||[]){
      if(raw.test_scene_name&&!replayCases.has(raw.test_scene_name))replayCases.set(raw.test_scene_name,raw);
    }
    const header=body.closest('section')?.querySelector('.panel-header');
    if(header&&replayCases.size){
      const controls=document.createElement('div');
      const picker=document.createElement('select');
      picker.setAttribute('aria-label','回放用例');
      for(const name of replayCases.keys())picker.add(new Option(name,name));
      if(replayCases.size>1)controls.append(picker);
      const button=document.createElement('button');
      button.type='button';
      button.className='pager-btn replay-open';
      button.textContent='▷ 用户操作回放';
      button.onclick=()=>globalThis.PerfSageReplay.open(REPORT_DATA,replayCases.get(picker.value),'case');
      controls.append(button);
      header.append(controls);
    }
    const comparison=ov.operation_comparison||{};
    const hasBaseline=Boolean(REPORT_DATA.report_layout?.has_baseline);
    const legacyAgent=row=>!hasBaseline&&row?.operation_evidence?.schema==='single-version-summary/1'
      &&row.operation_evidence.summary_html ? null : row?.agent_analysis;
    const operations=comparison.rows||[];
    const allRows=operations.filter(row=>!hasBaseline||comparison.count_comparison_available===false||
      row.target_count!==0||row.baseline_count!==0||row.frame_count_delta==null);
    let rows=allRows;
    body.addEventListener('click',event=>{
      const trigger=event.target.closest('[data-replay-row]');
      if(trigger)globalThis.PerfSageReplay.open(REPORT_DATA,rows[Number(trigger.dataset.replayRow)],trigger.dataset.replayScope);
    });
    rows.sort((a,b)=>hasBaseline
      ? (b.frame_count_delta??-Infinity)-(a.frame_count_delta??-Infinity)||a.baseline_count-b.baseline_count
      : b.target_count-a.target_count);
    const supplementalRows=rows.filter(row=>row.supplemental_analysis);
    const pageSize=5;
    let page=1,allPage=1,applicationFilter=null;
    const dialog=document.getElementById('operationAnalysisDialog');
    const answer=document.getElementById('operationAnalysisAnswer');
    const title=document.getElementById('operationAnalysisTitle');
    const close=document.getElementById('operationAnalysisClose');
    const returnButton=document.getElementById('frameReturnToOperationSummary');
    const independentOperationSections=['测试任务执行与对照覆盖','执行对照明细','预分析根因统计','差异统计'];
    const operationTotals=/<div class="operation-statistics-totals">[^]*?<\/div>/;
    const countsSlot=/<!-- operation-summary-totals:start -->[\s\S]*?<!-- operation-summary-totals:end -->/;
    const operationSectionTitle=node=>node.querySelector(':scope > summary, :scope > h2, :scope > h3')?.textContent.trim()
      ||(/^(H2|H3|H4)$/.test(node.tagName)?node.textContent.trim():'');
    function applicationStatistics(app,rows,operation,coverage,retained){
      const coverageTitle=hasBaseline?'测试任务执行与对照覆盖':'测试任务执行覆盖';
      const groups=new Map();
      const cards={target:new Map(),baseline:new Map()};
      const byScope=new Map();
      const extra=['对照帧时长差异','绘帧时序与异常时段','操作绘制分布与阶段','操作时长核对','应用与操作事件核对'];
      const names=new Set([coverageTitle,'执行对照明细','预分析根因统计',...extra]);
      for(const link of rows){
        const row=operation(link);
        if(link.whole_operation)byScope.set(scopedFrameKey('',row),{link,target:[],baseline:[]});
      }
      for(const [side,items] of [['target',targetItems],['baseline',frame.baseline_items||[]]]){
        for(const card of items){
          const scope=byScope.get(scopedFrameKey('',card));
          if(!scope)continue;
          cards[side].set(card.frame_key,card);
          scope[side].push(card);
        }
      }
      const samples={regression:new Set(),target:new Set(),baseline:new Set()};
      for(const scope of byScope.values()){
        const {link}=scope,row=operation(link);
        const stats=row.operation_statistics;
        const source=stats?.html||row.agent_analysis?.html||'';
        const report=new DOMParser().parseFromString(withOperationEvidence(source,
          {details_html:row.operation_evidence?.details_html},false),'text/html');
        const heading=esc(row.atom_scene_operation.startsWith(row.test_scene_name)?row.atom_scene_operation:
          row.test_scene_name+' · '+row.atom_scene_operation);
        const ledger=report.querySelectorAll('table[data-frame-ledger]');
        for(const table of ledger){
          const kind=table.dataset.frameLedger;
          const side=kind==='baseline'?'baseline':'target';
          for(const id of table.dataset.observations.split(' ')){
            const card=cards[side].get(id);
            if(card&&frameComparisonKey(card)===frameComparisonKey(card,row))samples[kind].add(id);
          }
        }
        if(!ledger.length){
          for(const side of ['target','baseline']){
            for(const card of scope[side]){
              const id=card.frame_key;
              samples[side].add(id);
              if(side==='target'&&hasBaseline&&framePairAttribution(card))samples.regression.add(id);
            }
          }
        }
        const addGroup=(name,body)=>{
          if(!groups.has(name))groups.set(name,[]);
          groups.get(name).push('<details data-operation-index="'+link.i+'"><summary>'+heading+'</summary>'+body+'</details>');
        };
        const blocks=Array.from(report.querySelectorAll('details')).filter(block=>!block.parentElement.closest('details'));
        for(const block of blocks){
          const name=operationSectionTitle(block);
          if(!names.has(name)||name==='预分析根因统计'&&ledger.length)continue;
          block.querySelector(':scope > summary').remove();
          addGroup(name,block.innerHTML);
        }
      }
      const section=(title,content)=>content?'<details class="app-section"><summary>'+title+'</summary>'+content+'</details>':'';
      const group=key=>(groups.get(key)||[]).join('');
      const ledger=(kind,title)=>{
        const regression=kind==='regression',side=kind==='baseline'?'baseline':'target';
        const ids=[...samples[kind]];
        const headers=regression?['劣化帧数','目标帧均 (ms)','基线帧均 (ms)','帧均增加 (ms)','累计增加 (ms)']:
          ['影响帧数','涉及占比','累计影响 (ms)','帧均影响 (ms)'];
        const head='<h4>'+title+' · '+ids.length+' 帧</h4>';
        if(!ids.length)return head+'<p>'+(app[side+'_count']===0?(side==='target'?'目标':'基线')+'无丢帧。':
          regression?'缺少可用的差异量测。':'缺少可用的单帧根因记录。')+'</p>';
        return head+'<div class="table-wrap"><table data-frame-ledger="'+kind+'"><thead><tr><th>一级分类</th><th>二级分类</th>'+
          headers.map(h=>'<th>'+h+'</th>').join('')+'</tr></thead>'+
          frameRootStatistics(ids,cards[side],regression,side)+'</table></div>';
      };
      const omitted=['target',...(hasBaseline?['baseline']:[])].filter(side=>app[side+'_count']>samples[side].size);
      const note=omitted.length?'<p>仅统计归属明确且有帧卡的操作。未计入'+omitted.map(side=>
        (side==='target'?'目标 ':'基线 ')+(app[side+'_count']-samples[side].size)+' 帧').join('、')+'。</p>':'';
      const roots=note+(hasBaseline?ledger('regression','目标比基线劣化统计'):'')+ledger('target','目标丢帧单帧根因统计')+
        (hasBaseline?ledger('baseline','基线丢帧单帧根因统计'):'');
      const tables=section(coverageTitle,coverage+group(coverageTitle))+
        section('执行对照明细',group('执行对照明细'))+
        section('预分析根因统计',roots+section('操作根因汇总',retained+group('预分析根因统计')))+
        extra.map(name=>section(name,group(name))).join('');
      return {tables,cards};
    }
    function standaloneOperationStatistics(report){
      const details=Array.from(report.body.querySelectorAll('details'));
      const sections=independentOperationSections.flatMap(label=>
        details.filter(node=>operationSectionTitle(node)===label));
      const differences=sections.find(node=>operationSectionTitle(node)==='差异统计');
      if(differences?.hasAttribute('data-difference-categories'))return sections;
      const tableWrap=differences?.querySelector('.root-cause-table-wrap');
      if(details.some(node=>operationSectionTitle(node)==='丢帧对账')){
        for(const row of tableWrap?.querySelectorAll('tbody > tr')||[]){
          if(row.cells[0].textContent.trim()==='唯一对应帧的判定变化'&&
             row.querySelector('[data-conclusion-kind="threshold-crossing"]')&&
             !row.querySelector('td p,[data-codrax-frame],[data-codrax-observation]'))row.remove();
        }
      }
      const differenceRows=Array.from(tableWrap?.querySelectorAll('tbody > tr')||[]);
      const visibleRows=6;
      if(differenceRows.length>visibleRows){
        const remaining=report.createElement('details');
        const title=report.createElement('summary');
        title.textContent='其余 '+(differenceRows.length-visibleRows)+' 项差异';
        const remainingWrap=tableWrap.cloneNode(true);
        Array.from(remainingWrap.querySelectorAll('tbody > tr')).slice(0,visibleRows).forEach(row=>row.remove());
        differenceRows.slice(visibleRows).forEach(row=>row.remove());
        remaining.append(title,remainingWrap);
        differences.append(remaining);
      }
      return sections;
    }
    function operationWithInvestigation(html,evidence,frames,single,originalReports,operation,stagedComparison=false,depthRows=[]){
      const revision=evidence.operation_summary;
      const summary=evidence.summary_html||'';
      const parts=summary.split(/<!-- (?:codrax|single-version)-investigation-summary -->/,2);
      const investigation=revision?'':evidence.investigation_html||parts[1]||'';
      const intervals=new Map();
      for(const result of frames){
        if(!result.target_frame)continue;
        const identity=result.investigation_id||result.comparison_id;
        if(!intervals.has(identity))intervals.set(identity,[]);
        intervals.get(identity).push(result);
      }
      const links=Array.from(intervals.values(),members=>{
        const result=members.find(hasCodraxDocument)||members.find(member=>member.answer_markdown)||members[0];
        const hasAnswer=hasCodraxDocument(result)||Boolean(result.answer_markdown);
        const structured=result.investigation_json;
        const status=result.status==='succeeded'&&!hasAnswer&&!structured?.roots?.length&&!structured?.comparisons?.length
          ?'inconclusive':result.status;
        const generation=hostGeneration(status,hasAnswer,result.in_progress);
        const pairs=members.map(member=>{
          const target=member.target_frame;
          const label=esc(investigationPairLabel(member,!single));
          const key=findReportFrame(target.report_frame_keys||[target.observation_id],'target',operation)?.frame_key;
          const link=key?`<button type="button" data-codrax-investigation-frame="${esc(key)}">查看${label}</button>`
            :`${label}（报告未保存目标帧卡）`;
          return {label,link};
        });
        const title=pairs.map(pair=>pair.label).join(' / ');
        const statusLabel=result.method==='native_group_check'?'工作台逐帧核验':esc(generation.label);
        const original=hasCodraxDocument(result)
          ?`<p data-codrax-report-index="${originalReports.push(result)-1}" role="status">正在加载原始报告…</p>`
          :result.answer_markdown?`<pre style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(codraxReportMarkdown(result.answer_markdown))}</pre>`:'';
        const frameLinks=pairs.map(pair=>`<li>${pair.link}</li>`);
        return `<li><details><summary>${single?title+' · '+statusLabel:title}</summary>${single?'':`<p>${statusLabel}</p>`}<p>本区间关联帧</p><ul>${frameLinks.join('')}</ul>${original}</details></li>`;
      });
      const lockItems=renderOperationLockItems(evidence.codrax_lock_groups||[]);
      const deep=investigation||links.length||lockItems
        ? '<section><h2>'+(revision?'Codrax Agent':'codrax agent')+' 深入调查</h2>'+investigation+
          (lockItems?'<ol>'+lockItems+'</ol>':'')+
          (links.length?'<ul>'+links.join('')+'</ul>':'')+'</section>'
        : '';
      if(!single){
        let details=evidence.details_html;
        if(details&&(revision||stagedComparison)){
          details=details.replace(/<details><summary>应用与操作事件核对<\/summary>[\s\S]*?<\/details>/g,'');
        }
        if(revision&&details){
          details=details.replace(/<details><summary>操作时长核对<\/summary>[\s\S]*?<\/details>/g,'')
            .replace(/(<summary><h3(?: style="display:inline")?>执行对照明细<\/h3><\/summary>[\s\S]*?<\/table>)/,table=>
              table.replace(/时长按原始操作区间起止计算(?:，包含分段录制间隙)?。/g,
                text=>text.includes('录制间隙')?'含录制间隙。':'')
                .replace(/(?:两侧操作区间已核实为同一阶段|同阶段仅在表列区间内核实|两侧操作的同阶段范围待核实)。/g,''));
        }
        html=withOperationEvidence(html,{...evidence,details_html:details,summary_html:parts[0]},!revision&&!stagedComparison);
        if(revision){
          html=html.replace(/<details><summary><h3 style="display:inline">对照帧时长差异<\/h3><\/summary>[\s\S]*?<\/details>/,'');
          html=html.replace(/<p><strong>启动条件(?:一致|不同|待确认) · [^<]*<\/strong><\/p>/,'');
        }
      }
      if(html.includes('data-frame-ledger=')){
        const cards=new Map(targetItems.map(card=>[card.frame_key,card]));
        const baseline=new Map((frame.baseline_items||[]).map(card=>[card.frame_key,card]));
        html=html.replace(/(data-frame-ledger="(target|regression|baseline)" data-observations="([^"]+)"[^>]*>[\s\S]*?<\/thead>)/g,
          (head,_,kind,ids)=>head+frameRootStatistics(ids.split(' '),kind==='baseline'?baseline:cards,
            kind==='regression',kind==='baseline'?'baseline':'target'));
      }
    const title='<h2>辅助统计与快速分析</h2>';
      let totals=hasBaseline&&(revision||stagedComparison)?html.match(operationTotals)?.[0]:'';
      if(totals)html=html.replace(totals,'');
      if(single&&revision&&operation.target_count!=null)
        totals='<div class="operation-statistics-totals"><strong>本版丢帧 '+esc(operation.target_count)+' 帧</strong></div>';
      const resources=evidence.resource_review;
      const background=resources?'<details class="operation-resource-summary"><summary>查看资源量测与缺口</summary>'+
        (revision?.resource_conclusion?'':'<p>'+esc(resources.text)+'</p>')+'<ul>'+
        resources.details.map(line=>'<li>'+esc(line)+'</li>').join('')+'</ul></details>':'';
      const summaryHtml=revision||stagedComparison
        ?renderOperationSummary(revision,parts[0],totals||'',background)
        :'';
      const depth=depthRows.length?'<details class="operation-frame-depth"><summary>工作台逐帧耗时核对</summary>'+
        depthRows.map(row=>'<p><strong>'+esc((row.scope==='paired_frame'?'帧对 · 目标 ':'单帧 ')+(row.vsync??'未记录帧号'))+
          '</strong>　'+esc(row.text)+'</p>').join('')+'</details>':'';
      const content=stats=>(evidence.focus_html||'')+summaryHtml+depth+'<section>'+title+stats.replace(title,'')+
        (single&&!revision?parts[0]+background:'')+'</section>'+deep;
      const body=/(<body\b[^>]*>)([\s\S]*?)(<\/body\s*>)/i;
      return body.test(html)?html.replace(body,(_,start,stats,end)=>start+content(stats)+end):content(html);
    }
    function renderOperationLockItems(groups){
      if(!groups.length)return '';
      const ms=ns=>(ns/1e6).toFixed(3)+' ms';
      const increases=values=>values.every((value,index)=>index===0||value>values[index-1]);
      const flat=values=>values.every(value=>value===values[0]);
      const waitSentence=(delta,scope)=>delta===0?scope+'两侧的锁等待时长相同。'
        :scope+(delta>0?'基线比目标少等 ':'目标比基线少等 ')+ms(Math.abs(delta))+'。';
      const presentations=groups.map(group=>{
        const representative=group.samples.find(sample=>sample.comparison_id===group.representative);
        const trend=representative.work.find(entry=>{
          const base=entry.baseline.map(item=>item.frequency_khz), target=entry.target.map(item=>item.frequency_khz);
          return [...base,...target].every(value=>value!==null)&&increases(base)&&flat(target)
            &&increases(entry.baseline.map(item=>-item.elapsed_ns))&&flat(entry.target.map(item=>item.elapsed_ns));
        });
        const workDifference=trend?'目标持锁线程执行 '+trend.name+' 时，运行频率和单次耗时均持平。'
          +'基线持锁线程处理同类工作时逐次升频，单次耗时也逐次缩短。':'';
        return {group,representative,workDifference};
      });
      // Combine waiting points that share a lock mechanism and holder site.
      const issues=new Map();
      for(const row of presentations){
        const key=JSON.stringify([row.group.kind,row.group.holder_site]);
        if(!issues.has(key))issues.set(key,[]);
        issues.get(key).push(row);
      }
      return Array.from(issues.values(),rows=>{
        const first=rows[0];
        const allSamples=rows.flatMap(({group})=>group.samples);
        const targetFrames=new Set(allSamples.map(({target})=>
          JSON.stringify([target.source_id,target.thread_id,target.start_ns,target.end_ns])));
        const sharedWork=rows.every(row=>row.workDifference===first.workDifference)?first.workDifference:'';
        const sharedWait=rows.every(row=>row.representative.delta_ns===first.representative.delta_ns);
        const kind=first.group.kind==='monitor_contention'?'Monitor 锁竞争':'锁竞争（'+first.group.kind+'）';
        const waiting=sharedWait?waitSentence(first.representative.delta_ns,rows.length>1?'各等待点的代表帧中，':'代表帧中，'):'';
        const conclusion=first.group.holder_site+' 处的'+kind+'影响 '+targetFrames.size+' 个目标帧。'
          +sharedWork+waiting;
        return '<li><p data-operation-lock-conclusion>'+esc(conclusion)+'</p></li>';
      }).join('');
    }

    function comparisonFallback(html){
      if(!hasBaseline||!html.includes('class="summary-problems"')&&!html.includes('<h3>主要问题</h3>'))return html;
      let coverage='';
      const content=html.replace('<h3>主要问题</h3>','<h3 data-operation-findings>预分析发现</h3>')
        .replace(/<li data-conclusion-kind="unresolved"><strong>原因待确认<\/strong>。([^<]*)<\/li>/g,(_,note)=>{
          coverage+='<p>'+note+'</p>';
          return '';
        });
      return '<div data-operation-fallback>'+content+(coverage?'<details><summary>Trace 证据覆盖</summary>'+coverage+'</details>':'')+'</div>';
    }
    function operationIssueChart(revision,item,category,display){
      const bindings=revision.finding_ir?.bindings;
      if(!bindings||revision.finding_ir.input_id!==revision.input_id)return '';
      const facts=(item.refs||[]).map(ref=>{
        const binding=bindings[ref];
        return binding?.fact||revision.supplemental_evidence?.[binding?.supplemental_ref];
      }).filter(Boolean);
      const ms=v=>v.toFixed(3)+' ms';
      const framePair=(t,b)=>revision.operation_story?'目标帧 '+t+' / 基线帧 '+b:'目标 '+t+' / 基线 '+b;
      const panels=[];
      const comparisons=[];
      const peer=f=>f.observation_id&&facts.find(b=>b.side==='baseline'&&b.observation_id===f.observation_id+'/baseline');
      const additions=facts.filter(f=>f.scope==='operation_issue_scan'&&f.category===category&&
        f.baseline_complete&&f.verdict==='new');
      if(category==='锁阻塞'&&additions.length){
        const rows=additions.flatMap(f=>f.examples.map(x=>{
          const peer=facts.find(b=>b.side==='target'&&b.observation_id===x.observation_id&&
            b.detail?.lock_group?.[0]===f.metric&&b.detail.lock_group[1]===f.point&&
            b.detail.thread_id===x.tid&&ms(b.detail.wait_ns/1e6)===x.duration)?.detail;
          const states=peer?.peer_scheduler;
          const ready=states?.covered_ns===peer?.wait_ns&&states?.runnable_ns!=null?ms(states.runnable_ns/1e6):'未核实';
          const source=x.source==='wakeup_edge'?'（唤醒）':x.source==='contention_payload'?'（锁记录）':'';
          return '<tr><td>'+esc(x.vsync)+'</td><td>'+esc(x.duration)+'</td><td>'+
            esc((x.peer||'未确认')+source)+'</td><td>'+ready+'</td></tr>';
        }));
        return '<div class="op-measures"><table><caption>同操作基线观测区间未见同类锁等待</caption>'+
          '<thead><tr><th>目标代表帧</th><th>主线程等待</th><th>关联线程</th><th>期间对端等待 CPU</th></tr></thead><tbody>'+
          rows.slice(0,5).join('')+'</tbody></table></div>';
      }
      if(category==='负载'){
        const series=facts.filter(f=>f.scope==='observed_frame_series');
        for(const t of series.filter(f=>f.side==='target')){
          const peers=series.filter(b=>b.side==='baseline'&&b.function===t.function&&b.platform===t.platform);
          if(peers.length!==1||![t,peers[0]].every(f=>f.complete===f.selected&&f.load))continue;
          const b=peers[0];
          const hits=t.jank_vsyncs_complete&&b.jank_vsyncs_complete?
            ' · 涉及丢帧 '+t.saved_jank_hits+' / '+b.saved_jank_hits:'';
          const nt=parseInt(t.complete,10),nb=parseInt(b.complete,10);
          if(nt>0&&nb>0)comparisons.push([t.function+' · 帧均负载',parseFloat(t.load)/nt,parseFloat(b.load)/nb,
            '独立样本 · 帧均调用 '+(t.calls/nt).toFixed(3)+' / '+(b.calls/nb).toFixed(3)+' 次'+hits]);
        }
        if(!series.length){
          for(const f of facts){
            if(f.scope==='paired_frame'&&f.comparison==='paired'&&f.target_load&&f.baseline_load)
              comparisons.push([f.function+' · 配对负载',parseFloat(f.target_load),parseFloat(f.baseline_load),framePair(f.target_vsync,f.baseline_vsync)]);
            for(const s of f.saved_render_samples||[])
              comparisons.push([s.point+' · 配对耗时',s.target_ms,s.baseline_ms,framePair(s.vsync,s.baseline_vsync)]);
          }
        }
      }else if(category==='I/O 阻塞'){
        const observations=new Set(facts.flatMap(f=>f.saved_io_samples||[]).filter(s=>s.role==='main').map(s=>s.observation_id));
        const ioWait=f=>f.family==='storage_io'&&f.window_ns&&f.covered_ns===f.window_ns
          ?parseFloat(f.durations.io_wait):f.complete&&f.io_wait_ns!=null?f.io_wait_ns/1e6:NaN;
        const sameThread=(a,b)=>a.source_id&&a.thread_id&&a.source_id===b?.source_id&&a.thread_id===b.thread_id;
        const main=facts.filter(f=>f.side==='target'&&f.family==='storage_io'&&observations.has(f.observation_id));
        for(const t of facts.filter(f=>f.side==='target'&&!f.family&&f.complete&&f.io_wait_ns!=null)){
          const b=peer(t);
          if(b?.complete&&b.io_wait_ns!=null&&main.some(m=>sameThread(t,m)&&sameThread(b,peer(m))))
            observations.add(t.observation_id);
        }
        for(const id of observations){
          const t=facts.find(f=>f.side==='target'&&f.observation_id===id&&Number.isFinite(ioWait(f)));
          const b=t&&facts.find(f=>f.side==='baseline'&&f.observation_id===id+'/baseline'&&f.family===t.family&&Number.isFinite(ioWait(f)));
          if(b)comparisons.push(['主线程 I/O 等待',ioWait(t),ioWait(b),framePair(t.vsync,b.vsync)]);
        }
        if(display&&comparisons.length===1&&comparisons[0][1]>comparisons[0][2]){
          display.pair='主线程 I/O 等待比配对基线多 '+ms(comparisons[0][1]-comparisons[0][2]);
        }
      }else if(category==='供给'){
        for(const t of facts.filter(f=>f.side==='target'&&f.root_cause_id==='cpu_supply'&&f.recorded_impact)){
          const b=peer(t);
          if(b?.root_cause_id==='cpu_supply'&&b.recorded_impact&&b.vsync===t.matched_baseline_vsync)
            comparisons.push(['配对供给损失估算',parseFloat(t.recorded_impact),parseFloat(b.recorded_impact),framePair(t.vsync,b.vsync)]);
          else panels.push('<div class="issue-single">仅目标估算 · '+esc(t.vsync)+'<b>'+ms(parseFloat(t.recorded_impact))+'</b></div>');
        }
      }else if(category==='Sleep 阻塞'||category==='锁阻塞'){
        const waits=facts.filter(f=>f.saved_wait);
        for(const f of waits.length?waits:facts.filter(f=>f.saved_sleep_dependency)){
          const w=f.saved_wait||f.saved_sleep_dependency;
          const duration=w.wait_ns??w.observed_wait_ns;
          const blocker=w.blocker||w.blocker_name;
          if(duration==null||!blocker)continue;
          const cost=w.function&&w.function_ns!=null?esc(w.function)+' · '+ms(w.function_ns/1e6):
            f.recorded_impact?'关联影响 '+esc(f.recorded_impact):'未记录阻塞方耗时';
          const tid=w.waiting_tid??w.waiting_thread_id;
          panels.push('<div class="issue-flow"><div>'+esc(f.thread_role==='main'?'主线程':'等待线程')+' '+esc(tid)+'<b>'+ms(duration/1e6)+'</b></div>'+
            '<span>等待<br>⟶</span><div>'+esc(blocker)+'<b>'+cost+'</b></div></div>');
        }
        const sites=new Set(facts.flatMap(f=>f.saved_lock_samples||[]).filter(s=>s.sites?.length).map(s=>s.vsync));
        const locks=facts.filter(f=>f.side==='target'&&sites.has(f.vsync)&&f.recorded_impact&&
          ['lock_contention','art_runtime_lock','lock_worker_runnable'].includes(f.root_cause_id));
        if(locks.length){
          const lanes=Array.from(sites,v=>{
            const entries=locks.filter(f=>f.vsync===v);
            return entries.length?'<div><span>帧 '+esc(v)+'</span><div>'+entries.map(f=>
              '<div><span>'+esc(f.root_cause)+'</span><b>'+esc(f.recorded_impact)+'</b></div>').join('')+'</div></div>':'';
          });
          panels.push('<div class="issue-locks">'+lanes.join('')+
            '</div>');
        }
        const absentWait=waits.some(w=>facts.some(f=>f.scope==='observed_frame_series'&&f.side==='baseline'&&
          f.function===w.saved_wait.site&&f.selected===f.complete&&f.selected!=='0 帧'&&f.calls===0));
        if(panels.length)panels.unshift(additions.length||absentWait?'<strong>同操作基线观测区间未见同类等待</strong>':
          '<strong>目标侧现场 · 缺少可信对照</strong>');
      }
      const rows=comparisons.filter(([,t,b])=>Number.isFinite(t)&&Number.isFinite(b)&&t>b&&b>=0);
      if(revision.operation_story){
        if(rows.length===1&&!panels.length&&!facts.some(f=>f.scope==='observed_frame_series')){
          const [label,t,b,scope]=rows[0];
          return '<div class="op-values">'+esc(label)+'　目标 '+ms(t)+'，基线 '+ms(b)+'　'+esc(scope)+'</div>';
        }
        const table=rows.length?'<div class="op-measures"><table><thead><tr><th>口径</th><th>目标</th><th>基线</th><th>多出</th></tr></thead><tbody>'+
          rows.slice(0,5).map(([label,t,b,scope])=>'<tr><td>'+esc(label)+'<small>'+esc(scope)+'</small></td><td>'+ms(t)+'</td><td>'+ms(b)+'</td><td>+'+
            ms(t-b)+'</td></tr>').join('')+'</tbody></table></div>':'';
        return table+(panels.length?'<div class="issue-chart">'+panels.join('')+'</div>':'');
      }
      const max=Math.max(0,...rows.map(([,t])=>t));
      const bar=(label,value)=>'<div class="issue-bar"><span>'+label+'</span><div class="bar-track">'+
        '<div class="bar" style="width:'+value/max*100+'%"></div></div><span>'+ms(value)+'</span></div>';
      const bars=rows.map(([label,t,b,scope])=>'<div class="issue-pair"><div><strong>'+esc(label)+'</strong>'+
        '<b>+'+ms(t-b)+'</b></div>'+bar('目标',t)+bar('基线',b)+'<small>'+esc(scope)+'</small></div>');
      return bars.length||panels.length?'<figure class="issue-chart" aria-label="'+esc(category)+'量测">'+
        bars.join('')+panels.join('')+'</figure>':'';
    }
    function bindStory(){
      for(const block of document.querySelectorAll('.op-sequence')){
        const cards=Array.from(block.querySelectorAll('[data-event-card]'));
        const buttons=Array.from(block.querySelectorAll('[data-event-index]'));
        const scroll=block.querySelector('.seq-scroll');
        const prev=block.querySelector('[data-prev]'),next=block.querySelector('[data-next]');
        function select(index){
          cards.forEach((c,i)=>c.hidden=i!==index);
          for(const b of buttons)b.setAttribute('aria-pressed',Number(b.dataset.eventIndex)===index);
          prev.disabled=index===0;
          next.disabled=index===cards.length-1;
          prev.onclick=()=>select(index-1);
          next.onclick=()=>select(index+1);
          const column=scroll.querySelector('[aria-pressed=true]');
          if(scroll.clientWidth&&scroll.scrollWidth>scroll.clientWidth)
            scroll.scrollLeft=column.offsetLeft-(scroll.clientWidth+scroll.firstElementChild.offsetWidth-column.offsetWidth)/2;
        }
        for(const b of buttons)b.onclick=()=>select(Number(b.dataset.eventIndex));
        const details=block.closest('details');
        details.addEventListener('toggle',()=>{
          if(details.open)select(cards.findIndex(c=>!c.hidden));
        });
        select(cards.findIndex(c=>!c.hidden));
      }
    }
    function renderOperationStory(revision,issue,totals=''){
      const story=revision?.operation_story;
      if(!story)return '';
      const core=story.layout==='core';
      const views=core?story.views.filter(v=>issue?v.kind==='scatter'&&revision.items[v.item]===issue:v.kind==='timeline'):story.views;
      const intent=story.intent;
      const cue=intent.description?'<div class="op-script" title="'+esc(intent.raw)+'">'+
        (intent.script_step||intent.type_hint?'脚本预期':'操作描述')+' · '+esc(intent.description)+
        '</div>':'';
      const pointLabel=(item,point)=>{
        const title=revision.items[item].title;
        const prefix=title.split('（'+point+'）');
        if(prefix.length===1)return point;
        const action=prefix[0].split(/[）与、，]/).pop().trim();
        return action? action+'（'+point+'）':point;
      };
      const plots=views.map(view=>{
        if(view.kind==='scatter'){
          const fact=revision.supplemental_evidence[view.ref];
          const examples=fact.examples;
          const calls=Math.max(...examples.map(x=>x.calls)),peak=Math.max(...examples.map(x=>x.load_ns));
          const points=examples.map(x=>{
            const cx=58+320*x.calls/calls,cy=146-116*x.load_ns/peak;
            const title='帧 '+x.vsync+' · '+x.calls+' 次 · '+x.load;
            return '<g><title>'+esc(title)+'</title>'+(x.saved_jank?
              '<rect transform="translate('+cx+' '+cy+') rotate(45)" x="-5" y="-5" width="10" height="10" fill="#be472c"/>':
              '<circle cx="'+cx+'" cy="'+cy+'" r="5" fill="#087b73"/>')+'</g>';
          }).join('');
          const high=examples.filter(a=>a.saved_jank&&examples.some(b=>!b.saved_jank&&b.calls>a.calls&&b.load_ns<a.load_ns))
            .sort((a,b)=>b.load_ns-a.load_ns)[0];
          const other=examples.filter(b=>!b.saved_jank&&b.calls>high.calls&&b.load_ns<high.load_ns)
            .sort((a,b)=>b.calls-a.calls)[0];
          const sample=x=>'帧 '+esc(x.vsync)+' · '+esc(x.calls)+' 次 · '+esc(x.load);
          return '<figure class="op-pattern"><figcaption>'+esc(pointLabel(view.item,fact.function))+' · 调用较少的帧也可能负载更重</figcaption>'+
            '<div class="op-samples"><svg viewBox="0 0 415 181" role="img" aria-label="帧内调用次数与负载散点图">'+
            '<path d="M58 30H388 M58 88H388 M58 146H388 M58 30V146" stroke="#cddae5" fill="none"/>'+
            '<g fill="#43576a" font-size="12"><text x="3" y="14">负载 / ms</text><text x="50" y="34" text-anchor="end">'+
            (peak/1e6).toFixed(3)+'</text><text x="48" y="162">0</text><text x="374" y="162">'+calls+
            '</text><text x="180" y="175">帧内调用次数</text></g>'+points+'</svg><div>'+
            '<div><b class="seq-slow">◆ 丢帧</b>　'+sample(high)+'</div><div><b class="seq-task">● 未列为丢帧</b>　'+sample(other)+'</div>'+
            '<small>高负载样本 '+examples.length+' 个</small></div></div></figure>';
        }
        const columns=view.columns,tracks=view.tracks;
        const start=Math.max(0,columns.findIndex(c=>c.status==='normal'));
        const status={normal:'正常',jank:'同丢',weak:'弱配对',unmatched:'未匹配',missing:'未覆盖',unknown:'未知'};
        const name=t=>{
          const item=revision.items[t.item];
          if(t.point)return pointLabel(t.item,t.point);
          const site=item.title.split('（')[0];
          if(!hasBaseline&&site.length>18&&item.trace_points?.length===1)return item.trace_points[0];
          return site.length<=18?site:item.difference_category||site;
        };
        const last=Math.max(...columns.map(c=>c.offset_ms+c.window_ms));
        const time=c=>(c.offset_ms/1000).toFixed(3)+' s';
        const label=c=>'帧 '+esc(c.vsync)+' · '+time(c);
        const pin=columns.map((c,i)=>'<button type="button" title="'+label(c)+'" aria-label="'+label(c)+
          '" data-event-index="'+i+'" style="left:'+c.offset_ms/last*100+'%;width:'+c.window_ms/last*100+'%"></button>').join('');
        const head=['距首个丢帧',...(hasBaseline?['配对基线']:[]),...tracks.map(name)].map(x=>'<span title="'+esc(x)+'">'+esc(x)+'</span>').join('');
        const cells=columns.map((c,i)=>'<button type="button" data-event-index="'+i+'" title="'+label(c)+'"><span>'+time(c)+
          '</span>'+(hasBaseline?'<span class="seq-'+c.status+'">'+status[c.status]+'</span>':'')+tracks.map(t=>'<span class="'+(t.point?'seq-task':'seq-slow')+'">'+
          (t.hits.includes(c.vsync)?(t.point?'●':'◆'):'')+'</span>').join('')+'</button>').join('');
        const cards=columns.map((c,i)=>{
          const marks=tracks.filter(t=>t.hits.includes(c.vsync)).map(t=>{
            const sample=t.ref&&revision.supplemental_evidence[t.ref]?.examples?.find(x=>x.vsync===c.vsync);
            return sample?name(t)+'（'+sample.calls+' 次，负载 '+sample.load+'）':name(t);
          });
          return '<div data-event-card'+(i===start?'':' hidden')+'><b>'+(hasBaseline?'目标帧 ':'帧 ')+esc(c.vsync)+'</b>　'+time(c)+
            (hasBaseline?'　'+(c.baseline?'基线帧 '+esc(c.baseline)+' · ':'')+status[c.status]:'')+
            (c.stage?'<div>所在区间 · '+esc(c.stage)+'</div>':'')+'<div>'+esc(marks.join('、')||'未标注所选问题')+'</div></div>';
        }).join('');
        const platform={aosp:'Android',harmony:'OpenHarmony',guest:'卓易通客体',host:'卓易通宿主'}[view.platform]||view.platform;
        return '<figure class="op-pattern op-sequence"><figcaption>丢帧回放 · '+esc(platform)+
          '　执行 '+esc(view.execution)+'　'+columns.length+(hasBaseline?' 个目标丢帧':' 个丢帧')+'</figcaption>'+
          '<div class="seq-ruler">'+pin+'</div>'+
          '<div class="seq-scroll"><div>'+head+'</div>'+cells+'</div>'+
          '<small><b class="seq-task">●</b> 点位出现　<b class="seq-slow">◆</b> 问题现场</small>'+
          '<div class="seq-detail"><div aria-live="polite">'+cards+'</div><nav><button type="button" data-prev>← 上一处</button> '+
          '<button type="button" data-next>下一处 →</button></nav></div></figure>';
      });
      if(core&&issue)return plots.join('');
      const timeline=views.some(v=>v.kind==='timeline');
      const script=timeline?'<script>('+bindStory.toString()+')();<\/script>':'';
      if(core){
        const heading='<h2>操作小结</h2>';
        if(!timeline)return '<div class="op-core-heading">'+heading+totals+'</div>'+(intent.script_step||intent.type_hint?cue:'');
        return '<details class="op-timeline"><summary class="op-core-heading">'+heading+
          '<div class="op-counts">'+totals+'<span>丢帧分布</span></div></summary>'+cue+plots.join('')+'</details>'+script;
      }
      if(!plots.length)return intent.script_step||intent.type_hint?cue:'';
      const label=[timeline?'丢帧时序':'',story.views.some(v=>v.kind==='scatter')?'跨帧样本':''].filter(Boolean).join('和');
      return '<details class="op-support"><summary>查看'+label+'</summary>'+cue+plots.join('')+'</details>'+script;
    }
    function operationNotes(text,title,fact,example){
      const proof=[];
      const measurement=fact?.pair_summary;
      const pair=example?.match(/^目标 (VSync \d+ 对基线 \d+)，/)?.[1];
      let contrast=example;
      if(pair&&text.includes(pair+'，')){
        contrast='';
        text=text.replace(pair+'，',pair+'（基线未丢帧），');
      }else if(pair&&text.includes(pair+'（基线未丢帧）')){
        contrast='';
      }
      const lines=[];
      for(let line of new Set(text.split('\n'))){
        if(!line.trim()||line.replace(/。$/,'')===title.replace(/。$/,''))continue;
        if(fact?.category==='function_load'&&measurement){
          const counts='同类问题目标涉及 '+fact.target?.affected+'，基线涉及 '+fact.baseline?.affected+'。';
          if(title.includes('目标涉及 '+fact.target?.affected+'、基线 '+fact.baseline?.affected))
            line=line.replace(counts,'');
          if(/^实测 \d+ 帧，帧均负载目标/.test(line)){
            proof.push(line);
            continue;
          }
          if(measurement.pairs===1&&title.includes('帧均负载')){
            line=line.replace(/（\+([\d.]+) ms）/,(s,n)=>title.includes('增加 '+n+' ms')?'':s)
              .replace(/，目标调用 (\d+) 次/,(s,n)=>title.includes('帧均调用次数增加 '+n+' 次')?'':s);
          }
        }else if(fact?.source==='supply_breakdown'&&measurement){
          if(line.startsWith('参与线程 CPU 供给损失估算，')||line.startsWith('帧内差异　')){
            proof.push(line);
            continue;
          }
          line=line.replace(/(\d+) 帧在较低算力核运行时，允许迁入的更高算力核均被占用。/g,
            (s,n)=>title.includes(n+' 帧高算力核被占用')?'':s)
            .replace(/(\d+) 帧的参与线程缺少选核原因证据。/g,(s,n)=>title.includes(n+' 帧选核原因未明')?'':s);
        }else if(fact?.category==='io_blocking'&&measurement){
          if(/^\d+ 组样本，目标 .*累计差/.test(line)){
            proof.push(line);
            continue;
          }
          if(title.includes('文件未定位'))
            line=line.replace(/(?:现仅定位到线程等待，未确认同一文件|报告未保存该等待对应的文件标识，尚不能确认同一文件变慢)。/g,'');
          const split=line.indexOf('；');
          const compact=s=>s.replace(/[\s，、。]/g,'');
          if(split>0){
            const start=line.slice(0,split).search(/\d+\s*组样本/);
            if(start>=0&&proof.some(p=>compact(line.slice(start,split))===compact(p))){
              const prefix=line.slice(0,start).replace(/[，、]$/,'');
              line=(prefix&&!prefix.endsWith('出现更多I/O等待')?prefix+'。':'')+line.slice(split+1);
            }
          }
        }else if(measurement?.wait_title){
          if(title.includes('基线未确认同一依赖'))
            line=line.replace(/，主线程等待 [^，]+ ([\d.]+) ms，基线未确认同一依赖。/,
              (s,n)=>title.includes('目标等待 '+n+' ms')?'，':s);
          const lock=line.indexOf('锁等待：');
          if(lock>0){
            const raw=line.slice(lock);
            proof.push(raw);
            line=line.slice(0,lock);
            if(raw.includes('唤醒关联不能确认持锁者身份')&&!title.includes('唤醒推断'))line+='唤醒关联不能确认持锁者身份。';
          }
          line=line.replace(/，差 \+([\d.]+) ms。/,(s,n)=>title.includes('增加 '+n+' ms')?'。':s);
        }else if(fact?.source==='native_frame_difference'){
          line=line.replace(/(\d+\.\d{3})000 ms/g,'$1 ms')
            .replace(/，增加 ([\d.]+) ms。/,(s,n)=>title.includes('增加 '+n+' ms')?'。':s);
          if(title.includes('仅计正差'))line=line.replace('仅统计已确认帧对中的正向贡献，不能视作全量净增。','');
        }
        if(line)lines.push(line);
      }
      return {text:lines.join('\n'),contrast,proof:proof.map(line=>'<p>'+esc(line)+'</p>').join('')};
    }
    function renderOperationSummary(revision,fallback,totals,background=''){
      const story=revision?.operation_story;
      // A published evidence-only revision can use the same layout, without inventing a core selection.
      const core=story?story.layout==='core':revision?.presentation==='evidence_details'&&Boolean(revision.finding_ir);
      if(totals)fallback=fallback.replace(countsSlot,'')
        .replace(/(<p data-operation-jank-overview>)[^<]*?(?=逐帧核实)/,'$1');
      let overviewText=revision?.overview?.text;
      if(revision?.operation_story&&totals&&overviewText){
        const counts=totals.replace(/<[^>]+>|\s/g,'').match(/^目标(\d+)帧·基线(\d+)帧·差值\+(\d+)$/);
        if(counts){
          const prefix='目标'+counts[1]+'帧、基线'+counts[2]+'帧，净增'+counts[3]+'帧';
          if(overviewText.startsWith(prefix+'。')||(core&&overviewText.startsWith(prefix+'；')))
            overviewText=overviewText.slice(prefix.length+1);
        }
      }
      const statisticsOnly=revision?.generation_mode==='statistics_only';
      const fallbackText=!revision?.overview||statisticsOnly?comparisonFallback(fallback.replace(/^<section>\s*<h2>操作(?:总结|结论|小结)<\/h2>([\s\S]*)<\/section>\s*$/,'$1')):'';
      const thresholdNotes=revision?.overview&&!statisticsOnly?(fallback.match(/<p class="operation-(?:threshold-note|radar-threshold)">[^<]*<\/p>/g)||[]).join(''):'';
      const priorities=['P1','P2','P3'];
      const rank=item=>priorities.includes(item.priority)?priorities.indexOf(item.priority):priorities.length;
      const focus=revision?.jank_review;
      const secondary=new Set((focus?.support_indices||story?.support_indices||[]).map(i=>revision.items[i]));
      const otherIssues=[],observations=[];
      const terms={'RV CreateView':'列表项创建','RV OnBindView':'绑定',measure:'测量',
        layout:'布局',doDecode:'图片解码',initShaderDiskCache:'Shader 缓存处理',
        'AssetManager.java:639':'AssetManager.java锁竞争'};
      const firstRank=core?Math.min(...revision.items.filter(item=>!secondary.has(item)).map(rank)):-1;
      const ordered=revision?.reading_order?.map(i=>revision.items[i])||[...(revision?.items||[])];
      if(!revision?.impact_ordered)ordered.sort((a,b)=>rank(a)-rank(b));
    const items=ordered.map(item=>{
        if(item.stage_observation){
          observations.push('<details data-operation-stage><summary>'+esc(item.title||'共同阶段量测')+
            '</summary><p>'+esc(item.text)+'</p></details>');
          return '';
        }
        const link=item.frame_link;
        const control=link?.baseline_vsync!=null
          ?(link.reference_only?' · 仅参考基线 ':' · 对照基线 ')+esc(link.baseline_vsync)
          :hasBaseline?' · 无直接基线对照':'';
        const frameLink=link?'<p><button type="button" class="root-frame-link" data-operation-frame-link data-codrax-side="target" data-codrax-observation="'+
          esc(link.observation_id)+'">查看对应帧</button>　<small>VSync '+esc(link.vsync??'未记录')+control+'</small></p>':'';
        const table=item.evidence_table;
        const priority=priorities.includes(item.priority)?item.priority:'';
        const detail=!table&&item.evidence_detail?'<p>'+esc(item.evidence_detail)+'</p>':'';
        const sample=(item.sample_observations||[]).map(text=>'<p data-operation-sample-observation>'+esc(text)+'</p>').join('');
        const evidenceTable=table?'<div style="overflow-x:auto"><table data-operation-evidence-table>'+
          (table.unit_note?'<caption>'+esc(table.unit_note)+'</caption>':'')+'<thead><tr>'+
          table.columns.map(column=>'<th scope="col">'+esc(column)+'</th>').join('')+'</tr></thead><tbody>'+
          table.rows.slice(0,5).map(row=>'<tr>'+row.map(cell=>'<td>'+esc(cell)+'</td>').join('')+'</tr>').join('')+
          '</tbody></table></div>':'';
        if(revision.presentation==='evidence_details'||(item.title&&(revision.operation_story||item.owner_domain))){
          const category=item.difference_category?.replace(/类$/,'');
          const display={};
          const chart=hasBaseline&&category?operationIssueChart(revision,item,category,display):'';
          const explanation=chart&&item.chart_explanation;
          const headline=item.title||item.text.match(/^[^。！？\n]+[。！？]?/)?.[0]||item.text;
          const rows=item.comparison_rows||[];
          const columns=['侧别','影响帧数','记录影响时长','代表帧'];
          const measures=rows.length?'<table data-operation-evidence-table><thead><tr>'+
            columns.slice(hasBaseline?0:1).map(s=>'<th scope="col">'+s+'</th>').join('')+
            '</tr></thead><tbody>'+rows.slice(0,5).map(row=>'<tr>'+row.slice(hasBaseline?0:1).map(cell=>'<td>'+esc(cell)+'</td>').join('')+'</tr>').join('')+'</tbody></table>':'';
          const stageText=item.overview_evidence?item.text.replace(
            /目标 (\d+) 帧、基线 \1 帧(?=[，。]|$)/g,'目标 $1 帧、基线 $1 帧（丢帧数无差异）'):'';
          const text=item.overview_evidence?stageText+(item.stage_timing_note||''):
            (explanation||(item.title?item.text:item.text.slice(headline.length).trim()));
          const example=focus?.examples?.[revision.items.indexOf(item)];
          const fact=revision.finding_ir?.bindings?.[item.refs?.[0]]?.fact;
          const notes=core&&hasBaseline&&!item.impact_comparison?operationNotes(text,headline,fact,example):{text,contrast:example,proof:''};
          const evidence=notes.proof+measures+sample+evidenceTable+detail;
          const comparison=item.impact_comparison?'<p data-operation-impact><strong>'+esc(item.impact_comparison)+'</strong></p>'+
            (item.blocking_note?'<p><small data-operation-blocking>'+esc(item.blocking_note)+'</small></p>':'')+
            (item.net_impact_note?'<p><small data-operation-net>'+esc(item.net_impact_note)+'</small></p>':''):'';
          const body=comparison+(notes.text?notes.text.split('\n').map(line=>'<p>'+esc(line).replace(/^(帧内差异|配对差异|单侧估算)　/,'<strong>$1</strong>　')+'</p>').join(''):'')+
            (item.shared_jank_note?'<p><small data-shared-jank>'+esc(item.shared_jank_note)+'</small></p>':'')+(core?'':evidence);
          const counts=rows.filter(row=>row[1]).map(row=>row[0]+' '+row[1]).join('、');
          const equalCounts=rows.length===2&&rows[0][1]===rows[1][1]&&/^\d+ 帧$/.test(rows[0][1]);
          const stageTitle=stageText&&stageText.split(/[，。]/).find(part=>part.includes('（目标多 '));
          const title=item.overview_evidence?(stageTitle||stageText.split('。')[0]).replace(/后目标 (?=\d+ 帧)/,'之后发生的丢帧：目标 '):
            headline.replace(/[。！？]$/,'')+(!core&&counts?' · 影响帧数：'+counts+(equalCounts?'（影响帧数无差异）':''):'');
          // Older summaries saved the original point separately from the translated term.
          let annotated=title;
          for(const point of item.trace_points||[]){
            const term=terms[point];
            if(term&&!annotated.includes(point))annotated=annotated.replace(term,term+'（'+point+'）');
          }
          const badge=priority?'<strong>'+priority+'</strong> ':'';
          const label=category?'<span class="operation-kind">'+badge+esc(category)+'类</span><span>'+esc(annotated)+'</span>':badge+esc(annotated);
          const basis=item.owner_basis?.replace(/(?:候选|责任)领域/g,'问题领域')||'';
          const domain=item.owner_domain?'<div data-operation-owner><strong>问题领域</strong> · '+esc(item.owner_domain)+
            (explanation?(item.owner_level==='候选领域'?'（归属未确定）':''):(basis?' · '+esc(basis):''))+
            (item.source_module?'<div>源码入口 · '+esc(item.source_module)+' <small>'+esc(item.owner_source)+'</small></div>':'')+'</div>':'';
          if(core){
            let contrast=notes.contrast?'<p data-normal-baseline><strong>基线未丢帧</strong>　'+esc(notes.contrast)+'</p>':'';
            if(hasBaseline&&story&&!secondary.has(item)&&rank(item)===firstRank){
              const index=revision.items.indexOf(item);
              const frames=new Map();
              for(const view of revision.operation_story.views){
                if(view.kind!=='timeline')continue;
                const hits=new Set(view.tracks.filter(t=>t.item===index).flatMap(t=>t.hits));
                for(const c of view.columns)if(c.ref&&hits.has(c.vsync))frames.set(c.ref,c.status);
              }
              if(frames.size){
                const states=[...frames.values()];
                const normal=states.filter(s=>s==='normal').length;
                const both=states.filter(s=>s==='jank').length;
                const rest=states.length-normal-both;
                const groups=[normal&&normal+' 帧对应的基线正常',both&&both+' 帧两侧都丢帧',
                  rest&&rest+' 帧缺少可靠配对'].filter(Boolean);
                contrast='<p><strong>丢帧对照</strong>　'+groups.join('，')+'。</p>';
              }
            }
            const parts=annotated.match(/^(.+?)[，,]\s*(涉及.*丢帧.*)$/);
            const split=annotated.match(/^(.+?)(涉及 \d+ 个目标丢帧)，(其中 .+?)(（配对样本中基线 .+）)?$/);
            const scope=split?split[2]+(split[4]||''):parts?.[2]||
              (counts&&!/(?:涉及(?:目标)?|影响)\s*\d+\s*(?:个)?(?:丢)?帧/.test(headline)?(hasBaseline?counts:'涉及 '+rows[0][1]):'');
            const meta=[category,item.impact_scope?'':scope].filter(Boolean).join('　·　');
            const heading=split?split[1]+'，'+split[3].replace(/^其中 /,''):parts?.[1]||annotated;
            const quantified=/\d+(?:\.\d+)?\s*(?:ms|毫秒|(?:个|次)?(?:丢)?帧|次)/.test(heading);
            const savedScope=quantified?'':item.impact_scope||'';
            const impact=hasBaseline?savedScope
              .replace(/^([\d.]+)ms，影响(\d+)次丢帧$/,'，$2 帧耗时增加，帧均增加 $1 ms')
              .replace(/^，影响([\d.]+)ms，(\d+)次丢帧$/,'，$2 帧耗时增加，帧均增加 $1 ms'):savedScope;
            const issueHeading=item.change_title?esc(item.change_title):item.new_issue&&!quantified
              ?'<em class="op-new-issue">新增</em>'+esc(heading.replace(/^新增\s*|\s*(?:新增|增加)$/g,'')+impact)
              :esc(heading+impact);
            const proof=(explanation&&item.text!==explanation?'<p>'+esc(item.text)+'</p>':'')+evidence+chart+renderOperationStory(revision,item)+domain;
            const shared=(story?.repeated_locks||[]).filter(group=>revision.items[group.issues[0]]===item).map(group=>{
              const names=group.issues.map(i=>revision.items[i].title.split('（')[0]).join('和');
              const span=group.span_ms>=1?'约 '+Math.round(group.span_ms)+' ms':group.span_ms+' ms';
              return '<p data-operation-lock-repeat>'+esc('同一次执行中，'+group.targets.length+' 个丢帧都出现了'+names+
                '，首尾帧起点相隔'+span+'。'+(hasBaseline&&group.uncovered?'基线未覆盖该时段，无法比较同期等待。':''))+'</p>';
            }).join('');
            if(secondary.has(item)){
              otherIssues.push(shared+'<details data-operation-support><summary><span class="op-issue-type">'+badge+esc(category||'')+'</span>'+
                '<span>'+esc(display.pair||heading)+'</span><span class="op-impact">'+esc(display.pair?'1 对帧':scope||'')+'</span></summary>'+
                '<div class="op-reading">'+body+frameLink+proof+'</div></details>');
              return '';
            }
            return '<li data-operation-priority="'+priority+'"><div class="op-core-heading"><h3>'+badge+
              '<span>'+issueHeading+'</span></h3>'+(meta?'<span>'+esc(meta)+'</span>':'')+'</div>'+
              '<div class="op-reading">'+shared+contrast+body+frameLink+'</div>'+(proof?'<details class="op-support"><summary>查看量测依据'+
                (item.owner_domain&&item.owner_domain!=='待确认'?' · '+esc(item.owner_domain):'')+
                '</summary><div class="op-reading">'+proof+'</div></details>':'')+'</li>';
          }
          const content=revision.operation_story?'<div class="op-reading">'+body+chart+'</div>'+domain:
            chart?'<div class="issue-evidence">'+chart+'<div>'+body+'</div></div>'+domain:domain+body;
          return '<li'+(priority?' data-operation-priority="'+priority+'"':'')+'><h3'+(category?' class="operation-issue-title"':'')+'>'+label+'</h3>'+content+frameLink+'</li>';
        }
        return '<li'+(priority?' data-operation-priority="'+priority+'"':'')+'><p>'+
          (priority?'<strong>'+priority+'</strong> ':'')+'<span data-operation-finding>'+
          esc(item.text)+'</span></p>'+sample+evidenceTable+detail+frameLink+'</li>';
      });
      const hasDetails=revision?.presentation==='evidence_details';
      for(const row of revision?.operation_story?.load_observations||[]){
        const t=row.target,b=row.baseline;
        const frames=parseInt(t.observed,10)-parseInt(b.observed,10);
        const nt=parseInt(t.selected,10),nb=parseInt(b.selected,10);
        const load=parseFloat(t.load)/nt-parseFloat(b.load)/nb,calls=t.calls/nt-b.calls/nb;
        const difference=(n,unit)=>n===0?'持平':(n>0?'增加 ':'减少 ')+Math.abs(n).toFixed(3)+unit;
        const change=n=>n>0?'多 '+n:n<0?'少 '+(-n):'相同';
        const point=terms[row.point]?terms[row.point]+'（'+row.point+'）':row.point;
        const detail=(f,n)=>esc(f.selected)+'中有 '+esc(f.observed)+'执行，帧均调用 '+(f.calls/n).toFixed(3)+' 次，帧均负载 '+(parseFloat(f.load)/n).toFixed(3)+' ms';
        observations.push('<details data-operation-distribution><summary>跨帧量测 · '+esc(point)+
          ' 帧均负载'+difference(load,' ms')+'，帧均调用次数'+difference(calls,' 次')+'，涉及目标 '+t.jank_vsyncs.length+' 个丢帧、基线 '+b.jank_vsyncs.length+
          ' 个丢帧</summary><div class="op-reading"><p>目标执行该点位的帧数'+change(frames)+(frames?' 帧':'')+
          '。</p>'+
          '<p>目标 '+detail(t,nt)+'。基线 '+detail(b,nb)+'。</p></div></details>');
      }
      const measurements=observations.length?'<div class="op-secondary"><h3>补充量测</h3>'+observations.join('')+'</div>':'';
      const showOverview=story||!items.length||revision?.show_operation_overview;
      const lead=revision?.reading_summary||((!core||showOverview)&&overviewText)||'';
      const conclusion=lead+(revision?.resource_conclusion||'');
      const overview=conclusion?'<p data-operation-overview>'+esc(conclusion)+'</p>':'';
      const comparisons=(core&&focus?'<p data-jank-review>'+esc(focus.text)+'</p>':'')+
        (revision?.pattern_overview||[]).map(value=>'<p data-operation-pattern>'+esc(value)+'</p>').join('')+
        (revision?.reading_summary&&overviewText?'<p>'+esc(overviewText)+'</p>':'')+thresholdNotes;
      const audit=comparisons?'<details class="op-support" data-operation-statistics><summary>查看丢帧对照与判定依据</summary>'+
        comparisons+'</details>':'';
      if(core)return '<section class="op-summary op-core">'+(story?renderOperationStory(revision,null,totals):
        '<div class="op-core-heading"><h2>操作小结</h2>'+totals+'</div>')+
        overview+(revision.application_review_html||'')+(showOverview?fallbackText:'')+audit+background+
        (items.some(Boolean)?'<ol>'+items.join('')+'</ol>':'')+
        (focus&&otherIssues.length?'<details class="op-support" data-other-findings><summary>其他发现与量测（'+otherIssues.length+'）</summary>'+otherIssues.join('')+'</details>':
         otherIssues.length?'<div class="op-secondary"><h3>'+(items.some(Boolean)?'其他问题':'问题明细')+'</h3>'+otherIssues.join('')+'</div>':'')+
        measurements+
        (revision.jank_distribution_html||'')+'</section>';
      return (revision?.operation_story?'<section class="op-summary">':'<section>')+'<h2>操作小结</h2>'+totals+(revision?.application_review_html||'')+(hasDetails&&items.length&&!revision.show_operation_overview?'':overview+fallbackText)+
        renderOperationStory(revision)+(items.some(Boolean)?'<ol style="list-style:none;padding:0">'+items.join('')+'</ol>':'')+measurements+
        audit+background+(revision?.items?.some(item=>item.overview_evidence)?'':revision?.jank_distribution_html||'')+'</section>';
    }
    function withOperationEvidence(html,evidence,includeSummary=true){
      let summary=includeSummary?(evidence?.summary_html||evidence?.html||''):'';
      if(includeSummary&&evidence?.summary_html)summary=comparisonFallback(summary);
      const hasRankedSummary=Boolean(evidence?.summary_html&&evidence?.comparison_ledger?.findings);
      if(summary.includes('data-operation-jank-overview')){
        html=html.replace(operationTotals,'');
      }else if(countsSlot.test(summary)){
        const counts=html.match(operationTotals)?.[0];
        if(counts){
          summary=summary.replace(countsSlot,()=>counts);
          html=html.replace(counts,'');
        }
      }
      const detail=evidence?.details_html;
      if(detail){
        const slot='<!-- operation-difference-details -->';
        if(html.includes(slot)){
          html=html.replace(slot,()=>detail);
        }else{
          html=html.replace('<!-- operation-evidence-details -->','');
          const root=html.indexOf('<details class="root-statistics-section">');
          let end=-1;
          if(root>=0){
            let depth=0;
            for(const match of html.slice(root).matchAll(/<\/?details\b[^>]*>/gi)){
              depth+=match[0].startsWith('</')?-1:1;
              if(depth===0){end=root+match.index+match[0].length;break;}
            }
          }
          if(end>=0){
            html=html.slice(0,end)+detail+html.slice(end);
          }else{
            html=/<\/body\s*>/i.test(html)?html.replace(/<\/body\s*>/i,tag=>detail+tag):html+detail;
          }
        }
      }
      if(hasRankedSummary&&(summary||!includeSummary)){
        summary=summary.replace('逐帧 CPU 对照见明细。','');
        if(!html.includes('codrax-frame-result')&&!independentOperationSections.some(label=>html.includes(label))){
          const body=/(<body\b[^>]*>)[\s\S]*?(<\/body\s*>)/i;
          return summary?(body.test(html)?html.replace(body,(_,start,end)=>start+summary+end):summary):html;
        }
        const report=new DOMParser().parseFromString(html,'text/html');
        report.head.append(...report.body.querySelectorAll(':scope > style'));
        const statistics=standaloneOperationStatistics(report);
        if(includeSummary){
          const investigations=new Set(Array.from(report.body.querySelectorAll(':scope > section > details.codrax-frame-result'),
            result=>result.parentElement));
          report.body.replaceChildren(...statistics,...investigations);
          report.body.insertAdjacentHTML('afterbegin',summary);
        }else{
          const totals=report.body.querySelector('.operation-statistics-totals');
          report.body.replaceChildren(...(totals?[totals]:[]),...statistics);
        }
        return (report.doctype?'<!doctype html>':'')+report.documentElement.outerHTML;
      }
      if(!summary)return html;
      return /<body\b[^>]*>/i.test(html)?html.replace(/<body\b[^>]*>/i,body=>body+summary)
        :evidence?.summary_html?summary+html:html+summary;
    }
    if(dialog&&answer&&title&&close){
      let activeAnalysis=null;
      let activeReports=[];
      // The iframe has an opaque origin. Restore focus inside it by message.
      const frameNavigation=`<script>let clickedFrameLink;
        document.addEventListener('toggle',function(event){
          if(!event.target.open)return;
          const placeholder=event.target.querySelector(':scope > [data-codrax-report-index]');
          if(!placeholder||placeholder.dataset.requested)return;
          placeholder.dataset.requested='true';
          parent.postMessage({type:'codrax-load-operation-report',index:Number(placeholder.dataset.codraxReportIndex)},'*');
        },true);document.addEventListener('click',function(event){
          const collapse=event.target.closest('[data-codrax-collapse-frames]');
          if(collapse){
            event.stopImmediatePropagation();
            const details=collapse.closest('details');
            details.open=false;
            details.querySelector('summary').focus();
            return;
          }
          const button=event.target.closest('[data-codrax-frame],[data-codrax-observation],[data-codrax-investigation-frame]');
          if(!button)return;
          // Saved HTML may still include its original bubble-phase handler.
          event.stopImmediatePropagation();
          clickedFrameLink=button;
          parent.postMessage({type:'codrax-focus-frame',comparison_id:button.dataset.codraxFrame,
            observation_id:button.dataset.codraxObservation||button.dataset.codraxInvestigationFrame,
            side:button.dataset.codraxSide,...(button.dataset.operationFrameLink!==undefined?{fromFinding:true}:{})},'*');
        },true);window.addEventListener('message',function(event){
          if(event.source!==parent)return;
          if(event.data?.type==='codrax-operation-report-document'){
            const placeholder=document.querySelector('[data-codrax-report-index="'+event.data.index+'"]');
            if(!placeholder)return;
            if(event.data.error){
              placeholder.textContent='无法打开原始报告：'+event.data.error;
              return;
            }
            const frame=document.createElement('iframe');
            frame.setAttribute('sandbox','');
            frame.title='codrax agent 原始调查结果';
            frame.style.cssText='width:100%;height:720px;border:0';
            frame.hidden=true;
            frame.addEventListener('load',()=>{
              placeholder.remove();
              frame.hidden=false;
            },{once:true});
            frame.srcdoc=event.data.html;
            placeholder.after(frame);
            return;
          }
          if(event.data?.type!=='codrax-restore-frame-link')return;
          const {comparison_id,observation_id,side}=event.data;
          const selector=comparison_id?'[data-codrax-frame]':'[data-codrax-investigation-frame],[data-codrax-observation]';
          const button=clickedFrameLink||Array.from(document.querySelectorAll(selector))
            .find(link=>comparison_id?link.dataset.codraxFrame===comparison_id:
              (link.dataset.codraxInvestigationFrame||link.dataset.codraxObservation)===observation_id&&(link.dataset.codraxSide||'target')===side);
          if(button){
            for(let detail=button.closest('details');detail;detail=detail.parentElement?.closest('details'))detail.open=true;
            button.scrollIntoView({block:'center'});
            button.focus({preventScroll:true});
          }
        });<\/script>`;
      const appDialog=document.getElementById('applicationAnalysisDialog');
      let appFrame,appCards,openLinkedOperation;
      function showStatistics(app,rows,operation,coverage,retained,openLink){
        const {tables,cards}=applicationStatistics(app,rows,operation,coverage,retained);
        appCards=cards;
        openLinkedOperation=openLink;
        appFrame=document.getElementById('applicationStatistics');
        appFrame.srcdoc=`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><style>
          body{font:14px/1.75 system-ui,sans-serif;color:#172033;margin:0;display:flow-root;overflow-wrap:anywhere}
          details{margin:12px 0}summary{cursor:pointer;font-weight:600}
          .app-section>summary{font-size:17px}h4{margin:16px 0 6px;font-size:15px}
          .muted{color:#526987}.diff-positive{color:#b91c1c}
          table{width:100%;border-collapse:collapse;margin:10px 0;font-size:13px;font-variant-numeric:tabular-nums}
          th,td{border:1px solid #dce2eb;padding:7px 8px;text-align:left;vertical-align:top}th{background:#f3f6fa}
          .root-cause-frames{margin:0;white-space:nowrap}
          .table-wrap,.root-cause-table-wrap,[data-operation-index]{overflow-x:auto}
          button{color:#1f59aa;cursor:pointer;font:inherit;background:none;padding:0;border:0;text-align:left}
          button:hover{text-decoration:underline}
          @media(max-width:700px){table{min-width:640px}}
        </style><body>${tables}<script>
          new ResizeObserver(()=>parent.postMessage({type:'app-height',height:document.body.offsetHeight},'*')).observe(document.body);
          document.addEventListener('click',event=>{
            const link=event.target.closest('[data-app-operation]');
            if(link)parent.postMessage({type:'app-operation',index:Number(link.dataset.appOperation)},'*');
          });
        <\/script>${frameNavigation}`;
      }
      function clearAnalysis(){
        activeAnalysis=null;
        activeReports=[];
        answer.removeAttribute('srcdoc');
      }
      function openAnalysis(row,label,html,originalReports){
        operationSummaryReturn=null;
        if(returnButton)returnButton.hidden=true;
        activeAnalysis=row;
        activeReports=originalReports;
        title.textContent=label;
        const summaryStyles=document.getElementById('summaryProblemStyles')?.innerHTML||'';
        const hasFrameLinks=html?.includes('data-codrax-frame=')||html?.includes('data-codrax-observation=')||
          html?.includes('data-codrax-investigation-frame=')||html?.includes('data-codrax-collapse-frames');
        answer.srcdoc=(html||'').replace(/<h2>操作(?:总结|结论)<\/h2>/,'<h2>操作小结</h2>')+summaryStyles+(hasFrameLinks||originalReports.length?frameNavigation:'');
        dialog.showModal();
      }
      globalThis.addEventListener('message',event=>{
        if(appDialog?.open&&appFrame&&event.source===appFrame.contentWindow){
          const {type,height,index,observation_id:id,side='target'}=event.data||{};
          if(type==='app-height')appFrame.style.height=height+'px';
          if(type==='app-operation')openLinkedOperation(index);
          if(type!=='codrax-focus-frame')return;
          const card=appCards[side]?.get(id);
          if(!card)return;
          if(returnButton){
            returnButton.textContent='← 返回应用总结';
            operationSummaryReturn={observationId:id,side,application:true,discard:()=>{
              returnButton.textContent='← 返回操作小结';
            }};
          }
          appDialog.close();
          focusReportFrame(card.frame_key,Boolean(returnButton),card,side);
          return;
        }
        if(event.data?.type==='codrax-load-operation-report'){
          if(!dialog.open||event.source!==answer.contentWindow||!Number.isInteger(event.data.index))return;
          const index=event.data.index;
          const reports=activeReports;
          const result=reports[index];
          if(result){
            const send=content=>{
              if(dialog.open&&activeReports===reports)
                event.source.postMessage({type:'codrax-operation-report-document',index,...content},'*');
            };
            deliverCodraxDocument(result,html=>send({html}),error=>send({error}));
          }
          return;
        }
        if(event.data?.type==='codrax-open-version-operation'){
          const frame=document.querySelector('#versionSummaryPanel [data-fit-version-summary]');
          if(frame&&event.source===frame.contentWindow&&Number.isInteger(event.data.row))
            openOperationSummary(comparison.rows[event.data.row]);
          return;
        }
        if(!dialog.open||event.source!==answer.contentWindow||event.data?.type!=='codrax-focus-frame')return;
        const {comparison_id:comparisonId,observation_id:observationId,side}=event.data;
        if(!activeAnalysis)return;
        const frameSide=typeof comparisonId!=='string'&&side==='baseline'?'baseline':'target';
        const target=typeof comparisonId==='string'
          ? activeAnalysis.agent_analysis?.frame_comparisons?.find(value=>value.comparison_id===comparisonId)?.target_frame
          : null;
        const keys=target?(target.report_frame_keys||[target.observation_id]):
          typeof observationId==='string'?[observationId]:[];
        const card=findReportFrame(keys,frameSide,activeAnalysis);
        if(!card)return;
        if(returnButton)operationSummaryReturn={comparisonId,observationId,side:frameSide,discard:clearAnalysis};
        dialog.close();
        focusReportFrame(card.frame_key,Boolean(returnButton),card,frameSide,event.data.fromFinding);
      });
      returnButton?.addEventListener('click',()=>{
        if(!operationSummaryReturn)return;
        const {comparisonId,observationId,side,application}=operationSummaryReturn;
        operationSummaryReturn=null;
        returnButton.textContent='← 返回操作小结';
        showPage('overview');
        (application?appDialog:dialog).showModal();
        (application?appFrame:answer).contentWindow.postMessage({type:'codrax-restore-frame-link',comparison_id:comparisonId,observation_id:observationId,side},'*');
      });
      const openOperationSummary=row=>{
        const evidence=row?.operation_evidence;
        const agent=legacyAgent(row);
        const stagedComparison=hasBaseline&&evidence?.summary_html&&row.operation_statistics&&
          (evidence.operation_summary||evidence.investigation_html||agent?.frame_comparisons?.length||ov.operation_summary_completed_stages);
        const analysis=(!stagedComparison&&agent?.status==='succeeded'?agent:row?.operation_statistics);
        if(!analysis&&!evidence&&!row.drawing_observations?.length)return;
        const statistics=analysis?.retained_statistics;
        let documentHtml=analysis?.html;
        if(!documentHtml&&statistics){
          const count=value=>esc(value??'未提供');
          const rows=statistics.map(({title,statistics:counts})=>{
            const baseline=counts.baseline_comparison;
            return `<tr><th scope="row">${esc(title)}</th><td>${count(counts.target_frames)}</td>${
              hasBaseline?`<td>${count(baseline?.target_frames)}</td><td>${count(baseline?.frame_delta)}</td>`:''}</tr>`;
          }).join('');
          const comparisonHeaders=hasBaseline?'<th>基线帧数</th><th>差值</th>':'';
          documentHtml=`<!doctype html><meta charset="utf-8"><section><h2>预分析根因统计</h2>
            <table><thead><tr><th>根因</th><th>目标帧数</th>${comparisonHeaders}</tr></thead><tbody>${rows}</tbody></table></section>`;
        }
        documentHtml||=`<!doctype html><meta charset="utf-8">${analysis?.conclusion?'<p>'+esc(analysis.conclusion)+'</p>':''}`;
        const single=!hasBaseline&&evidence?.schema==='single-version-summary/1';
        const group=single&&(ov.trace_frame_analysis?.groups||[]).find(item=>
          item.app_name===row.app_name&&item.test_scene_name===row.test_scene_name&&item.atom_scene_operation===row.atom_scene_operation);
        const originalReports=[];
        const html=single||stagedComparison||evidence?.operation_summary||evidence?.focus_html||documentHtml.includes('data-frame-ledger=')?operationWithInvestigation(documentHtml,evidence,
          group?.agent_analysis?.frame_comparisons||row.agent_analysis?.frame_comparisons||[],single,originalReports,row,stagedComparison,
          group?.agent_analysis?.depth_rows||row.agent_analysis?.depth_rows):withOperationEvidence(documentHtml,evidence);
        const drawing=!html.includes('data-operation-alignment')&&row.drawing_observations?.length
          ? '<details '+(!analysis&&!evidence?'open':'')+'><summary>操作绘制分布与阶段</summary>'+
            row.drawing_observations.map(line=>'<p>'+esc(line)+'</p>').join('')+'</details>' : '';
        const source=row.supplemental_analysis?' · 补充分析（未纳入版本总结）':'';
        openAnalysis(row,`${row.app_name} · ${row.test_scene_name} · ${row.unbound_executions?.length?'未绑定操作':row.atom_scene_operation}${source}`,html+drawing,originalReports);
      };
      body.addEventListener('click',event=>{
        const button=event.target.closest('[data-operation-analysis]');
        if(button)openOperationSummary(rows[Number(button.dataset.operationAnalysis)]);
      });
      close.addEventListener('click',()=>dialog.close());
      dialog.addEventListener('close',()=>{if(!dialog.open&&!operationSummaryReturn)clearAnalysis();});
      dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
      initApplicationComparison(operations,hasBaseline,app=>{
        if(rows===allRows)allPage=page;
        applicationFilter=app;
        const ids=new Set(app.operations.map(link=>link.operation_id));
        rows=allRows.filter(row=>ids.has(row.operation_id));
        page=1;
        render();
        document.getElementById('operationComparisonPanel').scrollIntoView({block:'start'});
      },openOperationSummary,dialog,showStatistics);
    }
    function render(){
      body.innerHTML=rows.slice((page-1)*pageSize,page*pageSize).map((row,index)=>{
        const coverage=row.agent_analysis?.comparison_coverage??row.operation_statistics?.comparison_coverage;
        const noSharedExecution=hasBaseline&&coverage?.common_executions===0&&Number.isInteger(coverage.raw_frame_count_delta);
        const adjusted=hasBaseline&&!noSharedExecution&&Number.isInteger(coverage?.comparable_frame_count_delta)&&Number.isInteger(coverage?.excluded_test_execution_frames)&&coverage.excluded_test_execution_frames>0;
        const rawDelta=row.frame_count_delta;
        const rawLabel=rawDelta==null?'—':rawDelta>0?'+'+rawDelta:String(rawDelta);
        const comparableDelta=coverage?.comparable_frame_count_delta;
        const coverageNote=adjusted
          ? `同次操作差值 ${comparableDelta>=0?'+':''}${comparableDelta}，排除测试用例执行差异 ${coverage.excluded_test_execution_frames} 帧`
          : noSharedExecution?'无同执行对照':'';
        const coverageLabel=coverageNote?`<br><span class="muted">（${esc(coverageNote)}）</span>`:'';
        const threshold=row.threshold_sensitivity??row.radar_threshold_sensitivity;
        const fluctuation=threshold?.possible_fluctuation_frames;
        const thresholdLabel=fluctuation>0
          ? `<br><span class="muted" title="按原始统计口径和同阈值记录估计，时长取阈值上下 10%，雷达帧数取上下 1 帧">（可能受阈值波动影响 ${fluctuation} 帧）</span>`:'';
        const color=rawDelta==null||rawDelta===0?'diff-neutral':rawDelta>0?'diff-positive':'';
        const style=rawDelta!=null&&rawDelta<0?' style="color:var(--success-text,#15803d);font-weight:700"':'';
        const agent=legacyAgent(row);
        const operationGenerating=agent?.generation_in_progress===true||(agent?.frame_comparisons||[]).some(frame=>
          hostGeneration(frame.status,false,frame.in_progress).active);
        const analysisDelta=adjusted?comparableDelta:noSharedExecution?coverage.raw_frame_count_delta:rawDelta;
        const missingAnalysis=row.execution_checks?.length?'':!hasBaseline?(row.target_count>0?'未生成分析':'无丢帧，未触发'):analysisDelta==null?'数量不可用，未触发':analysisDelta<=0?'差值未增加，未触发':
          (page-1)*pageSize+index>=5?'未纳入总结范围':'未生成分析';
        const analysisAvailable=agent?.status==='succeeded'||Boolean(row.operation_statistics?.html||
          row.operation_statistics?.retained_statistics||
          row.operation_evidence?.operation_summary?.overview?.text||row.operation_evidence?.focus_html||
          row.operation_evidence?.summary_html||row.operation_evidence?.details_html||row.operation_evidence?.html);
        const analysisStatus=agent?.status==='succeeded'
          ? (operationGenerating?'结论生成中':agent.synthesis_status==='partial'?'部分完成':agent.synthesis_status==='unavailable'?'未形成可靠归纳':'')
          : agent?hostGeneration(agent.status,Boolean(agent.html),agent.generation_in_progress).label:analysisAvailable?'':missingAnalysis;
        const action=row.supplemental_analysis?'查看补充分析':analysisAvailable?'查看分析':row.drawing_observations?.length?'查看绘制分布':'';
        const analysis=`${action?`<button type="button" class="pager-btn" data-operation-analysis="${(page-1)*pageSize+index}">${action}</button>`:''}${analysisStatus?` <span class="muted">${analysisStatus}</span>`:''}`;
        const link=(scope,label)=>`<button type="button" class="replay-link" data-replay-row="${(page-1)*pageSize+index}" data-replay-scope="${scope}" title="用户操作回放">${label}</button>`;
        const caseName=link('case',esc(row.test_scene_name));
        const operation=operationCell(row,hasBaseline,link);
        if(!hasBaseline)return `<tr><td>${esc(row.app_name)}</td><td>${caseName}</td><td>${operation}</td><td>${esc(row.target_count)}</td><td>${analysis}</td></tr>`;
        return `<tr><td>${esc(row.app_name)}</td><td>${caseName}</td><td>${operation}</td><td>${esc(row.target_count)}</td><td>${esc(row.baseline_count)}</td><td class="${color}"${style}>${esc(rawLabel)}${coverageLabel}${thresholdLabel}</td><td>${analysis}</td></tr>`;
      }).join('')||`<tr><td colspan="${hasBaseline?7:5}">${operations.length?'两侧均无丢帧':'暂无操作记录'}</td></tr>`;
      const totalPages=Math.max(1,Math.ceil(rows.length/pageSize));
      const filter=applicationFilter?`<span>${esc(applicationFilter.app_name)}</span><button type="button" class="pager-btn" data-operation-page="supplemental">返回全部操作</button>`:
        supplementalRows.length?`<button type="button" class="pager-btn" data-operation-page="supplemental" aria-pressed="${rows===supplementalRows}">${rows===allRows?'只看补充分析（'+supplementalRows.length+'）':'返回全部操作'}</button>`:'';
      pager.innerHTML=`${filter}<span class="muted">共 ${rows.length} 项 · 每页 ${pageSize} 项</span><button type="button" class="pager-btn" data-operation-page="prev" ${page<=1?'disabled':''}>上一页</button><span class="pager-status">${page} / ${totalPages}</span><button type="button" class="pager-btn" data-operation-page="next" ${page>=totalPages?'disabled':''}>下一页</button>`;
      if(hasBaseline&&comparison.count_comparison_available===false)
        pager.innerHTML+='<span class="muted">仅统计已记录的丢帧，不代表完整版本变化</span>';
      if(applicationFilter||supplementalRows.length)pager.querySelector('[data-operation-page="supplemental"]').addEventListener('click',()=>{
        applicationFilter=null;
        if(rows===allRows){allPage=page;rows=supplementalRows;page=1;}
        else{rows=allRows;page=allPage;}
        render();
      });
      pager.querySelector('[data-operation-page="prev"]').addEventListener('click',()=>{if(page>1){page--;render();}});
      pager.querySelector('[data-operation-page="next"]').addEventListener('click',()=>{if(page<totalPages){page++;render();}});
    }
    render();
  }

  initOperationComparison();
  const frameComparisonIndex=new Map();
  const frameInvestigationIndex=new Map();
  // Match operation_count_projection.operation_key when saved cards have empty scope fields.
  const scopedFrameKey=(id,row)=>JSON.stringify([id,row.app_name||'未提供应用',
    row.test_scene_name||'未提供用例',row.atom_scene_operation||'未提供操作']);
  const frameComparisonKey=(frame,row=frame)=>scopedFrameKey(frame.frame_key||frame.observation_id,row);
  const frameInvestigationKey=(result,row)=>scopedFrameKey(result.investigation_id,row);
  const isTraceInterval=result=>result.method==='trace_interval_standard_request'||Boolean(result.investigation_id&&result.context_basis)||
    ['trace_difference','single_trace_interval'].includes(result.request_mode);
  for(const row of [...(ov.operation_comparison?.rows||[]),...(ov.trace_frame_analysis?.groups||[])]){
    for(const result of row.agent_analysis?.frame_comparisons||[]){
      if(!result.target_frame)continue;
      const reportScope=result.report_scope||row;
      if(result.investigation_id){
        const investigation=frameInvestigationKey(result,reportScope);
        if(!frameInvestigationIndex.has(investigation))frameInvestigationIndex.set(investigation,[]);
        frameInvestigationIndex.get(investigation).push(result);
      }
      for(const frame of [result.target_frame,...(result.baseline_frames||[])]){
        for(const identity of frame.report_frame_keys||[frame.observation_id]){
          const key=frameComparisonKey({observation_id:identity},reportScope);
          if(!frameComparisonIndex.has(key))frameComparisonIndex.set(key,[]);
          const records=frameComparisonIndex.get(key);
          if(!records.includes(result))records.push(result);
        }
      }
    }
  }
  function frameComparisonButton(frame){
    const key=frameComparisonKey(frame);
    const results=frameComparisonIndex.get(key);
    const label=results?.some(isTraceInterval)?'Codrax 区间分析':results?.some(result=>result.method==='standard_request')?'Codrax 分析':'分析详情';
    return results?.length?`<button type="button" class="pager-btn" aria-haspopup="dialog" aria-controls="frameComparisonDialog" data-frame-comparison="${esc(key)}">${label}</button>`:'';
  }
  function frameHasCodraxAnalysis(frame){
    return (frameComparisonIndex.get(frameComparisonKey(frame))||[]).some(result=>
      hasCodraxDocument(result)||Boolean(String(result.answer_markdown||'').trim()));
  }
  function initFrameComparison(){
    const dialog=document.getElementById('frameComparisonDialog');
    const body=document.getElementById('frameComparisonBody');
    const close=document.getElementById('frameComparisonClose');
    if(!dialog||!body||!close)return;
    document.addEventListener('click',event=>{
      const button=event.target.closest('[data-frame-comparison]');
      if(!button)return;
      const results=frameComparisonIndex.get(button.dataset.frameComparison);
      if(!results?.length)return;
      body.replaceChildren();
      const focused=JSON.parse(button.dataset.frameComparison);
      const scope={app_name:focused[1],test_scene_name:focused[2],atom_scene_operation:focused[3]};
      const title=document.getElementById('frameComparisonTitle');
      if(title)title.textContent=results.some(isTraceInterval)?'Codrax 区间分析':'Codrax 帧分析';
      const shown=new Set();
      for(const result of results){
        const interval=isTraceInterval(result);
        const investigation=frameInvestigationKey(result,scope);
        if(interval&&result.investigation_id){
          if(shown.has(investigation))continue;
          shown.add(investigation);
        }
        const members=interval&&result.investigation_id?frameInvestigationIndex.get(investigation)||[result]:[result];
        const related={target:[],baseline:[]};
        for(const member of members)for(const [side,frames] of [['target',[member.target_frame]],['baseline',member.baseline_frames||[]]]){
          for(const frame of frames)if(frame&&!related[side].some(value=>value.observation_id===frame.observation_id&&value.source_id===frame.source_id))related[side].push(frame);
        }
        const section=document.createElement('section');
        section.className='frame-comparison-result';
        const heading=document.createElement('h3');
        const duration=frame=>`${((frame.end_ns-frame.start_ns)/1e6).toFixed(2)} ms`;
        const frameLabel=frame=>`VSync ${frame.vsync_id??'未记录'} · ${duration(frame)}`;
        const focusedFrame=[...related.target,...related.baseline].find(frame=>(frame.report_frame_keys||[frame.observation_id]).includes(focused[0]))||result.target_frame;
        const intervalWindows=result.clips?.length?result.clips:result.windows||[];
        const baselines=members.flatMap(member=>member.codrax_frame_selection?.baseline
          ?[member.codrax_frame_selection.baseline]:member.baseline_frames||[]);
        const baselineInterval=baselines.length||result.request_mode==='trace_difference'||intervalWindows.some(window=>window.side==='baseline');
        heading.textContent=interval
          ?`${baselineInterval?'Trace 对 Trace':'单侧 Trace'} 区间分析 · 当前帧 ${frameLabel(focusedFrame)}`
          :`目标 ${frameLabel(result.target_frame)}${baselines.length?' · 基线 '+baselines.map(frameLabel).join(' / '):' · 单帧调查'}`;
        section.appendChild(heading);
        const status=document.createElement('p');
        status.className='muted';
        const hasDocument=hasCodraxDocument(result);
        const generation=hostGeneration(result.status,hasDocument||Boolean(result.answer_markdown),result.in_progress);
        status.textContent=generation.label;
        section.appendChild(status);
        if(interval){
          const context=document.createElement('p');
          const baselineIds=[...new Set(baselines.map(frame=>frame.vsync_id??'未记录'))];
          context.textContent=`区间调查 · 目标关联 VSync：${related.target.map(frame=>frame.vsync_id??'未记录').join('、')}${baselineInterval?'；基线关联 VSync：'+(baselineIds.length?baselineIds.join('、'):'未建立逐帧对照'):''}。`;
          if(result.context_basis==='original_traces')context.textContent+='整份 Trace 对照，未确认逐帧对应。';
          section.appendChild(context);
          const seconds=value=>Number.isFinite(value)?(value/1e9).toFixed(9):'未提供';
          for(const window of intervalWindows){
            const side=window.side==='baseline'?'baseline':'target';
            const original=window.trace_name||related[side].find(frame=>frame.source_id===window.source_id)?.trace_name||'原 Trace 名称未提供';
            const detail=document.createElement('p');
            const basis=({paired_key_events:'对齐事件区间',same_execution_operation:'操作兜底区间',original_traces:'原始 Trace 整体范围'})[result.context_basis]||'调查区间';
            detail.textContent=`${side==='target'?'目标':'基线'} Trace：${original}；${basis} [${seconds(window.start_ns)}, ${seconds(window.end_ns)}) s；实际裁片 [${seconds(window.export_start_ns)}, ${seconds(window.export_end_ns)}) s（前后各最多 200ms，受原 Trace 边界限制）。`;
            section.appendChild(detail);
          }
        }
        const frameLinks=document.createElement('ul');
        for(const member of members){
          const target=member.target_frame;
          const card=findReportFrame(target.report_frame_keys||[target.observation_id],'target',scope);
          const label=investigationPairLabel(member,Boolean(REPORT_DATA.report_layout?.has_baseline));
          const entry=document.createElement('li');
          if(card){
            const link=document.createElement('button');
            link.type='button';
            link.className='pager-btn';
            link.textContent='查看'+label;
            link.addEventListener('click',()=>{
              dialog.close();
              focusReportFrame(card.frame_key,Boolean(operationSummaryReturn),card,'target');
            });
            entry.appendChild(link);
          }else{
            entry.textContent=label+'（报告未保存目标帧卡）';
          }
          frameLinks.appendChild(entry);
        }
        section.appendChild(frameLinks);
        if(result.source_identity_note){
          const note=document.createElement('p');
          note.textContent=result.source_identity_note;
          section.appendChild(note);
        }
        if(result.matching_review&&result.matching_review.review_origin!=='native_saved'&&!interval){
          const matching=document.createElement('p');
          const decision=({retain:'保留原匹配',reference_only:'仅作参考',no_correspondence:'无对应帧',insufficient:'匹配未确认',target_only:'单版本，不适用基线匹配'})[result.matching_review.decision]||'匹配未确认';
          matching.textContent=`匹配复核：${decision}。${result.matching_review.reason||''}`;
          section.appendChild(matching);
        }
        // Render stored original prose; never execute agent markup in the report.
        if(hasDocument){
          const iframe=document.createElement('iframe');
          iframe.setAttribute('sandbox','');
          iframe.title=interval?'Codrax Trace 区间分析结论':'帧对比分析结论';
          if(result.answer_html){
            iframe.srcdoc=codraxReportDocument(result.answer_html);
            section.appendChild(iframe);
          }else{
            const details=document.createElement('details');
            const summary=document.createElement('summary');
            summary.textContent='Codrax 原始调查';
            details.appendChild(summary);
            let requested=false;
            details.addEventListener('toggle',()=>{
              if(!details.open||requested)return;
              requested=true;
              const loading=document.createElement('p');
              loading.setAttribute('role','status');
              loading.textContent='正在加载原始报告…';
              details.appendChild(loading);
              deliverCodraxDocument(result,html=>{
                iframe.srcdoc=html;
                loading.replaceWith(iframe);
              },error=>{loading.textContent='无法打开原始报告：'+error;});
            });
            section.appendChild(details);
          }
        }else{
          const answer=document.createElement('pre');
          answer.textContent=result.answer_markdown?codraxReportMarkdown(result.answer_markdown):
            generation.active?'结论生成中。':result.error||'未取得有效分析结论。';
          section.appendChild(answer);
        }
        if(result.error&&!generation.active&&(hasDocument||result.answer_markdown)){
          const failure=document.createElement('p');failure.textContent=result.error;section.appendChild(failure);
        }
        body.appendChild(section);
      }
      dialog.showModal();
    });
    close.addEventListener('click',()=>dialog.close());
    dialog.addEventListener('close',()=>body.replaceChildren());
    dialog.addEventListener('click',event=>{if(event.target===dialog)dialog.close();});
  }
  initFrameComparison();

  function initPageDistribution(){
    const body=document.getElementById('pageDistributionRows');
    const pager=document.getElementById('pageDistributionPager');
    if(!body||!pager)return;
    const rows=[...body.querySelectorAll('tr')];
    const pageSize=5,totalPages=Math.max(1,Math.ceil(rows.length/pageSize));
    let page=1;
    function render(){
      rows.forEach((row,index)=>{row.hidden=index<(page-1)*pageSize||index>=page*pageSize;});
      pager.innerHTML=`<span class="muted">共 ${rows.length} 项 · 每页 ${pageSize} 项</span><button type="button" class="pager-btn" data-page-distribution="prev" ${page<=1?'disabled':''}>上一页</button><span class="pager-status">${page} / ${totalPages}</span><button type="button" class="pager-btn" data-page-distribution="next" ${page>=totalPages?'disabled':''}>下一页</button>`;
      pager.querySelector('[data-page-distribution="prev"]').addEventListener('click',()=>{if(page>1){page--;render();}});
      pager.querySelector('[data-page-distribution="next"]').addEventListener('click',()=>{if(page<totalPages){page++;render();}});
    }
    render();
  }
  initPageDistribution();

  // Frame page
  const frame=(REPORT_DATA.frame||{}),targetItems=frame.items||[];
  const independentByFrame=new Map();
  for(const row of ov.operation_comparison?.rows||[]){
    for(const sample of row.operation_evidence?.independent_comparisons||[]){
      const key=frameComparisonKey({observation_id:sample.target_frame},row);
      if(!independentByFrame.has(key))independentByFrame.set(key,[]);
      independentByFrame.get(key).push(sample);
    }
  }
  if(independentByFrame.size)for(const item of targetItems){
    const samples=independentByFrame.get(frameComparisonKey(item));
    if(samples)item.independent_samples=samples;
  }
  let items=targetItems;
  const frSide=document.getElementById('frViewSide');
  const frMechanism=document.getElementById('frFilterMechanism');
  const frRadar=document.getElementById('frFilterRadarType');
  const fra=document.getElementById("frFilterApplication"),frc=document.getElementById("frFilterTestCase"),
        fro=document.getElementById("frFilterAtomicOperation"),frr=document.getElementById("frFilterRootCause"),
        frm=document.getElementById("frFilterMatchStatus"),frb=document.getElementById("frFilterBaselineStatus"),frs=document.getElementById("frSearch"),
        frsort=document.getElementById("frameSort"),frlist=document.getElementById("frameList"),
        frcount=document.getElementById("frameResultCount");
  const targetMatchFilter=document.getElementById('frFilterTargetMatchStatus');
  const targetStatusFilter=document.getElementById('frFilterTargetStatus');
  const frPickers=[fra,frc,fro,frr,frMechanism,frRadar,frm,frb,targetMatchFilter,targetStatusFilter].filter(Boolean);
  frPickers.filter(select=>select.multiple).forEach(bindFramePicker);
  if(frPickers.some(select=>select.multiple))document.addEventListener('click',event=>{
    const picker=document.querySelector('.frame-filter-picker[open]');
    if(picker&&!picker.contains(event.target))picker.open=false;
  });
  const frEvidence=document.getElementById('frTraceEvidenceOnly');
  const frCodrax=document.getElementById('frCodraxAnalysisOnly');
  const frDurationMetric=document.getElementById('frDurationMetric');
  const frDurationMin=document.getElementById('frDurationMin');
  const frDurationMax=document.getElementById('frDurationMax');
  const frDurationError=document.getElementById('frDurationError');
  const codraxCount=document.getElementById('frCodraxAnalysisCount');
  if(codraxCount)codraxCount.textContent=items.filter(frameHasCodraxAnalysis).length;
  let framePage=1;
  let filteredFrames=[];
  const drawingPeers=new Map();
  const drawingLanes=new Map();
  const drawingTargetFrames=new Map(targetItems.map(card=>[card.frame_key,card.target]));
  const drawingBaselineFrames=new Map((frame.baseline_items||[]).map(card=>[card.frame_key,card.target]));
  // Older reports only indexed baseline drops on the shared operation chart.
  // Recover a pair only when its saved reciprocal observation agrees.
  if(frame.baseline_items?.some(card=>card.comparison_direction==='baseline_to_target'&&!card.drawing_timeline)){
    const locations=new Map();
    for(const [series_id,lane] of Object.entries(frame.drawing_series||{})){
      for(const [stamp,key] of Object.entries(lane.baseline_jank_cards||{})){
        locations.set(key,locations.has(key)?null:{series_id,positions:[null,Number(stamp)]});
      }
    }
    const pairs=new Map();
    for(const card of targetItems){
      const link=card.drawing_timeline;
      if(!link||!hasFrameMatch(card)||card.baseline?.frame_status!=='jank')continue;
      const key=frame.drawing_series[link.series_id]?.baseline_jank_cards?.[link.positions[1]];
      if(key)pairs.set(key,pairs.has(key)?null:card);
    }
    for(const card of frame.baseline_items){
      if(card.comparison_direction!=='baseline_to_target'||card.drawing_timeline)continue;
      const link=locations.get(card.frame_key);
      if(!link)continue;
      if(!hasFrameMatch(card))card.drawing_timeline=link;
      else{
        const pair=pairs.get(card.frame_key);
        const thread=pair?.baseline_match?.target_thread_identity;
        if(thread&&card.baseline?.frame_status==='jank'&&thread.source_id===card.baseline.source_id&&
           thread.thread_id===card.baseline.thread_id&&pair.target.vsync_id===card.baseline.vsync_id&&
           pair.baseline.vsync_id===card.target.vsync_id)card.drawing_timeline=pair.drawing_timeline;
      }
    }
  }
  for(const cards of [targetItems,frame.baseline_items||[]])for(const card of cards){
    const id=card.drawing_timeline?.series_id;
    if(!id)continue;
    const key=card.comparison_direction==='baseline_to_target'?'reverse:'+id:id;
    if(!drawingPeers.has(key))drawingPeers.set(key,[]);
    drawingPeers.get(key).push(card);
  }
  let visibleFrames=[];
  const feedbackParams=globalThis.location?.search && globalThis.parent!==globalThis
    ? new URLSearchParams(location.search) : null;
  const feedbackLoad=feedbackParams?.get('feedback')==='1' && feedbackParams.get('load_id');
  const FRAME_PAGE_SIZE=20;
  if(frEvidence)frEvidence.checked=Boolean(frame.evidence_preview_only);
  const evidenceCount=document.getElementById('frTraceEvidenceCount');
  if(evidenceCount)evidenceCount.textContent=items.filter(i=>i.trace_evidence).length;

  const defaultTargetSort=frame.overview?.comparison_enabled?'duration_diff_desc':'target_duration_desc';
  const frameSorts={target:defaultTargetSort,baseline:'target_duration_desc'};
  const durationFilters={};
  let currentSide='target';

  function switchFrameSide(side,{keepFilters=false}={}){
    focusedReportFrame=null;
    const frameSide=side==='baseline'?'baseline':'target';
    const baseline=frameSide==='baseline';
    if(frSide)frSide.value=frameSide;
    items=baseline?(frame.baseline_items||[]):targetItems;
    for(const select of frPickers){
      if(select.multiple){
        const picker=select.closest('.frame-filter-picker');
        picker.open=false;
        picker.querySelector('input[type="search"]').value='';
      }
      if(!keepFilters)setFrameSelection(select,[]);
    }
    if(!keepFilters){
      if(frs)frs.value='';
      if(frr)delete frr.overviewFirstConclusionRoot;
      frameSorts.target=defaultTargetSort;
      frameSorts.baseline='target_duration_desc';
      delete durationFilters.target;
      delete durationFilters.baseline;
      if(frDurationMetric){
        frDurationMetric.value='current';
        frDurationMin.value=frDurationMax.value='';
      }
    }else if(frameSide!==currentSide){
      frameSorts[currentSide]=frsort.value;
      if(frDurationMetric){
        const filter=[frDurationMetric.value,frDurationMin.value,frDurationMax.value];
        const saved=durationFilters[frameSide];
        // Current-frame bounds are shared. A signed difference belongs to its direction.
        if(filter[0]!=='current'||saved&&saved[0]!=='current'){
          durationFilters[currentSide]=filter;
          [frDurationMetric.value,frDurationMin.value,frDurationMax.value]=saved||['current','',''];
        }
      }
    }
    currentSide=frameSide;
    if(frsort)frsort.value=frameSorts[frameSide];
    const peerDuration=frDurationMetric?.querySelector('[value="baseline"]');
    const deltaDuration=frDurationMetric?.querySelector('[value="difference"]');
    if(peerDuration)peerDuration.textContent=baseline?'配对目标帧时长':'配对基线帧时长';
    if(deltaDuration)deltaDuration.textContent=baseline?'帧时长差值（基线 − 目标）':'帧时长差值（目标 − 基线）';
    document.querySelectorAll('[data-target-frame-only]').forEach(el=>{el.hidden=baseline;el.disabled=baseline;});
    document.querySelectorAll('[data-baseline-frame-only]').forEach(el=>{el.hidden=!baseline;});
    const durationOption=frsort?.querySelector('[value="target_duration_desc"]');
    if(durationOption)durationOption.textContent=baseline?'基线帧时长 ↓':'目标帧时长 ↓';
    const label=document.getElementById('frameViewCountLabel'),count=document.getElementById('frameViewCount');
    if(label)label.textContent=baseline?'可展示 UI 基线帧':'可展示 UI 目标帧';
    if(count)count.textContent=baseline&&!frame.baseline_items_available?'不可用':items.length;
    const counts={matched:0,unmatched:0,excluded:0};
    if(baseline){
      for(const item of items){
        if(hasFrameMatch(item))counts.matched+=item.frame_count??1;
        else if(item.baseline_match?.comparison_exclusion)counts.excluded+=item.frame_count??1;
        else if(!item.baseline_match?.not_applicable)counts.unmatched+=item.frame_count??1;
      }
    }
    const excluded=document.getElementById('baselineExcludedCount');
    if(excluded){
      excluded.hidden=!counts.excluded;
      excluded.textContent=counts.excluded+' 帧不参与匹配';
    }
    const total=counts.matched+counts.unmatched;
    const available=frame.baseline_items_available&&(!items.length||total>0||counts.excluded>0);
    document.querySelectorAll('[data-baseline-match]').forEach(card=>{
      card.hidden=!baseline;
      if(!baseline)return;
      const value=counts[card.dataset.baselineMatch];
      card.querySelector('.metric-value').textContent=available?value:'不可用';
      card.querySelector('.metric-footnote').textContent=!available?'':counts.excluded&&!total?'无可比帧':(total?value/total*100:0).toFixed(1)+'%';
    });
    const observed=document.getElementById('frameObservedCount');
    if(observed){
      const count=baseline?REPORT_DATA.overview?.version_comparison?.baseline_frame_count:frame.overview?.observed_jank_count;
      observed.hidden=count==null;
      if(count!=null)observed.textContent='检测记录 '+count+' 帧';
    }
    if(evidenceCount)evidenceCount.textContent=items.filter(i=>i.trace_evidence).length;
    if(codraxCount)codraxCount.textContent=items.filter(frameHasCodraxAnalysis).length;
    cascadeFrame();
  }

  function cascadeFrame(){
    if(!fra) return;
    let rows=items;
    for(const [select,key] of [[fra,'app_name'],[frc,'test_scene_name'],[fro,'atom_scene_operation']]){
      // Keep active filters removable even when the intersection is empty.
      const current=selectedFrameValues(select);
      const values=uniq(rows.map(row=>row[key]).concat(current));
      if(select===fro){
        const ordinal=name=>Number(/(\d+)\s*、/.exec(name)?.[1]??Number.MAX_SAFE_INTEGER);
        values.sort((a,b)=>ordinal(a)-ordinal(b));
      }
      setOptions(select,values,current);
      const selected=new Set(current);
      if(selected.size)rows=rows.filter(row=>selected.has(row[key]));
    }
    const roots=selectedFrameValues(frr);
    setOptions(frr,uniq(rows.map(getFrameFirstConclusion).concat(roots)),roots,40);
  }
  function durationDiff(i){
    if(framePairAttribution(i)?.status==='new_frame')return i.target.frame_duration_ms;
    if(!hasFrameMatch(i)||!i.baseline) return -Infinity;
    const t=Number(i.target?.frame_duration_ms),b=Number(i.baseline?.frame_duration_ms);
    return Number.isFinite(t)&&Number.isFinite(b)?t-b:-Infinity;
  }
  function frameDurationMetric(item,metric){
    const current=item.target?.frame_duration_ms;
    if(metric==='current')return current;
    const candidates=item.operation_frame_match?.candidates;
    if(metric!=='baseline'&&framePairAttribution(item)?.status==='new_frame')return current;
    if(!hasFrameMatch(item)||candidates?.length>1)return null;
    const baseline=(item.baseline||(candidates?.length===1?candidateDetails(item).baseline:null))?.frame_duration_ms;
    if(metric==='baseline')return baseline;
    // Measurements are projected from integer nanoseconds. Preserve inclusive decimal bounds.
    return Number.isFinite(current)&&Number.isFinite(baseline)
      ? (Math.round(current*1e6)-Math.round(baseline*1e6))/1e6 : null;
  }
  function frameCauseUnresolved(item){
    if(item.baseline_match?.matched&&item.difference_investigation?.attribution)
      return !item.difference_investigation.attribution.matched_rank;
    const placeholders=new Set(['原因未明确','原因未明','根因未明确','原因待确认','长帧原因待确认','帧间隔原因待确认','Fence关联帧原因待确认']);
    if(!(item.conclusion_mode==='difference'&&item.difference_results?.length)&&
       item.target?.frame_local_observation?.domain==='frame_local_absolute'){
      const title=item.target.frame_local_observation.root_cause;
      if(title)return placeholders.has(String(title).trim());
    }
    const results=item.conclusion_mode==='difference' && item.difference_results?.length
      ? item.difference_results : item.target?.analysis_results || [];
    const titles=results.map(row=>row.root_cause).filter(Boolean);
    if(!titles.length && item.target?.root_cause)titles.push(item.target.root_cause);
    return !titles.length || titles.every(title=>placeholders.has(String(title).trim()));
  }
  function compareReportFrames(a,b,order){
    const unresolved=Number(frameCauseUnresolved(a))-Number(frameCauseUnresolved(b));
    if(unresolved)return unresolved;
    if(order==='target_duration_desc')return Number(b.target?.frame_duration_ms||-Infinity)-Number(a.target?.frame_duration_ms||-Infinity);
    if(order==='match_score_desc')return Number(b.baseline_match?.score||-Infinity)-Number(a.baseline_match?.score||-Infinity);
    return durationDiff(b)-durationDiff(a);
  }
  function kv(label,value){
    if(value===null||value===undefined||value==="")return"";
    return `<div><div class="kv-label">${esc(label)}</div><div class="kv-value">${esc(value)}</div></div>`;
  }
      
  function schedulerStateList(states){
    if(!states?.length) return "";

    return `
      <div class="scheduler-section">
        <div class="scheduler-section-title">调度状态</div>
        <div class="scheduler-state-list">
          ${states.map(s=>`
            <div class="scheduler-state-row ${s?.degraded ? "scheduler-state-row-degraded" : ""}">
              <span class="scheduler-state-name">${esc(s?.name || "-")}</span>
              <div class="scheduler-state-value-wrap">
                <strong class="scheduler-state-value">${esc(s?.value ?? "-")}${s?.unit ? ` ${esc(s.unit)}` : ""}</strong>
                ${s?.degraded ? `<span class="degrade-badge">劣化</span>` : ""}
              </div>
            </div>
          `).join("")}
        </div>
      </div>
    `;
  }



function schedulerMetrics(data){
    const participants=Array.isArray(data?.scheduler_threads) ? data.scheduler_threads : null;
    const harmony=['harmony','openharmony'].includes(data?.platform);
    const labels={main:'主线程',render:'渲染线程',rs_main:'RS 主线程',rs_render:'RS 渲染线程',composition:'CompThread'};
    const threads=(participants || [
      {role:'main',available:data?.scheduler_accounting!=='joint_thread_time',metrics:data?.scheduler_accounting==='joint_thread_time'?[]:data?.metrics || []},
      {role:'render',available:false,metrics:[]}]).filter(thread=>!harmony||thread.role!=='render').map(thread=>({
        label:labels[thread.role]||'主线程',id:thread.thread_id,
        metrics:new Map((thread.available?thread.metrics||[]:[]).map(metric=>[metric.name,metric]))
      }));
    const states=[...new Set(threads.flatMap(thread=>[...thread.metrics.keys()]))];
    if(!states.length)return '<p class="frame-scheduler-empty">暂无调度数据</p>';

    const value=metric=>`${esc(metric.value)}${esc(metric.unit||'')}${metric.degraded?' <span class="degrade-badge">劣化</span>':''}`;
    return `<details><summary>完整线程状态</summary><div class="frame-scheduler-table-wrap"><table class="frame-scheduler-table">
        <thead><tr><th scope="col">状态</th>${threads.map(thread=>`<th scope="col">${esc(thread.label)}${thread.id!=null?`<small>TID ${esc(thread.id)}</small>`:''}${!thread.metrics.size?'<small>暂无调度数据</small>':''}</th>`).join('')}</tr></thead>
        <tbody>${states.map(state=>`<tr><th scope="row">${esc(state)}</th>${threads.map(thread=>{
          const metric=thread.metrics.get(state);
          return `<td>${metric?.value!=null?value(metric):'—'}</td>`;
        }).join('')}</tr>`).join('')}</tbody>
      </table></div></details>`;
  }

// BEGIN SHARED FRAME PROJECTION
function frameAttributionRows(frame,delta=false,fullLedger=false,newFrame=false,qualified=null){
    const [own,peer]=frame?.comparison_direction==='baseline_to_target'?['基线','目标']:['目标','基线'];
    const key=delta?'frame_attribution_difference':'frame_attribution';
    const data=frame?.[key]||frame?.frame_information?.[key];
    if(!data?.totals_us||!data.breakdown_us||(delta&&data.status!=='measured'))return null;
    const cut=data.trace_truncation;
    // Older ledgers include the capture gap in missing state time.
    if(cut&&data.totals_us.trace_truncated==null&&!fullLedger)
      return [{...cut,levels:[cut.root_cause],attribution_group:cut.root_cause_id,impact_us:null}];
    const labels={...frameCostLabels(),
      main:'主线程',render:'渲染线程',ipa_limit:'IPA 限频',thermal_limit:'温控频率上限限制',other_limit:'限频',
      frequency_ramp:'提频慢',sustained_low:'持续低频运行',other_frequency:'其他频率损失',
      cluster:'核簇供给损失',lower_capacity:'其他核簇供给损失',
      priority_insufficient:'优先级不足',priority_inversion:'优先级反转',preempted:'被抢占后等待',wake_queue:'唤醒后排队',
      other_ready:'CPU调度延迟',unknown_priority:'优先级未知',io_wait:'IO阻塞',active_sleep:'主动休眠',
      wakeup_unobserved:'未观测到下层唤醒',
      running_unscaled:'运行算力未知',missing:'缺少状态',
      common_parent:'共同父级',running:'Running 耗时',ready:'Runnable 耗时',cycle:'依赖环',ambiguous:'依赖有歧义',
      measure:'测量',layout:'布局',build:'构建',upload:'上传',record:'录制',command:'命令',composition:'合成',
      submit:'提交',draw:'绘制',other:'其他阶段',unmarked:'未标记执行',
      higher_capacity_busy:'高算力核被占用',migration_opportunity:'未迁大核',
      unexpanded:'未展开',truncated:'遍历截断',handoff:'线程交接',d:'不可中断等待',unknown:'状态未知'};
    const measured=t=>(t/1000).toFixed(3)+' ms';
    const comparisonText=change=>(change.baseline_us===0&&change.target_us>0?'新增问题，':'')+
      peer+' '+measured(change.baseline_us)+' → '+own+' '+measured(change.target_us);
    const duration=t=>(delta&&t>0?'+':'')+measured(t);
    const partLabel=key=>{
      const name=key.replace(/^blocker_/,'');
      return labels[name]||name;
    };
    const sources=(frame.analysis_results||[]).filter(row=>!row.state_supplement&&row.root_cause&&row.analysis_context!=='pre_frame');
    const isDependency=row=>row.root_cause_scope==='blocking_dependency'||row.root_cause_id?.startsWith('blocker_')||
      ['wakeup_dependency','d_wakeup_dependency'].includes(row.investigation_parent?.family)||row.root_cause_id?.startsWith('d_wakeup_dependency_');
    const direct=sources.filter(row=>!isDependency(row));
    const byId=id=>direct.find(row=>row.root_cause_id===id);
    const rows=[];
    // Android View phases and RecyclerView.Adapter callbacks. Match exact
    // producer names only. Other markers retain their Trace spelling.
    const viewTerms=new Map([['measure','测量'],['layout','布局'],['draw','绘制'],
      ['RV CreateView','创建 ViewHolder'],['RV OnBindView','绑定 ViewHolder']]);

    const memberText=(members,side)=>members?.length?side+'成员 '+members.map(m=>
      m.thread_name+'（TID '+m.thread_id+'） '+measured(m.impact_us)).join('、'):'';
    const supplyFamilies={ipa_limit:'限频',thermal_limit:'限频',other_limit:'限频',
      frequency_ramp:'提频慢',cluster:'供给不足',sustained_low:'供给不足',other_frequency:'供给不足',
      preempted:'CPU调度延迟',wake_queue:'CPU调度延迟',other_ready:'CPU调度延迟'};
    const supplyIds={'限频':'resource_frequency_cap','提频慢':'frequency_ramp_delay','CPU调度延迟':'cpu_scheduling_delay','供给不足':'cpu_supply'};
    const subtypes=new Set(['ipa_limit','thermal_limit','preempted','wake_queue']);
    const unified=data.revision>=4;
    const dispatch=['priority_insufficient','cpu_competition','affinity_wait','idle_wait','cpu_quota','ready_unknown','unknown_priority'];
    if(unified){
      Object.assign(labels,{power_limit:'功耗限制',other_limit:'限频来源待确认',frequency_unknown:'原因待确认',
        lower_capacity:'原因待确认',affinity_capacity:'CPU亲和性限制',cpu_competition:'CPU竞争',
        affinity_wait:'CPU亲和性限制',idle_wait:'空闲CPU未调度',cpu_quota:'CPU配额限制',
        ready_unknown:'原因待确认',unknown_priority:'原因待确认'});
      for(const key of dispatch)supplyFamilies[key]='CPU调度延迟';
      Object.assign(supplyFamilies,{other_limit:'限频',power_limit:'限频',frequency_unknown:'供给不足',cluster:'核簇供给不足'});
      supplyFamilies.lower_capacity='核簇供给不足';
      for(const key of [...dispatch,'other_limit','power_limit','frequency_unknown','lower_capacity'])subtypes.add(key);
    }
    for(const [group,total] of Object.entries(data.totals_us)){
      if(group==='trace_truncated'){
        const evidence='帧证据不完整。'+cut.evidence;
        rows.push({...cut,levels:[cut.root_cause],attribution_group:group,impact_us:total,
          evidence,details:evidence,traceBinding:{part:'missing'}});
        continue;
      }
      let parts=Object.entries(data.breakdown_us[group]||{}).filter(([,time])=>time);
      const loadRows=ledger=>((delta?ledger.function_changes:ledger.functions)||[]).flatMap(fn=>{
        if(!fn.load_parts)return [fn];
        // The native split is a partition. A member and its family never compete twice.
        return fn.load_parts.map(part=>{
          const keys=new Set(part.remaining_members||[part.name]);
          const child={...fn,...part,group_name:fn.name,raw_name:part.name,source_line:undefined,
            member_contributions:part.member_contributions,baseline_member_contributions:part.baseline_member_contributions,
            count_delta_us:undefined,mean_delta_us:undefined,trace_points_us:undefined,
            target_trace_points_us:undefined,baseline_trace_points_us:undefined};
          for(const side of delta?['target_','baseline_']:['']){
            child[side+'load_members']=fn[side+'load_members']?.filter(m=>keys.has(m.name));
            child[side+'object_members']=fn[side+'object_members']?.filter(m=>keys.has(m.parent_member));
            child[side+'build_items']=fn[side+'build_items']?.filter(m=>keys.has('构建'+m.component+'组件'));
          }
          if(fn.execution_member_names){
            for(const field of ['execution_windows_us','execution_call_indices'])
              child[field]=fn[field].filter((_,i)=>keys.has(fn.execution_member_names[i]));
          }
          return child;
        });
      });
      const functions=group==='load'?loadRows(data):[];
      const locks=group==='lock'?(delta?data.lock_changes:data.lock_groups):null;
      const clusters=group==='supply'?Object.entries(data.cluster_us||{}):[];
      if(!total&&!parts.length&&!functions.length&&!locks?.length&&!clusters.length&&!data.wait_rows?.[group]?.length)continue;
      if(clusters.length&&!parts.some(([key])=>key==='cluster'))parts.push(['cluster',0]);
      const category=cut&&group==='unresolved'?'未归因时段':group==='d'?'D 状态阻塞':labels[group]||group;
      const waiting=group==='sleep'||group==='d'||group==='lock'||group==='io';
      const heading=waiting?'同步等待':group==='load'?'高负载':category;
      const evidence=[];
      const context=group==='sleep'?direct.filter(r=>['sleep_dependency','synchronous_wait','gc_completion_wait'].includes(r.root_cause_id)):[];
      let newPart=false,traceBinding={};
      const add=(us,levels,details='',supplement=false,source=null,parent=context.length===1?context[0]:null,extra)=>{
        if(!us)return;
        const issue=runtimeIssue(extra?.wait_specialty||traceBinding.fn?.specialty);
        const {worker,workerFn,workerRemainder}=traceBinding;
        const representative=workerFn||workerRemainder||worker;
        const path=issue||[heading,...levels.map(level=>{
          // Normalize function names without stripping a real worker ordinal.
          if(worker?.worker_business){
            const parent=worker.display_thread_name||worker.thread_name;
            const marker='被'+parent+'阻塞';
            if(level.includes(marker)){
              const name=representative.display_thread_name||parent;
              const [owner,reason]=level.split(marker);
              return owner+'被'+name+'阻塞'+frameTitleText(reason);
            }
          }
          return frameTitleText(level)||'已记录活动';
        })];
        if(representative?.representative_tid!=null){
          const basis={increase:'本项增量',target:own+'侧本项贡献',single:'本项贡献'}[representative.representative_basis];
          details+='，代表线程 TID '+representative.representative_tid+'，'+basis+' '+measured(representative.representative_us);
        }
        if(issue)details=[levels[0],details].filter(Boolean).join('，');
        if(!issue&&group==='load'&&levels.length&&extra?.root_cause_id!=='unknown_cpu_execution'){
          path[1]=path[1].replace(/(?:高负载|占用关键帧|耗时)$/,'').trimEnd()||path[1];
        }
        if(waiting)details=[category,details].filter(Boolean).join('，');
        rows.push({root_cause:path.join('·'),levels:path,impact_us:us,details,source,parent,
          attribution_group:group,traceBinding,newIssue:delta&&(newPart||frame.baselineLedger?.totals_us?.[group]===0),state_supplement:supplement||group==='unresolved',...extra});
      };
      if(locks?.length||(delta&&locks&&!total)){
        // A lock row replaces its entire share of the lock ledger. The worker
        // explains that row, and never receives a second share of frame time.
        const savedLocks=direct.flatMap(row=>[row,...(row.merged_explanations||[])]).filter(row=>row.lock_group);
        for(const lock of locks){
          traceBinding={lock};
          const [kind,key]=lock.lock_group;
          const matches=savedLocks.filter(row=>row.lock_group[0]===kind&&row.lock_group[1]===key&&
            (row.thread_id==null||row.thread_id===lock.thread_id));
          const saved=matches.length===1?matches[0]:null;
          const base=saved?.root_cause?.split('，')[0]||lock.title;
          const worker=lock.leader;
          const name=worker?.title?base+'，'+worker.title:base;
          const facts=[partLabel(lock.role)+' TID '+lock.thread_id];
          let waitDetails;
        if(delta){
          const peer=data.blocking_evidence?.find(r=>r.group==='lock'&&r.role===lock.role&&
            r.lock_group[0]===kind&&r.lock_group[1]===key);
          facts.push(comparisonText(lock));
            if(peer)waitDetails=[{title:peer.title,text:peer.text.split('。').slice(1).join('。')}];
        }
          if(kind==='java_monitor')facts.push('等待位置 '+key+'（未提供锁对象标识）');
          if(worker){
            const part=worker.mechanism;
            const label=supplyFamilies[part]||partLabel(part);
            if(worker.title)facts.push('其中'+label+' '+measured(lock.parts_us[part]));
            facts.push('最大贡献线程 '+(worker.thread_name||'未知线程')+'（TID '+worker.thread_id+'），累计 '+measured(worker.contribution_us)+
              (worker.title&&worker.mechanism_us!==worker.contribution_us?'，其中'+label+' '+measured(worker.mechanism_us):''));
          }
          add(delta?lock.delta_us:lock.duration_us,[name],facts.join('，'),false,null,saved,
            {newIssue:delta&&lock.baseline_us===0,waitDetails,
             load_worker:worker?.other_functions?.length?worker.thread_name:lock.target_other_functions?.length?'持锁线程':undefined,
             other_functions:worker?.other_functions,target_other_functions:lock.target_other_functions,
             baseline_other_functions:lock.baseline_other_functions,
             // A measured new lock point does not need an inferred owner.
             missingWaitDetail:delta&&data.wait_increases&&!waitDetails&&lock.observed_side!=='target',
             priority_pairs:worker?.priority_pairs,target_priority_pairs:waitDetails?undefined:lock.target_priority_pairs,
             ready_threads:worker?.ready_threads,target_ready_threads:lock.target_ready_threads,
             baseline_ready_threads:lock.baseline_ready_threads,
              baseline_priority_pairs:waitDetails?undefined:lock.baseline_priority_pairs,
              // A lock can have multiple owners. Only the named leader explains this
              // cause. A lock-total delta alone does not identify a blocking thread.
              occupant_groups:worker?.thread_id!=null
                ?lock.occupant_groups?.filter(p=>p.thread_id===worker.thread_id):undefined});
        }
        continue;
      }
      const changes=delta?(data.ranking||[]).filter(row=>row.group===group):[];
      let title=data.display_titles?.[group];
      // Expand every participant before the common frame-wide threshold and TOP.
      // A waiting relationship changes the title and trace binding, never the amount.
      const addLoad=(ledger,functions,worker=null,relation='',contextText='')=>{
        const remaining=worker?{blocker:worker.impact_us}:{...ledger.breakdown_us.load};
        const local=worker?[]:direct;
        const binding=worker?{part:'blocker_load',worker}:{};
        const describe=text=>{
          const work=traceBinding.workerFn||traceBinding.workerRemainder;
          // The pool total covers every function. Use only the members charged to this row.
          if(work?.member_contributions||work?.baseline_member_contributions)
            return [memberText(work.member_contributions,delta?own:''),memberText(work.baseline_member_contributions,peer),
              text].filter(Boolean).join('，');
          return [contextText,text].filter(Boolean).join('，');
        };
        for(const fn of functions){
          if(!delta&&fn.work_wrapper&&(ledger.sparse_work?.[fn.role]||ledger.load_remainders?.[fn.role]?.root_cause_id))continue;
          const us=delta?fn.delta_us:fn.load_us;
          if(!us)continue;
          traceBinding=worker?{...binding,workerFn:fn}:{fn};
          if(fn.frame_entry){
            // Keep the entry's own share in the denominator without turning
            // it into an unknown cause or adding it to any child function.
            add(us,[],partLabel(fn.role),false,null,null,{frame_entry:true});
            remaining[fn.role]=(remaining[fn.role]||0)-us;
            continue;
          }
          const name=fn.raw_name||fn.name;
          const tid=frame.scheduler_threads?.find(thread=>thread.role===fn.role||thread.role==='rs_'+fn.role)?.thread_id??
            (fn.role==='main'?frame.thread_id:null);
          const specialty=!fn.load_parts&&fn.specialty&&local.find(row=>row.root_cause_id===fn.specialty&&
            (tid==null||row.thread_id==null||row.thread_id===tid));
          const original=specialty||!fn.load_parts&&local.find(row=>{
            if(tid!=null&&row.thread_id!=null&&row.thread_id!==tid)return false;
            if(row.root_cause===fn.display_title)return true;
            if(row.root_cause_id!=='function_load')return false;
            return row.evidence?.startsWith(name+'：')||(!delta&&
              (row.function_detail?.name===name||((fn.specialty||!fn.display_title)&&fn.role==='main'&&frame.function_name===name)));
          });
          // A leaf can explain its enclosing specialty without renaming the entire group.
          const leaf=!delta&&!fn.load_parts&&fn.specialty&&local.find(row=>{
            if(row.root_cause_id!=='function_load'||(tid!=null&&row.thread_id!=null&&tid!==row.thread_id))return false;
            const raw=row.function_detail?.name||(fn.role==='main'&&frame.function_name);
            if(!raw)return false;
            const key=raw.replace(/\d+/g,'<number>');
            const owns=other=>other.role===fn.role&&
              (other.exclusive_leaves_us?.[raw]>0||other.exclusive_leaves_us?.[key]>0);
            return owns(fn)&&!functions.some(other=>other!==fn&&owns(other));
          });
          const marked=local.filter(row=>!delta&&row.work_source_lines?.includes(fn.source_line)&&
            (tid==null||row.thread_id==null||tid===row.thread_id));
          const work=marked.length===1?marked[0]:null;
          const unique=work&&work.work_source_lines.length===1&&fn.calls===1;
          const severalPaths=original&&functions.some(other=>other!==fn&&other.role===fn.role&&
            (other.raw_name||other.name)===name);
          const source=fn.specialty?specialty:severalPaths?null:original||(unique?work:null);
          const points=delta?[fn.target_trace_points_us,fn.baseline_trace_points_us]:[fn.trace_points_us];
          const markers=new Map();
          for(const side of points)for(const [marker,time] of Object.entries(side||{})){
            // Keep the operation in component markers such as [Text][id:36] paint.
            let label=marker;
            if(marker==='H')label=name.replace(/^H:/,'').replace(/\[id:[^\]]*\]/g,'').split(/\[(?:offset|contentRect):/)[0];
            if(marker==='VRI'&&name.startsWith('VRI['))label=name.split('#')[0];
            if(marker==='FrameNode'&&fn.specialty==='oh_ui_render_task_execution')label='RenderTask';
            // A transaction label carries an identity, not a function name.
            if(fn.specialty==='oh_rs_transaction_handling')label=fn.display_title;
            label=loadPointTitle(label.replace(/ [\w.]+:[-\d].*$/,''),fn.display_title);
            if(!label)continue;
            markers.set(label,(markers.get(label)||0)+time);
          }
          const names=[...markers.keys()].sort((a,b)=>markers.get(b)-markers.get(a)||a.localeCompare(b));
          const primary=names[0];
          const term=['measure','layout','draw','android_rv_create','android_rv_bind'].includes(fn.specialty)&&viewTerms.get(primary);
          const point=fn.load_label?.replace(/(?:高负载|占用关键帧|耗时)$/,'')||
            (primary?(term&&names.length===1?term+'（'+primary+'）':primary+(names.length>1?'等':'')):'');
          const cause=point?point+'高负载':loadPointTitle(original?.root_cause||source?.root_cause||fn.display_title||(!worker&&!delta&&fn===functions[0]&&title)||name+'高负载');
          const label=worker?relation+(runtimeIssue(fn.specialty)?.[1]||cause.replace(/(?:高负载|占用关键帧|耗时)$/,''))+'高负载':cause;
          const facts=worker?[]:[partLabel(fn.role)];
          if(delta){
            facts.push((worker?'本项负载 ':'')+comparisonText(fn));
            if(fn.count_delta_us!=null)facts.push('次数影响 '+duration(fn.count_delta_us)+'，单次负载影响 '+duration(fn.mean_delta_us));
          }else{
            if(fn.running_us!=null)facts.push('排他 Running '+measured(fn.running_us));
            facts.push('调用 '+fn.calls+' 次');
          }
          const build=!worker&&!fn.load_parts&&name?.startsWith('H:CustomNode:Build')?byId('harmony_custom_build'):null;
          const comparison=delta&&fn.target_us!=null&&fn.baseline_us!=null?{comparison_tables:[{
            title:'函数负载',rows:[{name:fn.load_label||name,metric:'等效负载',unit:'ms',target:fn.target_us/1000,baseline:fn.baseline_us/1000,delta:us/1000},
              ...(fn.target_calls!=null&&fn.baseline_calls!=null?[{name,metric:'cnt',target:fn.target_calls,
                baseline:fn.baseline_calls,delta:fn.target_calls-fn.baseline_calls}]:[])]
          }]}:null;
          add(us,[label],describe(facts.join('，')),false,source,fn.specialty?(original||leaf||work||build):severalPaths?original:work||build,
            {...comparison,newIssue:delta&&fn.baseline_us===0,trace_point:point,surface_draws:fn.surface_draws,
              build_items:fn.build_items,target_build_items:fn.target_build_items,baseline_build_items:fn.baseline_build_items,
            condition_evidence:fn.condition_evidence,target_condition_evidence:fn.target_condition_evidence,
            baseline_condition_evidence:fn.baseline_condition_evidence,
              target_surface_draws:fn.target_surface_draws,baseline_surface_draws:fn.baseline_surface_draws});
          remaining[fn.role]=(remaining[fn.role]||0)-us;
        }
        for(const [role,left] of Object.entries(remaining)){
          const rest=ledger.load_remainders?.[role];
          traceBinding=worker?{...binding,workerRemainder:rest}:{role};
          const time=(delta?rest?.delta_us:rest?.load_us)??left;
          const observation=(!delta&&ledger.sparse_work?.[role])||rest;
          if(observation?.root_cause_id==='unknown_cpu_execution'){
            const text=delta?(worker?'本项负载 ':'')+comparisonText(rest):observation.evidence||
              '排他 Running '+measured(observation.observed_work_ns/1000)+'，函数覆盖 '+(observation.coverage_ratio*100).toFixed(2)+'%';
            add(time,[relation+observation.title],describe(worker?text:partLabel(role)+'，'+text),false,null,null,
              {root_cause_id:observation.root_cause_id,thread_id:rest?.representative_tid??worker?.thread_id??observation.thread_id,
                newIssue:delta&&rest.baseline_us===0,causal_claim:false});
            continue;
          }
          if(worker){
            add(time,[relation+'原因待确认'],describe(delta?'未对应负载变化':'未标记执行'),true,null,null);
            continue;
          }
          const saved=byId('thread_high_load')||(!data.sparse_work&&!delta&&byId('unknown_cpu_execution'));
          const fallback=!delta&&data.unscaled_running_us?.[role]?partLabel(role)+'高负载':'原因待确认';
          const sparse=delta&&!rest&&frame.targetLedger?.sparse_work?.[role];
          const note=sparse?.root_cause_id==='unknown_cpu_execution'
            ?'等效负载净变化 '+duration(ledger.breakdown_us.load[role])+'，其中已标记函数合计变化 '+
              duration(ledger.breakdown_us.load[role]-left)+'。剩余差额无法定位到具体函数。'+own+'帧函数覆盖率 '+
              (sparse.coverage_ratio*100).toFixed(2)+'%。'
            :delta?'未对应负载变化':'未标记执行';
          add(time,[saved?.root_cause||fallback],partLabel(role)+'，'+note,true,null,saved);
        }
      };
      if(group==='load'&&!parts.some(([key])=>key==='common_parent')){
        addLoad(data,functions);
        continue;
      }
      if(group==='lock'||group==='sleep'||group==='d'){
        for(const change of data.blocker_changes||[])if(change.group===group)
          evidence.push(change.thread_name+' '+change.context+' '+duration(change.delta_us));
      }else if(group==='io'){
        const source=byId('io_blocking');
        const roles=[...new Set((delta?data.io_changes:data.io_details)?.map(io=>partLabel(io.role)))];
        const cause=source?.root_cause||title||frame.ioTitle||(roles.join('、')||'线程')+'IO阻塞';
        for(const io of data.io_details||[]){
          evidence.push((labels[io.role]||io.role)+' '+io.waits+' 段'+(io.longest_complete_us?'，最长 '+measured(io.longest_complete_us):''));

        }
        for(const change of data.io_changes||[])evidence.push(partLabel(change.role)+' 等待 '+change.baseline.waits+' → '+change.target.waits+' 段');
        if(delta&&total>0&&frame.baselineLedger?.totals_us?.io===0)
          evidence.unshift(comparisonText({baseline_us:0,target_us:total}));
        const files=delta?{
          target_io_objects:frame.targetFiles,
          baseline_io_objects:frame.baselineFiles,
          target_io_details:data.io_changes?.map(change=>change.target),
          baseline_io_details:data.io_changes?.map(change=>change.baseline)
        }:{io_details:data.io_details||[]};
        add(total,[cause],evidence.join('，'),false,source,null,files);
        continue;
      }
      const scheduling=[];
      for(const peer of data.preemptors||[])if(peer.entry===group)
        scheduling.push('切入 '+(peer.successor_name||'未知线程')+'（TID '+peer.successor_tid+'），首段重叠 '+measured(peer.direct_overlap_us)+'，就绪等待 '+measured(peer.ready_us));
      for(const peer of data.preemptor_changes||[])if(peer.entry===group)
        scheduling.push('切入 '+peer.target.process_name+' / '+peer.target.thread_name+'（TID '+peer.baseline.thread_id+' → '+peer.target.thread_id+'），首段重叠变化 '+duration(peer.delta_us));
      const ioKeys=['long_io','frequent_small_io','other_short_io','unknown_length_io','io_wait'];
      const ioParts=parts.filter(([key])=>key.startsWith('blocker_')&&ioKeys.includes(key.slice(8)));
      if(ioParts.length){
        parts=parts.filter(part=>!ioParts.includes(part));
        parts.push(['blocker_io_wait',ioParts.reduce((sum,[,us])=>sum+us,0)]);
      }
      const projected=data.wait_rows?.[group];
      if(projected&&(!fullLedger||!parts.some(([key])=>key==='common_parent'))){
        // Rank measured workers on their own deltas. Only the full ledger
        // uses the rolled-up net wait, which includes offsetting changes.
        const original=parts.filter(([key])=>key.startsWith('blocker_')).reduce((s,[,us])=>s+us,0);
        parts=parts.filter(([key])=>!key.startsWith('blocker_')&&(fullLedger||key!=='common_parent'));
        const residual=original-projected.reduce((s,r)=>s+r.impact_us,0);
        if(fullLedger&&residual)parts.push(['unresolved',residual]);
        for(const row of projected)if(row.impact_us||row.function_changes?.length)parts.push([row.part,row.impact_us,row]);
      }
      for(const [name,time,workerRow] of parts){
        traceBinding={part:name,worker:workerRow};
        const change=changes.find(row=>row.part===name);
        newPart=(workerRow||change)?.baseline_us===0;
        const label=partLabel(name);
        const facts=evidence.slice();
        let relationTitle,dependency,dependencyParent,loadRelation;
        if(name.startsWith('blocker_')){
          const reason=name.slice(8);
          const workers=workerRow?[workerRow]:(data.entry_blockers?.[group]||[]);
          let contributor,contribution=0;
          if(workerRow){contributor=workerRow;contribution=time;}
          else for(const worker of workers){
            const us=reason==='io_wait'?ioKeys.reduce((sum,key)=>sum+(worker.parts_us?.[key]||0),0):worker.parts_us?.[reason];
            if(us>contribution){contributor=worker;contribution=us;}
          }
          if(contributor){
            const worker=contributor.thread_name||(workerRow?.thread_id!=null?'TID '+workerRow.thread_id:'');
            // A member's saved cause cannot replace evidence for the whole group.
            const pooled=contributor.members||contributor.baseline_members||contributor.business_grouped||
              contributor.worker_key&&contributor.worker_key===contributor.display_thread_name;
            const rawRelation='被'+worker+'阻塞';
            const related=pooled?[]:sources.filter(row=>isDependency(row)&&
              (row.root_cause_thread_id==null||row.root_cause_thread_id===contributor.thread_id)&&
              row.root_cause.includes(rawRelation));
            const workerId=row=>row.root_cause_id?.replace(/^blocker_/,'');
            dependency=related.find(row=>
              (reason==='load'&&['function_load','thread_high_load'].includes(workerId(row)))||
              (reason==='io_wait'&&workerId(row)==='io_blocking')||
              (reason==='priority_inversion'&&workerId(row)==='priority_inversion'));
            if(supplyFamilies[reason])
              dependencyParent=related.find(row=>workerId(row)===supplyIds[supplyFamilies[reason]]);
            if(supplyFamilies[reason])
              dependencyParent||=related.find(row=>workerId(row)==='cpu_supply');
            const saved=dependency||dependencyParent;
            const original=!workerRow&&contributor===workers[0]&&group==='sleep'&&title?.includes('被')?title:'';
            const tids=new Set(data.waits?.filter(wait=>wait.entry===group&&contributor.intervals_us?.some(
              ([l,r])=>l<wait.end_us&&wait.start_us<r)).map(wait=>wait.thread_id));
            const [tid]=tids;
            const owner=tids.size===1&&(data.scheduler_names?.[tid]||
              labels[frame.scheduler_threads?.find(thread=>thread.thread_id===tid)?.role]);
            const waiter=contributor.business_grouped?labels[contributor.role]:contributor.display_waiter||workerRow?.waiter;
            const subject=saved?.root_cause.split(rawRelation)[0]||waiter||owner||labels[workerRow?.role]||'线程';
            if(worker){
              const workerTitle=contributor.display_thread_name||contributor.thread_name||'未知线程';
              const relation='被'+workerTitle+'阻塞';
              if(reason==='load'&&workerRow?.load_remainders?.blocker)
                loadRelation=(waiter||subject)+relation+'，';
              const task=reason==='load'&&(runtimeIssue(contributor.work_specialty)?.[1]||
                contributor.work_label?.replace(/(?:高负载|占用关键帧|耗时)$/,''));
              if(task)relationTitle=(waiter||subject)+relation+'，'+task+'高负载';
              else if(reason==='load'&&(contributor.functions||contributor.function_changes))
                relationTitle=subject+relation+'，'+(workerTitle.endsWith('线程')?workerTitle:workerTitle+'线程')+'高负载';
              else if(reason==='relation_only')relationTitle=subject+relation+'，阻塞线程根因待确认';
              else if(reason==='lower_capacity')relationTitle=subject+relation+'，核簇供给不足';
              else if(saved)relationTitle=saved.root_cause;
              else if(original&&contributor.mechanism===reason&&original.includes('阻塞，')){
                relationTitle=original.replace(/^线程(?=被)/,()=>subject).replace(/^gc_completion_wait(?=被)/,'GC完成等待');
              }else{
                const thread=contributor.business_grouped?'阻塞线程':workerTitle.endsWith('线程')?workerTitle:workerTitle+'线程';
                const cause=reason==='load'?thread+'高负载':reason==='io_wait'?thread+'IO阻塞':
                  ['unexpanded','truncated','unresolved','cycle','ambiguous','handoff','d'].includes(reason)?
                    '阻塞线程根因待确认':supplyFamilies[reason]||label;
                relationTitle=subject+relation+'，'+cause;
              }
            }
            if(group==='d'&&!pooled)dependencyParent=sources.find(r=>r.root_cause_id?.startsWith('d_wakeup_dependency_')&&
              r.thread_id===contributor.thread_id&&(!workerRow?.waiting_thread_id||r.waiting_thread_id===workerRow.waiting_thread_id))||dependencyParent;
            if(workerRow){
              // The mechanism total may also include other workers.
              if(workerRow.members)facts.unshift(memberText(workerRow.members,delta?own:''));
              if(workerRow.baseline_members)facts.push(memberText(workerRow.baseline_members,peer));
              facts.unshift(delta?(loadRelation?(workerRow.members?'成员负载合计 ':'该线程负载合计 '):'')+comparisonText(workerRow):workerRow.members?(workerRow.worker_business||workerRow.worker_key)+'，共 '+workerRow.episodes+' 段':
                (worker||'未知线程')+'（TID '+contributor.thread_id+'），累计自身贡献 '+measured(workerRow.exclusive_us)+'，共 '+workerRow.episodes+' 段');
            }else facts.unshift('本项贡献最大的是 '+(worker||'未知线程')+'（TID '+contributor.thread_id+'），累计 '+
              measured(contribution)+'，共 '+contributor.episodes+' 段');
            if(contributor.responsibility_us!=null)facts.push('责任 '+measured(contributor.responsibility_us)+
              '，转交 '+measured(contributor.delegated_us));
          }
        }
        if(!workerRow&&change?.baseline_us!=null&&change.target_us!=null)
          facts.push(comparisonText(change));
        if(name==='cluster'||name==='blocker_cluster'||['blocker_higher_capacity_busy','blocker_migration_opportunity',
          'blocker_affinity_capacity','blocker_lower_capacity'].includes(name))facts.push('核簇供给损失 '+duration(time));
        if(name==='preempted'||name==='blocker_preempted')facts.push(...scheduling);
        const mechanism=name.replace(/^blocker_/,'');
        if(mechanism==='active_sleep')facts.push('阻塞线程在等待区间内处于 Sleep，未观测到其他线程唤醒它，按调度记录推断为主动休眠');
        if(mechanism==='wakeup_unobserved')facts.push('已确认上层等待和阻塞线程。阻塞线程切出后至再次运行前未观测到唤醒事件，无法区分等待与排队时长，也无法确认主动休眠');
        if(mechanism==='relation_only')facts.push('已确认等待方与阻塞线程的依赖关系。本项只计入尚未由具体原因解释的等待时长，无法确认阻塞线程自身的耗时原因');
        if(['sustained_low','other_frequency','unknown_priority','ready'].includes(mechanism))facts.push(label);
        if(unified&&mechanism==='cpu_competition'&&!data.ready_threads&&!frame.targetLedger?.ready_threads&&
          !workerRow?.ready_threads&&!workerRow?.target_ready_threads&&!workerRow?.baseline_ready_threads){
          facts.push(...scheduling);
          const peers=new Map();
          for(const peer of data.competition_peers||[]){
              if(peer.entry!==group||(workerRow&&!(workerRow.members||[workerRow]).some(m=>m.thread_id===peer.waiter_tid)))continue;
              const id=peer.thread_id;
              if(!peers.has(id))peers.set(id,{...peer,overlap_us:0});
              peers.get(id).overlap_us+=peer.overlap_us;
            }
          for(const peer of [...peers.values()].sort((a,b)=>b.overlap_us-a.overlap_us).slice(0,3))
            facts.push((peer.thread_name||'未知线程')+'（TID '+peer.thread_id+'），就绪期间占用重叠 '+measured(peer.overlap_us));
        }
        if(unified&&mechanism==='frequency_unknown')facts.push('频率损失，缺少有效频率上限记录');
        if(unified&&mechanism==='frequency_ramp')facts.push('实际频率低于有效上限的折算损失');
        if(unified&&['other_limit','thermal_limit','ipa_limit','power_limit'].includes(mechanism))
          facts.push('有效上限低于参考频率的折算损失');
        if(unified&&mechanism==='affinity_wait')facts.push('允许的CPU均忙，范围外存在空闲CPU');
        if(unified&&mechanism==='idle_wait')facts.push('允许范围内观测到空闲CPU，尚未确认调度策略原因');
        const details=facts.join('，');
        if(name==='common_parent'){
          traceBinding={part:name,children:data.wait_rows?.[group]};
          const peer=data.blocking_evidence?.find(r=>r.group===group);
          const children=data.wait_increases?.[group];
          const waitDetails=children||(peer?[{title:peer.title,text:peer.text}]:null);
          const note=children?'下列线程仅列增加项，父项为抵消后的净差。':'';
          add(time,group==='lock'?['锁竞争']:waiting?[category]:[],[details,note].filter(Boolean).join('。'),false,null,null,
            {waitDetails,missingWaitDetail:waiting&&data.wait_increases&&!waitDetails});
        }else if(name==='cluster'&&clusters.length){
          for(const [key,us] of clusters){
            traceBinding={part:key};
            const source=key==='higher_capacity_busy'?byId('cpu_higher_capacity_occupied'):
              key==='migration_opportunity'?byId('cpu_not_migrated_to_higher_capacity'):null;
            const affinity=key==='affinity_capacity'?byId('cpu_affinity_capacity_limit'):null;
            const levels=unified?['核簇供给不足',partLabel(key)]:[source?.root_cause||partLabel(key)];
            const baseline=frame.baselineLedger?.cluster_us;
            newPart=baseline!=null&&!(baseline[key]>0);
            const detail=delta&&us>0&&newPart?comparisonText({baseline_us:0,target_us:us}):'核簇供给损失 '+duration(us);
            add(us,levels,detail,unified&&key==='lower_capacity',source||affinity,byId('cpu_supply'),
              !delta&&key==='higher_capacity_busy'?{occupant_groups:data.occupant_groups||[]}:null);
          }
        }else if(unified&&group==='supply'&&dispatch.includes(name)){
          const source=byId(({priority_insufficient:'priority_insufficiency',affinity_wait:'cpu_affinity_wait',
            cpu_quota:'resource_cpu_quota'})[name]||'cpu_scheduling_delay');
          add(time,['CPU调度延迟',label],details,['ready_unknown','unknown_priority'].includes(name),null,source||byId('cpu_supply'),
            delta?{target_ready_threads:frame.targetLedger?.ready_threads?.[name],
              baseline_ready_threads:frame.baselineLedger?.ready_threads?.[name]}:{ready_threads:data.ready_threads?.[name]});
        }else if(unified&&group==='supply'&&name==='frequency_unknown'){
          add(time,['原因待确认'],details,true,null,byId('cpu_supply'));
        }else if(group==='supply'&&supplyFamilies[name]){
          const family=supplyFamilies[name];
          const saved=byId(supplyIds[family]);
          // Only the exclusive component competes for TOP5. Keep the supply total as evidence.
          const levels=[family==='供给不足'?label:unified?family:saved?.root_cause||family];
          if(subtypes.has(name))levels.push(label);
          const source=name==='frequency_ramp'?saved:name==='thermal_limit'?byId('resource_thermal'):null;
          if(source&&name==='thermal_limit')levels[1]=source.root_cause;
          add(time,levels,details,false,source,saved||byId('cpu_supply'));
        }else if(group==='supply'){
          const source=name==='priority_insufficient'?byId('priority_insufficiency'):null;
          const title=['ready','unknown_priority'].includes(name)?'CPU调度延迟':label;
          add(time,[source?.root_cause||title],details,false,source,byId('cpu_supply'));
        }else if(name.startsWith('blocker_')){
          const reason=name.slice(8);
          if(loadRelation){
            addLoad(workerRow,loadRows(workerRow),workerRow,loadRelation,details);
            continue;
          }
          if(relationTitle){
            const levels=[relationTitle];
            if(unified&&supplyFamilies[reason]&&relationTitle.endsWith('，供给不足')&&supplyFamilies[reason]!=='供给不足')
              levels[0]=relationTitle.slice(0,-4)+supplyFamilies[reason];
            if(subtypes.has(reason)||supplyFamilies[reason]==='供给不足')levels.push(label);
            else if(!unified&&relationTitle.endsWith('，供给不足')&&supplyFamilies[reason])
              levels.push(supplyFamilies[reason]);
            const evidenceFields={};
            if(workerRow){
              for(const prefix of delta?['target_','baseline_']:['']){
                for(const field of ['other_functions','io_objects','occupant_groups','priority_pairs','surface_draws','lifecycle','ready_threads']){
                  const key=prefix+field;
                  if(workerRow[key]?.length)evidenceFields[key]=workerRow[key];
                }
              }
              if(reason==='load')evidenceFields.load_worker=(workerRow.members&&workerRow.display_thread_name)||workerRow.thread_name||'阻塞线程';
              if(!delta&&reason==='io_wait')evidenceFields.io_details??=[];
            }
            add(time,levels,details,false,dependency,dependencyParent,evidenceFields);
          }else if(reason==='load')add(time,['阻塞线程高负载'],details);
          else if(reason==='io_wait')add(time,['阻塞线程IO阻塞'],details);
          else if(['higher_capacity_busy','migration_opportunity','affinity_capacity','lower_capacity'].includes(reason))
            add(time,['阻塞线程核簇供给不足',label],details);
          else if(supplyFamilies[reason]||['priority_inversion','unknown_priority'].includes(reason))
            add(time,['阻塞线程供给不足',label],details);
          else add(time,['阻塞线程根因待确认'],[label,details].filter(Boolean).join('，'),true);
        }else if(waiting&&name.startsWith('wait_')){
          const id=name.slice(5),source=byId(id);
          add(time,[source?.root_cause||data.wait_titles?.[id]||'同步等待原因待确认'],details,false,source,undefined,
            {root_cause_id:id,wait_specialty:id});
        }else if(waiting){
          const saved=context.length===1?context[0]:null;
          add(time,[saved?.root_cause||(group==='d'?'D状态阻塞':'原因待确认')],[label,details].filter(Boolean).join('，'),true,null,saved);
        }else add(time,[],[label,details].filter(Boolean).join('，'),true);
      }
    }
    if(fullLedger)return rows;
    if(!delta&&data.duration_us>0){
      let left=10000;
      for(const row of rows){
        row.share=Math.floor(row.impact_us*10000/data.duration_us);
        left-=row.share;
      }
      const remainder=row=>row.impact_us*10000%data.duration_us;
      for(const row of [...rows].sort((a,b)=>remainder(b)-remainder(a)).slice(0,left))row.share++;
    }
    // Use the net slowdown only when the whole frame got slower.
    // For a faster or unchanged frame, scale local increases to the target frame.
    const differenceBasis=data.duration_us>0?data.duration_us:(data.target_duration_us??frame.targetDurationUs??0);
    const minimum=delta?Math.ceil(differenceBasis/20)
      :data.impact_threshold_us??Math.ceil((data.duration_us||0)/20);
    // Keep the signed ledger through all parent/child reconciliation. Improvements
    // neither fill vacant TOP slots nor suppress unresolved regressions.
    const regression=delta||newFrame;
    const candidates=rows.filter(row=>!row.frame_entry&&!row.missingWaitDetail&&
      !(cut&&row.attribution_group==='unresolved'&&row.traceBinding.part!=='running_unscaled')&&
      (!regression||(!stateOnlyDifference(row)&&row.impact_us>0&&row.impact_us>=minimum)));
    // A pending cause is a fallback for this panel, across all headings.
    // A known limit with an unknown source remains classified.
    const local=frame.frame_local_observation;
    const unscaled=!regression&&candidates.find(row=>row.traceBinding.part==='running_unscaled'&&row.impact_us>=minimum);
    const observed=unscaled&&local?.domain==='frame_local_absolute'&&local.root_cause_id==='unknown_cpu_execution';
    const classified=candidates.filter(row=>{
      // The worker's cause is pending, but its measured share of the parent Sleep is known.
      const {part,worker}=row.traceBinding;
      if(row.attribution_group==='sleep'&&(part==='blocker_relation_only'||(!delta&&part==='blocker_unresolved')))
        return worker?.thread_id>0&&worker.waiting_thread_id>0&&!row.state_supplement;
      return row===unscaled||!/(?:原因|根因)待确认$/.test(row.levels[row.levels.length-1]);
    });
    let eligible=classified.filter(row=>row.impact_us>=minimum||row.attribution_group==='trace_truncated');
    if(!eligible.length&&!regression){
      const pending=candidates.filter(row=>row.impact_us>=minimum).sort((a,b)=>b.impact_us-a.impact_us);
      const threshold='帧长的 5%（'+measured(minimum)+'）';
      const details=[];
      if(pending.length){
        const observations=pending.map(row=>{
          const name=row.levels.slice(0,-1).join('·')||'未归因时段';
          return name+' '+measured(row.impact_us)+(row.details?'（'+row.details+'）':'');
        });
        details.push('以下耗时达到'+threshold+'，但现有证据无法确定具体原因。'+observations.join('、')+'。');
      }
      if(classified.length||(!pending.length&&candidates.length)){
        const small=classified.length?classified:candidates;
        const largest=small.reduce((max,row)=>Math.max(max,row.impact_us),0);
        details.push('候选根因的单项影响均低于'+threshold+'，最大为 '+measured(largest)+'。');
      }
      return [{root_cause:'原因待确认',levels:['原因待确认'],attribution_group:'unresolved',
        impact_us:null,causal_claim:false,evidence:details.join('')||'现有证据不足，无法确定具体原因。'}];
    }
    if(!eligible.length)eligible=candidates;
    // Apply the output policy across threads, after admission and before ranking.
    // Older ledgers carry the same observation on the parent or unscaled row.
    const unknownCpu=row=>row.root_cause_id==='unknown_cpu_execution'||
      (row===unscaled&&observed)||(row.attribution_group==='load'&&row.state_supplement&&
        row.parent?.root_cause_id==='unknown_cpu_execution');
    if(eligible.some(row=>!unknownCpu(row))){
      const basis=delta?differenceBasis:data.duration_us;
      eligible=eligible.filter(row=>!unknownCpu(row)||row.impact_us*5>=basis);
    }
    eligible.sort((a,b)=>b.impact_us-a.impact_us);
    // Rank on the exclusive ledger only. A broader finding supplies context once.
    const shown=new Set();
    const annotated=new Set();
    // Retain the qualifying identities before applying the five-row card limit.
    if(qualified)qualified.push(...eligible);
    // A short capture gap remains visible even after five larger findings.
    return eligible.filter((row,i)=>i<5||row.attribution_group==='trace_truncated').map(candidate=>{
      let {source,parent,...row}=candidate;
      row.amount=duration(row.impact_us)+(row.share==null?'':' · '+(row.share/100).toFixed(2)+'%');
      // Historical ledgers retain the unscaled total without a function split.
      if(candidate===unscaled){
        const title=observed?local.root_cause:'未分解执行';
        return {...row,attribution_group:'load',levels:['高负载',title],root_cause:'高负载·'+title,
          evidence:'影响时长 '+row.amount+'，缺少 CPU 频点，按 Running 原时长计入等效负载。'+(observed?local.evidence:'')};
      }
      row.evidence=row.details;
      if(source&&!shown.has(source)){
        shown.add(source);
        if(source.evidence){
          row.evidence=delta&&row.details.includes('新增问题')?[row.details,source.evidence].join('；'):source.evidence;
        }
        row={...source,...row,report_rank:undefined};
      }
      if(parent&&!shown.has(parent)){
        shown.add(parent);
        if(!row.root_cause_id)row={...parent,...row,report_rank:undefined};
        if(parent.evidence)row.summary_evidence=parent.root_cause+'（汇总证据）：'+parent.evidence;
      }
      row.evidence=['影响时长 '+row.amount,row.evidence].filter(Boolean).join('，');
      const role=row.traceBinding.fn?.role||row.traceBinding.role||
        (row.traceBinding.part?.startsWith('blocker_')?'blocker':null);
      if(role)for(const side of delta?['target','baseline']:['single']){
        const ledger=side==='single'?data:side==='target'?frame.targetLedger:frame.baselineLedger;
        const raw=ledger?.unscaled_running_us?.[role];
        if(raw)row.evidence+='；'+(side==='target'?own+'帧':side==='baseline'?peer+'帧':'本帧')+
          (role==='blocker'?'阻塞线程':partLabel(role))+'共 '+measured(raw)+' 缺少 CPU 频点，按 Running 原时长计入等效负载。';
      }
      for(const side of delta?['target_','baseline_']:['']){
        const prefix=side==='target_'?own+'帧':side==='baseline_'?peer+'帧':'';
        const group=row.attribution_group;
      if(!annotated.has(side+group)){
        annotated.add(side+group);
        const overlaps=group==='load'?data[side+'interrupt_overlap_us']:data[side+'wait_context_us']?.[group];
        // Vector overlaps describe the entire frame. Keep the old absolute
        // admission threshold for that context, never for a signed work delta.
        const threshold=group==='load'?Math.ceil(data[side+'duration_us']/20):1;
        const items=Object.entries(overlaps||{}).filter(([,us])=>us>=threshold).sort((a,b)=>b[1]-a[1]).slice(0,3);
        const notes=[];
        for(const [id,us] of items){
          const label=group==='load'?'IRQ '+id:data.wait_titles?.[id]||id;
          if(row.levels.includes(label)&&!delta&&row.impact_us===us)continue;
          notes.push(label+' '+measured(us));
        }
        if(notes.length)row.evidence+='；'+prefix+(group==='load'?'帧内线程与中断重叠':'同类等待点位覆盖')+
          '（不累加）'+notes.join('、');
      }
      if(row.wait_specialty){
        const stages=(data[side+'linked_stages']||[]).filter(stage=>stage.id===row.wait_specialty);
        if(stages.length)row.evidence+='；'+prefix+'关联记录 '+stages.slice(0,3).map(stage=>
          JSON.stringify(stage.detail.id)+'（TID '+stage.thread_id+'）').join('、');
      }
      const links=row[side+'lifecycle']||[];
      for(const link of links.slice(0,2)){
        row.evidence+='；'+prefix+(link.family==='lock'?'持锁关系':'关联任务')+' '+JSON.stringify(link.id)+
          ' 与该线程自身阻塞贡献重叠 '+measured(link.overlap_us)+'（不累加）';
      }
      const condition=row[side+'condition_evidence'];
      if(condition&&!row.evidence.includes(condition))row.evidence+='；'+prefix+condition;
      const draws=row[side+'surface_draws'];
        if(draws?.length){
          row.evidence+='；'+prefix+'OnDraw 按节点所属进程统计的排他 Running '+draws.slice(0,3).map(d=>
            (d.process_name||d.surface)+'（PID '+d.pid+'） '+measured(d.running_us)).join('、');
        }
        const pairs=row[side+'priority_pairs']||[];
        if(pairs.length){
          const ledger=side==='target_'?frame.targetLedger:side==='baseline_'?frame.baselineLedger:data;
          const order=ledger?.priority_direction;
          if(order===1||order===2)row.evidence+='；'+prefix+'调度优先级数值越'+(order===1?'小':'大')+'越高';
        }
        for(const pair of pairs){
          const detail='阻塞线程优先级 '+(pair.blocker_priority??'未记录')+'（TID '+pair.blocker_tid+'），'+
            '主线程优先级 '+(pair.main_priority??'未记录')+'（TID '+pair.main_tid+'）';
          row.evidence+='；'+prefix+detail+(pairs.length>1?'，累计 '+measured(pair.duration_us):'');
        }
      }
      return row;
    });
  }

  function stateOnlyDifference(row){
    const group=row.attribution_group,part=row.traceBinding?.part;
    if(row.levels.length<2||group==='running'||group==='unresolved'||part==='running_unscaled')return true;
    if(group==='sleep'||group==='d')return part==='common_parent'||row.state_supplement;
    return group==='supply'&&['ready','ready_unknown','unknown_priority','other_ready'].includes(part);
  }

  function causeClusterKey(title){
    return String(title||'').replace(/(?<![A-Za-z0-9_])(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)(?![A-Za-z0-9_])/g,'{n}');
  }

  function runtimeIssue(id){
    switch(id){
      case 'gc_execution': return ['高负载','GC'];
      case 'gc_completion_wait': return ['同步等待','等待GC完成'];
      case 'gc_pause': return ['同步等待','GC停顿'];
      case 'shader_compile': return ['高负载','Shader编译'];
      case 'shader_cache_miss': return ['高负载','Shader缓存未命中（Cache Miss）'];
      case 'shader_cache_cpu': return ['高负载','Shader缓存处理（命中情况未知）'];
    }
  }

  function loadPointTitle(label,displayTitle,id){
    const issue=runtimeIssue(id);
    if(issue)return issue.join('·');
    // Et points end before the caller. The native title uses the complete record.
    if(/^(?:H:)?Et:/.test(label)&&displayTitle)label=displayTitle.replace(/高负载$/,'');
    return frameTitleText(label);
  }

  function frameTitleText(label){
    // Apply the same numeric boundaries as the overview. Keep GLES2 and GLES3 distinct.
    const key=causeClusterKey(label).replace(/(?:[_#-](?:\{n\}|\d+))+(?![A-Za-z0-9_])/g,'{n}');
    if(!key.includes('{n}')&&!key.includes('<number>'))return label;
    return key.replace(/(?:\{n\}|<number>)/g,'').replace(/\[\s*\]|\(\s*\)/g,'')
      .replace(/,+/g,',').replace(/[\s,:#-]+(?=高负载$|$)/,'').replace(/\s+/g,' ').trim();
  }

  function frameCostLabels(){
    return {load:'负载',supply:'供给不足',sleep:'Sleep 阻塞',d:'D 状态阻塞',lock:'锁阻塞',io:'IO 阻塞',unresolved:'原因待确认'};
  }
  function hasFrameMatch(item){
    const match=item?.baseline_match;
    return Boolean(match?.matched||match?.reference_only);
  }

  function framePairAttribution(item){
    const difference=item?.target?.frame_attribution_difference||item?.target?.frame_information?.frame_attribution_difference||
      item?.difference_investigation?.frame_attribution_difference;
    if(difference?.status==='trace_truncated')return difference;
    if(difference?.status==='new_frame')
      return !hasFrameMatch(item)&&!item.baseline_match?.not_applicable?difference:null;
    return hasFrameMatch(item)?difference:null;
  }

  // Decorate only displayed regressions, after ledger grouping, admission and ranking.
  function differenceRow(row,newIssue){
    const levels=[...row.levels];
    const leaf=levels.pop();
    if(newIssue)levels.push('新增'+leaf);
    else if(/(?:原因|根因)待确认$/.test(leaf))levels.push('耗时增加，'+leaf);
    else if(/(?:增加|变多|加重|延长)$/.test(leaf))levels.push(leaf);
    else if(leaf.endsWith('高负载'))levels.push(leaf.slice(0,-3)+'负载增加');
    else if(row.attribution_group==='load'&&row.traceBinding?.fn)levels.push(leaf+'负载增加');
    else if(/(?:时间|耗时|负载|损失|延迟)$/.test(leaf))levels.push(leaf+'增加');
    else if(/(?:阻塞|竞争|等待|被占用)$/.test(leaf))levels.push(leaf+'时间增加');
    else levels.push(leaf+'影响时长增加');
    return {...row,levels,root_cause:levels.join('·')};
  }

  function pairedCauseTables(row, difference, target, baseline){
    const group=row.attribution_group;
    const {lock,worker,part,children,role,workerRemainder}=row.traceBinding||{};
    const remainder=workerRemainder||(group==='load'&&difference.load_remainders?.[role]);
    const rows=[];
    const name=row.levels.slice(1).join('·')||row.root_cause;
    const ms=us=>us==null?null:us/1000;
    if(lock){
      rows.push({name,metric:'锁等待',unit:'ms',target:ms(lock.target_us),baseline:ms(lock.baseline_us),delta:ms(lock.delta_us)});
      const leader=side=>side?.lock_groups?.find(r=>r.role===lock.role&&
        r.lock_group[0]===lock.lock_group[0]&&r.lock_group[1]===lock.lock_group[1])?.leader;
      const describe=peer=>peer&&(peer.title||peer.thread_name)+'（TID '+peer.thread_id+'）';
      const t=leader(target),b=leader(baseline);
      if(t||b){
        rows.push({name,metric:'最大贡献关联线程',target:describe(t),baseline:describe(b)});
        rows.push({name,metric:'该侧线程贡献',unit:'ms',target:ms(t?.contribution_us),baseline:ms(b?.contribution_us)});
      }
    }else if(remainder){
      rows.push({name,metric:'未归集负载',unit:'ms',target:ms(remainder.target_us),
        baseline:ms(remainder.baseline_us),delta:ms(remainder.delta_us)});
    }else if(group==='load'&&role){
      // Older cards predate the native per-role balances.
      const residual=side=>{
        if(!side?.breakdown_us?.load)return null;
        return (side.breakdown_us.load[role]||0)-(side.functions||[]).reduce(
          (sum,fn)=>fn.role===role?sum+fn.load_us:sum,0);
      };
      rows.push({name,metric:'未归集负载',unit:'ms',target:ms(residual(target)),
        baseline:ms(residual(baseline)),delta:ms(row.impact_us)});
    }else if(worker){
      rows.push({name,metric:'阻塞贡献',unit:'ms',target:ms(worker.target_us),baseline:ms(worker.baseline_us),delta:ms(worker.impact_us)});
    }else if(part?.startsWith('wait_')){
      const signed=difference.ranking?.find(r=>r.group===group&&r.part===part);
      if(signed)rows.push({name,metric:'等待时长',unit:'ms',target:ms(signed.target_us),
        baseline:ms(signed.baseline_us),delta:ms(signed.delta_us)});
    }else if(part==='common_parent'||group==='io'){
      const signed=difference.ranking?.find(r=>r.group===group&&r.part==='common_parent');
      rows.push({name,metric:'等待时长',unit:'ms',target:ms(target?.totals_us?.[group]??signed?.target_us),
        baseline:ms(baseline?.totals_us?.[group]??signed?.baseline_us),delta:ms(row.impact_us)});
      if(children){
        for(const child of row.waitDetails?.slice(0,3)||[]){
          if(child.target_us==null)continue;
          rows.push({name:child.thread_name,metric:child.mechanism,unit:'ms',target:ms(child.target_us),
            baseline:ms(child.baseline_us),delta:ms(child.impact_us)});
        }
      }
    }else if(group==='supply'){
      const cluster=Object.prototype.hasOwnProperty.call(difference.cluster_us||{},part);
      const signed=difference.ranking?.find(r=>r.group===group&&r.part===part);
      const value=side=>cluster?side?.cluster_us:side?.breakdown_us?.supply;
      const amount=(side,fallback)=>value(side)?value(side)[part]??0:fallback;
      rows.push({name,metric:'供给损失',unit:'ms',target:ms(amount(target,signed?.target_us)),
        baseline:ms(amount(baseline,signed?.baseline_us)),delta:ms(row.impact_us)});
    }
    return rows.length?[{title:'影响时长',rows}]:[];
  }

  function displayedFrameRows(item,fullLedger=false,singleRows=null){
    const difference=framePairAttribution(item);
    const ledger=side=>side?.frame_attribution||side?.frame_information?.frame_attribution;
    const ioFiles=side=>ledger(side)?.io_objects??side?.analysis_results?.find(
      row=>row.root_cause_id==='io_blocking'&&row.root_cause_scope!=='blocking_dependency')?.io_objects;
    if(fullLedger&&difference?.status==='new_frame')return frameAttributionRows(item.target,false,true);
    if(difference?.status==='new_frame')return (singleRows?.every(row=>!stateOnlyDifference(row))
      ?singleRows:frameAttributionRows(item.target,false,false,true))?.map(row=>({
      ...(row.attribution_group==='io'||row.io_objects?.length?{
        target_io_objects:row.attribution_group==='io'?ioFiles(item.target):row.io_objects,
        baseline_io_objects:[]
      }:{}),
      comparison_tables:[{title:'未匹配基线，按零记账',rows:[{name:row.root_cause,metric:'影响时长',unit:'ms',
        target:row.impact_us/1000,baseline:0,delta:row.impact_us/1000}]}],
      ...differenceRow(row,true),amount:'+'+row.amount,evidence:row.evidence.replace(/^影响时长 /,'影响时长 +')
    }));
    if(difference?.status!=='measured')return frameAttributionRows(item?.target);
    const ioTitles=new Set([item.target,item.baseline].map(side=>
      (side?.frame_attribution||side?.frame_information?.frame_attribution)?.display_titles?.io).filter(Boolean));
    const rows=frameAttributionRows({comparison_direction:item.comparison_direction,frame_attribution_difference:difference,analysis_results:item.difference_results,
      targetDurationUs:ledger(item.target)?.duration_us,targetLedger:ledger(item.target),
      baselineLedger:ledger(item.baseline),targetFiles:ioFiles(item.target),baselineFiles:ioFiles(item.baseline),
      ioTitle:ioTitles.size===1?[...ioTitles][0]:null},true,fullLedger);
    if(fullLedger||!rows)return rows;
    return rows.map(row=>{
      const result=differenceRow(row,row.newIssue);
      if(row.attribution_group==='supply'&&row.traceBinding?.part==='higher_capacity_busy'){
        result.target_occupant_groups=ledger(item.target)?.occupant_groups;
        result.baseline_occupant_groups=ledger(item.baseline)?.occupant_groups;
      }
      if(!row.comparison_tables?.length){
        result.comparison_tables=pairedCauseTables(row,difference,ledger(item.target),ledger(item.baseline));
      }
      return result;
    });
  }

  // The operation ledger and the application view must use identical issue identities.
  function frameIssueKey(row){
    const {fn,lock,worker,part,workerFn,workerRemainder,role}=row.traceBinding||{};
    const group=row.attribution_group;
    if(fn)return ['load',fn.role,fn.name];
    if(group==='load'&&role&&row.root_cause_id==='unknown_cpu_execution')return ['load',role,'unknown_cpu_execution'];
    if(lock)return ['lock',lock.role,...lock.lock_group];
    if(worker){
      const identity=worker.single_worker_key??worker.worker_key??worker.thread_name;
      const key=[group,worker.role,worker.process_name??null,identity,worker.part];
      if(workerFn){
        key.push(workerFn.name);
        if(workerFn.path)key.push(workerFn.path);
      }
      else if(workerRemainder)key.push(workerRemainder.root_cause_id||'unassigned');
      return key;
    }
    if(group==='supply'&&part)return [group,part];
    if(group==='io')return [group];
  }
  // END SHARED FRAME PROJECTION
  function frameRootStatistics(ids,cards,regression,side='target'){
    const groups=new Map();
    const waitTypes={sleep:'sleep',lock:'锁',io:'I/O',d:'D 状态'};
    let missing=0,truncated=0;
    for(const id of ids){
      const card=cards.get(id);
      if(regression&&framePairAttribution(card)?.status==='trace_truncated'){truncated++;continue;}
      // Use only the rows the two frame-card panels actually display.
      const rows=regression
        ?card&&['measured','new_frame'].includes(framePairAttribution(card)?.status)&&displayedFrameRows(card)
        :frameAttributionRows(card?.target);
      if(!rows){missing++;continue;}
      if(rows[0]?.root_cause_id==='trace_truncated'&&rows[0].impact_us==null){truncated++;continue;}
      for(const row of rows){
        const [root,...path]=row.levels;
        const wait=root==='同步等待'&&waitTypes[row.attribution_group];
        const category=wait?root+'（'+wait+'）':root;
        const name=path.join('·')||category;
        if(!groups.has(category))groups.set(category,new Map());
        const group=groups.get(category);
        const key=row.traceBinding?.worker?JSON.stringify([frameIssueKey(row),name]):name;
        if(!group.has(key))group.set(key,{name,total:0,target:0,baseline:0,frames:new Map()});
        const issue=group.get(key);
        if(row.impact_us==null){
          issue.total=null;
          issue.frames.set(id,null);
          continue;
        }
        issue.total+=row.impact_us;
        issue.frames.set(id,(issue.frames.get(id)||0)+row.impact_us);
        if(regression){
          // Only the leading impact measurement belongs to the cause. Other rows are evidence.
          const impact=row.comparison_tables?.[0]?.rows[0];
          for(const side of ['target','baseline']){
            issue[side]+=Number.isFinite(impact?.[side])?Math.round(impact[side]*1000):NaN;
          }
        }
      }
    }
    const ms=us=>Number.isFinite(us)?(Math.round(us)/1000).toFixed(3):'—';
    const rank=(a,b)=>b.frames.size-a.frames.size||b.total-a.total;
    const sections=[];
    for(const [category,group] of groups){
      const issues=[...group.values()].sort(rank);
      let heading='<th scope="rowgroup" rowspan="'+issues.length+'" class="root-cause-category">'+esc(category)+'</th>';
      const rows=issues.map(({name,total,target,baseline,frames})=>{
        const links=[...frames].sort((a,b)=>b[1]-a[1]).map(([id,us])=>{
          const card=cards.get(id);
          const pair=!regression?'':hasFrameMatch(card)?' → '+card.baseline.vsync_id:'（未匹配）';
          return '<div><button type="button" class="root-frame-link" data-codrax-side="'+side+'" data-codrax-observation="'+
            esc(id)+'">'+esc(card.target.vsync_id+pair)+'</button>'+(us==null?'':'　'+(regression?'+':'')+ms(us)+' ms')+'</div>';
        }).join('');
        const count=frames.size;
        const values=regression
          ?'<td>'+ms(target/count)+'</td><td>'+ms(baseline/count)+'</td><td><strong>+'+ms(total/count)+'</strong></td><td>+'+ms(total)+'</td>'
          :'<td>'+(100*count/(ids.length-missing-truncated)).toFixed(1)+'%</td><td>'+ms(total)+'</td><td><strong>'+ms(total==null?null:total/count)+'</strong></td>';
        const title=total==null?'<th scope="row" colspan="2" class="root-cause-title">'+esc(name)+'</th>':
          heading+'<th scope="row" class="root-cause-title">'+esc(name)+'</th>';
        const line='<tr>'+title+
          '<td><details class="root-cause-frames"><summary>'+count+' 帧</summary>'+links+'</details></td>'+values+'</tr>';
        heading='';
        return line;
      });
      sections.push({first:issues[0],html:'<tbody>'+rows.join('')+'</tbody>'});
    }
    const body=sections.sort((a,b)=>rank(a.first,b.first)).map(s=>s.html).join('');
    const note=(missing?missing+' 帧缺少对应帧卡数据，未计入统计。':'')+
      (truncated?truncated+' 帧因 Trace 截断，证据不完整，未计入根因耗时统计。':'');
    const empty=regression?'帧卡中没有可展示的劣化根因。':'没有达到展示门槛的单帧根因。';
    return body+(!body||note?'<tbody><tr><td colspan="'+(regression?7:6)+'">'+note+
      (!body&&missing+truncated<ids.length?empty:'')+'</td></tr></tbody>':'');
  }
  function emptyFrameDifference(difference){
    const us=difference.duration_us;
    return '帧长差异 '+(us>0?'+':'')+(us/1000).toFixed(3)+' ms，暂无可展示的劣化根因';
  }

function frameInformation(info={}){
    const ms=ns=>displayNumber(ns/1e6)+' ms';
    const mhz=khz=>displayNumber(khz/1000)+' MHz';
    const roles={main:'主线程',application:'应用线程',render:'渲染线程',
      rs_main:'RS 主线程',rs_render:'RS 渲染线程',composition:'合成线程'};
    const nearby=info.nearby_events||[];
    const events=[['before','帧前'],['after','帧后']].map(([side,title])=>{
      const rows=nearby.filter(row=>row.side===side).map(row=>
        `<li><strong>${esc(ms(row.offset_ns))}</strong> · ${esc(row.label)}</li>`).join('');
      return rows?`<div class="frame-nearby-side"><strong>${title}</strong><ul>${rows}</ul></div>`:'';
    }).join('');
    const frequency=info.cpu_frequency||[];
    const coverageLabel=row=>Number.isFinite(row?.running_ns)&&row.running_ns>0
      ? `频点覆盖 ${displayNumber(100*row.covered_running_ns/row.running_ns)}%`:'';
    const mainCoverage=coverageLabel(frequency.find(row=>row.role==='main'));
    const cpu=frequency.map(row=>{
      const label=coverageLabel(row);
      const coverage=label?` · ${label}（${ms(row.covered_running_ns)} / ${ms(row.running_ns)} Running）`:'';
      const domains=(row.domains||[]).map(domain=>{
        const frequencies=Number.isFinite(domain.min_khz)
          ? '运行 '+(domain.min_khz===domain.max_khz?mhz(domain.min_khz):mhz(domain.min_khz)+' ～ '+mhz(domain.max_khz)):'';
        const caps=(domain.caps_khz||[]).map(mhz);
        const limit=caps.length?'上限 '+caps.join('、')+(domain.more_caps?' 等 '+(caps.length+domain.more_caps)+' 个频点':''):'';
        const ipa=(domain.ipa_caps_khz||[]).map(mhz);
        const thermal=(domain.thermal_caps_khz||[]).map(mhz);
        return `<li>调频域 ${esc(domain.domain)} · ${esc([frequencies,limit,ipa.length?'限频来源 IPA '+ipa.join('、'):'',thermal.length?'限频来源 温控 '+thermal.join('、'):''].filter(Boolean).join('；'))}</li>`;
      }).join('');
      const temperatures=(row.limit_context?.temperatures||[]).map(point=>`${point.name}=${point.raw_value}`).join('、');
      const requests=(row.limit_context?.requests||[]).map(point=>
        `${point.name} ${point.name==='LimitRequest'?'clientId':'onOff'}=${point.raw_value}`).join('、');
      return `<div class="frame-frequency-thread"><strong>${esc(roles[row.role]||'线程')}${row.thread_id!=null?' · TID '+esc(row.thread_id):''}</strong>${esc(coverage)}<ul>${domains}${row.more_domains?`<li>另有 ${esc(row.more_domains)} 个调频域</li>`:''}</ul>${temperatures?`<div>温度点位（原始值） ${esc(temperatures)}</div>`:''}${requests?`<div>限频请求 ${esc(requests)}</div>`:''}</div>`;
    }).join('');
    return `${events?`<details><summary>帧前后事件 <span>${nearby.length} 条</span></summary><div class="frame-nearby-grid">${events}</div></details>`:''}${cpu?`<details><summary>CPU 与频率${mainCoverage?` <span>主线程${esc(mainCoverage)}</span>`:''}</summary>${cpu}</details>`:''}`;
  }

function durationRange(bounds){
    if(!bounds)return "";
    const [low,high]=bounds.map(ns=>displayNumber(ns/1e6));
    return low===high ? low : low+"–"+high;
  }

  const radarTypes={ui_stall:'UI 大卡顿',rs_stall:'RS 大卡顿',ui_animation:'UI 动效丢帧',rs_animation:'RS 动效丢帧'};
  function versionPanel(kind,data,title,showAnalysisFields,traces,matchedFrame,peer=title==="目标版本"?"目标":"基线"){
    const supplemental=frameInformation(data?.frame_information);
    const animatorTypes={EXPLICIT_ANIMATOR:'显式',IMPLICIT_ANIMATOR:'隐式',DISPLAY_ANIMATOR:'DISPLAY_ANIMATOR'};
    const coverage=(data?.animation_coverage||[]).map(span=>{
      const label={ui:'UI 覆盖动效',rs:'RS 覆盖动效',host_rs:'同期宿主 RS 动效（仅时间重叠）'}[span.owner];
      return kv(label,[span.scene_id,animatorTypes[span.animator_type],span.bundle_name,span.page_name].filter(Boolean).join(' · '));
    }).join('');
    const radar=(data?.harmony_radar_hits||[]).map(hit=>{
      const scene=hit.scene_id?' · '+[animatorTypes[hit.animator_type],hit.scene_id].filter(Boolean).join(' · '):'';
      return kv(radarTypes[hit.kind]||'雷达',`${displayNumber(hit.reported_ms)} ms${scene}`);
    }).join('');
    const baselineStatus = kind === "baseline" ? (data?.frame_status || "") : "";
    let statusBadge = "";
    if (kind === "baseline" && baselineStatus) {
      statusBadge = baselineStatus === "mixed"
        ? '<span class="baseline-state">'+peer+'候选帧状态不一致</span>'
        : baselineStatus === "jank"
        ? '<span class="baseline-state baseline-state-jank">'+peer+'丢帧</span>'
        : '<span class="baseline-state baseline-state-normal">'+peer+'未丢帧</span>';
    }

    return `<article class="version-panel ${kind}">
      <div class="version-panel-header">
        <div class="version-title-wrap"><strong>${esc(title)}</strong>${statusBadge}</div>
        <div class="version-panel-trace-action">
          ${kind==="baseline"?baselineTraceButtons(traces,data,matchedFrame):
            traces?.length?baselineTraceButtons(traces,data,data,peer+"帧"):traceOpenButton(data)}
        </div>
      </div>
      <div class="version-panel-content">
        <div class="kv-grid">
          ${kv("帧 ID",frameIdentityLabel(data))}
          ${coverage}
          ${radar}
          ${radar?kv('实际帧长',displayNumber(data.actual_frame_ns/1e6)+' ms'):''}
          ${kv(data?.duration_label||"帧时长",data?.duration_range_ns?durationRange(data.duration_range_ns)+" ms":
            data?.frame_window_status==='unavailable'?"无法确定":data?.frame_duration_ms!=null?displayNumber(data.frame_duration_ms)+" ms":"")}
          ${Number.isFinite(data?.pipeline_selection?.duration_ns)?kv("同帧有效时长",displayNumber(data.pipeline_selection.duration_ns/1e6)+" ms"):''}
          ${data?.codrax_window?kv('复核线程',data.codrax_window.thread_id)+
            kv('复核窗口 (ns)',`[${data.codrax_window.start_ns}, ${data.codrax_window.end_ns})`):''}
        </div>

        <section class="frame-info-grid" aria-label="帧信息">
          ${schedulerMetrics(data)}
          ${supplemental}
        </section>
        ${data?.measurement_note?`<p class="muted">${esc(data.measurement_note)}</p>`:''}

        ${showAnalysisFields && data?.evidence?`<div class="evidence-box">
          <details open><summary>证据</summary>
          <div class="evidence-content">${esc(data.evidence)}</div></details>
        </div>`:""}
      </div>
      </article>`;
  }
  function unmatchedPanel(match,operationTraces=[],traceMissing=false,lane,reverse=false){
    const [own,peer]=reverse?['基线','目标']:['目标','基线'];
    const exclusion=match?.comparison_exclusion;
    const title=exclusion==='business_step_only'?'仅对比业务步骤':exclusion==='no_application_correspondence'?'应用未对应':
      exclusion?'数据缺口':'未找到可靠匹配帧';
    const side=reverse?'target':'baseline';
    const evidence=match?.matching_conditions;
    const all=evidence?.baselines||[];
    const source=lane?.[side+'_source'],tid=lane?.[side+'_tid'];
    const shown=source!=null&&tid!=null
      ?all.find(p=>p.source_id===source&&p.thread_id===tid&&!p.rejection):null;
    const peers=shown?[shown,...all.filter(p=>p!==shown)]:all;
    const comparison=(base,index)=>{
      const fields=[
        ['实际应用名',p=>p.recorded_application==='main'?'未确定（原始值 main）':p.recorded_application||'未记录'],
        ['推断应用名',p=>p.inferred_application||'无'],
        ['线程名',p=>p.thread_name||'未记录'],
        ['线程角色',p=>({main:'主线程',worker:'工作线程'})[p.thread_role]||'未确定'],
        ['线程 ID',p=>p.thread_id??'未记录'],
        ['进程名',p=>p.process_name||'未记录'],
        ['平台',p=>({harmony:'鸿蒙',aosp:'安卓',guest:'卓易通客体'})[p.platform]||'未确定'],
        ['帧类型',p=>p.frame_type==='unknown'?'未确定':p.frame_type]
      ];
      const title=peer+(peers.length>1?' '+(index+1):'')+(shown&&base===shown?'（阶段图线程）':'');
      return `<table class="match-conditions">
        <thead><tr><th>核对项</th><th>${own}</th><th title="${esc(base?.source_id||'')}">${title}</th></tr></thead>
        <tbody>${fields.map(([label,get])=>`<tr><th>${label}</th><td>${esc(get(evidence.target))}</td><td>${base?esc(get(base)):'—'}</td></tr>`).join('')}</tbody>
      </table>${base?.rejection&&base.rejection!==match.reason?`<div class="match-rejection">${esc(base.rejection)}</div>`:''}`;
    };
    const conditions=evidence?`<div class="match-identity">
      ${comparison(peers[0],0)}
      ${peers.length>1?`<details><summary>查看其余 ${peers.length-1} 组${peer}线程</summary>
        ${peers.slice(1).map((peer,i)=>comparison(peer,i+1)).join('')}</details>`:''}
      <div>${shown?'已找到对应的'+peer+'线程，但未能为当前'+own+'帧确定匹配帧。':peers.length?peer+'列为同一操作内的线程信息，不代表已匹配。':'未取得该操作的'+peer+'线程信息。'}</div>
    </div>`:'';
    return `<article class="version-panel baseline">
      <div class="version-panel-header">
        <strong>${peer}版本</strong>
        <span>${exclusion?'不参与匹配':'未匹配'}</span>
        ${operationTraces.length?`<div class="version-panel-trace-action">${baselineTraceButtons(operationTraces)}</div>`:''}
      </div>
      <div class="unmatched-box">
        <div class="unmatched-icon">!</div>
        <div class="unmatched-title">${title}</div>
        <div class="unmatched-reason">${esc(match?.reason||"没有满足匹配条件的"+peer+"帧")}</div>
        ${conditions||(reverse&&!exclusion?'<div class="unmatched-reason">当前报告未保存本帧的匹配条件，无法核对目标线程。</div>':'')}
        ${exclusion||operationTraces.some(trace=>trace.trace_url)?'':traceMissing
          ?'<div class="unmatched-reason"><strong>'+peer+'中没有同一执行 ID、同一操作的 Trace。</strong></div>'
          :'<div class="unmatched-reason">当前报告未提供同一用例、同一执行 ID、同一操作的'+peer+' Trace 链接。</div>'}
      </div>
    </article>`;
  }




  
  
  function groupLockEvents(events){
    const groups=new Map();
    for(const event of events){
      const key=JSON.stringify([event.lock_kind,event.lock_name,event.wait_location,event.blocking_from,
        event.thread_id,event.owner_tid,event.owner_runtime_id,event.owner_runtime_name]);
      if(!groups.has(key))groups.set(key,{...event,segments:[],count:0,wall_duration_ms:null});
      const group=groups.get(key);
      const identity=JSON.stringify([event.marker,event.start_ns,event.end_ns]);
      if(group.segments.some(item=>item.identity===identity))continue;
      group.segments.push({...event,identity});group.count++;
      if(event.owner_thread_name)group.owner_thread_name=event.owner_thread_name;
    }
    for(const group of groups.values()){
      const spans=group.segments.filter(e=>Number.isFinite(e.start_ns)&&Number.isFinite(e.end_ns)&&e.end_ns>=e.start_ns)
        .map(e=>[e.start_ns,e.end_ns]).sort((a,b)=>a[0]-b[0]);
      const merged=[];
      for(const [a,b] of spans){const last=merged.at(-1);if(last&&a<=last[1])last[1]=Math.max(last[1],b);else merged.push([a,b]);}
      if(spans.length===group.segments.length)group.wall_duration_ms=merged.reduce((sum,[a,b])=>sum+b-a,0)/1e6;
    }
    return [...groups.values()].sort((a,b)=>(b.wall_duration_ms??-1)-(a.wall_duration_ms??-1));
  }

  function ioFileName(item){
    return item.file||item.file_path||item.path||
      (item.dev!=null&&(item.ino_text??item.ino)!=null?`dev ${item.dev} ino ${item.ino_text??item.ino}`:'');
  }

  function savedIoObjects(cause){
    const output=[],seen=new Set(),visited=new Set();
    function collect(row,depth=0){
      if(!row||typeof row!=='object'||depth>16||visited.has(row))return;
      visited.add(row);
      const detail=row.io_detail||{};
      for(const item of [detail,...(detail.other_files||[]),...(row.io_objects||[])]){
        if(!item||typeof item!=='object')continue;
        const file=ioFileName(item);
        if(!file)continue;
        const projected={...item,file},identity=JSON.stringify(projected);
        if(!seen.has(identity)){seen.add(identity);output.push(projected);}
      }
      collect(row.state_hypothesis,depth+1);collect(row.sleep_detail?.root_cause,depth+1);
      for(const extra of row.merged_explanations||[])collect(extra,depth+1);
    }
    collect(cause);return output;
  }

  function equivalentRunningText(row){
    if(typeof row.cpu_load==='number'&&Number.isFinite(row.cpu_load)){
      const value=displayNumber(row.cpu_load)+' ms';
      return row.equivalent_running_status==='partial'?value+'（频率覆盖不完整，缺失段未折算）':value;
    }
    return row.equivalent_running_status==='unavailable'?'无法计算（运行区间缺少频率数据）':'未记录（需使用新版分析重新生成）';
  }

  function ioFileComparison(cause,reverse){
    // Inode names are resolved independently on each capture after analysis.
    // Combine equal displayed paths before applying the single-frame ranking.
    const sides=['target','baseline'].map(side=>{
      const files=new Map();
      for(const item of cause?.[side+'_io_objects']||[]){
        const file=ioFileName(item);
        if(!file)continue;
        const previous=files.get(file);
        const impact=item.impact_duration_ns??item.impact_ns;
        files.set(file,{file,count:previous?previous.count+item.count:item.count,
          impact:previous?previous.impact+impact:impact});
      }
      return files;
    });
    const [target,baseline]=reverse?sides.reverse():sides;
    const top=[...target.values()].sort((a,b)=>b.count-a.count||b.impact-a.impact||
      (a.file<b.file?-1:a.file>b.file?1:0)).slice(0,5);
    if(!top.length)return '';
    const body=top.map(t=>{
      const b=baseline.get(t.file)||{count:0,impact:0};
      const cells=(x,y,ms)=>{
        const format=n=>!Number.isFinite(n)?'未提供':ms?(n/1e6).toFixed(3):String(n);
        const delta=x-y;
        return '<td>'+format(x)+'</td><td>'+format(y)+'</td><td>'+(delta>0?'+':'')+format(delta)+'</td>';
      };
      return '<tr><td rowspan="2">'+esc(t.file)+'</td><td>请求次数</td>'+cells(t.count,b.count)+'</tr>'+
        '<tr><td>折算影响时长（ms）</td>'+cells(t.impact,b.impact,true)+'</tr>';
    }).join('');
    return '<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">IO 文件对比（目标版本 TOP 5）</div>'+
      '<div class="table-wrap"><table class="paired-evidence-table"><thead><tr><th>文件路径／dev ino</th><th>指标</th>'+
      '<th>目标</th><th>基线</th><th>差值（目标−基线）</th></tr></thead><tbody>'+body+'</tbody></table></div></div>';
  }

  function compactCauseEvidence(fact, matched, cause, reverse=false){
    const [own,peer]=reverse?['基线','目标']:['目标','基线'];
    if(!SHOW_FRAME_KEY_EVIDENCE)return "";
    function readyEvidence(episodes,side){
      if(!episodes?.length)return '';
      const ms=us=>(us/1000).toFixed(3);
      const direct=new Map(),competition=new Map(),subjects=new Map();
      function append(list,p,e){
        const key=[p.process_id,p.thread_id,p.incarnation].join('/');
        if(!list.has(key))list.set(key,{p,total:0,lines:new Set(),cpus:new Set(),priorities:new Set(),events:[]});
        const item=list.get(key);
        item.total+=p.end_us-p.start_us;
        item.lines.add(p.source_line);
        item.cpus.add(p.cpu);
        item.priorities.add(p.priority??'未知');
        item.events.push([e,p]);
      }
      for(const e of episodes){
        if(!subjects.has(e.thread_id))subjects.set(e.thread_id,new Set());
        subjects.get(e.thread_id).add(e.priority);
        if(e.direct)append(direct,e.direct,e);
        for(const p of e.competitors||[])append(competition,p,e);
      }
      const subject=[...subjects].map(([tid,values])=>'TID '+tid+'，优先级 '+[...values].join(' / ')).join('；');
      function section(list,isDirect){
        const title=isDirect?'直接抢占线程':'竞争线程';
        const header='<div class="root-cause-evidence-title">'+side+title+'（'+list.size+'）</div>';
        if(!list.size)return header+'<div class="muted">'+(isDirect?'未观测到直接抢占':'未观测到其余等待期间的线程占用')+'</div>';
        const sorted=[...list.values()].sort((a,b)=>b.total-a.total||a.p.thread_id-b.p.thread_id);
        const table=items=>'<div class="table-wrap"><table class="horizontal-evidence-table"><thead><tr>'+
          '<th>进程 / PID</th><th>线程 / TID</th><th>优先级</th><th>CPU</th>'+
          (isDirect?'<th>抢占次数</th><th>直接占用 (ms)</th>':'<th>占用重叠 (ms)</th>')+
          '</tr></thead><tbody>'+items.map(({p,total,lines,cpus,priorities,events})=>{
            const detail=events.map(([e,r])=>'TID '+e.thread_id+'（优先级 '+e.priority+'），CPU '+r.cpu+
              '，切入优先级 '+(r.priority??'未知')+'，['+r.start_us+', '+r.end_us+') μs，'+ms(r.end_us-r.start_us)+
              ' ms，就绪记录 #'+e.source_line+'，切入记录 #'+r.source_line+
              (isDirect?'':e.scope==='allowed'?'，允许核':'，上次运行核')).join('\n');
            return '<tr><td>'+esc(p.process_name||'未知进程')+' / '+esc(p.process_id??'—')+
              '</td><td><details><summary>'+esc(p.thread_name||'未知线程')+' / '+esc(p.thread_id)+
              '</summary><div style="white-space:pre-wrap">'+esc(detail)+'</div></details></td><td>'+
              esc([...priorities].join(' / '))+'</td><td>'+esc([...cpus].join('、'))+'</td>'+
              (isDirect?'<td>'+lines.size+'</td>':'')+'<td>'+ms(total)+'</td></tr>';
          }).join('')+'</tbody></table></div>';
        return header+table(sorted.slice(0,3))+(sorted.length>3?'<details class="ready-more"><summary>展开其余 '+
          (sorted.length-3)+' 名'+title+'</summary>'+table(sorted.slice(3))+'</details>':'');
      }
      return '<div class="root-cause-evidence-table">'+side+'就绪线程 '+esc(subject)+
        section(direct,true)+section(competition,false)+(competition.size?'<div class="muted">'+
          (episodes.some(e=>e.scope==='last_cpu'&&e.competitors?.length)?'缺少允许核记录的区间仅列上次运行核。':'')+
          '已扣除直接占用区间，多核占用可能重叠。</div>':'')+'</div>';
    }
    const ready=readyEvidence(cause?.ready_threads,'')+readyEvidence(cause?.target_ready_threads,own+'帧 ')+
      readyEvidence(cause?.baseline_ready_threads,peer+'帧 ');
    const locks=groupLockEvents(Array.isArray(cause?.lock_events)?cause.lock_events:[]);
    function buildItems(items,side){
      if(!items?.length)return '';
      return `<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">${side}BuildItem TOP5（按累计排他 Running 排序）</div><div class="table-wrap"><table class="horizontal-evidence-table">
        <thead><tr><th>组件名</th><th>调用次数</th><th>排他 Running (ms)</th><th>等效负载 (ms)</th></tr></thead>
        <tbody>${items.slice(0,5).map(item=>`<tr><td>${esc(item.component)}</td><td>${esc(item.calls)}</td>
          <td>${(item.running_us/1000).toFixed(3)}</td><td>${item.load_us==null?'—':(item.load_us/1000).toFixed(3)}</td></tr>`).join('')}</tbody></table></div></div>`;
    }
    const fn=cause?.traceBinding?.fn||cause?.traceBinding?.workerFn;
    function loadMembers(group,prefix,side){
      const extra=group?.[prefix+'object_members']||[];
      let items=group?.[prefix+'load_members']||[];
      if(extra.length){
        // An object can explain only part of a collapsed point. Keep the
        // unattributed balance once, under its original label.
        const remaining=new Map(items.map(m=>[m.name,{...m}]));
        for(const item of extra){
          const parent=remaining.get(item.parent_member);
          if(parent)for(const key of ['calls','running_us','load_us'])parent[key]-=item[key];
        }
        items=extra.concat([...remaining.values()].filter(m=>m.calls>0));
      }
      if(!items.length)return '';
      const objects=items.some(m=>m.evidence_object);
      const calls=items.flatMap(m=>(m.call_details||[]).map(([start,tid,running,load])=>{
        const name=m.name;
        const size=name.match(/(?:^|[^\w])([1-9]\d*)\s*[xX×]\s*([1-9]\d*)(?!\w)/);
        return {start,tid,running,load,name,point:m.label,object:m.evidence_object,size:size?size[1]+' × '+size[2]:''};
      }));
      const table=(heading,rows)=>'<div class="table-wrap" style="max-height:20rem;overflow:auto"><table class="horizontal-evidence-table">'+
        '<thead><tr><th>'+heading+'</th><th>调用次数</th><th>排他 Running (ms)</th><th>等效负载 (ms)</th></tr></thead><tbody>'+
        rows.map(m=>'<tr><td>'+esc(m.evidence_object||m.name)+
          (m.evidence_object&&m.name!==m.evidence_object?'<br><span class="muted">'+esc(m.name)+'</span>':'')+
          '</td><td>'+m.calls+'</td><td>'+(m.running_us/1000).toFixed(3)+
          '</td><td>'+(m.load_us/1000).toFixed(3)+'</td></tr>').join('')+'</tbody></table></div>';
      const memberTable=()=>{
        const rows=[...items].sort((a,b)=>b.load_us-a.load_us);
        return '<div class="root-cause-evidence-title">'+esc(side)+'负载明细（'+rows.length+' 项）</div>'+table('点位或组件',rows.slice(0,5))+
          (rows.length>5?'<details><summary>其余 '+(rows.length-5)+' 项</summary>'+table('点位或组件',rows.slice(5))+'</details>':'');
      };
      if(calls.length){
        calls.sort((a,b)=>a.start-b.start);
        const sizes=calls.some(c=>c.size);
        const showObjects=calls.some(c=>c.object&&c.object!==c.size);
        const details='<div class="table-wrap" style="max-height:20rem;overflow:auto"><table class="horizontal-evidence-table">'+
          '<thead><tr><th>序号</th><th>接口及原始点位</th>'+(showObjects?'<th>证据对象</th>':'')+(sizes?'<th>尺寸（宽 × 高）</th>':'')+
          '<th>线程 ID</th><th>排他 Running (ms)</th><th>等效负载 (ms)</th></tr></thead><tbody>'+
          calls.map((c,i)=>'<tr><td>'+(i+1)+'</td><td>'+
            (c.point&&c.point!==c.name?esc(c.point)+'<br><span class="muted">'+esc(c.name)+'</span>':esc(c.name))+
            '</td>'+(showObjects?'<td>'+esc(c.object||'—')+'</td>':'')+(sizes?'<td>'+(c.size||'—')+'</td>':'')+
            '<td>'+esc(c.tid)+'</td><td>'+(c.running/1000).toFixed(3)+'</td><td>'+(c.load/1000).toFixed(3)+'</td></tr>').join('')+
          '</tbody></table></div>';
        if(items.some(m=>!m.call_details)){
          return memberTable()+'<details><summary>查看已记录的 '+calls.length+' 次调用</summary>'+details+'</details>';
        }
        if(calls.length<=5)return '<div class="root-cause-evidence-title">'+esc(side)+'逐次调用（'+calls.length+' 次）</div>'+details;
        const byObject=new Map();
        for(const c of calls){
          const name=c.object||(objects?c.name:c.point||c.name);
          if(!byObject.has(name))byObject.set(name,{name,calls:0,running_us:0,load_us:0});
          const row=byObject.get(name);
          row.calls++;
          row.running_us+=c.running;
          row.load_us+=c.load;
        }
        const rows=[...byObject.values()].sort((a,b)=>b.load_us-a.load_us);
        if(rows.length>5){
          const rest={name:'其他 '+(rows.length-4)+(objects?' 项':' 个接口'),calls:0,running_us:0,load_us:0};
          for(const row of rows.splice(4)){
            rest.calls+=row.calls;
            rest.running_us+=row.running_us;
            rest.load_us+=row.load_us;
          }
          rows.push(rest);
        }
        return '<div class="root-cause-evidence-title">'+esc(side)+'调用汇总（'+calls.length+' 次）</div>'+
          table(objects?'证据对象或原始点位':'接口',rows)+'<details><summary>查看全部 '+calls.length+' 次调用</summary>'+details+'</details>';
      }
      return memberTable();
    }
    const binding=cause?.traceBinding;
    const work=(binding?.workerFn||binding?.workerRemainder)?null:binding?.worker||binding?.lock?.leader||binding?.lock;
    const listed=(matched?work?.target_other_functions:work?.other_functions)||[];
    const groupNames=new Set(listed.map(item=>item.group_name).filter(Boolean));
    const workerMembers=(matched?work?.function_changes:work?.functions)?.filter(group=>
      !groupNames.size||groupNames.has(group.name)).slice(0,5).map(group=>{
      const label=(group.load_label||group.name)+' ';
      return loadMembers(group,'',label)+loadMembers(group,'target_',own+'帧 '+label)+
        loadMembers(group,'baseline_',peer+'帧 '+label);
    }).join('')||'';
    const groups=loadMembers(fn,'','')+loadMembers(fn,'target_',own+'帧 ')+loadMembers(fn,'baseline_',peer+'帧 ')+workerMembers;
    const visible=['','target_','baseline_'].some(prefix=>fn?.[prefix+'object_members']?.length||
      fn?.[prefix+'load_members']?.some(m=>m.call_details||m.evidence_object));
    const waits=binding?.worker;
    const waitEvidence=[['',''],['target_',own+'帧 '],['baseline_',peer+'帧 ']].map(([prefix,side])=>{
      const entries=waits?.[prefix+'wait_objects'];
      if(!entries?.length)return '';
      const byName=new Map();
      for(const entry of entries){
        const key=entry.evidence_object||entry.name;
        byName.set(key,(byName.get(key)||0)+entry.calls);
      }
      const rows=[...byName].sort((a,b)=>b[1]-a[1]);
      const table=items=>'<div class="table-wrap"><table class="horizontal-evidence-table"><thead><tr><th>等待所在调用（阻塞关系范围）</th><th>调用次数</th></tr></thead><tbody>'+
        items.map(([name,count])=>'<tr><td>'+esc(name)+'</td><td>'+count+'</td></tr>').join('')+'</tbody></table></div>';
      return '<div class="root-cause-evidence-title">'+esc(side)+'等待上下文</div>'+table(rows.slice(0,5))+
        (rows.length>5?'<details><summary>其余 '+(rows.length-5)+' 项</summary>'+table(rows.slice(5))+'</details>':'');
    }).join('');
    const members=waitEvidence+(visible?groups:groups?'<details><summary>负载明细（每组默认最多 5 行）</summary>'+groups+'</details>':'');
    const builds=`${buildItems(cause?.build_items,'')}${buildItems(cause?.target_build_items,own+'帧 ')}${buildItems(cause?.baseline_build_items,peer+'帧 ')}`;
    const isBuild=!!builds||cause?.root_cause_id==='harmony_custom_build'||cause?.traceBinding?.fn?.specialty==='harmony_custom_build';
    const compareFiles=!isBuild&&(cause?.target_io_objects!=null||cause?.baseline_io_objects!=null);
    const fileTable=compareFiles?ioFileComparison(cause,reverse):'';
    const files=isBuild||compareFiles?[]:savedIoObjects(cause);
    const fileContext=
      !isBuild&&cause?.io_details&&!fileTable&&!files.length&&!fact?.io_file?.length?'<div class="muted">IO等待文件：Trace 未提供可关联的文件路径或 dev/ino。</div>':'';
    if(!ready&&!members&&!builds&&!matched&&!fact&&!locks.length&&!files.length&&!fileContext&&!fileTable)return "";
    fact=fact||{};
    if(isBuild||files.length||compareFiles)fact={...fact,io_file:[]};
    const ioEvidence=files.length?`<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">IO等待文件</div><div class="table-wrap"><table class="horizontal-evidence-table"><thead><tr><th>文件路径／dev ino</th><th>请求次数</th><th>折算影响时长</th></tr></thead><tbody>${files.slice(0,5).map(row=>`<tr><td>${esc(row.file)}${row.thread_id!=null?`<br><span class="muted">${esc(row.thread_name||"线程")}（TID ${esc(row.thread_id)}）</span>`:""}</td><td>${esc(row.count??'未提供')}</td><td>${row.impact_duration_ns!=null?`${esc(displayNumber(row.impact_duration_ns/1e6))} ms`:'未提供'}</td></tr>`).join('')}</tbody></table></div><p class="muted">IO影响为折算时长。</p></div>`:'';
    const lockEvidence=locks.length?`<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">锁竞争</div><div class="table-wrap"><table class="horizontal-evidence-table"><thead><tr><th>锁类型</th><th>锁名称／等待位置</th><th>持锁线程</th><th>次数</th><th>累计等待时长</th></tr></thead><tbody>${locks.slice(0,5).map(event=>`<tr><td>${event.lock_kind==='art_runtime_lock'?'ART 内部锁':'Java Monitor'}</td><td>${esc(event.lock_name)}${event.wait_location?`<br>${esc(event.wait_location)}`:''}${event.blocking_from?`<br>等待调用：${esc(event.blocking_from)}`:''}${event.lock_kind==='java_monitor'?'<br>锁对象标识未提供，不能确认是否为同一对象':''}</td><td>${event.owner_tid!=null?`${esc(event.owner_thread_name||'线程')}（TID ${esc(event.owner_tid)}）`:event.owner_runtime_name?`${esc(event.owner_runtime_name)}（ART 线程 ID ${esc(event.owner_runtime_id)}，Linux TID 未确认）`:'未提供'}</td><td>${event.count}</td><td>${event.wall_duration_ms!=null?`${esc(displayNumber(event.wall_duration_ms))} ms（墙钟并集）`:'未提供'}${event.count>1?`<details><summary>查看 ${event.count} 个片段</summary>${event.segments.map(segment=>`<div>${segment.start_ns!=null&&segment.end_ns!=null?`${esc(displayNumber(segment.start_ns/1e6))} ～ ${esc(displayNumber(segment.end_ns/1e6))} ms；${esc(displayNumber((segment.end_ns-segment.start_ns)/1e6))} ms（墙钟）`:'时间未提供'}</div>`).join('')}</details>`:''}</td></tr>`).join('')}</tbody></table></div></div>`:'';
    const num=v=>v==null?'未提供':displayNumber(v)+' ms';
    const labels={cnt:'调用次数',running_time:'Running',total_time:'总时长',cost:'阻塞时长',runnable_time:'Runnable',sleep_time:'Sleep',d_time:'D',io_time:'IO',caller:'caller',count:'次数',cpu_load:'等效大核运行时长'};
    const worker=cause?.load_worker;
    const otherFunctions=!matched&&fact.other_functions?.length?`
      ${worker?`<div class="root-cause-evidence-title">${esc(worker)} 函数负载</div>`:''}
      <div class="table-wrap"><table class="function-evidence"><thead><tr><th>函数</th><th>${worker?'排他 Running':'Running'}</th>${worker?'<th>等效大核负载</th>':''}<th>调用次数</th></tr></thead>
      <tbody>${fact.other_functions.slice(0,5).map(v=>`<tr><td>${esc(v.function_name)}</td><td>${esc(num(v.running_time))}</td>${worker?`<td>${esc(equivalentRunningText(v))}</td>`:''}<td>${esc(v.cnt??"未提供")}</td></tr>`).join('')}</tbody></table></div>`:'';
    const tables=[...(fact.comparison_tables||[])];
    if(matched){
      const sides=['target','baseline'];
      const functions=sides.map(side=>new Map((cause?.[side+'_other_functions']||[]).map(v=>[v.function_name,v])));
      const rows=[];
      for(const name of new Set(functions.flatMap(m=>[...m.keys()]))){
        const [t,b]=functions.map(m=>m.get(name));
        for(const [key,metric,unit] of [['running_time','排他 Running','ms'],['cpu_load','等效大核负载','ms'],['cnt','调用次数','']]){
          if(t?.[key]==null&&b?.[key]==null&&key!=='cpu_load')continue;
          const value=v=>key==='cpu_load'&&v&&v.equivalent_running_status&&v.equivalent_running_status!=='complete'
            ?equivalentRunningText(v):v?.[key];
          const target=value(t),baseline=value(b);
          rows.push({name,metric,unit,target,baseline,delta:typeof target==='number'&&typeof baseline==='number'?target-baseline:null});
        }
      }
      if(rows.length)tables.push({title:(cause.load_worker||'阻塞线程')+' 函数负载',rows});
      const ioRows=[];
      const io=isBuild?[]:sides.map(side=>cause?.[side+'_io_details']||[]);
      for(const role of new Set(io.flat().map(r=>r.role))){
        const [t,b]=io.map(list=>list.find(r=>r.role===role));
        const name=({main:'主线程',render:'渲染线程',rs_main:'RS 主线程',rs_render:'RS 渲染线程'})[role]||cause.load_worker||'IO';
        if(t?.waits!=null||b?.waits!=null)ioRows.push({name,metric:'等待次数',target:t?.waits,baseline:b?.waits,
          delta:t?.waits!=null&&b?.waits!=null?t.waits-b.waits:null});
      }
      if(ioRows.length)tables.push({title:'IO 阻塞',rows:ioRows});
    }
    const comparison=tables.map(t=>{
      const body=(t.rows||[]).slice(0,5).map(r=>{
        const value=v=>v==null||v===''?'未提供':typeof v!=='number'?String(v):
          r.unit==='ms'?v.toFixed(3):Number.isInteger(v)?String(v):displayNumber(v);
        const delta=r.delta==null?'—':(r.delta>0?'+':'')+value(r.delta);
        return '<tr><td>'+esc(r.name)+'</td><td>'+esc(labels[r.metric]||r.metric)+(r.unit?'（'+esc(r.unit)+'）':'')+
          '</td><td>'+esc(value(r.target))+'</td><td>'+esc(value(r.baseline))+'</td><td>'+esc(delta)+'</td></tr>';
      }).join('');
      return body?'<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">'+esc(t.title)+
        '对比</div><div class="table-wrap"><table class="paired-evidence-table"><thead><tr><th>对象</th><th>指标</th>'+
        `<th>${own}</th><th>${peer}</th><th>差值（${own}−${peer}）</th></tr></thead><tbody>`+body+'</tbody></table></div></div>':'';
    }).join('');
const targetOnly=matched?"":`${Array.isArray(fact.functions)&&fact.functions.length?`<div class="table-wrap"><table><thead><tr><th>函数／阶段</th><th>调用次数</th><th>Running</th><th>总时长</th></tr></thead><tbody>${fact.functions.slice(0,5).map(v=>`<tr><td>${esc(v.function_name)}</td><td>${esc(v.cnt??"未提供")}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.total_time))}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(fact.blockers)&&fact.blockers.length?`<div class="table-wrap"><table><thead><tr><th>阻塞线程</th><th>阻塞</th><th>Running</th><th>Runnable</th><th>D</th><th>IO</th><th>caller</th></tr></thead><tbody>${fact.blockers.slice(0,5).map(v=>`<tr><td>${esc(v.thread_name)}</td><td>${esc(num(v.cost))}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.runnable_time))}</td><td>${esc(num(v.d_time??v.interrupt_sleep_time))}</td><td>${esc(num(v.io_time??v.io_cost))}</td><td>${esc(v.caller||'未提供')}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(fact.io_file)&&fact.io_file.length?`<div class="table-wrap"><table><thead><tr><th>其他IO文件</th><th>次数</th><th>影响时长</th></tr></thead><tbody>${fact.io_file.slice(0,5).map(v=>`<tr><td>${esc(v.path)}</td><td>${esc(v.count??"未提供")}</td><td>${esc(num(v.impact_duration_ms))}</td></tr>`).join("")}</tbody></table></div>`:""}${Array.isArray(fact.high_load_threads)&&fact.high_load_threads.length?`<div class="table-wrap"><table><thead><tr><th>高负载线程</th>${fact.high_load_threads.some(v=>v.running_time!=null)?'<th>CPU占用时长</th>':''}<th>等效大核运行时长</th></tr></thead><tbody>${fact.high_load_threads.slice(0,5).map(v=>`<tr><td>${esc(v.thread_name)}</td>${fact.high_load_threads.some(v=>v.running_time!=null)?`<td>${esc(num(v.running_time))}</td>`:''}<td>${esc(equivalentRunningText(v))}</td></tr>`).join("")}</tbody></table></div>`:""}`;
    if(!ready&&!members&&!builds&&!lockEvidence&&!ioEvidence&&!fileContext&&!comparison&&!fileTable&&!otherFunctions&&!targetOnly)return "";
    return `<div class="root-cause-evidence"><div class="root-cause-evidence-label">关键证据</div>${ready}${builds}${members}${lockEvidence}${ioEvidence}${fileContext}${comparison}${fileTable}${otherFunctions}${targetOnly}</div>`;
  }

  function mergedConclusionDetails(cause){
    const merged=cause.merged_explanations||[];
    const locks=merged.filter(row=>row.lock_group);
    const records=merged.filter(row=>!row.lock_group);
    const lockEvidence=locks.map(row=>{
      const details=(row.lock_owners||[]).map(owner=>{
        const chain=(row.blocking_chain||[]).find(item=>item.relation==='lock_wait_dependency' && item.thread_id===owner.thread_id);
        const states=chain?.result?.states_ns;
        const times=[['runnable','就绪等待'],['running','运行'],['sleep','睡眠'],['io','I/O 等待'],['d','不可中断等待']]
          .filter(([key])=>states?.[key]>0).map(([key,label])=>label+' '+(states[key]/1e6).toFixed(3)+' ms');
        const identity=owner.owner_tid_raw!=null?'锁记录 ID '+owner.owner_tid_raw+' · ':'';
        const role=owner.owner_source==='wakeup_edge'?'实际唤醒方（持锁未确认）':owner.activity_status==='observed'?'采样持锁者':'持锁者待确认';
        return `<div>${esc(identity+role)} ${esc(owner.thread_name||'')} · TID ${esc(owner.thread_id??'未知')} ${esc(times.join(' · '))}</div>`;
      }).join('');
      return `<div class="analysis-result-evidence"><strong>${esc(row.lock_group[1]||row.root_cause)}</strong> · 同组等待合计 ${esc(displayNumber(row.impact_duration_ms))} ms（与主结论有重叠，不累加）${details||esc(row.evidence||'')}</div>`;
    }).join('');
    if(!records.length)return lockEvidence;
    const roles={frame_thread:'帧内线程',blocking_dependency:'上游阻塞线程',unresolved:'关联待确认'};
    return lockEvidence+`<details class="analysis-result-evidence"><summary>其他来源的证据</summary>${records.map(row=>{
      const tid=row.root_cause_thread_id??row.thread_id;
      const context=[roles[row.root_cause_scope]||'',tid!=null?`TID ${tid}`:'',
        row.analysis_context==='pre_frame'?'帧前工作':'',
        row.impact_duration_ms!=null?`${displayNumber(row.impact_duration_ms)} ms`:''].filter(Boolean).join(' · ');
      return `<div><strong>${esc(context||row.root_cause||'补充证据')}</strong>${row.evidence?`<p>${esc(row.evidence)}</p>`:''}</div>`;
    }).join('')}</details>`;
  }

  function optimizationProposalList(proposals){
    if(!SHOW_OPTIMIZATION_SOLUTIONS)return '';
    // Native readiness remains authoritative. This only decides whether an
    // already saved proposal has enough concrete content for a compact card.
    const text=value=>typeof value==='string'?value.trim():'';
    const rows=(Array.isArray(proposals)?proposals:[]).filter(p=>
      p?.readiness==='ready_for_implementation' && text(p.change_target) &&
      text(p.before_after_behavior?.after) &&
      (Array.isArray(p.verification_plan)&&p.verification_plan.some(v=>text(v))) &&
      (p.preconditions==null||Array.isArray(p.preconditions)) &&
      !(p.preconditions||[]).some(c=>!c||['unknown','failed','unverified'].includes(c.status)));
    if(!rows.length)return '';
    const compact=value=>{const raw=text(value);return raw.length>240?raw.slice(0,240)+'…':raw;};
    return `<section class="analysis-result-group"><div class="analysis-result-group-title">处理建议</div>${rows.slice(0,2).map(p=>{
      const action=text(p.before_after_behavior.after),verify=p.verification_plan.find(v=>text(v));
      const boundaries=[...(Array.isArray(p.counterexamples)?p.counterexamples:[]),
        ...(Array.isArray(p.risks)?p.risks:[])].filter(v=>text(v));
      return `<article class="frame-actionable-advice"><strong>${esc(p.title||'具体处理建议')}</strong>
        <p><b>改哪里：</b>${esc(p.change_target)}</p>
        <p><b>怎么改：</b><span title="${esc(action)}">${esc(compact(action))}</span></p>
        <p><b>怎么验：</b><span title="${esc(verify)}">${esc(compact(verify))}</span></p>
        ${boundaries.length?`<details><summary>适用边界与风险</summary>${boundaries.map(v=>`<p>${esc(v)}</p>`).join('')}</details>`:''}
        <small>具备实施条件；未记录实施和收益验证。</small></article>`;
    }).join('')}</section>`;
  }

  function sourceCodeGuidance(cause){
    const guides=[cause,...(Array.isArray(cause?.merged_explanations)?cause.merged_explanations:[])]
      .map(row=>row?.code_guidance).filter(Boolean);
    const seen=new Set();
    return guides.filter(guide=>{const key=JSON.stringify(guide);if(seen.has(key))return false;seen.add(key);return true;}).map(guide=>{
      const locations=(guide.implementation_locations||[]).filter(row=>
        /^https:\/\/(?:github\.com|android\.googlesource\.com)\//.test(row.url||''));
      if(!locations.length)return '';
      return `<details class="analysis-result-evidence"><summary>源码依据（上游参考）</summary>${locations.map(row=>`<p><a href="${esc(row.url)}" target="_blank" rel="noopener noreferrer">${esc(row.symbol||row.path)}${row.line?` · L${esc(row.line)}`:''}</a><br><small>${esc(row.path)} · ${esc((row.commit||'').slice(0,12))}</small></p>`).join('')}${SHOW_OPTIMIZATION_SOLUTIONS&&guide.direction?`<p>${esc(guide.direction)}</p>`:''}${SHOW_OPTIMIZATION_SOLUTIONS&&guide.verification?`<p><strong>验证：</strong>${esc(guide.verification)}</p>`:''}</details>`;
    }).join('');
  }

  function workerEvidence(cause){
    const detail=cause?.investigation_detail||{};
    if(detail.worker_tid==null)return '';
    const records=[{thread_id:detail.worker_tid,analysis:detail.worker_analysis||[],activity_status:'observed',ipc:true}];
    const stateNames={running:'Running',runnable:'Runnable',sleep:'Sleep',d:'D',io:'IO'};
    return `<details class="analysis-result-evidence" open><summary>IPC／任务依赖线程证据</summary><p>等待方 TID ${esc(cause.waiting_thread_id??'未提供')} → 服务／工作线程 TID ${esc(detail.worker_tid)}；关联 ${esc(detail.id||'未提供')}</p>${records.map(owner=>{
      const analyses=Array.isArray(owner.analysis)?owner.analysis:[];
      const missing={owner_process_or_lifetime_unconfirmed:'进程或生命周期未确认，需核对线程ID映射',linux_owner_tid_unconfirmed:'Linux线程ID未确认',owner_query_budget:'本轮有界查询预算已用完',no_observed_blocking_interval:'没有已观测阻塞区间'};
      return `<div><strong>${esc(owner.thread_name||'线程')}（TID ${esc(owner.thread_id??'未确认')}）</strong>${analyses.length?analyses.map(row=>{
        const root=row.running_conclusion||{},work=root.function;
        const state=Object.entries(stateNames).filter(([key])=>Number.isFinite(row.states_ns?.[key])).map(([key,label])=>`${label} ${displayNumber(row.states_ns[key]/1e6)} ms`).join('；');
        const supply=Number.isFinite(row.frequency_coverage)&&row.frequency_coverage>0&&Number.isFinite(row.compute_supply_ratio)?`<p>频点覆盖 ${esc(displayNumber(row.frequency_coverage*100))}%；运行区间供给 ${esc(displayNumber(row.compute_supply_ratio*100))}%</p>`:'';
        return `<p>${esc(state)}</p>${supply}${root.status==='supported'&&work?`<p>实际工作：${esc(work)}；独占 Running ${esc(displayNumber((root.impact_duration_ns||0)/1e6))} ms</p>`:root.status==='supported'&&root.mechanism==='cpu_supply'?`<p>供给不足；估算差距 ${esc(displayNumber((root.impact_duration_ns||0)/1e6))} ms</p>`:root.status==='supported'?'<p>该线程的深入分析结论见上方调查说明。</p>':'<p>具体CPU调用原因尚未确认，状态事实保留。</p>'}`;
      }).join(''):`<p>${esc(missing[owner.activity_reason]||'未取得该等待区间的活动证据')}</p>`}${owner.ownership_boundary?'<small>采样持锁者在等待期间的活动，不证明其连续持有整段锁。</small>':''}</div>`;
    }).join('')}${Array.isArray(detail.evidence_refs)&&detail.evidence_refs.length?`<details><summary>原始证据引用</summary>${esc(detail.evidence_refs.join('；'))}</details>`:''}</details>`;
  }

  function analysisResultList(results, title, evidenceFacts, matched, summary='',reverse=false){
    const [own,peer]=reverse?['基线','目标']:['目标','基线'];
    function investigationDetails(cause){
      const original=cause.evidence_details?`<details class="analysis-result-evidence"><summary>完整调查记录</summary><p>${esc(cause.evidence_details)}</p></details>`:'';
      const mechanism=cause.root_cause_id?.replace(/^blocker_/,'');
      const idle=mechanism==='cpu_not_migrated_to_higher_capacity';
      const detail=cause.investigation_detail;
      const occupantTable=detail=>detail?.top_occupants_by_cpu?.length?
        `<div class="table-wrap"><table class="cpu-occupants">
          <thead><tr><th>候选核</th><th>占用时长前三名（仅计实测重叠区间）</th></tr></thead>
          <tbody>${detail.top_occupants_by_cpu.slice(0,5).map(core=>`<tr><td>CPU ${esc(core.cpu)}</td><td>${core.threads.map(t=>
            `<span>${esc(t.thread_name||'')}（TID ${esc(t.thread_id)}） ${(t.occupied_ns/1e6).toFixed(3)} ms</span>`).join('、')}</td></tr>`).join('')}</tbody></table></div>`:
        '<div class="muted">未记录完整占用时长，无法排名。</div>';
      const participants=matched?[...(cause.target_occupant_groups||[]).map(p=>({...p,side:'目标帧'})),
        ...(cause.baseline_occupant_groups||[]).map(p=>({...p,side:'基线帧'}))]:cause.occupant_groups;
      if(matched&&participants.length){
        const byCpu=new Map();
        for(const p of participants){
          const role=p.role==='blocker'?'阻塞线程':p.role==='main'?'主线程':'渲染线程';
          for(const core of p.top_occupants_by_cpu||[]){
            if(!byCpu.has(core.cpu))byCpu.set(core.cpu,{'目标帧':[],'基线帧':[]});
            const title=p.side+role+'（TID '+esc(p.thread_id)+'）核簇供给损失 '+(p.loss_us/1000).toFixed(3)+' ms';
            const threads=core.threads.map(t=>esc(t.thread_name||'')+'（TID '+esc(t.thread_id)+'） '+(t.occupied_ns/1e6).toFixed(3)+' ms');
            byCpu.get(core.cpu)[p.side].push([title,...threads].join('<br>'));
          }
        }
        if(byCpu.size)return original+'<div class="root-cause-evidence"><div class="table-wrap">'+
          '<table class="paired-evidence-table cpu-occupants"><thead><tr><th>候选核</th><th>'+own+'</th><th>'+peer+'</th></tr></thead><tbody>'+
          [...byCpu].slice(0,5).map(([cpu,cell])=>'<tr><td>CPU '+esc(cpu)+'</td><td>'+(cell['目标帧'].join('<br>')||'未提供')+
            '</td><td>'+(cell['基线帧'].join('<br>')||'未提供')+'</td></tr>').join('')+'</tbody></table></div>'+
          '</div>';
      }
      const tables=participants?.length?participants.map(p=>
        `<div class="root-cause-evidence-title">${p.side||''}${p.role==='blocker'?'阻塞线程':p.role==='main'?'主线程':'渲染线程'}（TID ${esc(p.thread_id)}）核簇供给损失 ${(p.loss_us/1000).toFixed(3)} ms</div>`+occupantTable(p)
      ).join(''):idle?'':occupantTable(detail);
      const ranking=tables?`<div class="root-cause-evidence">${tables}</div>`:'';
      if((!idle&&mechanism!=='cpu_higher_capacity_occupied')||!detail?.placements?.length)
        return original+(participants?.length?ranking:'');
      const parent=cause.investigation_parent;
      const dependency=parent?.family==='wakeup_dependency' && !cause.thread_name && (idle || !parent.contribution_ns)?
        `<div class="analysis-result-evidence">依赖线程 ${esc(parent.worker_name||'')} TID ${esc(parent.worker_tid)}${parent.waiting_thread_id!=null?' · 等待方 TID '+esc(parent.waiting_thread_id):''}</div>`:'';


      function cpuList(values){
        const ids=[...new Set(values)].sort((a,b)=>a-b),parts=[];
        for(let i=0;i<ids.length;i++){
          const first=ids[i];
          while(ids[i+1]===ids[i]+1)i++;
          parts.push(first===ids[i]?first:`${first}${ids[i]===first+1?'、':'–'}${ids[i]}`);
        }
        return 'CPU '+esc(parts.join('、'));
      }

      // Keep each switch-in context separate. Samples may be truncated, so never sum their durations.
      const groups=new Map(),observed=new Set();
      for(const sample of detail.placements){
        const allowed=sample.next_info?.allowed_cpus,higher=sample.allowed_higher_capacity_cpus;
        if(!allowed?.length||!higher?.length||sample.cpu==null||
            (idle?sample.idle_cpu?.cpu==null:!sample.occupied_cpus?.length))return original;
        const key=JSON.stringify([sample.cpu,allowed,higher]);
        if(!groups.has(key))groups.set(key,{cpu:sample.cpu,allowed,higher,cores:new Set()});
        for(const core of idle?[sample.idle_cpu]:sample.occupied_cpus){
          observed.add(core.cpu);
          groups.get(key).cores.add(core.cpu);
        }
      }
      const rows=[...groups.values()];
      const summary=[detail.placements_truncated?'部分调度样例':'调度样例',
        '实际运行 '+cpuList(rows.map(row=>row.cpu)),cpuList(observed)+(idle?' 空闲':' 被占用')];
      const body=rows.slice(0,5).map(({cpu,allowed,higher,cores})=>{
        return `<tr><th scope="row">CPU ${esc(cpu)}</th><td>${cpuList(allowed)}</td><td>${cpuList(higher)}</td>${idle?'<td>'+cpuList(cores)+'</td>':''}</tr>`;
      }).join('');
      const notes=[
        detail.topology_basis==='trace_observed_frequency_estimate'?'核算力排序按本 Trace 观测频率估算。':'',
        detail.placements_truncated?'实测重叠时长按全部已确认区间计算。':'',
        esc(detail.causal_limit||'')
      ].join('');
      return `${dependency}<details class="analysis-result-evidence placement-samples"><summary>${summary.join(' · ')}</summary>
        <div class="frame-scheduler-table-wrap"><table class="frame-scheduler-table">
          <thead><tr><th scope="col">实际运行</th><th scope="col">next_info 允许</th><th scope="col">高算力候选</th>${idle?'<th scope="col">空闲核</th>':''}</tr></thead>
          <tbody>${body}</tbody></table></div>${ranking}
        ${notes?`<div class="muted">${notes}</div>`:''}${idle?original:""}</details>`;
    }
    function frequencyCapEvidence(cause){
      if(cause.root_cause_id!=='resource_frequency_cap')return '';
      const detail=cause.investigation_detail||{},groups=new Map();
      for(const interval of detail.intervals||[]){
        const cap=interval.frequency_cap;
        if(!Number.isFinite(cap)||cap<=0)continue;
        const owner=Number.isInteger(interval.domain_id)&&interval.domain_id>=0?`调频域 ${interval.domain_id}`:
          Number.isInteger(interval.cpu)&&interval.cpu>=0?`CPU ${interval.cpu}`:'';
        if(!groups.has(owner))groups.set(owner,new Set());
        groups.get(owner).add(cap);
      }
      if(!groups.size&&Number.isFinite(detail.frequency_cap)&&detail.frequency_cap>0)
        groups.set('',new Set([detail.frequency_cap]));
      const points=[...groups].map(([owner,caps])=>[owner,[...caps].sort((a,b)=>a-b)
        .map(cap=>`${cap/1000} MHz`).join('、')].filter(Boolean).join(' '));
      return `<div class="analysis-result-evidence">${esc(points.length?'频率上限：'+points.join('；'):'频率上限未记录')}</div>`;
    }
    const seen=new Set();
    // Keep independently measured lock groups; retain original evidence ranks.
    const rows=Array.isArray(results)?results.filter(r=>{
      if(r.attribution_group)return true;
      const key=r.lock_group?JSON.stringify([r.root_cause_id,r.lock_group,r.root_cause_thread_id??r.thread_id]):r.root_cause;
      if(seen.has(key))return false;
      seen.add(key);
      return true;
    }).filter((row,i)=>i<5||row.attribution_group==='trace_truncated'):[];
    if(!rows.length&&!summary)return "";
    const facts=Array.isArray(evidenceFacts)?evidenceFacts:[];
    const usedFacts=new Set();
    const resultItem=(index,body)=>`<article class="analysis-result-item">
      <div class="analysis-result-index">${esc(index)}</div>
      <div class="analysis-result-body">${body}</div>
    </article>`;
    return `<div class="analysis-result-group">
      <div class="analysis-result-group-title">${esc(title)}</div>
      <div class="analysis-result-list">
        ${summary?resultItem(rows.length?'Δ':1,summary):''}
        ${rows.map((r,idx)=>{
          const issue=!r.attribution_group&&runtimeIssue(r.root_cause_id);
          const name=issue?issue.join('·'):r.trace_point?r.root_cause:r.attribution_group?r.levels.map(level=>causeTitle(level)).join('·'):causeTitle(r.root_cause||"待确认");
          let fact;
          if(r.attribution_group){
            const candidates=facts.filter(f=>r.root_cause_id&&f.root_cause_id===r.root_cause_id&&
              (!f.root_cause_scope||f.root_cause_scope===r.root_cause_scope)&&
              (f.thread_id==null||r.thread_id==null||f.thread_id===r.thread_id)&&
              (!f.native_decision_id||!r.native_decision_id||f.native_decision_id===r.native_decision_id));
            const saved=candidates.length===1?candidates[0]:candidates.find(f=>f.native_decision_id&&f.native_decision_id===r.native_decision_id)||
              candidates.find(f=>!f.native_decision_id&&Number(f.rank)===Number(r.rank));
            if(saved&&!usedFacts.has(saved)){
              usedFacts.add(saved);
              fact=saved;
            }
            if(r.other_functions?.length&&(r.load_worker||!fact?.other_functions?.length))fact={...fact,other_functions:r.other_functions};
            if(r.comparison_tables?.length)fact={...fact,comparison_tables:r.comparison_tables};
          }else if(!r.state_supplement){
            fact=facts.find(f=>f.root_cause_id&&f.root_cause_id===r.root_cause_id)||facts.find(f=>Number(f.rank)===Number(r.rank??results.indexOf(r)+1));
          }
          const dependencyOccupancy=r.investigation_parent?.family==='wakeup_dependency' &&
            r.investigation_parent.contribution_ns && r.measurement_basis==='running_with_all_allowed_higher_capacity_occupied';
      const waits=(r.waitDetails||[]).map(w=>'<div class="analysis-result-evidence" data-wait-change><strong>'+
        esc(w.title)+'</strong>　'+esc(w.text)+'</div>');
      return resultItem(r.report_rank??idx+1,`
            <button type="button" class="pager-btn share-cause" data-share-row="${results.indexOf(r)}"
              data-share-rank="${esc(r.rank??'')}" data-share-kind="${matched?'difference':r.attribution_group?'ledger':'saved'}">传递问题</button>
            <div class="analysis-result-root" title="${esc(r.root_cause||'')}">${esc(name)}</div>
              ${frequencyCapEvidence(r)}
              ${dependencyOccupancy&&r.attribution_group?'<div class="analysis-result-evidence">影响时长 '+esc(r.amount)+'</div>':''}
              ${dependencyOccupancy?
                `<div class="analysis-result-evidence">等待方 TID ${esc(r.investigation_parent.waiting_thread_id)} 与依赖线程 ${esc(r.investigation_parent.worker_name||'')} TID ${esc(r.investigation_parent.worker_tid)} 关联的等待共 ${displayNumber(r.investigation_parent.contribution_ns/1e6)} ms。其中 ${displayNumber(r.impact_duration_ns/1e6)} ms 内，依赖线程运行在低算力核，允许切入的高算力核均忙。</div>`:
                r.evidence?`<div class="analysis-result-evidence">${esc(r.evidence)}</div>`:""}
        ${waits.slice(0,3).join('')}
        ${waits.length>3?'<details class="analysis-result-evidence"><summary>其余 '+(waits.length-3)+' 项阻塞增量</summary>'+waits.slice(3).join('')+'</details>':''}
        ${r.summary_evidence?'<div class="analysis-result-evidence">'+esc(r.summary_evidence)+'</div>':''}
              ${investigationDetails(r)}
            ${workerEvidence(r)}
            ${mergedConclusionDetails(r)}
            ${sourceCodeGuidance(r)}
            ${Array.isArray(r.priority_competitors)&&r.priority_competitors.length?`<div class="table-wrap"><table><thead><tr><th>Runnable 期间占用 CPU 的线程</th><th>线程 ID</th><th>占用时长</th></tr></thead><tbody>${r.priority_competitors.slice(0,5).map(row=>`<tr><td>${esc(row.thread_name||'未知线程')}</td><td>${esc(row.thread_id??'-')}</td><td>${esc(displayNumber(Number(row.running_ns||0)/1e6))} ms</td></tr>`).join('')}</tbody></table></div>`:""}
            ${compactCauseEvidence(fact,matched,r,reverse)}
          `);
        }).join("")}
      </div>
    </div>`;
  }


  const issueFramesByKey=new Map(items.map(item=>[String(item.frame_key),item]));
  function functionNameFromFrameKey(frameKey){
    const item=issueFramesByKey.get(String(frameKey));
    if(item)return item.interval_label || frameDisplayName(item);
    const value=String(frameKey||"");
    if(value.startsWith('observation-'))return '帧号未关联';
    const separator=value.indexOf("::");
    return separator>=0?value.slice(separator+2):value;
  }

  function frameIdentityLabel(data){
    const harmony=['harmony','openharmony'].includes(data?.platform);
    const useVsyncId=harmony||!data?.platform;
    if(data?.frame_display_name){
      const label=String(data.frame_display_name);
      return useVsyncId?label.replace(/(^|、)ReceiveVsync (\d+)(?=、|$)/g,'$1vsyncId:$2'):label;
    }
    if(harmony||/^\s*(?:H:)?(?:OnVsyncEvent|ReceiveVsync)\b/i.test(data?.function_name||"")) {
      const ids=String(data?.vsync_id??"").split('、').filter(Boolean);
      const prefix=useVsyncId?'vsyncId:':'ReceiveVsync ';
      return ids.length?ids.map(id=>/^\d+$/.test(id)?prefix+id:`ReceiveVsync（帧号未关联，${id}）`).join('、'):'ReceiveVsync（帧号未关联）';
    }
    return String(data?.frame_display_name || data?.function_name || data?.vsync_id || "未提供");
  }
  function frameDisplayName(item,index){
    return frameIdentityLabel(item?.target || item);
  }


  function baselineTraceButtons(traces=[],current,matchedFrame,marker="匹配帧"){
    const urlFor=frame=>(frame?.source_id&&traces.find(t=>t.source_id===frame.source_id)?.trace_url)||
      frame?.trace_url;
    const matchedUrl=urlFor(matchedFrame);
    const urls=[...new Set([...traces.map(t=>t.trace_url),matchedUrl,urlFor(current)].filter(Boolean))];
    if(!urls.length)return current?'<button type="button" class="trace-open-btn" disabled title="未提供该帧原始 Trace 链接">打开 Trace（未提供）</button>':'';
    return urls.map((url,index)=>`<a class="trace-open-btn${url===matchedUrl?' trace-matched':''}" href="${esc(url)}" target="_blank" rel="noopener noreferrer">打开 Trace${urls.length>1?' '+(index+1):''}${url===matchedUrl?' · '+marker:''}</a>`).join(' ');
  }

  function traceOpenButton(frameData){
    return baselineTraceButtons([],frameData);
  }

  function cpuStageContext(frame,label){
    const rows=frame?.stage_context;
    if(!Array.isArray(rows)||!rows.length)return '';
    const duration=row=>typeof row.stage_elapsed_ns==='number'&&Number.isFinite(row.stage_elapsed_ns)?(row.stage_elapsed_ns/1e6).toFixed(3):'未提供';
    return `<details class="analysis-result-group"><summary>${esc(label)}关联阶段上下文</summary><table><thead><tr><th>阶段</th><th>线程</th><th>阶段耗时（ms）</th></tr></thead><tbody>${rows.slice(0,5).map(row=>`<tr><td>${esc(row.root_cause)}</td><td>${esc(row.thread_id??'未提供')}</td><td>${esc(duration(row))}</td></tr>`).join('')}</tbody></table></details>`;
  }
  function frameKeyEvidence(i){
    if(!SHOW_FRAME_KEY_EVIDENCE)return '';
    const facts=(i.key_evidence||[]).filter(f=>(f.functions||[]).length||(f.blockers||[]).length||(f.io_file||[]).length||(f.high_load_threads||[]).length);
    if(!facts.length&&!(i.key_evidence||[]).some(f=>(f.comparison_tables||[]).some(t=>t.rows?.length)))return '';
    const val=v=>v==null?'未提供／未对应':typeof v==='number'?esc(displayNumber(v)):esc(v);
    const labels={cnt:'调用次数',running_time:'Running',total_time:'总时长',cost:'阻塞时长',runnable_time:'Runnable',sleep_time:'Sleep',d_time:'D',io_time:'IO',caller:'caller',count:'次数',cpu_load:'等效大核运行时长'};
    const factDiff=(i.key_evidence||[]).map(f=>(f.comparison_tables||[]).map(t=>`<h4>根因 ${esc(f.rank)} · ${esc(t.title)}对比</h4><div class="table-wrap"><table><thead><tr><th>对象</th><th>指标</th><th>目标</th><th>基线</th><th>差值（目标−基线）</th></tr></thead><tbody>${t.rows.slice(0,5).map(r=>`<tr><td>${esc(r.name)}</td><td>${esc(labels[r.metric]||r.metric)} ${esc(r.unit)}</td><td>${val(r.target)}</td><td>${val(r.baseline)}</td><td>${r.delta==null?'不可计算':val(r.delta)}</td></tr>`).join('')}</tbody></table></div>`).join('')).join('');
    const num=v=>v==null?'未提供':displayNumber(v)+' ms';
    return `<details class="frame-key-evidence" open><summary>关键证据 · ${esc(frameDisplayName(i,0))}</summary>${factDiff}${(i.baseline_match?.matched?[]:facts).map(f=>`<div class="evidence-fact"><span class="muted">根因 ${esc(f.rank??"")} · 支撑数据</span>${Array.isArray(f.functions)&&f.functions.length?`<div class="table-wrap"><table><thead><tr><th>函数／阶段</th><th>调用次数</th><th>Running</th><th>总时长</th></tr></thead><tbody>${f.functions.slice(0,5).map(v=>`<tr><td>${esc(v.function_name)}</td><td>${esc(v.cnt??"未提供")}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.total_time))}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(f.blockers)&&f.blockers.length?`<div class="table-wrap"><table><thead><tr><th>阻塞主线程的线程</th><th>阻塞时长</th><th>Running</th><th>Runnable</th><th>Sleep</th><th>D</th><th>IO</th><th>caller</th></tr></thead><tbody>${f.blockers.slice(0,5).map(v=>`<tr><td>${esc(v.thread_name)}</td><td>${esc(num(v.cost))}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.runnable_time))}</td><td>${esc(num(v.sleep_time))}</td><td>${esc(num(v.d_time??v.interrupt_sleep_time))}</td><td>${esc(num(v.io_time??v.io_cost))}</td><td>${esc(v.caller||'未提供')}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(f.io_file)&&f.io_file.length?`<div class="table-wrap"><table><thead><tr><th>其他IO文件</th><th>次数</th><th>影响时长</th></tr></thead><tbody>${f.io_file.slice(0,5).map(v=>`<tr><td>${esc(v.path)}</td><td>${esc(v.count??"未提供")}</td><td>${esc(num(v.impact_duration_ms))}</td></tr>`).join("")}</tbody></table></div>`:""}${Array.isArray(f.high_load_threads)&&f.high_load_threads.length?`<div class="table-wrap"><table><thead><tr><th>高负载线程</th><th>等效大核运行时长</th></tr></thead><tbody>${f.high_load_threads.slice(0,5).map(v=>`<tr><td>${esc(v.thread_name)}</td><td>${esc(equivalentRunningText(v))}</td></tr>`).join("")}</tbody></table></div>`:""}</div>`).join('')}</details>`;
  }
  function targetFrameAnalysis(target, title, evidence, attribution=frameAttributionRows(target)){
    if(attribution?.[0]?.root_cause_id==='trace_truncated'&&attribution[0].impact_us==null){
      const cut=attribution[0];
      return `<div class="analysis-result-group"><div class="analysis-result-group-title">${esc(title.replace('根因','证据'))}</div><strong>${esc(cut.root_cause)}</strong><p class="analysis-result-evidence">${esc(cut.evidence)}</p></div>`;
    }
    if(attribution?.length){
      if(target.trace_loss_observed&&!attribution.some(r=>[r.evidence,r.summary_evidence].some(s=>s?.includes('Trace 完整性不足')))){
        const first=attribution[0];
        first.evidence='Trace 完整性不足；以下为调查记录，估算时长仅供参考。'+first.evidence;
      }
      return analysisResultList(attribution,title,evidence?.length?evidence:target.key_evidence||[],false);
    }
    const local=target?.frame_local_observation;
    const observed=local?.domain==='frame_local_absolute';
    const saved=target?.analysis_results||[];
    const rows=observed?[local,...saved.filter(r=>r.state_supplement)]:saved;
    if(rows.length&&rows.every(r=>/(?:原因|根因)待确认$/.test(r.root_cause))){
      const notes=rows.flatMap(r=>[r.evidence,r.evidence_details]).filter(Boolean);
      return analysisResultList([{root_cause:'原因待确认',causal_claim:false,
        evidence:[...new Set(notes)].join('\n')||'现有证据不足，无法确定具体原因。'}],title,[],false);
    }
    const pending=r=>r.state_supplement&&/(?:原因|根因)待确认$/.test(r.root_cause);
    const owner=rows.find(r=>!r.state_supplement&&r.root_cause_id!=='unknown'&&r.root_cause&&
      !/(?:原因|根因)待确认$/.test(r.root_cause)&&!['candidate','insufficient','unavailable'].includes(r.status));
    let visible=rows;
    if(owner&&rows.some(pending)){
      const details=[owner.evidence_details,...rows.filter(pending).map(r=>r.evidence)].filter(Boolean).join('\n');
      visible=rows.filter(r=>!pending(r)).map(r=>r===owner?{...r,evidence_details:details}:r);
    }
    return analysisResultList(visible,observed?"帧内执行观测（不表示版本劣化）":title,observed?[]:evidence||[],false);
  }
  function pairedFrameAnalysis(item){
    const names=item.comparison_direction==='baseline_to_target'?['基线帧','目标帧']:['目标帧','基线帧'];
    return `<div class="frame-analysis-columns">${names.map((name,index)=>{
      const analysis=targetFrameAnalysis(index?item.baseline:item.target,name+'根因',index?[]:item.key_evidence);
      return `<section class="frame-analysis-column" aria-label="${name}分析">${analysis||`<div class="analysis-result-group"><div class="analysis-result-group-title">${name}根因</div><p class="muted">未提供该${name}的分析结论。</p></div>`}</section>`;
    }).join('')}</div>`;
  }
  function legacyDifferenceRows(item){
    const duration=item.target?.frame_duration_ms;
    if(!(duration>0))return [];
    const thresholdNs=Math.ceil(duration*1000/20)*1000;
    return (item.difference_results||[]).flatMap(row=>{
      const levels=row.levels??row.root_cause.split('·');
      if(row.state_supplement||levels.length<2||!(row.impact_duration_ns>=thresholdNs))return [];
      return [differenceRow({...row,levels},row.baseline_contribution_ns===0)];
    });
  }

  function frameDifferenceAnalysis(i){
    const reverse=i.comparison_direction==='baseline_to_target';
    const [own,peer]=reverse?['基线','目标']:['目标','基线'];
    const heading=reverse?'差异分析 · 基线 − 目标':'差异分析';
    const investigation=i.difference_investigation||{};
    const {status,explained_ns,unexplained_ns}=investigation;
    const difference=framePairAttribution(i);
    if(difference?.status==='trace_truncated'){
      const side=(difference.side==='baseline'?peer:own)+'帧';
      return '<div class="analysis-result-group"><div class="analysis-result-group-title">差异分析</div><p class="muted">'+side+'被 Trace 截断，证据不完整，无法归因整帧差异。</p></div>';
    }
    if(difference?.status==='new_frame'){
      const title='差异分析 · 新增问题（未匹配基线帧） · +'+(difference.duration_us/1000).toFixed(3)+' ms';
      const rows=displayedFrameRows(i);
      if(!rows?.length)
        return `<div class="analysis-result-group"><div class="analysis-result-group-title">${esc(title)}</div><p class="muted">未匹配基线，按零记账。暂无可展示的劣化根因。</p></div>`;
      return targetFrameAnalysis(i.target,title,i.key_evidence,rows);
    }
    if(!hasFrameMatch(i))return '';
    if(difference?.status==='measured'){
      const rows=displayedFrameRows(i);
      const scope=difference.window_basis_changed?' · 两侧帧窗口口径不同':'';
      if(!rows?.length)
        return '<div class="analysis-result-group"><div class="analysis-result-group-title">'+heading+scope+'</div><p class="muted">'+esc(emptyFrameDifference(difference))+'</p></div>';
      const net=reverse?' · '+(difference.duration_us>0?'+':'')+(difference.duration_us/1000).toFixed(3)+' ms':'';
      const title=heading+net+(difference.duration_us<0?" · 整帧耗时下降，以下为局部劣化":"");
      return analysisResultList(rows,title+scope,i.key_evidence||[],true,'',reverse);
    }
    if(status==='baseline_jank_not_compared'||difference?.status==='incompatible_frame_scope')return '';
    const current=i.target?.frame_duration_ms,base=i.baseline?.frame_duration_ms;
    const results=i.conclusion_mode==='difference'?legacyDifferenceRows(i):[];
    const signed=ms=>(ms>0?'+':'')+ms.toFixed(3)+' ms';
    const attr=investigation.attribution;
    if(attr?.schema==='frame-delta-attribution/2'||attr?.schema==='frame-delta-attribution/1'){
      const phase={before_callback:'回调前',callback:'回调内',after_callback:'回调后',whole_frame:'整个窗口'};
      const state={running:'Running',runnable:'Runnable',sleep:'Sleep',d:'D',io:'IO'};
      const ms=ns=>(ns/1e6).toFixed(3)+' ms',change=ns=>signed(ns/1e6);
      const describe=rows=>rows.map(([key,value])=>state[key]+' '+change(value)).join(' · ');
      const p=attr.primary;
      const lines=[];
      let lead='耗时变化';
      const cause=attr.matched_rank&&results?.find(row=>row.rank===attr.matched_rank);
      if(p?.state){
        lead=cause?cause.root_cause:'差异原因待确认';
        if(p.phase!=='whole_frame')lines.push(phase[p.phase]+' '+change(p.phase_delta_ns));
        lines.push(phase[p.phase]+'主线程 '+state[p.state]+' '+change(p.delta_ns)+'（从 '+ms(p.baseline_ns)+' 增至 '+ms(p.target_ns)+'）');
        if(p.kind==='unknown_cpu_execution'){
          lines.push('该阶段无具体函数点位覆盖的 Running '+change(p.unmarked_delta_ns)+'，尚不能定位到具体函数。');
        }else if(p.state==='sleep'&&!cause){
          lines.push('等待变长，尚不能将全部增量归到具体依赖线程或锁。');
        }
      }else if(p?.kind==='scheduler_gap'){
        lead=p.label||'主线程调度记录不完整';
        if(p.phase!=='whole_frame'){
          lines.push(phase[p.phase]+' '+change(p.phase_delta_ns));
          const observed=attr.phases.find(r=>r.phase===p.phase).state_deltas_ns;
          const measured=describe(Object.entries(observed).filter(([,n])=>Math.abs(n)>=500).sort((a,b)=>b[1]-a[1]));
          if(measured)lines.push('该阶段主线程已记录的变化　'+measured);
        }
      }else if(status==='no_regression')lead='未观察到帧时长劣化';
      if(status==='incomplete')lines.push('调度记录缺失（'+own+' '+ms(attr.target_unknown_ns)+'，'+peer+' '+ms(attr.baseline_unknown_ns)+'），无法完整归因。');
      if(attr.phases.length!==3)lines.push('两侧回调边界未能同时确认，仅比较整个窗口。');
      const changes=Object.entries(attr.main_state_deltas_ns).sort((a,b)=>b[1]-a[1]);
      const increases=describe(changes.filter(([,n])=>n>=500)),offsets=describe(changes.filter(([,n])=>n<=-500).reverse());
      if(offsets)lines.push('耗时减少的部分（已计入净差）　'+offsets);
      if(cause){
        lines.push('同阶段实测贡献从 '+ms(cause.baseline_contribution_ns)+' 增至 '+
          ms(cause.target_contribution_ns)+'（'+change(cause.contribution_delta_ns)+'）。'+
          (status==='partial'?'该机制只能解释部分变化。':''));
      }else if(p?.kind==='state_increase'&&p.state!=='sleep'){
        lines.push('已定位时间变化，具体原因尚未确认。');
      }
      const headline='<div class="analysis-result-root">'+esc(lead)+'</div>';
      const evidence=line=>'<div class="analysis-result-evidence">'+esc(line)+'</div>';
      const summary=headline+lines.map(evidence).join('');
      const totals=increases?evidence('整窗主线程 '+increases):'';
      const breakdown=attr.phases.every(r=>r.state_deltas_ns)?`<details class="analysis-result-evidence frame-delta-details"><summary>主线程分段核对</summary>
        ${totals}
        <div class="analysis-result-evidence">${own} TID ${esc(attr.target_tid)}，${peer} TID ${esc(attr.baseline_tid)}。调度状态按${own}减${peer}计算，并行渲染耗时不叠加。</div>
        <div class="frame-scheduler-table-wrap"><table class="frame-scheduler-table">
        <thead><tr><th>阶段</th><th>${own}</th><th>${peer}</th><th>净差</th>${Object.values(state).map(s=>'<th>'+s+'</th>').join('')}<th>缺测差</th></tr></thead>
        <tbody>${attr.phases.map(r=>`<tr><th>${phase[r.phase]}</th><td>${ms(r.target.end_ns-r.target.start_ns)}</td>
          <td>${ms(r.baseline.end_ns-r.baseline.start_ns)}</td><td>${change(r.delta_ns)}</td>
          ${Object.keys(state).map(k=>'<td>'+change(r.state_deltas_ns[k])+'</td>').join('')}
          <td>${change(r.target.unknown_ns-r.baseline.unknown_ns)}</td></tr>`).join('')}</tbody></table></div></details>`:totals;
      if(!cause)return '<div class="analysis-result-group"><div class="analysis-result-group-title">差异分析</div>'+
        '<p class="muted">'+esc(lead)+'</p>'+lines.map(evidence).join('')+breakdown+'</div>';
      return analysisResultList([],heading,[],true,summary+breakdown,reverse);
    }
    const parts=[];
    if(Number.isFinite(current)&&Number.isFinite(base)){
      const windows=['target','baseline'].map(side=>{
        const {start_ns:start,end_ns:end,callback_start_ns:a,callback_end_ns:b}=i[side].frame_timing||{};
        if(!(start<=a&&a<b&&b<=end))return null;
        return [a-start,b-a,end-b];
      });
      if(windows.every(Boolean)){
        const [target,baseline]=windows;
        parts.push(['回调前','回调内','回调后'].map((name,n)=>
          name+' '+signed((target[n]-baseline[n])/1e6)).join(' · '));
      }
      if(i.target.scheduler_accounting==='main_thread_time'&&i.baseline.scheduler_accounting==='main_thread_time'){
        const deltas=[];
        for(const [key,label] of Object.entries({running:'Running',runnable:'Runnable',sleep:'Sleep',d:'D',io:'IO'})){
          const value=frame=>frame.scheduler_states?.find(row=>row.name===key)?.duration_ms;
          const a=value(i.target),b=value(i.baseline);
          if(Number.isFinite(a)&&Number.isFinite(b)&&a!==b)deltas.push(label+' '+signed(a-b));
        }
        if(deltas.length)parts.push('主线程 '+deltas.join(' · '));
      }
    }
    if(status==='partial'&&Number.isFinite(explained_ns)&&Number.isFinite(unexplained_ns)){
      parts.push(`已解释 ${(explained_ns/1e6).toFixed(3)} ms，剩余 ${(unexplained_ns/1e6).toFixed(3)} ms 尚未解释。`);
    }else if(!results?.length){
      parts.push(status==='no_regression'?own+'帧时长不高于'+peer+'，未观察到帧时长劣化。':
        status==='no_material_regression'?'两帧时长增量很小。':
        status==='not_investigated'?'已配对，差异未核实。':
        investigation.diagnostics?.some(d=>d.reason==='incomplete_scheduler_coverage')?'两帧的调度状态覆盖不完整，暂不能可靠归因执行增量。':'现有证据尚不能解释差异。');
    }
    const summary=parts.map(line=>`<div class="analysis-result-evidence">${line}</div>`).join('');
    return analysisResultList(results,heading,[],true,summary,reverse);
  }
  const candidateSelections=new WeakMap();
  function candidateIndex(item){
    return candidateSelections.get(item)??0;
  }
  function candidateDetails(item,candidate=item.operation_frame_match.candidates[0]){
    const detail=frame.candidate_details?.[candidate.detail_key];
    // Detail URLs can be stripped during publication. Keep the capture identity for link lookup.
    if(detail)return {...detail,baseline:{...detail.baseline,source_id:candidate.source_id??detail.baseline.source_id}};
    const baseline={source_id:candidate.source_id,vsync_id:candidate.frame_id??candidate.vsync_id,
      frame_status:candidate.status,frame_duration_ms:candidate.end_ns>candidate.start_ns?
        (candidate.end_ns-candidate.start_ns)/1e6:null};
    if(candidate.source_id&&candidate.source_id===item.baseline?.source_id)baseline.trace_url=item.baseline.trace_url;
    return {baseline};
  }
  function candidateAnalysis(detail,peer){
    return targetFrameAnalysis(detail.baseline,peer+"帧根因",detail.key_evidence)
      ||`<div class="analysis-result-group"><div class="analysis-result-group-title">${peer}帧根因</div><p class="muted">未保存该${peer}帧的根因证据。</p></div>`;
  }
  function codraxBaseline(item,side){
    return side==='target'?
      frameComparisonIndex.get(frameComparisonKey(item))?.map(changedCodraxBaseline).find(Boolean):null;
  }
  const baselinePriorityLabel={jank:'P1 基线丢帧',radar_normal:'P2 有雷达，未达丢帧条件',long_ordinary:'P3 较长普通帧',ordinary:'P4 普通帧'};
  function baselineOptions(item,selection){
    const reverse=item.comparison_direction==='baseline_to_target';
    const candidates=item.operation_frame_match?.candidates||[];
    const independent=item.operation_frame_match?.original_selection;
    const ranked=item.preanalysis_candidates||[];
    const identity=c=>[c.source_id,c.thread_id,c.frame_id??c.vsync_id,c.start_ns,c.end_ns].join(':');
    const saved=independent?[...ranked,independent]:ranked;
    if(!selection&&!saved.length&&candidates.length<2)return [];
    const options=[],seen=new Set();
    if(selection){
      const key=identity(selection);
      seen.add(key);
      const detail=candidateDetails(item,{...selection,detail_key:key});
      if(!frame.candidate_details?.[key])Object.assign(detail.baseline,{duration_label:'doFrame 窗口时长',
        codrax_window:selection,measurement_note:'仅保存复核窗口，暂无该帧的预分析量测。'});
      options.push({label:'复核 '+selection.vsync_id,title:'复核基线',detail});
    }
    const base=item.baseline;
    if(base){
      // Either the catalogue or the measured frame may include more pipeline stages.
      // Fold only a unique nested window on the same capture, thread and VSync.
      const related=saved.filter(c=>c.source_id===base.source_id&&c.thread_id===base.thread_id&&
        c.frame_id===base.vsync_id&&((base.start_ns<=c.start_ns&&c.end_ns<=base.end_ns)||
          (c.start_ns<=base.start_ns&&base.end_ns<=c.end_ns)));
      const key=identity(related.length===1?related[0]:base);
      if(!seen.has(key)){
        seen.add(key);
        options.push({label:'原选 '+(base.vsync_id??''),title:reverse?'目标版本':'预分析基线',original:true,
          detail:{baseline:base,trace_evidence:item.trace_evidence,key_evidence:[]}});
      }
    }
    for(const c of candidates){
      const key=identity(c);
      if(seen.has(key))continue;
      seen.add(key);
      options.push({label:c.frame_id,title:'小结对照',detail:candidateDetails(item,c)});
    }
    if(!options.length&&saved.length)options.push({label:'匹配结果',unmatched:true});
    for(const c of saved){
      const key=identity(c);
      if(seen.has(key))continue;
      seen.add(key);
      const detail=candidateDetails(item,{...c,detail_key:key,status:({0:'normal',1:'jank'})[c.state]});
      const score=Number.isFinite(c.score)?' · 相似度 '+(c.score*100).toFixed(1)+'%':'';
      const origin=c.original_selection?'预分析原选，未进入排名':'预分析排名 '+c.rank+score;
      const note=[origin,reverse&&c.baseline_priority==='jank'?'P1 目标丢帧':baselinePriorityLabel[c.baseline_priority]].filter(Boolean).join(' · ')+'。查看候选不会更改配对结论。';
      options.push({label:(c.original_selection?'原选 ':'候选 ')+c.frame_id,title:'预分析候选',preview:true,previewFrame:c.frame_id,detail:{...detail,baseline:{...detail.baseline,
        duration_label:detail.baseline.duration_label||'候选窗口时长',
        measurement_note:[note,detail.baseline.measurement_note].filter(Boolean).join(' ')}}});
    }
    return options.length===1&&options[0].original?[]:options;
  }
  function candidateTabs(item,index,options,matchedFrame){
    const reverse=item.comparison_direction==='baseline_to_target',peer=reverse?'目标':'基线';
    const selected=candidateIndex(item),option=options[selected];
    const panel=option.unmatched?unmatchedPanel(item.baseline_match,item.baseline_traces,item.baseline_trace_missing,frame.drawing_series?.[item.drawing_timeline?.series_id],reverse)
      :versionPanel("baseline",option.detail.baseline,option.title,false,item.baseline_traces,matchedFrame,peer);
    if(options.length===1)return panel;
    return `<div class="baseline-candidate-pane">
      <div class="baseline-candidate-panel">${panel}</div>
      <div class="baseline-candidate-tabs" role="group" aria-label="${peer}候选帧">
        ${options.map(({label},position)=>`<button type="button"
          data-candidate-card="${index}" data-candidate-position="${position}"
          aria-label="${peer}帧 ${esc(label)}"
          aria-pressed="${position===selected}">${esc(label)}</button>`).join('')}
      </div>
    </div>`;
  }
  function drawingTimeline(item,preview,focus=false){
    const binding=item.drawing_timeline;
    const data=frame.drawing_series?.[binding?.series_id];
    if(!data)return '';
    if(!drawingLanes.has(binding.series_id))drawingLanes.set(binding.series_id,['target','baseline'].map((key,j)=>{
      const frames=data[key].split(';').filter(Boolean).map(p=>p.split(',').map(Number));
      let cursor=0;
      const bands=data.intervals.flatMap((interval,group)=>interval[key].map(([a,z,,pair,stop],part)=>{
        while(cursor<frames.length&&frames[cursor][0]<a)cursor++;
        const first=cursor;
        while(cursor<frames.length&&frames[cursor][0]<z)cursor++;
        const count=cursor-first;
        const local=part>0&&pair>0&&pair===interval[key][part-1][3];
        const until=interval.missing?.find(m=>m.side===key&&a<m.start_us&&m.start_us<z)?.start_us??z;
        return {a,z,until,stop,count,local,group,part,pair,event:interval.signal==='event',eventStart:group>0&&part===0,rate:count*1e6/(z-a)};
      }));
      const declared=data.operation_duration_us?.[j];
      // Older reports can contain just the first event interval. Keep
      // the actual callback clock even if the recorded end is incomplete.
      const last=frames.at(-1)[0];
      const incomplete=last>=(declared??bands.at(-1).z);
      const end=incomplete?Math.max(last+1,bands.at(-1).z):declared??bands.at(-1).z;
      return {frames,bands,end,incomplete,maxUs:frames.reduce((max,p)=>Math.max(max,p[1]),0)};
    }));
    const lanes=drawingLanes.get(binding.series_id);
    const limit=Math.max(...lanes.map(lane=>lane.end));
    const [t,b]=binding.positions;
    const reverse=item.comparison_direction==='baseline_to_target';
    const [own,peer]=reverse?['基线','目标']:['目标','基线'];
    const peers=drawingPeers.get(reverse?'reverse:'+binding.series_id:binding.series_id);
    const selectedFrames=reverse?[item.baseline,item.target]:[item.target,item.baseline];
    // Keep the same clock for both lanes. Zoom changes the scroll width only.
    const zoom=focus?Math.max(1,Math.min(6,limit/(Math.min(2e6,limit/2)+Math.abs(t-b)))):1;
    const width=916*zoom,right=55+width,canvas=right+23;
    const peak=Math.max(1,...lanes.flatMap(lane=>lane.bands.map(band=>band.rate)));
    const x=us=>55+width*us/limit;
    const edge=(us,j)=>x(Math.max(0,Math.min(lanes[j].end,us)));
    const seconds=t=>(t/1e6).toFixed(2)+' s';
    const paired=t!=null&&b!=null&&hasFrameMatch(item);
    // Successful matcher summaries describe the current/control slots. Failure
    // diagnostics already name the physical source sides.
    const reason=item.baseline_match?.reason;
    const explanation=reason==='Same key event: first subsequent frame'?'两侧都是同一关键事件后的首帧。':
      paired&&reverse?reason?.replace(/目标|基线/g,name=>name==='目标'?own:peer):reason;
    const state=paired?'已匹配':item.baseline_match?.comparison_exclusion?'不参与匹配':'未匹配';
    const selectedStages=lanes.map(({bands},j)=>bands.findIndex(s=>s.a<=binding.positions[j]&&binding.positions[j]<s.z));
    let selectedRelation='阶段对应不确定';
    const parts=[];
    const label=(at,y,text,anchor='middle')=>parts.push(`<text x="${at}" y="${y}" text-anchor="${anchor}">${esc(text)}</text>`);
    const line=(a,y,c,z,color,width=1,dash='none')=>parts.push(`<path d="M${a} ${y}L${c} ${z}" stroke="${color}" stroke-width="${width}" stroke-dasharray="${dash}"/>`);
    const step=Math.max(1,Math.ceil(limit/(14*zoom*100000)))*100000;
    for(let us=0;us<limit;us+=step){
      if(us&&right-x(us)<65)break;
      line(x(us),18,x(us),336,'#e3e9ee');
      label(x(us),356,Number((us/1e6).toFixed(1))+'s');
    }
    label(right,356,seconds(limit),'end');
    const ranges=[];
    lanes.forEach((lane,j)=>{
      if(lane.incomplete)ranges.push((j?'基线':'目标')+'记录的结束时间未覆盖全部回调，按实际观测范围展示，超出阶段记录的部分无法判断对应关系。');
    });
    for(const interval of data.intervals){
      const rows=[interval.target,interval.baseline];
      rows.forEach((spans,j)=>{
        for(const [begin,z,,,stop] of spans){
          const density=interval.signal==='density',side=j?'基线':'目标',other=j?'目标':'基线';
          const context=interval.missing?.find(m=>m.side===(j?'baseline':'target')&&begin<=m.start_us&&m.start_us<z);
          if(!stop&&!context)continue;
          const a=context?.start_us??begin;
          const peer=context&&lanes[1-j].bands.find(s=>s.a===context.context_start_us&&s.z===context.context_end_us);
          const reason=context?.signal==='event_tail'?
            side+' '+seconds(a)+' – '+seconds(context.end_us)+' 在停顿后重新绘制。按最后一个对齐事件计算，'+other+'绘制只持续到事件后 '+seconds(context.context_end_us-context.context_start_us)+'，没有对应绘制。':
            context?.signal==='short_tail'?
            side+' '+seconds(a)+' – '+seconds(z)+' 出现节奏转折后持续绘制极短帧，'+other+' '+seconds(context.context_start_us)+' – '+seconds(context.context_end_us)+' 未出现对应转折，两侧仅红底部分不可对比。':
            context?.signal==='continued_tail'?'超出两侧共同绘制区间':context?.signal==='coverage'?
            side+' '+seconds(a)+' – '+seconds(z)+' 仍在绘制，按最近的节奏变化（'+side+' '+seconds(context.anchor_us)+'、'+other+' '+seconds(context.context_start_us)+'）对齐后，已超出'+other+'观测范围，该段无法匹配。':
            side+' '+seconds(a)+' – '+seconds(z)+(density?' 绘制稀疏':' 绘制负荷低')+'，'+other+
            (peer?' '+seconds(peer.a)+' – '+seconds(peer.z)+' 持续绘制（均值 '+peer.rate.toFixed(1)+'Hz），':'')+
            (density?'无对应稀疏段':'无对应低负荷段')+'，该段不能匹配。';
          if(context?.signal!=='continued_tail')ranges.push(reason);
          const start=edge(a,j),width=edge(z,j)-start;
          if(width>0)parts.push(`<rect data-missing-stage="${j?'baseline':'target'}" x="${start}" y="${17+171*j}" width="${width}" height="126" fill="#bd402c" opacity=".12"><title>${reason}</title></rect>`);
        }
      });
    }
    const scale=92/Math.log1p(Math.max(1000,...lanes.map(lane=>lane.maxUs/1000)));
    const height=us=>us<0?0:Math.log1p(us/1000)*scale;
    const durationLabel=us=>us<0?'帧长无法确定':(us/1000).toFixed(2)+' ms';
    const eventNotes=new Map();
    let hasAnimation=false;
    const shortStages=[];
    const captureNotes=[];
    let hasGap=false;
    lanes.forEach(({bands,frames},j)=>{
      const y=117+j*171,color=j?'#087e75':'#1769a4';
      const end=lanes[j].end;
      const finish=x(end);
      if(finish<right)parts.push(`<rect x="${finish}" y="${y-98}" width="${right-finish}" height="143" fill="white"/>`);
      line(finish,y-98,finish,y+45,color,1.2,'3 3');
      label(finish,y-103,seconds(end)+(lanes[j].incomplete?' 观测至':' 结束'),'end');
      for(const ms of [1,10,100,1000]){
        const at=y-height(ms*1000);
        line(55,at,finish,at,'#e3e9ee');
      }
      const visible=frames.filter(([at])=>at>=0&&at<end);
      const bars=visible.filter(([,,jank])=>!jank).map(([at,us])=>`M${x(at).toFixed(2)} ${y}v-${height(us).toFixed(1)}`).join('');
      parts.push(`<path fill="none" stroke="${color}" opacity=".87" stroke-width="1.35" d="${bars}"/>`);
      for(const [index,{a,z,rate,count,stop,eventStart,local}] of bands.entries()){
        const start=edge(a,j),width=edge(z,j)-start;
        if(!width)continue;
        const density=rate.toFixed(1)+'Hz',name=count+' 帧 · '+density;
        const ink=stop?'#bd402c':color,stage='第'+(index+1)+'段';
        const range=seconds(a)+' – '+seconds(z);
        const caption=stage+'　'+range+'　'+name;
        const phase=data.intervals[bands[index].group].lifecycle_boundary;
        const transition=phase&&({focus_change:'窗口焦点变化',visibility:'窗口可见性变化',
          page_show:'页面显示',page_hide:'页面隐藏',performStart:'启动',performResume:'恢复',
          performPause:'暂停',performStop:'停止',ability_foreground:'进入前台',ability_background:'进入后台'})[phase.split(':')[0]];
        const startReason=!index?'操作起点':eventStart&&transition?'两侧对齐的'+transition:eventStart?'对齐的关键事件':stop?'无对应阶段':
          local?'本侧绘制行为变化，与前段共享匹配范围，已对齐的起点除外':'绘制行为变化';
        const {group,part,pair,event,until}=bands[index];
        const peers=lanes[1-j].bands;
        const peer=peers.findIndex(s=>s.group===group&&!s.stop&&(event||pair>0&&s.pair===pair));
        const shared=bands[index+1]?.local||peers[peer+1]?.local;
        const onset=shared&&part>0&&peers[peer]?.part>0;
        const comparable=!stop&&peer>=0&&!local&&(!shared||onset);
        const status=stop?'不可对比':!comparable?'对应不确定':onset?'起点可对比':'可对比';
        const symbol=stop?'×':comparable?'✓':'?';
        const accent=stop?'#bd402c':comparable?'#087e75':'#526474';
        const relation=comparable?' ↔ '+(j?'目标':'基线')+'第'+(peer+1)+'段':'';
        const detail=symbol+' '+status+relation;
        if(!j&&index===selectedStages[0]&&comparable&&peer===selectedStages[1])
          selectedRelation=onset?'两段起点可对比':'两段可对比';
        const note=until<z?'，'+seconds(until)+' 起不可对比':'';
        parts.push(`<g data-drawing-stage="${index+1}" data-stage-status="${until<z?'部分可对比':status}"><title>${caption} · ${startReason} · ${detail}${note}</title>
          <rect x="${start}" y="${y+4}" width="${width}" height="21" fill="${ink}" fill-opacity="${.08+.18*rate/peak}" stroke="${ink}"/>`);
        const portions=[[a,until,accent,detail,comparable&&!onset?symbol+relation:symbol+' '+status,
          comparable&&!onset?'✓ ↔ '+(peer+1)+'段':symbol]];
        if(until<z)portions.push([until,z,'#bd402c','× '+seconds(until)+' 起不可对比','× 不可对比','×']);
        for(const [from,to,fill,full,compact,narrow] of portions){
          const left=edge(from,j),w=edge(to,j)-left;
          if(w<=0)continue;
          parts.push(`<rect x="${left}" y="${y+26}" width="${w}" height="19" fill="${fill}" fill-opacity=".10"/>
            ${w>=12?`<text x="${left+w/2}" y="${y+40}" text-anchor="middle" style="font-size:12px;font-weight:600;fill:${fill}">${w>=160?full:w>=82?compact:w>=53?narrow:narrow[0]}</text>`:''}`);
        }
        if(index>0&&x(a)>=55){
          line(start,y-98,start,y+4,'white',3.5);
          line(start,y-98,start,y+4,eventStart?'#7050b0':'#354858',1.6,eventStart?'3 3':'7 3');
        }
        const text=width>278?caption:width>210?stage+'　'+range+'　'+density:
          width>98?stage+'　'+density:width>46?stage:'';
        if(width<=210)shortStages.push((j?'基线':'目标')+caption+(width<160?'　'+detail:'')+note);
        if(local)shortStages.push((j?'基线':'目标')+stage+'（'+seconds(a)+' 起）与前段共享匹配范围，已对齐的起点除外');
        if(text)label(start+width/2,y+19,text);
        else if(width>=27)parts.push(`<text x="${start+width/2}" y="${y+18}" text-anchor="middle" style="font-size:${Math.min(11,(width-2)/stage.length)}px">${stage}</text>`);
        parts.push('</g>');
      }
      const side=j?'baseline':'target';
      const captures=data.captures?.[side];
      if(captures){
        const role=j?'基线':'目标';
        let covered=0;
        const known=captures.every(p=>p.start_us!=null&&p.end_us!=null);
        const gap=(a,z)=>{
          if(z<=a)return;
          hasGap=true;
          const note=role+'采集空洞 '+(a/1e6).toFixed(6)+' – '+(z/1e6).toFixed(6)+' s';
          captureNotes.push(note);
          parts.push(`<rect data-capture-gap="${side}" x="${x(a)}" y="${y-98}" width="${x(z)-x(a)}" height="98" fill="#94a3b8" opacity=".42"><title>${note}</title></rect>`);
        };
        if(known){
          for(const p of [...captures].sort((a,b)=>a.start_us-b.start_us)){
            gap(covered,p.start_us);
            covered=Math.max(covered,p.end_us);
          }
          gap(covered,end);
        }else captureNotes.push(role+'部分采集边界未知，以首帧定位，不推断采集空洞');
        captures.forEach((p,i)=>{
          const first=p.start_us==null||p.first_us!=null&&i>0&&p.start_us<captures[i-1].end_us;
          const stamp=first?p.first_us:p.start_us;
          const at=x(stamp);
          parts.push(`<g data-capture-boundary="${side}"><title>${role} Trace ${i+1} · ${esc(p.source_id)} · ${first?'首帧 ':''}${seconds(stamp)}</title>`);
          line(at,y-98,at,y,'#b86b08',1.8,'2 2');
          parts.push(`<path fill="#b86b08" d="M${at} ${y-98}h8l-8 7Z"/></g>`);
        });
      }
      const events=data.events?.[side]??data.intervals.filter(s=>s.click).map(s=>[s[side][0][0],'click','',0]);
      // The native identity includes the owner, scene, bundle, page
      // and animation type. A repeated overlapping identity is ambiguous.
      const open=new Map(),spans=new Map(),closed=new Set(),tracks=[];
      for(const event of events){
        const [stamp,kind]=event,edge=/^animation_(start|end)(\[.*\])$/.exec(kind);
        if(!edge||stamp<0||stamp>=end)continue;
        const id=edge[2],pending=open.get(id);
        if(edge[1]==='start'){
          if(pending)pending.depth++;
          else open.set(id,{event,depth:1});
        }else if(pending){
          if(pending.depth===1&&pending.event&&stamp>pending.event[0]){
            spans.set(pending.event,event);
            closed.add(event);
          }
          pending.event=null;
          if(!--pending.depth)open.delete(id);
        }
      }
      let labelEnd=55;
      for(const event of events){
        if(closed.has(event))continue;
        const [stamp,kind,meaning,pair]=event,stop=spans.get(event);
        const at=x(stamp);
        if(stamp<0||stamp>=end)continue;
        const animation=/^animation_(start|end):(.+)$/.exec(meaning);
        const scene=animation&&({LAUNCHER_APP_LAUNCH_FROM_ICON:'桌面图标启动应用'})[animation[2]];
        const motion=meaning?.startsWith('DispatchTouchEvent:')&&meaning.split(':')[1];
        const touch=({stationary:'原地触摸',return:'触点回到起点',up:'触点向上移动',down:'触点向下移动',left:'触点向左移动',right:'触点向右移动'})[motion];
        const name=touch||(animation?(scene||animation[2])+'动效'+(stop?'':animation[1]==='start'?'开始':'结束'):
          ({MSG_WINDOW_FOCUS_CHANGED:'窗口焦点变化',MSG_DISPATCH_APP_VISIBILITY:'应用可见性变化'})[meaning]||
          ({click:'点击',gesture:'触摸手势',swipe:'滑动',resume:'恢复',launch:'启动',bind:'应用绑定',
            start:'启动',pause:'暂停',stop:'停止',navigation:'导航',window_focus:'窗口焦点变化'})[kind]||meaning||kind);
        const point=touch?'DispatchTouchEvent':animation?animation[2]:meaning||kind;
        const detail=name===point?name:name+'（'+point+'）';
        const boundary=data.intervals.slice(1).some(interval=>{
          const begin=interval[side][0][0];
          return (pair&&begin===stamp)||(stop?.[3]&&begin===stop[0]);
        });
        const aligned=pair&&(!stop||stop[3]);
        const role=boundary?'两侧对齐，用于划分阶段':aligned?'两侧对齐，作为时间参照，事件处未切段':
          stop&&(pair||stop[3])?'仅一个端点对齐，未确认整段对应':'仅标记本侧时间，未确认对应事件';
        const key=JSON.stringify([aligned?pair:side,stop?.[3],detail,role]);
        if(!eventNotes.has(key))eventNotes.set(key,{detail,role,times:[]});
        const duration=stop?Math.round((stop[0]-stamp)/1000)+' ms':'';
        const stampLabel=(j?'基线 ':'目标 ')+Math.round(stamp/1000)+(stop?' – '+Math.round(stop[0]/1000)+' ms，持续 '+duration:' ms');
        eventNotes.get(key).times.push(stampLabel);
        parts.push(`<g data-drawing-event="${esc(kind)}"><title>${esc(detail+' · '+stampLabel+' · '+role)}</title>`);
        if(stop){
          hasAnimation=true;
          const z=x(stop[0]),w=z-at;
          let track=tracks.findIndex(t=>t<=at);
          if(track<0)track=tracks.length;
          const top=y-84-track*6;
          tracks[track]=z;
          parts.push(`<rect data-drawing-span="animation" x="${at}" y="${top}" width="${w}" height="${y-top}" fill="#7050b0" opacity=".09"/>
            <rect x="${at}" y="${top}" width="${w}" height="5" rx="2" fill="#7050b0"/>`);
          const text=name+' · '+duration;
          const left=Math.max(at,labelEnd);
          if(left+text.length*12<=finish){
            parts.push(`<text x="${left}" y="${top-4}" style="fill:#553397;stroke:white;stroke-width:3;paint-order:stroke">${esc(text)}</text>`);
            labelEnd=left+text.length*12+6;
          }
          parts.push('</g>');
          continue;
        }
        line(at,y-94,at,y,'#7050b0',1.3,'3 3');
        parts.push(`<path fill="#7050b0" d="M${at} ${y-94}l-4 -7h8Z"/></g>`);
        const width=name.length*12,left=Math.min(at+6,finish-width);
        if(left>=labelEnd){
          parts.push(`<text x="${left}" y="${y-90}" style="paint-order:stroke;stroke:white;stroke-width:3;fill:#7050b0">${esc(name)}</text>`);
          labelEnd=left+width+6;
        }
      }
    });
    // Context belongs to the same two source windows, independent of filters.
    parts.push('<g opacity=".45">');
    if(!focus)for(const peer of peers||[]){
      const [at,to]=peer.drawing_timeline.positions;
      if(peer===item||at==null||to==null||!hasFrameMatch(peer))continue;
      const px=x(at);
      const color='#087e75';
      line(px,163,x(to),184,color,1.4);
      parts.push(`<circle cx="${reverse?px:x(to)}" cy="${reverse?163:184}" r="3.5" stroke="${color}" fill="${color}"><title>已匹配 ${esc(frameIdentityLabel(peer.baseline))} · ${seconds(reverse?at:to)}</title></circle>`);
    }
    parts.push('</g>');
    const captions=[];
    const selected=(j,at,color)=>{
      const px=x(at);
      const side=j?'baseline':'target',id=selectedFrames[j]?.vsync_id??'';
      const [,us]=lanes[j].frames.find(([stamp])=>stamp===at);
      const bottom=117+j*171,top=bottom-height(us);
      const caption=(j===Number(reverse)?'本次'+own+'帧':'本次匹配帧')+' '+frameIdentityLabel(selectedFrames[j]);
      const dir=px>55+width/2?-1:1,cy=bottom-66;
      const angle=Math.atan2(top-cy,-dir*42);
      const dx=Math.cos(angle),dy=Math.sin(angle);
      const tipX=px-10*dx,tipY=top-10*dy;
      line(px,bottom,px,top,'white',6);
      line(px,bottom,px,top,color,3);
      line(px+dir*42,cy,tipX,tipY,'white',5);
      line(px+dir*42,cy,tipX,tipY,color,2.5);
      captions.push(`<path transform="translate(${tipX} ${tipY}) rotate(${angle*180/Math.PI})" fill="${color}" d="M0 0L-10 -5V5Z"/>
        <rect x="${px+dir*42-(dir<0?206:0)}" y="${cy-12}" width="206" height="24" rx="5" fill="${color}" stroke="white" stroke-width="1.5"/>
        <text x="${px+dir*145}" y="${cy+4.5}" text-anchor="middle" style="fill:white;font-size:13px;font-weight:700">${esc(caption)}</text>`);
      parts.push(`<g data-drawing-point="${side}" data-frame-id="${esc(id)}" transform="translate(${px} ${top})">
        <title>${esc(caption)} · ${seconds(at)} · ${durationLabel(us)}</title>
        <circle r="8" fill="white"/><circle r="5.5" stroke="${color}" stroke-width="2.5" fill="${color}"/></g>`);
    };
    selected(Number(reverse),reverse?b:t,'#bd402c');
    if(paired){
      const color='#087e75';
      line(x(t),163,x(b),184,color,2.8);
      selected(Number(!reverse),reverse?t:b,color);
      parts.push(`<circle cx="${x(reverse?t:b)}" cy="${reverse?163:184}" r="3.5" stroke="${color}" fill="${color}"/>`);
    }
    lanes.forEach(({frames},j)=>{
      const color='#bd402c',y=117+j*171;
      for(const [stamp,us,jank] of frames){
        if(!jank)continue;
        const px=x(stamp);
        if(stamp<0||stamp>=lanes[j].end)continue;
        const current=(j===Number(reverse)||paired)&&stamp===binding.positions[j];
        const frameAt=current?selectedFrames[j]:j
          ? drawingBaselineFrames.get(data.baseline_jank_cards?.[stamp])??peers?.find(p=>p.drawing_timeline.positions[1]===stamp)?.[reverse?'target':'baseline']
          : (data.target_jank_cards&&drawingTargetFrames.get(data.target_jank_cards[stamp]))??peers?.find(p=>p.drawing_timeline.positions[0]===stamp)?.[reverse?'baseline':'target'];
        parts.push(`<g data-drawing-jank="${j?'baseline':'target'}" opacity="${current?1:.4}"><title>${j?'基线':'目标'}丢帧${frameAt?' '+esc(frameIdentityLabel(frameAt)):''} · ${seconds(stamp)} · ${durationLabel(us)}</title>
          <path stroke="${color}" stroke-width="3" d="M${px} ${y}v-${Math.max(1,height(us)-7)}"/>
          <rect x="${px-4.5}" y="${y-7}" width="9" height="9" fill="${color}" stroke="white"/></g>`);
      }
    });
    parts.push(...captions);
    parts.push('<g data-drawing-axis><rect x="0" y="-26" width="54" height="362" fill="white"/>');
    label(1,-10,'帧长（ms）','start');
    for(const [y,side] of [[117,'目标'],[288,'基线']]){
      label(1,y-101,side,'start');
      for(const ms of [1,10,100,1000])label(48,y-height(ms*1000)+4,String(ms),'end');
    }
    label(497,379,'操作时长（s）');
    parts.push('</g>');
    return `<section class="drawing-timeline">
      <header>操作内帧分布与阶段　${esc(data.execution_id||'')}　${state} · ${own} ${esc(frameIdentityLabel(item.target))} ${seconds(reverse?b:t)}${paired?' → '+peer+' '+esc(frameIdentityLabel(item.baseline))+' '+seconds(reverse?t:b):''}
      <button type="button" class="pager-btn replay-open" data-drawing-replay>▷ 用户操作回放</button>
      ${paired?`<span class="drawing-views" role="group" aria-label="时间轴视图">
        <button type="button" data-drawing-focus="full" aria-pressed="${!focus}">全程</button>
        <button type="button" data-drawing-focus="focus" aria-pressed="${focus}">聚焦选帧</button>
      </span>`:''}</header>
      ${paired&&selectedStages.every(i=>i>=0)?`<p><b>本次选帧　${own}第${selectedStages[Number(reverse)]+1}段 ↔ ${peer}第${selectedStages[Number(!reverse)]+1}段</b>　·　${selectedRelation}，帧对${state}</p>`:''}
      ${ranges.map(reason=>'<p class="drawing-conflict">'+esc(reason)+'</p>').join('')}
      <div class="drawing-key"><span style="color:#1769a4">▎目标 ${lanes[0].frames.length} 帧，共 ${lanes[0].bands.length} 段</span><span style="color:#087e75">▎基线 ${lanes[1].frames.length} 帧，共 ${lanes[1].bands.length} 段</span>
        <span style="color:#087e75">✓ 可对比</span><span>? 对应不确定</span><span style="color:#bd402c">× 不可对比${ranges.length?'（红底）':''}</span>
        <span style="color:#bd402c">■ 丢帧（浅色为其他丢帧）</span>
        <span style="color:#7050b0">▼ 关键事件</span>${hasAnimation?'<span style="color:#7050b0">▬ 动效区间</span>':''}
        ${data.captures?`<span style="color:#b86b08">⚑ Trace 分界（目标 ${data.captures.target.length} 份、基线 ${data.captures.baseline.length} 份）</span>`:''}
        ${hasGap?'<span>灰底 · 采集空洞</span>':''}
        ${lanes.some(l=>l.bands.some((b,i)=>i&&!b.eventStart))?'<span>┆ 绘制行为分界</span>':''}
        <span style="color:#087e75">● 已匹配</span></div>
      <div class="drawing-scroll"><svg viewBox="0 -26 ${canvas} 413" ${focus?`style="width:${canvas/994*100}%;min-width:${canvas/994*780}px" data-center="${(x(t)+x(b))/2/canvas}"`:''} role="img" aria-label="操作内目标与基线的绘制帧长、阶段和原始选帧位置">${parts.join('')}</svg></div>
      ${captureNotes.length?'<p>'+esc(captureNotes.join('　·　'))+'</p>':''}
      ${shortStages.length?'<p>'+esc(shortStages.join('　·　'))+'</p>':''}
      ${eventNotes.size?`<div class="drawing-events">${Array.from(eventNotes.values(),({detail,role,times})=>`<span><b>${esc(detail)}</b>　${esc(times.join(' / '))} · ${esc(role)}</span>`).join('')}</div>`:''}
      <p>帧长（对数刻度）　·　操作相对时间</p>
      ${explanation?'<p>'+esc(explanation)+'</p>':''}</section>`;
  }
  function frameCard(i,idx,index,side){
    const reverse=i.comparison_direction==='baseline_to_target';
    const [own,peer]=reverse?['基线','目标']:['目标','基线'];
    const execution=i.display_execution_id??i.unbound_operation?.display_execution_id;
    const capture=i.capture_label??i.unbound_operation?.capture_label;
    const executionLabel=execution!=null?'执行 ID '+execution:capture?'执行 ID 未提供（原始采集 '+capture+'）':'执行 ID 未提供';
    const excluded=i.baseline_match?.comparison_exclusion;
    const singleDataset=Boolean(i?.baseline_match?.not_applicable&&!excluded&&!i.baseline_traces?.some(trace=>trace.trace_url));
    const matched=hasFrameMatch(i);
    const newFrame=side!=='baseline'&&framePairAttribution(i)?.status==='new_frame';
    const score=i?.baseline_match?.score;

    const verified=i.operation_frame_match;
    const candidates=verified?.candidates||[];
    const candidatePanel=Boolean(candidates.length&&!i.baseline);
    const selectedBaseline=codraxBaseline(i,side);
    const options=baselineOptions(i,selectedBaseline);
    const option=options[candidateIndex(i)];
    const activeBaseline=option?.original?null:option?.detail;
    const showPair=matched&&!candidatePanel&&!activeBaseline;
    const singleTitle=side==='baseline'?'基线帧根因':newFrame?'目标帧根因':i.interval_label?'分析结论':'单帧分析';
    let groupPanel=verified?.panel;
    if(groupPanel?.scheduler_ranges_ns){
      const labels={running_ns:'Running',runnable_ns:'Runnable',sleep_ns:'Sleep',blocked_ns:'Blocked'};
      const metrics=Object.entries(labels).filter(([key])=>key in groupPanel.scheduler_ranges_ns)
        .map(([key,name])=>({name,value:durationRange(groupPanel.scheduler_ranges_ns[key]),unit:' ms'}));
      groupPanel={...groupPanel,scheduler_threads:[{role:'main',available:true,thread_id:groupPanel.scheduler_range_thread_id,metrics}]};
    }
    const samples=side==='baseline'?[]:i.independent_samples||[];
    const independent=samples.filter(sample=>sample.status!=='unknown'&&sample.observation);
    // Hiding an unavailable observation must not promote a fallback to a measured pair.
    const independentOnly=(matched?samples:independent).length&&!framePairAttribution(i)&&!i.difference_investigation&&
      !i.difference_results?.length;
    const priority=reverse&&i.baseline_match?.baseline_priority==='jank'?'P1 目标丢帧':i.baseline_match?.baseline_priority&&baselinePriorityLabel[i.baseline_match.baseline_priority];
    const priorityBadge=priority&&!singleDataset&&!selectedBaseline&&!option?.preview
      ? '<span class="status-badge">'+priority+'</span>':'';
    const badge=singleDataset?"":excluded?'<span class="status-badge">不参与匹配</span>':
      (selectedBaseline&&activeBaseline)||(reverse&&option?.preview)?`<span class="status-badge status-unmatched">${peer}候选预览</span>`:
      independentOnly?'<span class="status-badge">基线仅供参考</span>':
      verified?.basis==='single_control'?'<span class="status-badge">单样本对照</span>':
      verified?.basis==='comparable_group'?'<span class="status-badge">对照组 · '+candidates.length+' 帧</span>':matched
      ? `<span class="status-badge status-matched">已匹配${candidates.length>1?' · 一对多':score!=null?` · ${(Number(score)*100).toFixed(1)}%`:""}</span>`
      : `<span class="status-badge status-unmatched">未匹配${peer}</span>`;

    // A ranked preview leaves the link on the selected baseline.
    const current=option?.detail?.baseline||groupPanel||(candidatePanel?candidateDetails(i).baseline:i.baseline);
    const matchedFrame=matched||selectedBaseline
      ? (option?.preview?options[0].detail?.baseline:current) : null;
    const baselinePanel=singleDataset?"" :options.length
      ? candidateTabs(i,index,options,matchedFrame)
      : groupPanel
      ? versionPanel("baseline",groupPanel,peer+"版本",false,i.baseline_traces,matchedFrame)
      : candidatePanel
      ? `<section class="version-panel"><h3>${peer}${candidates.length>1?'候选帧组':'匹配帧'}</h3>
          ${baselineTraceButtons(i.baseline_traces,current,matchedFrame)}
          <ul>${candidates.map(candidate=>`<li>帧 ID ${esc(candidate.frame_id)} · ${({normal:'正常',jank:'丢帧'})[candidate.status]||'状态待核实'}</li>`).join('')}</ul></section>`
      : matched && i.baseline
      ? versionPanel("baseline",i.baseline,peer+"版本",false,i.baseline_traces,matchedFrame)
      : unmatchedPanel(i.baseline_match,i.baseline_traces,i.baseline_trace_missing,frame.drawing_series?.[i.drawing_timeline?.series_id],reverse);

    return `<article class="frame-card" data-frame-index="${idx}" data-visible-index="${index}">
      <div class="frame-header">
        <div>
          <div class="frame-title">
            <h2>${i.interval_label?`区间：${esc(i.interval_label)}`:`帧 ID：${esc(frameDisplayName(i,idx))}`}</h2>
              ${badge}${priorityBadge}
              <button type="button" class="pager-btn replay-open" data-replay-frame="${index}">▷ 用户操作回放</button>
              <button type="button" class="pager-btn" data-share-frame>传递整帧</button>
              ${typeof feedbackLoad!=='undefined' && feedbackLoad && feedbackParams.has('frame_chat') ? `<button type="button" class="pager-btn" data-chat-card="${index}">对此帧提问</button>` : ''}
              ${frameMechanismBadges(i.target)}
              ${frameMechanismBadges(activeBaseline?.baseline||i.baseline, peer+' · ')}
          </div>
          <div class="context-line">
            ${esc(i.frame_application_label||i.app_name||"未知应用")} · ${esc(i.test_scene_name||"未知测试用例")} · ${esc(executionLabel)} · ${esc(i.unbound_operation?executionCoverageLabel(i.unbound_operation):i.atom_scene_operation||"未知原子操作")}
          </div>
        </div>
        ${frameComparisonButton(i)}
        ${typeof feedbackLoad!=='undefined' && feedbackLoad && i.frame_key ? `<button type="button" class="pager-btn" data-feedback-card="${index}">反馈此帧问题</button>` : ''}
      </div>
      <div class="frame-body">
        ${i.execution_check&&!['执行证据不足，仅对比已对齐阶段','执行观测差异'].includes(i.execution_check.status)
          ?`<details><summary>执行核对 · ${esc(i.execution_check.status)}</summary>${esc(i.execution_check.detail)}</details>`:''}
        ${i.matching_review&&i.matching_review.review_origin!=='native_saved'?`<p class="muted">匹配复核：${esc(({retain:'保留原匹配',reference_only:'保留原匹配',no_correspondence:'无对应帧',insufficient:'匹配未确认',target_only:'单版本'})[i.matching_review.decision]||'未确认')}。${esc(i.matching_review.reason||'')}${i.difference_investigation?.status==='matching_review_withdrawn'?' 原匹配的双帧差异结论已撤下，保留单帧原生事实。':''}</p>`:''}
        ${verified?.reason?`<p class="muted">${esc(verified.reason)}</p>`:''}
        <div class="compare-grid">
          ${versionPanel("target",i.target||{},side==='baseline'?"基线版本":"目标版本",!matched,
            i.target_traces)}
          ${baselinePanel}
        </div>

          ${activeBaseline
          ? `<div class="frame-analysis-columns">
              <section class="frame-analysis-column" aria-label="${own}帧分析">${targetFrameAnalysis(i.target,own+"帧根因",i.key_evidence)}</section>
              <section class="frame-analysis-column baseline-candidate-analysis" aria-label="${peer}帧分析">${candidateAnalysis(activeBaseline,peer)}</section>
            </div>`
          : showPair?pairedFrameAnalysis(i):targetFrameAnalysis(i.target,singleTitle,i.key_evidence)}
          ${(showPair&&!independentOnly)||newFrame?frameDifferenceAnalysis(i):''}
          ${independent.length?analysisResultList([],independent[0].scope==='operation'?'同操作独立对照（非帧对）':'同执行锚点间独立对照（非帧对）',[],true,
            independent.map(sample=>'<div class="analysis-result-evidence" data-independent-sample>'+esc(sample.observation)+'</div>').join('')):''}
          ${selectedBaseline&&activeBaseline&&(framePairAttribution(i)?.status==='measured'||i.difference_investigation?.attribution||i.conclusion_mode==='difference'&&i.difference_results?.length)?
            `<details class="analysis-result-group"><summary>预分析差异${i.baseline?.vsync_id!=null?' · 基线 VSync '+esc(i.baseline.vsync_id):''}</summary>
              ${frameDifferenceAnalysis(i)}</details>`:''}
          ${i.target?.optimization_proposals?.length?optimizationProposalList(i.target?.optimization_proposals):''}
          ${[['target',side==='baseline'?'基线帧':'目标帧'],['baseline',peer+'帧']].map(([side,label])=>{const frame=i[side],agent=frame?.agent_investigation;return (agent?`<p class="muted">${label} codrax agent：${esc(agent.status==='succeeded'?(agent.reason_code==='valid_model_root_cause_selection_unavailable'?'根因未确认':agent.reason_code?'结构化结果不可用':agent.result_status==='unknown'?'未确认目标帧根因':'已完成调查'):agent.status==='failed'?'调查失败':'状态未确认')}${agent.error?'；'+esc(agent.error):''}</p>${agent.answer_markdown?`<details class="analysis-result-group"><summary>${label} codrax agent 分析结果</summary><pre style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(agent.answer_markdown)}</pre></details>`:''}`:'')+(frame?.llm_candidates?.length?`<details class="analysis-result-group"><summary>${label}模型候选解释（待验证）</summary>${frame.llm_candidates.map(c=>`<p><strong>${esc(c.conclusion)}</strong>：${esc(c.reason)}<br>引用：${esc((c.evidence_ids||[]).join("、"))}</p>`).join("")}</details>`:'');}).join('')}
          ${i.presentation_validation?.frames?.length?`<details class="analysis-result-group"><summary>图层呈现证据</summary>${i.presentation_validation.frames.flatMap(f=>f.layers||[]).map(p=>`<p><strong>${esc(p.layer_name||'未命名图层')}</strong>：${esc(p.presentation_status==='presented'?'FrameTimeline 已关联显示侧呈现记录':p.presentation_status==='dropped'?'FrameTimeline 标记为丢弃':'呈现关联待确认')}；${esc(p.timeliness==='late'?'FrameTimeline 标记为延迟呈现':p.timeliness==='on_time_or_early'?'显示记录为按时或提前呈现':'及时性待确认')}</p>`).join('')}</details>`:''}
          ${cpuStageContext(i.target,own)}${cpuStageContext(activeBaseline?.baseline||i.baseline,peer)}
          ${i.trace_evidence||activeBaseline||i.drawing_timeline?`<button type="button" class="pager-btn" data-frame-thumbnail="${index}" aria-expanded="false"
            aria-controls="frame-thumbnail-${index}">展开 Trace 缩略图</button>
          <div id="frame-thumbnail-${index}" hidden></div>`:''}
      </div>
    </article>`;
  }

  async function renderFrameThumbnail(panel,item){
    const api=globalThis.PerfSageFrameTraceEvidence;
    const side=frSide?.value||'target';
    const option=baselineOptions(item,codraxBaseline(item,side))[candidateIndex(item)];
    const detail=option?.detail;
    panel.innerHTML='<div role="status">正在加载 Trace 证据…</div>';
    const trace=panel.firstElementChild;
    if(item.drawing_timeline)trace.insertAdjacentHTML('beforebegin',drawingTimeline(item,option?.preview));
    if(!item.trace_evidence&&!detail){trace.remove();panel.dataset.thumbnailReady='1';return;}
    try{
      const window=await frameEvidence(item,detail);
      if(!trace.isConnected)return;
      const frames={target:item.target,baseline:detail?.baseline||item.baseline};
      const projected={...window};
      for(const key of ['target','baseline']){
        const frame=frames[key];
        if(!frame||!window?.[key])continue;
        const single=frameAttributionRows(frame);
        if(single)projected[key]=api.attributionWindow(window[key],frame,single);
      }
      const sheet=globalThis.PerfSageEvidenceSheet;
      const pair=sheet?.pairing({item,frames:[frames.target,frames.baseline],side,
        candidate:!!detail&&!option.original,comparison:framePairAttribution(item)});
      trace.innerHTML=api.renderEvidence(projected,side);
      if(pair?.confirmed)sheet.markDifferences(trace,[projected.target,projected.baseline],pair);
      if(detail&&!window.baseline){
        const gap=document.createElement('p');
        gap.className='muted';
        gap.textContent='未保存该'+(side==='baseline'?'目标':'基线')+'帧的 Trace 缩略图。';
        trace.append(gap);
      }
      trace.removeAttribute('role');
      panel.dataset.thumbnailReady='1';
    }catch(error){
      if(!trace.isConnected)return;
      trace.textContent='无法加载 Trace 证据：'+error.message;
      if(error.retryable){
        const retry=document.createElement('button');
        retry.type='button';
        retry.className='pager-btn';
        retry.textContent='重新加载证据';
        retry.addEventListener('click',()=>renderFrameThumbnail(panel,item));
        trace.append(retry);
      }
    }
  }
  async function frameEvidence(item,detail){
    const api=globalThis.PerfSageFrameTraceEvidence;
    const [evidence,baseline]=await Promise.all([api.resolveEvidence(item),
      detail?api.resolveEvidence(detail):null]);
    return detail?{...evidence,baseline:baseline?.baseline}:evidence;
  }

  const shareSelector='[data-share-frame],[data-share-row]';
  function openFrameSheet(share,restore){
      const card=share.closest('.frame-card');
      const item=visibleFrames[Number(card.dataset.visibleIndex)];
      const side=frSide?.value||'target';
      const option=baselineOptions(item,codraxBaseline(item,side))[candidateIndex(item)];
      const difference=share.dataset.shareKind==='difference';
      // A folded pre-analysis difference always belongs to its original pair.
      const detail=difference||option?.original?null:option?.detail||
        (!item.baseline&&item.operation_frame_match?.candidates?.length?candidateDetails(item):null);
      const peer=share.closest('.frame-analysis-column')?.previousElementSibling!=null;
      const body=share.closest('.analysis-result-body');
      const root=body?.querySelector('.analysis-result-root');
      const frames=[item.target,detail?.baseline||item.baseline];
      // Older cards have displayed observations and local ranks but no native ledger.
      // Keep the actual card order, including local observations and merged evidence.
      const rows=frames.map((frame,index)=>{
        if(!frame)return null;
        const ledger=frameAttributionRows(frame);
        if(ledger?.length)return ledger;
        const column=card.querySelectorAll('.frame-analysis-column')[index]||card.querySelector('.frame-body');
        return [...column.querySelectorAll('div.analysis-result-group [data-share-kind="saved"]')].map(button=>{
          const body=button.closest('.analysis-result-body');
          const title=body.querySelector('.analysis-result-root');
          const name=title.title||title.textContent;
          const rank=button.dataset.shareRank;
          const record=frame.analysis_results?.find(r=>r.root_cause===name&&String(r.rank)===rank);
          return {root_cause:name,rank,evidence:body.querySelector('.analysis-result-evidence')?.textContent,
            impact_us:record?.impact_duration_ns==null?null:record.impact_duration_ns/1000};
        });
      });
      const selected=peer?1:0;
      const comparison=framePairAttribution(item);
      const differences=detail?null:comparison?.status==='measured'?displayedFrameRows(item):
        !comparison&&item.conclusion_mode==='difference'&&hasFrameMatch(item)
          ?legacyDifferenceRows(item).map(r=>({...r,impact_us:r.impact_duration_ns/1000})):null;
      const source=difference?differences:rows[selected];
      const entry=source?.[Number(share.dataset.shareRow)];
      const row=entry?.root_cause===root?.title?entry:source?.find(r=>r.root_cause===root?.title&&String(r.rank)===share.dataset.shareRank);
      const issue=root&&{name:root.title||root.textContent,description:body.querySelector('.analysis-result-evidence')?.textContent,
        rank:share.dataset.shareRank,row,selected,difference};
      const name=issue?.name||getFrameFirstConclusion(item);
      if(restore&&restore.name!==name)return false;
      const impactFor=selection=>{
        const impactSide=selection?.selected?(side==='target'?'baseline':'target'):side;
        const scope=impactSide==='target'?targetItems:frame.baseline_items;
        return globalThis.PerfSageEvidenceSheet.impact(scope,item,selection?.name||getFrameFirstConclusion(item),impactSide,!selection,!!selection?.difference,card=>{
          if(selection?.difference)return ['measured','new_frame'].includes(framePairAttribution(card)?.status)?displayedFrameRows(card):card.difference_results;
          return frameAttributionRows(card.target)||card.target.analysis_results;
        },causeClusterKey,frameComparisonKey);
      };
      const options=baselineOptions(item,codraxBaseline(item,side));
      const matched=codraxBaseline(item,side)?options[0]?.detail?.baseline:
        item.baseline_match?.matched&&!item.baseline_match.reference_only?item.baseline:null;
      const links=[baselineTraceButtons(item.target_traces,frames[0]),baselineTraceButtons(item.baseline_traces,frames[1],matched)];
      const locator={name,button:[...card.querySelectorAll(shareSelector)].indexOf(share),candidate:candidateIndex(item)};
      const route={issue_index:items.indexOf(item),issue_key:item.frame_key,issue_side:side,
        section:document.querySelector('[data-app-platform][aria-pressed="true"]')?.dataset.appPlatform||'report'};
      globalThis.PerfSageEvidenceSheet.open({item,frames,rows,issue,side,candidate:!!detail,comparison,impact:impactFor(issue),impactFor,links,locator,route,restore,
        differences,
        context:card.querySelector('.context-line').textContent.trim(),versions:REPORT_DATA.overview?.version_comparison,
        load:()=>frameEvidence(item,detail)});
      return true;
  }
  frlist?.addEventListener('click',async event=>{
    const share=event.target.closest(shareSelector);
    if(share)return openFrameSheet(share);
    const replay=event.target.closest('[data-replay-frame],[data-drawing-replay]');
    if(replay){
      const index=replay.dataset.replayFrame??replay.closest('[id^="frame-thumbnail-"]').id.slice('frame-thumbnail-'.length);
      globalThis.PerfSageReplay.open(REPORT_DATA,visibleFrames[Number(index)],'frame');
      return;
    }
    const feedback=event.target.closest('[data-feedback-card]');
    const chat=event.target.closest('[data-chat-card]');
    if((chat || feedback) && feedbackLoad){
      const item=visibleFrames[Number(chat?.dataset.chatCard??feedback.dataset.feedbackCard)];
      const side=frSide?.value||'target';
      const section=document.querySelector('[data-app-platform][aria-pressed="true"]')?.dataset.appPlatform||'report';
      const preview=chat && side==='target' ? baselineOptions(item,codraxBaseline(item,side))[candidateIndex(item)]?.previewFrame : undefined;
      parent.postMessage({type:chat?'perfsage.frame-chat':'perfsage.frame-feedback',load_id:feedbackLoad,
        preview,vsync:item.target?.vsync_id,
        frame:{section,side,index:items.indexOf(item),key:item.frame_key},
        label:[side==='baseline'?'基线帧':'目标帧',item.interval_label||frameDisplayName(item),item.app_name,item.test_scene_name,item.atom_scene_operation].filter(Boolean).join(' · ')},'*');
      return;
    }
    const tab=event.target.closest('[data-candidate-card]');
    if(tab){
      const item=visibleFrames[Number(tab.dataset.candidateCard)];
      const position=Number(tab.dataset.candidatePosition);
      if(!item||position===candidateIndex(item))return;
      candidateSelections.set(item,position);
      const card=tab.closest('.frame-card');
      const thumbnail=card.querySelector('[data-frame-thumbnail]');
      const expanded=thumbnail?.getAttribute('aria-expanded')==='true';
      if(thumbnail)globalThis.PerfSageFrameTraceEvidence.release(document.getElementById(thumbnail.getAttribute('aria-controls')));
      // Rebuild just this card so pair-dependent conclusions follow the selected frame.
      const index=Number(tab.dataset.candidateCard);
      const template=document.createElement('template');
      template.innerHTML=frameCard(item,Number(card.dataset.frameIndex),index,frSide?.value||'target');
      const next=template.content.firstElementChild;
      card.replaceWith(next);
      next.querySelector('[data-candidate-position][aria-pressed="true"]').focus({preventScroll:true});
      if(expanded)next.querySelector('[data-frame-thumbnail]')?.click();
      return;
    }
    const focus=event.target.closest('[data-drawing-focus]');
    if(focus){
      if(focus.getAttribute('aria-pressed')==='true')return;
      const panel=focus.closest('[id^="frame-thumbnail-"]');
      const item=visibleFrames[Number(panel.id.slice('frame-thumbnail-'.length))];
      const option=baselineOptions(item,codraxBaseline(item,frSide?.value||'target'))[candidateIndex(item)];
      focus.closest('.drawing-timeline').outerHTML=drawingTimeline(item,option?.preview,focus.dataset.drawingFocus==='focus');
      const zoomed=panel.querySelector('.drawing-scroll svg[data-center]');
      if(zoomed){
        const scroll=zoomed.parentElement;
        const axis=zoomed.querySelector('[data-drawing-axis]');
        const pin=()=>axis.setAttribute('transform',`translate(${scroll.scrollLeft*zoomed.viewBox.baseVal.width/zoomed.clientWidth} 0)`);
        scroll.addEventListener('scroll',pin,{passive:true});
        scroll.scrollLeft=scroll.scrollWidth*Number(zoomed.dataset.center)-scroll.clientWidth/2;
        pin();
      }
      panel.querySelector('[data-drawing-focus][aria-pressed="true"]').focus({preventScroll:true});
      return;
    }
    const button=event.target.closest('[data-frame-thumbnail]');
    if(!button)return;
    const panel=document.getElementById(button.getAttribute('aria-controls'));
    const open=button.getAttribute('aria-expanded')==='false';
    button.setAttribute('aria-expanded',String(open));
    button.textContent=open?'收起 Trace 缩略图':'展开 Trace 缩略图';
    panel.hidden=!open;
    const api=globalThis.PerfSageFrameTraceEvidence;
    if(!open){api.collapse(panel);return;}
    if(api.reopen(panel))return;
    await renderFrameThumbnail(panel,visibleFrames[Number(button.dataset.frameThumbnail)]);
  });



  const frameMechanismLabels=new Map([
    ['accessibility_wakeup','无障碍唤醒'], ['shader_compile','Shader 编译'],
    ['jit_compile','JIT 编译'], ['gc_activity','GC 活动'],
    ['first_frame','首帧'], ['background_frame','后台帧'], ['not_presented_frame','未送显帧'],
    ['test_influenced_frame','测试影响帧']
  ]);
  function frameMechanismLabel(id){
    return frameMechanismLabels.get(id)||'';
  }

  function frameMechanismBadges(frame, prefix=''){
    const evidence = new Map([
      ['wakeup_chain','唤醒链包含无障碍进程'], ['frame_interface','帧内无障碍接口点位'],
      ['binder_reply_70ms','无障碍 Binder reply 结束到帧开始的间隔（70 ms 内，时间推断）'],
      ['frame_shader','帧线程内的编译点位'], ['compilation_dependency','帧依赖毕昇编译线程'],
      ['rs_shader_cache','含已关联 RS 渲染阶段的 Shader 加载或编译，时长为已关联 Shader 区间的并集'],
      ['process_overlap','同进程 JIT 编译与帧时间重叠'], ['frame_gc','帧线程执行 GC'],
      ['gc_wait','帧线程等待 GC'], ['gc_dependency','帧依赖正在执行 GC 的线程'],
      ['first_draw_marker','同一帧的明确首绘点位'],
      ['activity_resume_first_frame','同一应用线程 ActivityResume 完成后的第一帧'],
      ['ability_background','同一 Ability 已切换到后台'], ['window_hidden','同一窗口已变为不可见'],
      ['activities_stopped','从进程启动跟踪的 Activity 均已停止'],
      ['dropped_surface_frame','已关联图层的实际 FrameTimeline 记录明确标记丢弃'],
      ['dropped_buffer_generation','帧提交的 Buffer 在同一队列提交代次被明确丢弃'],
      ['no_render_submission','同帧渲染任务已结束，至下一应用帧前未观察到应用提交新内容'],
      ['no_rs_transaction','至下一应用帧前未观察到应用提交 RS 事务或独立 Buffer'],
      ['hidumper_frame_call','帧内函数包含 hidumper'], ['hidumper_dependency_thread','依赖线程名包含 hidumper'],
      ['hidumper_dependency_call','依赖线程在关联区间内的函数包含 hidumper']
    ]);
    return (frame?.special_frame_tags || []).map(tag => {
      const label = tag.evidence==='rs_shader_cache'?'Shader 加载或编译':frameMechanismLabel(tag.id);
      if(!label)return '';
      const ns=tag.duration_ns;
      const time=Number.isFinite(ns)&&ns>=0
        ? ` · ${ns>0&&ns<1000?'<0.001':Number((ns/1e6).toFixed(3))} ms`
        : '';
      return `<span class="status-badge status-mechanism" title="${esc(evidence.get(tag.evidence) || label)}">${esc(prefix + label + time)}</span>`;
    }).join('');
  }

  function renderFrames(reset=true){
    if(!frlist)return;
    const viewSide=document.getElementById('frViewSide')?.value||'target';
    if(reset!==false){
      framePage=1;
      const q=(frs.value||"").trim().toLowerCase();
      const [matchFilter,statusFilter]=viewSide==='baseline'?[targetMatchFilter,targetStatusFilter]:[frm,frb];
      const [apps,cases,operations,mechanisms,radarKinds,matchStates,peerStates]=[
        fra,frc,fro,frMechanism,frRadar,matchFilter,statusFilter]
        .map(select=>new Set(selectedFrameValues(select)));
      const roots=new Set(selectedFrameValues(frr).map(causeClusterKey));
      const firstCauseOnly=document.getElementById('frFirstCauseOnly')?.checked;
      const min=frDurationMin?.valueAsNumber??NaN, max=frDurationMax?.valueAsNumber??NaN;
      const durationMetric=frDurationMetric?.value;
      const durationError=frDurationMin?.validity.badInput||frDurationMax?.validity.badInput
        ? '时长上下限需填写数字。'
        : min>max?'时长下限不能大于上限。':'';
      if(frDurationError)frDurationError.textContent=durationError;
      const checkDuration=Number.isFinite(min)||Number.isFinite(max);
      filteredFrames=items.filter(i=>{
        if(durationError)return false;
        if(checkDuration){
          const ms=frameDurationMetric(i,durationMetric);
          if(!Number.isFinite(ms)||ms<min||ms>max)return false;
        }
        if(frEvidence?.checked&&!i.trace_evidence)return false;
        if(frCodrax?.checked&&!frameHasCodraxAnalysis(i))return false;
        if(apps.size&&!apps.has(i.app_name))return false;
        if(cases.size&&!cases.has(i.test_scene_name))return false;
        if(operations.size&&!operations.has(i.atom_scene_operation))return false;
        if(roots.size&&!roots.has(causeClusterKey(getFrameFirstConclusion(i))))return false;
        if(mechanisms.size&&![i.target,i.baseline].some(frame=>frame?.special_frame_tags?.some(tag=>mechanisms.has(tag.id))))return false;
        if(radarKinds.size&&!i.target?.harmony_radar_hits?.some(hit=>radarKinds.has(hit.kind)))return false;
        const matched=hasFrameMatch(i);
        const matchState=matched?'matched':i.baseline_match?.comparison_exclusion?'excluded':i.baseline_match?.not_applicable?null:'unmatched';
        if(matchStates.size&&!matchStates.has(matchState))return false;
        if(peerStates.size){
          if(!matched)return false;
          const candidates=i.operation_frame_match?.candidates;
          if(candidates?.length ? !candidates.every(candidate=>peerStates.has(candidate.status))
            : !peerStates.has(i.baseline?.frame_status))return false;
        }
        return focusedReportFrame ? i===focusedReportFrame : !q||getFrameSearchText(i,firstCauseOnly).includes(q);
      }).sort((a,b)=>compareReportFrames(a,b,frsort.value));
      frcount.textContent=filteredFrames.reduce((total,row)=>total+(row.frame_count??1),0);
    }
    const rows=filteredFrames;
    const pages=Math.max(1,Math.ceil(rows.length/FRAME_PAGE_SIZE));
    framePage=Math.min(framePage,pages);
    const offset=(framePage-1)*FRAME_PAGE_SIZE;
    const nextFrames=rows.slice(offset,offset+FRAME_PAGE_SIZE);
    // Keep expanded evidence and its listeners when the same cards stay on screen.
    const sameCards=frlist.firstElementChild?.dataset.frameIndex===String(offset)
      && nextFrames.length===visibleFrames.length && nextFrames.every((item,index)=>item===visibleFrames[index]);
    if(!sameCards){
      visibleFrames=nextFrames;
      globalThis.PerfSageFrameTraceEvidence?.beginFramePage?.();
      frlist.innerHTML=rows.length?visibleFrames.map((item,index)=>frameCard(item,offset+index,index,viewSide)).join(""):`<div class="empty-state">${viewSide==='baseline'&&!frame.baseline_items_available?'此结果未保存完整基线丢帧卡片，请使用更新后的程序重新运行分析。':items.length?'当前筛选条件下暂无帧数据':viewSide==='baseline'?'暂无已保存的基线丢帧记录':'无丢帧'}</div>`;
    }
    const pager=document.getElementById('framePager');
    if(pager){
      pager.innerHTML=pages>1?`<button type="button" class="pager-btn" data-frame-page="prev" ${framePage===1?'disabled':''}>上一页</button><span class="pager-status">${framePage} / ${pages} · 共 ${rows.length} 帧</span><button type="button" class="pager-btn" data-frame-page="next" ${framePage===pages?'disabled':''}>下一页</button>`:'';
      pager.querySelector('[data-frame-page="prev"]')?.addEventListener('click',()=>{framePage--;renderFrames(false);frlist.scrollIntoView({block:'start'});});
      pager.querySelector('[data-frame-page="next"]')?.addEventListener('click',()=>{framePage++;renderFrames(false);frlist.scrollIntoView({block:'start'});});
    }
  }
  [fra,frc,fro,frr].filter(Boolean).forEach(el=>el.addEventListener("change",()=>{if(el===frr)delete frr.overviewFirstConclusionRoot;cascadeFrame();renderFrames()}));
  for(const [match,status,peer] of [[frm,frb,'基线'],[targetMatchFilter,targetStatusFilter,'目标']]){
    match?.addEventListener('change',renderFrames);
    status?.addEventListener('change',renderFrames);
    if(match?.multiple){
      const states={matched:'已匹配',unmatched:'未匹配'};
      const rows=match===frm?targetItems:frame.baseline_items||[];
      if(rows.some(i=>i.baseline_match?.comparison_exclusion))states.excluded='不参与匹配';
      setOptions(match,Object.keys(states),[],0,state=>states[state]);
    }
    if(status?.multiple)setOptions(status,['jank','normal'],[],0,state=>peer+(state==='jank'?'丢帧':'未丢帧'));
  }
  frMechanism?.addEventListener('change',renderFrames);
  frRadar?.addEventListener('change',renderFrames);
  if(frs)frs.addEventListener("input",()=>{focusedReportFrame=null;renderFrames();});
  frDurationMetric?.addEventListener('change',renderFrames);
  frDurationMin?.addEventListener('input',renderFrames);
  frDurationMax?.addEventListener('input',renderFrames);
  document.getElementById('frFirstCauseOnly')?.addEventListener('change',renderFrames);
  if(frsort)frsort.addEventListener("change",renderFrames);
  if(frEvidence)frEvidence.addEventListener('change',renderFrames);
  if(frCodrax)frCodrax.addEventListener('change',renderFrames);
  if(frSide)frSide.addEventListener('change',()=>{switchFrameSide(frSide.value,{keepFilters:true});renderFrames();});
  setOptions(frMechanism,[...frameMechanismLabels.keys()],selectedFrameValues(frMechanism),0,frameMechanismLabel);
  if(frRadar?.multiple){
    // Both lists store the current version's frame in target, independent of any paired baseline.
    const hasRadar=item=>item.target?.harmony_radar_hits?.length;
    if(targetItems.some(hasRadar)||frame.baseline_items?.some(hasRadar)){
      setOptions(frRadar,Object.keys(radarTypes),selectedFrameValues(frRadar),0,kind=>radarTypes[kind]);
    }else{
      frRadar.closest('.frame-filter').remove();
    }
  }
  cascadeFrame();frameUiReady=true;
  if(sheetLink){
    const side=sheetLink.get('issue_side');
    const card=(side==='baseline'?frame.baseline_items:targetItems)?.[Number(sheetLink.get('issue_index'))];
    let state;
    try{state=JSON.parse(sheetLink.get('sheet'));}catch{ /* Invalid shared link. */ }
    let opened=false;
    if(card&&card.frame_key===sheetLink.get('issue_key')&&['target','baseline'].includes(side)&&
        Number.isInteger(state?.button)&&Number.isInteger(state.candidate)&&
        (state.candidate===0||baselineOptions(card,codraxBaseline(card,side))[state.candidate])){
      candidateSelections.set(card,state.candidate);
      focusReportFrame(card.frame_key,false,card,side);
      const el=frlist.querySelector(`[data-visible-index="${visibleFrames.indexOf(card)}"]`);
      const share=el?.querySelectorAll(shareSelector)[state.button];
      opened=share&&openFrameSheet(share,state);
    }
    if(!opened){
      renderFrames();
      const notice=document.createElement('p');
      notice.setAttribute('role','alert');
      notice.textContent='证据链接已失效，无法定位原帧或问题。请从原报告重新传递。';
      frlist.prepend(notice);
    }
  }else if(feedbackLoad && feedbackParams.has('issue_key')){
    const side=feedbackParams.get('issue_side');
    const card=(side==='baseline'?frame.baseline_items:targetItems)?.[Number(feedbackParams.get('issue_index'))];
    if(card && card.frame_key===feedbackParams.get('issue_key')){
      focusReportFrame(card.frame_key,false,card,side);
    }else{
      parent.postMessage({type:'perfsage.frame-unavailable',load_id:feedbackLoad},'*');
      renderFrames();
    }
  }else if(initial==='frame')renderFrames();

  function getIssueCopyText(i){
    const frames=(i.representative_frame_keys||[]).map(functionNameFromFrameKey).join("、");
    return [
      `【${causeTitle(i.root_cause)}】`,
      `责任领域：${i.owner_domain||"待确认"}`,
      `${i.affected_frames??0} 影响帧 · ${i.total_frame_ratio??0}% 占目标版本总帧 · ${(i.representative_frame_keys||[]).length} 典型帧`,
      `关键证据：${i.evidence_summary||"-"}`,
      ...issueOperationTexts(i),
      frames?`典型帧：${frames}`:""
    ].filter(Boolean).join("\n");
  }

  function issueOperationTexts(issue){
    const locations=issue.main_atom_operations||[];
    if(!locations.length)return [`${issue.app_name||""} / ${issue.atom_scene_operation||""}`];
    const operations=new Map();
    for(const location of locations){
      const app=location.app_name||"-",operation=location.atom_scene_operation||"-";
      const key=JSON.stringify([app,operation]);
      const row=operations.get(key)||{app,operation,count:0,complete:true};
      const count=location.affected_frames;
      if(Number.isSafeInteger(count)&&count>=0)row.count+=count;
      else row.complete=false;
      operations.set(key,row);
    }
    return [...operations.values()].map(row=>`${row.app}/${row.operation}/${row.complete?row.count+'帧':'影响帧数未提供'}`);
  }

  function renderIssueList(){
    const list=document.getElementById("issueList");
    if(!list)return;
    const rows=(window.REPORT_DATA?.overview?.issue_list || REPORT_DATA?.overview?.issue_list || []);
    const search=(document.getElementById("issueSearch")?.value||"").trim().toLowerCase();
    const domain=document.getElementById("issueDomainFilter")?.value||"";

    const filtered=rows.filter(i=>{
      if(domain && i.owner_domain!==domain)return false;
      if(!search)return true;
      const txt=[
        i.app_name,i.test_scene_name,i.atom_scene_operation,
        i.root_cause,i.owner_domain,i.evidence_summary,
        ...(i.representative_frame_keys||[]),
        ...(i.representative_frame_keys||[]).map(functionNameFromFrameKey)
      ].join(" ").toLowerCase();
      return txt.includes(search);
    });

    const emptyMessage=rows.length?"没有符合当前筛选条件的问题":"当前报告未生成问题清单数据，请检查报告整合阶段的 issue_list 输出";
    list.innerHTML=filtered.map(i=>`
      <article class="issue-card">
        <div class="issue-card-main">
          <div class="issue-title-row">
            <div>
              <div class="issue-title" title="${esc(i.root_cause)}">${esc(causeTitle(i.root_cause))}</div>
            </div>
            <span class="domain-badge">${esc(i.owner_domain||"待确认")}</span>
          </div>

          <div class="issue-stats">
            <span><strong>${esc(i.affected_frames??0)}</strong> 影响帧</span>
            <span><strong>${esc(i.total_frame_ratio??0)}%</strong> 占目标版本总帧</span>
            <span><strong>${esc((i.representative_frame_keys||[]).length)}</strong> 典型帧</span>
          </div>

          <div class="issue-evidence">
            <span class="issue-evidence-label">关键证据</span>
            <span style="white-space:pre-line">${esc(i.evidence_summary||"-")}</span>
          </div>

          <div class="issue-path">${issueOperationTexts(i).map(line=>`<div>${esc(line)}</div>`).join('')}</div>

          <div class="issue-frames">
            ${(i.representative_frame_keys||[]).map(f=>`<button class="frame-chip" type="button" data-frame-key="${esc(f)}">${esc(functionNameFromFrameKey(f))}</button>`).join("")}
          </div>
        </div>

        <div class="issue-actions">
          <button class="issue-copy-btn" type="button" data-issue-id="${esc(i.issue_id)}">复制问题</button>
        </div>
      </article>
    `).join("") || `<div class="empty-state">${emptyMessage}</div>`;

    list.querySelectorAll(".issue-copy-btn").forEach(btn=>{
      btn.addEventListener("click", async ()=>{
        const issue=rows.find(x=>x.issue_id===btn.dataset.issueId);
        if(!issue)return;
        const text=getIssueCopyText(issue);
        try{
          await navigator.clipboard.writeText(text);
          const old=btn.textContent;
          btn.textContent="已复制";
          setTimeout(()=>btn.textContent=old,1200);
        }catch(e){
          window.prompt("复制以下问题内容：",text);
        }
      });
    });

    list.querySelectorAll(".frame-chip").forEach(btn=>{
      btn.addEventListener("click", ()=>{
        focusReportFrame(btn.dataset.frameKey);
      });
    });
  }

  function initIssueList(){
    const rows=(window.REPORT_DATA?.overview?.issue_list || REPORT_DATA?.overview?.issue_list || []);
    const domain=document.getElementById("issueDomainFilter");
    if(domain){
      [...new Set(rows.map(x=>x.owner_domain).filter(Boolean))].sort().forEach(v=>{
        const opt=document.createElement("option");
        opt.value=v; opt.textContent=v; domain.appendChild(opt);
      });
      domain.addEventListener("change",renderIssueList);
    }
    const search=document.getElementById("issueSearch");
    if(search)search.addEventListener("input",renderIssueList);
    renderIssueList();
  }

  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",initIssueList);
  }else{

  }

  function renderDonutChart(containerId, rows, labelKey, valueKey, baselineKey){
    const el=document.getElementById(containerId);
    if(!el)return;
    const rootPalette=["#4668b0","#667fc0","#8798cf","#a7b2dd","#c5cce8","#dde1eb"];
    const appPalette=["#2f7d78","#4f928d","#75aaa5","#9bc1bd","#bfd8d5","#dce7e5"];
    const palette=containerId==='rootCauseChart'?rootPalette:appPalette;
    const sortByDelta=el.dataset.sortByDelta==='true';
    const source=(rows||[]).map(row=>({...row,_value:Number(row[valueKey]||0),
      _baseline:baselineKey==null?0:Number(row[baselineKey]||0)}))
      .filter(row=>row._value>0||row._baseline>0)
      .sort((a,b)=>{
        const targetOrder=b._value-a._value;
        if(sortByDelta)return (b._value-b._baseline)-(a._value-a._baseline)||targetOrder;
        return targetOrder;
      });
    if(!source.length){el.innerHTML=containerId==='rootCauseChart'
      ?'<div class="empty-row">尚无可汇总的根因；跨帧观察不计入根因</div>'
      :'<div class="empty-row">暂无应用归属数据</div>';return;}
    const items=source.length>6?[...source.slice(0,5),{
      [labelKey]:"其他",
      _value:source.slice(5).reduce((sum,row)=>sum+row._value,0),
      _baseline:source.slice(5).reduce((sum,row)=>sum+row._baseline,0)
    }]:source;
    const total=items.reduce((sum,row)=>sum+row._value,0);
    let cursor=0;
    const segments=items.map((row,index)=>{const start=cursor;cursor+=total?row._value/total*100:0;return `${palette[index%palette.length]} ${start.toFixed(3)}% ${cursor.toFixed(3)}%`});
    const legend=items.map((row,index)=>{const percent=total?row._value/total*100:0;const baseline=baselineKey==null?'':`<small>基线 ${row._baseline} 帧</small>`;return `<li><i style="background:${palette[index%palette.length]}"></i><span title="${esc(row[labelKey])}">${esc(row[labelKey])}</span><strong>${row._value} 帧</strong><em>${percent.toFixed(1)}%</em>${baseline}</li>`}).join('');
    el.innerHTML=`<div class="donut-layout"><div class="donut-chart" role="img" aria-label="目标版本${esc(containerId==='rootCauseChart'?'根因':'应用')}分布饼图" style="background:${total?`conic-gradient(${segments.join(',')})`:'#dde1eb'}"><div><strong>${total}</strong><span>${containerId==='rootCauseChart'?'根因计次':'目标丢帧'}</span></div></div><ul class="donut-legend">${legend}</ul></div>`;
  }
  function renderSingleRootCauseChart(){
    renderDonutChart("rootCauseChart", REPORT_DATA?.overview?.root_cause_distribution||[], "root_cause", "affected_frames", "baseline_count");
  }
  function renderApplicationDonutChart(){
    renderDonutChart("applicationChart", REPORT_DATA?.overview?.application_distribution||[], "app_name", "target_count", "baseline_count");
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",()=>{renderSingleRootCauseChart();renderApplicationDonutChart();});
  }else{
    renderSingleRootCauseChart();renderApplicationDonutChart();
  }

  function normalizeCoreIssueCards(){
    const issues=REPORT_DATA?.overview?.core_issues||[];
    const cards=document.querySelectorAll(".core-issue-card");
    cards.forEach((card,idx)=>{
      const i=issues[idx]; if(!i)return;
      const meta=card.querySelector(".core-issue-meta");
      if(meta){
        meta.innerHTML=`<span>影响 <strong>${esc(i.affected_frames??0)}</strong> 帧</span>
          <span>占目标版本总帧 <strong>${esc(i.total_frame_ratio??0)}%</strong></span>`;
      }
    });
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",normalizeCoreIssueCards);
  }else{
    normalizeCoreIssueCards();
  }

  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",()=>{initIssueList();renderSingleRootCauseChart();renderApplicationDonutChart();});
  }else{
    initIssueList();renderSingleRootCauseChart();renderApplicationDonutChart();
  }

  function getFrameRootCauses(item){
    const displayed=displayedFrameRows(item);
    if(displayed)return displayed.map(row=>row.root_cause);
    const problems=(item?.target?.problem_causes||[]).map(x=>x.label).filter(Boolean);
    if(item?.baseline_match?.matched){
      if(item.difference_investigation?.attribution)return [getFrameFirstConclusion(item)];
      return [...new Set([...legacyDifferenceRows(item).slice(0,3).map(x=>x.root_cause),...problems])];
    }
    return [...new Set([...(item?.target?.analysis_results||[]).slice(0,3).map(x=>x.root_cause).filter(Boolean),...problems])];
  }

  function getFrameFirstConclusion(item){
    const single=frameAttributionRows(item.target);
    if(single)return single[0].root_cause;
    const target=item.target||{};
    if(target.frame_local_observation?.domain==='frame_local_absolute'){
      return target.frame_local_observation.root_cause||'原因待确认';
    }
    return target.analysis_results?.[0]?.root_cause||target.displayed_primary_problem?.label||target.root_cause||'原因待确认';
  }


  function coreIssueCopyText(issue){
    const atoms=(issue.main_atom_operations||[])
      .slice(0,3)
      .map(x=>`${x.atom_scene_operation}（${x.affected_frames}帧）`)
      .join("、");

    return [
      `【${issue.root_cause||"性能问题"}】`,
      `影响范围：${issue.affected_frames??0} 帧，占目标版本总帧 ${issue.total_frame_ratio??0}%`,
      issue.main_app_name?`主要应用：${issue.main_app_name}`:"",
      issue.main_test_scene_name?`主要测试用例：${issue.main_test_scene_name}`:"",
      atoms?`主要原子操作：${atoms}`:"",
      issue.summary?`问题说明：${issue.summary}`:""
    ].filter(Boolean).join("\n");
  }

  function bindCoreIssueActions(){
    const issues=REPORT_DATA?.overview?.core_issues||[];

    document.querySelectorAll(".core-copy-btn").forEach(btn=>{
      btn.addEventListener("click",async()=>{
        const idx=Number(btn.dataset.coreIndex);
        const issue=issues[idx];
        if(!issue)return;
        const text=coreIssueCopyText(issue);
        try{
          await navigator.clipboard.writeText(text);
          const old=btn.textContent;
          btn.textContent="已复制";
          setTimeout(()=>btn.textContent=old,1200);
        }catch(e){
          window.prompt("复制以下问题内容：",text);
        }
      });
    });

    document.querySelectorAll(".core-drill-btn").forEach(btn=>{
      btn.addEventListener("click",()=>{
        const root=btn.dataset.rootCause||"";
        switchFrameSide('target');
        // Overview issues describe the whole report, independent of the last
        // frame-page selection. Rebuild all cause choices before drilling down.
        if(frEvidence)frEvidence.checked=false;
        if(frCodrax)frCodrax.checked=false;
        const frameTab=document.querySelector('[data-page-target="frame"]');
        if(frameTab)frameTab.click();

        const rootSelect=document.getElementById("frFilterRootCause");
        if(rootSelect){
          const exists=[...rootSelect.options].some(o=>o.value===root);
          if(exists){
            setFrameSelection(rootSelect,[root]);
            rootSelect.dispatchEvent(new Event("change",{bubbles:true}));
          }else{
            const search=document.getElementById("frSearch");
            if(search){
              search.value=root;
              search.dispatchEvent(new Event("input",{bubbles:true}));
            }
          }
        }
      });
    });
  }


  function getFrameSearchText(item,firstCauseOnly=false){
    if(firstCauseOnly){
      const target=item?.target||{};
      const single=frameAttributionRows(target);
      const first=single?single[0]:target.frame_local_observation?.domain==='frame_local_absolute'
        ? target.frame_local_observation : target.analysis_results?.[0];
      return [first?.root_cause||getFrameFirstConclusion(item),first?.evidence].filter(Boolean).join(' ').toLowerCase();
    }
    const displayed=displayedFrameRows(item);
    const results=displayed||(item?.baseline_match?.matched
      ? legacyDifferenceRows(item)
      : (item?.target?.analysis_results||[]));

    const schedulerNames=[
      ...(item?.target?.scheduler_states||[]).map(x=>x?.name),
      ...(item?.baseline?.scheduler_states||[]).map(x=>x?.name)
    ];

    return [
      item?.frame_key,
      getFrameFirstConclusion(item),
      item?.interval_label,
      ...[item?.target,item?.baseline].filter(Boolean).flatMap(frame=>[
        frame.frame_display_name,frame.function_name,frame.vsync_id,
        frame.vsync_id!=null||frame.frame_display_name?frameIdentityLabel(frame):'',
        ...(frame.special_frame_tags||[]).flatMap(tag=>{
          const label=frameMechanismLabel(tag.id);
          return label ? [label,label.replace(/\s+/g,''),tag.evidence==='rs_shader_cache'?'Shader 加载或编译':''] : [];
        })
      ]),
      item?.app_name,
      item?.test_scene_name,
      item?.atom_scene_operation,
      item?.baseline_match?.reason,
      ...(item?.target?.problem_causes||[]).map(x=>x.label),
      ...results.flatMap(x=>[x?.root_cause,x?.evidence]),
      ...schedulerNames
    ].filter(Boolean).join(" ").toLowerCase();
  }


  let coreIssuePage = 1;

  function getCoreIssuePageSizes(total){
    if(total <= 0) return [];
    const pageCount = Math.ceil(total / 5);
    return Array.from({length: pageCount}, (_, idx) => {
      const start = idx * 5;
      return Math.min(5, total - start);
    });
  }

  function coreIssueCard(issue, globalIndex){
    const atoms = (issue.main_atom_operations || []).slice(0, 3);

    return `
      <article class="core-issue-item" data-root-cause="${esc(issue.root_cause || "")}">
        <div class="core-issue-index">${globalIndex + 1}</div>

        <div class="core-issue-content">
          <div class="core-issue-head">
            <div class="core-issue-title-block">
              <h3 title="${esc(issue.root_cause||'')}">${esc(causeTitle(issue.root_cause || "-"))}</h3>
              <div class="core-issue-actions">
                <button type="button" class="core-action-btn core-copy-btn" data-core-index="${globalIndex}">
                  复制问题
                </button>
                <button type="button" class="core-action-btn core-drill-btn" data-root-cause="${esc(issue.root_cause || "")}">
                  查看详细帧
                </button>
              </div>
            </div>

            <div class="core-impact-badge">
              影响 ${esc(issue.affected_frames ?? 0)} 帧（${esc(issue.total_frame_ratio ?? 0)}%）
              ${issue.aggregation_basis==='frame_primary_conclusion'?`<br>${issue.measured_impact_ms==null?'影响时长待量化':`影响时长 ${issue.impact_exact?'':'至少 '}${esc(displayNumber(issue.measured_impact_ms))} ms`}`:''}
            </div>
          </div>

          ${atoms.length ? `
            <div class="core-location-block">
              <div class="location-label-inline">主要集中</div>
              <div class="core-location-list">
                ${atoms.map(atom => `
                  <div class="core-location-item">
                    <div class="location-path">
                      <span>${esc(atom.app_name || "-")}</span>
                      <span class="path-arrow">›</span>
                      <span>${esc(atom.test_scene_name || "-")}</span>
                      <span class="path-arrow">›</span>
                      <span>${esc(atom.atom_scene_operation || "-")}</span>
                    </div>
                    <span class="core-atom-count">${esc(atom.affected_frames ?? 0)} 帧</span>
                  </div>
                `).join("")}
              </div>
            </div>
          ` : ""}
        </div>
      </article>
    `;
  }

  function renderCoreIssuePager(pageSizes){
    const pager = document.getElementById("coreIssuePager");
    if(!pager) return;

    if(pageSizes.length <= 1){
      pager.innerHTML = "";
      return;
    }

    pager.innerHTML = `
      <button type="button" class="pager-btn" data-core-page-action="prev" ${coreIssuePage <= 1 ? "disabled" : ""}>
        上一页
      </button>
      <span class="pager-status">${coreIssuePage} / ${pageSizes.length}</span>
      <button type="button" class="pager-btn" data-core-page-action="next" ${coreIssuePage >= pageSizes.length ? "disabled" : ""}>
        下一页
      </button>
    `;

    pager.querySelector('[data-core-page-action="prev"]')?.addEventListener("click", () => {
      if(coreIssuePage > 1){
        coreIssuePage--;
        renderCoreIssues();
      }
    });

    pager.querySelector('[data-core-page-action="next"]')?.addEventListener("click", () => {
      if(coreIssuePage < pageSizes.length){
        coreIssuePage++;
        renderCoreIssues();
      }
    });
  }

  function renderCoreIssues(){
    const list = document.getElementById("coreIssueList");
    if(!list) return;

    const issues = REPORT_DATA?.overview?.core_issues || [];
    const count = document.getElementById("coreIssueCount");
    if(count) count.textContent = String(issues.length);

    const pageSizes = getCoreIssuePageSizes(issues.length);

    if(!pageSizes.length){
      list.innerHTML = "";
      renderCoreIssuePager([]);
      return;
    }

    coreIssuePage = Math.min(Math.max(coreIssuePage, 1), pageSizes.length);

    const start = pageSizes
      .slice(0, coreIssuePage - 1)
      .reduce((sum, size) => sum + size, 0);

    const size = pageSizes[coreIssuePage - 1];
    const rows = issues.slice(start, start + size);

    list.innerHTML = rows
      .map((issue, idx) => coreIssueCard(issue, start + idx))
      .join("");

    renderCoreIssuePager(pageSizes);
    bindCoreIssueActions();
  }


  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded", initIssueList);
  }else{
    initIssueList();
  }


  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded", renderCoreIssues);
  }else{
    renderCoreIssues();
  }

})();
