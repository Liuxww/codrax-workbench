/* Existing native groups and saved checks; presentation never decides a cause. */
(() => {
  'use strict';
  const SHOW_OPTIMIZATION_SOLUTIONS=false;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const rows = value => Array.isArray(value) ? value : [];
  const number = value => typeof value === 'number' && Number.isFinite(value) ? String(value) : '未记录';
  const ms = value => typeof value === 'number' && Number.isFinite(value) ? `${(value / 1e6).toFixed(2)} ms` : '未记录';
  const labels = {supported:'证据支持', refuted:'有反证（本样本）', not_applicable:'不适用',
    insufficient:'证据不足', unassessed:'未检查', unchecked:'未检查', not_recorded:'未记录',
    partial:'部分完成', complete:'完整', unknown:'未知', unavailable:'不可用',
    comparable:'可比', not_comparable:'不可比', incomparable:'不可比',
    measured:'已测量', unmeasured:'未测量', candidate:'候选', ready:'具备实施条件'};
  const word = value => labels[value] || (value ? '状态尚不明确' : '未记录');
  const mechanisms={sleep_dependency:'线程阻塞',synchronous_wait:'同步等待',cpu_scheduling_delay:'CPU调度延迟',
    priority_inversion:'优先级反转',priority_insufficiency:'调度优先级不足',function_load:'函数执行负载',
    thread_high_load:'线程执行负载',cpu_supply:'CPU供给不足',interrupt_pressure:'中断影响',
    lock_contention:'锁等待',io_blocking:'IO等待',unknown:'原因待进一步确认'};
  const mechanismName = value => mechanisms[value] || '其他待核查原因';
  const title = value => ['原因待确认','原因未明确'].includes(value) ? '当前证据尚未明确原因' : value || '当前证据尚未明确原因';
  const note = text => `<p class="root-evidence-note">${esc(text)}</p>`;
  const table = (headers, values) => `<div class="table-wrap"><table class="data-table"><thead><tr>${headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${values.map(row=>`<tr>${row.map(cell=>`<td>${esc(cell)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;

  function scopeText(scope, sources) {
    if (!scope || !Object.keys(scope).length) return '检查范围未记录';
    const parts=[scope.basis==='observation_scope'?'原观测范围（未提供独立子区间）':'保存的取证范围'];
    if(scope.thread_id!=null)parts.push(`TID ${scope.thread_id}`);
    if(scope.source_id)parts.push(sources?.get(scope.source_id) || '对应Trace');
    if(Number.isFinite(scope.start_ns)&&Number.isFinite(scope.end_ns))
      parts.push(`[${(scope.start_ns/1e6).toFixed(6)}, ${(scope.end_ns/1e6).toFixed(6)}) ms`);
    return parts.join(' · ');
  }
  function coverageText(coverage) {
    if(!coverage || !Object.keys(coverage).length)return '覆盖未记录';
    return [coverage.complete===true?'调度覆盖完整':coverage.complete===false?'调度覆盖不完整':'覆盖完整性未记录',
      coverage.requested_ns!=null?`保存请求 ${ms(coverage.requested_ns)}`:'',
      coverage.known_ns!=null?`已知 ${ms(coverage.known_ns)}`:'',
      coverage.unknown_ns!=null?`未知 ${ms(coverage.unknown_ns)}`:''].filter(Boolean).join('；');
  }
  function checkIdentity(row) {
    const scope=row.scope||{};
    return JSON.stringify([row.hypothesis_id,row.mechanism,row.status,row.source_status,row.reason_code,
      row.reason,scope.basis,scope.source_id,scope.thread_id,scope.start_ns,scope.end_ns,row.coverage,scope.coverage]);
  }
  function dependencyMarkup(row, sources) {
    return `<section class="root-dependency-context"><strong>${esc(row.thread_name || '已记录阻塞线程')}（TID ${esc(row.thread_id)}）</strong>`+
      `<p>阻塞链 ${esc(word(row.status))} · ${esc(mechanismName(row.nested_mechanism))}（${esc(word(row.nested_status))}）`+
      ` · 保存贡献 ${esc(ms(row.contribution_ns))}${row.sleep_segment_count!=null?` · ${esc(row.sleep_segment_count)} 段 Sleep`:''}</p>`+
      `<small>${esc(scopeText(row.scope,sources))}</small><p>${esc(coverageText(row.coverage))}</p>`+
      (Object.keys(row.states_ns||{}).length?`<p>该阻塞线程已保存状态：${Object.entries(row.states_ns).map(([key,value])=>`${esc(key)} ${esc(ms(value))}`).join(' · ')}</p>`:'')+
      (row.function_count===0?note('暂无函数点位。'):row.function_count!=null?note(`该取证范围保存 ${row.function_count} 个函数点位。`):'')+`</section>`;
  }

  function sampleMarkup(sample) {
    if (!sample) return note('该样本的证据详情未保存。');
    const objects = rows(sample.objects);
    const causes = rows(sample.causes);
    const checks = rows(sample.checks);
    const gaps = rows(sample.gaps);
    const location = [sample.app_name,sample.test_scene_name,sample.operation].filter(Boolean).join(' / ');
    const next = [...checks.filter(row=>['insufficient','unassessed','unchecked'].includes(row.status)),...gaps];
    const distinct = [...new Map(next.map(row=>[checkIdentity(row),row])).values()];
    const sources=new Map();
    if(sample.source_id)sources.set(sample.source_id,'当前Trace');
    [...checks,...gaps,...rows(sample.dependencies)].forEach(row=>{
      const key=row.scope?.source_id;if(key&&!sources.has(key))sources.set(key,`Trace ${sources.size+1}`);
    });
    const responsibilities = rows(sample.responsibility);
    const proposals = rows(sample.proposal_states);
    return `<article class="root-evidence-sample"><header><strong>${esc(sample.label || '当前观测')}</strong>`+
      (sample.frame_key ? `<button type="button" class="pager-btn" data-sce-frame="${esc(sample.frame_key)}">${sample.window_ref?'查看窗口':'查看这帧'}</button>` : '')+`</header>`+
      `<p class="root-evidence-location">${esc(location || '范围归属未记录')} · ${sample.window_ref?'该窗口的已保存取证':sample.baseline_matched===true?'已匹配基线帧':sample.baseline_matched===false?'无可信逐帧配对':'未记录逐帧配对'}</p>`+
      `<div class="root-object-list">${objects.length ? objects.map(object=>`<span><small>${esc(object.kind)}</small><strong>${esc(object.name)}</strong>${object.thread_id!=null?`<small>TID ${esc(object.thread_id)}</small>`:''}</span>`).join('') : note('责任对象未记录。')}</div>`+
      `<div class="root-cause-chain">${causes.length ? causes.map((cause,index)=>`<section><div><span class="root-check-status ${esc(cause.status)}">${esc(word(cause.status))}</span> <strong>${esc(title(cause.title))}</strong></div><p>${esc(cause.evidence || '未保存具体解释依据。')}</p><small>${sample.window_outcome?'窗口保存结论':sample.category_member?'当前类别对应原因':index===0?'原首条结论':'追加解释'} · ${esc(sample.category_member?(mechanisms[cause.mechanism]||'已保存的独立原因'):mechanismName(cause.mechanism))} · ${sample.category_member?'影响时长':'保存影响'} ${esc(ms(cause.impact_duration_ns))}</small></section>`).join('') : note('该样本没有保存根因结论，仍需继续调查。')}</div>`+
      (sample.category_member&&rows(sample.cause_intervals).length?`<details class="root-sample-extra"><summary>该原因已保存的时间范围</summary><p>当前Trace · TID ${esc(sample.root_thread_id)} · 半开区间</p>${table(['开始时间','结束时间'],sample.cause_intervals.map(row=>[ms(row.start_ns),ms(row.end_ns)]))}${sample.cause_intervals_omitted?note('其余保存区间请查看帧详情。'):''}</details>`:'')+
      (rows(sample.dependencies).length?`<details class="root-sample-extra" open><summary>已保存的阻塞链取证范围</summary>${rows(sample.dependencies).map(row=>dependencyMarkup(row,sources)).join('')}</details>`:'')+
      (sample.causes_omitted ? note(`另有 ${sample.causes_omitted} 条解释未在此展开，请查看帧详情。`) : '')+
      (sample.category_member?'':`<details class="root-sample-extra"><summary>逐机制检查与排除边界${checks.length ? `（展示 ${checks.length} 条）` : '（未记录）'}</summary>`+
      ''+
      (checks.length ? table(['具体机制','检查结果','检查依据','检查范围','保存覆盖','保存影响'],checks.map(check=>[
        mechanismName(check.mechanism),check.status_label,check.reason,scopeText(check.scope,sources),
        coverageText(Object.keys(check.coverage||{}).length?check.coverage:check.scope?.coverage),ms(check.impact_duration_ns)])) :
        note('暂无机制检查记录。'))+
      (sample.checks_omitted ? note(`另有 ${sample.checks_omitted} 条已保存检查未在此展开。`) : '')+`</details>`)+
      (distinct.length ? `<section class="root-next-evidence"><strong>其余机制检查与缺口</strong>`+
        ''+
        `<ul>${distinct.map(gap=>`<li><strong>${esc(mechanismName(gap.mechanism))} · ${esc(gap.reason)}</strong>：${esc(gap.next_step)}`+
          `<p>${esc(scopeText(gap.scope,sources))}</p><p>${esc(coverageText(Object.keys(gap.coverage||{}).length?gap.coverage:gap.scope?.coverage))}</p>`+
          (gap.source_status?`<small>原检查状态：${esc(word(gap.source_status))}</small>`:'')+
          `</li>`).join('')}</ul></section>` : '')+
      (sample.gaps_omitted ? note(`另有 ${sample.gaps_omitted} 条缺口记录未在此展开。`) : '')+
      (responsibilities.length ? `<details class="root-sample-extra"><summary>本样本的责任证据缺口</summary>${responsibilities.map(row=>{
        const names={missing_facts:'缺事实',missing_relations:'缺关联',unsupported_rules:'缺规则',budget_limited:'预算限制',conflicting_evidence:'证据冲突'};
        return `<p>调查：${esc(word(row.status))}；是否已检查：${row.examined===true?'是':row.examined===false?'否':'未记录'}</p>`+
          table(['受限部分','记录数量'],Object.entries(row.gaps||{}).map(([key,tokens])=>[names[key]||'其他待确认部分',String(rows(tokens).length)]));
      }).join('')}</details>` : '')+
      (SHOW_OPTIMIZATION_SOLUTIONS&&proposals.length ? `<details class="root-sample-extra"><summary>本样本的方案状态</summary>${table(['方案','当前状态','已实施','收益已验证'],proposals.map((row,index)=>[
        `方案 ${index+1}`,word(row.state),'未记录','未记录']))}${note('具备实施条件不是已实施，预估收益不是验证收益；具体处理步骤见帧详情。')}</details>` : '')+`</article>`;
  }

  function samplesMarkup(ids, data) {
    const samples = rows(ids).map(id=>data.samples?.[id]).filter(Boolean);
    if (!samples.length) return note('暂无代表帧样本。');
    return sampleMarkup(samples[0])+(samples.length>1?`<details class="root-more-samples"><summary>展开其他 ${samples.length-1} 个样本</summary>${samples.slice(1).map(sampleMarkup).join('')}</details>`:'');
  }

  function categoryApplications(item, page=0) {
    const applications=rows(item.application_distribution),size=20;
    const pages=Math.max(1,Math.ceil(applications.length/size));
    page=Math.max(0,Math.min(page,pages-1));
    return (applications.length?table(['应用',item.observation_unit==='window'?'关联窗口':'关联目标观测','Trace来源'],applications.slice(page*size,page*size+size).map(row=>[
      row.app_name || '应用未记录',number(row.observation_count),number(row.source_count)])):note('未保存可明确归属的应用分布。'))+
      (pages>1?`<div class="pager"><button type="button" class="pager-btn" data-root-app-page="${page-1}" ${page===0?'disabled':''}>上一页</button><span>第 ${page+1} / ${pages} 页 · 共 ${applications.length} 个应用</span><button type="button" class="pager-btn" data-root-app-page="${page+1}" ${page===pages-1?'disabled':''}>下一页</button></div>`:'');
  }
  function versionCount(row,side){
    return Number.isFinite(row?.[side+'_count'])?String(row[side+'_count']):
      Number.isFinite(row?.[side+'_observed_count'])?String(row[side+'_observed_count']):'0';
  }
  function versionChange(row){
    if(row?.comparison_status==='unmatched_trace_local_object')return '对象未对应';
    if(!Number.isFinite(row?.delta))return '待确认';
    return row.delta>0?(row.baseline_count===0?'目标新增':'增加 '+row.delta):
      row.delta<0?(row.target_count===0?'目标降至0':'减少 '+Math.abs(row.delta)):'持平';
  }
  function versionMetrics(row){
    return table(['目标丢帧','基线丢帧','差值','变化'],[[versionCount(row,'target'),versionCount(row,'baseline'),
      Number.isFinite(row.delta)?row.delta:'不可比较',versionChange(row)]]);
  }
  function rootDistribution(item,kind,page=0){
    if(item.distribution_status==='native_unavailable')return note('应用与操作分布暂不可用。');
    const version=item.version_comparison;
    const values=version?rows(version[kind==='operation'?'operations':'applications']):rows(item[kind+'_distribution']);
    const size=5,pages=Math.max(1,Math.ceil(values.length/size));
    page=Math.max(0,Math.min(page,pages-1));
    const operations=kind==='operation',unit=item.observation_unit==='window'?'关联窗口':'关联目标帧观测';
    if(version)return (values.length?table(operations?['应用','用例','操作','目标','基线','差值']:['应用','目标','基线','差值'],
      values.slice(page*size,(page+1)*size).map(row=>[row.app_name,...(operations?[row.test_case_name,`第${row.operation_index}步 ${row.operation_name}`]:[]),
        versionCount(row,'target'),versionCount(row,'baseline'),Number.isFinite(row.delta)?row.delta:'不可比较'])):note('暂无分布数据。'))+
      (pages>1?`<div class="pager"><button type="button" class="pager-btn" data-root-dist-page="${page-1}" ${page===0?'disabled':''}>上一页</button><span>第 ${page+1} / ${pages} 页</span><button type="button" class="pager-btn" data-root-dist-page="${page+1}" ${page===pages-1?'disabled':''}>下一页</button></div>`:'');
    return (values.length?table(operations?['应用','用例','操作',unit]:['应用',unit,'Trace来源'],values.slice(page*size,(page+1)*size).map(row=>operations?
      [row.app_name,row.test_case_name,`第${row.operation_index}步 ${row.operation_name}`,number(row.observation_count)]:
      [row.app_name,number(row.observation_count),number(row.source_count)])):note('当前没有可明确归属的'+(operations?'操作':'应用')+'统计。'))+
      (pages>1?`<div class="pager"><button type="button" class="pager-btn" data-root-dist-page="${page-1}" ${page===0?'disabled':''}>上一页</button><span>第 ${page+1} / ${pages} 页 · 共 ${values.length} 项</span><button type="button" class="pager-btn" data-root-dist-page="${page+1}" ${page===pages-1?'disabled':''}>下一页</button></div>`:'');
  }
  function rootDistributionSection(item,kind){
    return `<section class="root-distribution"><h3>${kind==='operation'?'操作':'应用'}分布</h3><div data-root-distribution-case="${esc(item.id)}" data-root-distribution-kind="${kind}">${rootDistribution(item,kind)}</div></section>`;
  }
  function proposalMarkup(proposal) {
    return `<section class="root-bound-proposal"><strong>${esc(proposal.title || '已保存的处理方向')}</strong>`+
      note(proposal.presentation_note || '候选处理方向；实施条件与收益尚需验证。')+
      (proposal.application?`<small>对应应用：${esc(proposal.application)}</small>`:'')+
      [proposal.goal,proposal.strategy].filter(Boolean).map(value=>`<p>${esc(value)}</p>`).join('')+
      (rows(proposal.verification_plan).length?`<p>验证：${rows(proposal.verification_plan).map(esc).join('；')}</p>`:'')+
      (rows(proposal.risks).length?`<p>风险：${rows(proposal.risks).map(esc).join('；')}</p>`:'')+
      note(proposal.benefit_verified===true?'保存记录包含收益验证；具体结果请查看对应帧详情。':'尚未验证优化收益。')+`</section>`;
  }
  function categoryMarkup(item, data) {
    const unit=item.observation_unit==='window'?'窗口':'目标观测';
    return `<article class="root-problem-dossier" data-native-root-category="${esc(item.id)}"><header><div><span class="root-check-status ${esc(item.status)}">${esc(word(item.status))}</span><h2>${esc(title(item.title))}</h2></div><strong>${esc(item.version_comparison?versionCount(item.version_comparison,'target'):number(item.member_count))} 个关联${unit}</strong></header>`+
      `<p>${esc(mechanisms[item.mechanism]||'已保存的独立原因')} · ${esc(number(item.source_count))} 个Trace来源</p>`+
      ''+
      (item.version_comparison?versionMetrics(item.version_comparison):'')+
      `<div class="root-category-grid">`+(item.version_comparison?rootDistributionSection(item,'application'):
        `<section><h3>应用分布</h3><div data-root-category-apps="${item.category_index}">${categoryApplications(item)}</div></section>`)+
      rootDistributionSection(item,'operation')+`<section><h3>影响范围</h3><p>${item.version_comparison?`目标 ${esc(versionCount(item.version_comparison,'target'))} 帧 / 基线 ${esc(versionCount(item.version_comparison,'baseline'))} 帧`:`关联 ${esc(number(item.member_count))} 个${unit} · ${esc(number(item.source_count))} 个Trace来源`}</p>`+
      (Number.isFinite(item.contribution_union_ns)&&item.contribution_union_status==='saved_exact_intervals'?`<p>影响时长 ${esc(ms(item.contribution_union_ns))}</p>`:note('该类别的去重影响时长尚未单独完整量化。'))+`</section>`+
      `<section class="root-category-phenomenon"><h3>问题现象</h3>${samplesMarkup(item.sample_ids,data)}`+
      (item.binding_incomplete?note('部分保存证据暂未完整读取；仅展示可明确对应此原因的内容。'):'')+
      (item.samples_omitted?note('更多关联帧见帧分析。'):'')+`</section>`+
      (SHOW_OPTIMIZATION_SOLUTIONS&&rows(item.proposals).length?`<section class="root-category-advice"><h3>优化建议</h3>${rows(item.proposals).map(proposalMarkup).join('')}</section>`:'')+`</div></article>`;
  }

  function caseMarkup(item, data) {
    if(item.comparison_only)return `<article class="root-problem-dossier"><h2>${esc(title(item.title))}</h2>${versionMetrics(item.version_comparison)}${rootDistributionSection(item,'application')}${rootDistributionSection(item,'operation')}</article>`;
    if(item.native_category)return categoryMarkup(item,data);
    if(item.native_window_outcome)return `<article class="root-problem-dossier root-window-outcome"><header><div><span class="root-check-status ${esc(item.status)}">${esc(word(item.status))}</span><h2>${esc(title(item.title))}</h2></div><strong>1 个窗口</strong></header>`+
      note(item.causal_claim===false?'这是已保存的窗口观测，不作为已证实的因果责任或影响时长。':'这是该窗口保存的结论，尚未归入当前原因类别；原结论保持。')+samplesMarkup(item.sample_ids,data)+`</article>`;
    return `<article class="root-problem-dossier"><header><div><span class="root-check-status ${esc(item.status)}">${esc(word(item.status))}</span><h2>${esc(title(item.title))}</h2></div><strong>${esc(number(item.member_count))} 个关联目标观测</strong></header>`+
      `<p class="root-evidence-location">${esc(mechanismName(item.mechanism))} · ${esc(item.validation_status==='single_source'?'当前仅单来源证据，复现范围有限':word(item.validation_status))}</p>`+
      (item.evidence ? `<p>${esc(item.evidence)}</p>` : '')+
      (item.version_comparison?versionMetrics(item.version_comparison):'')+
      rootDistributionSection(item,'application')+rootDistributionSection(item,'operation')+
      samplesMarkup(item.sample_ids,data)+
      (item.samples_omitted ? note(`此处展示代表样本，其余 ${item.samples_omitted} 个成员仍保留在帧分析中；不从代表样本推算总体。`) : '')+
      (SHOW_OPTIMIZATION_SOLUTIONS&&item.action ? `<section class="root-next-evidence"><strong>已保存的处理方向</strong><p>${esc(item.action)}</p></section>` : '')+`</article>`;
  }

  function overallMarkup(data,page=0){
    const comparison=data.version_comparison;
    if(comparison?.coverage?.baseline?.expected!=null){
      const ordered=[...comparison.rows].sort((a,b)=>Math.abs(b.delta??0)-Math.abs(a.delta??0)||(b.target_observed_count||0)-(a.target_observed_count||0));
      const pages=Math.max(1,Math.ceil(ordered.length/5));page=Math.max(0,Math.min(page,pages-1));
      return `<h2>整体根因分布 · 版本对比</h2><div class="table-wrap"><table class="data-table"><thead><tr><th>根因</th><th>目标丢帧</th><th>基线丢帧</th><th>差值</th><th>变化</th></tr></thead><tbody>`+
        ordered.slice(page*5,(page+1)*5).map(row=>`<tr><td><button type="button" class="pager-btn" data-root-select="${esc(row.id)}">${esc(title(row.title))}</button></td><td>${esc(versionCount(row,'target'))}</td><td>${esc(versionCount(row,'baseline'))}</td><td>${esc(Number.isFinite(row.delta)?row.delta:'不可比较')}</td><td>${esc(versionChange(row))}</td></tr>`).join('')+
        (ordered.length?'':'<tr><td colspan="5">暂无可比较根因</td></tr>')+
        `</tbody></table></div>`+(pages>1?`<div class="core-issue-pager"><button type="button" class="pager-btn" data-root-overall-page="${page-1}" ${page===0?'disabled':''}>上一页</button><span>${page+1} / ${pages} · 共 ${ordered.length} 类</span><button type="button" class="pager-btn" data-root-overall-page="${page+1}" ${page===pages-1?'disabled':''}>下一页</button></div>`:'')+
        note('同一帧可关联多个根因。数量按已记录的该类问题丢帧数展示；未记录该类问题时显示 0。')+
        ((comparison.coverage.target?.unclassified_observed||comparison.coverage.baseline?.unclassified_observed)?
          note(`未归入可比根因：目标 ${number(comparison.coverage.target?.unclassified_observed)} 帧，基线 ${number(comparison.coverage.baseline?.unclassified_observed)} 帧。`):'');
    }
    const cases=rows(data.cases).filter(item=>!item.native_window_outcome)
      .sort((a,b)=>(Number(b.member_count)||0)-(Number(a.member_count)||0));
    const max=Math.max(1,...cases.map(item=>Number(item.member_count)||0));
    return `<h2>整体根因分布</h2><p>共 ${cases.length} 类根因 · 目标观测 ${esc(number(data.summary?.target_jank_frames))} 个</p><div class="root-overall-bars">${cases.map(item=>`<button type="button" class="root-overall-row" data-root-select="${esc(item.id)}"><span>${esc(title(item.title))}</span><i><b style="width:${Math.max(0,Number(item.member_count)||0)/max*100}%"></b></i><strong>${esc(number(item.member_count))}</strong></button>`).join('')}</div>`+note('同一帧可关联多个根因。')+(data.cases_omitted?note(`另有 ${data.cases_omitted} 类未在当前目录展开。`):'');
  }
  function summaryMarkup(summary) {
    const cells = [['已分析Trace数',summary.analyzed],['通过验证的目标观测',summary.explained_union_frames],
      ['未获完整验证的目标观测',summary.unexplained_frames],['多原因重叠观测',summary.overlap_frames]];
    if(Number.isFinite(summary.analyzed_window_count))cells.push(['已分析窗口数',summary.analyzed_window_count]);
    return cells.map(([label,value])=>`<article><span>${esc(label)}</span><strong>${esc(number(value))}</strong></article>`).join('')+
      note('Trace数按已保存来源计数（含目标/基线）；其余按目标观测去重。未获完整验证不等于没有逐帧支持结论。')+
      `<p class="root-evidence-note">以上为保存的批次口径，不是准确率。调查状态：${esc(word(summary.coverage_status))}。</p>`;
  }

  function mountApplications(document, data) {
    if(!data||data.schema!=='root-cause-evidence/1')return;
    const directory=new Map(rows(data.scope_views?.application).filter(row=>row.app_name).map(row=>[row.app_name,row]));
    document.querySelectorAll('[data-root-evidence-app]').forEach(container=>{
      const app=container.dataset.rootEvidenceApp,choice=directory.get(app);
      const ids=rows(choice?.sample_ids).filter(id=>data.samples?.[id]?.app_name===app);
      container.hidden=!ids.length;
      const markup=ids.length?`<h4>应用证据与待核查项</h4>`+note(`关联帧 ${number(choice.sample_count)} 个`)+samplesMarkup(ids,data):'';
      if(container.innerHTML!==markup)container.innerHTML=markup;
    });
  }
  function mount(document, data) {
    if (!data || data.schema !== 'root-cause-evidence/1') return;
    mountApplications(document,data);
    const host = document.getElementById('rootEvidenceCases');
    if (host) {
      const search = document.getElementById('rootEvidenceSearch');
      const pager = document.getElementById('rootEvidencePager');
      let page = 0;
      const all = rows(data.cases);
      const category=document.getElementById('rootEvidenceCategory');
      if(category)category.innerHTML=all.map(item=>`<option value="${esc(item.id)}">${esc(title(item.title))}</option>`).join('');
      const overall=document.getElementById('rootEvidenceSummary');
      overall.innerHTML = overallMarkup(data);
      const render = () => {
        const query = (search?.value || '').trim().toLocaleLowerCase();
        const filtered = all.filter(item=>!category?.value||String(item.id)===category.value).filter(item=>!query || JSON.stringify([item.title,item.mechanism,rows(item.application_distribution).map(row=>row.app_name),rows(item.operation_distribution).map(row=>[row.app_name,row.test_case_name,row.operation_name]),rows(item.sample_ids).map(id=>{
          const row=data.samples?.[id]||{};return [row.app_name,row.test_scene_name,row.operation,row.objects];
        })]).toLocaleLowerCase().includes(query));
        const pages = Math.max(1, Math.ceil(filtered.length/8));
        page = Math.min(page,pages-1);
        host.innerHTML = filtered.length ? filtered.slice(page*8,page*8+8).map(item=>caseMarkup(item,data)).join('') : note('当前没有符合筛选条件的问题分组；未归组样本仍保留在下方。');
        document.getElementById('rootEvidenceCount').textContent = `${filtered.length} 个问题分组${data.cases_omitted?`；另 ${data.cases_omitted} 组未展开`:''}`;
        if(pager){
          pager.innerHTML = pages>1?`<button class="pager-btn" data-root-prev ${page===0?'disabled':''}>上一页</button><span>${page+1} / ${pages}</span><button class="pager-btn" data-root-next ${page===pages-1?'disabled':''}>下一页</button>`:'';
          pager.querySelector('[data-root-prev]')?.addEventListener('click',()=>{page--;render();});
          pager.querySelector('[data-root-next]')?.addEventListener('click',()=>{page++;render();});
        }
      };
      if(host._rootApplicationPager)host.removeEventListener?.('click',host._rootApplicationPager);
      host._rootApplicationPager=event=>{
        const distributionButton=event.target.closest?.('[data-root-dist-page]');
        const distributionContainer=distributionButton?.closest('[data-root-distribution-case]');
        if(distributionContainer&&distributionButton.dataset?.rootDistPage!==undefined&&distributionContainer.dataset?.rootDistributionCase!==undefined&&!distributionButton.disabled){
          const item=all.find(row=>String(row.id)===distributionContainer.dataset.rootDistributionCase);
          if(item)distributionContainer.innerHTML=rootDistribution(item,distributionContainer.dataset.rootDistributionKind,Number(distributionButton.dataset.rootDistPage));
          return;
        }

        const button=event.target.closest?.('[data-root-app-page]');
        const container=button?.closest('[data-root-category-apps]');
        if(!container||button.disabled)return;
        const item=all.find(row=>row.native_category&&String(row.category_index)===container.dataset.rootCategoryApps);
        if(item)container.innerHTML=categoryApplications(item,Number(button.dataset.rootAppPage));
      };
      host.addEventListener?.('click',host._rootApplicationPager);
      category?.addEventListener('change',()=>{page=0;if(search)search.value='';render();});
      overall.onclick=event=>{
        const next=event.target.closest?.('[data-root-overall-page]');
        if(next&&!next.disabled){overall.innerHTML=overallMarkup(data,Number(next.dataset.rootOverallPage));return;}
        const button=event.target.closest?.('[data-root-select]');
        if(!button||!category)return;
        category.value=button.dataset.rootSelect;page=0;if(search)search.value='';render();
        host.scrollIntoView?.({behavior:'smooth',block:'start'});
      };
      search?.addEventListener('input',()=>{page=0;render();});
      render();
      const ungrouped=document.getElementById('rootEvidenceUngrouped');
      if(ungrouped && data.ungrouped?.count)ungrouped.innerHTML=`<details class="root-more-samples"><summary>未归入当前问题分组的目标样本（${esc(data.ungrouped.count)} 个）</summary>${note('未归组不等于正常或已排除；以下只展示其已保存证据。')}${samplesMarkup(data.ungrouped.sample_ids,data)}${data.ungrouped.samples_omitted?note(`另 ${data.ungrouped.samples_omitted} 个样本未展开。`):''}</details>`;
    }
    document.querySelectorAll('[data-root-evidence-scope]').forEach(container=>{
      const level=container.dataset.rootEvidenceScope;
      const choices=rows(data.scope_views?.[level]);
      const heading={application:'应用证据与待核查项','test-case':'用例证据与待核查项',operation:'操作证据与待核查项'}[level];
      if(!choices.length){container.innerHTML=`<h2>${esc(heading)}</h2>${note('暂无关联帧证据。')}`;return;}
      container.innerHTML=`<h2>${esc(heading)}</h2><label class="root-scope-select">选择范围 <select aria-label="证据范围">${choices.map((choice,index)=>`<option value="${index}">${esc(choice.label)}</option>`).join('')}</select></label><div class="root-scope-content"></div>`;
      const select=container.querySelector('select'),body=container.querySelector('.root-scope-content');
      const render=()=>{
        const choice=choices[Number(select.value)||0];
        body.innerHTML=note(`已关联 ${choice.sample_count} 个目标观测，以下为其中的代表样本；不代表本范围的全部正常/异常观测。`)+samplesMarkup(choice.sample_ids,data)+
          (data.scope_omitted_observations?.[level]?note(`范围目录达到展示上限，另有 ${data.scope_omitted_observations[level]} 条范围观测未展开。`):'');
      };
      select.addEventListener('change',render);render();
    });
  }
  globalThis.CodraxRootCauseEvidence = Object.freeze({mount,mountApplications,sampleMarkup,caseMarkup,summaryMarkup,categoryApplications,rootDistribution,overallMarkup});
  const init=()=>mount(document,typeof REPORT_DATA==='object'?REPORT_DATA.root_cause_evidence:null);
  if(typeof document!=='undefined'){
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
  }
})();
