(() => {
  const esc = v => String(v ?? "")
    .replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;")
    .replaceAll('"',"&quot;").replaceAll("'","&#039;");
  const uniq = values => [...new Set(values.filter(v => v !== null && v !== undefined && String(v).trim() !== ""))]
    .sort((a,b)=>String(a).localeCompare(String(b),"zh-CN"));
  const setOptions = (el, values, current) => {
    if (!el) return;
    el.innerHTML = '<option value="">全部</option>' + values.map(v => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
    if (values.map(String).includes(String(current))) el.value = current;
  };

  // Page navigation
  const tabs = document.querySelectorAll("[data-page-target]");
  const pages = document.querySelectorAll(".report-page");
  function showPage(name) {
    pages.forEach(p => p.classList.toggle("active", p.id === `page-${name}`));
    tabs.forEach(t => t.classList.toggle("active", t.dataset.pageTarget === name));
    if (history.replaceState) history.replaceState(null, "", `#${name}`);
  }
  tabs.forEach(t => t.addEventListener("click", () => showPage(t.dataset.pageTarget)));
  const initial = location.hash.replace("#","") || "overview";
  if (["overview","frame"].includes(initial)) showPage(initial);

  // Overview
  const ov = REPORT_DATA.overview || {};
  function renderComparisonChart(containerId, rows, labelKey) {
    const container = document.getElementById(containerId);
    if (!container) return;
    if (!rows?.length) {
      container.innerHTML = '<div class="empty-row">暂无数据</div>';
      return;
    }
    const maxValue = Math.max(1, ...rows.map(x => Math.max(Number(x.target_count||0), Number(x.baseline_count||0))));
    container.innerHTML = rows.slice(0,10).map(row => {
      const t = Number(row.target_count||0), b = Number(row.baseline_count||0);
      return `<div class="chart-row">
        <div class="chart-label" title="${esc(row[labelKey])}">${esc(row[labelKey])}</div>
        <div class="chart-bars">
          <div class="bar-line"><span class="bar-caption">目标</span><div class="bar-track"><div class="bar target" style="width:${Math.min(100,t/maxValue*100)}%"></div></div></div>
          <div class="bar-line"><span class="bar-caption">基线</span><div class="bar-track"><div class="bar baseline" style="width:${Math.min(100,b/maxValue*100)}%"></div></div></div>
        </div>
        <div class="chart-values"><strong>${t}</strong> / ${b}</div>
      </div>`;
    }).join("");
  }
  renderSingleRootCauseChart();
  renderComparisonChart("applicationChart", ov.application_distribution || [], "app_name");

  const ovRows = ov.pivot_rows || [];
  const ova=document.getElementById("ovFilterApplication"),ovc=document.getElementById("ovFilterTestCase"),
        ovo=document.getElementById("ovFilterAtomicOperation"),ovr=document.getElementById("ovFilterRootCause"),
        ovs=document.getElementById("ovSearch"),ovBody=document.getElementById("pivotTableBody"),
        ovCount=document.getElementById("pivotRowCount");
  let ovSortKey="affected_frames", ovSortDesc=true;

  function cascadeOverview(){
    if(!ova) return;
    const a=ova.value,c=ovc.value,o=ovo.value,r=ovr.value;
    setOptions(ova,uniq(ovRows.map(x=>x.app_name)),a);
    let rows=ovRows.filter(x=>!ova.value||x.app_name===ova.value);
    setOptions(ovc,uniq(rows.map(x=>x.test_scene_name)),c);
    rows=rows.filter(x=>!ovc.value||x.test_scene_name===ovc.value);
    setOptions(ovo,uniq(rows.map(x=>x.atom_scene_operation)),o);
    rows=rows.filter(x=>!ovo.value||x.atom_scene_operation===ovo.value);
    setOptions(ovr,uniq(rows.map(x=>x.root_cause)),r);
  }
  function renderOverviewTable(){
    if(!ovBody) return;
    const q=(ovs.value||"").trim().toLowerCase();
    const rows=ovRows.filter(row=>{
      if(ova.value&&row.app_name!==ova.value)return false;
      if(ovc.value&&row.test_scene_name!==ovc.value)return false;
      if(ovo.value&&row.atom_scene_operation!==ovo.value)return false;
      if(ovr.value&&row.root_cause!==ovr.value)return false;
      if(q&&!([row.app_name,row.test_scene_name,row.atom_scene_operation,row.root_cause].join(" ").toLowerCase().includes(q)))return false;
      return true;
    }).sort((a,b)=>{
      const cmp=Number(a[ovSortKey]||0)-Number(b[ovSortKey]||0);
      return ovSortDesc?-cmp:cmp;
    });
    ovCount.textContent=rows.length;
    ovBody.innerHTML=rows.length?rows.map(r=>`<tr>
      <td>${esc(r.app_name)}</td><td>${esc(r.test_scene_name)}</td><td>${esc(r.atom_scene_operation)}</td><td>${esc(r.root_cause)}</td>
      <td class="numeric">${Number(r.affected_frames||0)}</td><td class="numeric">${Number(r.total_frame_ratio||0).toFixed(1)}%</td>
    </tr>`).join(""):'<tr><td colspan="6" class="empty-row">当前筛选条件下暂无数据</td></tr>';
  }
  [ova,ovc,ovo,ovr].filter(Boolean).forEach(el=>el.addEventListener("change",()=>{cascadeOverview();renderOverviewTable()}));
  if(ovs) ovs.addEventListener("input",renderOverviewTable);
  document.querySelectorAll("#page-overview .sortable").forEach(th=>th.addEventListener("click",()=>{
    const k=th.dataset.sort;
    if(ovSortKey===k) ovSortDesc=!ovSortDesc; else {ovSortKey=k;ovSortDesc=true;}
    renderOverviewTable();
  }));
  cascadeOverview(); renderOverviewTable();

  // Frame page
  const frame=(REPORT_DATA.frame||{}),items=frame.items||[];
  const fra=document.getElementById("frFilterApplication"),frc=document.getElementById("frFilterTestCase"),
        fro=document.getElementById("frFilterAtomicOperation"),frr=document.getElementById("frFilterRootCause"),
        frm=document.getElementById("frFilterMatchStatus"),frb=document.getElementById("frFilterBaselineStatus"),frs=document.getElementById("frSearch"),
        frsort=document.getElementById("frameSort"),frlist=document.getElementById("frameList"),
        frcount=document.getElementById("frameResultCount");

  function cascadeFrame(){
    if(!fra) return;
    const a=fra.value,c=frc.value,o=fro.value,r=frr.value;
    setOptions(fra,uniq(items.map(x=>x.app_name)),a);
    let rows=items.filter(x=>!fra.value||x.app_name===fra.value);
    setOptions(frc,uniq(rows.map(x=>x.test_scene_name)),c);
    rows=rows.filter(x=>!frc.value||x.test_scene_name===frc.value);
    setOptions(fro,uniq(rows.map(x=>x.atom_scene_operation)),o);
    rows=rows.filter(x=>!fro.value||x.atom_scene_operation===fro.value);
    setOptions(frr,uniq(rows.map(x=>x.target?.root_cause)),r);
  }
  function durationDiff(i){
    if(!i.baseline_match?.matched||!i.baseline) return -Infinity;
    const t=Number(i.target?.frame_duration_ms),b=Number(i.baseline?.frame_duration_ms);
    return Number.isFinite(t)&&Number.isFinite(b)?t-b:-Infinity;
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



function versionPanel(kind,data,title,showAnalysisFields){
    const baselineStatus = kind === "baseline" ? (data?.frame_status || "") : "";
    let statusBadge = "";
    if (kind === "baseline" && baselineStatus) {
      statusBadge = baselineStatus === "jank"
        ? '<span class="baseline-state baseline-state-jank">基线丢帧</span>'
        : '<span class="baseline-state baseline-state-normal">基线未丢帧</span>';
    }

    const metricRows = Array.isArray(data?.metrics) ? data.metrics : [];

    return `<article class="version-panel ${kind}">
      <div class="version-panel-header">
        <div class="version-title-wrap"><strong>${esc(title)}</strong>${statusBadge}</div>
        <div class="version-panel-trace-action">
          ${traceOpenButton(data)}
        </div>
      </div>
      <div class="version-panel-content">
        <div class="kv-grid">
          ${kv("帧时长",data?.frame_duration_ms!=null?data.frame_duration_ms+" ms":"")}
          ${kv("匹配原因",data?.match_reason)}
        </div>

        ${metricRows.length ? `<div class="side-metrics">
          ${metricRows.map(m=>`<div class="side-metric-row ${m.degraded ? "side-metric-degraded" : ""}">
            <span>${esc(m.name)}</span>
            <div class="side-metric-value-wrap">
              <strong>${esc(m.value)}${esc(m.unit||"")}</strong>
              ${m.degraded ? '<span class="degrade-badge">劣化</span>' : ""}
            </div>
          </div>`).join("")}
        </div>` : ""}

        ${showAnalysisFields && data?.root_cause?`<div class="root-cause-box">
          <div class="kv-label">Root Cause</div>
          <div class="value">${esc(data.root_cause)}</div>
        </div>`:""}

        ${showAnalysisFields && data?.evidence?`<div class="evidence-box">
          <details open><summary>证据</summary>
          <div class="evidence-content">${esc(data.evidence)}</div></details>
        </div>`:""}
      </div>
    
        ${schedulerStateList(data.scheduler_states || [])}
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




  
  
  function analysisResultList(results, title){
    const rows=(Array.isArray(results)?results:[]).slice(0,3);
    if(!rows.length)return "";
    return `<div class="analysis-result-group">
      <div class="analysis-result-group-title">${esc(title)}</div>
      <div class="analysis-result-list">
        ${rows.map((r,idx)=>`<article class="analysis-result-item">
          <div class="analysis-result-index">${idx+1}</div>
          <div class="analysis-result-body">
            <div class="analysis-result-root">${esc(r.root_cause||"待确认")}</div>
            ${r.evidence?`<div class="analysis-result-evidence">${esc(r.evidence)}</div>`:""}
          </div>
        </article>`).join("")}
      </div>
    </div>`;
  }

  function solutionCardMarkup(s,index){
    const gain=s.optimizable_ms||{};
    const solved=s.fully_solved_frames||{};
    const actions=(s.actions||[]).slice(0,3).map(a=>`<li>${esc(a.change||"")}</li>`).join("");
    const causes=(s.root_causes||[]).map(x=>`<span class="solution-badge">${esc(x)}</span>`).join("");
    const references=referenceMarkup(s.reference_materials);
    return `<article class="solution-card">
      <div class="solution-card-head"><div><h3>#${index+1} ${esc(s.title||"优化建议")}</h3><div>${esc(s.mechanism||"")}</div></div></div>
      <div class="solution-badges">${causes}</div>
      <div class="solution-metrics">
        <div class="solution-metric">影响范围<strong>${esc(s.affected_frames||0)} 帧</strong></div>
        <div class="solution-metric">预计可优化<strong>${esc(gain.low??"-")}～${esc(gain.high??"-")} ms</strong></div>
        <div class="solution-metric">预计完全解决<strong>${esc(solved.low??0)}～${esc(solved.high??0)} 帧</strong></div>
      </div>
      <ol class="solution-actions">${actions}</ol>
      ${references}
    </article>`;
  }

  function referenceMarkup(materials){
    const items=(materials||[]).slice(0,8);
    if(!items.length)return "";
    const rows=items.map(item=>{
      const href=String(item.url||"");
      const source=href.startsWith("https://")?`<a href="${esc(href)}" target="_blank" rel="noreferrer">${esc(item.title||"参考资料")}</a>`:esc(item.title||"参考资料");
      const detail=[item.kind==="aosp_source"?"Android 16 源码":item.note, ...(item.symbols||[]), ...(item.lines||[]).map(line=>"L"+line)].filter(Boolean).join(" · ");
      return `<li>${source}${detail?`<span>${esc(detail)}</span>`:""}</li>`;
    }).join("");
    return `<details class="solution-references"><summary>参考依据（文档 / Android 16 源码）</summary><ul>${rows}</ul></details>`;
  }

  function frameSolutionList(item){
    const frameKey=String(item?.frame_key||item?.target?.frame_key||"");
    if(!frameKey)return "";
    const rows=[...(REPORT_DATA?.solutions?.frame?.[frameKey]||[])].sort(
      (a,b)=>Number(b.affected_frames||0)-Number(a.affected_frames||0)
    ).slice(0,1);
    if(!rows.length)return "";
    return `<section class="frame-solution-group">
      <div class="frame-solution-group-title">优化建议</div>
      <div class="frame-solution-list">${rows.map(s=>{
        const gain=s.optimizable_ms||{};
        const references=referenceMarkup(s.reference_materials);
        return `<article class="frame-suggestion-card">
          <div class="frame-suggestion-copy">
            <h3>${esc(s.title||"优化建议")}</h3>
            ${s.mechanism?`<p>${esc(s.mechanism)}</p>`:""}
          </div>
          <div class="frame-suggestion-gain">
            <span>预计优化时长</span>
            <strong>${esc(gain.low??"-")}～${esc(gain.high??"-")} ms</strong>
          </div>
          ${references}
        </article>`;
      }).join("")}</div>
    </section>`;
  }

  function functionNameFromFrameKey(frameKey){
    const value=String(frameKey||"");
    const separator=value.indexOf("::");
    return separator>=0?value.slice(separator+2):value;
  }

  function frameDisplayName(item,index){
    return item?.target?.function_name||functionNameFromFrameKey(item?.frame_key)||"#"+((index??0)+1);
  }


  function traceOpenButton(frameData){
    const traceUrl = frameData?.trace_url || "";
    if(!traceUrl) return "";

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

function frameCard(i,idx){
    const matched=Boolean(i?.baseline_match?.matched);
    const score=i?.baseline_match?.score;

    const badge=matched
      ? `<span class="status-badge status-matched">已匹配${score!=null?` · ${(Number(score)*100).toFixed(1)}%`:""}</span>`
      : `<span class="status-badge status-unmatched">未匹配基线</span>`;

    return `<article class="frame-card">
      <div class="frame-header">
        <div>
          <div class="frame-title">
            <h2>Frame ${esc(frameDisplayName(i,idx))}</h2>
            ${badge}
          </div>
          <div class="context-line">
            ${esc(i.app_name||"未知应用")} · ${esc(i.test_scene_name||"未知测试用例")} · ${esc(i.atom_scene_operation||"未知原子操作")}
          </div>
        </div>
      </div>

      <div class="frame-body">
        <div class="compare-grid">
          ${versionPanel("target",i.target||{},"目标版本",!matched)}
          ${matched && i.baseline
            ? versionPanel("baseline",i.baseline,"基线版本",false)
            : unmatchedPanel(i.baseline_match)}
        </div>

        ${matched
          ? analysisResultList(i.difference_results||[],"差异分析")
          : analysisResultList(i.target?.analysis_results||[],"单帧分析")}
        ${frameSolutionList(i)}
      </div>
    </article>`;
  }




  function renderFrames(){
    if(!frlist)return;
    const q=(frs.value||"").trim().toLowerCase();
    const rows=items.filter(i=>{
      if(q && !getFrameSearchText(i).includes(q)) return false;
      if(fra.value&&i.app_name!==fra.value)return false;
      if(frc.value&&i.test_scene_name!==frc.value)return false;
      if(fro.value&&i.atom_scene_operation!==fro.value)return false;
      if(frr.value&&getFrameRootCauses(i).join("、")!==frr.value)return false;
      if(frm.value==="matched"&&!i.baseline_match?.matched)return false;
      if(frm.value==="unmatched"&&i.baseline_match?.matched)return false;
      if(frb.value){
        if(!i.baseline_match?.matched || !i.baseline) return false;
        if(i.baseline.frame_status !== frb.value) return false;
      }
      return true;
    }).sort((a,b)=>{
      if(frsort.value==="target_duration_desc")return Number(b.target?.frame_duration_ms||-Infinity)-Number(a.target?.frame_duration_ms||-Infinity);
      if(frsort.value==="match_score_desc")return Number(b.baseline_match?.score||-Infinity)-Number(a.baseline_match?.score||-Infinity);
      return durationDiff(b)-durationDiff(a);
    });
    frcount.textContent=rows.length;
    frlist.innerHTML=rows.length?rows.map(frameCard).join(""):'<div class="empty-state">当前筛选条件下暂无帧数据</div>';
    bindTraceOpenButtons(document);

  }
  [fra,frc,fro,frr].filter(Boolean).forEach(el=>el.addEventListener("change",()=>{cascadeFrame();renderFrames()}));
  if(frm)frm.addEventListener("change",renderFrames);
  if(frb)frb.addEventListener("change",renderFrames);
  if(frs)frs.addEventListener("input",renderFrames);
  if(frsort)frsort.addEventListener("change",renderFrames);
  cascadeFrame(); renderFrames();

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
        ...(i.representative_frame_keys||[])
      ].join(" ").toLowerCase();
      return txt.includes(search);
    });

    list.innerHTML=filtered.map(i=>`
      <article class="issue-card">
        <div class="issue-card-main">
          <div class="issue-title-row">
            <div>
              <div class="issue-path">${esc(i.app_name)} / ${esc(i.test_scene_name)} / ${esc(i.atom_scene_operation)}</div>
              <div class="issue-title">${esc(i.root_cause)}</div>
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
            <span>${esc(i.evidence_summary||"-")}</span>
          </div>

          <div class="issue-frames">
            ${(i.representative_frame_keys||[]).map(f=>`<button class="frame-chip" type="button" data-frame-key="${esc(f)}">${esc(functionNameFromFrameKey(f))}</button>`).join("")}
          </div>
        </div>

        <div class="issue-actions">
          <button class="issue-copy-btn" type="button" data-issue-id="${esc(i.issue_id)}">复制问题</button>
        </div>
      </article>
    `).join("") || `<div class="empty-state">没有符合条件的问题</div>`;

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
        const frameKey=btn.dataset.frameKey;
        const tab=document.querySelector('[data-tab="frame"]');
        if(tab)tab.click();
        const searchBox=document.getElementById("frSearch");
        if(searchBox){
          searchBox.value=frameKey;
          searchBox.dispatchEvent(new Event("input",{bubbles:true}));
        }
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

  function renderSingleRootCauseChart(){
    const el=document.getElementById("rootCauseChart");
    if(!el)return;
    const rows=(REPORT_DATA?.overview?.root_cause_distribution||[]).slice()
      .sort((a,b)=>(b.affected_frames||0)-(a.affected_frames||0));
    const max=Math.max(1,...rows.map(x=>Number(x.affected_frames||0)));
    el.innerHTML=rows.map(r=>`
      <div class="single-dist-row">
        <div class="single-dist-label">${esc(r.root_cause||"")}</div>
        <div class="single-dist-track">
          <div class="single-dist-fill" style="width:${Math.max(2,(Number(r.affected_frames||0)/max)*100)}%"></div>
        </div>
        <div class="single-dist-value">${esc(r.affected_frames||0)}帧 · ${esc(r.total_frame_ratio??0)}%</div>
      </div>
    `).join("");
  }
  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded",renderSingleRootCauseChart);
  }else{
    renderSingleRootCauseChart();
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
    document.addEventListener("DOMContentLoaded",()=>{initIssueList();renderSingleRootCauseChart();});
  }else{
    initIssueList();renderSingleRootCauseChart();
  }

  function getFrameRootCauses(item){
    if(item?.baseline_match?.matched){
      return (item.difference_results||[]).slice(0,3).map(x=>x.root_cause).filter(Boolean);
    }
    return (item?.target?.analysis_results||[]).slice(0,3).map(x=>x.root_cause).filter(Boolean);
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
        const frameTab=document.querySelector('[data-page-target="frame"]');
        if(frameTab)frameTab.click();

        const rootSelect=document.getElementById("frFilterRootCause");
        if(rootSelect){
          const exists=[...rootSelect.options].some(o=>o.value===root);
          if(exists){
            rootSelect.value=root;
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
              <h3>${esc(issue.root_cause || "-")}</h3>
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

  function renderSolutions(){
    const list=document.getElementById("solutionList");
    if(!list)return;
    const solutions=[...(REPORT_DATA?.overview?.optimization_solutions||[])].sort(
      (a,b)=>Number(b.affected_frames||0)-Number(a.affected_frames||0)
    );
    const summary=document.getElementById("solutionSummary");
    if(summary && REPORT_DATA?.solution_summary){
      summary.textContent=String(REPORT_DATA.solution_summary);
    }
    const count=document.getElementById("solutionCount");
    if(count)count.textContent=String(solutions.length);
    if(!solutions.length){
      list.innerHTML='<div class="solution-empty">本批次暂无跨应用的优化建议；局部建议将进入对应层级页面。</div>';
      return;
    }
    list.innerHTML=solutions.map(solutionCardMarkup).join("");
  }

  if(document.readyState==="loading"){
    document.addEventListener("DOMContentLoaded", renderSolutions);
  }else{
    renderSolutions();
  }

})();
