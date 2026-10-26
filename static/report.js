(() => {
  // Keep evidence projection/data generation intact. Flip this single switch
  // when the frame-level key-evidence UI is ready to be re-enabled.
const SHOW_FRAME_KEY_EVIDENCE = true;
const SHOW_OPTIMIZATION_SOLUTIONS = false;
  let frameUiReady=false;
  const causeTitle=v=>globalThis.PerfSageFrameTraceEvidence.causeTitle(v);
  const displayNumber = v => v == null || v === '' ? '-' :
    Number.isFinite(Number(v)) ? String(Number(Number(v).toFixed(2))) : String(v);
  const esc = v => String(typeof v === 'number' ? displayNumber(v) : v ?? "")
    .replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;")
    .replaceAll('"',"&quot;").replaceAll("'","&#039;");
  const uniq = values => [...new Set(values.filter(v => v !== null && v !== undefined && String(v).trim() !== ""))]
    .sort((a,b)=>String(a).localeCompare(String(b),"zh-CN"));
  const setOptions = (el, values, current) => {
    if (!el) return;
    el.innerHTML = '<option value="">全部</option>' + values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    if (values.map(String).includes(String(current))) el.value = current;
  };

  // --- saved core evidence: read-only projection, bounded DOM, no recomputation ---
  // Every helper below returns raw text; escaping happens only at the HTML sink
  // (`esc` for text, `sceTable` for cells) so no saved value is double escaped.
  const SCE_PAGE_SIZES={history:8,responsibility:10,solutions:20};
  const scePageState={history:1,responsibility:1,solutions:1};
  const SCE_MISSING='未记录';
  const SCE_LABELS={not_recorded:'未记录',redacted:'已脱敏',unavailable:'不可用',
    recorded:'已记录',partially_recorded:'部分记录',partial:'部分记录',complete:'完整',collected:'已采集',
    pending:'待处理',failed:'失败',deferred:'已推迟',busy:'占用中',stale:'已过期',
    configured:'已配置',not_configured:'未配置',not_applicable:'不适用',
    unknown:'未知',comparable:'可比',incomparable:'不可比',
    conditions_required:'条件待补',ready_for_implementation:'已就绪',
    proposed:'已提出',candidate:'候选',supported:'已支持',unexplained:'未解释',
    observed:'已观测',observed_problem:'已观测问题',normal_control:'正常对照'};

  function sceBlock(id,markup){const el=document.getElementById(id);if(el)el.innerHTML=markup;return el;}
  function sceObject(value){return value&&typeof value==='object'&&!Array.isArray(value)?value:{};}
  function sceRows(value){return Array.isArray(value)?value:[];}
  function sceText(value){return value===null||value===undefined||value===''?SCE_MISSING:String(value);}
  function sceWord(value){if(value===null||value===undefined||value==='')return SCE_MISSING;return SCE_LABELS[value]||String(value);}
  function sceNum(value){return typeof value==='number'&&Number.isFinite(value)?String(value):SCE_MISSING;}
  function sceNumLower(value,complete){return typeof value==='number'&&Number.isFinite(value)?(complete?'':'≥')+String(value):SCE_MISSING;}
  function sceBool(value){return value===true?'是':value===false?'否':SCE_MISSING;}
  function sceTokens(values){const rows=sceRows(values).filter(v=>v!==null&&v!==undefined&&v!=='');return rows.length?rows.map(String).join('、'):SCE_MISSING;}
  function sceNote(value){return `<p class="muted">${esc(value)}</p>`;}
  function sceTable(headers,rows){
    if(!rows.length)return '';
    return `<div class="table-wrap"><table class="data-table"><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(cells=>`<tr>${cells.map(c=>`<td>${esc(c==null?SCE_MISSING:c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
  }
  function scePageRows(rows,section){
    const size=SCE_PAGE_SIZES[section],pages=Math.max(1,Math.ceil(rows.length/size));
    const page=Math.min(Math.max(1,scePageState[section]),pages);
    scePageState[section]=page;
    return {page,size,pages,visible:rows.slice((page-1)*size,page*size)};
  }
  function scePager(id,section,count,unit,render){
    const el=document.getElementById(id);
    if(!el)return;
    const pages=Math.max(1,Math.ceil(count/SCE_PAGE_SIZES[section]));
    if(pages<=1){el.innerHTML='';return;}
    const page=Math.min(scePageState[section],pages);
    el.innerHTML=`<button type="button" class="pager-btn" data-sce-page-prev="1" ${page<=1?'disabled':''}>上一页</button>`+
      `<span class="pager-status">${esc(page)} / ${esc(pages)} · 共 ${esc(count)} ${esc(unit)}</span>`+
      `<button type="button" class="pager-btn" data-sce-page-next="1" ${page>=pages?'disabled':''}>下一页</button>`;
    el.querySelector('[data-sce-page-prev]')?.addEventListener('click',()=>{scePageState[section]=page-1;render();});
    el.querySelector('[data-sce-page-next]')?.addEventListener('click',()=>{scePageState[section]=page+1;render();});
  }
  function sceCard(label,value,foot){
    return `<article class="metric-card"><div class="metric-label">${esc(label)}</div><div class="metric-value">${esc(value)}</div><div class="metric-footnote">${esc(foot)}</div></article>`;
  }
  function sceDrillDown(key){
    return key?`<p><button type="button" class="pager-btn" data-sce-frame="${esc(key)}">在帧分析中查看</button></p>`:'';
  }

  function sceHistoryView(){
    const h=sceObject(REPORT_DATA?.saved_core_evidence?.history);
    const cohorts=sceRows(h.cohorts);
    const render=()=>{
      const {page,pages,visible}=scePageRows(cohorts,'history');
      let markup=`<p>修订状态：${esc(sceWord(h.input_status||h.status))}${h.reason?` · ${esc(h.reason)}`:''}；快照：${esc(sceText(h.snapshot_identity))}；选中运行 ${esc(sceText(h.selected_run_count))} 个、修订 ${esc(sceText(h.selected_revision_count))} 个。</p>`;
      if(!cohorts.length){
        markup+=sceNote(h.status==='not_recorded'
          ? '未保存历史冻结修订（旧结果或未选择历史），记为未记录；不代表没有历史劣化。'
          : h.status==='unavailable'
            ? `历史冻结修订不可用：${sceText(h.reason)}。`
            : '已保存历史修订中没有可比群体。');
        sceBlock('sceHistory',markup);
        scePager('sceHistoryPager','history',0,'群体',render);
        return;
      }
      markup+=sceNote(`可比群体 ${sceText(h.comparable_cohorts)} 个，部分可比 ${sceText(h.partial_cohorts)} 个；已测样本 ${sceText(h.measured_samples)}，正常样本 ${sceText(h.normal_samples)}，未知样本 ${sceText(h.unknown_samples)}。`);
      markup+=visible.map((cohort,index)=>{
        const dims=sceObject(cohort.dimensions),scope=sceObject(dims.scope);
        const members=sceRows(cohort.members);
        const memberTable=members.length
          ? sceTable(['运行','结果修订','指标','数值'],members.map(m=>[sceText(m.run_id),sceText(m.result_revision),sceText(m.metric_id),sceNum(m.value)]))
          : sceNote('样本明细未保存；不代表没有样本。');
        return `<details class="analysis-result-evidence" ${index===0?'open':''}><summary>${esc(sceText(cohort.cohort_id))} · ${esc(sceWord(cohort.status))}</summary>`+
          sceTable(['维度','值'],[
            ['硬件',dims.hardware],['刷新策略',dims.refresh_policy],['刷新率',dims.refresh_hz],['侧',dims.side],
            ['产品',scope.product],['平台',scope.platform],['场景',scope.scenario],
            ['指标定义',dims.metric==null?SCE_MISSING:JSON.stringify(dims.metric)],['采样签名',dims.sampling],['范围覆盖',sceWord(dims.coverage)]])+
          `<p>样本 ${esc(sceNum(cohort.sample_count))}；已测 ${esc(sceNum(cohort.measured_samples))}；正常 ${esc(sceNum(cohort.normal_samples))}；未知 ${esc(sceNum(cohort.unknown_samples))}。</p>`+
          `<p class="muted">缺失维度：${esc(sceTokens(cohort.missing))}；分母依据：${esc(sceText(cohort.denominator_basis))}。</p>`+
          memberTable+`</details>`;
      }).join('');
      const populations=sceRows(h.populations),unavailable=sceRows(h.unavailable);
      if(populations.length||unavailable.length){
        markup+=`<details><summary>保存的帧范围与不可用摘要</summary>`+
          (populations.length?sceTable(['运行','结果修订','帧数与范围','覆盖'],populations.map(p=>[
            sceText(p.run_id),sceText(p.result_revision),
            JSON.stringify(sceObject(p.frame_population)),JSON.stringify(sceObject(p.coverage))])):'')+
          (unavailable.length?sceTable(['运行','原因'],unavailable.map(u=>[sceText(u.run_id),sceWord(u.reason)])):'')+`</details>`;
      }
      if(sceRows(h.limitations).length)markup+=sceNote(`限制：${sceTokens(h.limitations)}。`);
      markup+=sceNote(`本页${pages>1?` ${page} / ${pages} `:' '}只展示已冻结摘要；缺失维度按部分可比处理，不默认兼容，也不把未测样本当作正常。`);
      sceBlock('sceHistory',markup);
      scePager('sceHistoryPager','history',cohorts.length,'群体',render);
    };
    render();
  }

  function sceResponsibilityView(){
    const r=sceObject(REPORT_DATA?.saved_core_evidence?.responsibility);
    const scopes=sceRows(r.scopes);
    const render=()=>{
      const complete=r.complete===true;
      let markup=`<p>调查完整度状态：${esc(sceWord(r.status))}${r.reason?` · ${esc(r.reason)}`:''}；原生摘要：${esc(sceWord(r.native_status))}；完整：${esc(sceBool(r.complete))}；容量受限：${esc(sceBool(r.capacity_limited))}；未记录单元 ${esc(sceNum(r.unrecorded_units))}；计数未知单元 ${esc(sceNum(r.unknown_count_units))}。</p>`;
      const counts=sceObject(r.counts);
      const countKeys=['eligible','examined','not_examined','supported','partial','unexplained'];
      if(Object.keys(counts).length){
        markup+=sceTable(['准入','已调查','未调查','已支持','部分','未解释'],
          [countKeys.map(key=>sceNumLower(counts[key],complete))]);
        markup+=sceNote(`计数口径：${sceText(r.count_unit)}；未知计数显示为未记录，不按 0 处理。`);
      }else{
        markup+=sceNote('调查计数未保存，记为未记录；不代表已全部调查或没有缺口。');
      }
      const gaps=sceObject(r.gap_counts);
      const gapRows=Object.keys(gaps).map(key=>[key,sceNumLower(gaps[key],r.gap_counts_status==='recorded')]);
      markup+=`<p>缺口类别：${esc(sceWord(r.gap_counts_status))}；原生省略范围：${esc(sceNum(r.native_scopes_omitted))}；本页省略范围：${esc(sceNum(r.scopes_omitted))}；范围明细位置：${esc(sceText(r.scope_records_location))}。</p>`+
        sceTable(['缺口类别','次数'],gapRows.length?gapRows:[['未记录','未记录']]);
      const normal=sceObject(r.normal_population);
      if(Object.keys(normal).length)markup+=sceNote(`正常基线观测范围：${JSON.stringify(normal)}`);
      const units=sceRows(r.units);
      if(units.length){
        markup+=`<details><summary>逐单元摘要（${esc(units.length)} 个${r.units_omitted?`，另省略 ${esc(r.units_omitted)} 个`:''}）</summary>`+
          sceTable(['单元','状态','完整','准入','已调查','已支持','部分','未解释','摘要引用'],
            units.map(unit=>{const c=sceObject(unit.counts),ref=sceObject(unit.summary_ref);
              return [sceText(unit.unit_identity),sceWord(unit.status),sceBool(unit.complete),
                sceNum(c.eligible),sceNum(c.examined),sceNum(c.supported),sceNum(c.partial),sceNum(c.unexplained),
                `${sceText(ref.container)} · ${sceTokens(ref.fields)}`];}))+`</details>`;
      }else{
        markup+=sceNote('未保存逐单元摘要，记为未记录；不代表没有单元。');
      }
      if(scopes.length){
        const {visible}=scePageRows(scopes,'responsibility');
        markup+=visible.map(scope=>`<details class="analysis-result-evidence"><summary>${esc(sceWord(scope.side))} · ${esc(sceText(scope.observation_id))} · ${esc(sceWord(scope.status))}</summary>`+
          `<p>评估：${esc(sceWord(scope.assessment))}；已调查：${esc(sceBool(scope.examined))}；线程：${esc(sceNum(scope.thread_id))}；停止原因：${esc(sceWord(scope.stop_reason))}。</p>`+
          `<p>缺事实：${esc(sceTokens(sceObject(scope.gaps).missing_facts))}</p>`+
          `<p>缺关系：${esc(sceTokens(sceObject(scope.gaps).missing_relations))}</p>`+
          `<p>缺规则：${esc(sceTokens(sceObject(scope.gaps).unsupported_rules))}</p>`+
          `<p>预算限制：${esc(sceTokens(sceObject(scope.gaps).budget_limited))}；冲突证据：${esc(sceTokens(sceObject(scope.gaps).conflicting_evidence))}</p>`+
          `<p class="muted">责任证据引用：${esc(sceTokens(scope.responsibility_paths))}；事实引用：${esc(sceTokens(scope.fact_refs))}。</p>`+
          sceDrillDown(scope.observation_id)+`</details>`).join('');
        markup+=sceNote('范围缺口只表示调查完整度，不改变原首根因或原 supported 语义。');
        sceBlock('sceResponsibility',markup);
        scePager('sceResponsibilityPager','responsibility',scopes.length,'范围',render);
      }else{
        markup+=sceNote(r.scope_records_location
          ? `逐范围缺口保存在 ${sceText(r.scope_records_location)}，本页不加载单元收据，因此范围缺口明细记为未记录。`
          : '未保存逐范围缺口明细，记为未记录；不代表没有缺口。');
        sceBlock('sceResponsibility',markup);
        scePager('sceResponsibilityPager','responsibility',0,'范围',render);
      }
    };
    render();
  }

  function sceSolutionsView(){
    if(!SHOW_OPTIMIZATION_SOLUTIONS)return;
    const s=sceObject(REPORT_DATA?.saved_core_evidence?.solutions);
    const rows=sceRows(s.rows);
    const labels={candidate:'候选（条件待补）',ready:'已就绪（门禁满足）',implemented:'已实施',benefit_verified:'收益已验证',unrecorded:'状态未记录'};
    const render=()=>{
      const counts=sceObject(s.counts);
      sceBlock('sceSolutionSummary',
        sceCard('候选',sceNumLower(counts.candidate,s.complete===true),'条件未全部满足，不可直接实施')+
        sceCard('已就绪',sceNumLower(counts.ready,s.complete===true),'门禁满足；收益仍未验证')+
        sceCard('已实施',sceNum(counts.implemented),'无已保存实施收据即未知')+
        sceCard('收益已验证',sceNum(counts.benefit_verified),'无独立业务验证即未知'));
      let markup=`<p>方案状态：${esc(sceWord(s.status))}${s.reason?` · ${esc(s.reason)}`:''}；扫描帧 ${esc(sceText(s.frames_scanned))}；未扫描 ${esc(sceText(s.frames_unscanned))}；含方案帧 ${esc(sceText(s.recorded_frames))}；未记录方案帧 ${esc(sceText(s.unrecorded_frames))}；知识修订：${esc(sceText(s.knowledge_revision))}。</p>`;
      if(!rows.length){
        markup+=sceNote(s.status==='not_recorded'
          ? '未保存方案建议（旧结果），记为未记录；不代表没有可优化点。'
          : '已保存方案建议中没有候选或就绪方案；实施与收益仍为未记录。');
        sceBlock('sceSolutions',markup);
        scePager('sceSolutionPager','solutions',0,'方案',render);
        return;
      }
      if(s.complete!==true)markup+=sceNote('部分帧未扫描或明细被裁剪，候选/就绪计数仅为下界。');
      markup+=sceNote('研究候选或就绪状态不等于已实施，也不等于收益已验证；实施与收益只认独立保存的收据与业务验证引用。');
      const {visible}=scePageRows(rows,'solutions');
      markup+=visible.map(row=>
        `<details class="analysis-result-evidence"><summary>${esc(sceWord(labels[row.state]||row.state))} · ${esc(sceText(row.title))}</summary>`+
          `<p>方案：${esc(sceText(row.proposal_id))}；配方：${esc(sceText(row.recipe_id))}；根因：${esc(sceText(row.root_cause_id))}；研究等级：${esc(sceNum(row.research_level))} / 目标 ${esc(sceNum(row.target_research_level))}。</p>`+
          `<p>原生状态：${esc(sceWord(row.status))}；就绪：${esc(sceWord(row.readiness))}；展示：${esc(sceText(row.presentation_status))}。</p>`+
          `<p>未解决前提：${esc(sceTokens(row.unresolved_gaps))}；诊断引用：${esc(sceTokens(row.diagnosis_refs))}。</p>`+
          `<p>实施：${esc(sceWord(row.implemented))}；收益验证：${esc(sceWord(row.benefit_verified))}；源码内容核验：${esc(sceBool(row.source_content_verified))}；改动批准：${esc(sceBool(row.code_change_approved))}。</p>`+
          (row.presentation_note?sceNote(row.presentation_note):'')+
          sceDrillDown(row.frame_key)+`</details>`).join('');
      if(s.rows_omitted)markup+=sceNote(`另有 ${s.rows_omitted} 条方案明细未在页面展示；不改变上方已保存状态。`);
      sceBlock('sceSolutions',markup);
      scePager('sceSolutionPager','solutions',rows.length,'方案',render);
    };
    render();
  }

  function renderSavedCoreEvidence(){
    if(!document.getElementById('page-root-cause'))return;
    sceHistoryView();
    sceResponsibilityView();
    sceSolutionsView();
  }

  function focusReportFrame(key){
    if(!key||!frs)return;
    // An evidence reference identifies one sample, independent of prior filters.
    [fra,frc,fro,frr,frm,frb].filter(Boolean).forEach(input=>{input.value='';});
    if(frr)delete frr.overviewFirstConclusionRoot;
    if(frEvidence)frEvidence.checked=false;
    cascadeFrame();
    frs.value=key;
    showPage('frame');
  }

  (function bindSavedCoreEvidence(){
    ['page-root-cause','page-application','page-test-case','page-operation'].forEach(id=>{
    const page=document.getElementById(id);
    if(!page)return;
    page.addEventListener('click',event=>{
      const button=event.target?.closest?.('[data-sce-frame]');
      if(!button)return;
      focusReportFrame(button.dataset.sceFrame);
    });
    });
  })();
  // --- end saved core evidence ---

  // Page navigation
  const tabs = document.querySelectorAll("[data-page-target]");
  const pages = document.querySelectorAll(".report-page");
  function showPage(name) {
    pages.forEach(p => p.classList.toggle("active", p.id === `page-${name}`));
    tabs.forEach(t => t.classList.toggle("active", t.dataset.pageTarget === name));
    if (history.replaceState) history.replaceState(null, "", `#${name}`);
    if(name==='frame'&&frameUiReady)renderFrames();
    if(name==='root-cause')renderSavedCoreEvidence();
  }
  tabs.forEach(t => t.addEventListener("click", () => showPage(t.dataset.pageTarget)));
  const initial = location.hash.replace("#","") || (REPORT_DATA.frame?.evidence_preview_only?'frame':'overview');
  if (["overview","root-cause","application","test-case","operation","frame"].includes(initial)) showPage(initial);
  if(initial==='saved-evidence')showPage('root-cause');

  // Overview
  const ov = REPORT_DATA.overview || {};
  renderSingleRootCauseChart();
  renderApplicationDonutChart();

  // Frame page
  const frame=(REPORT_DATA.frame||{}),items=[...(frame.items||[]),...(REPORT_DATA.oh_rs_analysis?.cards||[])];
  const fra=document.getElementById("frFilterApplication"),frc=document.getElementById("frFilterTestCase"),
        fro=document.getElementById("frFilterAtomicOperation"),frr=document.getElementById("frFilterRootCause"),
        frm=document.getElementById("frFilterMatchStatus"),frb=document.getElementById("frFilterBaselineStatus"),frs=document.getElementById("frSearch"),
        frsort=document.getElementById("frameSort"),frlist=document.getElementById("frameList"),
        frcount=document.getElementById("frameResultCount");
  const frEvidence=document.getElementById('frTraceEvidenceOnly');
  let framePage=1;
  const FRAME_PAGE_SIZE=20;
  if(frEvidence)frEvidence.checked=Boolean(frame.evidence_preview_only);
  const evidenceCount=document.getElementById('frTraceEvidenceCount');
  if(evidenceCount)evidenceCount.textContent=items.filter(i=>i.trace_evidence).length;

  function cascadeFrame(){
    if(!fra) return;
    const a=fra.value,c=frc.value,o=fro.value,r=frr.value;
    setOptions(fra,uniq(items.map(x=>x.app_name)),a);
    let rows=items.filter(x=>!fra.value||x.app_name===fra.value);
    setOptions(frc,uniq(rows.map(x=>x.test_scene_name)),c);
    rows=rows.filter(x=>!frc.value||x.test_scene_name===frc.value);
    setOptions(fro,uniq(rows.map(x=>x.atom_scene_operation)),o);
    rows=rows.filter(x=>!fro.value||x.atom_scene_operation===fro.value);
    setOptions(frr,uniq(rows.flatMap(x=>reportFrameRoots(x.frame_key)!==null?getFrameRootCauses(x):[x.target?.root_cause,x.target?.displayed_primary_problem?.label,...getFrameRootCauses(x)])),r);
  }
  function durationDiff(i){
    if(!i.baseline_match?.matched||!i.baseline) return -Infinity;
    const t=Number(i.target?.frame_duration_ms),b=Number(i.baseline?.frame_duration_ms);
    return Number.isFinite(t)&&Number.isFinite(b)?t-b:-Infinity;
  }
  function frameCauseUnresolved(item){
    const placeholders=new Set(['原因未明确','原因未明','根因未明确','原因待确认','长帧原因待确认','帧间隔原因待确认','Fence关联帧原因待确认']);
    const roots=reportFrameRoots(item.frame_key);
    if(roots!==null)return roots.length===0;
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
    const columns=(participants || [
      {role:'main',available:data?.scheduler_accounting!=='joint_thread_time',metrics:data?.scheduler_accounting==='joint_thread_time'?[]:data?.metrics || []},
      {role:'render',available:false,metrics:[]}]).filter(thread=>!harmony||thread.role!=='render');
    return `<div class="thread-scheduler-grid">${columns.map(thread=>{
      const rows=thread.metrics || [];
      const label=thread.role==='rs_render'?'RS 渲染线程':thread.role==='rs_main'?'RS 主线程':thread.role==='render'?'渲染线程':thread.role==='composition'?'CompThread':'主线程';
      return `<div class="side-metrics"><div class="side-metrics-heading">${label}${thread.thread_id!=null?` · TID ${esc(thread.thread_id)}`:''}</div>
        ${!thread.available || !rows.length?'<div class="side-metric-row">暂无调度数据</div>':rows.map(m=>`<div class="side-metric-row ${m.degraded?'side-metric-degraded':''}">
          <span>${esc(m.name)}</span><div class="side-metric-value-wrap"><strong>${esc(m.value)}${esc(m.unit||'')}</strong>
          ${m.degraded?'<span class="degrade-badge">劣化</span>':''}</div></div>`).join('')}
        </div>`;
    }).join('')}</div>`;
  }

function versionPanel(kind,data,title,showAnalysisFields){
    const baselineStatus = kind === "baseline" ? (data?.frame_status || "") : "";
    let statusBadge = "";
    if (kind === "baseline" && baselineStatus) {
      statusBadge = baselineStatus === "jank"
        ? '<span class="baseline-state baseline-state-jank">基线丢帧</span>'
        : '<span class="baseline-state baseline-state-normal">基线未丢帧</span>';
    }

    return `<article class="version-panel ${kind}">
      <div class="version-panel-header">
        <div class="version-title-wrap"><strong>${esc(title)}</strong>${statusBadge}</div>
        <div class="version-panel-trace-action">
          ${traceOpenButton(data)}
        </div>
      </div>
      <div class="version-panel-content">
        <div class="kv-grid">
          ${kv("帧 ID",frameIdentityLabel(data))}
          ${kv(data?.duration_label||"帧时长",data?.frame_duration_ms!=null?displayNumber(data.frame_duration_ms)+" ms":"")}
          ${Number.isFinite(data?.pipeline_selection?.duration_ns)?kv("同帧有效时长",displayNumber(data.pipeline_selection.duration_ns/1e6)+" ms"):''}
        </div>

        ${schedulerMetrics(data)}

        ${showAnalysisFields && data?.evidence?`<div class="evidence-box">
          <details open><summary>证据</summary>
          <div class="evidence-content">${esc(data.evidence)}</div></details>
        </div>`:""}
      </div>
      </article>`;
  }
  function unmatchedPanel(match){
    return `<article class="version-panel baseline">
      <div class="version-panel-header">
        <strong>基线版本</strong>
        <span>未匹配</span>
      </div>
      <div class="unmatched-box">
        <div class="unmatched-icon">!</div>
        <div class="unmatched-title">未找到可靠匹配帧</div>
        <div class="unmatched-reason">${esc(match?.reason||"没有满足匹配条件的基线帧")}</div>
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

  function savedIoObjects(cause){
    const output=[],seen=new Set(),visited=new Set();
    function collect(row,depth=0){
      if(!row||typeof row!=='object'||depth>16||visited.has(row))return;
      visited.add(row);
      const detail=row.io_detail||{};
      for(const item of [detail,...(detail.other_files||[]),...(row.io_objects||[])]){
        if(!item||typeof item!=='object')continue;
        const file=item.file||item.file_path||item.path||
          (item.dev!=null&&(item.ino_text??item.ino)!=null?`dev ${item.dev} ino ${item.ino_text??item.ino}`:'');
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

  function compactCauseEvidence(fact, matched, cause){
    if(!SHOW_FRAME_KEY_EVIDENCE)return "";
    const locks=groupLockEvents(Array.isArray(cause?.lock_events)?cause.lock_events:[]);
    const files=savedIoObjects(cause);
    if(!fact&&!locks.length&&!files.length)return "";
    fact=fact||{};
    if(files.length)fact={...fact,io_file:[]};
    const ioEvidence=files.length?`<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">IO等待文件</div><div class="table-wrap"><table class="horizontal-evidence-table"><thead><tr><th>文件路径／dev ino</th><th>请求次数</th><th>折算影响时长</th></tr></thead><tbody>${files.map(row=>`<tr><td>${esc(row.file)}</td><td>${esc(row.count??'未提供')}</td><td>${row.impact_duration_ns!=null?`${esc(displayNumber(row.impact_duration_ns/1e6))} ms`:'未提供'}</td></tr>`).join('')}</tbody></table></div><p class="muted">IO影响为折算时长。</p></div>`:'';
    const lockEvidence=locks.length?`<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">锁竞争</div><div class="table-wrap"><table class="horizontal-evidence-table"><thead><tr><th>锁类型</th><th>锁名称／等待位置</th><th>持锁线程</th><th>次数</th><th>累计等待时长</th></tr></thead><tbody>${locks.map(event=>`<tr><td>${event.lock_kind==='art_runtime_lock'?'ART 内部锁':'Java Monitor'}</td><td>${esc(event.lock_name)}${event.wait_location?`<br>${esc(event.wait_location)}`:''}${event.blocking_from?`<br>等待调用：${esc(event.blocking_from)}`:''}${event.lock_kind==='java_monitor'?'<br>锁对象标识未提供，不能确认是否为同一对象':''}</td><td>${event.owner_tid!=null?`${esc(event.owner_thread_name||'线程')}（TID ${esc(event.owner_tid)}）`:event.owner_runtime_name?`${esc(event.owner_runtime_name)}（ART 线程 ID ${esc(event.owner_runtime_id)}，Linux TID 未确认）`:'未提供'}</td><td>${event.count}</td><td>${event.wall_duration_ms!=null?`${esc(displayNumber(event.wall_duration_ms))} ms（墙钟并集）`:'未提供'}${event.count>1?`<details><summary>查看 ${event.count} 个片段</summary>${event.segments.map(segment=>`<div>${segment.start_ns!=null&&segment.end_ns!=null?`${esc(displayNumber(segment.start_ns/1e6))} ～ ${esc(displayNumber(segment.end_ns/1e6))} ms；${esc(displayNumber((segment.end_ns-segment.start_ns)/1e6))} ms（墙钟）`:'时间未提供'}</div>`).join('')}</details>`:''}</td></tr>`).join('')}</tbody></table></div></div>`:'';
    const num=v=>v==null?'未提供':displayNumber(v)+' ms';
    const labels={cnt:'调用次数',running_time:'Running',total_time:'总时长',cost:'阻塞时长',runnable_time:'Runnable',sleep_time:'Sleep',d_time:'D',io_time:'IO',caller:'caller',count:'次数',cpu_load:'等效大核运行时长'};
    const otherFunctions=matched?'':(Array.isArray(fact.other_functions)&&fact.other_functions.length?`<div class="table-wrap"><table><thead><tr><th>函数</th><th>Running</th><th>调用次数</th></tr></thead><tbody>${fact.other_functions.slice(0,5).map(v=>`<tr><td>${esc(v.function_name)}</td><td>${esc(num(v.running_time))}</td><td>${esc(v.cnt??"未提供")}</td></tr>`).join('')}</tbody></table></div>`:'');
    const compactValue=v=>v==null?'—':typeof v==='number'?displayNumber(v):String(v);
    const metricCell=r=>{
      if(!r)return '— / — / —';
      const delta=r.delta==null?'—':`${Number(r.delta)>0?'+':''}${compactValue(r.delta)}`;
      return `${esc(compactValue(r.target))} / ${esc(compactValue(r.baseline))} / ${esc(delta)}`;
    };
    const comparison=(fact.comparison_tables||[]).map(t=>{
      const rows=Array.isArray(t.rows)?t.rows:[];
      const metrics=[...new Set(rows.map(r=>r.metric).filter(Boolean))];
      const names=[...new Set(rows.map(r=>r.name).filter(Boolean))];
      const lookup=new Map(rows.map(r=>[`${r.name}\u0000${r.metric}`,r]));
      const unitFor=metric=>rows.find(r=>r.metric===metric)?.unit||'';
      return `<div class="root-cause-evidence-table"><div class="root-cause-evidence-title">${esc(t.title)}对比</div><div class="table-wrap"><table class="horizontal-evidence-table"><thead><tr><th>对象</th>${metrics.map(metric=>`<th>${esc(labels[metric]||metric)}${unitFor(metric)?`（${esc(unitFor(metric))}）`:''}<small>目标 / 基线 / 差值</small></th>`).join('')}</tr></thead><tbody>${names.map(name=>`<tr><td>${esc(name)}</td>${metrics.map(metric=>`<td>${metricCell(lookup.get(`${name}\u0000${metric}`))}</td>`).join('')}</tr>`).join('')}</tbody></table></div></div>`;
    }).join('');
const targetOnly=matched?"":`${Array.isArray(fact.functions)&&fact.functions.length?`<div class="table-wrap"><table><thead><tr><th>函数／阶段</th><th>调用次数</th><th>Running</th><th>总时长</th></tr></thead><tbody>${fact.functions.slice(0,5).map(v=>`<tr><td>${esc(v.function_name)}</td><td>${esc(v.cnt??"未提供")}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.total_time))}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(fact.blockers)&&fact.blockers.length?`<div class="table-wrap"><table><thead><tr><th>阻塞线程</th><th>阻塞</th><th>Running</th><th>Runnable</th><th>D</th><th>IO</th><th>caller</th></tr></thead><tbody>${fact.blockers.map(v=>`<tr><td>${esc(v.thread_name)}</td><td>${esc(num(v.cost))}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.runnable_time))}</td><td>${esc(num(v.d_time??v.interrupt_sleep_time))}</td><td>${esc(num(v.io_time??v.io_cost))}</td><td>${esc(v.caller||'未提供')}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(fact.io_file)&&fact.io_file.length?`<div class="table-wrap"><table><thead><tr><th>其他IO文件</th><th>次数</th><th>影响时长</th></tr></thead><tbody>${fact.io_file.map(v=>`<tr><td>${esc(v.path)}</td><td>${esc(v.count??"未提供")}</td><td>${esc(num(v.impact_duration_ms))}</td></tr>`).join("")}</tbody></table></div>`:""}${Array.isArray(fact.high_load_threads)&&fact.high_load_threads.length?`<div class="table-wrap"><table><thead><tr><th>高负载线程</th>${fact.high_load_threads.some(v=>v.running_time!=null)?'<th>CPU占用时长</th>':''}<th>等效大核运行时长</th></tr></thead><tbody>${fact.high_load_threads.slice(0,5).map(v=>`<tr><td>${esc(v.thread_name)}</td>${fact.high_load_threads.some(v=>v.running_time!=null)?`<td>${esc(num(v.running_time))}</td>`:''}<td>${esc(equivalentRunningText(v))}</td></tr>`).join("")}</tbody></table></div>`:""}`;
    if(!lockEvidence&&!ioEvidence&&!comparison&&!otherFunctions&&!targetOnly)return "";
    return `<div class="root-cause-evidence"><div class="root-cause-evidence-label">关键证据</div>${lockEvidence}${ioEvidence}${comparison}${otherFunctions}${targetOnly}</div>`;
  }

  function mergedConclusionDetails(cause){
    const records=Array.isArray(cause?.merged_explanations)?cause.merged_explanations:[];
    if(!records.length)return "";
    const roles={frame_thread:'帧内线程',blocking_dependency:'上游阻塞线程',unresolved:'关联待确认'};
    return `<details class="analysis-result-evidence"><summary>其他来源的证据</summary>${records.map(row=>{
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
    }).join('')}${rows.length>2?'<p class="muted">其余具体方案保留在已保存结果中，此处仅列前两项。</p>':''}</section>`;
  }

  function sourceCodeGuidance(cause){
    const guides=[cause,...(Array.isArray(cause?.merged_explanations)?cause.merged_explanations:[])]
      .map(row=>row?.code_guidance).filter(Boolean);
    const seen=new Set();
    return guides.filter(guide=>{const key=JSON.stringify(guide);if(seen.has(key))return false;seen.add(key);return true;}).map(guide=>{
      const locations=(guide.implementation_locations||[]).filter(row=>
        /^https:\/\/(?:github\.com|android\.googlesource\.com)\//.test(row.url||''));
      if(!locations.length)return '';
      return `<details class="analysis-result-evidence"><summary>源码依据</summary><p class="muted">固定上游源码参考，尚未核验为设备源码位置；机制所在位置不等于缺陷位置。</p>${locations.map(row=>`<p><a href="${esc(row.url)}" target="_blank" rel="noopener noreferrer">${esc(row.symbol||row.path)}${row.line?` · L${esc(row.line)}`:''}</a><br><small>${esc(row.path)} · ${esc((row.commit||'').slice(0,12))}</small></p>`).join('')}${SHOW_OPTIMIZATION_SOLUTIONS&&guide.direction?`<p>${esc(guide.direction)}</p>`:''}${SHOW_OPTIMIZATION_SOLUTIONS&&guide.verification?`<p><strong>验证：</strong>${esc(guide.verification)}</p>`:''}</details>`;
    }).join('');
  }

  function analysisResultList(results, title, evidenceFacts, matched){
    const seen=new Set();
    // Compare conclusion text only; retain the first row and its original evidence rank.
    const rows=Array.isArray(results)?results.filter(r=>{
      const key=r.root_category_id||r.root_cause;
      if(seen.has(key))return false;
      seen.add(key);
      return true;
    }):[];
    if(!rows.length)return "";
    const facts=Array.isArray(evidenceFacts)?evidenceFacts:[];
    return `<div class="analysis-result-group">
      <div class="analysis-result-group-title">${esc(title)}</div>
      <div class="analysis-result-list">
        ${rows.map((r,idx)=>{const fact=facts.find(f=>f.root_cause_id&&f.root_cause_id===r.root_cause_id)||facts.find(f=>Number(f.rank)===Number(r.rank??results.indexOf(r)+1));return `<article class="analysis-result-item">
          <div class="analysis-result-index">${idx+1}</div>
          <div class="analysis-result-body">
            <div class="analysis-result-root" title="${esc(r.root_cause||'')}">${esc(causeTitle(r.root_cause||"待确认"))}</div>
              ${r.evidence?`<div class="analysis-result-evidence">${esc(r.evidence)}</div>`:""}
              ${r.evidence_details?`<details class="analysis-result-evidence"><summary>完整调查记录</summary><p>${esc(r.evidence_details)}</p></details>`:""}
            ${mergedConclusionDetails(r)}
            ${sourceCodeGuidance(r)}
            ${Array.isArray(r.priority_competitors)&&r.priority_competitors.length?`<div class="table-wrap"><table><thead><tr><th>Runnable 期间占用 CPU 的线程</th><th>线程 ID</th><th>占用时长</th></tr></thead><tbody>${r.priority_competitors.slice(0,5).map(row=>`<tr><td>${esc(row.thread_name||'未知线程')}</td><td>${esc(row.thread_id??'-')}</td><td>${esc(displayNumber(Number(row.running_ns||0)/1e6))} ms</td></tr>`).join('')}</tbody></table></div>`:""}
            ${compactCauseEvidence(fact,matched,r)}
          </div>
        </article>`}).join("")}
      </div>
    </div>`;
  }

  function researchInspirationMarkup(items,compact=false){
    const rows=(items||[]).slice(0,1);
    if(!rows.length)return "";
    return rows.map(item=>{
      const label=item.status==="technology_reserve"?"前沿技术启发 · 技术储备":"前沿技术启发";
      return `<aside class="research-inspiration${compact?" research-inspiration-compact":""}"><div class="research-inspiration-head"><span>${label}</span><a href="${esc(item.url||"")}" target="_blank" rel="noreferrer">${esc(item.venue||"论文")} · ${esc(item.title||"")}</a></div><strong>${esc(item.technique||"")}</strong><p>${esc(item.application_to_current_problem||"")}</p>${compact?"":`<details><summary>查看摘要原文依据与适用边界</summary><blockquote>${esc(item.abstract_excerpt||"")}</blockquote><div>${esc(item.match_basis||"")}</div><div>${esc(item.boundary||"")}</div></details>`}</aside>`;
    }).join("");
  }

  function solutionCardMarkup(s,index){
    if(!SHOW_OPTIMIZATION_SOLUTIONS)return '';
    const gain=s.optimizable_ms||{};
    const solved=s.fully_solved_frames||{};
    const affected=typeof s.affected_frames==='number'&&Number.isFinite(s.affected_frames)?`${s.affected_frames} 帧`:'未记录';
    const solvedText=typeof solved.low==='number'&&Number.isFinite(solved.low)&&typeof solved.high==='number'&&Number.isFinite(solved.high)
      ?`${solved.low}～${solved.high} 帧`:'未记录';
    const citations=stepCitations(s);
    const matchScore=matchScoreMarkup(s,true);
    const insufficient=s.recommendation_mode==="insufficient";
    const actions=(insufficient?[]:(s.actions||[])).slice(0,3).map((a,actionIndex)=>
      `<li><strong class="solution-step-label">第${esc(actionIndex+1)}步：</strong>${esc(a.change||"")}${citations(a)}</li>`
    ).join("");
    const causes=(s.root_causes||[]).map(x=>`<span class="solution-badge">${esc(x)}</span>`).join("");
    const codeChanges=codeChangesMarkup(s.code_changes);
    return `<article class="solution-card">
      <div class="solution-card-head"><div><h3>#${index+1} ${esc(recommendationPrefix(s.recommendation_mode))}${esc(s.title||"优化建议")}${matchScore}</h3></div></div>
      <div class="solution-badges">${causes}</div>
      <div class="solution-metrics">
        <div class="solution-metric">影响范围<strong>${esc(affected)}</strong></div>
        <div class="solution-metric">预计可优化<strong>${esc(gainRangeText(gain))}</strong></div>
        <div class="solution-metric">预计完全解决<strong>${esc(solvedText)}</strong></div>
      </div>
      ${insufficient?'<p class="solution-insufficient">当前证据不足以形成具体、可执行的优化建议。</p>':`<ol class="solution-actions">${actions}</ol>`}
      ${researchInspirationMarkup(s.research_inspirations)}
      ${codeChanges}
    </article>`;
  }

  function recommendationPrefix(mode){
    return mode==="modify"?"可修改：":mode==="verify"?"需核查：":"证据不足：";
  }

  function codeChangesMarkup(changes, compact=false){
    const rows=(changes||[]).slice(0,compact?1:3);
    if(!rows.length)return "";
    return `<div class="code-change-list${compact?" code-change-list-compact":""}">
      ${rows.map(change=>{
        const location=change.location||{};
        const isAosp=change.location_basis==="AOSP_UPSTREAM_REFERENCE";
        const sourceLabel=isAosp?"AOSP参考修改点":"内部源码修改点";
        const path=location.relative_path||"源码位置待确认";
        const line=location.line?`:L${location.line}`:"";
        const symbol=change.target_symbol||location.retrieval_anchor||"目标符号";
        return `<div class="code-change-item">
          <div class="code-change-head"><span class="code-source-badge ${isAosp?"is-aosp":"is-internal"}">${sourceLabel}</span><code>${esc(path+line)}</code></div>
          <div class="code-change-summary"><strong>修改 ${esc(symbol)}：</strong>${esc(change.change_summary||"")}</div>
          ${change.implementation_sketch?`<div class="code-change-sketch"><strong>实现方式：</strong>${esc(change.implementation_sketch)}</div>`:""}
        </div>`;
      }).join("")}
    </div>`;
  }

  function matchScoreMarkup(){ return ""; }

  function stepCitations(solution){
    let next=1;
    return action=>{
      // Only explicit step/source bindings qualify; category membership is
      // not evidence that a document supports this action.
      const urls=new Set(action.reference_urls||[]);
      const refs=(solution.reference_materials||[]).filter(r=>urls.has(r.url));
      const unique=[...new Map(refs.map(r=>[r.url,r])).values()].slice(0,3);
      const html=referenceCitationMarkup(unique,solution.code_ownership,next);
      next+=unique.length;
      return html;
    };
  }

  function referenceCitationMarkup(materials,ownership,start=1){
    const items=(materials||[]).slice(0,3);
    if(!items.length)return "";
    const citations=items.map((item,index)=>{
      const href=String(item.url||"");
      const title=esc(item.title||"参考资料");
      const sourceRole=item.kind==="aosp_source"
        ? (ownership?.aosp_code_change_allowed
          ? "Android 16 系统责任源码依据"
          : "Android 16 机制参考（非当前修改点）")
        : item.note;
      const tip=esc([title, sourceRole, ...(item.symbols||[]), ...(item.lines||[]).map(line=>"L"+line)].filter(Boolean).join(" · "));
      const label=`［${start+index}］`;
      return href.startsWith("https://")
        ? `<a class="solution-citation" href="${esc(href)}" target="_blank" rel="noreferrer" title="${tip}" aria-label="参考依据 ${title}">${label}</a>`
        : `<span class="solution-citation solution-citation-static" title="${tip}" aria-label="参考依据 ${title}">${label}</span>`;
    }).join("");
    return `<span class="solution-citations" aria-label="参考依据">${citations}</span>`;
  }

  function gainRangeText(gain,frameDuration){
    let low=Number(gain?.low),high=Number(gain?.high);
    if(!Number.isFinite(low)||!Number.isFinite(high))return "暂无法估算";
    [low,high]=[Math.max(0,low),Math.max(0,high)].sort((a,b)=>a-b);
    const cap=Number(frameDuration);
    if(Number.isFinite(cap)&&cap>=0){low=Math.min(low,cap);high=Math.min(high,cap)}
    if(high<=0)return "暂无法估算";
    if(high<0.005)return "小于 0.01 ms";
    return `${displayNumber(low)}～${displayNumber(Math.max(low,high))} ms`;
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
    if(data?.frame_display_name)return String(data.frame_display_name);
    if(/^\s*(?:H:)?(?:OnVsyncEvent|ReceiveVsync)\b/i.test(data?.function_name||"")) {
      const ids=String(data?.vsync_id??"").split('、').filter(Boolean);
      return ids.length?ids.map(id=>/^\d+$/.test(id)?`ReceiveVsync ${id}`:`ReceiveVsync（帧号未关联，${id}）`).join('、'):'ReceiveVsync（帧号未关联）';
    }
    return String(data?.frame_display_name || data?.function_name || data?.vsync_id || "未提供");
  }
  function frameDisplayName(item,index){
    return frameIdentityLabel(item?.target || item);
  }


  function traceOpenButton(frameData){
    const traceUrl = frameData?.trace_url || "";
    if(!traceUrl) return '<button type="button" class="trace-open-btn" disabled title="未提供该帧原始 Trace 链接">打开 Trace（未提供）</button>';

    return `
      <button
        type="button"
        class="trace-open-btn"
        data-trace-url="${esc(traceUrl)}"
        title="打开对应 Trace">
        打开 Trace
      </button>
    `;
  }



  function bindTraceOpenButtons(scope=document){
    scope.querySelectorAll(".trace-open-btn").forEach(btn=>{
      if(btn.dataset.bound==="1") return;
      btn.dataset.bound="1";
      btn.addEventListener("click",()=>{
        const url=btn.dataset.traceUrl||"";
        if(!url) return;
        window.open(url,"_blank","noopener");
      });
    });
  }

  function ohFrameDependencies(d){
    if(!d)return '';
    const transactions=(d.transaction_chains||[]).map(t=>`<li>PID ${esc(t.application?.process_id??'未知')} / 事务 ${esc(t.identity?.index)}：${esc(t.status)}；延后记录 ${esc(t.deferred_observations)}。缺失证据：${esc((t.missing_evidence||[]).join('、'))}</li>`).join('');
    const cache=(d.uifirst_observations||[]).map(w=>`<li>${esc(w.role)} / 节点 ${esc(w.node_id??'未知')}：${esc(w.wait_branch)}；缓存代次 ${esc(w.generation_status)}，应用归属未知。</li>`).join('');
    const propagation=(d.cross_frame_propagation||[]).map(p=>`<li>PID ${esc(p.application?.process_id??'未知')} / 事务 ${esc(p.identity?.index)}：在 ${esc((p.deferred_in||[]).length)} 个 composition 中延后，后续被选择。</li>`).join('');
    return `<details><summary>事务、UiFirst 与跨帧链</summary><p class="muted">${esc(d.status)}；观察区间不直接计为阻塞耗时。事务延后不证明阻塞前驱；节点相同不证明缓存代次相同。</p>${transactions?`<ul>${transactions}</ul>`:''}${cache?`<ul>${cache}</ul>`:''}${propagation?`<ul>${propagation}</ul>`:''}<p>省略明细：${esc(d.omitted_detail_rows||0)}</p></details>`;
  }
  function ohFrameDiagnosis(d){
    if(!d)return '';
    if(!Array.isArray(d.stages))return ohFrameDependencies(d.dependency_chains);
    const ms=value=>esc(((Number(value)||0)/1e6).toFixed(3));
    const stages=d.stages.map(p=>{const s=p.exclusive_states_ns||{};return `<tr><td>${esc(p.title)}</td><td>${ms(s.running)}</td><td>${ms(s.runnable)}</td><td>${ms((s.sleep||0)+(s.d||0)+(s.io||0))}</td><td>${ms(s.unknown)}</td></tr>`;}).join('');
    const nodes=(d.node_observations||[]).map(n=>`<tr><td>${esc(n.container_instance_id??'未知')}</td><td>${esc(n.node_id)}</td><td>${esc(n.kind)}</td><td>${esc(n.visits)}</td></tr>`).join('');
    const contributors=(d.application_contributions||[]).map(app=>`<tr><td>${esc(app.application_name||('PID '+app.process_id))}</td><td>${ms(app.states_ns?.running)}</td></tr>`).join('');
    const contributions=d.domain==='rs'?`<details><summary>事务处理贡献</summary><p class="muted">仅计有实际处理区间及发送方证据的 CPU 工作，不将整帧耗时分摊给参与应用。</p><div class="table-wrap"><table><thead><tr><th>应用</th><th>CPU运行（ms）</th></tr></thead><tbody>${contributors}</tbody></table></div><p>共享 CPU：${ms(d.shared_states_ns?.running)} ms；未归属 CPU：${ms(d.unattributed_states_ns?.running)} ms。</p></details>`:'';
    const dependencies=ohFrameDependencies(d.dependency_chains);
    return `<details class="analysis-result-group"><summary>OH 排他阶段计量</summary><p class="muted">仅计当前线程已观测区间；单位 ms。未知时间保留，阶段 CPU 不等于 GPU 时间或应用延迟责任。</p><div class="table-wrap"><table><thead><tr><th>阶段</th><th>CPU运行</th><th>等待CPU</th><th>阻塞</th><th>未知</th></tr></thead><tbody>${stages}</tbody></table></div>${nodes?`<details><summary>节点访问记录</summary><p class="muted">任务根、节点访问和队列大小分别记录；重复访问不直接认定无效工作。</p><table><thead><tr><th>容器</th><th>节点</th><th>工作</th><th>访问次数</th></tr></thead><tbody>${nodes}</tbody></table></details>`:''}${contributions}${dependencies}</details>`;
  }

  function frameKeyEvidence(i){
    if(!SHOW_FRAME_KEY_EVIDENCE)return '';
    const facts=(i.key_evidence||[]).filter(f=>(f.functions||[]).length||(f.blockers||[]).length||(f.io_file||[]).length||(f.high_load_threads||[]).length);
    if(!facts.length&&!(i.key_evidence||[]).some(f=>(f.comparison_tables||[]).some(t=>t.rows?.length)))return '';
    const val=v=>v==null?'未提供／未对应':typeof v==='number'?esc(displayNumber(v)):esc(v);
    const labels={cnt:'调用次数',running_time:'Running',total_time:'总时长',cost:'阻塞时长',runnable_time:'Runnable',sleep_time:'Sleep',d_time:'D',io_time:'IO',caller:'caller',count:'次数',cpu_load:'等效大核运行时长'};
    const factDiff=(i.key_evidence||[]).map(f=>(f.comparison_tables||[]).map(t=>`<h4>根因 ${esc(f.rank)} · ${esc(t.title)}对比</h4><div class="table-wrap"><table><thead><tr><th>对象</th><th>指标</th><th>目标</th><th>基线</th><th>差值（目标−基线）</th></tr></thead><tbody>${t.rows.map(r=>`<tr><td>${esc(r.name)}</td><td>${esc(labels[r.metric]||r.metric)} ${esc(r.unit)}</td><td>${val(r.target)}</td><td>${val(r.baseline)}</td><td>${r.delta==null?'不可计算':val(r.delta)}</td></tr>`).join('')}</tbody></table></div>`).join('')).join('');
    const num=v=>v==null?'未提供':displayNumber(v)+' ms';
    return `<details class="frame-key-evidence" open><summary>关键证据 · ${esc(frameDisplayName(i,0))}</summary><p class="muted">仅展示直接支撑当前结论的核心函数、线程或文件；完整明细请打开 Trace 查看。累计统计不表示阶段先后顺序或唤醒关系。</p>${factDiff}${i.baseline_match?.matched?'<p class="muted">函数、文件按名称／路径对应；线程按唯一同名统计项对应，不证明因果关系。同名不唯一、未提供或未对应的值不计算差值。</p>':""}${(i.baseline_match?.matched?[]:facts).map(f=>`<div class="evidence-fact"><span class="muted">根因 ${esc(f.rank??"")} · 支撑数据</span>${Array.isArray(f.functions)&&f.functions.length?`<div class="table-wrap"><table><thead><tr><th>函数／阶段</th><th>调用次数</th><th>Running</th><th>总时长</th></tr></thead><tbody>${f.functions.slice(0,5).map(v=>`<tr><td>${esc(v.function_name)}</td><td>${esc(v.cnt??"未提供")}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.total_time))}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(f.blockers)&&f.blockers.length?`<div class="table-wrap"><table><thead><tr><th>阻塞主线程的线程</th><th>阻塞时长</th><th>Running</th><th>Runnable</th><th>Sleep</th><th>D</th><th>IO</th><th>caller</th></tr></thead><tbody>${f.blockers.map(v=>`<tr><td>${esc(v.thread_name)}</td><td>${esc(num(v.cost))}</td><td>${esc(num(v.running_time))}</td><td>${esc(num(v.runnable_time))}</td><td>${esc(num(v.sleep_time))}</td><td>${esc(num(v.d_time??v.interrupt_sleep_time))}</td><td>${esc(num(v.io_time??v.io_cost))}</td><td>${esc(v.caller||'未提供')}</td></tr>`).join('')}</tbody></table></div>`:''}${Array.isArray(f.io_file)&&f.io_file.length?`<div class="table-wrap"><table><thead><tr><th>其他IO文件</th><th>次数</th><th>影响时长</th></tr></thead><tbody>${f.io_file.map(v=>`<tr><td>${esc(v.path)}</td><td>${esc(v.count??"未提供")}</td><td>${esc(num(v.impact_duration_ms))}</td></tr>`).join("")}</tbody></table></div>`:""}${Array.isArray(f.high_load_threads)&&f.high_load_threads.length?`<div class="table-wrap"><table><thead><tr><th>高负载线程</th><th>等效大核运行时长</th></tr></thead><tbody>${f.high_load_threads.slice(0,5).map(v=>`<tr><td>${esc(v.thread_name)}</td><td>${esc(equivalentRunningText(v))}</td></tr>`).join("")}</tbody></table></div>`:""}</div>`).join('')}</details>`;
  }
  function reportFrameRoots(frameKey){
    const view=REPORT_DATA.root_cause_evidence;
    if(!view?.frame_roots||!Object.prototype.hasOwnProperty.call(view.frame_roots,frameKey))return null;
    if(reportFrameRoots.input!==view){
      reportFrameRoots.input=view;
      reportFrameRoots.cases=new Map((view.cases||[]).map(row=>[row.id,row]));
    }
    return view.frame_roots[frameKey].flatMap(id=>{
      const row=reportFrameRoots.cases.get(id);
      return row?[{root_category_id:id,root_cause:row.title,root_cause_id:row.mechanism,status:row.status}]:[];
    });
  }
  function targetFrameAnalysis(target, title, evidence, frameKey){
    const local=target?.frame_local_observation;
    const roots=reportFrameRoots(frameKey);
    if(roots!==null){
      const saved=analysisResultList(target?.analysis_results||[],"原始帧结论与调查证据",evidence||[],false);
      const observation=local?.domain==='frame_local_absolute'?analysisResultList([local],"帧内执行观测（不表示版本劣化）",[],false):'';
      return (analysisResultList(roots,`${title} · ${roots.length} 项`,[],false)||'<p class="muted">尚无已确认的具体根因。</p>')
        +((saved||observation)?`<details class="frame-key-evidence"><summary>查看原始帧结论与调查证据</summary>${saved}${observation}</details>`:'');
    }
    return local?.domain==='frame_local_absolute'
      ? analysisResultList([local],"帧内执行观测（不表示版本劣化）",[],false)
      : analysisResultList(target?.analysis_results||[],title,evidence||[],false);
  }
  function pairedFrameAnalysis(item){
    return `<div class="frame-analysis-columns">
      <section class="frame-analysis-column" aria-label="目标帧分析">${targetFrameAnalysis(item.target,"目标帧根因",item.key_evidence,item.frame_key)}</section>
      <section class="frame-analysis-column" aria-label="基线帧分析">${analysisResultList(item.baseline?.analysis_results||[],"基线帧根因",[],false)||'<div class="analysis-result-group"><div class="analysis-result-group-title">基线帧根因</div><p class="muted">未提供该基线帧的分析结论。</p></div>'}</section>
    </div>`;
  }
  function frameCard(i,idx){
    const rs=i.frame_domain==='rs';
    const singleDataset=Boolean(i?.baseline_match?.not_applicable);
    const matched=Boolean(i?.baseline_match?.matched);
    const score=i?.baseline_match?.score;
    const matchReason=matched?String(i?.baseline_match?.reason||"").trim():"";

    const badge=singleDataset?"":matched
      ? `<span class="status-badge status-matched">已匹配${score!=null?` · ${(Number(score)*100).toFixed(1)}%`:""}</span>`
      : `<span class="status-badge status-unmatched">未匹配基线</span>`;

    return `<article class="frame-card">
      <div class="frame-header">
        <div>
          <div class="frame-title">
            <h2>${i.interval_label?`区间：${esc(i.interval_label)}`:`帧 ID：${esc(frameDisplayName(i,idx))}`}</h2>
              ${matchReason?`<span class="frame-match-reason">匹配原因：${esc(matchReason)}</span>`:""}
              ${badge}
              ${i.trace_evidence?'<span class="status-badge status-matched">Trace证据图</span>':''}
          </div>
          <div class="context-line">
            ${rs?esc(`${i.version_label} · RenderService · ${i.source_id||''} · 独立检测和统计`):`${esc(i.app_name||"未知应用")} · ${esc(i.test_scene_name||"未知测试用例")} · ${esc(i.atom_scene_operation||"未知原子操作")}`}
          </div>
        </div>
      </div>

      <div class="frame-body">
        ${rs?(i.rs_stages||[]).map(stage=>`<section class="rs-frame-stage" aria-label="${esc(stage.stage_label)}">
          <h3>${esc(stage.stage_label)}</h3>
          <div class="compare-grid">${versionPanel("target",stage.target||{},i.version_label,true)}</div>
          ${targetFrameAnalysis(stage.target,"单帧分析",stage.key_evidence)}
          ${stage.target?.optimization_proposals?.length?optimizationProposalList(stage.target.optimization_proposals):''}
          ${ohFrameDiagnosis(stage.oh_frame_diagnosis)}
          ${globalThis.PerfSageFrameTraceEvidence?.render(stage)||""}
        </section>`).join(''):`
        <div class="compare-grid">
          ${versionPanel("target",i.target||{},"目标版本",!matched)}
          ${singleDataset?"":matched && i.baseline
            ? versionPanel("baseline",i.baseline,"基线版本",false)
            : unmatchedPanel(i.baseline_match)}
        </div>

          ${matched
          ? (i.conclusion_mode==='difference' && (i.difference_results||[]).length
            ? analysisResultList(i.difference_results,"差异分析",[],true)
              +(i.difference_investigation?.status==='partial'?`<p class="muted">已解释两帧差异中的 ${(i.difference_investigation.explained_ns/1e6).toFixed(2)} ms；剩余 ${(i.difference_investigation.unexplained_ns/1e6).toFixed(2)} ms 尚未解释。</p>`:'')
              +(reportFrameRoots(i.frame_key)!==null?pairedFrameAnalysis(i):'')
            : '<p class="muted">'+(i.difference_investigation?.status==='no_regression'
                ? '目标帧时长不高于基线，未观察到帧时长劣化；以下分别展示两帧自身的分析结论。'
                : i.difference_investigation?.status==='no_material_regression'
                  ? '两帧时长增量很小，以下分别展示两帧自身的分析结论。'
                  : i.difference_investigation?.status==='not_investigated'
                    ? '两帧已配对，但目标或基线尚未完成深度取证，本次未完成双帧差异调查；以下分别展示两帧已保存的分析结论。'
                    : (i.difference_investigation?.diagnostics||[]).some(d=>d.reason==='incomplete_scheduler_coverage')
                      ? '两帧的调度状态覆盖不完整，暂不能可靠归因执行增量；以下分别展示两帧自身的分析结论。'
                      : '已比较两帧原始事实，但现有证据尚不能解释差异，以下分别展示两帧自身的分析结论。')+'</p>'+pairedFrameAnalysis(i))
            +((i.comparison_measurements||[]).length?'<details class="analysis-result-group"><summary>查看两帧观测差异（非根因结论）</summary>'+analysisResultList(i.comparison_measurements,"观测差异",[],false)+'</details>':'')
          : targetFrameAnalysis(i.target,i.interval_label?"分析结论":"单帧分析",i.key_evidence,i.frame_key)}
          ${i.target?.optimization_proposals?.length?optimizationProposalList(i.target?.optimization_proposals):''}
          ${i.target?.llm_candidates?.length?`<details class="analysis-result-group"><summary>模型候选解释（待验证）</summary><p>引用已有证据不代表因果已被证明；以下候选不计入已确认影响统计。</p>${i.target.llm_candidates.map(c=>`<p><strong>${esc(c.conclusion)}</strong>：${esc(c.reason)}<br>引用：${esc((c.evidence_ids||[]).join("、"))}</p>`).join("")}</details>`:""}
          ${i.presentation_validation?.frames?.length?`<details class="analysis-result-group"><summary>图层呈现证据</summary>${i.presentation_validation.frames.flatMap(f=>f.layers||[]).map(p=>`<p><strong>${esc(p.layer_name||'未命名图层')}</strong>：${esc(p.presentation_status==='presented'?'FrameTimeline 已关联显示侧呈现记录':p.presentation_status==='dropped'?'FrameTimeline 标记为丢弃':'呈现关联待确认')}；${esc(p.timeliness==='late'?'FrameTimeline 标记为延迟呈现':p.timeliness==='on_time_or_early'?'显示记录为按时或提前呈现':'及时性待确认')}</p>`).join('')}<p class="muted">应用完成与显示侧呈现分别记录；当前操作目标及可见性仍需验证，原始检测和根因保留。</p></details>`:''}
          ${ohFrameDiagnosis(i.oh_frame_diagnosis)}
          ${globalThis.PerfSageFrameTraceEvidence?.render(i)||""}
        ${crossFrameInsightList(i)}
        `}
      </div>
    </article>`;
  }




  function renderFrames(reset=true){
    if(reset!==false)framePage=1;
    if(!frlist)return;
    const q=(frs.value||"").trim().toLowerCase();
      const rows=items.filter(i=>{
        if(frEvidence?.checked&&!i.trace_evidence)return false;
      if(q && !getFrameSearchText(i).includes(q)) return false;
      if(fra.value&&i.app_name!==fra.value)return false;
      if(frc.value&&i.test_scene_name!==frc.value)return false;
      if(fro.value&&i.atom_scene_operation!==fro.value)return false;
      if(frr.rootCategoryId){
        if(!(REPORT_DATA.root_cause_evidence?.frame_roots?.[i.frame_key]||[]).includes(frr.rootCategoryId))return false;
      }else if(frr.value&&frr.overviewFirstConclusionRoot===frr.value){
        const first=i.target?.analysis_results?.[0]?.root_cause||i.target?.displayed_primary_problem?.label;
        if(!first||causeClusterKey(first)!==causeClusterKey(frr.value))return false;
      }else if(frr.value&&!getFrameRootCauses(i).some(root=>causeClusterKey(root)===causeClusterKey(frr.value)))return false;
      if(frm?.value==="matched"&&!i.baseline_match?.matched)return false;
      if(frm?.value==="unmatched"&&(i.baseline_match?.matched||i.baseline_match?.not_applicable))return false;
      if(frb?.value){
        if(!i.baseline_match?.matched || !i.baseline) return false;
        if(i.baseline.frame_status !== frb.value) return false;
      }
      return true;
    }).sort((a,b)=>compareReportFrames(a,b,frsort.value));
    frcount.textContent=rows.length;
    const pages=Math.max(1,Math.ceil(rows.length/FRAME_PAGE_SIZE));
    framePage=Math.min(framePage,pages);
    const offset=(framePage-1)*FRAME_PAGE_SIZE,visible=rows.slice(offset,offset+FRAME_PAGE_SIZE);
    globalThis.PerfSageFrameTraceEvidence?.beginFramePage?.();
    frlist.innerHTML=rows.length?visible.map((item,index)=>frameCard(item,offset+index)).join(""):`<div class="empty-state">${items.length?'当前筛选条件下暂无帧数据':'无丢帧'}</div>`;
    const pager=document.getElementById('framePager');
    if(pager){
      pager.innerHTML=pages>1?`<button type="button" class="pager-btn" data-frame-page="prev" ${framePage===1?'disabled':''}>上一页</button><span class="pager-status">${framePage} / ${pages} · 共 ${rows.length} 帧</span><button type="button" class="pager-btn" data-frame-page="next" ${framePage===pages?'disabled':''}>下一页</button>`:'';
      pager.querySelector('[data-frame-page="prev"]')?.addEventListener('click',()=>{framePage--;renderFrames(false);frlist.scrollIntoView({block:'start'});});
      pager.querySelector('[data-frame-page="next"]')?.addEventListener('click',()=>{framePage++;renderFrames(false);frlist.scrollIntoView({block:'start'});});
    }
    bindTraceOpenButtons(document);

  }
  [fra,frc,fro,frr].filter(Boolean).forEach(el=>el.addEventListener("change",()=>{if(el===frr){delete frr.overviewFirstConclusionRoot;delete frr.rootCategoryId;}cascadeFrame();renderFrames()}));
  if(frm)frm.addEventListener("change",renderFrames);
  if(frb)frb.addEventListener("change",renderFrames);
  if(frs)frs.addEventListener("input",renderFrames);
  if(frsort)frsort.addEventListener("change",renderFrames);
  if(frEvidence)frEvidence.addEventListener('change',renderFrames);
  cascadeFrame();frameUiReady=true;if(initial==='frame')renderFrames();

  function getIssueCopyText(i){
    const frames=(i.representative_frame_keys||[]).map(functionNameFromFrameKey).join("、");
    return [
      `【${i.root_cause||"性能问题"}】`,
      `应用：${i.app_name||"-"}`,
      `测试用例：${i.test_scene_name||"-"}`,
      `原子操作：${i.atom_scene_operation||"-"}`,
      `影响范围：${i.affected_frames??0} 帧，占目标版本总帧 ${i.total_frame_ratio??0}%`,
      `责任领域：${i.owner_domain||"待确认"}`,
      frames?`典型帧：${frames}`:"",
      i.evidence_summary?`关键证据：${i.evidence_summary}`:""
    ].filter(Boolean).join("\n");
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
              <div class="issue-path">${esc(i.app_name)} / ${esc(i.test_scene_name)} / ${esc(i.atom_scene_operation)}</div>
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
    const source=(rows||[]).map(row=>({...row,_value:Number(row[valueKey]||0)})).filter(row=>row._value>0).sort((a,b)=>b._value-a._value);
    if(!source.length){el.innerHTML=containerId==='rootCauseChart'
      ?'<div class="empty-row">尚无可汇总的根因；跨帧观察不计入根因</div>'
      :'<div class="empty-row">暂无应用归属数据</div>';return;}
    const items=source.length>6?[...source.slice(0,5),{
      [labelKey]:"其他",
      _value:source.slice(5).reduce((sum,row)=>sum+row._value,0),
      ...(baselineKey==null?{}:{[baselineKey]:source.slice(5).reduce((sum,row)=>sum+Number(row[baselineKey]||0),0)})
    }]:source;
    const total=items.reduce((sum,row)=>sum+row._value,0);
    let cursor=0;
    const segments=items.map((row,index)=>{const start=cursor;cursor+=row._value/total*100;return `${palette[index%palette.length]} ${start.toFixed(3)}% ${cursor.toFixed(3)}%`});
    const legend=items.map((row,index)=>{const percent=row._value/total*100;const baseline=baselineKey==null?'':`<small>基线 ${Number(row[baselineKey]||0)} 帧</small>`;return `<li><i style="background:${palette[index%palette.length]}"></i><span title="${esc(row[labelKey])}">${esc(row[labelKey])}</span><strong>${row._value} 帧</strong><em>${percent.toFixed(1)}%</em>${baseline}</li>`}).join('');
    el.innerHTML=`<div class="donut-layout"><div class="donut-chart" role="img" aria-label="目标版本${esc(containerId==='rootCauseChart'?'根因':'应用')}分布饼图" style="background:conic-gradient(${segments.join(',')})"><div><strong>${total}</strong><span>${containerId==='rootCauseChart'?'根因计次':'目标丢帧'}</span></div></div><ul class="donut-legend">${legend}</ul></div>`;
  }
  function renderSingleRootCauseChart(){
    renderDonutChart("rootCauseChart", REPORT_DATA?.overview?.root_cause_distribution||[], "root_cause", "affected_frames", null);
  }
  function renderOverviewOperations(){
    const host=document.getElementById('overviewOperationDistribution');if(!host)return;
    const rows=(REPORT_DATA.overview?.operation_distribution||[])
      .filter(row=>row.target_count>0||row.baseline_count>0)
      .sort((a,b)=>(b.target_count??-1)-(a.target_count??-1));
    const count=value=>Number.isFinite(value)?esc(value):'未记录';
    host.innerHTML=rows.length?`<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr><th>应用</th><th>用例</th><th>操作</th><th>目标丢帧</th><th>基线丢帧</th></tr></thead><tbody>${rows.map(row=>`<tr><td>${esc(row.app_name)}</td><td>${esc(row.test_scene_name)}</td><td>${row.operation_ordinal!=null?`第${esc(row.operation_ordinal)}步 · `:''}${esc(row.operation_name)}</td><td>${count(row.target_count)}</td><td>${count(row.baseline_count)}</td></tr>`).join('')}</tbody></table></div><div class="core-issue-pager"><button class="pager-btn" type="button" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button class="pager-btn" type="button" data-resource-page="next">下一页</button></div></div>`:'<p class="muted">暂无目标或基线存在丢帧的操作统计。</p>';
    globalThis.PerfSageResourceTables?.mount(host);
  }
  function renderApplicationDonutChart(){
    renderDonutChart("applicationChart", REPORT_DATA?.overview?.application_distribution||[], "app_name", "target_count", "baseline_count");
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",()=>{renderSingleRootCauseChart();renderApplicationDonutChart();renderOverviewOperations();});
  }else{
    renderSingleRootCauseChart();renderApplicationDonutChart();renderOverviewOperations();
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
    document.addEventListener("DOMContentLoaded",()=>{initIssueList();renderSingleRootCauseChart();renderApplicationDonutChart();renderOverviewOperations();});
  }else{
    initIssueList();renderSingleRootCauseChart();renderApplicationDonutChart();renderOverviewOperations();
  }

  function causeClusterKey(title){
    return String(title||'').replace(/(?<![A-Za-z0-9_])(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)(?![A-Za-z0-9_])/g,'{n}');
  }

  function getFrameRootCauses(item){
    const roots=reportFrameRoots(item?.frame_key);
    if(roots!==null)return roots.map(row=>row.root_cause);
    const problems=(item?.target?.problem_causes||[]).map(x=>x.label).filter(Boolean);
    if(item?.baseline_match?.matched){
      return [...new Set([...(item.difference_results||[]).map(x=>x.root_cause).filter(Boolean),...problems])];
    }
    return [...new Set([...(item?.target?.analysis_results||[]).map(x=>x.root_cause).filter(Boolean),...problems])];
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
        const firstConclusion=REPORT_DATA?.report_layout?.report_kind==='fence_window'&&
          REPORT_DATA?.overview?.problem_aggregation_basis==='displayed_first_conclusion';
        // Overview issues describe the whole report, independent of the last
        // frame-page selection. Rebuild all cause choices before drilling down.
        [fra,frc,fro,frr,frm,frb,frs].filter(Boolean).forEach(el=>{el.value="";});
        if(frr){delete frr.overviewFirstConclusionRoot;delete frr.rootCategoryId;}
        if(frEvidence)frEvidence.checked=false;
        cascadeFrame();
        const frameTab=document.querySelector('[data-page-target="frame"]');
        if(frameTab)frameTab.click();

        const rootSelect=document.getElementById("frFilterRootCause");
        if(rootSelect){
          const exists=[...rootSelect.options].some(o=>o.value===root);
          if(exists){
            rootSelect.value=root;
            if(btn.dataset.rootCategoryId){rootSelect.rootCategoryId=btn.dataset.rootCategoryId;renderFrames();}
            else if(firstConclusion){rootSelect.overviewFirstConclusionRoot=root;renderFrames();}
            else rootSelect.dispatchEvent(new Event("change",{bubbles:true}));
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


  function getFrameSearchText(item){
    const results=item?.baseline_match?.matched
      ? (item?.difference_results||[])
      : (item?.target?.analysis_results||[]);

    const schedulerNames=[
      ...(item?.target?.scheduler_states||[]).map(x=>x?.name),
      ...(item?.baseline?.scheduler_states||[]).map(x=>x?.name)
    ];

    return [
      item?.frame_key,
      item?.target?.function_name,
      item?.baseline?.function_name,
      item?.app_name,
      item?.test_scene_name,
      item?.atom_scene_operation,
      item?.baseline_match?.reason,
      ...(item?.target?.problem_causes||[]).map(x=>x.label),
      ...getFrameRootCauses(item),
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
                <button type="button" class="core-action-btn core-drill-btn" data-root-cause="${esc(issue.root_cause || "")}" data-root-category-id="${esc(issue.root_category_id||'')}">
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

  function hasSolutionContent(value){
    if(!value||typeof value!=='object'||Array.isArray(value))return false;
    const text=value=>typeof value==='string'&&value.trim().length>0;
    const actions=value.recommendation_mode==='insufficient'?[]:value.actions;
    return (Array.isArray(actions)&&actions.some(row=>text(row?.change)))
      ||(Array.isArray(value.code_changes)&&value.code_changes.some(row=>text(row?.change_summary)||text(row?.implementation_sketch)))
      ||(Array.isArray(value.research_inspirations)&&value.research_inspirations.some(row=>text(row?.application_to_current_problem)||text(row?.technique)||text(row?.title)));
  }
  function renderSolutions(){
    if(!SHOW_OPTIMIZATION_SOLUTIONS)return;
    const list=document.getElementById("rootCauseSolutionList");
    if(!list)return;
    const raw=REPORT_DATA?.overview?.optimization_solutions;
    const solutions=(Array.isArray(raw)?raw:[]).filter(hasSolutionContent).sort(
      (a,b)=>Number(b.recommendation_priority?.score||0)-Number(a.recommendation_priority?.score||0)
        || Number(b.affected_frames||0)-Number(a.affected_frames||0)
    );
    const summary=document.getElementById("rootCauseSolutionSummary");
    const selection=REPORT_DATA?.overview?.root_cause_solution_selection||{};
    if(summary){
      summary.textContent=selection.candidate_count!=null
        ? `从 ${selection.candidate_count} 条跨应用候选中选出 ${selection.selected_count??'未记录'} 条；按实际证据对象区分，并综合版本差异、影响范围与代码锚点排序。`
        : String(REPORT_DATA?.solution_summary||"");
    }
    const count=document.getElementById("rootCauseSolutionCount");
    const panel=list.closest('.panel');
    if(panel)panel.hidden=!solutions.length;
    if(count)count.textContent=solutions.length?String(solutions.length):'';
    if(!solutions.length){
      list.innerHTML='';
      return;
    }
    list.innerHTML=solutions.map(solutionCardMarkup).join("");
  }

  function operationMiningData(){
    return REPORT_DATA.operation_mining || {};
  }
  const numberValue=v=>Number(v||0);
  const evidenceData=()=>operationMiningData().visual_evidence||{};
  const svgPoint=(value,min,max,start,length)=>start+(numberValue(value)-min)/Math.max(0.001,max-min)*length;
  function priorityTable(points){
    if(!points.length)return '<div class="evidence-guard">当前没有足够的目标/基线对比数据，暂时无法判断哪些场景应优先处理。</div>';
    const rows=[...points].sort((a,b)=>numberValue(b.affected_jank_frames)-numberValue(a.affected_jank_frames)||numberValue(b.effect_ms)-numberValue(a.effect_ms)).slice(0,5);
    const maxAffected=Math.max(1,...rows.map(point=>numberValue(point.affected_jank_frames)));
    const signed=value=>`${numberValue(value)>0?'+':''}${numberValue(value)}`;
    return `<div class="priority-table-wrap"><table class="priority-table"><thead><tr><th>优先级</th><th>应用 / 用例</th><th>受影响丢帧</th><th>目标 / 基线</th><th>丢帧变化</th><th>典型单帧劣化</th><th>出现劣化的测试次数</th></tr></thead><tbody>${rows.map((point,index)=>`<tr><td><span class="priority-rank">${index+1}</span></td><td><strong>${esc(point.test_scene_name||point.label||'未知用例')}</strong><small>${esc(point.app_name||'未知应用')}</small></td><td><div class="priority-impact"><i style="width:${numberValue(point.affected_jank_frames)/maxAffected*100}%"></i></div><strong>${numberValue(point.affected_jank_frames)} 帧</strong></td><td>${numberValue(point.target_jank_frames)} / ${numberValue(point.baseline_jank_frames)}</td><td class="${numberValue(point.jank_delta)>0?'priority-worse':'priority-neutral'}">${signed(point.jank_delta)} 帧</td><td class="priority-worse">+${numberValue(point.effect_ms).toFixed(1)} ms</td><td>${numberValue(point.repeated_trial_count)} / ${numberValue(point.comparable_trial_count)} 次</td></tr>`).join('')}</tbody></table><p class="priority-table-note">每行是一个应用下的用例，原子操作不在总览展开。按受影响丢帧数排序；典型单帧劣化为该用例所有劣化操作配对差值的中位数。</p></div>`;
  }
  function categoryAppMatrix(cells){
    if(!cells.length)return '<div class="evidence-guard">没有可比较的最终根因类别，暂不绘制根因矩阵。</div>';
    const categories=[...new Set(cells.map(c=>c.category))],apps=[...new Set(cells.map(c=>c.app_name))],max=Math.max(1,...cells.map(c=>Math.abs(numberValue(c.delta_jank_count))));
    const lookup=new Map(cells.map(c=>[`${c.category}\u0000${c.app_name}`,c]));
    return `<section class="evidence-matrix"><div class="matrix-caption"><strong>根因 × 应用：丢帧差异</strong><span>单元格 = 目标 - 基线；只统计最终类别，红色为目标新增，蓝绿色为优化。</span></div><div class="matrix-wrap"><table><thead><tr><th>最终类别</th>${apps.map(app=>`<th>${esc(app)}</th>`).join('')}</tr></thead><tbody>${categories.map(category=>`<tr><th>${esc(category)}</th>${apps.map(app=>{const cell=lookup.get(`${category}\u0000${app}`),delta=numberValue(cell?.delta_jank_count),opacity=.13+Math.abs(delta)/max*.72,color=delta>0?`rgba(224,90,71,${opacity})`:delta<0?`rgba(20,134,109,${opacity})`:'rgba(135,148,168,.10)';return `<td style="background:${color}"><strong>${delta>0?'+':''}${delta}</strong><small>目 ${numberValue(cell?.target_jank_count)} / 基 ${numberValue(cell?.baseline_jank_count)}</small></td>`}).join('')}</tr>`).join('')}</tbody></table></div></section>`;
  }
  function pairedEffect(points, title){
    if(!points.length)return '';
    const values=points.flatMap(point=>[numberValue(point.target_median_ms),numberValue(point.baseline_median_ms)]),min=Math.min(0,...values),max=Math.max(1,...values),scale=value=>svgPoint(value,min,max,102,456),height=44+points.length*34;
    const lines=points.map((point,index)=>{const y=28+index*34,label=`${point.operation_name} · ${point.trial_id}`;return `<text class="effect-label" x="2" y="${y+4}">${esc(label)}</text><line class="effect-link ${point.direction}" x1="${scale(point.baseline_median_ms)}" y1="${y}" x2="${scale(point.target_median_ms)}" y2="${y}"/><circle class="effect-dot baseline" cx="${scale(point.baseline_median_ms)}" cy="${y}" r="4"/><circle class="effect-dot target" cx="${scale(point.target_median_ms)}" cy="${y}" r="4"/><text class="effect-value" x="${Math.min(570,scale(point.target_median_ms)+7)}" y="${y+4}">${numberValue(point.median_delta_ms)>0?'+':''}${numberValue(point.median_delta_ms).toFixed(1)}</text>`}).join('');
    return `<figure class="paired-effect-chart"><figcaption><strong>${esc(title)}</strong><span>每条连线是一组同名 trial 的目标/基线中位帧耗时；蓝点基线、红点目标。</span></figcaption><svg viewBox="0 0 620 ${height}" role="img" aria-label="目标基线配对效应图"><line class="axis" x1="102" y1="${height-20}" x2="558" y2="${height-20}"/><text class="axis-label" x="102" y="${height-6}">${min.toFixed(0)}ms</text><text class="axis-label" x="532" y="${height-6}">${max.toFixed(0)}ms</text>${lines}</svg><p>右移代表目标版本中位帧耗时增加；它显示每次重复试验，而非仅显示两个平均值。</p></figure>`;
  }
  function sceneOperationHeatmap(points, title){
    if(!points.length)return '';
    const trials=[...new Set(points.map(p=>p.trial_id))],operations=[...new Map(points.map(p=>[`${p.operation_ordinal}\u0000${p.operation_name}`,p])).values()],lookup=new Map(points.map(p=>[`${p.trial_id}\u0000${p.operation_ordinal}\u0000${p.operation_name}`,p])),max=Math.max(1,...points.map(p=>Math.abs(numberValue(p.median_delta_ms))));
  return `<section class="operation-heatmap"><div class="matrix-caption"><strong>${esc(title)}</strong><span>单元格 = 目标 - 基线的中位帧耗时差；红色为劣化，蓝绿色为优化。</span></div><div class="matrix-wrap"><table><thead><tr><th>Trial</th>${operations.map(p=>`<th>#${esc(p.operation_ordinal)}<small>${esc(p.operation_name)}</small></th>`).join('')}</tr></thead><tbody>${trials.map(trial=>`<tr><th>${esc(trial)}</th>${operations.map(op=>{const point=lookup.get(`${trial}\u0000${op.operation_ordinal}\u0000${op.operation_name}`),delta=numberValue(point?.median_delta_ms),opacity=.13+Math.abs(delta)/max*.72,color=delta>0?`rgba(224,90,71,${opacity})`:delta<0?`rgba(20,134,109,${opacity})`:'rgba(135,148,168,.10)';return `<td style="background:${color}">${point?`${delta>0?'+':''}${delta.toFixed(1)}ms`:'-'}</td>`}).join('')}</tr>`).join('')}</tbody></table></div></section>`;
  }
  function renderScientificOverview(){
    const target=document.getElementById('versionPriorityFrontier');
    if(target)target.innerHTML=priorityTable(evidenceData().version_priority_frontier||[]);
  }
  function renderOperationPages(){
    const mining=operationMiningData(), insights=mining.canonical_insights||[], pairs=mining.operation_pair_summaries||[], solutions=mining.canonical_solutions||[];
    const root=document.getElementById("rootCauseAnalysisList"), app=document.getElementById("applicationAnalysisList"), test=document.getElementById("testCaseAnalysisList"), op=document.getElementById("operationAnalysisList");
    if(!root||!app||!test||!op) return;
    if(REPORT_DATA.progressive_diagnosis?.mode==='unified'){
      [root,app,test,op].forEach(node=>{const panel=node.closest('.panel');if(panel)panel.hidden=true;});
      return;
    }
    if(!insights.length && !pairs.length){
      [root,app,test,op].forEach(node=>{const panel=node.closest('.panel');if(panel)panel.hidden=true;});
      return;
    }
    const num=v=>Number(v||0), ms=v=>`${num(v).toFixed(1)} ms`, sum=(rows,side,key)=>rows.reduce((n,p)=>n+num(p[side]?.[key]),0);
    const directionLabel=value=>({regressed:"劣化",improved:"优化",unchanged:"持平",incomparable:"不可比"}[value]||value||"不可比");
    const patternLabel=value=>({repeated_regression:"重复劣化",mixed_regression_observation:"劣化方向不一致",single_trial_observation:"单次劣化"}[value]||value||"操作级规律");
    const compare=(label,target,baseline,unit="帧")=>{const max=Math.max(1,num(target),num(baseline));return `<div class="compare-metric"><div class="compare-label">${esc(label)}</div><div class="compare-bar-row"><span>目标</span><div class="compare-track"><i class="compare-bar target" style="width:${num(target)/max*100}%"></i></div><strong>${esc(unit==="ms"?ms(target):`${num(target)} ${unit}`)}</strong></div><div class="compare-bar-row"><span>基线</span><div class="compare-track"><i class="compare-bar baseline" style="width:${num(baseline)/max*100}%"></i></div><strong>${esc(unit==="ms"?ms(baseline):`${num(baseline)} ${unit}`)}</strong></div></div>`};
  const conclusion=(target,base,label)=>{const d=num(target)-num(base);return d>0?`目标版本${label}增加 ${unitText(d)}，存在劣化。`:d<0?`目标版本${label}减少 ${unitText(-d)}，表现优化。`:`两版本${label}持平。`};
    const unitText=v=>`${Number.isInteger(num(v))?num(v):num(v).toFixed(1)}`;
    const timeline=(target,base)=>{const tp=target?.timeline?.points||[],bp=base?.timeline?.points||[];if(!tp.length&&!bp.length)return"";const all=[...tp,...bp],maxCost=Math.max(20,...all.map(p=>num(p.cost_ms))),maxTime=Math.max(1,...all.map((p,i)=>num(p.t_ms)||i));const x=(p,i)=>36+((num(p.t_ms)||i)/maxTime)*548,y=p=>164-(num(p.cost_ms)/maxCost)*132,poly=points=>points.map((p,i)=>`${x(p,i).toFixed(1)},${y(p).toFixed(1)}`).join(" "),dots=(points,color,ring)=>points.filter(p=>p.is_jank).map((p,i)=>`<circle cx="${x(p,i)}" cy="${y(p)}" r="${ring?4:3.5}" fill="${ring?'#fff':color}" stroke="${color}" stroke-width="2"/>`).join(""),budgetY=y({cost_ms:16.6667});const runs=(target?.consecutive_overrun_runs||[]).map(r=>`#${r.start_index+1}–#${r.end_index+1}（${r.length}帧）`).join("、");return `<figure class="timeline-chart"><figcaption><strong>帧耗时时序</strong><span><i class="legend target"></i>目标 <i class="legend baseline"></i>基线 <i class="legend jank"></i>丢帧</span></figcaption><svg viewBox="0 0 620 190" role="img" aria-label="目标与基线帧耗时对比"><line x1="36" y1="164" x2="584" y2="164" class="axis"/><line x1="36" y1="${budgetY}" x2="584" y2="${budgetY}" class="budget-line"/><text x="40" y="${budgetY-5}" class="budget-label">16.67ms</text><polyline points="${poly(bp)}" class="timeline-line baseline"/><polyline points="${poly(tp)}" class="timeline-line target"/>${dots(bp,"#5b87c5",true)}${dots(tp,"#e05a47",false)}<text x="36" y="181" class="axis-label">操作开始</text><text x="530" y="181" class="axis-label">操作结束</text><text x="3" y="25" class="axis-label">${maxCost.toFixed(0)}ms</text></svg><p>${runs?`目标连续超时区段：${esc(runs)}。红点为丢帧；超过虚线的为超16.67ms帧。`:'未形成连续超时游程；仍以红点表示丢帧。'}</p></figure>`};
    const scientificEvidence=(target,base)=>{const te=target?.distribution_evidence,be=base?.distribution_evidence,tb=te?.boxplot,bb=be?.boxplot;if(!tb||!bb)return"";const max=Math.max(20,num(tb.max),num(bb.max)),scale=v=>38+num(v)/max*540,box=(d,color,y,label)=>`<text x="2" y="${y+4}" class="scientific-label">${label}</text><line x1="${scale(d.lower_whisker)}" y1="${y}" x2="${scale(d.upper_whisker)}" y2="${y}" class="scientific-whisker" stroke="${color}"/><line x1="${scale(d.lower_whisker)}" y1="${y-8}" x2="${scale(d.lower_whisker)}" y2="${y+8}" class="scientific-whisker" stroke="${color}"/><line x1="${scale(d.upper_whisker)}" y1="${y-8}" x2="${scale(d.upper_whisker)}" y2="${y+8}" class="scientific-whisker" stroke="${color}"/><rect x="${scale(d.q1)}" y="${y-11}" width="${Math.max(2,scale(d.q3)-scale(d.q1))}" height="22" fill="${color}" opacity=".25" stroke="${color}"/><line x1="${scale(d.median)}" y1="${y-12}" x2="${scale(d.median)}" y2="${y+12}" stroke="${color}" stroke-width="2.5"/>`,ecdf=(e,color)=>{const pts=e?.ecdf?.points||[];return pts.map((p,i)=>`${scale(p.cost_ms)},${154-num(p.ratio)*106}`).join(" ")},tr=te.ecdf?.under_budget_ratio,br=be.ecdf?.under_budget_ratio,budgetX=scale(16.6667),targetPct=tr==null?"-":`${(tr*100).toFixed(1)}%`,basePct=br==null?"-":`${(br*100).toFixed(1)}%`,gap=tr==null||br==null?"":`；目标版本预算内占比${tr>=br?"提高":"下降"} ${Math.abs((tr-br)*100).toFixed(1)} 个百分点`;return `<section class="scientific-evidence"><div class="scientific-title"><strong>分布证据</strong><span>统计量基于该操作全部帧；图形为有界抽样展示</span></div><div class="scientific-grid"><figure class="scientific-chart"><figcaption>帧耗时箱线图 <small>箱体 Q1–Q3，中线中位数，须为 1.5×IQR 内极值</small></figcaption><svg viewBox="0 0 620 104" role="img" aria-label="目标和基线帧耗时箱线图">${box(tb,"#e05a47",35,"目标")}${box(bb,"#5b87c5",68,"基线")}<line x1="38" y1="91" x2="578" y2="91" class="axis"/><line x1="${budgetX}" y1="15" x2="${budgetX}" y2="91" class="budget-line"/><text x="${budgetX+3}" y="101" class="budget-label">16.67ms</text><text x="38" y="101" class="axis-label">0</text><text x="${Math.max(500,scale(max)-15)}" y="101" class="axis-label">${max.toFixed(0)}ms</text></svg><p>离群帧：目标 ${esc(tb.outlier_count)}，基线 ${esc(bb.outlier_count)}。</p></figure><figure class="scientific-chart"><figcaption>帧耗时 ECDF <small>横轴耗时，纵轴为耗时不超过该值的帧占比</small></figcaption><svg viewBox="0 0 620 170" role="img" aria-label="目标和基线帧耗时经验累积分布"><line x1="38" y1="154" x2="578" y2="154" class="axis"/><line x1="38" y1="48" x2="578" y2="48" class="scientific-gridline"/><line x1="${budgetX}" y1="28" x2="${budgetX}" y2="154" class="budget-line"/><polyline points="${ecdf(be,"#5b87c5")}" class="ecdf-line baseline"/><polyline points="${ecdf(te,"#e05a47")}" class="ecdf-line target"/><text x="${budgetX+3}" y="43" class="budget-label">16.67ms</text><text x="5" y="51" class="axis-label">100%</text><text x="13" y="157" class="axis-label">0%</text><text x="38" y="167" class="axis-label">0</text><text x="${Math.max(500,scale(max)-15)}" y="167" class="axis-label">${max.toFixed(0)}ms</text></svg><p>预算内帧：目标 ${esc(targetPct)}，基线 ${esc(basePct)}${esc(gap)}。</p></figure></div></section>`};
    const insightCard=i=>`<article class="analysis-conclusion"><div><span class="analysis-badge">${esc(patternLabel(i.pattern_type))}</span><h3>${esc((i.perfsage_categories||[]).join("、")||"未分类规律")}</h3></div><p>在 ${esc(i.affected_trial_count||0)}/${esc(i.comparable_trial_count||0)} 次可比执行中复现，影响丢帧 ${esc(i.affected_jank_frames||0)} 帧。结论状态：${esc(i.action_status||"needs_trace_fact")}。</p></article>`;
    // Matched-frame causes explain a difference; unmatched-frame causes
    // explain the target itself. Neither is a baseline cause population.
    // Operation-level jank totals cannot be assigned to each listed cause.
    const rootPanel=root.closest('.panel');if(rootPanel)rootPanel.hidden=false;
    root.innerHTML=`<div class="analysis-summary"><h2>根因结论如何理解</h2><p><strong>已匹配基线的帧：</strong>结论解释目标与基线两帧的差异，结合两帧证据确定优先改动的环节。</p><p><strong>未匹配基线的帧：</strong>结论解释目标帧自身的问题，结合目标帧证据给出优化建议，不能据此判断相对基线是否劣化。</p><p>上方优化建议按实际问题与证据组织；两类结论不作为两个版本的根因分布进行相减。具体依据与处理步骤见对应建议及帧详情。</p></div>`;
    const byApp={}; pairs.forEach(p=>{const k=p.target?.app_name||"未知应用";(byApp[k]??=[]).push(p)});
    const applicationFocus=[];
    app.innerHTML=`<div class="analysis-summary"><h2>应用级版本对比</h2><p>按用例查看丢帧变化、重复测试表现和优先排查方向；次数按每次测试的丢帧总数判断。</p></div>${Object.entries(byApp).map(([name,rows])=>{
      const scenes=new Map();
      rows.forEach(p=>{const scene=p.target?.test_scene_name||"未知用例";if(!scenes.has(scene))scenes.set(scene,[]);scenes.get(scene).push(p);});
      const tableRows=[...scenes].map(([scene,items])=>{
        const tj=sum(items,"target","jank_count"),bj=sum(items,"baseline","jank_count");
        const trials=new Map();
        items.forEach(p=>{const id=p.target?.trial_id;if(id==null)return;trials.set(id,(trials.get(id)||0)+num(p.target?.jank_count)-num(p.baseline?.jank_count));});
        const worse=[...trials.values()].filter(v=>v>0).length,better=[...trials.values()].filter(v=>v<0).length;
        const related=(REPORT_DATA.cross_scope_mining?.insights||[]).filter(i=>i.drilldown_keys?.app_name===name&&i.drilldown_keys?.test_scene_name===scene).sort((a,b)=>num(b.expected_affected_frames)-num(a.expected_affected_frames));
        const issue=related[0],delta=tj-bj;
        applicationFocus.push({name,scene,tj,bj,delta,related,worse,better,trials:trials.size});
        return {delta,html:`<tr><td><strong>${esc(scene)}</strong></td><td>${tj} / ${bj}<small>差值 ${delta>0?"+":""}${delta} 帧</small></td><td>${sum(items,"target","pipeline_overrun_count")} / ${sum(items,"baseline","pipeline_overrun_count")}</td><td>${worse}/${trials.size} 次劣化<small>${better} 次优化，${trials.size-worse-better} 次持平</small></td><td>${issue?`<strong>${esc(issue.title)}</strong><small>${esc(issue.evidence_summary||"")}</small>`:"当前未检出满足条件的规律异常"}</td><td>${esc(issue?.next_evidence_request?.reason||"现有证据不足以确定具体处理方向")} ${issue?qualityBadge(issue.data_quality):""}</td></tr>`};
      }).sort((a,b)=>b.delta-a.delta);
      return `<article class="compare-card application-section" data-app-name="${esc(name)}"><h3>${esc(name)}</h3><div class="application-case-wrap"><table class="application-case-table"><thead><tr><th>用例</th><th>丢帧<br>目标 / 基线</th><th>超16.67ms帧<br>目标 / 基线</th><th>测试表现<br>按丢帧数判断</th><th>主要问题与证据</th><th>优先处理方向</th></tr></thead><tbody>${tableRows.map(r=>r.html).join("")}</tbody></table></div></article>`;
    }).join("")}`;
    app.querySelectorAll('.application-section').forEach(section=>{
    const appName=section.dataset.appName;
    const focus=applicationFocus.filter(x=>x.name===appName&&(x.delta>0||x.related.length)).sort((a,b)=>b.delta-a.delta||b.tj-a.tj).slice(0,6);
    const positive=focus.filter(x=>x.delta>0),maxIncrease=Math.max(1,...positive.map(x=>x.delta));
    const focusChart=positive.length?`<figure class="app-focus-chart"><figcaption><strong>哪些应用的哪些用例丢帧增加最多</strong><span>按丢帧净增排序，最多展示6个重点用例；点击定位问题说明。</span></figcaption>${positive.map(x=>`<a href="#app-focus-${applicationFocus.indexOf(x)}" class="app-focus-bar"><span>${esc(x.name)}<small>${esc(x.scene)}</small></span><div><i style="width:${x.delta/maxIncrease*100}%"></i></div><strong>+${x.delta} 帧<small>目标 ${x.tj} / 基线 ${x.bj}</small></strong></a>`).join("")}</figure>`:'<p>当前未发现用例丢帧净增；以下保留其他统计异常。</p>';
    const focusNotes=focus.map(x=>{
      const findings=featuredCrossInsights(x.related,2);
      return `<section class="app-focus-note" id="app-focus-${applicationFocus.indexOf(x)}"><h3>${esc(x.name)} · ${esc(x.scene)}</h3><p><strong>有什么问题：</strong>目标 ${x.tj} 帧、基线 ${x.bj} 帧，${x.delta>0?`净增 ${x.delta} 帧`:x.delta<0?`减少 ${-x.delta} 帧`:'丢帧数持平'}；${x.trials} 次配对测试中，按丢帧数判断 ${x.worse} 次劣化、${x.better} 次优化。</p>${findings.length?findings.map(i=>`<div class="app-focus-finding"><p><strong>异常证据：</strong>${esc(i.title)} ${qualityBadge(i.data_quality)}</p><p>${esc(i.evidence_summary||'')} 统计异常用于定位问题，尚不能单独证明丢帧增加的原因。</p><p><strong>怎么处理：</strong>${esc(i.next_evidence_request?.reason||'该异常尚无明确处理方向')}</p></div>`).join(''):'<p><strong>为什么：</strong>当前仅确认丢帧数量变化，尚无足够的机制证据。</p><p><strong>怎么处理：</strong>先检查该用例中已匹配帧的差异根因，确认哪些新增耗时贡献了丢帧增加；未匹配帧单独按目标问题处理。</p>'}</section>`;
    }).join('');
    section.querySelector('.application-case-wrap').insertAdjacentHTML('beforebegin',`<section class="app-focus"><h4>重点用例与处理方向</h4>${focusChart}${focusNotes}</section><h4>用例详情</h4>`);
    });
    app.querySelectorAll('.app-focus-bar').forEach(link=>link.addEventListener('click',event=>{
      event.preventDefault();
      const target=document.getElementById(link.getAttribute('href').slice(1));
      if(target)target.scrollIntoView({behavior:'smooth',block:'start'});
    }));
    buildApplicationWorkspace(app,applicationFocus);
    renderDrilldownWorkspaces(test,op,pairs,scientificEvidence);
  }

  function scopeProblemMarkup(frames,scopeLabel){
    if(!SHOW_OPTIMIZATION_SOLUTIONS)return '';
    const groups=new Map();
    frames.forEach(frame=>(REPORT_DATA.solutions?.frame?.[frame.frame_key]||[]).slice(0,1).forEach(solution=>{
      // Merge only when both the concrete object and proposed intervention
      // agree. Category alone and a per-frame solution id are not identities.
      const identity=Object.entries(solution.evidence_identity||{}).filter(([key])=>!key.endsWith('_count')).sort(([a],[b])=>a.localeCompare(b));
      const key=JSON.stringify([identity.length?identity:solution.title,solution.root_causes,solution.recommendation_mode,(solution.actions||[]).map(a=>a.change),solution.code_changes||[]]);
      if(!groups.has(key))groups.set(key,{solution,frames:new Map()});
      groups.get(key).frames.set(frame.frame_key,frame);
    }));
    return [...groups.values()].sort((a,b)=>b.frames.size-a.frames.size).map((group,index)=>{
      const s=group.solution,cite=stepCitations(s),related=[...group.frames.values()],matched=related.filter(f=>f.baseline_match?.matched===true).length;
      const cases=[...new Set(related.map(f=>f.test_scene_name).filter(Boolean))],operations=[...new Set(related.map(f=>JSON.stringify([f.test_scene_name,f.atom_scene_operation])).filter(Boolean))];
      const objects=Object.entries(s.evidence_identity||{}).filter(([key,value])=>!key.endsWith('_count')&&typeof value==='string'&&value).map(([,value])=>value);
      const insufficient=s.recommendation_mode==='insufficient';
      const handlingLabel=s.recommendation_mode==='modify'?'统一优化手段':s.recommendation_mode==='verify'?'统一核查与处理':'当前状态';
      const handling=insufficient?'<p>当前证据不足以形成具体、可执行的优化建议。</p>':((s.actions||[]).map((a,i)=>`<p>第${i+1}步：${esc(a.change||'')}${cite(a)}</p>`).join('')||'<p>当前没有具体处理步骤。</p>');
      return `<details class="application-problem" ${index<3?'open':''}><summary><strong>${esc(s.title||'待处理问题')}</strong><span>${esc(scopeLabel)}内关联 ${related.length} 帧${scopeLabel==='应用'?`，涉及 ${cases.length} 个用例`:''}；${matched} 帧有差异结论，${related.length-matched} 帧为目标问题</span></summary><p><strong>有什么问题：</strong>${esc((s.root_causes||[]).join('；')||s.title)}${related.length>1?'在当前范围多帧出现':'；当前仅观察到一个样本'}。${scopeLabel!=='操作'?`集中在 ${esc(cases.join('、'))}，涉及 ${operations.length} 个用例内操作名称。`:''}</p><p><strong>为什么：</strong>${objects.length?`这些样本指向相同的具体对象或机制：${esc(objects.join('、'))}，且对应相同处理步骤。`:'这些样本的实际问题描述和处理步骤一致，详细机制仍以原始证据为准。'}匹配帧解释两帧差异；未匹配帧只证明目标问题，不能把全部关联帧当作新增丢帧。</p><div><strong>${handlingLabel}：</strong>${handling}${insufficient?'':codeChangesMarkup(s.code_changes,true)}</div><details><summary>查看 ${related.length} 个支撑样本与各自证据</summary>${related.map(f=>`<p>${esc(f.test_scene_name)} / ${esc(f.atom_scene_operation||'')} / ${esc(f.target?.function_name||f.frame_key)}：${esc((f.difference_results||[]).map(r=>r.evidence).filter(Boolean).join('；')||f.target?.root_cause||'暂无详细证据')}</p>`).join('')}</details></details>`;
    }).join('');
  }
  function organizeCapabilityCards(host){
    // Primary information stays visible. Only supporting samples/source detail
    // retain disclosure controls; do not change data or recommendation logic.
    host.querySelectorAll('details.application-problem, details.application-data').forEach(fold=>{
      const section=document.createElement('section');
      section.className=fold.className+' capability-section';
      const summary=fold.querySelector(':scope > summary');
      if(summary){const heading=document.createElement('h4');heading.innerHTML=summary.innerHTML;section.append(heading);}
      [...fold.childNodes].filter(n=>n!==summary).forEach(n=>section.append(n));
      fold.replaceWith(section);
    });
    const nodes=[...host.childNodes];let card=null;
    nodes.forEach(node=>{
      if(node.nodeType===3&&!node.textContent.trim())return;
      const heading=node.nodeType===1&&/^H[34]$/.test(node.tagName);
      const standalone=node.nodeType===1&&node.matches('.app-focus,.application-problems,.capability-section,.case-trial-evidence,.operation-evidence-timeline');
      if(standalone){node.classList.add('capability-card');card=null;return;}
      if(heading||!card){card=document.createElement('section');card.className='capability-card';host.insertBefore(card,node);}
      card.append(node);
    });
    host.classList.add('capability-layout');
  }
  function trialJankTable(rows){
    const trials=new Map();
    rows.forEach(p=>{
      const id=String(p.target.trial_id);
      if(!trials.has(id))trials.set(id,{baseline:0,target:0});
      const total=trials.get(id);
      total.baseline+=Number(p.baseline.jank_count||0);
      total.target+=Number(p.target.jank_count||0);
    });
    return `<h4>各次执行丢帧对比</h4><div class="table-wrap trial-delta-table"><table><thead><tr><th>测试用例ID</th><th>基线丢帧</th><th>目标丢帧</th><th>差值</th></tr></thead><tbody>${[...trials].map(([id,v])=>{const d=v.target-v.baseline;return `<tr><td>${esc(id)}</td><td>${v.baseline} 帧</td><td>${v.target} 帧</td><td class="${d>0?'worse':d<0?'better':'neutral'}">${d>0?'+':''}${d} 帧</td></tr>`;}).join('')}</tbody></table></div><p class="muted">统计当前用例已配对操作范围，按 test_scene_trial_id 汇总；差值为目标−基线，正数劣化，负数优化。</p>`;
  }
  function renderDrilldownWorkspaces(testHost,opHost,pairs,distributionView){
    const num=v=>Number(v||0),delta=p=>num(p.target.jank_count)-num(p.baseline.jank_count);
    const groups=new Map();
    pairs.forEach(p=>{const k=JSON.stringify([p.target.app_name,p.target.test_scene_name]);if(!groups.has(k))groups.set(k,[]);groups.get(k).push(p);});
    const allFrames=REPORT_DATA.frame?.items||[];
    const recommendations=(rows,exact)=>{
      const first=rows[0].target,keys=new Set(rows.flatMap(p=>(p.target.timeline?.points||[]).map(f=>f.frame_key)));
      const frames=allFrames.filter(f=>exact?keys.has(f.frame_key):f.app_name===first.app_name&&f.test_scene_name===first.test_scene_name);
      return scopeProblemMarkup(frames,exact?'操作':'用例')||'<p>当前范围没有通过帧标识关联的优化建议，暂不能给出具体修改办法。</p>';
    };
    const evidence=(rows,exact)=>{
      const t=rows[0].target;
      return (REPORT_DATA.cross_scope_mining?.insights||[]).filter(i=>{const k=i.drilldown_keys||{};return k.app_name===t.app_name&&k.test_scene_name===t.test_scene_name&&(!exact||(Number(k.operation_ordinal)===Number(t.operation_ordinal)&&(k.test_scene_trial_id==null||k.test_scene_trial_id===t.trial_id)));}).slice(0,5).map(i=>`<details class="application-problem"><summary>${esc(i.title)}</summary><p><strong>为什么关注：</strong>${esc(i.evidence_summary)} ${qualityBadge(i.data_quality)}</p><p><strong>优先检查：</strong>${esc(i.next_evidence_request?.reason||'暂无明确处理方向')}</p></details>`).join('');
    };
    const dataTable=rows=>`<div class="application-case-wrap"><table class="application-case-table"><thead><tr><th>执行次数标识</th><th>操作</th><th>丢帧 目标 / 基线</th><th>差值</th><th>超16.67ms帧 目标 / 基线</th></tr></thead><tbody>${rows.map(p=>`<tr><td>${esc(p.target.trial_id)}</td><td>第${esc(p.target.operation_ordinal)}步 ${esc(p.target.operation_name)}</td><td>${p.target.jank_count} / ${p.baseline.jank_count}</td><td>${delta(p)>0?'+':''}${delta(p)}</td><td>${p.target.pipeline_overrun_count} / ${p.baseline.pipeline_overrun_count}</td></tr>`).join('')}</tbody></table></div>`;
    const setup=(host,label,options,render)=>{
      host.innerHTML=`<div class="drilldown-controls"><label>应用<select class="drill-app" aria-label="${label}应用"></select></label><label>${label}<select class="drill-object" aria-label="${label}"></select></label></div><div class="drill-content"></div>`;
      const appSelect=host.querySelector('.drill-app'),objectSelect=host.querySelector('.drill-object'),content=host.querySelector('.drill-content');
      [...new Set(options.map(x=>x.app))].forEach(app=>appSelect.add(new Option(app,app)));
      const draw=()=>{const item=options[Number(objectSelect.value)];content.innerHTML=item?render(item):'<p>暂无数据</p>';if(item){const t=item.rows[0].target,scope=host===testHost?'test_case':'operation';const lenses=(REPORT_DATA.cross_scope_mining?.lenses_by_scope?.[scope]||[]).filter(l=>{const k=l.scope_key||[];return k[0]===t.app_name&&k[1]===t.test_scene_name&&(scope==='test_case'||(k[2]===t.trial_id&&Number(k[3])===Number(t.operation_ordinal)));});content.insertAdjacentHTML('beforeend',`<details class="application-data"><summary>当前${scope==='test_case'?'用例':'操作'}的系统指标详情</summary>${lensTables(lenses,'系统指标对比')}</details>`);organizeCapabilityCards(content);}};
      const update=()=>{objectSelect.replaceChildren();options.forEach((x,i)=>{if(x.app===appSelect.value)objectSelect.add(new Option(x.label,String(i)));});draw();};
      appSelect.addEventListener('change',update);objectSelect.addEventListener('change',draw);update();
    };
    setup(testHost,'用例',[...groups.values()].map(rows=>({app:rows[0].target.app_name,label:rows[0].target.test_scene_name,rows})),({rows,label})=>{
      const operations=[...new Set(rows.map(p=>p.target.operation_ordinal))].sort((a,b)=>Number(a)-Number(b)),trials=[...new Set(rows.map(p=>p.target.trial_id))];
      const values=operations.map(ord=>({ord,rows:rows.filter(p=>p.target.operation_ordinal===ord)}));
      const max=Math.max(1,...values.map(v=>Math.abs(v.rows.reduce((n,p)=>n+delta(p),0))));
      const chart=values.map(v=>{const d=v.rows.reduce((n,p)=>n+delta(p),0);return `<div class="app-delta-row"><span>第${esc(v.ord)}步 ${esc(v.rows[0].target.operation_name)}</span><div class="app-delta-track"><i class="${d>0?'worse':'better'}" style="width:${Math.abs(d)/max*50}%;${d>0?'left:50%':'right:50%'}"></i></div><strong>${d>0?'+':''}${d} 帧</strong></div>`;}).join('');
      const heat=trialJankTable(rows);
      const top=[...values].sort((a,b)=>b.rows.reduce((n,p)=>n+delta(p),0)-a.rows.reduce((n,p)=>n+delta(p),0))[0];
      return `<h3>${esc(label)}</h3><p>${trials.length} 次配对执行；${top?`丢帧增量最大的操作为第${esc(top.ord)}步“${esc(top.rows[0].target.operation_name)}”，差值 ${top.rows.reduce((n,p)=>n+delta(p),0)} 帧。`:''}</p><figure class="app-focus-chart"><figcaption>按操作顺序查看丢帧变化（左侧优化，右侧劣化）</figcaption>${chart}</figure>${heat}${globalThis.PerfSageOperationEvidence.renderTrials(rows)}<h4>实际原因与处理办法</h4>${recommendations(rows,false)}<h4>规律与排查证据</h4>${evidence(rows,false)}<details class="application-data"><summary>每次执行的数据详情</summary>${dataTable(rows)}</details>`;
    });
    if(REPORT_DATA.unified_scope_previews?.pages?.operation){
      const panel=opHost.closest('.panel');if(panel)panel.hidden=true;
      return;
    }
    setup(opHost,'操作与执行',pairs.map(p=>({app:p.target.app_name,label:`${p.target.test_scene_name} / 第${p.target.operation_ordinal}步 ${p.target.operation_name} / ${p.target.trial_id}`,rows:[p]})),({rows,label})=>{
      const p=rows[0],sides=[p.target,p.baseline];
      const runs=sides.map((s,i)=>`${i?'基线':'目标'}最长连续超16.67ms：${Math.max(0,...(s.consecutive_overrun_runs||[]).map(r=>r.length))} 帧`).join('；');
      return `<h3>${esc(label)}</h3><p>目标丢帧 ${p.target.jank_count}，基线 ${p.baseline.jank_count}，差值 ${delta(p)} 帧。${esc(runs)}。</p>${globalThis.PerfSageOperationEvidence.render(p)}<h4>异常证据与排查方向</h4>${evidence(rows,true)}<h4>主要原因与处理办法</h4>${recommendations(rows,true)}<details class="application-data"><summary>帧耗时分布：整体变化还是少数长尾</summary>${distributionView(p.target,p.baseline)}</details><details class="application-data"><summary>操作数据详情</summary>${dataTable(rows)}</details>`;
    });
  }
  function buildApplicationWorkspace(host,stats){
    const sections=[...host.querySelectorAll('.application-section')];
    const totals=name=>stats.filter(x=>x.name===name).reduce((a,x)=>({target:a.target+x.tj,baseline:a.baseline+x.bj}),{target:0,baseline:0});
    sections.sort((a,b)=>{const x=totals(a.dataset.appName),y=totals(b.dataset.appName);return (y.target-y.baseline)-(x.target-x.baseline);});
    const nav=document.createElement('nav');nav.className='application-nav';nav.setAttribute('aria-label','应用选择');
    nav.innerHTML='<label>查找应用<input type="search" placeholder="输入应用名" aria-label="查找应用"></label><select aria-label="应用变化筛选"><option value="all">全部应用</option><option value="worse">劣化</option><option value="better">优化</option><option value="same">持平</option></select><div class="application-nav-items"></div><p class="application-nav-empty" hidden>没有符合条件的应用</p>';
    const detail=document.createElement('div');detail.className='application-detail';
    const frames=REPORT_DATA.frame?.items||[];
    sections.forEach((section,index)=>{
      const name=section.dataset.appName,total=totals(name),delta=total.target-total.baseline;
      const button=document.createElement('button');button.type='button';button.dataset.name=name;button.dataset.direction=delta>0?'worse':delta<0?'better':'same';
      button.innerHTML=`<strong>${esc(name)}</strong><span>目标 ${total.target} / 基线 ${total.baseline}</span><b>${delta>0?'劣化 +'+delta:delta<0?'优化 '+delta:'持平'} 帧</b>`;
      button.addEventListener('click',()=>{sections.forEach(s=>s.hidden=s!==section);nav.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));});
      nav.querySelector('.application-nav-items').append(button);
      const problemHtml=scopeProblemMarkup(frames.filter(f=>f.app_name===name),'应用');
      section.querySelector('h3').insertAdjacentHTML('afterend',`<p class="application-verdict">目标丢帧 ${total.target}，基线 ${total.baseline}，${delta>0?'净增 '+delta:delta<0?'减少 '+(-delta):'数量持平'} 帧（当前可配对操作范围）。</p>`);
      const focus=section.querySelector('.app-focus');
      if(focus){
        focus.querySelectorAll('.app-focus-note').forEach(note=>note.remove());
        let chart=focus.querySelector('.app-focus-chart');
        if(!chart){focus.innerHTML='<figure class="app-focus-chart"><figcaption></figcaption></figure>';chart=focus.querySelector('figure');}
        if(chart)chart.querySelector('figcaption').innerHTML='<strong>哪些用例劣化，哪些用例优化</strong><span>条形长度表示丢帧变化幅度；左侧优化，右侧劣化。</span>';
        const rows=stats.filter(x=>x.name===name&&x.delta!==0).sort((a,b)=>b.delta-a.delta),max=Math.max(1,...rows.map(x=>Math.abs(x.delta)));
        if(chart){chart.querySelectorAll('.app-focus-bar').forEach(n=>n.remove());chart.insertAdjacentHTML('beforeend',rows.slice(0,8).map(x=>`<div class="app-delta-row"><span>${esc(x.scene)}</span><div class="app-delta-track"><i class="${x.delta>0?'worse':'better'}" style="width:${Math.abs(x.delta)/max*50}%;${x.delta>0?'left:50%':'right:50%'}"></i></div><strong>${x.delta>0?'+':''}${x.delta} 帧<small>${x.tj} / ${x.bj}</small></strong></div>`).join(''));}
        focus.insertAdjacentHTML('afterend',`<section class="application-problems"><h4>主要原因与处理办法</h4>${problemHtml||'<p>当前应用没有可关联的帧级优化建议；请在用例详情中查看已发现的统计异常及取证方向。</p>'}</section>`);
      }
      const table=section.querySelector('.application-case-wrap');if(table){const fold=document.createElement('details');fold.className='application-data';fold.innerHTML='<summary>用例数据详情</summary>';table.before(fold);fold.append(table);}
      organizeCapabilityCards(section);
      // Keep the application narrative explicit, independent of disclosure
      // conversion order: affected cases -> measured comparison -> advice.
      const caseFocus=section.querySelector('.app-focus');
      const advice=section.querySelector('.application-problems');
      if(caseFocus){
        const heading=caseFocus.querySelector('h4');
        if(heading)heading.textContent='哪些用例劣化最严重';
        section.prepend(caseFocus);
        const proof=document.createElement('section');proof.className='capability-card application-case-proof';
        const caseRows=stats.filter(x=>x.name===name).sort((a,b)=>b.delta-a.delta);
        proof.innerHTML=`<h4>用例版本对比：劣化的数据依据</h4><div class="table-wrap"><table class="application-case-table"><thead><tr><th>用例</th><th>基线丢帧</th><th>目标丢帧</th><th>差值</th><th>劣化执行次数</th></tr></thead><tbody>${caseRows.map(x=>`<tr><td>${esc(x.scene)}</td><td>${x.bj} 帧</td><td>${x.tj} 帧</td><td>${x.delta>0?'+':''}${x.delta} 帧</td><td>${x.worse} / ${x.trials}</td></tr>`).join('')}</tbody></table></div><p class="muted">当前已配对操作范围；丢帧增加证明统计劣化，不单独证明具体根因。</p>`;
        caseFocus.after(proof);
        if(advice)proof.after(advice);
      }
      section.hidden=index!==0;button.setAttribute('aria-pressed',String(index===0));detail.append(section);
    });
    host.replaceChildren(nav,detail);host.classList.add('application-workspace');
    const filter=()=>{const query=nav.querySelector('input').value.toLowerCase(),direction=nav.querySelector('select').value;let count=0;nav.querySelectorAll('button').forEach(b=>{b.hidden=!b.dataset.name.toLowerCase().includes(query)||(direction!=='all'&&direction!==b.dataset.direction);if(!b.hidden)count++;});nav.querySelector('.application-nav-empty').hidden=count>0;};
    nav.querySelector('input').addEventListener('input',filter);nav.querySelector('select').addEventListener('change',filter);
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded", renderSolutions);
  }else{
    renderSolutions();
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded", renderScientificOverview);
  }else{
    renderScientificOverview();
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded", renderOperationPages);
  }else{
    renderOperationPages();
  }

  // Cross-scope mining is a separate deterministic evidence layer.  It does
  // not replace formal jank statistics or pretend an OSS query is a solution.
  function crossScopeData(){ return REPORT_DATA.cross_scope_mining || {}; }
  function globalAttributionView(data,compact=false){
    if(!data||!Number(data.target_jank_frames||0))return '';
    const total=Number(data.target_jank_frames||0),explained=Number(data.explained_union_frames||0);
    const unexplained=Number(data.unexplained_frames||0);
    const ratio=Math.max(0,Math.min(100,Number(data.coverage_ratio||0)));
    const rows=(data.problems||[]).filter(row=>Number(row.target_affected_frames||0)>0)
      .sort((a,b)=>Number(b.target_affected_frames||0)-Number(a.target_affected_frames||0)||Number(b.typical_impact_ms||0)-Number(a.typical_impact_ms||0));
    const visible=compact?rows.slice(0,6):rows;
    const header='<th>核心问题</th><th>影响丢帧</th><th>典型影响时长</th>';
    const body=visible.map(row=>`<tr><td><strong>${esc(row.title)}</strong></td><td><strong>${esc(row.target_affected_frames)} 帧</strong></td><td>${Number(row.typical_impact_ms||0)>0?`${esc(row.typical_impact_ms)} ms`:'—'}</td></tr>`).join('');
    return `<section class="global-attribution">
      <div class="global-attribution-head"><div><span class="panel-kicker">全量验证结果</span><h2>全局问题归因</h2></div><strong>${esc(explained)}/${esc(total)} 帧已解释</strong></div>
      <div class="attribution-coverage"><div class="attribution-bar"><i style="width:${ratio}%"></i></div><div class="attribution-numbers"><span>已解释 <b>${esc(explained)}</b></span><span>未解释 <b>${esc(unexplained)}</b></span></div></div>
      ${visible.length?`<div class="matrix-wrap attribution-table"><table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table></div>`:'<div class="empty-state">尚未形成可全量验证的具体根因</div>'}
    </section>`;
  }
  function applicationPatternView(appName){
    const rows=(progressiveData().cross_frame_patterns||[])
      .filter(row=>row?.scope?.app_name===appName)
      .sort((a,b)=>Number(b?.impact?.affected_jank_frames||0)-Number(a?.impact?.affected_jank_frames||0));
    if(!rows.length)return '';
    const total=Math.max(1,Number(REPORT_DATA.overview?.application_distribution?.find(row=>row.app_name===appName)?.target_count||0));
    return `<section class="capability-card application-patterns"><h4>跨帧规律与影响范围</h4><div class="application-pattern-list">${rows.slice(0,8).map((row,index)=>{
      const affected=Number(row?.impact?.affected_jank_frames||row?.impact?.affected_frames||0);
      const ratio=Math.min(100,affected/total*100);
      return `<article class="application-pattern-row"><span class="priority-rank">${index+1}</span><div class="application-pattern-copy"><strong>${esc(row.title||'跨帧规律')}</strong><span>${esc(row.why||'')}</span></div><div class="application-pattern-impact"><strong>${esc(affected)} 帧</strong><span>${esc(row.reproduction?.label||'')}</span><i><b style="width:${ratio}%"></b></i></div></article>`;
    }).join('')}</div></section>`;
  }
  function applicationRootSummaries(){
    const version=REPORT_DATA.root_version_comparison?.rows;
    const cases=Array.isArray(version)&&version.length?version:REPORT_DATA.root_cause_evidence?.cases;
    const roots=Array.isArray(cases)?cases:(REPORT_DATA.overview?.core_issues||[]);
    if(applicationRootSummaries.input===roots)return applicationRootSummaries.index;
    const index=new Map();
    if(Array.isArray(cases)){
      cases.forEach((issue,issueIndex)=>{
        const comparative=cases===version;
        (comparative?issue.applications||[]:issue.application_distribution||[]).forEach(location=>{
          const app=location.app_name,count=comparative?(location.target_count??location.target_observed_count):location.observation_count;
          if(!app||!Number.isFinite(count)||count<=0)return;
          const places=(comparative?issue.operations||[]:issue.operation_distribution||[]).filter(row=>row.app_name===app&&(!comparative||Number(row.target_count??row.target_observed_count)>0)).map((row,locationIndex)=>({
            caseName:row.test_case_name,operation:row.operation_name,count:comparative?(row.target_count??row.target_observed_count):row.observation_count,locationIndex}));
          if(!index.has(app))index.set(app,[]);
          index.get(app).push({title:issue.title,count,partial:comparative&&!Number.isFinite(location.target_count),locations:places,issueIndex});
        });
      });
      index.forEach(rows=>rows.sort((a,b)=>b.count-a.count||a.issueIndex-b.issueIndex));
      applicationRootSummaries.input=roots;applicationRootSummaries.index=index;return index;
    }
    roots.forEach((issue,issueIndex)=>{
      const byApp=new Map();
      (issue.main_atom_operations||[]).forEach((location,locationIndex)=>{
        const app=location?.app_name,count=location?.affected_frames;
        if(!app||!Number.isFinite(count)||count<=0)return;
        if(!byApp.has(app))byApp.set(app,{title:issue.root_cause||issue.summary||'已保存问题',count:0,locations:[],issueIndex});
        const row=byApp.get(app);row.count+=count;
        row.locations.push({caseName:location.test_scene_name,operation:location.atom_scene_operation,count,locationIndex});
      });
      byApp.forEach((row,app)=>{if(!index.has(app))index.set(app,[]);index.get(app).push(row);});
    });
    index.forEach(rows=>rows.sort((a,b)=>b.count-a.count||a.issueIndex-b.issueIndex));
    applicationRootSummaries.input=roots;applicationRootSummaries.index=index;return index;
  }
  function applicationRootSummary(appName){
    const rows=applicationRootSummaries().get(appName)||[];
    if(!rows.length)return '';
    return `<p class="application-root-summary">已保存结果中，${rows.map(row=>{
      const places=[...row.locations].sort((a,b)=>b.count-a.count||a.locationIndex-b.locationIndex).slice(0,2)
        .filter(p=>p.caseName||p.operation).map(p=>`${[p.caseName,p.operation].filter(Boolean).join(' / ')}（${p.count} 帧）`);
      return `${esc(row.title)}涉及 ${row.partial?'至少 ':''}${esc(row.count)} 帧${places.length?`，见 ${places.map(esc).join('、')}`:''}`;
    }).join('；')}。</p>`;
  }
  function applicationFunctionRunning(appName){
    const data=REPORT_DATA.application_function_distribution?.[appName],rows=data?.rows||[];
    const value=x=>Number.isFinite(x)?displayNumber(x/1e6):'未测量';
    return `<section class="capability-card application-distribution"><h4>Top 帧函数 · 排他 Running 耗时对比</h4><p class="muted">排他 Running 中位数（不含子调用），按目标耗时降序展示 Top 20。</p>${rows.length?`<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr><th>线程角色</th><th>函数</th><th>目标中位数（ms）</th><th>基线中位数（ms）</th><th>差值（ms）</th><th>样本数（目标 / 基线）</th></tr></thead><tbody>${rows.map(row=>`<tr><td>${esc(row.thread_role)}</td><td>${esc(row.name)}</td><td>${value(row.target_ns)}</td><td>${value(row.baseline_ns)}</td><td>${value(row.delta_ns)}</td><td>${esc(row.target_samples)} / ${esc(row.baseline_samples)}</td></tr>`).join('')}</tbody></table></div><div class="core-issue-pager"><button class="pager-btn" type="button" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button class="pager-btn" type="button" data-resource-page="next">下一页</button></div></div>`:'<p class="muted">暂无函数排他 Running 测量。</p>'}${data?.omitted?`<p class="muted">其余 ${esc(data.omitted)} 项未在 Top 20 中展开。</p>`:''}</section>`;
  }
  function applicationSpecialJank(appName){
    const rows=REPORT_DATA.application_special_jank?.[appName]||[],names={cold:'冷启动期间丢帧',warm:'温启动期间丢帧',hot:'热启动期间丢帧',first_frame:'首帧',click_frame:'点击帧',scroll_frame:'滑动帧',background_frame:'后台帧'};
    if(!rows.length)return '';
    const value=x=>Number.isFinite(x)?esc(x):'未记录';
    return `<section class="capability-card"><h4>特殊帧丢帧分布</h4>${rows.length?`<div class="table-wrap"><table class="data-table"><thead><tr><th>场景</th><th>目标</th><th>基线</th><th>差值</th></tr></thead><tbody>${rows.map(row=>`<tr><td>${names[row.frame_type||row.startup_type]||esc(row.frame_type||row.startup_type)}</td><td>${value(row.target_count)}</td><td>${value(row.baseline_count)}</td><td>${value(row.delta)}</td></tr>`).join('')}</tbody></table></div>`:'<p class="muted">暂无特殊帧类型数据。</p>'}<p class="muted">帧类型可重叠。</p></section>`;
  }
  function applicationDistributions(appName){
    const roots=(REPORT_DATA.root_cause_evidence?.cases||[]).flatMap(item=>(item.application_distribution||[]).filter(row=>row.app_name===appName).map(row=>({...row,root_title:item.title}))).sort((a,b)=>(b.observation_count||0)-(a.observation_count||0));
    const operations=(REPORT_DATA.application_operation_distribution||[]).filter(row=>row.app_name===appName);
    const panel=(heading,headers,values)=>`<section class="capability-card application-distribution"><h4>${heading}</h4>${values.length?`<div class="resource-table"><div class="table-wrap"><table class="data-table"><thead><tr>${headers.map(label=>`<th>${esc(label)}</th>`).join('')}</tr></thead><tbody>${values.map(row=>`<tr>${row.map(value=>`<td>${esc(value??'未记录')}</td>`).join('')}</tr>`).join('')}</tbody></table></div><div class="core-issue-pager"><button class="pager-btn" type="button" data-resource-page="previous">上一页</button><span data-resource-page-status></span><button class="pager-btn" type="button" data-resource-page="next">下一页</button></div></div>`:'<p class="muted">当前没有可明确归属的统计。</p>'}</section>`;
    const versionRoots=(REPORT_DATA.root_version_comparison?.rows||[]).flatMap(item=>(item.applications||[])
      .filter(row=>row.app_name===appName).map(row=>({...row,root_title:item.title})));
    const observed=(row,side)=>Number.isFinite(row[side+'_count'])?row[side+'_count']:
      Number(row[side+'_observed_count'])>0?'≥'+row[side+'_observed_count']:
      row.comparison_status==='unmatched_trace_local_object'?'对象未对应':'未测量';
    const compared=(REPORT_DATA.application_operation_comparison||[]).filter(row=>row.business_identity?.application_name===appName);
    return (versionRoots.length?panel('根因分布',['根因','目标','基线','差值'],versionRoots.map(row=>[
      row.root_title,observed(row,'target'),observed(row,'baseline'),Number.isFinite(row.delta)?row.delta:'不可比较'])):
      panel('根因分布',['根因','关联目标帧观测','Trace来源'],roots.map(row=>[row.root_title,row.observation_count,row.source_count])))+
      (compared.length?panel('目标丢帧操作分布',['用例','步骤','操作','目标丢帧','基线丢帧'],compared.map(row=>[
        row.business_identity.test_case_name,row.business_identity.operation_index,row.business_identity.operation_name,
        row.target_execution_count?row.target_anomaly_frames:'未测量',row.baseline_execution_count?row.baseline_anomaly_frames:'未测量'])):
        panel('操作分布',['用例','步骤','操作','关联目标帧观测','Trace来源'],operations.map(row=>[row.test_case_name,row.operation_index,row.operation_name,row.observation_count,row.source_count])));

  }
  function applicationVersionSummary(appName,distribution){
    const target=distribution?.target_count,baseline=distribution?.baseline_count;
    const parts=[];
    if(REPORT_DATA.report_layout?.has_baseline===true&&Number.isFinite(target)&&Number.isFinite(baseline)){
      const delta=target-baseline;
      parts.push(delta===0?`丢帧与基线持平（${target} 帧）`:`丢帧由基线 ${baseline} 帧${delta>0?'增至':'降至'} ${target} 帧（${delta>0?'增加':'减少'} ${Math.abs(delta)} 帧）`);
    }
    const roots=(REPORT_DATA.root_version_comparison?.rows||[]).flatMap(root=>(root.applications||[])
      .filter(row=>row.app_name===appName).map(row=>({...row,title:root.title})));
    const increases=roots.filter(row=>Number.isFinite(row.delta)&&row.delta>0).sort((a,b)=>b.delta-a.delta);
    const decreases=roots.filter(row=>Number.isFinite(row.delta)&&row.delta<0).sort((a,b)=>a.delta-b.delta);
    if(increases.length)parts.push('增加主要集中于'+increases.slice(0,3).map(row=>`${row.title}（+${row.delta} 帧）`).join('、'));
    if(decreases.length)parts.push('减少主要见于'+decreases.slice(0,3).map(row=>`${row.title}（${row.delta} 帧）`).join('、'));
    if(roots.some(row=>!Number.isFinite(row.delta)))parts.push('部分根因的双侧统计待确认');
    const specialNames={cold:'冷启动',warm:'温启动',hot:'热启动',first_frame:'首帧',click_frame:'点击帧',scroll_frame:'滑动帧',background_frame:'后台帧'};
    const special=(REPORT_DATA.application_special_jank?.[appName]||[]).filter(row=>Number.isFinite(row.delta)&&row.delta!==0)
      .sort((a,b)=>Math.abs(b.delta)-Math.abs(a.delta));
    if(special.length)parts.push('特殊帧变化：'+special.slice(0,2).map(row=>`${specialNames[row.frame_type||row.startup_type]||row.frame_type||row.startup_type}丢帧由 ${row.baseline_count} 帧变为 ${row.target_count} 帧（${row.delta>0?'+':''}${row.delta}）`).join('、'));

    return parts.length?`<p class="application-version-summary">${parts.map(esc).join('；')}。</p>`:'';
  }
  function applicationSummaryView(appName,distribution){
    const target=distribution?.target_count,baseline=distribution?.baseline_count;
    const hasBaseline=REPORT_DATA.report_layout?.has_baseline===true&&Number.isFinite(baseline);
    const delta=hasBaseline&&Number.isFinite(target)?target-baseline:null;
    const validation=(progressiveData().analysis_coverage?.frame_diagnosis_by_application||{})[appName];
    const count=value=>Number.isFinite(value)?esc(value):'未记录';
    return `<section class="capability-card application-summary-card"><div><span class="panel-kicker">应用结论</span><h3>${esc(appName)}</h3><div class="application-summary-metrics"><span>目标<strong>${count(target)}</strong></span>${hasBaseline?`<span>基线<strong>${count(baseline)}</strong></span><span>差值<strong>${delta==null?'未记录':esc(delta)}</strong></span>`:''}${validation?`<span>帧内已定位<strong>${count(validation.explained_target_frames)}</strong></span><span>原因未明<strong>${count(validation.unexplained_target_frames)}</strong></span>`:''}</div>${applicationVersionSummary(appName,distribution)}${applicationRootSummary(appName)}</div></section>`;
  }
  function qualityBadge(status){
    const labels={valid:"可用",suspect:"可疑",invalid:"隔离",not_evaluated:"未评估"};
    return `<span class="quality-badge quality-${esc(status||"not_evaluated")}">${esc(labels[status]||status||"未评估")}</span>`;
  }
  function crossInsightCard(item){
    const request=item.next_evidence_request||{};
    const effect=item.effect||{};
    const pairs=Object.entries(effect).filter(([k,v])=>typeof v!=="object").slice(0,4)
      .map(([k,v])=>`<span>${esc(k)}：<strong>${esc(v)}</strong></span>`).join("");
    return `<article class="cross-insight-card">
      <div class="cross-card-head"><div><span class="cross-algorithm">${esc(item.algorithm||"洞察")}</span><h3>${esc(item.title||"系统洞察")}</h3></div>${qualityBadge(item.data_quality)}</div>
      <p>${esc(item.evidence_summary||"")}</p>
      <div class="cross-stats"><span>影响丢帧 <strong>${esc(item.expected_affected_frames??0)}</strong> 帧</span>${pairs}</div>
      ${request.fact_type?`<details class="cross-request"><summary>下一步确定性取证：${esc(request.fact_type)}</summary><p>${esc(request.reason||"")}</p><p>代表帧：${esc(request.trace_path||"-")} / ${esc(request.thread_id??"-")}；时间窗 ${esc(request.start_time??"-")}–${esc(request.end_time??"-")} μs。</p></details>`:""}
    </article>`;
  }
  function featuredCrossInsights(rows,limit=8){
    const sorted=[...(rows||[])].sort((a,b)=>Number(b.expected_affected_frames||0)-Number(a.expected_affected_frames||0));
    const output=[],seen=new Set();
    sorted.forEach(item=>{if(!seen.has(item.algorithm)&&output.length<limit){seen.add(item.algorithm);output.push(item);}});
    sorted.forEach(item=>{if(!output.includes(item)&&output.length<limit)output.push(item);});
    return output;
  }
  function priorityInsightChart(rows,title,limit=6){
    const sorted=featuredCrossInsights(rows,(rows||[]).length);
    const selected=[],seen=new Set();
    sorted.forEach(item=>{const keys=item.drilldown_keys||{},request=item.next_evidence_request||{};const identity=[item.algorithm,keys.app_name,keys.test_scene_name,keys.operation_ordinal,request.reason].join("\u0000");if(!seen.has(identity)&&selected.length<limit){seen.add(identity);selected.push(item);}});
    if(!selected.length)return '<div class="empty-state">当前没有满足门槛的跨层级洞察</div>';
    const max=Math.max(1,...selected.map(x=>Number(x.expected_affected_frames||0)));
    return `<section class="priority-insight-chart"><div class="priority-chart-heading"><h3>${esc(title)}</h3><span>优先呈现不同类型的重点问题；展开查看对比证据与排查对象。</span></div>${selected.map((item,index)=>{
      const request=item.next_evidence_request||{}, width=Math.max(3,Number(item.expected_affected_frames||0)/max*100);
      const keys=item.drilldown_keys||{}, location=[keys.app_name,keys.test_scene_name,keys.operation_ordinal!=null?`第${keys.operation_ordinal}步`:""].filter(Boolean).join(" / ");
      return `<details class="priority-insight-row" ${index===0?'open':''}><summary><div class="priority-rank">${index+1}</div><div class="priority-copy"><strong>${esc(item.title||"系统洞察")}</strong><span>${esc(location||"版本范围")}</span></div><div class="priority-bar"><i style="width:${width}%"></i></div><div class="priority-impact"><strong>${esc(item.expected_affected_frames??0)}</strong><span>关联帧</span></div>${qualityBadge(item.data_quality)}</summary><div class="priority-detail">${insightEvidenceView(item)}<p><strong>问题要点：</strong>${esc(item.evidence_summary||"")}</p>${request.reason?`<div class="insight-action"><strong>优先检查：</strong>${esc(request.reason)}</div>`:""}</div></details>`;
    }).join("")}</section>`;
  }
  function insightEvidenceView(item){
    const e=item.effect||{},s=item.sample_size||{};
    const bars=(title,values,unit,note)=>{
      const valid=values.filter(v=>Number.isFinite(v[1]));
      if(!valid.length)return '';
      const max=Math.max(1,...valid.map(v=>v[1]));
      return `<figure class="insight-evidence"><figcaption>${esc(title)}</figcaption>${valid.map(([label,value,role])=>`<div class="insight-evidence-bar"><span>${esc(label)}</span><div><i class="${role}" style="width:${Math.max(0,value/max*100)}%"></i></div><strong>${esc(Number(value.toFixed(2)))}${esc(unit)}</strong></div>`).join('')}<p>${esc(note)}</p></figure>`;
    };
    if(item.algorithm==='paired_regression')return bars('同一操作多次测试的结果',[
      ['劣化',s.regressed_trial_count,'target'],['优化',s.improved_trial_count,'baseline'],
      ['持平',Number.isFinite(s.paired_trial_count)?s.paired_trial_count-(s.regressed_trial_count||0)-(s.improved_trial_count||0):undefined,'neutral']
    ],'次',`统计单位是目标与基线配对的操作执行；典型中位帧耗时差 ${Number(e.median_delta_ms||0).toFixed(2)}ms。`);
    if(item.algorithm==='robust_outlier')return bars('异常帧与同组通常水平',[
      ['当前异常帧',e.function_cost_ms,'target'],['同组中位数',e.median_ms,'baseline']
    ],'ms',`同组 ${s.comparable_frame_count??'-'} 帧；依据中位数与离散程度识别异常，不等于已确认根因。`);
    if(item.algorithm==='sequence_break')return bars(e.signal==='gpu_not_submitted'?'连续未送显区段对比':'连续超出16.67ms区段对比',[
      ['目标最长连续',e.target_run_length,'target'],['基线最长连续',e.baseline_run_length,'baseline']
    ],'帧','比较操作内最长连续区段；这项统计不改变丢帧数量，也不表示两个区段逐帧对齐。');
    if(item.algorithm==='signal_lift')return bars('送显状态与丢帧率的关联',[
      [`未送显（${e.support_count??'-'}帧）`,Number.isFinite(e.jank_rate_with_signal)?e.jank_rate_with_signal*100:undefined,'target'],
      [`已送显（${e.control_count??'-'}帧）`,Number.isFinite(e.jank_rate_without_signal)?e.jank_rate_without_signal*100:undefined,'baseline']
    ],'%',`两组丢帧率相差 ${Number(e.lift||0).toFixed(2)} 倍；仅表示关联，须结合阻塞、生命周期和测试状态判断原因。`);
    return '';
  }
  function scopeLabel(key){return Array.isArray(key)&&key.length?key.join(" / "):"版本范围";}
  function lensLabel(name){
    return {gpu_submission:"送显",lifecycle:"生命周期",io_file:"IO文件",caller:"Caller",compute_supply:"运行供给",blocking_threads:"阻塞线程",high_load_threads:"高负载线程",frame_func_info:"函数信息"}[name]||name||"-";
  }
  function lensItemLabel(lens,name){
    if(lens==="gpu_submission")return {gpu_submitted:"送显",gpu_not_submitted:"未送显"}[name]||name||"-";
    if(lens==="compute_supply"&&name==="mean_supply")return "平均供给";
    return name||"-";
  }
  function lensUnit(name){
    return {gpu_submission:"帧数",lifecycle:"累计时长 ms",io_file:"出现次数",caller:"出现帧数",compute_supply:"平均供给（1=单大核满供给）",blocking_threads:"累计阻塞 ms",high_load_threads:"等效大核 ms",frame_func_info:"运行时长 ms"}[name]||"数值";
  }
  function lensBaselineAvailable(item){
    return REPORT_DATA.report_layout?.has_baseline===true && Number(item?.baseline_coverage?.available_count)>0;
  }
  function lensCoverage(side){
    return Number.isFinite(side?.available_count)&&Number.isFinite(side?.total_count)?`${side.available_count}/${side.total_count}`:'未记录';
  }
  function lensValue(value,available=true){return available&&Number.isFinite(value)?displayNumber(value):'未取得';}
  // UI-only pages retain references to saved rows and materialize at most 20 rows.
  function lensPageState(){
    if(!lensPageState.value)lensPageState.value={next:0,tables:new Map(),document:null};
    return lensPageState.value;
  }
  function lensPageMarkup(id,state){
    const pages=Math.max(1,Math.ceil(state.rows.length/20));state.page=Math.min(state.page,pages-1);
    const body=state.rows.slice(state.page*20,state.page*20+20).map(state.renderRow).join('');
    return `<div class="matrix-wrap"><table><thead><tr>${state.headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${body}</tbody></table></div><nav class="core-issue-pager" aria-label="表格分页"><span>共 ${state.rows.length} 项 · 第 ${state.page+1} / ${pages} 页</span>${pages>1?`<button class="pager-btn" data-lens-page="${id}" data-page="${state.page-1}" ${state.page===0?'disabled':''}>上一页</button><button class="pager-btn" data-lens-page="${id}" data-page="${state.page+1}" ${state.page===pages-1?'disabled':''}>下一页</button>`:''}</nav>`;
  }
  function lensPagedTable(headers,rows,renderRow){
    const registry=lensPageState(),id=`lens-table-${++registry.next}`;
    registry.tables.set(id,{headers,rows,renderRow,page:0});
    if(registry.document!==document){
      document.addEventListener('click',event=>{
        const button=event.target?.closest?.('[data-lens-page]');if(!button||button.disabled)return;
        const state=registry.tables.get(button.dataset.lensPage),host=document.getElementById(button.dataset.lensPage);
        if(!state||!host)return;const page=Number(button.dataset.page);
        if(!Number.isInteger(page)||page<0||page>=Math.ceil(state.rows.length/20))return;
        state.page=page;host.innerHTML=lensPageMarkup(button.dataset.lensPage,state);
      });registry.document=document;
    }
    return `<div id="${id}" data-lens-table>${lensPageMarkup(id,registry.tables.get(id))}</div>`;
  }
  function resetLensPages(root){
    root?.querySelectorAll('[data-lens-table]').forEach(host=>{const state=lensPageState().tables.get(host.id);if(state){state.page=0;host.innerHTML=lensPageMarkup(host.id,state);}});
  }
  function pruneLensPages(){
    lensPageState().tables.forEach((_,id)=>{if(!document.getElementById(id))lensPageState().tables.delete(id);});
  }
  function detailComparisonTable(item){
    const rows=item.comparison_rows||[],total=Number(item.comparison_total_count||rows.length),unit=lensUnit(item.lens),baseline=lensBaselineAvailable(item);
    if(!rows.length)return '<span class="lens-no-detail">未保存可展示明细</span>';
    const headers=['对象','目标版本',...(baseline?['基线版本','差值']:[]),'单位'];
    return `<details class="lens-detail"><summary>查看明细（已保存 ${rows.length}/${total} 项）</summary>${lensPagedTable(headers,rows,row=>`<tr><td>${esc(lensItemLabel(item.lens,row.item))}</td><td>${esc(lensValue(row.target_value,Number(item.target_coverage?.available_count)>0))}</td>${baseline?`<td>${esc(lensValue(row.baseline_value))}</td><td>${esc(lensValue(row.delta,Number(item.target_coverage?.available_count)>0))}</td>`:''}<td>${esc(unit)}</td></tr>`)}</details>`;
  }
  function isLensRegression(lens,row){
    const delta=Number(row?.delta||0),name=String(row?.item||"");
    if(!delta)return false;
    if(lens==="gpu_submission")return name==="gpu_not_submitted"?delta>0:name==="gpu_submitted"?delta<0:false;
    if(lens==="compute_supply")return delta<0;
    if(lens==="lifecycle")return delta>0;
    return delta>0;
  }
  function lensHighlights(items){
    const lines=[];
    for(const item of items){
      const target=Number(item.target_coverage?.available_count)>0,baseline=lensBaselineAvailable(item);
      if(!target)continue;
      const changes=baseline?(item.changes||[]).filter(row=>Number.isFinite(row.delta)&&row.delta!==0):[];
      const facts=changes.length?changes:(baseline?[]:(item.comparison_rows||[]).filter(row=>Number.isFinite(row.target_value)));
      for(const row of facts.slice(0,1)){
        const object=lensItemLabel(item.lens,row.item),unit=lensUnit(item.lens);
        lines.push(`${lensLabel(item.lens)}：${object}${baseline?`较基线${row.delta>0?'增加':'减少'} ${displayNumber(Math.abs(row.delta))}`:`本次记录 ${displayNumber(row.target_value)}`} ${unit}（目标覆盖 ${lensCoverage(item.target_coverage)}${baseline?`，基线覆盖 ${lensCoverage(item.baseline_coverage)}`:''}）`);
      }
      if(lines.length>=3)break;
    }
    return lines.length?`<div class="application-resource-highlights"><strong>重点发现</strong><ul>${lines.map(line=>`<li>${esc(line)}</li>`).join('')}</ul></div>`:'';
  }
  function lensTables(rows,title,summaryOnly=false,context={}){
    if(!rows?.length)return '';
    const groups=new Map();
    rows.forEach(item=>{const key=item.lens||'unknown';if(!groups.has(key))groups.set(key,[]);groups.get(key).push(item);});
    const tables=[...groups.entries()].map(([lens,items])=>{
      let tableRows=[];
      items.forEach(item=>{const changed=new Set((item.changes||[]).map(row=>String(row.item)));let details=item.comparison_rows||[];
        if(summaryOnly)details=details.filter(row=>lensBaselineAvailable(item)&&changed.has(String(row.item))&&isLensRegression(lens,row));
        details.forEach(row=>tableRows.push({item,row}));});
      if(summaryOnly)tableRows=tableRows.sort((a,b)=>Math.abs(Number(b.row.delta||0))-Math.abs(Number(a.row.delta||0))).slice(0,5);
      if(!tableRows.length)return '';
      const baseline=items.some(lensBaselineAvailable),hideScope=Boolean(context.appName)&&items.every(item=>item.scope==='application'&&item.scope_key?.length===1&&item.scope_key[0]===context.appName);
      const headers=[...(!hideScope?[summaryOnly?'劣化应用 / 用例':'范围']:[]),'对象','目标版本',...(baseline?['基线版本','差值']:[]),'单位',baseline?'目标/基线覆盖':'目标覆盖'];
      const render=({item,row})=>{const t=Number(item.target_coverage?.available_count)>0,b=lensBaselineAvailable(item);return `<tr>${hideScope?'':`<td>${esc(scopeLabel(item.scope_key))}</td>`}<td>${esc(lensItemLabel(lens,row.item))}</td><td>${esc(lensValue(row.target_value,t))}</td>${baseline?`<td>${esc(lensValue(row.baseline_value,b))}</td><td>${esc(lensValue(row.delta,t&&b))}</td>`:''}<td>${esc(lensUnit(lens))}</td><td>${esc(lensCoverage(item.target_coverage))}${baseline?` / ${b?esc(lensCoverage(item.baseline_coverage)):'未取得'}`:''}</td></tr>`;};
      const table=context.appName?lensPagedTable(headers,tableRows,render):`<div class="matrix-wrap"><table><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${tableRows.map(render).join('')}</tbody></table></div>`;
      return `<article class="lens-perspective-table"><h4>${esc(lensLabel(lens))}</h4>${table}</article>`;
    }).join('');
    return tables?`<section class="lens-tables"><div class="priority-chart-heading"><h3>${esc(title)}</h3></div>${context.appName?`<details class="application-data system-details" open><summary>系统指标明细</summary><div class="lens-table-stack">${tables}</div></details>`:tables}</section>`:'';
  }
  function lensCard(item){
    const baseline=lensBaselineAvailable(item),target=Number(item.target_coverage?.available_count)>0;
    const changes=(baseline?item.changes||[]:item.comparison_rows||[]).slice(0,5);
    return `<article class="lens-card"><div class="lens-head"><strong>${esc(lensLabel(item.lens))}</strong><span>${esc(item.statistical_unit||'')}</span></div><p>${esc(item.conclusion||'')}</p><div class="lens-coverage">目标覆盖 ${esc(lensCoverage(item.target_coverage))}${baseline?` · 基线覆盖 ${esc(lensCoverage(item.baseline_coverage))}`:''}</div>${changes.length?`<ul class="lens-change-list">${changes.map(c=>`<li><span>${esc(lensItemLabel(item.lens,c.item))}</span><strong>${esc(lensValue(c.target_value,target))}${baseline?` / ${esc(lensValue(c.baseline_value))}（差值 ${esc(lensValue(c.delta,target))}）`:''}</strong></li>`).join('')}</ul>`:''}</article>`;
  }
  function crossFrameInsightList(item){
    const key=String(item?.frame_key||"");
    const rows=crossScopeData().frame_insights?.[key]||[];
    if(!rows.length)return "";
    return `<section class="cross-frame-group"><div class="frame-solution-group-title">跨层级规律证据</div>${rows.map(crossInsightCard).join("")}</section>`;
  }
  function renderCrossScope(){
    const data=crossScopeData();
    if(!Object.keys(data).length)return;
    const quality=data.quality_gate||{}, summary=quality.summary||{}, insights=data.insights||[], lenses=data.lenses_by_scope||{}, attribution=data.global_attribution||{};
    const overview=document.getElementById("crossScopeOverview");
    if(overview){
      overview.innerHTML=`${globalAttributionView(attribution,true)}${insights.length?priorityInsightChart(insights,"优先排查方向与关注要点"):''}${lensTables(lenses.test_case||[],"整机关键指标对比",true)}`;
    }
    const root=document.getElementById("crossScopeRootCause");
    if(root){
      const rootLenses=(lenses.version||[]).filter(x=>["io_file","caller","compute_supply","blocking_threads","high_load_threads","frame_func_info"].includes(x.lens));
      const panel=root.closest('.panel');if(panel)panel.hidden=!rootLenses.length;
      root.innerHTML=rootLenses.length?`<div class="analysis-summary"><h2>系统机制差异</h2><p>覆盖不足时只展示事实可用性，不把未提取基线当作0。</p></div>${lensTables(rootLenses,"根因相关系统指标对比")}`:'';
    }
    const app=document.getElementById("crossScopeApplication");
    if(app){
      const evidenceGroups=new Map();
      (lenses.application||[]).forEach(item=>{const name=item.scope_key?.[0]||'未知应用';if(!evidenceGroups.has(name))evidenceGroups.set(name,[]);evidenceGroups.get(name).push(item);});
      const distribution=new Map((REPORT_DATA.overview?.application_distribution||[]).map(row=>[row.app_name,row]));
      const patternApplications=(progressiveData().cross_frame_patterns||[]).map(row=>row?.scope?.app_name).filter(Boolean);
      const names=[...new Set([...distribution.keys(),...evidenceGroups.keys(),...patternApplications,...(REPORT_DATA.root_cause_evidence?.scope_views?.application||[]).map(row=>row.app_name).filter(Boolean)])];
      const workspace=names.length?`<div class="application-workspace cross-application-workspace"><nav class="application-nav" aria-label="应用选择"><label>查找应用<input type="search" placeholder="输入应用名" aria-label="查找应用"></label><div class="application-nav-items">${names.map((name,index)=>{const row=distribution.get(name)||{};return `<button type="button" data-name="${esc(name)}" aria-pressed="${index===0}"><strong>${esc(name)}</strong><span>丢帧 ${esc(row.target_count??0)} 帧</span></button>`;}).join('')}</div><p class="application-nav-empty" hidden>没有符合条件的应用</p></nav><div class="application-detail">${names.map((name,index)=>{const row=distribution.get(name)||{};return `<article class="application-section capability-layout" data-app-name="${esc(name)}" ${index?'hidden':''}>${applicationSummaryView(name,row)}${applicationDistributions(name)}<section class="capability-card">${REPORT_DATA.application_resource_previews?.[name]||'<h4>应用帧样本资源对比</h4><p class="muted">暂无资源样本。</p>'}</section>${applicationSpecialJank(name)}${applicationFunctionRunning(name)}<section class="capability-card" data-root-evidence-app="${esc(name)}"></section>${applicationPatternView(name)}${(evidenceGroups.get(name)||[]).some(x=>(x.comparison_rows||[]).length)?`<section class="capability-card application-system-proof"><h4>系统资源与绘帧规律</h4>${lensHighlights(evidenceGroups.get(name)||[])}${lensTables(evidenceGroups.get(name)||[],'系统指标详情',false,{appName:name})}</section>`:''}</article>`;}).join('')}</div></div>`:'';
      app.innerHTML=workspace||'<div class="empty-state">当前没有可识别的应用级数据</div>';
      globalThis.PerfSageResourceTables?.mount(app);
      const nav=app.querySelector('.application-nav');
      if(nav){
        const sections=[...app.querySelectorAll('.application-section')],buttons=[...nav.querySelectorAll('button[data-name]')];
        const select=name=>{sections.forEach(section=>{section.hidden=section.dataset.appName!==name;if(!section.hidden)resetLensPages(section);});buttons.forEach(button=>button.setAttribute('aria-pressed',String(button.dataset.name===name)));};
        buttons.forEach(button=>button.addEventListener('click',()=>select(button.dataset.name)));
        const input=nav.querySelector('input');
        input.addEventListener('input',()=>{const query=input.value.trim().toLowerCase();let first=null,count=0;buttons.forEach(button=>{button.hidden=!button.dataset.name.toLowerCase().includes(query);if(!button.hidden){first=first||button;count++;}});nav.querySelector('.application-nav-empty').hidden=count>0;if(first&&!buttons.some(button=>!button.hidden&&button.getAttribute('aria-pressed')==='true'))select(first.dataset.name);});
      }
    }
    pruneLensPages();
    globalThis.CodraxRootCauseEvidence?.mountApplications(document,REPORT_DATA.root_cause_evidence);
    const test=document.getElementById("crossScopeTestCase");
    if(test)test.innerHTML=`<div class="analysis-summary"><h2>用例级系统视角</h2><p>用于对照不同trial与生命周期、送显、系统资源信号。</p></div>${lensTables(lenses.test_case||[],"用例关键指标对比")}`;
    const op=document.getElementById("crossScopeOperation");
    if(op)op.innerHTML=`<div class="analysis-summary"><h2>操作级系统视角</h2><p>与操作时序、分布和候选取证请求共同使用。</p></div>${priorityInsightChart(insights.filter(x=>x.scope==="operation"),"操作级优先级")}${lensTables(lenses.operation||[],"操作关键指标对比")}`;
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded", renderCrossScope);
  }else{
    renderCrossScope();
  }

  function progressiveData(){return REPORT_DATA.progressive_diagnosis||{};}
  function progressiveStatus(value){
    return {confirmed:"根因已确认",suspected:"证据支持的问题",observation:"异常观察"}[value]||"待复核";
  }
  function progressiveCard(item){
    const impact=item.impact||{},reproduction=item.reproduction||{},scope=item.scope||{};
    const location=[scope.app_name,scope.test_scene_name,scope.atom_scene_operation].filter(Boolean).join(" / ");
    const count=Number(impact.affected_samples??impact.affected_jank_frames??impact.affected_frames??0),unknown=Number(impact.unknown_jank_frames||0);
    const active=Object.prototype.hasOwnProperty.call(impact,'verified_frame_count');
    const unified=progressiveData().mode==='unified';
    const benefit=impact.expected_benefit_samples??impact.expected_benefit_frames,unit=impact.unit_label||'帧';
    const impactText=unified?`影响 ${count} ${unit}；预期收益 ${benefit===null||benefit===undefined?'尚无法估算':benefit+' '+unit}`:(active?`特征命中 ${impact.verified_frame_count} 帧（丢帧 ${count}）；未命中 ${impact.negative_frame_count}，未检查/无法判断 ${impact.unknown_frame_count}`:(impact.exact?`准确命中 ${count} 个丢帧`:`当前命中 ${count} 个丢帧，${unknown} 个无法判断`));
    const comparison=item.comparison||{},target=comparison.target||{},baseline=comparison.baseline||{};
    const compact=value=>value===null||value===undefined?'—':Number(value).toFixed(2).replace(/\.00$/,'');
    const comparisonLine=comparison.method_label?`<div class="progressive-comparison"><span>${esc(comparison.method_label)}</span><span>执行 ${esc(target.execution_count??'—')} / ${esc(baseline.execution_count??'—')}</span><span>中位数 ${esc(compact(target.median))} / ${esc(compact(baseline.median))}</span><span>IQR ${esc(compact(target.q1))}～${esc(compact(target.q3))} / ${esc(compact(baseline.q1))}～${esc(compact(baseline.q3))}</span></div>`:'';
    return `<article class="progressive-case">
      <header><div><span class="progressive-status ${esc(item.status||'observation')}">${esc(active&&item.status==='confirmed'?'特征差异已验证':progressiveStatus(item.status))}</span><h3>${esc(item.title||'跨帧异常')}</h3></div><strong>${esc(impactText)}</strong></header>
      ${location?`<div class="progressive-scope">${esc(location)} · ${esc(reproduction.label||'')}</div>`:''}
      ${comparisonLine}
      <div class="progressive-loop"><section><span>问题</span><p>${esc(item.what||'')}</p></section><section><span>依据</span><p>${esc(item.why||'')}</p></section>${SHOW_OPTIMIZATION_SOLUTIONS&&item.action?`<section><span>处理办法</span><p>${esc(item.action)}</p></section>`:''}</div>
    </article>`;
  }
  function progressiveList(rows,title,description){
    if(!rows.length)return '';
    return `<div class="progressive-heading"><h2>${esc(title)}</h2><p>${esc(description)}</p></div><div class="progressive-list">${rows.map(progressiveCard).join('')}</div>`;
  }
  function progressiveGrouped(rows,level,title,description){
    const groups=new Map();
    rows.forEach(row=>{
      const scope=row.scope||{};
      const parts=level==='application'?[scope.app_name]:level==='test_case'?[scope.app_name,scope.test_scene_name]:[scope.app_name,scope.test_scene_name,scope.atom_scene_operation||`第${scope.operation_ordinal??'-'}步`];
      const key=parts.filter(Boolean).join(' / ')||'未识别范围';
      if(!groups.has(key))groups.set(key,[]);groups.get(key).push(row);
    });
    return `<div class="progressive-heading"><h2>${esc(title)}</h2><p>${esc(description)}</p></div><div class="progressive-scope-stack">${[...groups.entries()].map(([label,items])=>`<section class="progressive-scope-block"><div class="progressive-scope-head"><h3>${esc(label)}</h3><span>${esc(items.length)} 项</span></div><div class="progressive-list">${items.slice(0,6).map(progressiveCard).join('')}</div>${items.length>6?`<p class="progressive-more">其余 ${esc(items.length-6)} 项已保留在结构化结果中，按影响范围继续下钻。</p>`:''}</section>`).join('')}</div>`;
  }
  function renderProgressiveDiagnosis(){
    const data=progressiveData(),rows=data.issue_cases||[];
    if(!rows.length)return;
    const summary=data.summary||{};
    const overviewDescription=data.mode==='unified'?`分析 ${Number(summary.case_count||0)} 个用例范围，输出 ${Number(summary.problem_count||0)} 个有证据的问题；仅在缺少证据时保留观察线索。`:(data.mode==='active'?'由代表帧取证后核查相同特征；未验证范围单独计数，特征差异不等同于已证明的根因。':(summary.target_jank_count!==undefined)
      ? `全量检查 ${Number(summary.target_jank_count||0)} 个目标丢帧，当前规律覆盖 ${Number(summary.explained_jank_count||0)} 个，仍有 ${Number(summary.unresolved_jank_count||0)} 个未被这些规律解释。`
      : '按当前数据确认度、影响丢帧数和复现范围排序。');
    const show=(panelId,rootId,selected,title,description,level)=>{
      const panel=document.getElementById(panelId),root=document.getElementById(rootId);
      if(!panel||!root||!selected.length)return;
      panel.hidden=false;root.innerHTML=level?progressiveGrouped(selected,level,title,description):progressiveList(selected,title,description);
    };
    const views=data.scope_views||{};
    show('progressiveOverviewPanel','progressiveOverview',(views.overview||rows).slice(0,6),'跨帧与历史问题',overviewDescription);
    show('progressiveRootCausePanel','progressiveRootCause',views.root_cause||rows,'已取证的问题','同一问题按实际函数、线程和机制归并，并按影响范围排序。');
    const fullPages=REPORT_DATA.unified_scope_previews?.pages||{};
    if(!fullPages.application)show('progressiveApplicationPanel','progressiveApplication',views.application||rows.filter(row=>row.scope?.app_name),'应用级跨帧问题','汇总同一应用内共同出现的特征，并列出涉及用例。','application');
    if(!fullPages['test-case'])show('progressiveTestCasePanel','progressiveTestCase',views.test_case||rows.filter(row=>row.scope?.test_scene_name),'用例级跨帧问题','展示该用例内已取证的特征和逐帧验证范围。','test_case');
    if(!fullPages.operation)show('progressiveOperationPanel','progressiveOperation',views.operation||rows.filter(row=>row.scope?.operation_ordinal!==undefined&&row.scope?.operation_ordinal!==null),'操作级跨帧问题','仅展示属于该操作的特征命中、证据和处理方向。','operation');
  }
  if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",renderProgressiveDiagnosis);else renderProgressiveDiagnosis();

  function mountUnifiedScopeDashboard(hostId, pageKey){
    const payload=REPORT_DATA.unified_scope_previews||{},body=payload.pages?.[pageKey];
    const host=document.getElementById(hostId);
    if(!host||!body)return;
    host.hidden=false;
    const root=host.shadowRoot||host.attachShadow({mode:'open'});
    root.innerHTML=`<style>${payload.styles||''}
      :host{display:block}.scope-shell{display:grid;grid-template-columns:230px minmax(0,1fr);gap:22px;align-items:start}
      .scope-shell.directory-hidden{grid-template-columns:32px minmax(0,1fr);gap:10px}
      .directory-heading{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px}
      .scope-directory .directory-heading strong{margin:0}
      .directory-toggle{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;padding:4px;border:0;border-radius:5px;background:transparent;color:#64748b;cursor:pointer;flex-shrink:0}
      .directory-toggle:hover{background:#edf2f7;color:#334155}.directory-toggle:focus-visible{outline:2px solid #477ac0;outline-offset:2px}
      .directory-toggle svg{width:18px;height:18px}
      .scope-shell.directory-hidden .scope-directory{padding:0;border:0;background:transparent;overflow:visible}
      .scope-shell.directory-hidden .directory-heading{margin:0}.scope-shell.directory-hidden .directory-heading strong,.scope-shell.directory-hidden .scope-directory>ul{display:none}
      main{max-width:none;margin:0;padding:0}.scope-directory{position:sticky;top:82px;max-height:calc(100vh - 105px);overflow:auto;background:#fff;border:1px solid #dfe5ec;border-radius:10px;padding:14px}
      .scope-directory strong{display:block;margin-bottom:10px}.scope-directory ul{list-style:none;margin:0;padding:0}.scope-directory ul ul{padding-left:12px;border-left:1px solid #e2e8f0;margin:4px 0 10px}
      .scope-directory a{display:block;padding:5px 7px;text-decoration:none;border-radius:4px;line-height:1.45}.scope-directory a,.scope-directory a:visited{color:inherit}.scope-directory a:hover{background:#f1f5f9}
      .scope-directory details{margin:5px 0}.scope-directory summary{cursor:pointer;color:#64748b}.scope-directory summary a{display:inline;padding:2px}
      [id]{scroll-margin-top:100px}.problem-detail-row>td:first-child{max-width:none;padding-top:0;background:#fafbfd}
      .problem-detail-row table{min-width:620px;font-size:12px}.problem-detail-row th,.problem-detail-row td{padding:8px 12px}
      .problem-focus{border-left:4px solid #477ac0;padding:14px 20px;background:#f5f8fc;margin:20px 0}.problem-focus p{margin:10px 0}.problem-focus span{color:#526176;font-size:13px}
      .evidence-details{margin-top:10px}.evidence-details summary{color:#2456a6;cursor:pointer;font-size:12px}.evidence-details div{margin-top:8px;padding:10px;background:#f5f7fa;font-size:12px;line-height:1.8}
      [hidden]{display:none!important}.scope-filters{display:flex;align-items:center;gap:20px;flex-wrap:wrap;padding:16px 20px;margin:0 0 20px;background:#fff;border:1px solid #dfe5ec;border-radius:10px}.scope-filters label{display:flex;align-items:center;gap:10px}.scope-filters select{padding:8px;max-width:100%;border:1px solid #cbd5e1;border-radius:6px;font:inherit}
      @media(max-width:900px){.scope-shell{grid-template-columns:1fr}.scope-directory{position:static;max-height:none}}
    </style><div class="scope-shell"><aside id="scope-directory" class="scope-directory"><div class="directory-heading"><strong>本页目录</strong><button type="button" class="directory-toggle" title="收起目录" aria-label="收起目录" aria-expanded="true" aria-controls="scope-directory-items"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/><path class="directory-chevron" d="m16 9-3 3 3 3"/></svg></button></div><ul id="scope-directory-items"></ul></aside><main>${body}</main></div>`;

    globalThis.PerfSageResourceTables?.mount(root);
    globalThis.PerfSageFrameTimeline?.mount(root);
    const directoryToggle=root.querySelector('.directory-toggle');
    directoryToggle.addEventListener('click',()=>{
      const collapsed=root.querySelector('.scope-shell').classList.toggle('directory-hidden');
      const label=collapsed?'展开目录':'收起目录';
      directoryToggle.title=label;
      directoryToggle.setAttribute('aria-label',label);
      directoryToggle.setAttribute('aria-expanded',String(!collapsed));
      directoryToggle.querySelector('.directory-chevron').setAttribute('d',collapsed?'m13 9 3 3-3 3':'m16 9-3 3 3 3');
    });

    const app=root.querySelector('#application-filter'),testcase=root.querySelector('#case-filter');
    const cards=[...root.querySelectorAll('article[data-app]')],charts=[...root.querySelectorAll('[data-ranking-app]')];
    const distributions=[...root.querySelectorAll('[data-operation-case-distribution]')];
    const refresh=()=>{
      const selectedCase=testcase?.value||'';let visible=0;
      cards.forEach(card=>{card.hidden=!((!app?.value||card.dataset.app===app.value)&&(!selectedCase||card.dataset.case===selectedCase));if(!card.hidden)visible++;});
      charts.forEach(chart=>chart.hidden=chart.dataset.rankingApp!==(app?.value||'')||chart.dataset.rankingCase!==selectedCase);
      distributions.forEach(section=>section.hidden=!selectedCase||section.dataset.distributionApp!==(app?.value||'')||section.dataset.distributionCase!==selectedCase);
      const status=root.querySelector('#filter-status');if(status)status.textContent=`当前展示 ${visible} 个分析范围`;
      buildDirectory();
    };
    const changeApp=()=>{
      if(testcase){const names=[...new Set(cards.filter(card=>!app?.value||card.dataset.app===app.value).map(card=>card.dataset.case))];testcase.replaceChildren(new Option('全部用例',''));names.forEach(name=>testcase.add(new Option(name,name)));testcase.value=app?.value&&names.length?names[0]:'';}
      refresh();
    };
    app?.addEventListener('change',changeApp);testcase?.addEventListener('change',refresh);

    const directory=root.querySelector('.scope-directory ul'),main=root.querySelector('main');
    // Native document anchors cannot locate nodes inside this Shadow DOM.
    // Reveal collapsed findings before jumping to their evidence.
    root.addEventListener('click',event=>{
      const link=event.target.closest('a[href^="#"]');
      if(!link)return;
      let id;try{id=decodeURIComponent(link.getAttribute('href').slice(1));}catch(_){return;}
      const target=root.getElementById(id);
      if(!target||!main.contains(target))return;
      event.preventDefault();
      for(let parent=target.parentElement;parent;parent=parent.parentElement){
        if(parent.tagName==='DETAILS')parent.open=true;
      }
      target.scrollIntoView({behavior:'smooth',block:'start'});
    });
    const directoryExpanded=new Map();
    [...main.querySelectorAll('article, section.overview')].forEach((section,index)=>{
      section.id=section.id||`${pageKey}-card-${index}`;
    });
    function tocLink(label,id,className){const li=document.createElement('li'),a=document.createElement('a');a.textContent=label;a.href='#'+id;a.className=className;li.append(a);return li;}
    function tocBranch(label,id,className,children,defaultOpen){
      if(!children.children.length)return tocLink(label,id,className);
      const item=document.createElement('li'),details=document.createElement('details'),summary=document.createElement('summary');
      details.open=directoryExpanded.has(id)?directoryExpanded.get(id):defaultOpen;
      summary.append(tocLink(label,id,className).children[0]);
      details.addEventListener('toggle',()=>{
        if(details.isConnected)directoryExpanded.set(id,details.open);
      });
      details.append(summary,children);item.append(details);return item;
    }
    function buildDirectory(){
      directory.replaceChildren();
      [...main.querySelectorAll('article:not([hidden]), section.overview:not([hidden])')].forEach((section,index)=>{
        section.id=section.id||`${pageKey}-card-${index}`;
        const heading=section.querySelector('h2');
        const label=section.hasAttribute('data-toc-tail')
          ? [app?.value===section.dataset.app?'':section.dataset.app,
             testcase?.value===section.dataset.case?'':section.dataset.case,
             section.dataset.tocTail].filter(Boolean).join(' / ')
          : heading?.textContent||'数据概览';
        const children=document.createElement('ul');
        let group=null,problems=document.createElement('ul');
        const finishGroup=()=>{if(group)children.append(tocBranch(group.textContent,group.id,'toc-section',problems,false));};
        [...section.querySelectorAll('h3,[data-problem-title]')].filter(node=>!node.closest('[hidden]')).forEach((node,childIndex)=>{
          node.id=node.id||`${section.id}-item-${childIndex}`;
          if(node.hasAttribute('data-problem-title')){
            (group?problems:children).append(tocLink(node.dataset.problemTitle||node.textContent,node.id,'toc-problem'));
          }else{finishGroup();group=node;problems=document.createElement('ul');}
        });
        finishGroup();directory.append(tocBranch(label,section.id,'toc-card',children,true));
      });
    }
    changeApp();buildDirectory();
  }
  function renderUnifiedScopeDashboards(){
    mountUnifiedScopeDashboard('unifiedApplicationDashboard','application');
    mountUnifiedScopeDashboard('unifiedTestCaseDashboard','test-case');
    mountUnifiedScopeDashboard('unifiedOperationDashboard','operation');
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',renderUnifiedScopeDashboards);else renderUnifiedScopeDashboards();

})();
