const API = '/api/workbench/v1';
const inReport=globalThis.location?.search==='?report_assistant=1' && window.parent!==window;
let reportJob;
const DEFAULT_JANK_MODE = 'jank_event_sync';
const pageRelease = document.querySelector?.('meta[name="workbench-release"]')?.content;
let releaseChanged = false, bootstrapPending = true, disconnected = false;
const foregroundPollMs=8000, backgroundPollMs=15000, jobSearchRefreshMs=60000;
let pollRelay=null;
const $ = id => document.getElementById(id);
function randomId() {
  if(typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64; bytes[8] = (bytes[8] & 63) | 128;
  const hex = [...bytes].map(value => value.toString(16).padStart(2,'0')).join('');
  return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`;
}
const state = {user: null, csrf: '', project: null, projects: [], datasets: [], jobs: [], profiles: [], generation: 0, jobCursor: null, datasetCursor: null, selectedJob: null, detailJob: null, detailRevision: 0, pending: null, reruns: new Map(), polling: false, inputLimits: {}};
const versionGroups = [
  {id:'target-1',label:'数据组 1',product:'version-product',version:'version-number'},
  {id:'target-2',label:'数据组 2',product:'version-target-2-product',version:'version-target-2-number'}
];
let versionImportPending = null;
async function loadVersionDatasets(generation=state.generation,poll=false) {
  const previous=state.versionDatasets || [];
  const result=await listPage('/version-datasets',poll?'/version-datasets?poll=true':'/version-datasets',poll);
  if(!result || generation!==state.generation) return;
  state.versionDatasets=result.datasets || [];
  const registered=new Set(state.versionDatasets.map(row=>row.dataset_id));
  for(const row of previous) {
    if(!registered.has(row.dataset_id)) resetAssistantVersionDataset(row.dataset_id);
  }
  const box=$('version-registered');box.replaceChildren();
  for(const row of state.versionDatasets) {
    const item=node('div',undefined,'row');
    item.append(node('span',`${row.name} · ${datasetStatusLabel(row)}`));
    if(state.user.admin || row.creator===state.user.id) item.append(button('放弃并清理',()=>releaseVersion(row.dataset_id)));
    box.append(item);
  }
  if(!state.versionDatasets.length) box.append(node('p','尚无版本数据。'));
  $('version-capacity-status').textContent=state.versionDatasets.length
    ? `已登记 ${state.versionDatasets.length} 份版本数据；原始文件保留供复用，可按需放弃并清理。`
    : '';
}
async function releaseVersion(datasetId) {
  if(!window.confirm(`放弃版本数据 ${datasetId} 并删除其下载的原始文件？报告和历史记录会保留；恢复分析需要重新获取数据。`)) return;
  const generation=state.generation;
  await request(`/datasets/${encodeURIComponent(datasetId)}/release-version`,{method:'POST',body:{}});
  if(generation!==state.generation) return;
  resetAssistantVersionDataset(datasetId);
  const dataset=state.datasets.find(item=>item.id===datasetId);
  if(dataset && datasetCanAnalyze(dataset)) {
    dataset.status='cleanup_pending';
    renderDatasets();
  }
  await loadVersionDatasets(generation);
}
function clearVersionGroup(group, resetProduct=false) {
  group.revision=(group.revision || 0)+1;group.files=null;group.filesLoading=false;group.versionsQuery=null;group.versionsProduct=null;
  if(resetProduct) {group.productsQuery=null;group.productChoices=[];$(group.product+'-filter').value='';options($(group.product),[{id:'',name:'点击加载产品'}],x=>x.name);$(group.product).value='';}
  group.versionChoices=[];$(group.version+'-filter').value='';$(group.version+'-filter').disabled=!$(group.product).value;
  options($(group.version),[{id:'',name:'请先选择产品'}],x=>x.name);
  $(group.version).value='';$(group.version).disabled=!$(group.product).value;
  $('version-'+group.id+'-files').replaceChildren();
  $('version-'+group.id+'-files').removeAttribute('aria-busy');
}
function versionQueryPath() {if(!state.project) throw new Error('请先登录。');return `/projects/${encodeURIComponent(state.project.id)}/version/`;}
function filterVersionChoices(group,action) {
  const key=action==='products'?'product':'version',select=$(group[key]),old=select.value;
  const items=group[key+'Choices'] || [];
  const normalize=value=>String(value || '').normalize('NFKC').toLocaleLowerCase();
  const terms=normalize($(group[key]+'-filter').value).trim().split(/\s+/).filter(Boolean);
  const matching=items.filter(item=>terms.every(term=>normalize(item.name+' '+item.id).includes(term)));
  const selected=items.find(item=>item.id===old);
  const visible=selected && !matching.some(item=>item.id===old) ? [selected,...matching] : matching;
  options(select,[{id:'',name:matching.length?'请选择':items.length?'没有匹配项':'暂无选项'},...visible],item=>item===selected && !matching.includes(item)?item.name+'（已选择）':item.name,old);
  select.value=selected ? old : '';
}
async function loadVersionChoices(group,action) {
  if(group.loading) return;
  if(action==='versions' && !$(group.product).value) return;
  group.loading=true;const generation=state.generation,revision=group.revision || 0;
  const product=$(group.product).value;
  try {
    const body=action==='products'?{}:{parent_query_id:group.productsQuery,selected_id:product};
    const result=await request(versionQueryPath()+action,{method:'POST',body});
    if(generation!==state.generation || revision!==(group.revision || 0)) return;
    const select=$(action==='products'?group.product:group.version),old=select.value;
    group[action==='products'?'productChoices':'versionChoices']=result.items;
    filterVersionChoices(group,action);
    if(action==='products') {group.productsQuery=result.query_id;if(old && !select.value) clearVersionGroup(group);}
    else {group.versionsQuery=result.query_id;group.versionsProduct=product;}
    $('version-status').textContent=result.items.length?'请选择产品和版本，将自动纳入该版本的全部文件。':'内部工具未返回可选数据。';
  } finally {group.loading=false;}
}
function loadingLine(text) {return node('p',text,'loading-line');}
async function loadVersionFiles(group) {
  group.revision=(group.revision || 0)+1;group.files=null;group.filesLoading=false;
  const generation=state.generation,revision=group.revision;
  const container=$('version-'+group.id+'-files');container.replaceChildren();
  container.removeAttribute('aria-busy');
  if(!$(group.version).value) return;
  if(group.versionsProduct!==$(group.product).value) throw new Error('产品已改变，请重新加载版本。');
  // The provider can take seconds: show that the file list is still arriving so the
  // version is not mistaken for ready.
  group.filesLoading=true;container.setAttribute('aria-busy','true');
  container.append(loadingLine('正在加载版本数据，请稍候…'));
  let result;
  try {
    result=await request(versionQueryPath()+'summary',{method:'POST',body:{parent_query_id:group.versionsQuery,selected_id:$(group.version).value,jank_only:$('version-jank-only').checked}});
  } catch(error) {
    if(generation===state.generation && revision===group.revision) container.replaceChildren();
    throw error;
  } finally {
    if(generation===state.generation && revision===group.revision) {
      group.filesLoading=false;container.removeAttribute('aria-busy');
    }
  }
  if(generation!==state.generation || revision!==group.revision) return;
  container.replaceChildren();
  group.files=result;
  if(!result.file_count) {container.append(node('p',result.status==='ambiguous'?'版本数据存在歧义，请重新选择。':'该版本没有文件。'));return;}
  container.append(node('p',`已纳入${$('version-jank-only').checked?'卡顿筛选后的':'该版本'}全部 ${result.file_count} 个文件（${result.trace_count} 份 Trace${result.test_case_count ? `，${result.test_case_count} 个用例` : ''}），无需选择文件；运行分析时自动下载。`));
}
// Console registrations carry no role: "target" is only the frozen default, and the
// analysis request's dataset roles decide which side each dataset contributes.
function versionSelectionDraft() {
  const groups=[];
  for(const group of versionGroups) {
    const product=$(group.product).value,version=$(group.version).value;
    if(!product && !version) continue;
    const label=group.label || '所选版本';
    if(!product || !version) throw new Error(`${label}：请先选择产品和版本。`);
    if(group.filesLoading) throw new Error(`${label}的数据正在加载，请等待数据加载完成后再创建。`);
    if(!group.files) throw new Error(`${label}的数据尚未加载完成，请重新选择版本后重试。`);
    if(!group.files.file_count) throw new Error(`${label}暂无可用数据，请重新选择版本。`);
    groups.push({selection_id:group.id,side:'target',product_id:product,version_id:version,query_id:group.files.query_id});
  }
  if(!groups.length) throw new Error('至少选择一组数据。');
  return groups;
}
for(const group of versionGroups) {
  $(group.product+'-filter').addEventListener('input',()=>filterVersionChoices(group,'products'));
  $(group.version+'-filter').addEventListener('input',()=>filterVersionChoices(group,'versions'));
  $(group.product+'-filter').addEventListener('focus',()=>guarded(()=>loadVersionChoices(group,'products')));
  $(group.version+'-filter').addEventListener('focus',()=>guarded(()=>loadVersionChoices(group,'versions')));
  for(const event of ['focus','pointerdown']) {
    $(group.product).addEventListener(event,()=>guarded(()=>loadVersionChoices(group,'products')));
    $(group.version).addEventListener(event,()=>guarded(()=>loadVersionChoices(group,'versions')));
  }
  $(group.product).addEventListener('change',()=>clearVersionGroup(group));
  $(group.version).addEventListener('change',()=>guarded(()=>loadVersionFiles(group)));
}
$('version-jank-only').addEventListener('change',()=>{
  versionImportPending=null;
  for(const group of versionGroups) guarded(()=>loadVersionFiles(group));
});
async function submitVersionSelection(groups,generation=state.generation,requestKey=null) {
  let pending;
  if(!requestKey) {
    const digest=JSON.stringify(groups);
    if(!versionImportPending || versionImportPending.digest!==digest) versionImportPending={digest,key:randomId()};
    pending=versionImportPending;
    requestKey=pending.key;
  }
  $('version-download').disabled=true;
  try {
    const result=await request(`/projects/${encodeURIComponent(state.project.id)}/version-import`,{method:'POST',body:{groups,request_key:requestKey}});
    if(pending && versionImportPending===pending) versionImportPending=null;
    if(generation!==state.generation) return;
    if(!state.recentDatasetIds) state.recentDatasetIds=new Set();state.recentDatasetIds.add(result.id);
    $('version-status').textContent=result.job_id?'正在准备操作执行列表，下载登记 inode 文件，不下载原始 Trace。准备完成后可创建分析任务。':'版本已登记。此数据接口不提供辅助文件，原始 Trace 将在分析时获取。';
    await Promise.all([loadDatasets(),loadJobs(),loadVersionDatasets()]);
    return result;
  } finally {$('version-download').disabled=false;}
}
$('version-download').addEventListener('click',()=>guarded(async()=>{
  if($('version-download').disabled) return;
  await submitVersionSelection(versionSelectionDraft());
}));

async function resolveAssistantVersion(parameters,checkCurrent) {
  checkCurrent();
  const side=parameters.side || 'target';
  const products=await request(versionQueryPath()+'products',{method:'POST',body:{}});checkCurrent();
  const choices=(products.items || []).filter(item=>!parameters.product_name || item.id===parameters.product_name || item.name===parameters.product_name);
  const matches=[];let cursor=0;
  // Provider metadata only; bounded requests, no Trace downloads or fuzzy guessing.
  await Promise.all(Array.from({length:Math.min(4,choices.length)},async()=>{
    while(cursor<choices.length) {
      checkCurrent();const product=choices[cursor++];
      const versions=await request(versionQueryPath()+'versions',{method:'POST',body:{parent_query_id:products.query_id,selected_id:product.id}});
      checkCurrent();
      for(const version of versions.items || []) if(version.id===parameters.version_name || version.name===parameters.version_name)
        matches.push({product,version,query:versions.query_id});
    }
  }));
  if(matches.length!==1) throw new Error(matches.length?'该版本对应多个产品，请在消息中补充产品名称，或在数据接入中选择。':'未找到该版本，请核对版本号和产品名称。');
  const match=matches[0];checkCurrent();
  const summary=await request(versionQueryPath()+'summary',{method:'POST',body:{parent_query_id:match.query,selected_id:match.version.id}});checkCurrent();
  if(!summary.file_count || summary.status==='ambiguous') throw new Error('该版本没有可用数据，或数据存在歧义，请重新选择。');
  return [{selection_id:side+'-1',side,product_id:match.product.id,version_id:match.version.id,query_id:summary.query_id}];
}

function resetAssistantVersionDataset(datasetId) {
  const flow=state.assistantVersionComparison;
  if(!flow) return;
  const side=['target','baseline'].find(key=>flow.sides[key].admitted?.id===datasetId);
  if(!side) return;
  const groups={...flow.groups};delete groups[side];
  state.assistantVersionComparison={key:flow.key,groups,sides:{...flow.sides,[side]:{requestKey:randomId()}}};
}

async function prepareAssistantVersionComparison(parameters,generation,conversation,execute) {
  const sources=parameters.sources,project=state.project.id;
  if(!Array.isArray(sources) || sources.length<2 || sources.length>4 || sources.some(source=>source.source_kind!=='version') ||
     ['target','baseline'].some(side=>{const count=sources.filter(source=>source.side===side).length;return count<1 || count>2;}) ||
     sources.some(source=>!['target','baseline'].includes(source.side))) throw new Error('版本对比每侧需要一至两个完整版本。');
  const key=JSON.stringify([generation,conversation,project,parameters]);
  if(state.assistantVersionComparison?.key!==key) state.assistantVersionComparison={key,sides:{
    target:{requestKey:randomId()},baseline:{requestKey:randomId()}}};
  const flow=state.assistantVersionComparison;
  const check=()=>{assertAssistantContext(generation,conversation);if(state.project?.id!==project || state.assistantVersionComparison!==flow) throw new Error('版本对比上下文已改变，停止提交分析。');};
  check();if(flow.done)return;if(flow.pending)return flow.pending;
  flow.pending=(async()=>{
    if(!flow.groups?.target || !flow.groups?.baseline) {
      const groups={...flow.groups};
      const missing=new Set(['target','baseline'].filter(side=>!groups[side]));
      for(const side of missing) groups[side]=[];
      // Complete metadata preflight before any dataset registration.
      for(const source of sources) {
        if(!missing.has(source.side)) continue;
        check();let selected;
        try {selected=await resolveAssistantVersion(source,check);}
        catch(error) {throw new Error(`${source.version_name}：${error.message}`);}
        check();
        for(const group of selected) groups[source.side].push({...group,selection_id:source.side+'-'+(groups[source.side].length+1)});
      }
      flow.groups=groups;
    }
    for(const side of ['target','baseline']) {
      check();const slot=flow.sides[side];
      if(!slot.admitted) {
        const admitted=await submitVersionSelection(flow.groups[side],generation,slot.requestKey);
        check();if(!admitted?.id)throw new Error('版本登记未返回数据标识，请重试。');
        slot.admitted=admitted;
      }
    }
    const ids=['target','baseline'].map(side=>flow.sides[side].admitted.id);
    const roles=Object.fromEntries(ids.map((id,index)=>[id,index===0?'target':'baseline']));
    await uploadAssistantAttachments(generation,ids.map(id=>({id})),text=>assistantMessage(text),()=>{
      try {check();return false;}catch(error){return true;}
    });
    check();await fillAssistantAnalysis({...parameters,dataset_ids:ids,dataset_roles:roles});check();
    if(execute)await runAssistantAnalysis(generation,conversation);else openAnalysisDialog(generation);
    flow.done=execute;
  })();
  try {return await flow.pending;}finally {flow.pending=null;}
}

async function prepareAssistantSourceAnalysis(parameters,generation,initial,prepare,execution='review') {
  const conversation=state.assistantConversation;
  const checkCurrent=()=>assertAssistantContext(generation,conversation);
  if(state.assistantExecuting) tab('assistant');
  const answer=assistantMessage(initial);
  answer.dataset.task='analysis';answer.children[1].hidden=true;
  answer.className+=' chat-directory-loading';answer.setAttribute('aria-busy','true');
  try {
    const admitted=await prepare(checkCurrent);checkCurrent();
    await uploadAssistantAttachments(generation,[{id:admitted.id}],text=>renderChatText(answer.children[0],text),()=>conversation!==state.assistantConversation);
    checkCurrent();
    await fillAssistantAnalysis({...parameters,dataset_ids:[admitted.id]});checkCurrent();
    if(state.assistantExecuting) tab('assistant');
    if(execution==='auto') {
      renderChatText(answer.children[0],'数据已准备完成，正在提交分析。');
      await runAssistantAnalysis(generation,conversation);
    } else {
      renderChatText(answer.children[0],'数据已准备完成，请在弹窗中确认分析设置。');
      openAnalysisDialog(generation);
    }
  } catch(error) {
    renderChatText(answer.children[0],error.message || '数据准备未完成，请重试。');throw error;
  } finally {
    answer.className=answer.className.replace(' chat-directory-loading','');answer.removeAttribute('aria-busy');
  }
}
const labels = {accepted:'已接受',queued:'排队中',preparing:'准备中',ready:'已准备',running:'执行中',submitting:'交接中',stopping:'正在停止',cancel_requested:'正在停止',cancelled:'已取消',completed:'已完成',partial:'已完成',failed:'失败',recovery_required:'待恢复',interrupted:'已中断',pending:'待准备'};
const terminalJobStatuses = ['completed','partial','failed','cancelled','recovery_required'];
  Object.assign(labels,{cleaned:'原始数据已清理',cleanup_pending:'正在清理'});
  labels.registered='已登记，分析时下载';
Object.assign(labels,{succeeded:'已完成',started:'已开始',loading:'加载中',loaded:'已加载',skipped:'已跳过',unsupported:'不支持',budget_exhausted:'预算已耗尽'});
const stageLabels = {prepare:'校验输入',download:'下载输入',submit:'引擎交接',launch:'启动进程',analysis:'分析执行',parse:'解析 Trace',investigate:'根因分析',deep_evidence:'提取证据',deep_representatives:'代表帧深度分析',deep_query:'深度取证',shallow_observations:'识别帧与初步筛查',startup:'启动分析',startup_discovery:'识别启动窗口',windows:'区间分析',cross_frame_discovery:'跨帧分析',render:'生成报告',report_render:'生成报告',publication:'校验并发布报告',scope_catalog:'获取用例和操作',operation_sequence:'生成操作序列',inode_registration:'登记 inode 文件',inode_mapping:'生成 inode 映射',auxiliary_ready:'辅助数据准备完成',case_batch:'按用例分批分析',scan:'扫描输入',import:'接入数据',cleanup:'清理过程数据',verification:'校验分析结果',validation:'校验分析结果',matching:'匹配目标与基线帧',codrax:'深入分析'};
Object.assign(stageLabels,{target_jank_detection:'目标接入与丢帧检测',target_admission:'筛选问题操作与基线',baseline_admission:'按需接入基线'});
Object.assign(stageLabels,{summarizing:'总结中',summary_finalization:'总结中 · 正在发布最终报告'});
Object.assign(stageLabels,{input_discovery:'扫描输入',input_identity:'校验文件身份',input_available:'检查输入可读',input_hash:'正在哈希'});
Object.assign(labels,{not_analyzed:'未分析'});
function stageLabel(stage,empty='等待执行') {
  if(!stage) return empty;
  const round = /^deep_population_validation_round_(\d+)$/.exec(stage);
  return round ? `全量深度校验 · 第 ${round[1]} 轮` : stageLabels[stage] || '处理中';
}
const errors = {unauthenticated:'登录已失效，请重新登录。',invalid_credentials:'用户名或密码不正确。',password_change_required:'请先修改一次性密码。',not_found:'资源不存在或当前账号无权访问。',revision_conflict:'成员修订已变化，请重新读取后修改。',last_project_admin:'项目须保留至少一位有效管理员。',last_platform_admin:'平台须保留至少一位有效管理员。',login_rate_limited:'登录尝试过于频繁，请稍后再试。',csrf_rejected:'会话校验失败，请刷新后重新登录。',capacity_exceeded:'工作区容量不足。',upload_too_large:'文件超出上传限制。',input_changed:'输入内容已变化，请重新导入。'};
Object.assign(errors,{provider_unavailable:'内部数据工具不可用，请检查 version_source 配置与服务连接。',snapshot_expired:'查询快照已变化，请重新选择产品和版本。',version_query_expired:'查询已过期，请重新加载产品和版本。',version_data_not_ready:'版本数据尚未全部准备成功，请查看下载准备任务。',version_content_changed:'下载内容与选择时的文件身份不符，已停止准备。',version_preparation_failed:'所选版本数据包含不能准备的文件，未作为完整测试发布。'});
Object.assign(errors,{analysis_memory_exhausted:'解析内存分配失败；可能触及任务进程树内存上限。请检查解析后端与服务内存预算后重试，未完成的输入不视为正常。',analysis_budget_exhausted:'分析取证预算耗尽；未完成的输入不视为正常或已排除。',analysis_failed:'分析未完成，请查看任务详情与诊断。',resource_limit:'任务触及服务资源上限，停止请求已保存。'});
Object.assign(errors,{analysis_startup_empty:'启动分析未产出可用启动记录，报告为空。请核对 Trace 是否包含所选应用的启动过程，以及应用、平台和目标/基线选择。'});
Object.assign(errors,{input_unavailable:'输入文件暂时不可用，请检查共享目录连接后重试。',file_limit_exceeded:'接入文件数量超过服务配置的上限，请清理不再使用的数据或调高 max_files。'});
Object.assign(errors,{input_missing:'原始输入文件已缺失，请重新接入数据；历史报告仍保留。'});
Object.assign(errors,{
  import_root_disabled:'共享目录已停用，请联系管理员恢复授权。',
  import_root_changed:'共享目录已变更，请重新接入数据。'
});
let noticeTimer;
function notice(message = '') {
  clearTimeout(noticeTimer);
  $('admin-notice').textContent=$('users-dialog').open?message:'';
  const skillDialogOpen=$('assistant-skills').open;
  $('notice').textContent=skillDialogOpen?'':message;
  $('assistant-skill-notice').textContent=skillDialogOpen?message:'';
  if(message && !skillDialogOpen) noticeTimer=setTimeout(() => {$('notice').textContent='';},6000);
}
$('notice').addEventListener('click',() => notice());
Object.assign(errors,{archive_busy:'已有归档或加载正在进行，请完成后重试。',archive_unavailable:'归档目录不可用，请检查远端挂载和服务账号权限。',history_results_archived:'引用的历史结果已归档，请先加载结果再提交分析。'});
Object.assign(errors,{window_reference_ambiguous_or_unregistered:'Excel 中的相对 Trace 引用没有唯一匹配。请填写服务器上的具体文件绝对路径或 HTTP/HTTPS 下载链接；不能填写目录。',window_trace_not_found:'Excel 引用的 Trace 文件不存在或引用了目录。路径必须能被服务运行机器访问。'});
Object.assign(errors,{invalid_relative_path:'共享目录路径必须相对于所选来源根，开头不要加 / 或 \\，也不要填写盘符或 ..。',no_supported_inputs:'所选目录没有可准备的 Trace，请检查相对路径和文件格式。'});
Object.assign(errors,{invalid_windows:'时间窗无效：请填写模板第一张表中的 Trace 文件、应用名和有效的开始/结束毫秒时间。空模板不能用于分析。',unsupported_window_format:'时间窗支持 .xlsx 或 JSON，请使用可下载的 Excel 模板。'});
Object.assign(errors,{window_selection_empty:'时间窗经平台和用例筛选后为空。请检查所选平台与用例名，鸿蒙应用会排除名称含 _DH 的用例。'});
Object.assign(errors,{username_exists:'用户名已存在，请换一个用户名。',registration_rate_limited:'注册过于频繁，请稍后重试。'});
Object.assign(errors,{invalid_archive:'压缩包损坏或格式不支持，请使用有效 ZIP 文件。',invalid_archive_path:'压缩包包含不合法的文件路径，请重新打包。',duplicate_archive_path:'压缩包中存在重复文件路径，请重新打包。',unsupported_archive_member:'压缩包包含加密文件或特殊文件，请使用普通文件重新打包。',archive_no_traces:'ZIP 中没有支持的 Trace 文件。'});
Object.assign(errors,{version_capacity_busy:'该版本数据正在使用，请先停止相关任务。',version_data_cleaned:'原始数据已清理或已申请清理，请按版本重新获取数据后分析。'});
Object.assign(errors,{dataset_roles_required:'多份数据必须各自指定目标或基线角色。'});
Object.assign(errors,{invalid_analysis_threshold:'阈值须为不小于 1ms 的正数。'});
Object.assign(errors,{analysis_engine_changed:'分析引擎已变更，原任务不能恢复。请点击“重新分析（新任务）”，或重新提交分析任务；原任务和报告保留。'});
Object.assign(errors,{task_must_stop_before_delete:'任务尚未停止。请先取消任务，等待退出后再删除。',task_data_in_use:'相关数据正在被其他任务使用，暂时不能删除。',task_deletion_pending:'正在清理任务数据。',task_deletion_failed:'任务数据未全部清理，请再次点击删除重试。',unsafe_deletion_path:'清理路径未通过安全检查，未删除外部文件。'});
Object.assign(errors,{forbidden:'当前账号无权执行此操作。',last_admin:'必须保留至少一个有效管理员。'});
function registrationForm(open) {
  $('login-title').textContent = open ? '注册 codrax workbench 账号' : '登录 codrax workbench';
  $('login-form').hidden = open; $('register-form').hidden = !open;
  $('register-open').hidden = open; $('login-open').hidden = !open;
  $('login-password').value = ''; $('register-password').value = ''; $('register-confirm').value = '';
}
function rows(result, key) {return Array.isArray(result) ? result : result?.items || result?.[key] || [];}
function node(tag, text, className) {const value = document.createElement(tag); if (text !== undefined && text !== null) value.textContent = String(text); if (className) value.className = className; return value;}
function button(text, action) {const result = node('button', text); result.type = 'button'; result.addEventListener('click', () => guarded(async () => {if(result.disabled) return; result.disabled = true; try {await action();} finally {result.disabled = false;}})); return result;}
function capability(action) {
  const project = state.project;
  const actions = project?.allowed_actions || project?.capabilities || [];
  return actions.includes(action) || ({analyze:['task.submit','dataset.write'],read:['report.read']}[action] || []).some(x => actions.includes(x));
}
async function request(path, options = {}) {
  if(releaseChanged) throw serviceError('release_changed','服务已更新，请刷新页面以载入新版本。未提交的表单请先保存。');
  const method = options.method || 'GET';
  const headers = {...options.headers};
  if(pageRelease) headers['X-Workbench-Release']=pageRelease;
  if (method !== 'GET' && method !== 'HEAD') headers['X-CSRF-Token'] = state.csrf;
  let body = options.body;
  if (body !== undefined && !(body instanceof Blob)) {headers['Content-Type'] = 'application/json'; body = JSON.stringify(body);}
  let response;
  const controller=(method==='GET' || options.timeout_ms) && typeof AbortController!=='undefined'?new AbortController():null;
  const heavyResultRead=method==='GET' && /^\/jobs\/[^/?]+\/(statistics|frame-matching)(\?|$)/.test(path);
  const defaultTimeout=heavyResultRead?120000:15000;
  const timeout=controller && options.timeout_ms!==null?setTimeout(()=>controller.abort(),options.timeout_ms || defaultTimeout):null;
  const abort=()=>controller?.abort();
  if(options.signal?.aborted) abort();else options.signal?.addEventListener('abort',abort,{once:true});
  try {response = body instanceof Blob && options.onUploadProgress && typeof XMLHttpRequest!=='undefined'
    ? await uploadResponse(API+path,headers,body,options.onUploadProgress)
    : await fetch(API + path, {method, headers, body, signal:controller?.signal || options.signal, credentials:'same-origin', cache:'no-store'});}
  catch (error) {
    if(options.signal?.aborted) throw serviceError('assistant_cancelled','已停止等待；已接入的数据和后台任务不受影响。');
    if(body instanceof Blob) throw serviceError('upload_interrupted','上传连接中断，无法确认本文件是否已接收。已完成的文件保留，请恢复连接后重试；系统会先检查能否复用，避免重复上传。');
    if(method==='GET' && controller?.signal.aborted) throw serviceError('request_timeout','读取超时，请稍后重试。');
    throw serviceError('service_unavailable','服务暂时无法连接，正在等待恢复。提交操作不会自动重发，请恢复后重试。');
  }
  finally {if(timeout!==null) clearTimeout(timeout);options.signal?.removeEventListener('abort',abort);}
  const serverRelease=response.headers?.get('X-Workbench-Release');
  if(pageRelease && serverRelease && pageRelease!==serverRelease) {
    releaseChanged=true;
    throw serviceError('release_changed','服务已更新，请刷新页面以载入新版本。未提交的表单请先保存。');
  }
  if(options.listResponse && response.status===304) return {etag:options.headers?.['If-None-Match']};
  if(response.ok && options.onEvent && response.body?.getReader) {
    const streamTimer=options.timeout_ms===null?null:setTimeout(()=>controller?.abort(),options.timeout_ms || 125000);
    options.signal?.addEventListener('abort',abort,{once:true});
    try {
      return await readChatStream(response.body,options.onEvent,serviceError);
    } catch(error) {
      if(options.signal?.aborted) throw serviceError('assistant_cancelled','已停止生成，后台分析任务不受影响。');
      throw error;
    } finally {if(streamTimer!==null) clearTimeout(streamTimer);options.signal?.removeEventListener('abort',abort);}
  }
  let content;
  try {content=response.status===204?{}:await response.json();}
  catch(error) {throw serviceError([502,503,504].includes(response.status)?'service_unavailable':'invalid_response',
    [502,503,504].includes(response.status)?'服务正在重启或暂时不可用，正在等待恢复。':'服务返回了无效响应，请检查服务日志。');}
  if(!content || typeof content!=='object' || Array.isArray(content)) throw serviceError('invalid_response','服务返回了无效响应，请检查服务日志。');
  if([502,503,504].includes(response.status) && !content.error_code) throw serviceError('service_unavailable','服务正在重启或暂时不可用，正在等待恢复。');
  if (!response.ok) {
    const code = content.error_code || content.code || 'request_failed';
    if (response.status === 401 && path !== '/login') signedOut();
    const error = new Error(errors[code] || content.message || `请求失败（${response.status}）`);
    error.code = code; throw error;
  }
  return options.listResponse?{body:content,etag:response.headers?.get('ETag')}:content;
}
function serviceError(code,message) {const error=new Error(message && message!==code ? message : errors[code] || message || '请求失败。');error.code=code;return error;}
function uploadResponse(url,headers,body,onProgress) {
  return new Promise((resolve,reject)=>{
    const xhr=new XMLHttpRequest();xhr.open('POST',url);xhr.withCredentials=true;
    for(const [key,value] of Object.entries(headers)) xhr.setRequestHeader(key,value);
    xhr.upload.addEventListener('progress',event=>onProgress(event.loaded,event.lengthComputable?event.total:body.size));
    xhr.addEventListener('error',()=>reject(new Error('upload network error')));
    xhr.addEventListener('abort',()=>reject(new Error('upload aborted')));
    xhr.addEventListener('load',()=>resolve({status:xhr.status,ok:xhr.status>=200&&xhr.status<300,headers:{get:key=>xhr.getResponseHeader(key)},json:async()=>JSON.parse(xhr.responseText)}));
    xhr.send(body);
  });
}
async function readBatch(tasks) {
  const results=await Promise.allSettled(tasks);
  const failed=results.find(x=>x.status==='rejected');
  if(failed) throw failed.reason;
  return results.map(x=>x.value);
}
async function guarded(action) {try {notice(); await action();} catch (error) {notice(error.message || '操作未完成，请稍后重试。');}}
async function busy(form, action) {
  const buttons = [...form.querySelectorAll('button[type=submit]')];
  if (form.dataset.busy) return;
  form.dataset.busy = 'true'; buttons.forEach(x => x.disabled = true);
  try {return await action();} finally {delete form.dataset.busy; buttons.forEach(x => x.disabled = false);}
}
function signedOut() {
  $('users-dialog').close();
  for(const id of ['users-list','audit-list','service-jobs','service-health','admin-projects','cleanup-result','service-stop-status']) $(id).replaceChildren();
  $('user-name').value='';$('user-password').value='';$('stop-reason').value='';$('cleanup-run').hidden=true;
  pollRelay?.close();pollRelay=null;
  clearDirectorySelection();
  state.assistantProvider='langchain';
  if(analysisDialogContext) closeAnalysisDialog();
  for(const item of assistantConversations) {clearTimeout(item.saveTimer);if(item.provider==='langchain') item.controller?.abort();}
  clearTimeout(state.conversationSearchTimer);state.conversationListing=[];
  $('version-registered').replaceChildren();$('version-download').disabled=false;
  versionImportPending=null;for(const group of versionGroups) clearVersionGroup(group,true);
  state.assistantJobScope = null;
  $('assistant-panel').hidden = true; $('assistant-toggle').setAttribute('aria-expanded','false');
  $('assistant-messages').replaceChildren(); $('assistant-input').value = ''; state.assistantHistory=[];
  resetSkillChoice();setActiveSkill();
  $('catalog-personal-skills').replaceChildren();
  $('issue-list').replaceChildren();
  $('issue-project').replaceChildren();
  $('issue-search').value='';
  $('catalog-search').value='';
  assistantConversations.length=0;state.assistantAttachments=[];state.assistantJobNodes=[];state.assistantConversation=null;$('assistant-attachments').replaceChildren();$('assistant-conversations').replaceChildren();
  state.user = null; state.csrf = ''; state.project = null; state.generation += 1;
  state.pending = null; state.reruns.clear(); state.selectedJob = null;closeJobDetail();
  $('workspace').hidden = true; $('account').hidden = true; $('password-panel').hidden = true; $('login-panel').hidden = false;
  document.querySelectorAll('dialog[open]').forEach(x => x.close());
}
function options(select, items, label, selected) {
  select.replaceChildren();
  for (const item of items) {const option = node('option', label(item)); option.value = item.id; select.append(option);}
  if (selected && items.some(x => x.id === selected)) select.value = selected;
}
function tab(name,userInitiated=false) {
  if(name==='codrax') name='cluster';
  if(!userInitiated && state.assistantExecuting && ['jobs','analysis','codrax'].includes(name)) return;
  if(name !== 'jobs') closeJobDetail();
  state.activeTab=name;
  $('workspace').dataset.page=name;
  for (const item of document.querySelectorAll('[data-tab]')) item.setAttribute('aria-selected', String(item.dataset.tab === name));
  $('page-title').textContent = {jobs:'任务管理',issues:'问题管理',datasets:'数据接入',analysis:'新建分析',codrax:'Agent监控',cluster:'集群监控',assistant:'workbench 对话',customize:'插件'}[name];
  $('new-analysis').hidden = ['analysis','assistant','customize','issues'].includes(name);
  for (const item of ['datasets','analysis','jobs','cluster','assistant','customize','issues']) $('tab-' + item).hidden = item !== name;
  if(name==='cluster') refreshCluster();
  if(name==='analysis' && state.datasetCursor) guarded(completeDatasetPages);
}
function merge(old, incoming) {const seen = new Set(); return [...incoming,...old].filter(x => {if(seen.has(x.id)) return false; seen.add(x.id); return true;}).sort((a,b) => b.created-a.created || b.id.localeCompare(a.id));}
function replaceListHead(previous,items,head,hasMore) {
  const last=items.at(-1);
  return merge(previous.filter(item=>!head?.has(item.id) ||
    (hasMore && last && (item.created<last.created || (item.created===last.created && item.id<last.id)))),items);
}
async function enter(session) {
  state.user = session.user || session; state.csrf = session.csrf || state.csrf;
  $('username').textContent = state.user.username; $('username').title = `公开账号 ID：${state.user.id}`; $('account').hidden = false; $('login-panel').hidden = true;
  $('users-open').hidden = !state.user.admin || state.user.must_change;
  $('project-open').hidden = true;
  if (state.user.must_change) {showPassword(); $('password-back').hidden = true; return;}
  $('workspace').hidden = false; $('password-panel').hidden = true; $('password-back').hidden = false;
  tab('assistant');$('assistant-panel').hidden=false;
  const [workspace,capabilities] = await readBatch([request('/workspace',{method:'POST',body:{}}),request('/capabilities')]); state.projects = [workspace];
  const versions = capabilities.versions;
  if (versions) {
    const revision = versions.workbench_revision;
    const label = versions.workbench === 'dev' ? '开发版' : `v${versions.workbench}`;
    const dateSource = {build:'构建日期',commit:'源码提交日期',receipt:'本地回执日期'}[versions.workbench_date_source];
    $('workbench-version').textContent = `${label} · ${revision ? revision.slice(0,8) : 'Git 未知'}${versions.workbench_dirty ? '-dirty' : ''}`;
    $('workbench-version').title = `${label}${versions.workbench === 'dev' ? '' : '（'+dateSource+'，UTC）'}\nGit 提交 ${revision || '未知'}${versions.workbench_dirty ? '（包含本地修改）' : ''}`;
    const agents = versions.codrax_agent.map(agent => {
      if (!agent) return node('span', '未知');
      const {version, revision} = agent;
      const label = version === 'dev' ? '开发版' : version;
      const entry = node('span', label);
      if (revision) entry.append(node('span', ` Git ${revision.slice(0,8)}`));
      entry.title = `${version === 'dev' ? '开发版（未写入版本号）' : version}\nGit 提交 ${revision || '未知'}`;
      return entry;
    });
    $('agent-version').replaceChildren(...(agents.length ? agents : [node('span', '未启用')]));
  }
  state.inputLimits = capabilities.input_limits || {};
  $('upload-limits').textContent = state.inputLimits.max_upload_bytes ? `单文件上限 ${(state.inputLimits.max_upload_bytes/1048576).toFixed(0)} MiB；归档输入总容量 ${(state.inputLimits.max_project_bytes/1073741824).toFixed(1)} GiB。` : '上传容量由服务器配置。';
  options($('project-select'), state.projects, x => x.name, state.project?.id);
  $('empty-project').hidden = state.projects.length > 0; $('project-content').hidden = !state.projects.length;
  if (state.projects.length) await selectProject(workspace.id);
  tab('assistant'); await loadSavedConversations();
  if(inReport) window.parent.postMessage({type:'codrax.assistant-ready'},location.origin);
  if(globalThis.location?.hash==='#issues')openWorkbenchTab('issues');
}
async function selectProject(id) {
  versionImportPending=null;for(const group of versionGroups) clearVersionGroup(group,true);
  const generation = ++state.generation;
  if(state.project?.id !== id) {state.pending = null; state.reruns.clear();}
  state.project = state.projects.find(x => x.id === id); state.datasets = []; state.jobs = []; state.selectedJob = null;
  state.listPages=new Map();state.datasetCursor=null;state.datasetTailLoad=null;state.jobCursor=null;
  state.datasetHead=null;state.jobHead=null;state.jobSearch=null;
  state.datasetRoles={};state.datasetPage=0;
  for(const field of datasetFilters) field.value='';
  state.deletingDatasets=false;$('dataset-result').textContent='';
  renderDatasets();renderJobs();$('jobs-more').hidden=true;
  state.assistantOptions={};$('assistant-task-options').hidden=true;
  closeJobDetail(); $('import-controls').hidden = !capability('analyze'); 
  $('analysis-submit').disabled = !capability('analyze'); $('analysis-help').textContent = capability('analyze') ? '' : '请重新登录后提交分析。';
  $('root-select').replaceChildren(); $('directory-submit').disabled = true;
  await readBatch([loadProfiles(generation),loadRoots(generation)]);
}
async function loadRoots(generation) {
  const id = state.project.id;
  try {
    const result = await request('/roots');
    if (generation !== state.generation) return;
    const roots = rows(result,'roots'); state.roots = roots; options($('root-select'),roots,x => (x.label || x.id)+(x.available === false ? '（目录不可访问）' : ''));
    $('directory-submit').disabled = !roots.length || !capability('analyze');
    $('roots-help').textContent = roots.length ? '选择已配置的挂载目录，可浏览子目录或填写根内相对路径。填写 . 可导入整个来源根。' : '尚未配置共享目录，请在部署配置的 shared_directories 中添加挂载路径。';
  } catch (error) {if (generation === state.generation) $('roots-help').textContent = '当前无可用授权根，可以通过上传接入文件。';}
}
async function loadProfiles(generation) {
  const result = await request('/profiles');
  if (generation !== state.generation) return;
  state.profiles = rows(result,'profiles'); updateProfiles();
  if (!state.profiles.length) $('analysis-help').textContent = '尚未登记分析配置，请检查服务配置。';
}
function submissionProject() {
  const selected = [...$('dataset-selection').querySelectorAll('input:checked')].map(x => x.value);
  const owners = new Set(state.datasets.filter(x => selected.includes(x.id)).map(x => x.project_id));
  if(owners.size > 1) throw new Error('这些旧数据存于不同归档范围，请分别提交分析；任务和报告仍在首页统一展示。');
  return [...owners][0] || state.project.id;
}
function profileDisplayName(profile) {
  return profile?.name === '基础规则（无模型）' ? '默认分析' : (profile?.name || '默认分析');
}
function updateProfiles() {
  updateAnalysisRanges();
  let owner; try {owner = submissionProject();} catch(error) {return;}
  const profiles=state.profiles.filter(x => !x.project_id || x.project_id === owner);
  const selected=$('profile-select').value;
  const preferred=profiles.find(x=>!x.project_id && profileDisplayName(x)==='默认分析');
  options($('profile-select'),profiles,profileDisplayName,profiles.some(x=>x.id===selected) ? selected : preferred?.id);
  updateRadarThresholdHelp();
}
const harmonyRadarHelp='鸿蒙雷达默认检测 UI 和 RS 大卡顿（>100 ms）及动效丢帧。动效上报时长与实际最长帧均须 >33 ms，UI 仅显式，RS 包含显式和隐式。两侧分别计数，均不受帧数阈值影响。';
function updateRadarThresholdHelp() {
  const profile=state.profiles.find(item=>item.id===$('profile-select').value);
  const threshold=profile?.radar_frames_gt_default;
  const known=Number.isSafeInteger(threshold) && threshold>=0;
  $('radar-frames-threshold-number').placeholder=known ? String(threshold) : '6';
  const platform=$('platform-select').value;
  $('guest-platform-help').hidden=platform!=='guest';
  $('radar-frames-threshold-number').disabled=$('radar-threshold-field').hidden || platform==='harmony';
  $('radar-threshold-help').textContent=platform==='harmony' ? harmonyRadarHelp :
    (known ? `配置帧数阈值：${threshold} 帧。` : '')+'安卓和卓易通按记录的丢帧数判断。留空沿用配置，填写 0 也有效。'+
    (['auto','all'].includes(platform) ? harmonyRadarHelp : '');
}
function datasetHasExcelWindows(data) {
  return data.has_excel_windows || (data.assets || []).some(asset=>asset.kind==='windows' && /\.xlsx$/i.test(asset.name || ''));
}
function updateAnalysisRanges() {
  const selected=new Set([...$('dataset-selection').querySelectorAll('input:checked')].map(input=>input.value));
  const hasExcel=state.datasets.some(data=>selected.has(data.id) && datasetHasExcelWindows(data));
  const previous=$('kind-select').value;
  const windowed=hasExcel || Boolean(state.analysisTimeRange);
  options($('kind-select'),[{id:'trace',name:windowed ? (hasExcel ? 'Excel 时间窗丢帧分析' : '指定时间窗丢帧分析') : '丢帧分析'},{id:'startup',name:'应用启动分析'}],item=>item.name,previous);
  const startup=$('kind-select').value==='startup';
  updateTestCases();
  const duration=!startup && !hasExcel && !state.analysisTimeRange && $('mode-select').value==='frame_duration';
  const interval=!startup && !hasExcel && !state.analysisTimeRange && $('mode-select').value==='frame_interval';
  const radar=!startup && !hasExcel && !state.analysisTimeRange && $('mode-select').value==='jank_event_sync';
  // Excel windows and explicit ranges are analysed as fence gaps.
  const fenceGap=!startup && (hasExcel || Boolean(state.analysisTimeRange));
  $('duration-threshold-field').hidden=!duration;$('duration-threshold').disabled=!duration;
  $('duration-threshold-number').disabled=!duration;
  $('frame-interval-threshold-field').hidden=!interval;$('frame-interval-threshold-number').disabled=!interval;
  $('radar-threshold-field').hidden=!radar;$('radar-frames-threshold-number').disabled=!radar;
  updateRadarThresholdHelp();
  $('fence-gap-threshold-field').hidden=!fenceGap;$('fence-gap-threshold-number').disabled=!fenceGap;
  $('analysis-range-field').hidden=!state.analysisTimeRange;
  if(state.analysisTimeRange) $('analysis-range-summary').textContent=`已指定 Trace 时间窗：${state.analysisTimeRange.start_ms/1000}s～${state.analysisTimeRange.end_ms/1000}s`;
  if(state.analysisTimeRange) {
    const range=state.analysisTimeRange;
    $('mode-field').hidden=true;$('mode-select').disabled=true;
    $('analysis-input-help').textContent=`时间窗${startup?'启动':'丢帧'}分析：${range.start_ms/1000}s～${range.end_ms/1000}s（${traceTimeBasisLabel(range)}）。`;
    return hasExcel;
  }
  $('mode-field').hidden=startup || hasExcel;$('mode-select').disabled=startup || hasExcel;
  $('analysis-input-help').textContent=startup ? (hasExcel ? '时间窗启动分析：按 Excel 的开始、结束时间分析。' : '雷达启动分析：自动识别应用启动，分析到首帧。') : (hasExcel ? '按 Excel 时间窗分析丢帧。' : '使用整个 Trace，按所选方式识别丢帧。');
  return hasExcel;
}
function newManualAnalysis() {
  $('analysis-intent').value='';
  state.assistantOptions={};$('assistant-task-options').hidden=true;
  state.analysisTimeRange=null;
  $('kind-select').value='trace';
  $('mode-select').value=DEFAULT_JANK_MODE;
  $('radar-frames-threshold-number').value='';
  updateAnalysisRanges();
  tab('analysis',true);
  if(!state.datasetHead) guarded(()=>loadDatasets(false,state.generation,true));
}
$('analysis-range-clear').addEventListener('click',()=>{state.analysisTimeRange=null;updateAnalysisRanges();});
$('kind-select').addEventListener('change',updateAnalysisRanges);
$('analysis-intensity').addEventListener('change',updateTestCases);
$('mode-select').addEventListener('change',updateAnalysisRanges);
$('profile-select').addEventListener('change',updateRadarThresholdHelp);
$('platform-select').addEventListener('change',updateRadarThresholdHelp);
$('duration-threshold').addEventListener('input',()=>{$('duration-threshold-number').value=$('duration-threshold').value;});
const THRESHOLD_FIELDS={'frame-interval-threshold-number':16.7,'fence-gap-threshold-number':33.3};
for(const [field,value] of Object.entries(THRESHOLD_FIELDS)) if(!$(field).value) $(field).value=String(value);
function setDurationThreshold(value) {
  $('duration-threshold-number').value=String(value);
  const number=Number(value);
  if(Number.isFinite(number) && number>=33.3) {
    $('duration-threshold').max=String(Math.max(500,number));
    $('duration-threshold').value=String(number);
  }
}
$('duration-threshold-number').addEventListener('input',()=>setDurationThreshold($('duration-threshold-number').value));
async function loadDatasets(more = false, generation = state.generation, poll = false) {
  const suffix = more && state.datasetCursor ? '&cursor=' + encodeURIComponent(state.datasetCursor) : '';
  const path=`/datasets?limit=20${suffix}`;
  const result=more?await request(path):await listPage('/datasets',path+(poll?'&poll=true':''),poll);
  if (!result || generation !== state.generation) return;
  const items = rows(result,'datasets').filter(item=>!state.deletedDatasetIds?.has(item.id));
  for(const item of items) {
    if(['cleanup_pending','cleaned','deleting','deletion_failed','deleted'].includes(item.status)) resetAssistantVersionDataset(item.id);
  }
  // A tab refresh must not discard older datasets already loaded by pagination.
  // Incoming records own current status, including completed version preparation.
  state.datasets=more?merge(state.datasets,items):replaceListHead(state.datasets,items,state.datasetHead,result.next_cursor);
  const overlapsHead=!more && items.some(item=>state.datasetHead?.has(item.id));
  if(!more) state.datasetHead=new Set(items.map(item=>item.id));
  if(more || !poll || !overlapsHead || !result.next_cursor) state.datasetCursor=result.next_cursor || null;
  renderDatasets();
  if(!more && state.datasetCursor && (state.activeTab==='analysis' ||
    (state.activeTab==='datasets' && datasetFilters.some(field=>field.value)))) await completeDatasetPages();
}
async function completeDatasetPages() {
  if(state.datasetTailLoad) return state.datasetTailLoad;
  const generation=state.generation;
  const load=(async()=>{
    while(state.datasetCursor && generation===state.generation) {
      const cursor=state.datasetCursor;
      const result=await request('/datasets?limit=100&cursor='+encodeURIComponent(cursor));
      if(generation!==state.generation) return;
      if(cursor!==state.datasetCursor) continue;
      const items=rows(result,'datasets').filter(item=>!state.deletedDatasetIds?.has(item.id));
      state.datasets=merge(state.datasets,items);
      state.datasetCursor=result.next_cursor || null;
    }
    renderDatasets();
  })();
  state.datasetTailLoad=load;
  try {await load;} finally {if(state.datasetTailLoad===load) state.datasetTailLoad=null;}
}
Object.assign(labels,{deleting:'正在删除',deletion_failed:'删除未完成',deleted:'已删除'});
Object.assign(errors,{dataset_in_use:'数据正在准备或分析，请先停止相关任务再删除。',dataset_deleted:'数据已删除，请重新接入后创建分析任务。',dataset_deletion_failed:'本地文件清理失败，请检查服务目录权限后重试删除。'});
errors.maintenance_busy='存储维护正在进行，请稍后重试。';
function cleanupButton(kind,item) {
  const dataset=kind==='datasets';
  const label=dataset?'数据':'分析结果';
  const enabled=!item.cleanup_exempt;
  const control=button(enabled?'豁免清理':'取消豁免',async()=>{
    const result=await request(`/${kind}/${encodeURIComponent(item.id)}/cleanup-exemption?enabled=${enabled}`,{method:'PUT'});
    const current=state[kind].find(entry=>entry.id===item.id);
    if(current) current.cleanup_exempt=result.cleanup_exempt;
    if(dataset) renderDatasets();
    else {
      renderJobs();
      if(state.detailJob===item.id && !$('job-detail').hidden) await showJob(item.id,{refresh:true});
    }
    notice(enabled?`${label}已豁免自动和批量清理。${dataset?'关联分析结果':'关联输入数据'}需单独设置。`:`${label}已取消豁免，下次清理将按原期限判断。`);
  });
  control.title=`仅保护此${label}，不影响手动单条删除。`;
  control.className='cleanup-toggle';
  control.setAttribute('aria-pressed',String(!enabled));
  return control;
}
async function removeDataset(data) {
  await request(`/datasets/${encodeURIComponent(data.id)}`,{method:'DELETE'});
  resetAssistantVersionDataset(data.id);
  state.deletedDatasetIds ||= new Set();state.deletedDatasetIds.add(data.id);
  state.datasets=state.datasets.filter(item=>item.id!==data.id);
  delete state.datasetRoles?.[data.id];state.recentDatasetIds?.delete(data.id);
}
async function deleteDataset(data) {
  const source=data.source_type==='shared' ? '共享目录源文件保持不变。' : '平台独占的本地输入文件将被清理。';
  if(!confirm(`删除“${datasetName(data)}”？${source}任务记录和报告保留，依赖这些数据的任务将无法续跑。`)) return;
  await removeDataset(data);
  $('dataset-result').textContent='';
  renderDatasets();notice('数据已删除，任务记录和报告保留。');
  await loadDatasets();await loadVersionDatasets();
}
async function deleteSelectedDatasets(items) {
  const names=items.slice(0,5).map(data=>`• ${datasetName(data)}（${data.id.slice(-8)}）`);
  if(items.length>names.length) names.push(`另有 ${items.length-names.length} 份`);
  if(!confirm(`确认删除所选的 ${items.length} 份数据？\n${names.join('\n')}\n\n平台独占的本地输入文件将被清理，共享目录源文件保持不变。任务记录和报告保留，依赖这些数据的任务将无法续跑。此操作不可撤销。`)) return;
  const generation=state.generation,result=$('dataset-result'),failures=[];
  state.deletingDatasets=true;
  renderDatasetManager();
  for(const [index,data] of items.entries()) {
    result.textContent=`正在删除 ${index+1} / ${items.length} 份…`;
    try {await removeDataset(data);}
    catch(error) {failures.push(`${datasetName(data)}（${data.id.slice(-8)}） · ${error.message}`);}
    if(generation!==state.generation) return;
  }
  state.deletingDatasets=false;
  renderDatasets();
  result.textContent=[`已删除 ${items.length-failures.length} 份，失败 ${failures.length} 份。`,...failures].join('\n');
  await readBatch([loadDatasets(),loadVersionDatasets()]);
}
const datasetFilters=[$('dataset-search'),$('dataset-from'),$('dataset-until')];
for(const field of datasetFilters) field.addEventListener('input',()=>{
  renderDatasetManager();
  if(state.datasetCursor && field.value) guarded(completeDatasetPages);
});
$('dataset-reset').addEventListener('click',()=>{
  for(const field of datasetFilters) field.value='';
  renderDatasetManager();
});
function renderDatasetManager() {
  const container=$('data-manager'),busy=state.deletingDatasets;
  const selected=new Set([...container.querySelectorAll('input:checked')].map(input=>input.value));
  container.replaceChildren();
  const [search,start,end]=datasetFilters;
  const query=search.value.trim().toLowerCase();
  const from=start.value ? Date.parse(start.value)/1000 : -Infinity;
  const until=end.value ? Date.parse(end.value)/1000+60 : Infinity;
  const filtered=Boolean(query || start.value || end.value);
  const invalid=from>=until;
  for(const field of [...datasetFilters,$('dataset-reset')]) field.disabled=busy;
  const table=node('table',undefined,'runs-table');const body=node('tbody');
  const head=node('thead');const heading=node('tr');
  const choices=[],all=node('input'),first=node('th');
  all.type='checkbox';all.value='';
  all.title=state.datasetCursor?'全选已加载的可删除数据':'全选筛选结果中的可删除数据';
  all.setAttribute('aria-label',all.title);
  first.append(all);heading.append(first);
  for(const title of ['数据','创建人','来源','状态','操作'])heading.append(node('th',title));head.append(heading);table.append(head);
  for(const data of state.datasets) {
    if(data.status==='deleted' || invalid || data.created<from || data.created>=until) continue;
    if(query && ![data.id,datasetName(data),data.creator_name,...(data.assets || []).map(asset=>asset.name)]
      .some(value=>value?.toLowerCase().includes(query))) continue;
    const row=node('tr');const name=node('td');name.append(node('strong',datasetName(data)),node('p',datasetDescription(data),'muted'));
    if(data.error_code)name.append(node('p',errors[data.error_code] || data.error_code,'muted'));
    if(data.trace_selection?.missing_names?.length){const details=node('details');details.append(node('summary',`未找到 ${data.trace_selection.missing_names.length} 个文件名（已跳过）`),node('p',data.trace_selection.missing_names.join('、')));name.append(details);}
    const actions=node('td');const remove=button(data.status==='deletion_failed'?'重试删除':data.status==='deleting'?'继续删除':'删除',()=>deleteDataset(data));
    if(data.trace_selection?.mode==='excel'){const link=node('a','下载筛选明细');link.href=API+'/datasets/'+encodeURIComponent(data.id)+'/trace-selection';link.download='trace-selection.json';actions.append(link);}
    if(data.cleanup_exempt) name.append(node('span','已豁免清理','cleanup-mark'));
    const canDelete=state.user && (state.user.admin || data.creator===state.user.id);
    const cell=node('td'),input=node('input');
    input.type='checkbox';input.value=data.id;input.setAttribute('aria-label','选择 '+datasetName(data));
    input.disabled=busy || !canDelete || data.cleanup_exempt;
    if(canDelete && !data.cleanup_exempt) {
      input.checked=selected.has(data.id);
      input.addEventListener('change',updateSelection);
      choices.push({input,data});
    } else input.title=canDelete?'已豁免清理，可单条删除':'仅创建人和管理员可删除';
    cell.append(input);row.append(cell);
    if(canDelete) {
      if(!['deleting','deletion_failed','cleaned'].includes(data.status)) {
        const toggle=cleanupButton('datasets',data);toggle.disabled=busy;actions.append(toggle);
      }
      remove.disabled=busy;
      actions.append(remove);
    }
    row.append(name,node('td',data.creator_name || '未知'),node('td',({upload:'上传',shared:'共享目录',version:'版本获取',link:'下载链接'})[data.source_type] || '数据'),node('td',datasetStatusLabel(data)),actions);body.append(row);
  }
  function updateSelection() {
    const checked=choices.filter(item=>item.input.checked).map(item=>item.data);
    all.disabled=busy || !choices.length;
    all.checked=checked.length>0 && checked.length===choices.length;
    all.indeterminate=checked.length>0 && !all.checked;
    $('dataset-selected').textContent=`已选 ${checked.length} 份`;
    $('dataset-clear').disabled=$('dataset-delete').disabled=busy || !checked.length;
    $('dataset-delete').onclick=()=>guarded(()=>deleteSelectedDatasets(checked));
  }
  function selectAll(value) {
    for(const {input} of choices) input.checked=value;
    updateSelection();
  }
  all.addEventListener('change',()=>selectAll(all.checked));
  $('dataset-clear').onclick=()=>selectAll(false);
  updateSelection();
  table.append(body);container.append(table);
  $('dataset-count').textContent=`${state.datasetCursor?'已加载 · ':''}${filtered?'匹配':'已接入'} ${body.children.length} 份`;
  if(!body.children.length)container.append(node('p',invalid?'结束时间不能早于开始时间。':state.datasetCursor?'当前已加载的数据中没有匹配项。':filtered?'没有匹配的数据。':'尚未接入数据。'));
  const more=button('加载更多',()=>loadDatasets(true));more.hidden=!state.datasetCursor;more.disabled=busy;container.append(more);
}
  function datasetStatusLabel(data) {
    if(errors[data.input_availability])return errors[data.input_availability];
    return data.input_availability==='missing'?'原始输入缺失，请重新接入':labels[data.status] || data.status;
  }
  function datasetCanAnalyze(data) {
    if(data.input_availability && data.input_availability!=='registered')return false;
    return ['ready','completed'].includes(data.status) ||
      (data.download_on_analysis && !data.auxiliary_preparation_required && ['registered','failed','cancelled'].includes(data.status));
  }
  const CASE_SELECTION_RISK='已选用例超过 20 个，LLM 超时等风险会显著增加，可能降低分析成功率并延长分析时长。建议分批分析。';
  let casePickerDraft=null,casePickerContext=null,casePickerRiskShown=false;
  function testCasePickerContext(ids,names){return JSON.stringify([ids.slice().sort(),names,$('kind-select').value]);}
  function requiresTestCaseSelection(ids=[...$('dataset-selection').querySelectorAll('input:checked')].map(input=>input.value)){
    const sides=new Map();
    for(const id of ids){
      const role=state.datasetRoles?.[id] || 'target';
      sides.set(role,Boolean(sides.get(role) || state.datasets.find(data=>data.id===id)?.test_cases?.length));
    }
    return $('kind-select').value!=='startup' && sides.size>0 && [...sides.values()].every(Boolean);
  }
  function updateTestCaseSummary(){
    const select=$('analysis-test-case'),names=[...select.options].filter(option=>option.selected).map(option=>option.value);
    const required=requiresTestCaseSelection();
    $('analysis-test-case-count').textContent=names.length ? `已选 ${names.length} 个用例` : select.options.length ? (required?'请选择用例（必选）':'全部用例（可选筛选）') : '无可选用例';
    $('analysis-test-case-summary').textContent=names.length ? names.slice(0,3).join('、')+(names.length>3 ? ` 等 ${names.length} 个用例` : '') : select.options.length ? `共 ${select.options.length} 个可选用例，${required?'请至少选择一个':'不选择则分析全部输入'}` : '按所选数据分析全部输入';
    $('analysis-test-case-open').disabled=select.disabled;
    $('analysis-test-case-warning').hidden=names.length<=20;
    $('analysis-test-case-warning').textContent=names.length>20 ? CASE_SELECTION_RISK : '';
  }
  function filteredTestCases(){
    const query=$('case-picker-search').value.trim().toLocaleLowerCase();
    return [...$('analysis-test-case').options].map(option=>option.value).filter(name=>name.toLocaleLowerCase().includes(query));
  }
  function updateCasePickerStatus(){
    const count=casePickerDraft?.size || 0;
    const required=requiresTestCaseSelection();
    $('case-picker-status').textContent=count ? `已选择 ${count} 个用例`+(count>20 ? '。'+CASE_SELECTION_RISK : '') : required?'请至少选择一个用例':'不选择则分析全部输入';
    $('case-picker-confirm').disabled=required && !count;
    if(count>20 && !casePickerRiskShown)window.alert(CASE_SELECTION_RISK);
    casePickerRiskShown=count>20;
  }
  function renderCasePicker(){
    if(!casePickerDraft)return;
    const list=$('case-picker-list'),names=filteredTestCases();list.replaceChildren();
    for(const name of names){
      const label=node('label',undefined,'case-picker-option'),input=node('input');
      input.type='checkbox';input.value=name;input.checked=casePickerDraft.has(name);
      label.className='case-picker-option'+(input.checked?' is-selected':'');
      input.addEventListener('change',()=>{
        if(input.checked)casePickerDraft.add(name);else casePickerDraft.delete(name);
        label.className='case-picker-option'+(input.checked?' is-selected':'');updateCasePickerStatus();
      });
      label.append(input,node('span',name));list.append(label);
    }
    if(!names.length)list.append(node('p','没有匹配的用例，试试其他关键词。','case-picker-empty'));
    $('case-picker-results').textContent=`显示 ${names.length} / ${$('analysis-test-case').options.length} 个`;
    $('case-picker-all').disabled=!names.length;updateCasePickerStatus();
  }
  function openCasePicker(){
    if($('analysis-test-case').disabled)return;
    casePickerDraft=new Set([...$('analysis-test-case').options].filter(option=>option.selected).map(option=>option.value));
    casePickerRiskShown=casePickerDraft.size>20;
    casePickerContext=testCasePickerContext([...$('dataset-selection').querySelectorAll('input:checked')].map(input=>input.value),[...$('analysis-test-case').options].map(option=>option.value));
    $('case-picker-search').value='';renderCasePicker();$('case-picker-dialog').showModal();$('case-picker-search').focus();
  }
  $('analysis-test-case-open').addEventListener('click',openCasePicker);
  $('case-picker-search').addEventListener('input',renderCasePicker);
  $('case-picker-all').addEventListener('click',()=>{if(!casePickerDraft)return;for(const name of filteredTestCases())casePickerDraft.add(name);renderCasePicker();});
  $('case-picker-clear').addEventListener('click',()=>{if(!casePickerDraft)return;casePickerDraft.clear();renderCasePicker();});
  for(const id of ['case-picker-close','case-picker-cancel'])$(id).addEventListener('click',()=>$('case-picker-dialog').close());
  $('case-picker-dialog').addEventListener('close',()=>{casePickerDraft=null;casePickerContext=null;});
  $('case-picker-confirm').addEventListener('click',()=>{
    if(!casePickerDraft || (requiresTestCaseSelection() && !casePickerDraft.size))return;
    for(const option of $('analysis-test-case').options)option.selected=casePickerDraft.has(option.value);
    updateTestCaseSummary();$('case-picker-dialog').close();
  });
  function availableTestCases(ids){
    const sides={target:new Set(),baseline:new Set()};let comparison=false;
    for(const id of ids){
      const role=state.datasetRoles?.[id] || 'target';
      if(role==='baseline')comparison=true;
      for(const name of state.datasets.find(data=>data.id===id)?.test_cases || [])sides[role].add(name);
    }
    return [...sides.target].filter(name=>!comparison || sides.baseline.has(name)).sort();
  }
  function updateTestCases(){
    const select=$('analysis-test-case'),previous=[...select.options].filter(option=>option.selected).map(option=>option.value);
    const ids=[...$('dataset-selection').querySelectorAll('input:checked')].map(input=>input.value);
    const cases=availableTestCases(ids);
    const trace=$('kind-select').value==='trace' && !state.analysisTimeRange &&
      !state.datasets.some(data=>ids.includes(data.id) && datasetHasExcelWindows(data));
    const comparison=ids.some(id=>state.datasetRoles?.[id]==='baseline');
    $('analysis-scope-help').textContent=!trace ? '此类任务仅支持指定应用。' :
      $('analysis-intensity').value==='low' ? '低强度仅做预分析。要调查关注点，请选中或高强度。' :
      comparison ? '可写明本版改动、预期效果和需要核对的指标。' :
      ids.length && !cases.length ? '本次数据没有可选用例，仅支持指定应用。' :
      '单版本选择用例后可指定调查重点。比较优化收益还需选择基线。';
    if($('case-picker-dialog').open && casePickerContext!==testCasePickerContext(ids,cases)){$('case-picker-dialog').close();casePickerDraft=null;casePickerContext=null;}
    select.replaceChildren();
    for(const name of cases){const option=node('option',name);option.value=name;option.selected=previous.includes(name);select.append(option);}
    select.disabled=!cases.length;
    const required=requiresTestCaseSelection(ids);
    $('analysis-test-case-help').textContent=!ids.length?'启动分析可不选用例；其他分析在数据提供用例时选择。':
      !required?($('kind-select').value==='startup'?'启动分析无需选择用例，不选择则分析目标与基线的全部输入。':'数据未提供完整用例信息，无需选择用例，按全部输入分析。'):
      cases.length?'测试用例为必选；每侧数据先合并用例，对比时只展示两侧共同用例。':'目标与基线没有共同用例，不能创建对比分析。';
    $('analysis-submit').disabled=!capability('analyze') || Boolean(required && ids.some(id=>state.datasetRoles?.[id]==='baseline') && !cases.length);
    updateTestCaseSummary();
  }
  function datasetName(data) {
    return data.name || (data.assets || []).slice(0,3).map(asset=>asset.name).join('；') || data.id;
  }
  function datasetDescription(data) {
    const created=data.created ? new Date(data.created*1000).toLocaleString('zh-CN') : '';
    const selection=data.trace_selection;
    const summary=selection?.mode==='excel' && selection.unique_count!==undefined ? `清单 ${selection.unique_count} 项，命中 ${selection.matched_count}，未找到 ${selection.missing_names?.length || 0}，跳过 ${selection.skipped_traces || 0} 份 Trace` : '';
    return [created,data.id.slice(-8),data.trace_count!==undefined?`${data.trace_count} 份 Trace`:'',summary,...(data.preparation_warnings || []).map(row=>row.message)].filter(Boolean).join(' · ');
  }
  function chooseDatasetForAnalysis(id) {
    const data=state.datasets.find(item=>item.id===id);
    if(!data || !datasetCanAnalyze(data)) throw new Error('数据尚未准备完成，请先查看准备任务。');
    for(const input of $('dataset-selection').querySelectorAll('input')) input.checked=input.value===id;
    submissionProject();updateProfiles();updateTestCases();tab('analysis');notice('已选择：'+datasetName(data)+'。可再勾选需要对比的基线数据。');
  }
  $('analysis-dataset-filter').addEventListener('input',()=>{
    state.datasetPage=0;
    renderDatasets();
  });
  function renderDatasets() {
  renderDatasetManager();
  const selected = new Set([...$('dataset-selection').querySelectorAll('input:checked')].map(x => x.value));
  state.datasetRoles ||= {};
  for(const select of $('dataset-selection').querySelectorAll('select')) state.datasetRoles[select.dataset.id]=select.value;
  $('dataset-selection').replaceChildren();
  const ready = state.datasets.filter(datasetCanAnalyze);
  const filter=$('analysis-dataset-filter').value.trim().toLowerCase();
  const matchesFilter=data=>!filter || [data.id,datasetName(data),...(data.assets || []).map(asset=>asset.name)]
    .some(value=>String(value || '').toLowerCase().includes(filter));
  const matching=ready.filter(matchesFilter);
  const hiddenSelected=filter?ready.filter(data=>selected.has(data.id) && !matchesFilter(data)).length:0;
  const visibleIndex=new Map(matching.map((data,index)=>[data.id,index]));
  const pageSize=10;
  state.datasetPage=Math.min(state.datasetPage || 0,Math.max(0,Math.ceil(matching.length/pageSize)-1));
  for (const data of ready) {
    const label = node('label',undefined,'check'); const input = node('input'); input.type = 'checkbox'; input.value = data.id; input.checked = selected.has(data.id);
    input.addEventListener('change',() => guarded(async () => {
      state.datasetRoles ||= {};
      if(input.checked && !state.datasetRoles[data.id]) {
        const others=[...$('dataset-selection').querySelectorAll('input:checked')].filter(item=>item!==input);
        state.datasetRoles[data.id]=others.length ? 'baseline' : 'target';
      }
      const role=input.parentElement?.querySelector?.('select');
      if(role && state.datasetRoles[data.id]) role.value=state.datasetRoles[data.id];
      submissionProject(); updateProfiles();updateTestCases();
    }));
    label.hidden=Math.floor(visibleIndex.get(data.id)/pageSize)!==state.datasetPage;
    const role=node('select');role.dataset.id=data.id;role.setAttribute('aria-label',datasetName(data)+'在本次分析中的角色');
    for(const [value,title] of [['target','目标'],['baseline','基线']]) {const option=node('option',title);option.value=value;role.append(option);}
    role.value=state.datasetRoles[data.id] || 'target';role.addEventListener('change',()=>{state.datasetRoles[data.id]=role.value;updateTestCases();});
      label.append(input,node('span',datasetName(data)+' · '+datasetDescription(data)+(state.recentDatasetIds?.has(data.id)?' · 本次接入':'')),role); $('dataset-selection').append(label);
  }
    if (!matching.length && state.datasetCursor) $('dataset-selection').append(node('p','正在读取更多已准备数据…'));
    else if (!ready.length) $('dataset-selection').append(node('p','尚无可分析的数据，请先上传 Trace 或创建版本数据。'));
    else if (!matching.length) $('dataset-selection').append(node('p','没有匹配的已准备数据。'));
  const pager=node('div',undefined,'row');
  const previous=button('上一页',()=>{state.datasetPage--;renderDatasets();});previous.disabled=!state.datasetPage;
  const next=button('下一页',async()=>{
    const nextPage=state.datasetPage+1;
    if(state.datasetCursor) await completeDatasetPages();
    if($('analysis-dataset-filter').value.trim().toLowerCase()!==filter) return;
    if(nextPage*pageSize<state.datasets.filter(data=>datasetCanAnalyze(data) && matchesFilter(data)).length) state.datasetPage=nextPage;
    renderDatasets();
  });next.disabled=(state.datasetPage+1)*pageSize>=matching.length && !state.datasetCursor;
  const count=state.datasetCursor?'正在读取更多已准备数据…':`第 ${state.datasetPage+1} / ${Math.max(1,Math.ceil(matching.length/pageSize))} 页 · ${filter?'匹配':'共'} ${matching.length} 份`;
  pager.append(previous,node('span',hiddenSelected?`${count} · 筛选外仍选中 ${hiddenSelected} 份`:count),next);$('dataset-selection').append(pager);
  updateTestCases();
  updateProfiles();
}
async function loadJobs(more = false, generation = state.generation, poll = false) {
  const suffix = more && state.jobCursor ? '&cursor=' + encodeURIComponent(state.jobCursor) : '';
  const queryRevision = state.jobQueryRevision || 0;
  const query = $('job-search').value.trim();
  const status = $('job-status-filter').value;
  const statusFilter = status ? '&status='+encodeURIComponent(status) : '';
  const filters = (query ? '&q='+encodeURIComponent(query) : '') + statusFilter;
  const scope = state.assistantJobScope || {};
  const scopedFilters = Object.entries(scope).map(([key,value]) => '&'+key+'='+encodeURIComponent(value)).join('');
  const path=`/jobs?limit=20${filters}${scopedFilters}${suffix}`;
  const search=state.jobSearch;
  if(poll && !more && query && search?.path===path && Date.now()-search.refreshedAt<jobSearchRefreshMs) {
    const activeIds=state.jobs.filter(job=>!terminalJobStatuses.includes(job.status) ||
      ['archiving','restoring'].includes(job.result_storage?.state)).map(job=>job.id);
    if(!activeIds.length) return;
    const refreshed=new Map();
    for(let offset=0; offset<activeIds.length; offset+=100) {
      const batch=activeIds.slice(offset,offset+100);
      const ids=batch.map(id=>'&job_id='+encodeURIComponent(id)).join('');
      const {body}=await pollRead(`/jobs?limit=100${statusFilter}${ids}`);
      if(generation!==state.generation || queryRevision!==(state.jobQueryRevision || 0) || search!==state.jobSearch) return;
      for(const id of batch) refreshed.set(id,null);
      for(const job of rows(body,'jobs')) refreshed.set(job.id,job);
    }
    state.jobs=state.jobs.map(job=>refreshed.has(job.id)?refreshed.get(job.id):job).filter(Boolean);
    renderJobs();updateAssistantJobs();
    return;
  }
  const result=more?await request(path):await listPage('/jobs',path,poll);
  if(queryRevision !== (state.jobQueryRevision || 0) || generation !== state.generation) return;
  if(!more && (result || search?.path===path)) state.jobSearch=query?{path,refreshedAt:Date.now()}:null;
  if(!result) return;
  const items=rows(result,'jobs');
  state.jobs=more?merge(items,state.jobs):poll?replaceListHead(state.jobs,items,state.jobHead,result.next_cursor):items;
  if(!more) state.jobHead=new Set(items.map(item=>item.id));
  if (!poll || !state.jobCursor) state.jobCursor = result.next_cursor || null;
  $('jobs-more').hidden = !state.jobCursor; renderJobs();updateAssistantJobs();
}
async function submitJobAction(job,action) {
  if(action==='rerun' && !state.reruns.has(job.id)) state.reruns.set(job.id,randomId());
  return request(`/jobs/${encodeURIComponent(job.id)}/${action}`,{method:'POST',body:action==='rerun' ? {request_key:state.reruns.get(job.id)} : {}});
}
function jobActions(job, only) {
  const row = node('div',undefined,'row'); const actions = job.allowed_actions || [];
  if(only) return jobActions({...job,allowed_actions:actions.filter(action => action === only),error_code:only==='resume' ? job.error_code : null});
  for(const [action,title] of [['archive','归档结果'],['load-results','加载结果']]) {
    if(actions.includes(action)) row.append(button(title,async () => {
      if(action==='archive' && !confirm('归档校验成功后将释放本机报告及结果文件，保留任务记录。是否继续？')) return;
      await submitJobAction(job,action);
      notice(action==='archive' ? '归档已开始，完成后释放本机结果空间。' : '加载已开始，完成后可通过原任务查看报告。');
      await loadJobs();if(state.detailJob===job.id && !$('job-detail').hidden) await showJob(job.id,{refresh:true});
    }));
  }
  if (actions.includes('regenerate-version-summary')) row.append(button('检查并重新生成版本总结',async () => {await submitJobAction(job,'regenerate-version-summary');await loadJobs();}));
  if (actions.includes('cancel')) row.append(button('请求取消',async () => {await submitJobAction(job,'cancel'); await loadJobs();}));
  if (actions.includes('resume')) row.append(button('恢复原任务',async () => {await submitJobAction(job,'resume'); await loadJobs();}));
  else if(job.kind==='analysis' && job.error_code==='analysis_engine_changed' && (actions.includes('rerun') || only==='resume')) row.append(button('恢复原任务',() => notice(errors.analysis_engine_changed)));
  if (actions.includes('rerun')) row.append(button('重新分析（新任务）',async () => {
    const result = await submitJobAction(job,'rerun');
    await loadJobs();if(state.detailJob===job.id && !$('job-detail').hidden) await showJob(job.id,{refresh:true});
    notice('新任务已接受，原任务及报告保留。重复点击返回同一新任务；再次分析可从新任务发起。');
  }));
  if(canSetResultExemption(job)) row.append(cleanupButton('jobs',job));
  if(actions.includes('delete')) row.append(button('删除任务',async () => {
    if(!confirm('永久删除此任务、报告、归档副本和不再被其他任务使用的本地输入及过程数据。共享目录原文件不会删除。此操作不可撤销，是否继续？')) return;
    await request(`/jobs/${encodeURIComponent(job.id)}`,{method:'DELETE'});
    if(state.detailJob===job.id) closeJobDetail();
    if(state.selectedJob===job.id) {state.selectedJob=null;const conversation=assistantConversations.find(item=>item.id===state.assistantConversation);if(conversation?.selectedJob===job.id)conversation.selectedJob=null;}
    state.jobs=state.jobs.filter(item=>item.id!==job.id);
    await loadJobs();await loadDatasets();
    notice('任务及其独占数据已删除；共享原文件和其他任务使用的数据已保留。');
  }));
  return row;
}
function jobStatus(job) {
  if(job.scheduled_at && ['queued','accepted','ready'].includes(job.status) && !job.cancel_requested) return `预约执行：${new Date(job.scheduled_at*1000).toLocaleString()}${job.scheduled_at*1000<=Date.now() ? '（已到时间，等待资源）' : ''}`;
  const storage=job.result_storage?.state;
  if(!job.cancel_requested&&job.status==='running'&&['summarizing','summary_finalization'].includes(job.progress?.execution_progress?.stage))return '总结中';
  if(storage && storage!=='local') return `${labels[job.status] || '状态待确认'} · ${{archived:'结果已归档',archiving:'正在归档',restoring:'正在加载',archive_failed:'归档失败',restore_failed:'加载失败'}[storage] || '存储状态待确认'}`;
  return job.cancel_requested && !['cancelled','completed','partial','failed'].includes(job.status)
    ? '正在停止（尚未确认退出）' : labels[job.status] || '状态待确认';
}
function jobTitle(job) {return job.display_name || (job.trace_names || []).join('、') || (job.kind === 'prepare' ? '数据准备' : 'Trace 分析');}
function durationText(seconds) {
  const value=Math.max(0,Math.round(seconds));
  if(value<60) return `${value} 秒`;
  const minutes=Math.floor(value/60);
  if(minutes<60) return value%60 ? `${minutes} 分 ${value%60} 秒` : `${minutes} 分钟`;
  const hours=Math.floor(minutes/60);
  return minutes%60 ? `${hours} 小时 ${minutes%60} 分` : `${hours} 小时`;
}
// A throughput estimate, not a deadline: the current stage's own count refines
// the step position, and no figure is shown before the ratio means anything.
function progressEta(job,steps,execution,progress) {
  if(execution.stage==='input_discovery'||execution.frame_progress) return '';
  const resources=progress.resources || {};
  const elapsed=Number.isFinite(job.elapsed_seconds) ? job.elapsed_seconds
    : Number.isFinite(resources.elapsed_seconds) ? resources.elapsed_seconds : null;
  if(elapsed===null || elapsed<=0) return '';
  const within=Number.isFinite(execution.total) && execution.total>0 && Number.isFinite(execution.finished)
    ? Math.min(1,Math.max(0,execution.finished/execution.total)) : 0;
  const fraction=(steps.step_index-1+within)/steps.step_total;
  if(fraction<=0.1) return `已用 ${durationText(elapsed)} · 估算中`;
  const remaining=Math.max(0,elapsed*(1-fraction)/fraction);
  return remaining<30 ? `已用 ${durationText(elapsed)} · 即将完成`
    : `已用 ${durationText(elapsed)} · 约剩 ${durationText(remaining)}`;
}
function progressNode(job) {
  const progress=job.progress || {}, execution=progress.execution_progress || {};
  const stage=execution.stage || progress.phase;
  const done=execution.finished ?? (progress.phase==='prepare' ? progress.prepared_files : progress.downloaded_files);
  const total=execution.total ?? (progress.phase==='prepare' ? progress.prepare_total : progress.total_files);
  const unit=execution.unit==='files' ? ' 个文件' : execution.unit==='startups' ? ' 次启动' : execution.unit==='windows' ? ' 个窗口' : execution.unit==='traces' || stage==='parse' ? ' 份 Trace' : ['investigate','deep_evidence'].includes(stage) ? ' 帧' : '';
  // Ordered task steps come from the backend; without them the stage's own
  // count is still all there is to show.
  const steps=Number.isInteger(execution.step_index) && Number.isInteger(execution.step_total) && execution.step_total>0 ? execution : null;
  const box=node('div',undefined,'task-progress');
  const terminal=terminalJobStatuses.includes(job.status);
  if(!terminal&&['summarizing','summary_finalization'].includes(stage)) {
    box.append(node('span',job.report_artifact_id?'阶段报告已可下载，最终结论将在总结完成后发布':'正在准备阶段报告，结论将持续更新','summary-report-notice'));
    const detail=execution.platform_progress,frames=execution.frame_progress;
    if(frames) {
      const platform=({harmony:'鸿蒙',guest:'卓易通客体',android:'安卓'})[frames.platform] || frames.platform;
      const reason=frames.stop_reason==='rate_limited'?' · 模型连续限流，已停止新派发'
        :frames.rate_limit_retries?' · 模型限流，等待重试（第 '+frames.rate_limit_retries+' 次）'
        :frames.waiting_model?' · 等待模型响应':'';
      box.append(node('span',(platform?platform+' · ':'')+'逐帧调查已处理 '+frames.finished+'/'+(frames.total-frames.deferred)
        +' 帧，其中失败 '+frames.failed+' 帧，另有 '+frames.deferred+' 帧暂缓'+reason,'task-step'));
    } else if(detail) {
      const platform=({harmony:'鸿蒙',guest:'卓易通',android:'安卓'})[detail.platform] || detail.platform;
      box.append(node('span',`${platform} · 已完成 ${detail.finished}${Number.isFinite(detail.total)?'/'+detail.total:''} 个操作`,'task-step'));
    }
    if(execution.refresh_error)box.append(node('span','本次报告刷新暂未成功，分析继续；可下载上一份已发布报告。','muted'));
  }
  if(steps) box.append(node('span',`步骤 ${steps.step_index}/${steps.step_total}${steps.step_label ? ' · '+steps.step_label : ''}`,'task-step'));
  const scanText=stage==='input_discovery' ? ` · 已找到操作文件 ${execution.found_operations ?? 0} 个、inode 文件 ${execution.found_inode ?? 0} 个、.sys 文件 ${execution.found_sys ?? 0} 个` : '';
  const stageText=`${stageLabel(stage)}${scanText}${stage!=='input_discovery' && !execution.frame_progress && Number.isFinite(done) ? ` · ${done}${Number.isFinite(total) ? '/'+total : ''}${unit}` : ''}`;
  box.append(node('span',steps ? '本阶段 · '+stageText : stageText));
  if(stage==='download' && progress.current_file)box.append(node('span',`${progress.current_file}${Number.isFinite(progress.downloaded_bytes)?' · '+(progress.downloaded_bytes/1048576).toFixed(1)+' MiB':''}`));
  if(['input_discovery','input_identity','input_hash'].includes(stage) && progress.current_file)box.append(node('span',progress.current_file));
  if(!terminal && stage==='parse' && execution.current_file)box.append(node('span',`等待解析返回：${execution.current_file} · ${execution.wait_elapsed_s ?? 0} 秒 · 已派发 ${execution.in_flight ?? 0} 份${execution.queued ? ' · 待派发 '+execution.queued+' 份' : ''}`));
  if(steps && !terminal) {const eta=progressEta(job,steps,execution,progress);if(eta) box.append(node('span',eta,'task-eta'));}
  if(!terminal && execution.frame_progress) {
    const frames=execution.frame_progress,count=frames.total-frames.deferred;
    if(count>0) {const bar=node('progress');bar.max=count;bar.value=frames.finished;bar.setAttribute('aria-label','逐帧调查进度');box.append(bar);}
  }
  else if(!terminal && steps && stage!=='input_discovery') {const bar=node('progress');bar.max=steps.step_total;bar.value=Math.min(steps.step_index,steps.step_total);bar.setAttribute('aria-label','任务整体进度');box.append(bar);}
  else if(!terminal && stage!=='input_discovery' && Number.isFinite(total) && total>0 && Number.isFinite(done)) {const bar=node('progress');bar.max=total;bar.value=Math.min(done,total);bar.setAttribute('aria-label','当前阶段进度');box.append(bar);}
  return box;
}
function onlineReportLink(artifactId) {
  const link=node('a','在线查看');
  link.href='/reports/'+encodeURIComponent(artifactId);
  link.target='_blank';
  link.rel='noopener noreferrer';
  link.title='在新窗口查看报告';
  return link;
}
function canSetResultExemption(job) {
  return job.kind==='analysis' && (state.user?.admin || state.user?.id===job.creator) &&
    !['task_deletion_pending','task_deletion_failed'].includes(job.error_code);
}
function renderJobs() {
  const list = $('jobs-list'); list.replaceChildren();
  $('jobs-count').textContent = `已加载 ${state.jobs.length} 条记录`;
  if (!state.jobs.length) {const row = node('tr');const cell = node('td','没有匹配的任务记录。','empty-table');cell.setAttribute('colspan','6');row.append(cell);list.append(row);}
  for (const job of state.jobs) {
    const row = node('tr');row.dataset.jobId = job.id;
    const status = node('td');status.append(node('span',jobStatus(job),`status status-${job.cancel_requested && !['cancelled','completed','partial','failed'].includes(job.status) ? 'stopping' : job.status}`),progressNode(job));
    const title = node('td',undefined,'run-title');const link = button(jobTitle(job),() => showJob(job.id));link.className = 'run-link';link.title = jobTitle(job);title.append(link,node('span',`${job.kind === 'prepare' ? '数据准备' : '分析'} · ${job.id.slice(-8)}`,'run-id'));title.title = job.id;
    const actor = node('td',job.creator_name || job.creator || '—','run-actor');actor.title = job.creator_name || job.creator || '';
    const created = node('td',new Date(job.created*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}),'run-time');created.title = new Date(job.created*1000).toLocaleString('zh-CN');
    const elapsed = node('td',Number.isFinite(job.elapsed_seconds) ? `${job.elapsed_seconds.toFixed(1)} s` : '—','run-duration');
    const actions = node('td',undefined,'run-actions');actions.append(button('详情',() => showJob(job.id)));
    if(job.report_artifact_id) {
      const download=node('a','下载');
      download.href=API+`/artifacts/${encodeURIComponent(job.report_artifact_id)}/download`;
      download.setAttribute('download','');
      actions.append(onlineReportLink(job.report_artifact_id),download);
    }
    const available=job.allowed_actions || [];
    if(job.cleanup_exempt) title.append(node('span','已豁免清理','cleanup-mark'));
    if(available.length || canSetResultExemption(job)) {const more = node('details',undefined,'actions-menu');more.append(node('summary','更多'));const menu=jobActions(job);menu.className='action-options';more.append(menu);actions.append(more);}
    row.append(status,title,actor,created,elapsed,actions);list.append(row);
  }
}
async function showJob(id,{refresh=false}={}) {
  // Only an explicitly visible task page can own the detail overlay.
  if(!state.user || $('workspace').hidden || state.activeTab!=='jobs' || $('tab-jobs').hidden) return;
  const generation = state.generation;
  const revision = ++state.detailRevision;
  if(state.detailJob !== id) {$('job-detail-content').replaceChildren(); $('artifact-list').replaceChildren();}
  state.detailJob = id;
  const path=`/jobs/${encodeURIComponent(id)}`;
  const read=refresh?async path=>(await pollRead(path)).body:request;
  const [detail,artifacts] = await Promise.all([read(path),read(path+'/artifacts')]);
  if (generation !== state.generation || state.detailJob !== id || revision !== state.detailRevision || !state.user || $('workspace').hidden || state.activeTab!=='jobs' || $('tab-jobs').hidden) return;
  $('job-detail').hidden = false; $('job-detail-backdrop').hidden = false; $('job-detail-content').replaceChildren();
  const savedJob = detail.job || detail;
  const job = {...savedJob,report_artifact_id:rows(artifacts,'artifacts').find(item=>item.media_type==='text/html')?.id || savedJob.report_artifact_id};
  $('job-detail-content').append(node('h3',jobTitle(state.jobs.find(item => item.id === id) || job)),node('p',`${job.id} · ${jobStatus(job)}`,'detail-identity'),jobActions(job));
  const related = detail.related_ids;
  if (related) {
    const card = node('section',null,'job-creation-choices');
    const list = node('dl');
    for (const [label,ids] of [['项目',[job.project_id]],['数据集',related.dataset_ids],
      ['引擎运行',[related.engine_run_id]],['引擎请求',[related.engine_request_id]],['报告修订',related.report_revision_ids]]) {
      const values = ids.filter(Boolean);
      if (values.length) list.append(node('dt',label),node('dd',values.join('、')));
    }
    card.append(node('h4','关联标识'),list);$('job-detail-content').append(card);
  }
  if((detail.creation_choices || []).length) {
    const card=node('section',null,'job-creation-choices');card.append(node('h4','创建时的选择'));
    const list=node('dl');
    for(const choice of detail.creation_choices) list.append(node('dt',choice.label),node('dd',choice.value));
    card.append(list);$('job-detail-content').append(card);
  }
  const storage=job.result_storage;
  if(storage && storage.state!=='local') {
    $('job-detail-content').append(node('p',storage.state==='archived' ? '结果保存在归档服务器；加载后可在线查看和下载，无需重新分析。' : `结果传输：${(storage.finished_bytes/1048576).toFixed(1)} / ${(storage.total_bytes/1048576).toFixed(1)} MiB`));
    if(storage.error_code) $('job-detail-content').append(node('p',errors[storage.error_code] || `结果传输未完成：${storage.error_code}。原始有效结果仍保留，可重试。`));
  }
  $('job-detail-content').append(progressNode({...job,progress:detail.progress || job.progress}));
  if(detail.progress) {
    const progress = detail.progress, resources = progress.resources || {};
    $('job-detail-content').append(progressNode(detail));
    if(Number.isFinite(resources.elapsed_seconds)) $('job-detail-content').append(node('p',`本次执行已用 ${resources.elapsed_seconds.toFixed(1)} 秒`));
    for(const error of progress.input_errors || []) $('job-detail-content').append(node('p',
      `${error.name || '输入文件'}：${error.message || errors[error.error_code] || error.error_code}`));
  }
  if(job.error_code) $('job-detail-content').append(node('p',errors[job.error_code] || `任务信息：${job.error_code}`));
  if(detail.analysis_diagnostic?.resource_limit_kind === 'memory') {
    const metric=detail.analysis_diagnostic.memory_metric === 'uss' ? '任务进程树独占内存（USS）' : '任务内存';
    $('job-detail-content').append(node('p',`${metric}超过服务配置的内存预算，分析已停止。`));
  }
  if(detail.analysis_diagnostic?.resource_limit_kind === 'wall_time') {
    const diagnostic=detail.analysis_diagnostic;
    $('job-detail-content').append(node('p',`任务已运行 ${Math.round(diagnostic.time_observed_seconds)} 秒，超过配置的整体运行时限 ${diagnostic.time_budget_seconds} 秒。`));
  }
  if(['output_size','disk_free','cpu_time','process_count'].includes(detail.analysis_diagnostic?.resource_limit_kind)) {
    const reason={output_size:'分析结果超出服务容量限制',disk_free:'工作区空间不足',cpu_time:'分析超出服务计算限额',process_count:'任务进程数超出服务上限'}[detail.analysis_diagnostic.resource_limit_kind];
    $('job-detail-content').append(node('p',`${reason}，请联系平台维护人员。`));
  }
  if(job.status === 'completed') $('job-detail-content').append(node('p','本轮执行结束；是否充分检查须看报告中的证据、覆盖与预算限制，未知不等于正常或已排除。'));
  if(detail.progress?.input_notice?.message) $('job-detail-content').append(node('p',detail.progress.input_notice.message));
  if(job.cancel_requested && !['cancelled','completed','partial','failed'].includes(job.status)) $('job-detail-content').append(node('p','停止请求已保存，等待后台确认进程退出。'));
  // Internal coverage and failure diagnostics stay in the backend, not the user-facing reply.
  const analysisError = detail.analysis_diagnostic?.analysis_error_code;
  if(analysisError && !job.error_code) $('job-detail-content').append(node('p',errors[analysisError] || '部分分析未完成。'));
  if (job.status === 'partial' || detail.progress?.incomplete_coverage || job.progress?.incomplete_coverage) {
    const progress=detail.progress || job.progress;
    const gaps=progress?.goal_outcome?.platforms;
    if (gaps) {
      const names={default:'分析目标',harmony:'鸿蒙',guest:'卓易通客体',android:'安卓'};
      for (const [platform,reason] of Object.entries(gaps)) {
        $('job-detail-content').append(node('p',`${names[platform] || platform}存在未覆盖范围。\n${reason}`));
      }
    }
    if (!gaps || progress?.input_error_count) $('job-detail-content').append(node('p','部分来源未完成；已生成的结果不代表全部输入已检查。'));
  }
  if (job.status === 'recovery_required') $('job-detail-content').append(node('p','任务失联，等待明确恢复。恢复沿用原任务和预算；重新分析会建立新任务。'));
  if((detail.attempts || []).length) {
    $('job-detail-content').append(node('h3','执行尝试（最新在前）'));
    for(const attempt of detail.attempts) $('job-detail-content').append(node('p',`第 ${attempt.number} 次 · ${labels[attempt.status] || '状态待确认'} · ${stageLabel(attempt.phase,'尚未开始')} · ${new Date(attempt.started*1000).toLocaleString('zh-CN')}${attempt.finished ? ' → ' + new Date(attempt.finished*1000).toLocaleString('zh-CN') : ''}${attempt.reason ? ' · ' + attempt.reason : ''}`));
    if(detail.attempts_truncated) $('job-detail-content').append(node('p','仅显示最近 20 次执行尝试。'));
  }
  $('artifact-list').replaceChildren();
  for (const artifact of rows(artifacts,'artifacts')) {
    if(['result.json','analysis.json'].includes(artifact.name)) continue;
    const row = node('p'); row.append(node('span',artifact.name + ' '));
    if ((artifact.allowed_actions || []).includes('download')) {const link = node('a','下载'); link.href = API + `/artifacts/${encodeURIComponent(artifact.id)}/download`; link.setAttribute('download',''); row.append(link);}
    $('artifact-list').append(row);
  }
  if (!rows(artifacts,'artifacts').length) $('artifact-list').append(node('p',storage?.state==='archived' || storage?.state==='restoring' || storage?.state==='restore_failed' ? '结果已归档，请使用“加载结果”，不需要重新分析。' : '暂无已发布产物；失败或取消的任务可能没有报告。证据不足的已完成分析仍可报告其缺口。'));
  // An actually displayed, user-selected task is a report context choice.
  // Background refreshes may never replace the current conversation's choice.
  if(!refresh && job.id===id) {
    state.selectedJob=id;
    const conversation=assistantConversations.find(item=>item.id===state.assistantConversation);
    if(conversation)conversation.selectedJob=id;
  }
  return job;
}
function showPassword() {$('workspace').hidden = true; $('password-panel').hidden = false; $('password-current').focus();}
async function loadUsers() {
  const users=rows(await request('/admin/users'),'users');
  const list=$('users-list');list.replaceChildren();
  for(const user of users) {
    const row=node('div',undefined,'row');
    const path='/admin/users/'+encodeURIComponent(user.id);
    const label=node('span',user.username+' · '+(user.admin?'管理员':'普通用户')+(user.enabled?'':' · 已禁用'));
    label.append(node('small',user.id,'muted'));row.append(label);
    if(user.enabled) {
      const role=user.admin?'取消管理员':'设为管理员';
      row.append(button(role,async()=>{
        if(!window.confirm(`${role}：${user.username}？该账号需要重新登录。`))return;
        await request(path+'/admin',{method:'POST',body:{admin:!user.admin,revision:user.revision}});
        if(user.id===state.user.id)signedOut();else await loadUsers();
      }));
      if(user.id!==state.user.id) {
        row.append(button('重置密码',async()=>{
          const input=node('input');input.type='password';input.autocomplete='new-password';input.placeholder='输入一次性密码';
          const editor=node('div',undefined,'row');
          editor.append(input,button('确认重置',async()=>{
            if(!input.value)throw new Error('请输入一次性密码。');
            await request(path+'/reset',{method:'POST',body:{password:input.value}});
            await loadUsers();notice('密码已重置，对方下次登录时须修改密码。');
          }),button('取消',()=>editor.remove()));
          row.querySelector('div')?.remove();row.append(editor);input.focus();
        }),button('禁用',async()=>{
          if(!window.confirm(`禁用 ${user.username}？其会话将失效，运行中的任务会请求取消。`))return;
          await request(path+'/disable',{method:'POST',body:{}});await loadUsers();await loadResources();
        }));
      }
    }
    list.append(row);
  }
}

$('audit-refresh').addEventListener('click',()=>guarded(async()=>{
  const result=await request('/admin/audit?latest=true');
  $('audit-list').replaceChildren(...result.items.map(item=>node('p',`${new Date(item.created*1000).toLocaleString()} · ${item.actor || '系统'} · ${item.action} · ${item.object_id || '—'}`)));
}));
$('projects-refresh').addEventListener('click',()=>guarded(async()=>{
  const projects=rows(await request('/projects'),'projects');
  const list=$('admin-projects');list.replaceChildren();
  for(const project of projects) {
    const row=node('div',undefined,'row');row.append(node('span',project.name));
    if(project.id!==state.project?.id)row.append(button('删除空项目',async()=>{
      if(!window.confirm(`确认删除空项目「${project.name}」？`))return;
      await request('/projects/'+encodeURIComponent(project.id),{method:'DELETE'});row.remove();
    }));
    list.append(row);
  }
}));
for(const preview of [true,false]) {
  const control=$(preview?'cleanup-preview':'cleanup-run');
  control.addEventListener('click',()=>guarded(async()=>{
    if(!preview && !window.confirm('按当前清理规则重新扫描并永久删除符合条件的数据？此操作不可撤销。'))return;
    $('cleanup-run').hidden=true;
    $('cleanup-result').textContent=preview?'正在统计…':'正在清理…';
    try {
      const result=await request('/maintenance/cleanup?dry_run='+preview,{method:'POST'});
      const count=preview?result.candidate_files:result.removed_files;
      const size=preview?result.candidate_bytes:result.removed_bytes;
      $('cleanup-result').textContent=`${preview?'预计清理':'已清理'} ${count} 个文件，${clusterBytes(size)}，跳过 ${result.skipped} 项。异常分类：${Object.keys(result.errors).join('、') || '无'}`;
      $('cleanup-run').hidden=!preview;
    } catch(error) {$('cleanup-result').textContent=error.message;}
  }));
}
let clusterPerformancePending=false;
let storageReadAt=0,storageGeneration;
// The left aisle is continuous even where desks wrap below the storage wall.
function petRoute(from,to,aisle,speed) {
  const points=from.y===to.y ? [to] : [{x:aisle,y:from.y},{x:aisle,y:to.y},to];
  const legs=[];
  for(const point of points) {
    const distance=Math.hypot(point.x-from.x,point.y-from.y);
    if(distance) legs.push({from,to:point,duration:1000*distance/speed});
    from=point;
  }
  return legs;
}

function walkPet(pet,from) {
  const dog=pet.id==='studio-dog';
  const room=pet.parentElement.getBoundingClientRect();
  const home={x:room.width*(dog ? .16 : .74),y:dog ? room.height+36 : room.width*62/480};
  from=from || home;
  const work=$('codrax-slots').children,rest=$('rest-slots').children;
  const zones=[];
  if(work.length) zones.push(work);
  if(rest.length) zones.push(rest);
  if(from.y!==home.y) zones.push(null);
  const zone=zones[Math.floor(Math.random()*zones.length)];
  let to=home;
  if(zone) {
    const desk=zone[Math.floor(Math.random()*zone.length)].getBoundingClientRect();
    // Stop on opposite sides of the desk, inside the clear strip above its load label.
    to={x:desk.left-room.left+desk.width*(dog ? .23 : .77),y:desk.top-room.top-6};
  } else if(!zones.length) {
    to={x:room.width*(from.x<room.width/2 ? .74 : .26),y:home.y};
  }
  const legs=petRoute(from,to,pet.clientWidth/2+6,dog ? 48 : 40);
  walkRoute(pet,legs,to,3000+Math.random()*3000,()=>walkPet(pet,to));
}

function walkRoute(actor,legs,to,pause,done) {
  const position=p=>'translate('+p.x+'px,'+p.y+'px)';
  function advance() {
    const leg=legs.shift();
    actor.classList.toggle('walking',!!leg);
    if(leg) actor.dataset.direction=leg.to.x===leg.from.x
      ? (leg.to.y>leg.from.y?'down':'up') : (leg.to.x>leg.from.x?'right':'left');
    const frames=leg ? [position(leg.from),position(leg.to)] : [position(to),position(to)];
    const motion=actor.animate({transform:frames},{duration:leg ? leg.duration : pause,fill:'forwards'});
    motion.onfinish=()=>{
      motion.cancel();
      if(leg) advance();
      else done();
    };
  }
  advance();
}

// A visual round trip only. Read the current desks once per trip, without polling.
async function routeCourier(actor,toWork) {
  const pick=items=>items[Math.floor(Math.random()*items.length)];
  const roles=['office','operation','version'].filter(role=>
    role!==actor.dataset.role && $('studio-'+role).getAttribute('class')!=='absent');
  const role=pick(roles);
  const origin=$('studio-'+role).parentElement;
  const eligible='.slot-item:is(.slot-idle,.slot-busy):not(.slot-dispatch-paused,.slot-discovered)';
  const slots=Array.from($('codrax-slots').children);
  const desks=toWork ? slots.filter(row=>row.matches(eligible)) : [];
  // Favor nearby deliveries on long floors, but allow trips to every active row.
  const nearby=desks.length && Math.random()<.65;
  const target=desks.length ? pick(nearby ? desks.filter(row=>row.offsetTop===desks[0].offsetTop) : desks)
    : $('studio-main').parentElement;
  const targetIndex=slots.indexOf(target);
  const room=actor.parentElement.getBoundingClientRect();
  const seat=origin.getBoundingClientRect(),desk=target.getBoundingClientRect();
  const start={x:seat.left+seat.width/2-room.left,y:seat.top-room.top+seat.height*.48};
  const aisle={x:start.x,y:seat.top-room.top-3};
  const end={x:desk.left+desk.width/2-room.left,y:desks.length ? desk.top-room.top-3
    : target.parentElement.getBoundingClientRect().bottom-room.top+actor.clientHeight-9};
  const speed=116;
  const legs=petRoute(start,aisle,start.x,speed);
  legs.push(...petRoute(aisle,end,desks.length ? actor.clientWidth/2+6 : end.x,speed));
  const back=legs.slice().reverse().map(({from,to,duration})=>({from:to,to:from,duration}));
  actor.dataset.role=role;
  origin.classList.add('in-transit');
  actor.classList.toggle('trace',!!desks.length);
  const walk=(path,point,wait)=>new Promise(resolve=>walkRoute(actor,path,point,wait,resolve));
  await walk(legs,end,120);
  // A status refresh can replace the row while the messenger is on the way.
  const recipient=$('codrax-slots').children[targetIndex];
  const accepted=!desks.length || (recipient?.slotId===target.slotId && recipient?.matches(eligible));
  actor.classList.toggle('handing-off',accepted);
  await walk([],end,850);
  actor.classList.remove('handing-off','trace');
  actor.classList.toggle('returning',accepted);
  await walk(back,start,180);
  origin.classList.remove('in-transit');
  actor.classList.remove('returning');
  actor.classList.add('resting');
  await walk([],start,1600+Math.random()*2300);
  actor.classList.remove('resting');
  routeCourier(actor,!desks.length);
}

if(typeof ResizeObserver!=='undefined') {
  const pets=[$('studio-cat'),$('studio-dog')],courier=$('studio-courier');
  // Discard old coordinates when a row wraps, details expand or a zone disappears.
  function resetRoutes() {
    for(const actor of [...pets,courier]) {
      for(const motion of actor.getAnimations()) motion.cancel();
      actor.classList.remove('walking');
    }
    if(courier.dataset.role) $('studio-'+courier.dataset.role).parentElement.classList.remove('in-transit');
    delete courier.dataset.role;
    courier.classList.remove('handing-off','trace','returning','resting');
    if(document.hidden || !courier.clientWidth) return;
    for(const pet of pets) walkPet(pet);
    routeCourier(courier,Math.random()<.5);
  }
  const layout=new ResizeObserver(resetRoutes);
  for(const area of [courier,pets[0].parentElement,$('studio-orders').parentElement,$('studio-work'),$('codrax-slots'),$('rest-slots')]) layout.observe(area);
  document.addEventListener('visibilitychange',resetRoutes);
}
function studioLighting(hour) {
  const phase=hour<6 || hour>=20?'night':hour<8?'dawn':hour<17?'day':'dusk';
  $('studio').setAttribute('data-light',phase);
  $('studio-time').textContent=({night:'夜间',dawn:'清晨',day:'白天',dusk:'黄昏'})[phase]+' · 本地时间';
}
function refreshCluster(generation=state.generation,poll=false) {
  studioLighting(new Date().getHours());
  if(!poll || storageGeneration!==generation || Date.now()-storageReadAt>=60000) loadStudioStorage(generation);
  return Promise.all([loadClusterPerformance(generation,poll),loadCodraxSlots(generation,poll)]);
}
async function loadStudioStorage(generation) {
  if(storageGeneration!==generation) $('studio-storage').replaceChildren();
  storageGeneration=generation;
  storageReadAt=Date.now();
  try {
    const sample=await request('/cluster/storage');
    if(generation!==state.generation) return;
    const names={workspace:'工作区',results:'分析结果',checkpoints:'检查点',traces:'Trace 原件',shared_traces:'共享 Trace',
      archive:'结果归档',shared_traces_roots:'共享 Trace 分片',completed_frames_roots:'已完成帧分片'};
    const cabinets=[];
    for(const [key,disk] of Object.entries(sample.filesystems)) {
      const [role,part]=key.split(':');
      const name=(names[role] || role)+(part?' '+part:'');
      const cabinet=node('div',undefined,'studio-cabinet');
      cabinet.append(node('strong',name));
      if(disk.unavailable) cabinet.append(node('span','容量不可读'));
      else {
        const bar=node('meter');
        bar.max=disk.total_bytes;bar.value=disk.free_bytes;
        bar.setAttribute('aria-label',name+'剩余容量');
        cabinet.append(node('span','剩余 '+clusterBytes(disk.free_bytes)),bar,node('small','共 '+clusterBytes(disk.total_bytes)));
      }
      cabinets.push(cabinet);
    }
    $('studio-storage').replaceChildren(...cabinets);
    $('storage-stamp').textContent=new Date(sample.checked_at*1000).toLocaleTimeString('zh-CN')+(sample.refreshing?' · 正在更新':' · 每分钟采集');
  } catch(error) {
    if(generation===state.generation) {
      $('storage-stamp').textContent='容量读取失败，已有数据可能过期';
      if(error.code==='storage_sampling') storageReadAt=0;
    }
  }
}
function workshopSvg(tag,attributes) {
  const item=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const [key,value] of Object.entries(attributes)) item.setAttribute(key,String(value));
  return item;
}
function showStudioRoles(local,agent) {
  const office=$('studio-office');
  office.setAttribute('class',!agent?.enabled || !agent.installed?'absent':agent.running_calls?'working':'available');
  $('studio-assistant').textContent=!agent?'状态未采集':!agent.enabled?'未启用':!agent.installed?'未安装':
    '对话调用 '+agent.running_calls+' / '+agent.capacity;
  const assistant=$('role-office');
  const link=(id,label)=>{
    const action=button(label,()=>openAssistantJob(id));
    action.title=label+' · '+id;
    return action;
  };
  assistant.replaceChildren(node('span',agent?.enabled && agent.installed?
    '调用 '+agent.running_calls+' / '+agent.capacity:$('studio-assistant').textContent));
  for(const task of agent?.tasks || []) {
    const activity=({report:'报告追问',task:'任务助手',inquiry:'深入调查'})[task.activity];
    if(!task.job_ids.length) assistant.append(node('small',activity));
    for(const id of task.job_ids) assistant.append(link(id,activity+' · '+id.slice(-8)));
  }
  const jobs=local?.active_jobs || [];
  const incomplete=!local || jobs.length!==local.running || jobs.some(job=>!job.agent_calls);
  for(const role of ['main','operation','version']) {
    const target=$('role-'+role);
    const current=jobs.filter(job=>job.agent_calls?.[role]>0);
    const replays=(local?.replay_calls || []).filter(call=>call.role===role);
    const count=current.reduce((n,job)=>n+job.agent_calls[role],replays.length);
    const label=incomplete?(count?'至少 '+count+' 个调用':'未采集'):count?'运行 × '+count:'空闲';
    $('studio-'+role).setAttribute('class',count?'working':'available');
    target.replaceChildren(node('span',label));
    for(const job of current) target.append(link(job.id,(job.display_name || job.id.slice(-8))+(count>job.agent_calls[role]?' × '+job.agent_calls[role]:'')));
    for(const call of replays) target.append(call.job_id?link(call.job_id,'回放 · '+call.job_id.slice(-8)):node('small','总结回放'));
  }
}
function showStudioJobs(local,agent) {
  showStudioRoles(local,agent);
  $('studio-checked').textContent=local.running+' 个运行中 · '+local.waiting+' 个等待中';
  const rows=[];
  for(const job of local.active_jobs || []) {
    const row=node('div',undefined,'studio-order');
    const link=button(job.display_name || job.id,()=>openAssistantJob(job.id));
    link.title=job.id;
    const stage=job.cancel_requested || job.status==='stopping'?'正在停止':
      ['summarizing','summary_finalization'].includes(job.phase)?'总结中':stageLabel(job.phase,jobStatus(job));
    const details=[stage+(Number.isFinite(job.finished) && job.total>0?' '+job.finished+'/'+job.total:'')];
    if(Number.isFinite(job.elapsed_seconds)) details.push('已用 '+durationText(job.elapsed_seconds));
    if(Number.isFinite(job.workers)) details.push(job.workers+' Worker');
    if(Number.isFinite(job.rss_bytes)) details.push('RSS '+clusterBytes(job.rss_bytes));
    for(const [role,name] of [['main','规划复核'],['operation','操作调查'],['version','版本汇总']]) {
      if(job.agent_calls?.[role]) details.push(name+' × '+job.agent_calls[role]);
    }
    row.append(link,node('span',details.join(' · ')));
    if(job.display_name) row.append(node('small',job.id));
    rows.push(row);
  }
  $('studio-jobs').replaceChildren(...rows);
  if(!rows.length) $('studio-jobs').textContent=local.running?'任务明细未采集':'当前没有正在分析的任务';
}
async function loadClusterPerformance(generation=state.generation,poll=false) {
  if(clusterPerformancePending) return;clusterPerformancePending=true;
  try {
    const value=poll?(await pollRead('/cluster/performance')).body:await request('/cluster/performance');
    if(generation!==state.generation) return;
    const box=$('cluster-performance');box.replaceChildren();const local=value.console;
    showStudioJobs(local,value.workbench_agent);
    const seconds=local.average_execution_seconds;
    const last=local.last_completed_execution;
    $('studio-completed').textContent=`近一小时完成 ${local.jobs_per_hour} 个任务`;
    const rows=[];
    if(typeof seconds==='number') rows.push(['近一小时平均执行耗时',`${seconds.toFixed(1)} 秒`]);
    else if(last) rows.push(['最近完成任务耗时',`${last.execution_seconds.toFixed(1)} 秒`]);
    if(typeof local.trace_per_hour==='number') rows.push(['Trace 处理速度',`${local.trace_per_hour} 份/h`]);
    if(value.cluster) {
      rows.push(['集群 Worker 占用',value.cluster.workers_reserved]);
      for(const stage of value.cluster.stages) rows.push([({'trace-analysis':'Trace 工作单元','result-assembly':'报告汇总','frame-deepening':'深入调查'})[stage.stage]||'计算单元',`${stage.per_minute.toFixed(2)} 单元/分钟`]);
    }
    for(const [title,text] of rows) {const row=node('div');row.append(node('span',title),node('strong',String(text)));box.append(row);}
    const timing=typeof seconds==='number'?'':last?`近一小时暂无执行耗时样本。最近一次已完成任务于 ${new Date(last.finished_at*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})} 完成。`:'暂无已完成任务的执行耗时记录。';
    $('cluster-performance-status').textContent=`近一小时失败 ${local.failed}、取消 ${local.cancelled}。${timing}执行耗时含重试、不含排队。${typeof local.trace_per_hour==='number'?'':'Trace 处理速度未采集。任务数和工作单元数不能换算为 Trace 处理速度。'}${value.cluster?`集群单元速度采用最近五分钟固定窗口。旧提交中 ${value.cluster.unrecorded_commits||0} 份缺少时间记录，未纳入速度统计。`:value.cluster_available===false?'集群效率指标尚未接入或暂不可读。':'集群效率指标暂不可读。'}`;
  } catch(error) {if(generation===state.generation) {
    showStudioRoles(null,null);
    $('studio-checked').textContent='读取失败，已有数据可能过期';
    $('studio-completed').textContent='完成量暂不可用';
    $('cluster-performance-status').textContent='效率指标读取失败，已有展示可能已过期。';
  }}
  finally {clusterPerformancePending=false;}
}
function clusterBytes(value) {
  if(typeof value!=='number'||!Number.isFinite(value)||value<0) return '未采集';
  if(value>=1099511627776) return (value/1099511627776).toFixed(2)+' TiB';
  return value>=1073741824?`${(value/1073741824).toFixed(1)} GiB`:value>=1048576?`${(value/1048576).toFixed(1)} MiB`:`${(value/1024).toFixed(1)} KiB`;
}
function studioSlot(slot,generation,expanded,inRest) {
  const independent=slot.status==='discovered';
  const visual=independent?({running:'busy',idle:'idle'}[slot.runtime_status] || 'unknown'):slot.status;
  const paused=slot.dispatch_enabled===false;
  const display=inRest?'closed':paused && slot.status==='idle'?'vacant':visual;
  const label={busy:paused?'收尾中 · 停接':'正在运行',idle:'空闲',vacant:'休息中',closed:'已关闭',disabled:'未启用',unavailable:'不可用'}[display] || '状态未知';
  const status=independent?'已发现，未接入分析 · '+label:visual==='busy'?'分析运行占用':label;
  const row=node('div',undefined,'slot-item slot-'+display+(paused?' slot-dispatch-paused':'')+(independent?' slot-discovered':''));
  row.title=slot.name+'：'+status+(paused?' · 已停止接收新调查':'')+' · 点击查看详情';
  row.setAttribute('aria-label',row.title);
  const desk=node('button',undefined,'slot-desk');
  desk.type='button';
  desk.setAttribute('aria-label','查看 '+slot.name+' 的详细指标');
  row.slotExpanded=expanded;
  desk.setAttribute('aria-expanded',String(expanded));
  desk.addEventListener('click',()=>{
    row.slotExpanded=!row.slotExpanded;
    desk.setAttribute('aria-expanded',String(row.slotExpanded));
  });
  const svg=workshopSvg('svg',{viewBox:'0 0 112 88','aria-hidden':'true',class:'bot-'+agentIconVariant(slot)%5});
  svg.append(workshopSvg('use',{href:inRest?'#studio-sofa':display==='vacant'?'#studio-empty-desk':'#studio-desk'}));
  desk.append(svg);
  row.append(node('strong',slot.name),desk,node('p',label,'slot-state'));
  const load=independent?'未接入':display==='busy'?(paused?'收尾':'运行')+' × '+(slot.running_calls ?? '?'):label;
  row.append(node('p',load,'slot-load'));
  if(!independent) row.append(node('p','运行调用 '+(slot.running_calls ?? '未知'),'slot-calls'));
  const performance=slot.performance;
  row.append(node('p',speedLabel(performance?.throughput_per_minute)+(performance?.source==='last_run'?'（最近一次）':''),'slot-speed'));
  if(slot.concurrency_per_run) row.append(node('p','逐帧深查并发 '+slot.concurrency_per_run,'slot-count'));
  if(performance) row.append(node('p',(performance.source==='last_run'?'最近一次完成 ':'本轮完成 ')+performance.successful+' 次 · 失败 '+performance.failed+' 次','slot-count'));
  if(!independent && typeof slot.dispatch_enabled==='boolean') {
    row.append(node('p',paused?'已停止接收新调查':'接收新调查','slot-count'));
    const action=button(paused?'开启':'关闭',async()=>{
      await request('/codrax/slots/'+encodeURIComponent(slot.id)+'/dispatch',{method:'PUT',body:{enabled:paused}});
      if(generation===state.generation) await loadCodraxSlots(generation);
    });
    action.className='slot-dispatch';
    action.title=action.textContent+' '+slot.name+(paused?'，恢复接单':'，停止接单，已接的调查继续执行');
    action.setAttribute('aria-label',action.title);
    row.append(action);
  }
  for(const id of slot.job_ids || []) {
    const action=button('查看任务 '+id.slice(-8),()=>openAssistantJob(id));
    action.className='slot-job';action.title=id;row.append(action);
  }
  return row;
}
async function loadCodraxSlots(generation=state.generation,poll=false) {
  const work=$('codrax-slots'),rest=$('rest-slots');
  try {
    const result=poll?(await pollRead('/codrax/slots')).body:await request('/codrax/slots');
    if(generation!==state.generation) return;
    const slots=result.items || [];
    const busy=slots.filter(slot=>slot.status==='busy').length;
    const count=slots.length?slots.length+' 个槽位 · 分析占用 '+busy:'当前未发现或配置 Codrax 槽位。';
    $('codrax-summary').textContent=(!result.configuration_complete?'部分配置无法读取，槽位信息可能不完整。':'')+count+' · '+new Date(result.checked_at*1000).toLocaleTimeString('zh-CN');
    // Keep the full desk order. Only agents confirmed idle after pausing leave their seats.
    const sleeping=slots.filter(slot=>slot.dispatch_enabled===false && slot.status==='idle');
    $('studio-count').textContent=slots.length+' 个工位'+(sleeping.length?' · '+sleeping.length+' 个空位':'');
    $('studio-rest-count').textContent=String(sleeping.length);
    $('studio-rest').hidden=$('studio-rest-link').hidden=!sleeping.length;
    $('studio-rest-link').textContent='休息区 '+sleeping.length;
    $('studio').setAttribute('data-density',slots.length>8?'compact':'normal');
    for(const [grid,items] of [[work,slots],[rest,sleeping]]) {
      const prior=grid.children;
      const byId=new Map(Array.from(prior,row=>[row.slotId,row]));
      const rendered=items.map(slot=>{
        const previous=slot.id && byId.get(slot.id);
        const signature=JSON.stringify([generation,slot],(key,value)=>key==='sample_seconds'?undefined:value);
        if(previous?.slotSignature===signature) return previous;
        const row=studioSlot(slot,generation,previous?.slotExpanded===true,grid===rest);
        row.slotId=slot.id;
        row.slotSignature=signature;
        return row;
      });
      if(prior.length!==items.length || rendered.some((row,i)=>prior[i]!==row)) grid.replaceChildren(...rendered);
    }
    return result;
  } catch(error) {if(generation===state.generation) {
    const message='槽位状态读取失败，无法确认是否占用。';
    $('codrax-summary').textContent=message;$('studio-count').textContent='—';
    rest.replaceChildren();$('studio-rest').hidden=$('studio-rest-link').hidden=true;
    const row=node('div',undefined,'slot-item slot-unknown');
    row.append(node('p','状态未知','slot-state'),node('p','分析速度 暂无数据','slot-speed'));
    work.replaceChildren(row);
  }}
}
function agentIconVariant(slot) {
  const number = String(slot.name || '').match(/(\d+)\s*$/);
  if(number && Number.isSafeInteger(Number(number[1]))) return (Number(number[1]) % 15 + 14) % 15;
  let hash = 0;
  for(const character of String(slot.id || slot.name || 'Codrax')) hash = (Math.imul(hash,31) + character.charCodeAt(0)) >>> 0;
  return hash % 15;
}
function speedLabel(rate) {
  return typeof rate === 'number' && Number.isFinite(rate) && rate >= 0
    ? `分析速度 ${rate.toFixed(1)} 次/分钟` : '分析速度：暂无实测';
}
function updateAssistantScrollButton() {
  const log=$('assistant-messages');
  $('assistant-scroll-latest').hidden=!(log.scrollHeight-log.scrollTop-log.clientHeight>80);
}
$('assistant-scroll-latest').addEventListener('click',()=>{
  const log=$('assistant-messages');log.scrollTop=log.scrollHeight;updateAssistantScrollButton();
});
$('assistant-messages').addEventListener('scroll',updateAssistantScrollButton,{passive:true});
window.addEventListener('resize',updateAssistantScrollButton);
if(typeof MutationObserver!=='undefined')new MutationObserver(updateAssistantScrollButton).observe($('assistant-messages'),{childList:true,subtree:true,characterData:true});
if(typeof ResizeObserver!=='undefined')new ResizeObserver(updateAssistantScrollButton).observe($('assistant-messages'));

function assistantMessage(text, user = false) {
  const log = $('assistant-messages');
  if(user) log.replaceChildren(...[...log.children].filter(item=>item.className!=='chat-welcome'));
  const message = conversationMessage(text,user);log.append(message);
  updateConversationPresentation();
  const conversation=assistantConversations.find(x=>x.id===state.assistantConversation);
  if(conversation) {
    if(user) delete conversation.recall;
    conversation.transcript=[...(conversation.transcript || []),message].slice(-100);
    scheduleConversationSave(conversation);
  }
  while(log.children.length > 30) log.firstElementChild.remove();
  log.scrollTop = log.scrollHeight;updateAssistantScrollButton(); return message;
}
function openAssistant(open) {
  $('assistant-panel').hidden = false;tab(open ? 'assistant' : 'jobs',true);$('assistant-toggle').setAttribute('aria-expanded',String(open));
  if(open) $('assistant-input').focus(); else $('assistant-toggle').focus();
}
async function applyAssistantPlan(plan, generation) {
  if(generation !== state.generation || !state.user) return;
  const originConversation=state.assistantConversation;
  const runMutation=perform=>assistantRunMutation(generation,perform,originConversation);
  const {action,status = '',query = '',job_id = ''} = plan;
  if(!state.user.admin && ['accounts','resources','audit','create_account','disable_account','reset_account'].includes(action)) {
    assistantMessage('此操作需要管理员权限。');return;
  }
  const execute=plan.execution==='auto';
  if(action==='analysis_draft') {
    const item=assistantConversations.find(row=>row.id===originConversation);
    if(!item?.analysisDraft) {assistantMessage('当前对话没有待提交的分析配置。');return;}
    if(plan.operation==='discard') {
      const discard=()=>{delete item.analysisDraft;assistantMessage('已舍弃当前分析草案。');};
      if(plan.execution==='confirm') assistantConfirm(assistantMessage('舍弃当前分析草案？'),'确认舍弃',generation,discard,false);
      else discard();
      return;
    }
    const saved=item.analysisDraft;
    const patch=plan.parameters || {};
    const replacingData=plan.operation==='edit' && patch.dataset_ids && JSON.stringify(patch.dataset_ids)!==JSON.stringify(saved.parameters.dataset_ids);
    const source=replacingData ? {dataset_ids:patch.dataset_ids} : saved.parameters;
    await fillAssistantAnalysis(source);
    assertAssistantContext(generation,originConversation);
    for(const [id,value] of Object.entries(saved.fields)) $(id).value=value;
    setDurationThreshold(saved.fields['duration-threshold-number']);
    updateAnalysisRanges();
    if(plan.operation==='submit' && execute) {
      await runAssistantAnalysis(generation,originConversation,saved.investigationQuestion);
    } else {
      if(plan.operation==='edit') {
        const {dataset_ids,...changes}=patch;
        await fillAssistantAnalysis(changes,true);
      }
      assertAssistantContext(generation,originConversation);
      openAnalysisDialog(generation,saved.investigationQuestion);
    }
    return;
  }
  if(action==='model_info') return;
  if(action==='browse_directory') {await fillAssistantDirectory(plan.parameters);await browseDirectory(plan.parameters.relative_path);assistantMessage('已打开指定目录。');return;}
  if(action==='new_conversation') {newAssistantConversation();return;}
  if(['archive_conversation','delete_conversation','rename_conversation'].includes(action)) {
    const item=assistantConversations.find(value=>value.id===state.assistantConversation);
    if(!item) throw new Error('请先打开要操作的对话。');
    const perform=async()=>{
      saveAssistantConversation(false);clearTimeout(item.saveTimer);await persistConversation(item);
      if(action==='delete_conversation') {
        await request('/conversations/'+encodeURIComponent(item.id),{method:'DELETE',body:{revision:item.revision}});
        item.deleted=true;assistantConversations.splice(assistantConversations.indexOf(item),1);
        state.assistantConversation=null;$('assistant-messages').replaceChildren();
      } else if(action==='archive_conversation') {
        const result=await request('/conversations/'+encodeURIComponent(item.id),{method:'PATCH',body:{revision:item.revision,archived:true}});
        Object.assign(item,{archived:true,revision:result.revision});
      } else {item.title=plan.parameters.name;await persistConversation(item);}
      renderConversationList();
    };
    if(execute) await runMutation(perform);else assistantConfirm(assistantMessage('操作当前对话'),'确认对话操作',generation,perform);return;
  }
  if(action==='source_comparison') {
    if(Array.isArray(plan.parameters?.sources) && plan.parameters.sources.every(source=>source.source_kind==='version')) {
      assistantMessage('正在核对全部版本；每侧数据准备完成后才提交一次对比分析。');
      await prepareAssistantVersionComparison(plan.parameters,generation,state.assistantConversation,execute);return;
    }
    if(!Array.isArray(plan.parameters?.sources) || plan.parameters.sources.length!==2) {assistantMessage('请明确目标和基线的两份来源。');return;}
    const conversation=state.assistantConversation,ids=[],roles={};
    const check=()=>{assertAssistantContext(generation,conversation);if(generation!==state.generation || conversation!==state.assistantConversation) throw new Error('会话已改变，停止提交分析。');};
    assistantMessage('正在准备对比来源；未指定目标和基线时，第一份为目标，第二份为基线。');
    for(const source of plan.parameters.sources) {
      check();let admitted;
      if(source.source_kind==='directory') {
        admitted=await request(`/projects/${encodeURIComponent(state.project.id)}/datasets`,{method:'POST',body:{sources:[{root_id:source.root_id,relative_path:source.relative_path,side:source.side,kind:'trace'}]}});
      } else if(source.source_kind==='dataset') {
        admitted={id:source.dataset_id};
      } else {
        const groups=await resolveAssistantVersion(source,check);check();
        admitted=await submitVersionSelection(groups,generation);
      }
      check();ids.push(admitted.id);roles[admitted.id]=source.side;
      await uploadAssistantAttachments(generation,[{id:admitted.id}],text=>assistantMessage(text),()=>conversation!==state.assistantConversation);
    }
    check();await fillAssistantAnalysis({...plan.parameters,dataset_ids:ids,dataset_roles:roles});check();
    if(execute) await runAssistantAnalysis(generation,originConversation);else openAnalysisDialog(generation,plan.investigation_question);return;
  }
  if(action==='import_links') {
    if(!plan.parameters?.urls?.length) {assistantMessage('请提供需要接入的 HTTP 或 HTTPS 下载链接。');return;}
    const parameters=plan.parameters,prepare=async()=>{
      const links=parameters.urls.map(url=>({url,side:parameters.side || 'target'}));
      const draft=JSON.stringify(links);state.assistantLinkKeys ||= new Map();
      if(!state.assistantLinkKeys.has(draft)) state.assistantLinkKeys.set(draft,randomId());
      return request(`/projects/${encodeURIComponent(state.project.id)}/download-links`,{method:'POST',body:{links,request_key:state.assistantLinkKeys.get(draft)}});
    };
    if(parameters.analysis_kind) await prepareAssistantSourceAnalysis(parameters,generation,'正在下载链接数据并准备分析…',prepare,plan.execution);
    else if(execute) await runMutation(async()=>{await prepare();await loadDatasets();await loadJobs();assistantMessage('已提交链接下载准备任务。');});
    else assistantConfirm(assistantMessage('准备下载所选链接。'),'下载数据',generation,prepare);
    return;
  }
  if(action==='delete_dataset' || action==='release_version') {
    const id=plan.parameters.dataset_ids[0],perform=async()=>{
      if(action==='delete_dataset') {
        await request(`/datasets/${encodeURIComponent(id)}`,{method:'DELETE'});
        state.deletedDatasetIds ||= new Set();state.deletedDatasetIds.add(id);
        state.datasets=state.datasets.filter(item=>item.id!==id);delete state.datasetRoles?.[id];
      } else await request(`/datasets/${encodeURIComponent(id)}/release-version`,{method:'POST',body:{}});
      resetAssistantVersionDataset(id);
      await loadDatasets();await loadVersionDatasets();assistantMessage('数据操作已提交。');
    };
    if(execute) await runMutation(perform);else assistantConfirm(assistantMessage(`操作数据 ${id}`),'确认数据操作',generation,perform);return;
  }
  if(action==='window_template') {const answer=assistantMessage('时间窗模板：'),link=node('a','下载 Excel 模板');link.href=API+'/templates/windows.xlsx';link.setAttribute('download','');answer.append(link);return;}
  if(action==='history') {tab('jobs');assistantMessage('请在任务管理中查看历史任务。');return;}
  if(action==='projects') {const answer=assistantMessage('项目列表：');for(const project of rows(await request('/projects'),'projects'))answer.append(node('p',`${project.name} · ${project.id}`));return;}
  if(action==='create_project') {
    const perform=async()=>{await request('/projects',{method:'POST',body:{name:plan.parameters.name}});await enter({user:state.user,csrf:state.csrf});};
    if(execute) await runMutation(perform);else assistantConfirm(assistantMessage(`创建项目 ${plan.parameters.name}`),'创建项目',generation,perform);return;
  }
  if(action==='create_account') {await loadUsers();$('users-dialog').showModal();$('user-name').focus();assistantMessage('已打开账号创建表单，请在表单中填写用户名与密码。');return;}
  if(action==='statistics') {
    const data=plan.statistics,answer=assistantMessage(`${data.group_label}统计 · ${data.observation_count} ${data.query.group==='startup_cohort'?'次启动':'条已分析记录'}`);
    renderStatistics(answer,data);return;
  }
  if(action==='chat') {
    const answer=assistantMessage(plan.reply),conversation=assistantConversations.find(x=>x.id===state.assistantConversation);
    if(plan.report_job_id) await appendReportCard(answer,plan.report_job_id,generation);
    const lastUser=conversation?.lastUser || [...(conversation?.history || [])].reverse().find(x=>x.role==='user')?.content;
    if(lastUser) answer.children[1].append(messageAction('重新生成','M20 7v5h-5M4 17v-5h5M6 7a7 7 0 0 1 12-2l2 2M4 17l2 2a7 7 0 0 0 12-2',()=>{if($('assistant-form').dataset.busy || state.assistantMutationBusy) return;const history=conversation.history.slice(0,-2);conversation.history=history;state.assistantHistory=history;return sendAssistant(lastUser);}));
    return;
  }
  if(['reports','download','evidence'].includes(action)) {
    const detail=await request(`/jobs/${encodeURIComponent(job_id)}`),job=detail.job || detail;
    if(generation !== state.generation || originConversation!==state.assistantConversation) return;
    const conversation=assistantConversations.find(item=>item.id===originConversation);
    if(conversation) {conversation.selectedJob=job.id;state.selectedJob=job.id;}
    if(action === 'evidence') {
      const id = plan.parameters?.evidence_id;
      if(!id) {assistantMessage('请提供该任务中已登记的证据 ID。');return;}
      const evidence = await request(`/jobs/${encodeURIComponent(job_id)}/evidence/${encodeURIComponent(id)}`);
      if(generation === state.generation && originConversation===state.assistantConversation) {
        const answer=assistantMessage(JSON.stringify(evidence.summary || evidence,null,2));
        if((evidence.allowed_actions || []).includes('download') && evidence.asset_id) {const link=node('a','下载该证据的原始 Trace');link.href=API+`/projects/${encodeURIComponent(job.project_id)}/assets/${encodeURIComponent(evidence.asset_id)}/download`;link.setAttribute('download','');answer.append(link);}
      }return;
    }
    const artifacts = rows(await request(`/jobs/${encodeURIComponent(job_id)}/artifacts`),'artifacts');
    if(generation !== state.generation || originConversation!==state.assistantConversation) return;
    const answer = assistantMessage(artifacts.length ? '该任务已发布的输出文件如下，请选择下载或在线查看。' : '该任务暂无已发布报告或输出文件。');
    for(const artifact of artifacts) {
      const row = node('p',artifact.name+' ');
      if((artifact.allowed_actions || []).includes('download')) {const link=node('a','下载');link.href=API+`/artifacts/${encodeURIComponent(artifact.id)}/download`;link.setAttribute('download','');row.append(link);}
      if(action === 'reports' && artifact.media_type === 'text/html' && (artifact.allowed_actions || []).includes('online')) row.append(onlineReportLink(artifact.id));
      answer.append(row);
    }return;
  }
  if(['cancel','resume','rerun','job','archive','load-results','delete_job'].includes(action)) {
    const detail = await request(`/jobs/${encodeURIComponent(job_id)}`);
    if(generation !== state.generation) return;
    const job = detail.job || detail;
    if(action === 'job') {if(originConversation!==state.assistantConversation)return;const conversation=assistantConversations.find(item=>item.id===originConversation);if(conversation){conversation.selectedJob=job.id;state.selectedJob=job.id;}const answer=assistantMessage(`${job.id} · ${jobStatus(job)} · ${jobTitle(job)}`);answer.append(progressNode(job),button('打开任务详情',()=>openAssistantJob(job.id)));return;}
    if(!(job.allowed_actions || []).includes(action==='delete_job'?'delete':action)) {
      assistantMessage(`任务 ${job.id} 当前${jobStatus(job)}，此状态不支持该操作。`);return;
    }
    if(action==='rerun' && plan.followup) {
      const payload={request_key:randomId(),followup:plan.followup,report_sha256:plan.report_sha256,analysis_sha256:plan.analysis_sha256};
      const confirmation=assistantMessage(`沿用任务 ${job.id} 的目标和基线，补查「${plan.followup}」。确认后将创建新任务，原报告保留。`);
      assistantConfirm(confirmation,'确认补查',generation,async()=>{
        const result=await request(`/jobs/${encodeURIComponent(job.id)}/rerun`,{method:'POST',body:payload});
        const conversation=assistantConversations.find(item=>item.id===originConversation);
        if(conversation)conversation.selectedJob=result.id;
        if(state.assistantConversation===originConversation)state.selectedJob=result.id;
        assistantMessage(`已提交补查任务 ${result.id}。`).append(button('查看新任务',()=>openAssistantJob(result.id)));
        void loadJobs().catch(()=>{});
      },false);
      return;
    }
    const perform=async()=>{
      const result=action==='delete_job' ? await request(`/jobs/${encodeURIComponent(job.id)}`,{method:'DELETE'}) : await submitJobAction(job,action);
      if(action==='rerun') {
        const answer=assistantMessage(`已提交重新分析。新任务 ${result.id}。`);
        answer.append(button('查看新任务',()=>openAssistantJob(result.id)));
      } else assistantMessage(`${job.id}：请求已接受。`);
      void loadJobs().catch(()=>{});
    };
    if(execute) await runMutation(perform);
    else {
      const confirmation=assistantMessage(`任务 ${job.id} 当前${jobStatus(job)}。${action==='rerun'?'确认后将创建新的分析任务。':''}`);
      assistantConfirm(confirmation,({cancel:'确认请求取消',resume:'确认恢复',rerun:'确认重新分析',archive:'确认归档结果','load-results':'确认加载结果',delete_job:'确认删除任务'})[action],generation,perform);
    }
    return;
  }
  if(action === 'jobs') {
    state.assistantJobScope = plan.period || plan.kind ? {period:plan.period || '',kind:plan.kind || '',time_basis:plan.time_basis || 'created'} : null;
    tab('jobs');$('job-search').value = query;$('job-status-filter').value = status;
    state.jobQueryRevision = (state.jobQueryRevision || 0)+1;state.jobCursor = null;await loadJobs();
    if(generation === state.generation) {
      const periods = {today:'今天',today_morning:'今天上午（北京时间 00:00–12:00）',yesterday:'昨天',yesterday_morning:'昨天上午（北京时间 00:00–12:00）'};
      const scopeText = state.assistantJobScope ? `${periods[plan.period] || ''}${plan.time_basis === 'started' ? '开始执行的' : '提交的'}${plan.kind === 'analysis' ? '分析任务' : '任务'}：` : '';
      const message = assistantMessage(`${scopeText}已筛选任务，当前加载 ${state.jobs.length} 条匹配记录。可从列表直接下载已发布的报告。`);
      for(const job of state.jobs.slice(0,20)) {const row=node('div',`${job.id} · ${jobStatus(job)} · ${jobTitle(job)}`);row.append(progressNode(job),button('查看报告',()=>sendAssistant(`查看 ${job.id} 的报告`,{action:'reports',job_id:job.id})));message.append(row);}
      if(state.assistantJobScope) message.append(button('清除时间和类型筛选',async () => {state.assistantJobScope=null;state.jobQueryRevision=(state.jobQueryRevision || 0)+1;state.jobCursor=null;await loadJobs();}));
    }return;
  }
  if(action === 'agents') {
    const result=await loadCodraxSlots();if(generation!==state.generation) return;
    if(!result) {assistantMessage('Agent 状态读取失败，无法确认占用情况。');return;}
    const answer=assistantMessage(result.configuration_complete ? '当前 Agent 状态：' : '部分配置无法读取，以下状态可能不完整。');
    for(const slot of result.items || []) answer.append(node('p',`${slot.name} · ${{busy:'忙碌',idle:'空闲',disabled:'未启用',unavailable:'不可用',unknown:'未知',discovered:'已发现（未接入分析）'}[slot.status] || '未知'} · ${speedLabel(slot.performance?.throughput_per_minute)}`));
    if(!result.items?.length) answer.append(node('p','没有已配置的 Agent 槽位。'));
    answer.append(button('打开集群监控',()=>tab('cluster',true)));return;
  }
  if(action === 'analysis' || action === 'submit_analysis') {
    if(execute && plan.parameters?.dataset_ids?.length) {
      await uploadAssistantAttachments(generation,plan.parameters.dataset_ids.map(id=>({id})),text=>assistantMessage(text),()=>{
        const current=assistantConversations.find(item=>item.id===originConversation);
        return originConversation!==state.assistantConversation || !!current?.cancelled;
      });
    }
    await fillAssistantAnalysis(plan.parameters || {});
    if(generation !== state.generation) return;
    assertAssistantContext(generation,originConversation);
    if(execute) await runAssistantAnalysis(generation,originConversation,plan.investigation_question);
    else openAnalysisDialog(generation,plan.investigation_question);
    return;
  }
  if(action === 'import_directory') {
    await fillAssistantDirectory(plan.parameters || {});if(generation !== state.generation) return;
    assertAssistantContext(generation,originConversation);
    if(plan.parameters?.analysis_kind) {
      const draft=directoryDraft();
      await prepareAssistantSourceAnalysis(plan.parameters,generation,'正在加载目录并准备分析配置…',async()=>{
        if(JSON.stringify(directoryDraft())!==JSON.stringify(draft)) throw new Error('目录选择已改变，请重新确认。');
        return submitDirectory();
      },plan.execution);
      return;
    }
    const draft=directoryDraft(), answer=assistantMessage('确认从登记目录导入以下数据：');answer.append(node('pre',JSON.stringify(draft,null,2)));
    const perform=() => {if($('directory-form').dataset.busy) throw new Error('目录表单正在提交，请等待结果。');if(JSON.stringify(directoryDraft()) !== JSON.stringify(draft)) throw new Error('目录表单已改变，请重新确认。');return submitDirectory();};
    if(execute) await runMutation(perform);else assistantConfirm(answer,'确认导入',generation,perform);return;
  }
  if(action === 'import_version') {
    if(!plan.parameters?.analysis_kind) {
      const perform=async()=>{
        const groups=await resolveAssistantVersion(plan.parameters || {},()=>assertAssistantContext(generation,originConversation));
        assertAssistantContext(generation,originConversation);
        return submitVersionSelection(groups,generation);
      };
      if(execute) await runMutation(perform);
      else assistantConfirm(assistantMessage('请确认导入指定版本的数据。'),'确认导入',generation,perform);
      return;
    }
    await prepareAssistantSourceAnalysis(plan.parameters || {},generation,'正在查找版本并准备分析配置…',async checkCurrent=>{
      const groups=await resolveAssistantVersion(plan.parameters || {},checkCurrent);checkCurrent();
      return submitVersionSelection(groups,generation);
    },plan.execution);return;
  }
  if(['upload','directory','version'].includes(action)) {
    tab('datasets');$('source-select').value = action;$('source-select').dispatchEvent(new Event('change'));
    if(action === 'directory') await fillAssistantDirectory(plan.parameters || {});
    if(action === 'upload') {if(plan.parameters?.kind) {if(!['trace','windows'].includes(plan.parameters.kind)) throw new Error('当前上传入口仅支持 Trace / ZIP 和 Excel 时间窗。');$('upload-kind').value=plan.parameters.kind;}}
    assistantMessage(action === 'version' ? '已打开按版本获取。选择产品和版本后纳入全部 Trace，无需选择文件。' : '已打开数据接入，请选择文件或确认登记目录内的相对路径。');return;
  }
  if(action === 'datasets' || action === 'more_datasets') {tab('datasets');await loadDatasets(action === 'more_datasets');if(generation !== state.generation) return;const answer=assistantMessage(`当前加载 ${state.datasets.length} 个数据集。`);for(const data of state.datasets) answer.append(node('p',`${data.id} · ${datasetStatusLabel(data)} · ${(data.assets || []).map(x=>x.name).join('、')}`));return;}
  if(action === 'dataset_files') {
    const ids=plan.parameters?.dataset_ids || [];
    tab('datasets');await loadAssistantDatasets(ids);if(generation !== state.generation) return;
    if(!ids.length) {assistantMessage('请提供数据集 ID，或先查询数据集。');return;}
    const answer=assistantMessage('所选数据集的原始文件：');
    for(const id of ids) {const data=state.datasets.find(x=>x.id===id);if(!data) {answer.append(node('p',`${id} 不在当前加载范围，请加载更多数据后选择。`));continue;}
      for(const asset of data.assets || []) {const link=node('a',asset.name);link.href=API+`/projects/${encodeURIComponent(data.project_id)}/assets/${encodeURIComponent(asset.id)}/download`;link.setAttribute('download','');const row=node('p');row.append(link);answer.append(row);}
    }return;
  }
  if(action === 'profiles' || action === 'roots') {
    if(action === 'profiles') await loadProfiles(generation);else await loadRoots(generation);
    if(generation !== state.generation) return;
    const values=action === 'profiles' ? state.profiles : state.roots;
    const answer=assistantMessage(action === 'profiles' ? '可用分析配置：' : '已登记数据来源：');
    for(const value of values || []) answer.append(node('p',`${action === 'profiles' ? profileDisplayName(value) : (value.name || value.label || value.id)} · ${value.id}`));
    if(!values?.length) answer.append(node('p','当前没有可用项。'));return;
  }
  if(action === 'more_jobs') {tab('jobs');if(!state.jobHead) await loadJobs();if(!state.jobCursor) {assistantMessage('当前筛选范围没有更多任务。');return;}await loadJobs(true);if(generation === state.generation) assistantMessage(`当前加载 ${state.jobs.length} 条任务。`);return;}
  if(action === 'resources' || action === 'accounts') {await loadUsers();if(generation !== state.generation) return;$('users-dialog').showModal();await loadResources();if(generation !== state.generation) return;assistantMessage(action === 'resources' ? '已打开服务状态与活动任务。' : '已打开账号管理，请在表单中完成账号操作；不要在对话中发送密码。');if(action === 'resources') {const resources=await request('/admin/resources');if(generation === state.generation) assistantMessage(JSON.stringify({limits:resources.limits,jobs:resources.jobs},null,2));}return;}
  if(action === 'audit') {const value=await request('/admin/audit?limit=20&latest=true');if(generation !== state.generation) return;const answer=assistantMessage('最近 20 条操作记录：');for(const item of value.items || []) answer.append(node('p',`${new Date(item.created*1000).toLocaleString('zh-CN')} · ${item.actor || '系统'} · ${item.action} · ${item.object_id || ''}`));if(!value.items?.length) answer.append(node('p','暂无操作记录。'));return;}
  if(action === 'password') {showPassword();assistantMessage('已打开修改密码表单，请在表单中输入密码。');return;}
  if(action === 'reset_account' || action === 'disable_account') {
    const id=plan.parameters?.account_id;
    if(!id) {assistantMessage('请提供账号 ID 或明确用户名，先查询账号管理可查看可用账号。');return;}
    const users=rows(await request('/admin/users'),'users');if(generation !== state.generation) return;
    const account=users.find(x=>x.id===id);if(!account) throw new Error('指定账号不存在。');
    const answer=assistantMessage(action === 'disable_account' ? `确认禁用 ${account.username}（${id}）？其会话将失效，后台任务会请求取消。` : `重置 ${account.username}（${id}）的密码。请在下方密码框填写，不会发送给对话模型。`);
    if(action === 'disable_account') {
      const perform=async()=>{await request(`/admin/users/${encodeURIComponent(id)}/disable`,{method:'POST',body:{}});if(id===state.user?.id) signedOut();};
      if(execute) await runMutation(perform);else assistantConfirm(answer,'确认禁用账号',generation,perform);
    }
    else {
      const label=node('label','新密码'), input=node('input');input.type='password';input.autocomplete='new-password';input.required=true;input.maxLength=1024;label.append(input);answer.append(label);
      assistantConfirm(answer,'确认重置密码',generation,async () => {if(!input.value.length) throw new Error('密码不能为空。');await request(`/admin/users/${encodeURIComponent(id)}/reset`,{method:'POST',body:{password:input.value}});input.value='';if(id===state.user?.id) signedOut();});
    }return;
  }
  if(action === 'account') {assistantMessage(`当前登录账号：${state.user.username || state.user.id} · ${state.user.id}`);return;}
  if(action === 'logout') {const answer=assistantMessage('退出后需要重新登录，后台任务继续执行。'),perform=async()=>{await request('/logout',{method:'POST',body:{}});signedOut();};if(execute) await runMutation(perform);else assistantConfirm(answer,'确认退出登录',generation,perform);return;}
  if(action === 'refresh') {await Promise.all([loadJobs(),loadDatasets(),loadCodraxSlots()]);if(generation === state.generation) assistantMessage('任务、数据和 Agent 状态已刷新。');return;}
  if(action === 'model_info') return;
  assistantMessage(plan.target_required ? '请提供任务 ID，或先打开任务详情后明确说“这个任务”。多个结果请先查询并选择。' : '支持任务查询、详情、报告与证据、终止/恢复/重跑、数据接入、分析表单填写与提交确认、Agent、服务状态、操作记录和账号入口。修改任务需先明确目标；历史只使用你显式选择的 ID。');
}
function assistantAnalysisSummary(draft) {
  const lines=['将按以下设置分析，点击“确认提交分析”后提交：'];
  if(draft.application_name) lines.push(`指定应用：${draft.application_name}；未发现对应问题时保留默认结果并注明`);
  if(draft.test_case_names?.length || draft.test_case_name)lines.push(`测试用例：${(draft.test_case_names || [draft.test_case_name]).join('、')}（全部执行）`);
  lines.push(`分析强度：${{low:'低',medium:'中（推荐）',high:'高'}[draft.analysis_intensity || 'medium']}；强度越高，分析速度可能越慢`);
  if(draft.analysis_intent) lines.push('分析关注点已填写，将随任务提交。');
  if(draft.scheduled_at) lines.push(`预约执行：${new Date(draft.scheduled_at).toLocaleString()}（${Intl.DateTimeFormat().resolvedOptions().timeZone}），未到时间不会开始分析`);
  for(const [index,id] of draft.dataset_ids.entries()) {
    const data=state.datasets.find(item=>item.id===id);
    const role=draft.dataset_roles?.[id]==='baseline' ? '基线数据' : '目标数据';
    lines.push(`${role}：${data?.name || `第 ${index+1} 份数据`}`);
  }
  lines.push(`分析内容：${{trace:'丢帧分析',startup:'应用启动分析','fence-gap':'时间窗丢帧分析'}[draft.kind] || '所选分析类型'}`);
  lines.push(`分析平台：${{all:'安卓和鸿蒙',aosp:'安卓应用',harmony:'鸿蒙应用',guest:'卓易通应用',auto:'自动识别应用平台'}[draft.frame_platform] || '所选平台'}`);
  if(draft.frame_platform_by_side) lines.push(`对比平台：目标${draft.frame_platform_by_side.target==='guest' ? '卓易通应用' : '安卓应用'}，基线${draft.frame_platform_by_side.baseline==='guest' ? '卓易通应用' : '安卓应用'}`);
  if(draft.kind==='trace') lines.push(`丢帧判定：按${{frame_duration:'帧耗时',frame_interval:'帧间隔',present_fence:'PresentFence 连续性',jank_event_sync:'雷达事件'}[draft.mode] || '所选方式'}识别`);
  if(draft.windows?.length) lines.push(`分析范围：${draft.windows.map(window=>`${window.start_ms/1000}s～${window.end_ms/1000}s（${traceTimeBasisLabel(window)}）`).join('；')}`);
  else if(draft.kind==='fence-gap' || draft.dataset_ids.some(id=>state.datasets.find(item=>item.id===id)?.has_excel_windows)) lines.push('分析范围：Excel 提供的时间窗');
  const profile=state.profiles.find(item=>item.id===draft.profile_id);
  if(profile?.name) lines.push(`分析配置：${profileDisplayName(profile)}`);
  if(draft.history_ids.length) lines.push(`历史结果：对照 ${draft.history_ids.length} 份已选择的结果`);
  lines.push(`分析强度：${{low:'低',medium:'中',high:'高'}[draft.analysis_intensity || 'medium']}`);
  if(draft.mode==='frame_duration' && draft.duration_threshold_ms)lines.push(`帧耗时阈值：${draft.duration_threshold_ms} ms`);
  if(draft.kind==='trace' && draft.mode==='jank_event_sync') {
    const profile=state.profiles.find(item=>item.id===draft.profile_id);
    const threshold=draft.radar_frames_gt ?? profile?.radar_frames_gt_default;
    if(['auto','harmony','all'].includes(draft.frame_platform)) lines.push(harmonyRadarHelp);
    if(draft.frame_platform!=='harmony') lines.push(`雷达丢帧阈值：${draft.radar_frames_gt!==undefined ? `点位记录的丢帧数严格大于 ${threshold} 帧` : `沿用所选分析配置${threshold!==undefined && threshold!==null ? `（配置帧数阈值 ${threshold} 帧）` : ''}`}`);
  }
  if(draft.frame_interval_threshold_ms)lines.push(`帧间隔阈值：${draft.frame_interval_threshold_ms} ms`);
  if(draft.fence_gap_threshold_ms)lines.push(`Fence 间隔阈值（两个 Fence 结束时间之差）：${draft.fence_gap_threshold_ms} ms`);
  if(draft.scheduled_at)lines.push(`预约执行：${new Date(draft.scheduled_at).toLocaleString()}`);
  return lines.join('\n');
}
function assistantConfirm(answer,label,generation,action,acknowledge=true) {
  const conversation=state.assistantConversation;
  const control=node('button',label);control.type='button';control.addEventListener('click',async () => {
    if(control.disabled || state.assistantMutationBusy) return;control.disabled=true;
    try {state.assistantExecuting=state.activeTab==='assistant';await assistantRunMutation(generation,action,conversation);if(generation === state.generation) {if(acknowledge) assistantMessage('操作已提交，实际结果请查看工作台状态。');saveAssistantConversation();}}
    catch(error) {if(generation === state.generation) {assistantMessage(error.message);control.disabled=false;}}
    finally {state.assistantExecuting=false;}
  });answer.append(control);
}
function assertAssistantContext(generation,conversation) {
  if(generation!==state.generation || !state.user || conversation!==state.assistantConversation || assistantConversations.find(item=>item.id===conversation)?.cancelled)throw new Error('登录、会话或等待状态已改变，请重新发起操作。');
}
async function assistantRunMutation(generation,action,conversation=state.assistantConversation) {
  if(state.assistantMutationBusy) throw new Error('已有操作正在提交，请等待结果。');
  assertAssistantContext(generation,conversation);
  state.assistantMutationBusy=true;
  try {
    assertAssistantContext(generation,conversation);
    return await action();
  } finally {state.assistantMutationBusy=false;}
}
async function runAssistantAnalysis(generation,conversation=state.assistantConversation,investigationQuestion) {
  assertAssistantContext(generation,conversation);
  assistantMessage(assistantAnalysisSummary(analysisDraft()));
  await assistantRunMutation(generation,async()=>{
    const job=await submitAnalysis();
    const owner=assistantConversations.find(item=>item.id===conversation);
    if(job && owner) {
      delete owner.analysisDraft;
      if(investigationQuestion) owner.pendingInvestigation={job_id:job.id,question:investigationQuestion};
    }
    if(generation===state.generation && conversation===state.assistantConversation) {
      state.selectedJob=job.id;tab('assistant',true);
      const answer=assistantMessage(`${jobTitle(job)} · ${job.reused?'已关联相同任务':'分析已提交'}`);answer.dataset.task='analysis';
      if(job.reused && job.status==='completed') await appendReportCard(answer,job.id,generation);
      else answer.append(assistantJobProgress(job));
    }
  },conversation);
}
async function fillAssistantAnalysis(parameters,editing=false) {
  const generation=state.generation;
  if(!editing && !Object.keys(parameters).length) {state.analysisTimeRange=null;$('kind-select').value='trace';$('mode-select').value=DEFAULT_JANK_MODE;}
  const previous=editing ? analysisInstructions() : {};
  const application=parameters.application_name ?? previous.application;
  const focus=parameters.analysis_intent ?? previous.focus;
  $('analysis-intent').value=[application && '应用：'+application,focus].filter(Boolean).join('\n');
  const applicationOnly=parameters.application_name && Object.keys(parameters).every(key=>['application_name','dataset_ids'].includes(key));
  if(applicationOnly) {
    const selected=[...$('dataset-selection').querySelectorAll('input:checked')].map(x=>x.value).sort();
    if(!parameters.dataset_ids || JSON.stringify(selected)===JSON.stringify([...parameters.dataset_ids].sort())) return;
  }
  if(!editing || parameters.analysis_intensity) $('analysis-intensity').value=parameters.analysis_intensity || 'medium';
  if(!editing) {
    setDurationThreshold(33.3);
    $('radar-frames-threshold-number').value='';
    for(const [field,value] of Object.entries(THRESHOLD_FIELDS)) $(field).value=String(value);
  }
  if(parameters.dataset_ids) {
    const selected=new Set(parameters.dataset_ids);
    const traceNames=state.datasets.filter(d=>selected.has(d.id)).flatMap(d=>d.assets || []).filter(a=>a.kind==='trace').map(a=>a.name || '');
    $('platform-select').value=traceNames.length && traceNames.every(name=>/\.sys$/i.test(name)) ? 'harmony' : traceNames.length && traceNames.every(name=>/\.(?:ftrace|systrace)$/i.test(name)) ? 'aosp' : 'all';
    $('mode-select').value=DEFAULT_JANK_MODE;$('kind-select').value='trace';
  }
  if(parameters.duration_threshold_ms) setDurationThreshold(parameters.duration_threshold_ms);
  if(parameters.frame_interval_threshold_ms) $('frame-interval-threshold-number').value=String(parameters.frame_interval_threshold_ms);
  if(parameters.radar_frames_gt!==undefined && parameters.radar_frames_gt!==null) $('radar-frames-threshold-number').value=String(parameters.radar_frames_gt);
  if(parameters.fence_gap_threshold_ms) $('fence-gap-threshold-number').value=String(parameters.fence_gap_threshold_ms);
  const options=editing && !parameters.dataset_ids ? state.assistantOptions : {};
  state.assistantOptions={history_ids:parameters.history_ids ?? options?.history_ids ?? [],
    scheduled_at:parameters.scheduled_at ?? options?.scheduled_at};
  const {history_ids,scheduled_at}=state.assistantOptions;
  const notes=[history_ids.length && '对话已选择 '+history_ids.length+' 份历史结果',scheduled_at && '对话预约于 '+new Date(scheduled_at).toLocaleString()].filter(Boolean);
  $('assistant-task-options').textContent=notes.join(' · ');
  $('assistant-task-options').hidden=!notes.length;
  if(parameters.dataset_ids) {
    await loadAssistantDatasets(parameters.dataset_ids);const wanted=new Set(parameters.dataset_ids);
    if(generation !== state.generation || !state.user) throw new Error('登录状态已改变。');
    const traceNames=state.datasets.filter(data=>wanted.has(data.id)).flatMap(data=>data.assets || []).filter(asset=>asset.kind==='trace').map(asset=>asset.name || '');
    $('platform-select').value=traceNames.length && traceNames.every(name=>/\.sys$/i.test(name)) ? 'harmony' : traceNames.length && traceNames.every(name=>/\.(?:ftrace|systrace)$/i.test(name)) ? 'aosp' : 'all';
    const inputs=[...$('dataset-selection').querySelectorAll('input')];
    if([...wanted].some(id=>!inputs.some(input=>input.value===id))) throw new Error('指定数据未准备完成或不在当前加载范围，请先选择数据。');
    for(const input of inputs) input.checked=wanted.has(input.value);
    state.datasetRoles ||= {};
    for(const [index,id] of parameters.dataset_ids.entries()) state.datasetRoles[id]=parameters.dataset_roles?.[id] || (parameters.dataset_ids.length===2 && index===1 ? 'baseline' : 'target');
    for(const select of $('dataset-selection').querySelectorAll('select')) select.value=state.datasetRoles[select.dataset.id] || 'target';
    updateProfiles();for(const option of $('analysis-test-case').options)option.selected=false;updateTestCases();
  }
  if(parameters.profile_id) {if(![...$('profile-select').options].some(x=>x.value===parameters.profile_id)) throw new Error('分析配置不适用于所选数据。');$('profile-select').value=parameters.profile_id;}
  if(parameters.dataset_ids) state.analysisTimeRange=null;
  if(parameters.time_range) {
    const range=parameters.time_range;
    const exact=typeof range.start_ns==='string' && typeof range.end_ns==='string' && /^[0-9]{1,19}$/.test(range.start_ns) && /^[0-9]{1,19}$/.test(range.end_ns) && BigInt(range.end_ns)>BigInt(range.start_ns) && BigInt(range.end_ns)<=9223372036854775807n;
    if(!Number.isFinite(range.start_ms) || !Number.isFinite(range.end_ms) || range.start_ms<0 || range.end_ms<0 || (!exact && range.end_ms<=range.start_ms)) throw new Error('分析时间窗无效。');
    state.analysisTimeRange={...range,dataset_ids:[...$('dataset-selection').querySelectorAll('input:checked')].map(input=>input.value)};
  }
  if(parameters.analysis_kind) { const hasExcel=updateAnalysisRanges(); if(!['trace','fence-gap','startup'].includes(parameters.analysis_kind)) throw new Error('请选择丢帧分析或应用启动分析。'); if(parameters.analysis_kind==='fence-gap' && !hasExcel && !state.analysisTimeRange) throw new Error('时间窗分析需要 Excel 或明确的起止时间。'); $('kind-select').value=parameters.analysis_kind==='startup' ? 'startup' : 'trace';updateAnalysisRanges(); }
  if(parameters.mode) { if(!['frame_duration','present_fence','jank_event_sync','frame_interval'].includes(parameters.mode)) throw new Error('当前控制台不提供此故障识别方式，请选择帧耗时、Fence、雷达或帧间隔。'); $('mode-select').value=parameters.mode; }
  if(parameters.frame_platform) $('platform-select').value=parameters.frame_platform;
  if(parameters.frame_platform_by_side) $('platform-select').value=parameters.frame_platform_by_side.target==='guest' ? 'guest_vs_aosp' : 'aosp_vs_guest';
  if(parameters.test_case_names || parameters.test_case_name) {
    const names=parameters.test_case_names || [parameters.test_case_name];
    const options=[...$('analysis-test-case').options];
    if(!names.every(name=>options.some(option=>option.value===name)))throw new Error('指定用例不在所选数据中，请核对用例名称。');
    for(const option of options)option.selected=names.includes(option.value);
    updateTestCaseSummary();
  }
  updateAnalysisRanges();
}
async function loadAssistantDatasets(ids) {
  const generation=state.generation;
  if(!ids.length || ids.some(id=>!state.datasets.some(data=>data.id===id))) await loadDatasets();
  if(generation !== state.generation || !state.user) return;
  if(ids.some(id=>!state.datasets.some(data=>data.id===id)) && state.datasetCursor) await loadDatasets(true);
}
async function fillAssistantDirectory(parameters) {
  const generation=state.generation;
  tab('datasets');$('source-select').value='directory';$('source-select').dispatchEvent(new Event('change'));
  await loadRoots(state.generation);
  if(generation !== state.generation || !state.user) throw new Error('登录状态已改变。');
  if(parameters.root_id) $('root-select').value=parameters.root_id;
  if(parameters.relative_path) $('relative-path').value=parameters.relative_path;
}
async function sendAssistant(message, shortcut) {
  if(!state.user || $('assistant-form').dataset.busy || state.assistantMutationBusy) return;
  if(!shortcut) return sendInquiry(message);
  if(!state.assistantConversation) newAssistantConversation();
  const conversation=assistantConversations.find(item=>item.id===state.assistantConversation);
  if(!conversation) return;
  const generation=state.generation;
  openAssistant(true);assistantMessage(message,true);
  conversation.busy=true;conversation.cancelled=false;
  const activity=assistantActivity(conversation);updateAssistantComposer();
  try {state.assistantExecuting=true;await applyAssistantPlan(shortcut,generation);}
  catch(error) {activity.update(error.message);}
  finally {state.assistantExecuting=false;conversation.busy=false;activity.finish();
    if(state.assistantConversation===conversation.id) {saveAssistantConversation();updateAssistantComposer();}
    else guarded(()=>persistConversation(conversation));}
}
$('assistant-toggle').addEventListener('click',() => openAssistant(true));
async function sendInquiry(message, frameContext=null, continuationJob=null) {
  const provider='langchain';
  const chosen=!continuationJob && $('assistant-skills').activeSkill;
  if(!state.assistantConversation) {
    newAssistantConversation(provider,state.selectedJob);
  }
  const conversation=assistantConversations.find(item=>item.id===state.assistantConversation);
  if(!conversation || conversation.busy) return;
  const attachments=continuationJob?[]:[...(state.assistantAttachments || conversation.attachments || [])];
  if(conversation.jobChoices) {
    delete conversation.jobChoices;
    renderAssistantJobChoices(conversation);
  }
  if(chosen) setActiveSkill();
  conversation.provider=provider;
  const generation=state.generation;
  const pin=conversation.reportFrame;
  conversation.lastUser=message;
  if(conversation.title==='新对话') {conversation.title=(pin?pin.label+' · ':'').slice(0,32)+message.slice(0,24);$('assistant-title').textContent=conversation.title;renderConversationList();}
  openAssistant(true);
  if(continuationJob) assistantMessage('预分析结果已就绪，正在继续调查原问题。');
  else {
    const question=assistantMessage(chosen?`${message}\n\n使用个人 Skill：${chosen.name} · v${chosen.version}`:message,true);
    if(chosen) question.sentText=message;
    if(attachments.length) {
      const context=node('small',`本轮附件：${attachments.map(item=>item.file?.name || item.name).join('、')}`,'chat-inquiry-state');
      context.dataset.transient='true';question.append(context);
    }
  }
  conversation.busy=true;conversation.cancelled=false;
  conversation.controller=new AbortController();
  const activity=assistantActivity(conversation);
  updateAssistantComposer();
  let preview=null,previewLabel=null,toolView=null,terminal=null,terminalTitle=null;
  const toolCalls=new Map();
  const current=()=>generation===state.generation && state.assistantConversation===conversation.id;
  const updateTools=()=>{
    if(!current() || !toolCalls.size) return;
    if(!toolView) {toolView=conversationMessage('工具调用');toolView.className='assistant-answer chat-tool-progress';$('assistant-messages').append(toolView);}
    appendInquiryToolCalls(toolView,[...toolCalls.values()]);
  };
  try {
    if(!continuationJob) await uploadAssistantAttachments(generation,attachments,activity.update,()=>conversation.cancelled);
    if(conversation.cancelled) throw new Error('已停止等待；源文件附件保留在数据接入中。');
    const streaming=typeof ReadableStream!=='undefined' && typeof TextDecoder!=='undefined';
    const result=await request('/chat'+(streaming?'':'?stream=false'),{
      method:'POST',signal:conversation.controller.signal,timeout_ms:null,
      body:pin && !frameContext && !continuationJob
        ? {message,history:conversation.history,selected_job_id:conversation.selectedJob,report_frame:pin.frame,preview_vsync:pin.preview,related_frames:conversation.relatedFrames}
        : continuationJob?{message,history:conversation.history || [],selected_job_id:continuationJob,continue_preanalysis:true}:{message,...(conversation.analysisDraft?{has_analysis_draft:true}:{}),...(chosen?{skill:{id:chosen.id,version:chosen.version}}:{}),history:conversation.history || [],profile_id:$('profile-select').value,attachment_ids:attachments.map(item=>item.id).filter(Boolean),...(conversation.selectedJob?{selected_job_id:conversation.selectedJob}:{}),...(conversation.inquiryContext && (!conversation.selectedJob || conversation.inquiryContext.job_ids.includes(conversation.selectedJob))?{inquiry_context:conversation.inquiryContext}:{}),...(frameContext?{selected_job_id:frameContext.job_ids[0],inquiry_context:frameContext}:{})},
      ...(streaming?{onEvent:event=>{
        if(generation!==state.generation || conversation.cancelled) return;
        if(event.phase==='allocated' || event.type==='investigation_log') {
          if(!terminal) {
            terminal=node('details',undefined,'chat-tool-calls');
            terminalTitle=node('summary');terminal.append(terminalTitle);
            activity.element.append(terminal);
          }
          const line=event.type==='investigation_log'?`+${event.elapsed_seconds}s · ${event.message}`:event.message;
          terminalTitle.textContent=`调查日志 · ${event.endpoint} · ${line}`;
          terminal.append(node('div',line));
          if(terminal.children.length>201) terminal.children[1].remove();
        }
        if(event.type==='tool_call') toolCalls.set(event.call.id,event.call);
        if(event.type==='status' && event.phase==='finding') {activity.finding(event);return;}
        if(event.type==='status' && event.phase!=='received') activity.update(event.message,undefined,undefined,event.phase);
        if(!current()) return;
        if(event.type==='tool_call' || (!toolView && toolCalls.size)) updateTools();
        if(event.type==='text') {
          activity.update('正在生成回答…',undefined,undefined,'generating_answer');
          if(!preview) {
            preview=conversationMessage('');preview.className='assistant-answer chat-inquiry-preview';preview.setAttribute('aria-busy','true');
            previewLabel=node('small','生成中，待校验','chat-inquiry-state');preview.append(previewLabel);$('assistant-messages').append(preview);
          }
          renderChatText(preview.children[0],event.text);
        }
      }}:{})
    });
    if(generation!==state.generation || conversation.cancelled || conversation.deleted) return;
    if(result.plan ? typeof result.plan.action!=='string' : ![provider,'codrax'].includes(result.provider) || typeof result.reply!=='string') throw new Error('对话回答内容无效。');
    if(result.job_choices?.length) {
      conversation.jobChoices=result.job_choices;
      if(current()) renderAssistantJobChoices(conversation);
    }
    if(continuationJob) delete conversation.pendingInvestigation;
    result.tool_calls=result.tool_calls || [...toolCalls.values()];
    if(result.inquiry_context) {
      conversation.inquiryContext=result.inquiry_context;
      conversation.selectedJob=pin?conversation.selectedJob:result.report_job_id || null;
      if(state.assistantConversation===conversation.id) state.selectedJob=conversation.selectedJob;
    }
    if(result.plan?.action==='chat' && result.plan.report_job_id) {
      conversation.selectedJob=result.plan.report_job_id;
      if(current()) state.selectedJob=conversation.selectedJob;
    }
    const reply=result.plan?(result.plan.action==='chat'?result.plan.reply:`已返回操作建议：${result.plan.action}`):result.reply;
    conversation.history=[...(conversation.history || []),{role:'user',content:message},{role:'assistant',content:reply}].slice(-40);
    while(conversation.history.length>2 && new TextEncoder().encode(JSON.stringify(conversation.history)).length>120000) conversation.history.splice(0,2);
    activity.finish(!result.partial);
    if(state.assistantConversation!==conversation.id) {if(preview) preview.hidden=true;conversation.pendingResult=result;return;}
    state.assistantHistory=conversation.history;
    if(result.statistics) renderAgentStatistics(result);
    if(result.plan) {
      state.assistantExecuting=true;
      try {
        if(result.message && result.execution!=='auto' && result.plan.action!=='submit_analysis') assistantMessage(result.message);
        await applyAssistantPlan({...result.plan,execution:result.execution},generation);
      } finally {state.assistantExecuting=false;}
    } else {
      const answer=assistantMessage(result.reply);
      appendInquirySources(answer,result.sources || []);
      appendInquiryToolCalls(answer,result.tool_calls);
      if(result.can_replay_runnable) answer.append(button('自动复查调度等待',()=>sendInquiry('自动复查调度等待',result.inquiry_context)));
      if(result.replay_id) appendReplayEvidence(answer,{id:result.replay_id,job_id:result.report_job_id});
      else if(result.replay_evidence) {
        const evidence=node('details');
        evidence.dataset.transient='true';
        evidence.append(node('summary','查看本轮逐帧证据'),node('pre',JSON.stringify(result.replay_evidence,null,2)));
        answer.append(evidence);
      }
    }
    if(preview) preview.hidden=true;
  } catch(error) {
    if(continuationJob) delete conversation.pendingInvestigation;
    activity.update(error.message);
    if(generation===state.generation && !conversation.deleted) {
      for(const call of toolCalls.values()) if(call.status==='running') call.status='interrupted';
      if(preview) {preview.setAttribute('aria-busy','false');previewLabel.textContent='本轮未完成，以下内容未通过最终校验';}
      const text=(conversation.cancelled?'已停止本轮等待；已提交的分析任务不受影响。':error.message)+(preview?' 未校验的草稿未保存。':'');
      const answer=current()?assistantMessage(text):conversationMessage(text);
      appendInquiryToolCalls(answer,[...toolCalls.values()]);
      if(!current()) {conversation.transcript=[...(conversation.transcript || []),answer].slice(-100);conversation.messages=[...(conversation.messages || []),answer].slice(-30);}
    }
  }
  finally {
    if(toolView) toolView.hidden=true;
    conversation.busy=false;activity.finish();
    if(state.assistantConversation===conversation.id) {saveAssistantConversation();updateAssistantComposer();}
    else guarded(()=>persistConversation(conversation));
  }
}
$('assistant-close').addEventListener('click',() => openAssistant(false));
function resetSkillChoice(skill=null) {
  $('assistant-skills').chosen=skill;
  $('assistant-skill-title').textContent=skill?`${skill.name} · v${skill.version}`:'新建技能';
  $('assistant-skill-name').value=skill?.name || '';
  $('assistant-skill-body').value=skill?.body || '';
  $('assistant-skill-save').textContent=skill?'保存修改':'添加到我的技能';
  $('assistant-skill-delete').hidden=!skill;
  $('assistant-skill-use').hidden=!skill;
}
function openSkillEditor({skill=null,draft=null,creator=false,source=null}={}) {
  resetSkillChoice(skill);
  const dialog=$('assistant-skills'),link=$('assistant-skill-source-link');
  $('assistant-skill-source').hidden=!source;
  if(source) {link.href=source.url;link.textContent=source.label;}
  $('skill-creator-panel').hidden=!creator;
  $('assistant-skill-description').value='';
  $('assistant-skill-question').hidden=true;
  $('assistant-skill-notice').textContent='';
  if(draft) {
    $('assistant-skill-title').textContent=draft.name;
    $('assistant-skill-name').value=draft.name;
    $('assistant-skill-body').value=draft.body;
  }
  if(!dialog.open) dialog.showModal();
  $(creator?'assistant-skill-description':'assistant-skill-name').focus();
}
function setActiveSkill(skill=null) {
  $('assistant-skills').activeSkill=skill;
  const control=$('assistant-active-skill');
  control.hidden=!skill;
  control.textContent=skill?`本轮技能：${skill.name} · 移除`:'';
}
async function loadPersonalSkills() {
  const generation=state.generation,list=await request('/skills');
  if(generation!==state.generation) return;
  $('catalog-personal-skills').replaceChildren(...list.items.map(item=>{
    const open=async enable=>{
      const skill=await request('/skills/'+encodeURIComponent(item.id));
      if(generation!==state.generation || state.activeTab!=='customize' || customizeSection!=='skills') return;
      if(enable) enableSkillForTurn(skill);
      else openSkillEditor({skill,creator:true});
    };
    return catalogCard(item.name,`个人技能 · v${item.version}`,'◇','personal','已添加',()=>open(false),
      {label:'启用',action:()=>open(true)});
  }));
  filterCatalog();
}
let customizeSection='skills';
let skillFilter='all';
let pluginsLoaded=false;
let catalogPlugins={enabled:false,items:[]};
function catalogCard(name,description,icon,tone,status,action,secondary=null) {
  const entry=node('li'),control=button('',action),label=node('span'),mark=node('span',icon);
  entry.className='catalog-entry';
  control.className='catalog-card';label.className='catalog-card-label';mark.className=`catalog-icon catalog-icon-${tone}`;
  mark.setAttribute('aria-hidden','true');
  label.append(node('strong',name),node('small',description));
  const badge=node('span',status);badge.className='catalog-badge';
  control.append(mark,label,badge);entry.append(control);
  if(secondary) {
    const cta=button(secondary.label,secondary.action);
    cta.className='catalog-cta';cta.setAttribute('aria-label',`${secondary.label} ${name}`);entry.append(cta);
  }
  entry.dataset.search=`${name} ${description} ${status}`.toLocaleLowerCase();
  return entry;
}
function filterCatalog() {
  const query=$('catalog-search').value.trim().toLocaleLowerCase();
  if(customizeSection==='plugins') {
    const items=[...$('workbench-plugin-list').children];
    for(const entry of items) entry.hidden=!entry.dataset.search.includes(query);
    if(pluginsLoaded) $('workbench-plugin-status').textContent=items.some(item=>!item.hidden)?'':
      (items.length?'没有匹配的插件。':'当前工作台未配置插件。');
    return;
  }
  let hasResults=false;
  for(const group of document.querySelectorAll('[data-skill-group]')) {
    const kind=group.dataset.skillGroup,items=[...$(`catalog-${kind}-skills`).children];
    for(const entry of items) entry.hidden=!entry.dataset.search.includes(query);
    const hasItems=items.some(item=>!item.hidden),selected=skillFilter==='all' || skillFilter===kind;
    group.hidden=!selected || (Boolean(query) && !hasItems);
    hasResults ||= selected && hasItems;
  }
  $('catalog-personal-empty').hidden=Boolean($('catalog-personal-skills').children.length);
  $('catalog-skill-no-match').hidden=!query || hasResults;
}
async function openCustomizeSection(section) {
  const search=$('catalog-search');
  if(customizeSection!==section) search.value='';
  customizeSection=section;
  const skills=section==='skills';
  for(const item of document.querySelectorAll('[data-customize]')) item.setAttribute('aria-selected',String(item.dataset.customize===section));
  $('catalog-title').textContent=skills?'技能库':'工作台插件';
  search.placeholder=skills?'搜索技能':'搜索插件';
  $('assistant-skill-add').hidden=!skills;
  $('workbench-plugin-add').hidden=skills;
  $('customize-skills').hidden=!skills;
  $('customize-plugins').hidden=skills;
  if(skills) {filterCatalog();return loadPersonalSkills();}
  const generation=state.generation,status=$('workbench-plugin-status'),list=$('workbench-plugin-list');
  $('workbench-plugin-add').disabled=true;
  catalogPlugins={enabled:false,items:[]};
  pluginsLoaded=false;
  status.textContent='正在读取插件配置…';list.replaceChildren();
  const result=await request('/agent/plugins');
  if(generation!==state.generation || customizeSection!=='plugins') return;
  catalogPlugins=result;
  $('workbench-plugin-add').disabled=false;
  for(const plugin of result.items) {
    const description=plugin.name==='filesystem'?'访问工作台配置允许的目录。':
      plugin.name==='harmony_perf'?'在授权的鸿蒙 Trace 中补查事件、调用树和性能指标。':'为工作台对话提供已配置的 MCP 工具。';
    const badge=!result.enabled?'部署未启用':plugin.enabled?'已启用':'可启用';
    const open=()=>{
      $('workbench-plugin-name').textContent=plugin.display_name;
      $('workbench-plugin-description').textContent=description;
      $('workbench-plugin-detail-status').textContent=badge;
      $('workbench-plugin-detail-error').textContent='';
      const toggle=$('workbench-plugin-toggle');toggle.hidden=!result.enabled;
      toggle.textContent=plugin.enabled?'停用':'启用';
      toggle.dataset.name=plugin.name;toggle.dataset.enabled=String(!plugin.enabled);
      $('workbench-plugin-detail').showModal();
    };
    const entry=catalogCard(plugin.display_name,description,'⎔','plugin',badge,open,
      result.enabled?{label:plugin.enabled?'管理':'启用',action:open}:null);
    entry.dataset.search+=` ${plugin.name.toLocaleLowerCase()}`;
    list.append(entry);
  }
  pluginsLoaded=true;filterCatalog();
}
async function setWorkbenchPlugin(name,enabled) {
  const generation=state.generation;
  await request('/agent/plugins/'+encodeURIComponent(name),{method:'PUT',body:{enabled}});
  if(generation!==state.generation) return;
  $('workbench-plugin-detail').close();$('workbench-plugin-picker').close();
  if(customizeSection==='plugins') await openCustomizeSection('plugins');
}
$('workbench-plugin-toggle').addEventListener('click',async()=>{
  const control=$('workbench-plugin-toggle');
  control.disabled=true;
  try {await setWorkbenchPlugin(control.dataset.name,control.dataset.enabled==='true');}
  catch(error) {$('workbench-plugin-detail-error').textContent=error.message;}
  finally {control.disabled=false;}
});
$('workbench-plugin-add').addEventListener('click',()=>{
  const {enabled,items}=catalogPlugins,available=items.filter(item=>!item.enabled);
  const status=$('workbench-plugin-picker-status');
  status.textContent=!enabled?'部署尚未启用工作台对话插件。':available.length?'选择要为当前账号启用的插件。':'暂无其他可添加的插件。';
  $('workbench-plugin-picker-list').replaceChildren(...(enabled?available.map(plugin=>{
    const entry=node('li');
    entry.append(button(`添加 ${plugin.display_name}`,async()=>{
      try {await setWorkbenchPlugin(plugin.name,true);} catch(error) {status.textContent=error.message;}
    }));
    return entry;
  }):[]));
  $('workbench-plugin-picker').showModal();
});
$('catalog-search').addEventListener('input',filterCatalog);
document.querySelectorAll('[data-skill-filter]').forEach(control=>control.addEventListener('click',()=>{
  skillFilter=control.dataset.skillFilter;
  for(const item of document.querySelectorAll('[data-skill-filter]')) item.setAttribute('aria-pressed',String(item===control));
  filterCatalog();
}));
$('assistant-skill-add').addEventListener('click',()=>openSkillEditor({creator:true}));
$('assistant-skill-close').addEventListener('click',()=>$('assistant-skills').close());
document.querySelectorAll('[data-customize]').forEach(item=>item.addEventListener('click',()=>guarded(()=>openCustomizeSection(item.dataset.customize))));
$('assistant-active-skill').addEventListener('click',()=>setActiveSkill());
function enableSkillForTurn(skill) {
  if(state.assistantConversation && assistantConversations.find(item=>item.id===state.assistantConversation)?.busy) {
    notice('请等待当前回复完成。');return;
  }
  setActiveSkill(skill);
  if($('assistant-skills').open) $('assistant-skills').close();
  openAssistant(true);
}
$('assistant-skill-use').addEventListener('click',()=>{
  const skill=$('assistant-skills').chosen;
  if(!skill) return;
  if($('assistant-skill-name').value.trim()!==skill.name || $('assistant-skill-body').value.trim()!==skill.body) {
    notice('请先保存技能修改。');return;
  }
  enableSkillForTurn(skill);
});
const skillTemplates={
  frame:{name:'单帧卡顿调查',body:`适用范围
用于解释已有任务中的一个卡顿帧，或按用户指定的条件从报告里选择一帧深入调查。先核对任务、版本侧、操作、应用、帧标识和 Trace 来源；存在多个同样符合的对象且选择会改变结论时，先请用户选择。

调查步骤
1. 从报告取得帧起止在 Trace 时钟中的半开区间、线程与报告引用。区分展示序号、观测 ID 和平台帧 ID。使用报告确认的帧边界与平台帧预算，标明采集缺口和无法关联的端点。
2. 沿影响该帧完成的链路，量化关键线程的 Running、Runnable、阻塞和未知区间。标注每段起止、持续时间和线程。跨线程区间会重叠，沿关键路径解释对帧完成的影响。
3. 根据最长且可能影响帧完成的区间选择下一步：Running 查耗时事件及其子过程；Runnable 查唤醒、实际调度和相关 CPU 占用；阻塞查等待对象、持有者或可关联的 IPC 请求和回复。只有因果链能闭合时，才写成已确认原因。
4. Android 对照可见的 FrameTimeline 或帧事件；鸿蒙使用报告关联的帧边界和实际 HiTrace、调度事件；卓易通分别标注宿主与客体的线程归属，跨侧推断需要时钟和事件对应证据。仅在已授权的帧或窗口内补查。

输出与停止条件
先交代帧耗时与直接观察到的主要区间，再给出证据引用、已证实的影响和剩余未知。举例：唤醒后 9 ms 才运行，可确认这段调度等待；若缺少同一 CPU 的占用证据，具体竞争者待核验。若有正常帧对照，将目标帧耗时与两帧差值分开写。`},
  compare:{name:'版本性能对比',body:`适用范围
用于解读一份已有目标版本和基线版本的对比报告。先记录两个版本、平台、来源、应用及用户关注的操作和指标；报告任一侧缺失时，请用户选定已有对比报告。

调查步骤
1. 按各侧的执行 ID、操作和 Trace 覆盖确认对应关系。同执行 ID、同操作、双方有 Trace 且无测试差异时直接对照。应用事件不影响操作统计。把整窗观测、共同阶段和已确认配对帧分别核对，并说明样本数、覆盖率与排除原因。
2. 比较同义阶段和指标，列目标值、基线值、差值及单位。核对启动类型、实际起止点、覆盖与分母。首绘、提交和呈现使用各自端点；目标冷启动与基线热启动的整体差值只作背景，共同阶段可单独对照。
3. 优先复查影响结论的差异。用同阶段的线程状态、调用、等待链或可信配对帧核对。将目标自身最耗时区间与相比基线增加的区间分开。需要补查时只查对应两侧的授权窗口，以相同字段和统计口径记录覆盖。
4. Android 与鸿蒙分别使用各自有证据的事件语义；卓易通先区分宿主、客体及可见窗口。跨平台匹配须有相同行为端点与明确对应证据。将已确认对应、可参考、无法判断逐项标明。

输出与停止条件
回答哪个阶段或指标有何差异，并提供两侧数值、引用和具体操作。举例：仅首帧呈现在两侧都有采集，就比较该端点；若基线缺采 Binder，只说明该机制的版本差异待核验。保留报告原有统计和根因排序。`},
  review:{name:'报告结论核验',body:`适用范围
用于核对已有报告里的指定结论、统计或证据引用。先确定任务、版本侧、应用、报告段落和要核验的原句。无法确定对象时先问清所指结论。

核验步骤
1. 把原句拆成可验证的事实、比较、推断和因果主张。逐项打开对应引用，核对任务、观测、侧别、帧或窗口及来源，对引用缺失与引用内容不符分别记录。
2. 对数值核对单位、样本、分母、时间窗、阈值和统计方式。用同一范围内的数值做一致性复算。区分真实零值、缺采、未知及未通过阈值的候选。
3. 对因果主张核对事件顺序、涉及线程或进程、覆盖关键路径的时间和替代解释。Android、鸿蒙和卓易通均核对对应平台的已采点位；卓易通涉及跨侧归因时，还需两侧的时间对齐与关联证据。
4. 优先用现有报告与可核验引用。用户允许回溯且当前工具具备能力时，只补查对应引用或窗口，并保留报告原有结果。遇到口径或证据冲突，记录冲突位置及待复核项。

输出与停止条件
逐条给出原结论、核验状态、证据引用和剩余限制。状态使用有证据支持、部分支持、证据不足或与证据冲突。例如，报告写“锁竞争导致 20 ms”，若现有证据只支持 20 ms 阻塞，则标记耗时有支持、锁机制待核验。`},
  perfetto:{name:'Perfetto Trace 分析',body:`适用范围
用于从已有任务的追踪证据解释启动、操作卡顿或指定区间的性能现象。仅使用工作台当前可用、且已授权到该任务的查询能力。先明确任务、来源、平台、应用或线程、起止、时间单位与 Trace 时钟基准。范围不唯一时先澄清。

调查步骤
1. 从报告、关键事件或帧记录定位现象。启动先核对冷、温、热状态能否确认，以及开始与结束各代表的事件；操作卡顿先找触发动作、异常阶段和呈现端点。部分端点缺采时，只量化已闭合的区间。
2. 对关键线程分解 Running、Runnable、阻塞及未知耗时，核对区间是否跨层重叠。调度等待查唤醒到上 CPU 的时间；运行热点查事件及子过程；同步 IPC 查请求、对端处理、返回以及与调用方等待的重叠。
3. Android 按实际采到的 FrameTimeline、调度与 Binder 验证；鸿蒙使用可关联的 HiTrace、帧、调度和 IPC 证据；卓易通分别核对宿主与客体，时钟与事件关联验证通过后再串联两侧。
4. 按可见证据选择最能区分原因的下一次查询。CPU 繁忙、频率降低或 GPU 事件只在时间关系及关键路径证据匹配时用于归因。工具无法查询的信号，写明所缺点位或范围。

输出与停止条件
给出一条带起止点、线程和引用的短时间线；分别列出实测耗时、可证实的机制以及待核验部分。举例：若启动进程在窗内等待 18 ms，但只可见 Binder 请求，则保留等待事实，并指出需配对回复和对端执行记录才能量化 Binder 的影响。`},
  systematicDebugging:{name:'系统化排障',body:`适用范围
用于已有报告或 Trace 中原因尚不明确、证据互相冲突、或者有多个候选原因的性能异常。先确认预期、实际偏差、任务和要验证的指标。明确样本是单次观测、稳定复现还是偶发。

调查步骤
1. 用现有报告和授权的追踪片段固定异常窗口，列出已确认事实与未知项。有正常样本时，先核对同平台、同操作、同阶段与同口径，保留能比较的区间。
2. 从异常完成点沿线程、进程或渲染阶段向上游找最早可测偏离。保留 Android、鸿蒙的实际点位语义；卓易通先分别查宿主与客体，跨侧结论要求时钟和事件关联。
3. 针对主要候选写出可证伪预期，再选择能区分候选的一次查询。例：若猜测调度等待，预期主要时间处于 Runnable 且唤醒到上 CPU 间隔明显；若猜测同步阻塞，预期有等待区间及可核对的依赖链。根据观测更新候选。
4. 证据链闭合后量化影响。证据不足时，指出下一条最能区分候选的查询或需补采的点位。若建议修复，只给出用户可采取且有证据指向的改动，并写明复验条件。

输出与停止条件
给出可复核的异常描述、证据和反证、已确认的影响、仍待验证的候选，以及用同场景和同指标复测的验收标准。`},
};
const systemSkillCards=[
  {name:'Skill Creator',description:'根据用途起草新技能，或改写已有技能。',icon:'✎',tone:'creator',status:'内置',creator:true},
  {draft:skillTemplates.perfetto,description:'调查启动、卡顿、调度等待和 IPC 的 Trace 证据。',icon:'∿',tone:'trace',status:'开源适配',
    source:{label:'Google Perfetto 原版',url:'https://perfetto.dev/docs/getting-started/using-ai'}},
  {draft:skillTemplates.systematicDebugging,description:'通过复现、对照和逐个验证假设定位原因。',icon:'◎',tone:'trace',status:'开源适配',
    source:{label:'Superpowers 原版',url:'https://github.com/obra/superpowers/tree/main/skills/systematic-debugging'}},
  {draft:skillTemplates.frame,description:'核对单帧的执行、等调度和阻塞时间。',icon:'▣',tone:'template',status:'模板'},
  {draft:skillTemplates.compare,description:'在已有对比报告里核对阶段、指标和可信配对帧。',icon:'◫',tone:'template',status:'模板'},
  {draft:skillTemplates.review,description:'核验报告中的测量口径、证据和结论。',icon:'⊙',tone:'template',status:'模板'},
];
$('catalog-system-skills').replaceChildren(...systemSkillCards.map(item=>{
  const open=()=>openSkillEditor(item);
  return catalogCard(item.name || item.draft.name,item.description,item.icon,item.tone,item.status,open,
    {label:item.creator?'创建':'添加',action:open});
}));
$('assistant-skill-generate').addEventListener('click',()=>guarded(async()=>{
  const control=$('assistant-skill-generate'),input=$('assistant-skill-description'),generation=state.generation;
  const description=input.value.trim();
  if(!description) {input.focus();notice('请描述希望复用的分析方法。');return;}
  if(control.disabled) return;
  const nameField=$('assistant-skill-name'),bodyField=$('assistant-skill-body'),question=$('assistant-skill-question');
  const name=nameField.value,body=bodyField.value;
  const chosen=$('assistant-skills').chosen;
  question.hidden=true;
  control.disabled=true;control.textContent='正在生成…';
  try {
    const draft=await request('/skills/draft',{method:'POST',body:{description,...(name.trim() && body.trim()?{draft:{name,body}}:{})},timeout_ms:120000});
    if(generation!==state.generation || !$('assistant-skills').open || input.value.trim()!==description || nameField.value!==name || bodyField.value!==body || $('assistant-skills').chosen!==chosen) return;
    if(draft.question) {
      question.textContent=draft.question;question.hidden=false;
      const followup=`${description}\n\n${draft.question}\n回答：`;
      if(followup.length<input.maxLength) input.value=followup;
      input.focus();
    } else {
      nameField.value=draft.name;bodyField.value=draft.body;
      nameField.focus();
    }
  } finally {control.disabled=false;control.textContent='起草技能';}
}));
$('assistant-skill-save').addEventListener('click',()=>guarded(async()=>{
  const control=$('assistant-skill-save'),generation=state.generation,old=$('assistant-skills').chosen;
  if(control.disabled) return;
  control.disabled=true;
  try {
    const value={name:$('assistant-skill-name').value.trim(),body:$('assistant-skill-body').value.trim()};
    const skill=await request(old?'/skills/'+encodeURIComponent(old.id):'/skills',
      {method:old?'PUT':'POST',body:old?{...value,version:old.version}:value});
    if(generation!==state.generation) return;
    await loadPersonalSkills();
    if(generation===state.generation) {
      if($('assistant-skills').activeSkill?.id===skill.id) setActiveSkill(skill);
      resetSkillChoice(skill);
    }
  } finally {control.disabled=false;}
}));
$('assistant-skill-delete').addEventListener('click',()=>guarded(async()=>{
  const generation=state.generation,skill=$('assistant-skills').chosen;
  if(!skill || !window.confirm(`从个人库删除「${skill.name}」？`)) return;
  await request('/skills/'+encodeURIComponent(skill.id),{method:'DELETE',body:{version:skill.version}});
  if(generation===state.generation) {
    if($('assistant-skills').activeSkill?.id===skill.id) setActiveSkill();
    $('assistant-skills').close();resetSkillChoice();await loadPersonalSkills();
  }
}));
$('assistant-panel').addEventListener('keydown',event => {if(event.key === 'Escape') openAssistant(false);});
$('assistant-form').addEventListener('submit',event => {event.preventDefault();if($('assistant-form').dataset.busy || state.assistantMutationBusy) return;const message = $('assistant-input').value.trim();if(message) {$('assistant-input').value = '';sendAssistant(message);}});
const assistantShortcuts = {'查看正在运行的任务':{action:'jobs',status:'running'},'查看 Agent 状态':{action:'agents'},'新建分析':{action:'analysis'}};
document.querySelectorAll('[data-assistant]').forEach(item => item.addEventListener('click',() => sendAssistant(item.dataset.assistant,assistantShortcuts[item.dataset.assistant])));
// Persist only text and verified references, never DOM actions or file bytes.
const assistantConversations=[];
if(inReport) {
  document.body.classList.add('report-embed');
  $('workspace-sidebar').popover='auto';
  $('assistant-tools').hidden=false;
  $('assistant-start').addEventListener('click',()=>newAssistantConversation());
  $('assistant-scope').addEventListener('click',()=>{
    const item=assistantConversations.find(x=>x.id===state.assistantConversation);
    if(!item?.reportFrame && state.selectedJob===reportJob) newAssistantConversation();
    else selectReportContext(null);
  });
  window.addEventListener('message',event=>{
    if(event.source!==window.parent || event.origin!==location.origin || event.data?.type!=='codrax.report-context')return;
    reportJob=event.data.job;
    if(event.data.selection) selectReportContext(event.data.selection);
    else {state.selectedJob=reportJob; updateAssistantComposer();}
  });
}
function selectReportContext(selection){
  const active=assistantConversations.find(item=>item.id===state.assistantConversation);
  if(active && (active.selectedJob===reportJob || active.reportFrame && selection) && !active.archived && !active.busy && !active.unloaded){
    if(active.reportFrame && active.history.length){
      const previous={job_id:active.selectedJob,frame:active.reportFrame.frame};
      if(Number.isSafeInteger(active.reportFrame.vsync)) previous.vsync=active.reportFrame.vsync;
      active.relatedFrames=[...(active.relatedFrames || []),previous].filter(item=>
        item.job_id!==reportJob || JSON.stringify(item.frame)!==JSON.stringify(selection?.frame)).slice(-2);
    }
    state.selectedJob=active.selectedJob=reportJob;
    active.reportFrame=selection;
    delete active.inquiryContext;
    scheduleConversationSave(active);
    updateAssistantComposer();
    openAssistant(true);
    return;
  }
  const key=JSON.stringify(selection?.frame);
  const existing=assistantConversations.find(item=>item.selectedJob===reportJob && !item.archived && JSON.stringify(item.reportFrame?.frame)===key);
  if(existing) selectAssistantConversation(existing.id);
  else newAssistantConversation('langchain',reportJob,selection);
}
function updateConversationPresentation() {
  const populated=[...$('assistant-messages').children].some(x=>x.className!=='chat-welcome' && !x.hidden);
  $('assistant-panel').dataset.empty=String(!populated);
}
function messageAction(label,path,action) {
  const control=button('',action);control.setAttribute('aria-label',label);control.title=label;
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg'),shape=document.createElementNS('http://www.w3.org/2000/svg','path');
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');shape.setAttribute('d',path);svg.append(shape);control.append(svg);return control;
}
function statisticsColumns(data) {
  return data.query?.group==='startup_cohort' ? [['name',data.group_label],['side','版本侧'],
    ...Object.entries(data.metrics).map(([field,label])=>[field,label+(field.endsWith('_ms')?'(ms)':'')])] :
    [['name',data.group_label],['side','版本侧'],['count','记录数'],['duration_ms','区间时长(ms)'],['impact_ms','主要根因影响(ms)'],['impact_known_count','已知影响记录数']];
}
function statisticsCsv(rows, groupLabel, columns=null) {
  const cell=value=>'"'+String(typeof value==='string' && /^(?:\s*[=+@\-]|[\t\r])/.test(value)?"'"+value:value).replace(/"/g,'""')+'"';
  columns=columns || [['name',groupLabel],['side','版本侧'],['count','已分析记录数'],['duration_ms','区间总时长(ms)'],['impact_ms','主要根因影响时长(ms)'],['impact_known_count','已知影响记录数']];
  return '\ufeff'+[[...columns.map(([,label])=>label),'生成工具'],
    ...rows.map(row=>[...columns.map(([key])=>row[key] ?? '未观测'),'Codrax'])].map(row=>row.map(cell).join(',')).join('\r\n');
}
function renderAgentStatistics(result) {
  for(const data of result.statistics || []) {
    const answer=assistantMessage(`${data.job_id} · ${data.group_label}统计 · ${data.metric_label}`);
    renderStatistics(answer,data);
  }
}
function renderStatistics(answer,data) {
  const box=node('section',undefined,'chat-statistics'),controls=node('div',undefined,'statistics-controls');
  const startup=data.query.group==='startup_cohort',columns=statisticsColumns(data);
  let sortKey=data.query.metric,descending=true;
  const metric=node('select'),filter=node('input');
  metric.setAttribute('aria-label','统计指标');filter.setAttribute('aria-label','筛选统计类别');filter.placeholder='筛选类别…';
  for(const [value,label] of Object.entries(data.metrics || {count:'记录数量',duration_ms:'区间总时长',impact_ms:'主要根因影响时长'})) {const item=node('option',label);item.value=value;metric.append(item);}
  metric.value=data.query.metric;
  const plot=node('div',undefined,'statistics-plot'),caption=node('p'),table=node('table'),scroll=node('div',undefined,'statistics-table-scroll');scroll.append(table);
  const selectedRows=()=>data.rows.filter(row=>row.name.toLowerCase().includes(filter.value.trim().toLowerCase())).sort((a,b)=>{
    if(a[sortKey]==null || b[sortKey]==null)return a[sortKey]==null ? (b[sortKey]==null?0:1) : -1;
    const difference=typeof a[sortKey]==='number'?a[sortKey]-b[sortKey]:String(a[sortKey]).localeCompare(String(b[sortKey]),'zh-CN');return descending?-difference:difference;
  });
  const csv=button('导出筛选 CSV',()=>{const blob=new Blob([statisticsCsv(selectedRows(),data.group_label,columns)],{type:'text/csv;charset=utf-8'}),url=URL.createObjectURL(blob),link=node('a');link.href=url;link.download='statistics.csv';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);});
  const excel=node('a','导出全量 Excel');excel.href=API+`/jobs/${encodeURIComponent(data.job_id)}/statistics?`+new URLSearchParams({...data.query,format:'xlsx'});excel.setAttribute('download','');
  const detail=button('查看分析任务',()=>openAssistantJob(data.job_id));
  controls.append(metric,filter,csv,excel,detail);box.append(controls,caption,plot,scroll,node('p',data.scope,'statistics-accounting'),node('p',data.accounting,'statistics-accounting'),node('p','workbench','codrax-statistics-watermark'));answer.append(box);
  answer.statisticsRef={job_id:data.job_id,...data.query};
  const number=value=>value==null?'未观测':Number(value).toLocaleString('zh-CN',{maximumFractionDigits:3});
  const svgNode=(tag,attrs={},text)=>{const item=document.createElementNS('http://www.w3.org/2000/svg',tag);for(const [key,value] of Object.entries(attrs)) item.setAttribute(key,String(value));if(text!==undefined) item.textContent=text;return item;};
  function redraw() {
    answer.statisticsRef={...data.query,job_id:data.job_id,chart:'auto',metric:metric.value};
    const rows=selectedRows(),key=metric.value,unit=key==='count'?(startup?'次':'条'):'ms';
    const measured=rows.filter(row=>typeof row[key]==='number' && Number.isFinite(row[key]));
    const additive=!startup || key==='count',total=additive?measured.reduce((sum,row)=>sum+row[key],0):null;
    const chartType=measured.length<2 ? 'table' : data.chart==='pie' && key==='count' ? 'pie' : 'bar';
    caption.textContent=startup ? `筛选后 ${rows.length} 个分组与版本侧 · ${additive?`合计 ${number(total)} 次`:'中位数不跨组求和或平均'}（未观测不补0）` :
      `筛选后 ${rows.length} 个类别 · 合计 ${number(total)} ${unit}（数量按记录去重，时长按记录累计）`;
    table.replaceChildren();const head=node('thead'),headRow=node('tr');
    for(const [field,label] of columns) {
      const th=node('th'),sort=button(label+(sortKey===field?(descending?' ↓':' ↑'):''),()=>{descending=sortKey===field?!descending:true;sortKey=field;redraw();});sort.setAttribute('aria-label','按'+label+'排序');th.append(sort);headRow.append(th);
    }
    head.append(headRow);const body=node('tbody');
    for(const row of rows) {const tr=node('tr');for(const [field] of columns) {const value=row[field];tr.append(node('td',field==='side'?(value==='target'?'目标':'基线'):value==null?'未观测':typeof value==='number'?number(value):value));}body.append(tr);}
    table.append(head,body);plot.replaceChildren();plot.hidden=chartType==='table';
    if(!rows.length) {plot.append(node('p','没有符合筛选条件的记录。'));return;}
    if(chartType==='table') return;
    const items=measured.slice(0,20),max=Math.max(1,...items.map(row=>row[key])),svg=svgNode('svg',{viewBox:`0 0 720 ${chartType==='bar'?items.length*34+32:330}`,role:'img','aria-label':`${data.group_label} ${chartType==='pie'?'饼图':'柱状图'}，单位${unit}`});
    const tip=row=>`${row.name} · ${row.side==='target'?'目标':'基线'}：${number(row[key])} ${unit}`;
    const select=row=>{filter.value=row.name;redraw();};
    const selectable=(shape,row)=>{shape.append(svgNode('title',{},tip(row)));shape.setAttribute('tabindex','0');shape.setAttribute('role','button');shape.setAttribute('aria-label',tip(row));shape.addEventListener('click',()=>select(row));shape.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' ') {event.preventDefault();select(row);}});return shape;};
    if(chartType==='bar') {
      items.forEach((row,index)=>{const y=16+index*34;svg.append(svgNode('text',{x:0,y:y+16},row.name.length>24?row.name.slice(0,24)+'…':row.name));svg.append(selectable(svgNode('rect',{x:250,y,width:400*row[key]/max,height:22,rx:4,fill:row.side==='target'?'#333':'#999'}),row));svg.append(svgNode('text',{x:658,y:y+16},number(row[key])));});
    } else if(chartType==='pie') {
      if(total<=0) {plot.append(node('p','当前指标总值为0，无法绘制占比。'));return;}
      let angle=-Math.PI/2;
      items.forEach((row,index)=>{const next=angle+row[key]/total*Math.PI*2,color=`hsl(215 10% ${25+index%10*6}%)`;
        if(row[key]>0) {const shape=row[key]===total?svgNode('circle',{cx:160,cy:160,r:125,fill:color}):svgNode('path',{d:`M160 160 L${160+125*Math.cos(angle)} ${160+125*Math.sin(angle)} A125 125 0 ${next-angle>Math.PI?1:0} 1 ${160+125*Math.cos(next)} ${160+125*Math.sin(next)} Z`,fill:color,stroke:'#fff','stroke-width':1});svg.append(selectable(shape,row));}
        svg.append(svgNode('text',{x:310,y:18+index*15},`${row.name.slice(0,24)} · ${number(row[key])} ${unit} · ${number(row[key]/total*100)}%`));angle=next;
      });
    }
    plot.append(svg);if(measured.length>20) plot.append(node('p','图中显示当前排序前20项；表格和CSV保留全部筛选记录。'));
    if(measured.length<rows.length)plot.append(node('p','未观测项仅在表格显示，图中不按0绘制。'));
  }
  metric.addEventListener('change',()=>{sortKey=metric.value;descending=true;redraw();});filter.addEventListener('input',redraw);redraw();
}
// Render a bounded Markdown subset with DOM nodes, never model-provided HTML.
async function copyChatMessage(text) {
  if(navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return notice('已复制');
    } catch {
      // Embedded browsers may disallow clipboard-write but allow copying a selection.
    }
  }
  const dialog=node('dialog',undefined,'catalog-dialog');
  dialog.setAttribute('aria-label','手动复制消息');
  const field=node('textarea');
  field.readOnly=true;field.rows=10;field.value=text;
  field.setAttribute('aria-label','消息原文');
  dialog.append(node('p','浏览器限制了自动复制。请按 Ctrl+C（Mac 上按 ⌘C），或长按选中的文字复制。'),
    field,button('关闭',()=>dialog.close()));
  dialog.addEventListener('close',()=>dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  field.select();
  try {
    if(!document.execCommand?.('copy')) return;
  } catch {
    return; // Leave the original text selected for manual copying.
  }
  dialog.close();
  notice('已复制');
}
function conversationMessage(text,user=false) {
  const message=node('div',undefined,user?'assistant-question':'assistant-answer');
  const content=node('div');renderChatText(content,text,user);message.append(content);
  const tools=node('div',undefined,'chat-message-tools');
  tools.append(messageAction('复制','M9 9h11v11H9zM5 15H4V4h11v1',()=>copyChatMessage(content.dataset.rawText ?? content.textContent)));
  if(user) tools.append(messageAction('编辑后重发','m4 16 12-12 4 4-12 12H4zM13 7l4 4',()=>{
    if($('assistant-form').dataset.busy) return;
    const input=$('assistant-input');
    input.value=message.sentText ?? content.textContent;
    input.dispatchEvent(new Event('input'));
    input.focus();
  }));
  message.append(tools);return message;
}
async function appendReportCard(answer,jobId,generation=state.generation) {
  answer.reportRef=jobId;
  const card=node('section',undefined,'chat-report-card');card.append(node('strong','完整分析报告'));
  answer.append(card);
  try {
    const [detail,artifacts]=await Promise.all([request(`/jobs/${encodeURIComponent(jobId)}`),request(`/jobs/${encodeURIComponent(jobId)}/artifacts`)]);
    if(generation!==state.generation) return;
    const job=detail.job || detail,report=rows(artifacts,'artifacts').find(x=>x.media_type==='text/html');
    if(!report) {card.append(node('p','报告暂不可用，请查看任务状态。'));return;}
    card.append(node('p',jobTitle(job)));
    const actions=node('div',undefined,'chat-report-actions'),allowed=report.allowed_actions || [];
    if(allowed.includes('online')) actions.append(onlineReportLink(report.id));
    if(allowed.includes('download')) {const link=node('a','下载报告');link.href=API+`/artifacts/${encodeURIComponent(report.id)}/download`;link.setAttribute('download','');actions.append(link);}
    card.append(actions);
  } catch(error) {if(generation===state.generation) card.append(node('p','报告链接暂不可用，可稍后从任务管理打开。'));}
}
function appendReplayEvidence(answer,ref) {
  answer.replayRef=ref;
  const link=node('a','下载逐帧复判证据');
  link.href=API+'/jobs/'+encodeURIComponent(ref.job_id)+'/frame-issue-replays/'+encodeURIComponent(ref.id);
  link.download=ref.id+'.json';answer.append(link);
}
function appendInquirySources(answer,sources) {
  if(!sources.length) return;
  answer.inquirySources=sources;
  const content=answer.children[0];
  renderChatText(content,content.dataset.rawText ?? content.textContent,false,sources);
}
function appendInquiryToolCalls(answer,calls) {
  if(!calls.length) return;
  answer.toolCalls=calls;
  const previous=answer.toolCallsView,detail=node('details',undefined,'chat-tool-calls');
  detail.open=previous?previous.open:calls.some(call=>call.status==='running');
  const mcp=calls.filter(call=>call.kind==='mcp').length;
  detail.append(node('summary',`工具调用 · MCP ${mcp} 次 · 内置 ${calls.length-mcp} 次`));
  const states={running:'调用中',succeeded:'已返回',failed:'失败',interrupted:'等待中止，结果未知'};
  for(const call of calls) {
    const row=node('div',undefined,'chat-tool-call');
    row.append(node('span',call.kind==='mcp'?`${call.server} / ${call.tool}`:`内置 / ${call.tool}`),
      node('small',call.status==='running'?'调用中':`${states[call.status] || '未知'}${call.failure ? ' · '+call.failure : ''} · ${Number(call.elapsed_seconds || 0).toFixed(1)} 秒`));
    detail.append(row);
  }
  if(previous) previous.replaceWith(detail);else answer.append(detail);
  answer.toolCallsView=detail;
}
function conversationSnapshot(item) {
  const messages=(item.transcript || item.messages || []).filter(x=>x.className==='assistant-question' || x.className==='assistant-answer').map(x=>({role:x.className==='assistant-question'?'user':'assistant',content:((x.statisticsRef || x.reportRef || x.inquirySources || x.toolCalls)?(x.children[0].dataset.rawText ?? x.children[0].textContent):[...x.children].filter(c=>c.className!=='chat-message-tools' && !c.dataset.transient).map(c=>c.dataset.rawText ?? c.textContent).join('\n')).slice(0,32768),...(x.statisticsRef?{statistics:x.statisticsRef}:{}),...(x.reportRef?{report_job_id:x.reportRef}:{}),...(x.inquirySources?{sources:x.inquirySources}:{}),...(x.toolCalls?{tool_calls:x.toolCalls}:{}),...(x.replayRef?{frame_replay:x.replayRef}:{})}));
  if(item.pendingResult) {
    const result=item.pendingResult,content=result.reply || (result.plan?.action==='chat'?result.plan.reply:result.message) || '已生成操作建议。历史记录不恢复确认操作，请重新提出请求。';
    for(const data of result.statistics || []) messages.push({role:'assistant',content:`${data.job_id} · ${data.group_label}统计 · ${data.metric_label}`,statistics:{job_id:data.job_id,...data.query}});
    messages.push({role:'assistant',content:content.slice(0,32768),...(result.sources?{sources:result.sources}:{}),...(result.tool_calls?{tool_calls:result.tool_calls}:{}),...(result.replay_id?{frame_replay:{job_id:result.report_job_id,id:result.replay_id}}:{})});
  }
  const snapshot={title:item.title,provider:item.provider || 'task',messages:messages.slice(-100),history:item.history || [],attachments:(item.attachments || []).filter(x=>x.id).map(x=>({dataset_id:x.id,name:x.file?.name || x.name,side:x.side,kind:x.kind || (/\.xlsx$/i.test(x.file?.name || x.name)?'windows':'trace')})),selected_job_id:item.selectedJob || null,...(item.inquiryContext?{inquiry_context:item.inquiryContext}:{}),draft:(item.input || '').slice(0,4096)};
  if(snapshot.provider==='langchain') {
    if(item.pendingInvestigation) snapshot.pending_investigation=item.pendingInvestigation;
    if(item.reportFrame) snapshot.report_frame=item.reportFrame.frame;
    if(item.relatedFrames?.length) snapshot.related_frames=item.relatedFrames;
    snapshot.history=snapshot.history.slice();
    while(new TextEncoder().encode(JSON.stringify(snapshot)).length>190000) {
      if(snapshot.messages.length>2) snapshot.messages.splice(0,2);
      else if(snapshot.history.length>2) snapshot.history.splice(0,2);
      else break;
    }
  }
  return snapshot;
}
function scheduleConversationSave(item) {
  clearTimeout(item.saveTimer);item.saveTimer=setTimeout(()=>{if(state.assistantConversation===item.id) saveAssistantConversation(false);guarded(()=>persistConversation(item));},600);
}
async function persistConversation(item) {
  if(inReport && !item.revision && !item.input && !item.transcript?.length && !item.attachments?.length)return;
  if(!state.user || item.owner!==state.user.id || item.unloaded || item.conflict || item.deleted) return;
  const generation=state.generation,snapshot=conversationSnapshot(item);
  item.saveQueue=(item.saveQueue || Promise.resolve()).catch(()=>{}).then(async()=>{
    if(generation!==state.generation || !state.user || item.conflict || item.deleted) return;
    try {const result=await request('/conversations/'+encodeURIComponent(item.id),{method:'PUT',body:{revision:item.revision || 0,snapshot}});if(generation===state.generation) {item.revision=result.revision;item.updated=Date.now()/1000;}}
    catch(error) {if(error.code==='conversation_changed') item.conflict=true;throw error;}
  });return item.saveQueue;
}
async function loadSavedConversations() {
  const generation=state.generation;
  const result=await request('/conversations?'+new URLSearchParams({query:$('conversation-search').value || '',archived:String($('conversation-archived').checked || false)}));
  if(generation!==state.generation) return;
  const saved=rows(result,'items');
  state.conversationListing=saved;
  for(const item of saved) if(!assistantConversations.some(x=>x.id===item.id)) assistantConversations.push({...item,owner:state.user.id,unloaded:true});
  renderConversationList();
  if(!inReport && !state.assistantConversation && saved.length && !$('conversation-search').value && !$('conversation-archived').checked) await openSavedConversation(saved.reduce((latest,item)=>item.updated>latest.updated?item:latest).id);
}
async function openSavedConversation(id) {
  const item=assistantConversations.find(x=>x.id===id);if(!item) return;
  if(item.unloaded || item.conflict) {
    const generation=state.generation,data=await request('/conversations/'+encodeURIComponent(id));if(generation!==state.generation) return;
    const value=data.snapshot,transcript=value.messages.map(x=>{
      const message=conversationMessage(x.content,x.role==='user');
      if(x.sources) appendInquirySources(message,x.sources);
      if(x.frame_replay) appendReplayEvidence(message,x.frame_replay);
      if(x.tool_calls) appendInquiryToolCalls(message,x.tool_calls);
      if(x.report_job_id) {message.reportRef=x.report_job_id;appendReportCard(message,x.report_job_id,generation);}
      if(x.statistics) {
        message.statisticsRef=x.statistics;
        message.append(button('加载图表与表格',async()=>{
          const ref=x.statistics,{job_id,...query}=ref,currentGeneration=state.generation;
          const result=await request(`/jobs/${encodeURIComponent(job_id)}/statistics?`+new URLSearchParams(query));
          if(currentGeneration!==state.generation) return;
          message.replaceChildren(...[...message.children].slice(0,2));renderStatistics(message,result);
        }));
      }
      return message;
    });
    Object.assign(item,{...data,title:value.title,transcript,provider:'langchain',inquiryContext:value.inquiry_context,messages:transcript.slice(-30),history:value.history,attachments:value.attachments.map(x=>({id:x.dataset_id,name:x.name,side:x.side,kind:x.kind})),input:value.draft,selectedJob:value.selected_job_id || (value.provider!=='langchain'?[...value.messages].reverse().find(row=>row.report_job_id)?.report_job_id:null) || null,unloaded:false,conflict:false});
    item.pendingInvestigation=value.pending_investigation;
    item.reportFrame=value.report_frame?{frame:value.report_frame,label:'已选帧 · '+value.selected_job_id.slice(-8)}:null;
    item.relatedFrames=value.related_frames;
  if(item.selectedJob) {const link=node('div',undefined,'assistant-answer');link.append(node('p','此会话关联的分析任务'),button('查看任务',()=>openAssistantJob(item.selectedJob)));item.messages.push(link);}
  }
  selectAssistantConversation(id);
}
function renderConversationList() {
  const search=($('conversation-search').value || '').toLowerCase(),archived=!!$('conversation-archived').checked;
  const known=new Set((state.conversationListing || []).map(x=>x.id));
  const items=assistantConversations.filter(x=>!!x.archived===archived && (!search || known.has(x.id) || x.title.toLowerCase().includes(search))).sort((a,b)=>Number(!!b.pinned)-Number(!!a.pinned) || (b.updated || 0)-(a.updated || 0));
  $('assistant-conversations').replaceChildren();
  for(const item of items) {
    const row=node('div',undefined,'conversation-row'),control=button((item.pinned?'★ ':'')+item.title,()=>openSavedConversation(item.id));control.setAttribute('aria-current',String(item.id===state.assistantConversation));
    const menu=node('details'),summary=node('summary','⋯'),actions=node('div',undefined,'conversation-actions');
    menu.setAttribute('name','workbench-conversation-menu');summary.setAttribute('aria-label',item.title+'的会话操作');menu.append(summary,actions);
    menu.addEventListener('toggle',()=>{
      if(!menu.open) return;
      const anchor=summary.getBoundingClientRect();
      const account=$('account').getBoundingClientRect();
      const bottom=account.height && account.top>=anchor.bottom ? account.top : window.innerHeight;
      menu.dataset.placement=bottom-anchor.bottom < actions.offsetHeight+4 ? 'above' : 'below';
    });
    const change=async changes=>{if(item.busy) throw new Error('请等待当前回复完成。');await openSavedConversation(item.id);saveAssistantConversation(false);clearTimeout(item.saveTimer);await persistConversation(item);const result=await request('/conversations/'+encodeURIComponent(item.id),{method:'PATCH',body:{revision:item.revision,...changes}});Object.assign(item,changes,{revision:result.revision});renderConversationList();};
    actions.append(button(item.pinned?'取消置顶':'置顶',()=>change({pinned:!item.pinned})),button('重命名',async()=>{await openSavedConversation(item.id);const title=window.prompt('会话名称',item.title);if(!title?.trim()) return;item.title=title.trim().slice(0,128);await persistConversation(item);renderConversationList();}),button(item.archived?'取消归档':'归档',()=>change({archived:!item.archived})),button('删除对话',async()=>{if(item.busy) throw new Error('请等待当前回复完成。');if(!window.confirm('仅删除对话记录，不删除报告或停止任务。继续？')) return;await openSavedConversation(item.id);clearTimeout(item.saveTimer);await persistConversation(item);await request('/conversations/'+encodeURIComponent(item.id),{method:'DELETE',body:{revision:item.revision}});assistantConversations.splice(assistantConversations.indexOf(item),1);state.assistantConversation=null;$('assistant-messages').replaceChildren();renderConversationList();}));row.append(control,menu);$('assistant-conversations').append(row);
  }
}
function updateAssistantComposer() {
  const conversation=assistantConversations.find(x=>x.id===state.assistantConversation);
  const busy=!!conversation?.busy;
  $('assistant-panel').dataset.provider='auto';
  $('assistant-input').placeholder='询问报告、深入调查，或添加 Trace 开始分析';
  if(inReport){
    const pin=conversation?.reportFrame, scope=$('assistant-scope');
    const current=state.selectedJob===reportJob;
    const platform={guest:'卓易通客体 · ',harmony:'鸿蒙 · ',aosp:'安卓 · ',unassigned:'安卓 · 未对应 · '}[pin?.application_environment || pin?.frame.section] || '';
    scope.textContent=pin?platform+pin.label:current?'当前报告 · '+reportJob.slice(-8):'关联当前报告';
    scope.title=pin?scope.textContent+' · 点击返回报告对话':current?'取消关联，开始普通对话':'返回当前报告对话';
    $('assistant-attach').hidden=Boolean(pin);
    document.querySelector('.assistant-shortcuts').hidden=Boolean(pin);
    if(pin){
      $('assistant-input').placeholder='追问这帧的原因、调用链或时间证据';
      const welcome=$('assistant-messages').querySelector('.chat-welcome');
      if(welcome) welcome.replaceChildren(node('h2','想了解这帧的什么问题？'),node('p','可以追查等待链、定位耗时调用，或核对根因证据。'));
    }
  }
  $('assistant-attach').disabled=busy;
  if($('assistant-help')) $('assistant-help').textContent='原始 Trace 不发送给对话模型 · 任务操作保留原确认流程';
  if(conversation?.reportFrame) $('assistant-help').textContent='可按需回查本帧原始 Trace · 点击帧标签返回报告对话';
  if(busy) $('assistant-form').dataset.busy='true';else delete $('assistant-form').dataset.busy;
  for(const control of $('assistant-form').querySelectorAll('button[type=submit]')) control.disabled=busy;
  $('assistant-status').textContent=busy?'正在处理，可切换页面或新建对话':'报告问答 · 深入调查 · 分析操作';
}
function assistantActivity(conversation) {
  let timer,finished=false,stopped=false,phase='received',phaseStarted=Date.now();
  const answer=assistantMessage(''),steps=node('ul',undefined,'chat-progress-steps'),bar=node('progress'),elapsed=node('small');
  const findings=node('ol',undefined,'chat-findings'),process=node('details',undefined,'chat-process'),latest=node('summary');
  findings.hidden=process.hidden=true;
  findings.setAttribute('aria-label','阶段发现');
  findings.setAttribute('aria-live','polite');
  process.append(latest);
  steps.setAttribute('role','list');
  steps.setAttribute('aria-label','处理过程');
  let row=node('li','已收到请求'),uploading=false;
  steps.append(row);
  const record=(text,transfer=false)=>{
    if(row.textContent===text) return;
    const log=$('assistant-messages');
    const follow=answer.parentNode===log && log.scrollHeight-log.scrollTop-log.clientHeight<48;
    if(transfer && uploading) row.textContent=text;
    else {row=node('li',text);steps.append(row);}
    latest.textContent=text;
    uploading=transfer;
    if(follow) log.scrollTop=log.scrollHeight;
  };
  bar.hidden=true;
  const cancel=button('停止等待',()=>{
    stopped=true;clearTimeout(timer);
    conversation.cancelled=true;conversation.controller?.abort();
    record('已停止等待；已提交的分析任务不受影响。');
    cancel.disabled=true;
  });
  answer.className='assistant-answer chat-activity';answer.append(findings,process,steps,bar,elapsed,cancel);
  const started=Date.now();
  const tick=()=>{
    if(finished || stopped || !conversation.busy) return;
    elapsed.textContent=`已等待 ${Math.floor((Date.now()-started)/1000)} 秒`;
    if(phase==='waiting_model' && Date.now()-phaseStarted>=15000)
      elapsed.textContent+=' · 模型响应较慢，可随时停止';
    timer=setTimeout(tick,1000);
  };tick();
  return {element:answer,finding:({title,message})=>{
    if(finished || stopped) return;
    const log=$('assistant-messages');
    const follow=answer.parentNode===log && log.scrollHeight-log.scrollTop-log.clientHeight<48;
    if(findings.hidden) {
      latest.textContent=row.textContent;
      process.append(steps);
      findings.hidden=process.hidden=false;
    }
    const item=node('li');
    item.append(node('small',`阶段发现 ${findings.children.length+1} · ${title} · ${Math.floor((Date.now()-started)/1000)} 秒`),node('p',message));
    findings.append(item);
    if(follow) log.scrollTop=log.scrollHeight;
  },update:(text,loaded,total,nextPhase)=>{
    if(finished || stopped) return;
    if(nextPhase && nextPhase!==phase) {phase=nextPhase;phaseStarted=Date.now();}
    const transfer=Number.isFinite(total) && total>0;
    record(text,transfer);bar.hidden=!transfer;
    if(transfer) {bar.max=total;bar.value=loaded;}
  },finish:(complete=false)=>{
    if(finished) return;
    if(!findings.hidden) {
      latest.textContent=complete?'查看处理过程':'本轮未完成 · 查看处理过程';
      if(complete) answer.append(node('strong','完整答复','chat-final-label'));
    }
    finished=true;clearTimeout(timer);bar.hidden=true;cancel.disabled=true;cancel.hidden=true;elapsed.hidden=true;
  }};
}

function assistantJobProgress(job) {
  const box=node('div',undefined,'chat-task-progress');renderAssistantJobProgress(box,job);
  state.assistantJobNodes=[...(state.assistantJobNodes || []),{id:job.id,box}].slice(-100);return box;
}
function renderAssistantJobProgress(box,job) {
  const published=['completed','partial'].includes(job.status);
  const heading=node('div',undefined,'chat-task-heading');
  heading.append(node('strong','分析任务'),node('small',String(job.id || '').replace(/^job-/, '').slice(-8),'chat-task-id'));
  const status=node('span',jobStatus(job),'chat-task-status');
  box.dataset.status=job.status || 'unknown';
  box.setAttribute('role','group');box.setAttribute('aria-label','分析任务状态');
  const action=button(published?'查看报告':'查看任务',()=>published
    ? sendAssistant(`查看 ${job.id} 的报告`,{action:'reports',job_id:job.id})
    : openAssistantJob(job.id));
  action.className='chat-task-action';
  box.replaceChildren(heading,status,progressNode(job),action);
  for(const check of job.progress?.application_checks || []) if(check.message) box.append(node('p',check.message));
}
async function openAssistantJob(id) {
  tab('jobs',true);
  if(!state.jobHead) guarded(()=>loadJobs(false,state.generation,true));
  return showJob(id);
}
function updateAssistantJobs() {
  for(const item of state.assistantJobNodes || []) {const job=state.jobs.find(x=>x.id===item.id);if(job) renderAssistantJobProgress(item.box,job);}
}
function newAssistantConversation(provider='langchain',selectedJob=null,reportFrame=null) {
  if(state.assistantMutationBusy) return;
  if(assistantConversations.length>=200) {notice('最多保存 200 个会话，请删除不再需要的对话。');return;}
  saveAssistantConversation();
  const conversation={id:randomId(),owner:state.user?.id,title:'新对话',provider,messages:[],history:[],attachments:[],input:'',selectedJob,reportFrame};
  assistantConversations.unshift(conversation);selectAssistantConversation(conversation.id);
}
function saveAssistantConversation(persist=true) {
  const previous=assistantConversations.find(x=>x.id===state.assistantConversation);
  if(!previous || previous.unloaded) return;
  const input=$('assistant-input').value;
  // Browsing a sent question must not replace the saved draft.
  if(previous.recall && previous.recall.questions[previous.recall.index]!==input) delete previous.recall;
  Object.assign(previous,{messages:[...$('assistant-messages').children],history:state.assistantHistory || [],attachments:state.assistantAttachments || [],input:previous.recall?.draft ?? input,selectedJob:state.selectedJob});
  if(persist) scheduleConversationSave(previous);
}
function selectAssistantConversation(id) {
  if(state.assistantMutationBusy) return;
  saveAssistantConversation();const conversation=assistantConversations.find(x=>x.id===id);if(!conversation) return;
  if(inReport) $('workspace-sidebar').hidePopover();
  state.assistantConversation=id;state.assistantHistory=conversation.history;state.assistantAttachments=conversation.attachments;
  state.assistantProvider='langchain';
  state.selectedJob=conversation.selectedJob;
  delete conversation.recall;
  $('assistant-input').value=conversation.input;$('assistant-messages').replaceChildren(...conversation.messages);
  renderAssistantJobChoices(conversation);
  if(!conversation.messages.length) {const welcome=node('div',undefined,'chat-welcome');welcome.append(node('h2','今天需要分析什么？'),node('p','询问已有报告、指定根因或帧深入调查，也可以添加 Trace 开始分析。'));$('assistant-messages').append(welcome);}
  $('assistant-title').textContent=conversation.title;
  updateConversationPresentation();
  renderConversationList();
  renderAssistantAttachments();openAssistant(true);updateAssistantComposer();
  requestAnimationFrame(()=>{
    if(state.assistantConversation!==id) return;
    const log=$('assistant-messages');log.scrollTop=log.scrollHeight;updateAssistantScrollButton();
  });
  if(conversation.pendingResult) {const result=conversation.pendingResult;delete conversation.pendingResult;renderAgentStatistics(result);if(['langchain','codrax'].includes(result.provider) && typeof result.reply==='string' && !result.plan) {const answer=assistantMessage(result.reply);appendInquirySources(answer,result.sources || []);appendInquiryToolCalls(answer,result.tool_calls || []);if(result.replay_id) appendReplayEvidence(answer,{id:result.replay_id,job_id:result.report_job_id});saveAssistantConversation();return;}guarded(async()=>{state.assistantExecuting=true;try {if(result.message && result.execution!=='auto' && result.plan?.action!=='submit_analysis') assistantMessage(result.message);if(result.plan) await applyAssistantPlan({...result.plan,execution:result.execution},state.generation);}finally {state.assistantExecuting=false;saveAssistantConversation();}});}
}
function renderAssistantJobChoices(conversation) {
  const container=$('assistant-job-choices');
  container.replaceChildren();
  container.hidden=!conversation.jobChoices?.length;
  for(const job of conversation.jobChoices || []) {
    const label=`${job.selected?'当前选中 · ':''}${jobStatus(job)} · ${job.id}`;
    container.append(button(label,()=>{
      if(state.assistantConversation!==conversation.id || conversation.busy) return;
      delete conversation.jobChoices;
      renderAssistantJobChoices(conversation);
      const input=$('assistant-input');
      input.value=`重新分析 ${job.id}`;
      input.focus();
      saveAssistantConversation();
    }));
  }
}
function setAssistantAttachments(attachments) {
  const conversation=assistantConversations.find(item=>item.id===state.assistantConversation);
  if(!conversation || conversation.busy) return;
  const priorIds=new Set((conversation.attachments || []).map(item=>item.id).filter(Boolean));
  if(conversation.analysisDraft?.parameters.dataset_ids?.some(id=>priorIds.has(id))) delete conversation.analysisDraft;
  delete conversation.inquiryContext;
  delete conversation.pendingInvestigation;
  delete conversation.jobChoices;
  state.selectedJob=conversation.selectedJob=null;
  state.assistantHistory=conversation.history=[];
  state.assistantAttachments=conversation.attachments=attachments;
  renderAssistantJobChoices(conversation);
  renderAssistantAttachments();
  saveAssistantConversation();
}
function renderAssistantAttachments() {
  const list=$('assistant-attachments');list.replaceChildren();
  for(const item of state.assistantAttachments || []) {
    const name=item.file?.name || item.name;
    const row=node('div',undefined,'chat-attachment');row.append(node('span',`${name} · ${item.id ? '已上传（不重复上传）' : (item.file.size/1048576).toFixed(1)+' MiB'}`));
    row.append(button('移除',()=>{if($('assistant-form').dataset.busy) return;setAssistantAttachments(state.assistantAttachments.filter(x=>x!==item));}));list.append(row);
  }
}
const attachmentHashes=new WeakMap();
function hashAttachment(file,update,cancelled) {
  if(attachmentHashes.has(file)) return Promise.resolve(attachmentHashes.get(file));
  return new Promise((resolve,reject)=>{
    const url=new URL('/web/upload-hash.js',location.origin);
    const script=document.querySelector('script[src*="/web/app.js"]');
    if(script) url.search=new URL(script.src,location.href).search;
    const worker=new Worker(url);let timer;
    const finish=(error,hash)=>{clearInterval(timer);worker.terminate();if(error) reject(error);else {attachmentHashes.set(file,hash);resolve(hash);}};
    timer=setInterval(()=>{if(cancelled()) finish(new Error('已停止等待。'));},250);
    worker.onerror=()=>finish(new Error('附件校验失败，请重试。'));
    worker.onmessage=event=>{
      if(cancelled()) {finish(new Error('已停止等待。'));return;}
      if(event.data.error) finish(new Error(event.data.error));
      else if(event.data.sha256) finish(null,event.data.sha256);
      else update(`正在检查 ${file.name} 是否已上传 · ${Math.floor(event.data.loaded/Math.max(1,event.data.total)*100)}%`,event.data.loaded,event.data.total);
    };
    worker.postMessage({file});
  });
}
async function admitAttachment(file,projectId,side,kind,generation,update=()=>{},cancelled=()=>false) {
  const stale=()=>cancelled() || generation!==state.generation || projectId!==state.project?.id;
  const sha256=await hashAttachment(file,update,stale);
  if(stale()) throw new Error('项目或登录状态已改变，停止上传。');
  const base=`/projects/${encodeURIComponent(projectId)}/uploads`;
  const reused=await request(base+'/reuse',{method:'POST',body:{name:file.name,sha256,size:file.size,kind,...(side?{side}:{})}});
  if(stale()) throw new Error('项目或登录状态已改变，停止上传。');
  if(reused.reused) {update(`已复用 ${file.name}，无需重复上传。`);return reused;}
  if(file.size>8*1048576) return chunkedAttachment(file,base,side,kind,sha256,update,stale);
  update(`正在上传 ${file.name}…`,0,file.size);
  const query=new URLSearchParams({name:file.name,kind});if(side) query.set('side',side);
  return request(base+'?'+query,{method:'POST',body:file,headers:{'Content-Type':'application/octet-stream'},onUploadProgress:(loaded,total)=>update(`上传 ${file.name} · ${Math.floor(loaded/Math.max(1,total)*100)}% · ${(loaded/1048576).toFixed(1)}/${(total/1048576).toFixed(1)} MiB`,loaded,total)});
}
async function chunkedAttachment(file,base,side,kind,sha256,update,stale) {
  const session=await request(base+'/sessions',{method:'POST',body:{name:file.name,size:file.size,sha256,kind,...(side?{side}:{})}});
  const chunkSize=session.chunk_size,parallel=session.parallel_requests;
  if(!Number.isInteger(chunkSize) || chunkSize<1 || chunkSize>4*1048576 || !Number.isInteger(parallel) || parallel<1 || parallel>4
      || !/^upload-[0-9a-f]{32}$/.test(session.session_id) || !Array.isArray(session.received)) throw new Error('分块上传会话响应无效。');
  const count=Math.ceil(file.size/chunkSize),received=new Set(session.received),inflight=new Map();
  if([...received].some(index=>!Number.isInteger(index) || index<0 || index>=count)) throw new Error('分块上传回执无效。');
  const length=index=>Math.min(chunkSize,file.size-index*chunkSize);
  let confirmed=[...received].reduce((sum,index)=>sum+length(index),0),next=0,failure=null;
  const sessionPath=base+'/sessions/'+encodeURIComponent(session.session_id);
  const progress=()=>{
    const loaded=Math.min(file.size,confirmed+[...inflight.values()].reduce((sum,value)=>sum+value,0));
    update(`分块上传 ${file.name} · ${Math.floor(loaded/Math.max(1,file.size)*100)}% · 已确认 ${received.size}/${count} 块`,loaded,file.size);
  };
  progress();
  async function worker() {
    while(!failure) {
      if(stale()) throw new Error('已停止等待；已确认的分块保留，重新选择同一文件可继续。');
      const index=next++;if(index>=count) return;if(received.has(index)) continue;
      const chunk=file.slice(index*chunkSize,(index+1)*chunkSize);
      const digest=await hashAttachment(chunk,()=>{},stale);
      for(let attempt=0;;attempt++) {
        if(stale()) throw new Error('已停止等待；已确认的分块保留。');
        inflight.set(index,0);
        try {
          await request(sessionPath+'/chunks/'+index,{method:'POST',body:chunk,
            headers:{'Content-Type':'application/octet-stream','X-Chunk-SHA256':digest},
            onUploadProgress:loaded=>{inflight.set(index,Math.min(chunk.size,loaded));progress();}});
          inflight.delete(index);received.add(index);confirmed+=length(index);progress();break;
        } catch(error) {
          inflight.delete(index);progress();
          if(attempt>=2 || !['upload_interrupted','service_unavailable','upload_busy'].includes(error.code)) throw error;
          await new Promise(resolve=>setTimeout(resolve,500*(attempt+1)));
        }
      }
    }
  }
  await Promise.all(Array.from({length:Math.min(parallel,count)},()=>worker().catch(error=>{failure ||= error;})));
  if(failure) throw failure;
  if(stale()) throw new Error('已停止等待；已确认的分块保留。');
  update(`分块已接收，正在校验 ${file.name}…`,file.size,file.size);
  return request(sessionPath+'/complete',{method:'POST',body:{},timeout_ms:125000});
}
async function loadIncompleteUploads() {
  if(!state.project) return;
  const project=state.project.id,generation=state.generation;
  const value=await request(`/projects/${encodeURIComponent(project)}/uploads/sessions`);
  if(generation!==state.generation || project!==state.project?.id) return;
  const box=$('upload-sessions');box.replaceChildren();
  for(const item of value.items || []) {
    const row=node('div',undefined,'row');
    row.append(node('span',`${item.name} · 已确认 ${item.received.length} 块 · 重新选择原文件可继续`),
      button('取消并清理',async()=>{await request(`/projects/${encodeURIComponent(project)}/uploads/sessions/${encodeURIComponent(item.session_id)}`,{method:'DELETE'});await loadIncompleteUploads();}));
    box.append(row);
  }
  if(!value.items?.length) box.append(node('p','没有未完成的分块上传。'));
}
$('upload-sessions-refresh').addEventListener('click',()=>guarded(loadIncompleteUploads));
async function uploadAssistantAttachments(generation,attachments=state.assistantAttachments || [],update=()=>{},cancelled=()=>false) {
  for(const item of attachments) {
    if(item.id) continue;
    if(cancelled()) throw new Error('已停止等待。');
    if(generation!==state.generation || !state.project) throw new Error('登录状态已改变，停止上传。');
    if(item.file.size>state.inputLimits.max_upload_bytes) throw new Error(`${item.file.name} 超出上传上限。`);
    const data=await admitAttachment(item.file,state.project.id,item.side || 'target',/\.xlsx$/i.test(item.file.name)?'windows':'trace',generation,update,cancelled);
    if(generation!==state.generation) return;
    item.id=data.id;if(!state.recentDatasetIds) state.recentDatasetIds=new Set();state.recentDatasetIds.add(data.id);renderAssistantAttachments();
    update(`附件已接入：${item.file.name}。正在等待后台准备…`);
  }
  if(attachments.length) {
    const deadline=Date.now()+120000;
    while(true) {
      if(cancelled() || generation!==state.generation) throw new Error('已停止等待；后台准备任务继续执行。');
      await loadDatasets();await loadAssistantDatasets(attachments.map(x=>x.id));
      const data=attachments.map(item=>state.datasets.find(x=>x.id===item.id));
      if(data.every(item=>item && datasetCanAnalyze(item))) break;
      const failed=data.find(item=>item && ['failed','cancelled','cleaned'].includes(item.status));
      if(failed) throw new Error('附件准备未完成：'+(errors[failed.error_code] || failed.error_code || labels[failed.status] || failed.status));
      if(Date.now()>=deadline) throw new Error('附件仍在后台准备，可稍后重发请求；不会重复上传。');
      update(`后台准备附件 · ${data.filter(item=>item && datasetCanAnalyze(item)).length}/${attachments.length} 已就绪，可切换页面或新建对话。`);
      await new Promise(resolve=>setTimeout(resolve,2000));
    }
  }
}
$('assistant-new').addEventListener('click',()=>newAssistantConversation());
$('assistant-attach').addEventListener('click',()=>{if(!$('assistant-form').dataset.busy) $('assistant-files').click();});
$('assistant-files').addEventListener('change',()=>{
  if($('assistant-form').dataset.busy) return;
  if(!state.assistantConversation) newAssistantConversation();
  const files=[...$('assistant-files').files];const attachments=[...(state.assistantAttachments || [])];
  const before=attachments.length;
  if(attachments.length+files.length>10) {assistantMessage('每次对话最多添加 10 个附件。');return;}
  for(const file of files) {if(!/\.(sys|ftrace|systrace|trace|perfetto-trace|zip|xlsx)$/i.test(file.name)) {assistantMessage(`${file.name} 不是支持的 Trace、ZIP 或 Excel 时间窗附件。`);continue;}attachments.push({file,side:attachments.length===1?'baseline':'target'});}
  $('assistant-files').value='';
  if(attachments.length!==before) setAssistantAttachments(attachments);
});
$('assistant-input').addEventListener('keydown',event=>{
  if(event.isComposing || event.shiftKey) return;
  if(event.key==='Enter') {
    event.preventDefault();
    if(!$('assistant-form').dataset.busy) $('assistant-form').requestSubmit();
    return;
  }
  const up=event.key==='ArrowUp';
  if((!up && event.key!=='ArrowDown') || event.ctrlKey || event.altKey || event.metaKey) return;
  const input=$('assistant-input');
  if(input.selectionStart!==input.selectionEnd) return;
  const remaining=up?input.value.slice(0,input.selectionStart):input.value.slice(input.selectionEnd);
  if(remaining.includes('\n')) return;
  const conversation=assistantConversations.find(item=>item.id===state.assistantConversation);
  if(!conversation) return;
  if(!conversation.recall) {
    if(!up) return;
    const questions=(conversation.transcript || []).filter(item=>item.className==='assistant-question')
      .map(item=>item.sentText ?? item.children[0].textContent);
    if(!questions.length) return;
    conversation.recall={questions,index:questions.length,draft:input.value};
  }
  event.preventDefault();
  const recall=conversation.recall;
  recall.index=Math.max(0,recall.index+(up?-1:1));
  input.value=recall.questions[recall.index] ?? recall.draft;
  if(recall.index===recall.questions.length) delete conversation.recall;
});
$('assistant-input').addEventListener('input',()=>saveAssistantConversation());
$('conversation-search').addEventListener('input',()=>{clearTimeout(state.conversationSearchTimer);state.conversationSearchTimer=setTimeout(()=>guarded(loadSavedConversations),300);});
$('conversation-archived').addEventListener('change',()=>guarded(loadSavedConversations));
async function loadResources() {
  if (!state.user) return;
  const [health,resources] = await Promise.all([request('/admin/health'),request('/admin/resources')]);
  $('service-admin').hidden = false; $('service-health').textContent = `服务状态：${health.status || '未知'}（共享工作台）`;
  $('service-jobs').replaceChildren();
  const jobs = resources.active_jobs || [];
  if (!jobs.length) $('service-jobs').append(node('p','当前没有需要运维停止的活动任务。'));
  for (const job of jobs) {
    const row = node('article'); row.append(node('p',`${job.id} · ${job.kind} · ${job.cancel_requested ? '正在停止' : labels[job.status] || job.status}`));
    if (!job.cancel_requested) row.append(button('请求停止',async () => {
      const reason = $('stop-reason').value.trim();
      if (!reason || reason.length > 256) {$('service-stop-status').textContent = '请填写 1 至 256 个字符的停止原因。'; return;}
      $('service-stop-status').textContent = '正在提交停止请求…';
      let feedback;
      try {
        await request(`/admin/jobs/${encodeURIComponent(job.id)}/stop`,{method:'POST',body:{reason}});
        feedback = '停止请求已保存，尚未代表进程已经退出。';
      } catch(error) {
        feedback = error.code === 'task_not_active' || error.code === 'state_conflict'
          ? '任务状态已变化，停止请求未成功。'
          : `停止请求未成功：${error.message}`;
      }
      $('service-stop-status').textContent = feedback;
      try {await loadResources(); $('service-stop-status').textContent = feedback + ' 活动任务列表已刷新。';}
      catch(error) {
        $('service-stop-status').textContent = feedback + ' 列表刷新未成功，请重新刷新服务状态。';
        $('service-jobs').querySelectorAll('button').forEach(item => item.disabled = true);
      }
    }));
    $('service-jobs').append(row);
  }
}
$('login-form').addEventListener('submit',event => {
  event.preventDefault();
  const useDefault = event.submitter === $('default-login');
  return guarded(() => busy(event.target,async () => {
    const body = useDefault ? {username:'guest',password:'guest123'}
      : {username:$('login-username').value,password:$('login-password').value};
    let session;
    try {
      session = await request('/login',{method:'POST',body});
    } catch (error) {
      if (useDefault && error.code === 'invalid_credentials') return notice('默认账号不可用，请使用个人账号登录或注册账号。');
      throw error;
    }
    $('login-password').value = '';
    await enter(session);
  }));
});
$('register-open').addEventListener('click',() => {notice();registrationForm(true);});
$('login-open').addEventListener('click',() => {notice();registrationForm(false);});
$('register-form').addEventListener('submit',event => {event.preventDefault();guarded(() => busy(event.target,async () => {
  if($('register-password').value !== $('register-confirm').value) throw new Error('两次密码不一致。');
  const username=$('register-username').value;
  await request('/register',{method:'POST',body:{username,password:$('register-password').value}});
  $('login-username').value=username;registrationForm(false);notice('注册成功，请登录。');$('login-password').focus();
}));});
$('logout').addEventListener('click',() => guarded(async () => {await request('/logout',{method:'POST',body:{}}); signedOut();}));
$('account-id').addEventListener('click',() => notice(`你的公开账号 ID：${state.user.id}\n身份：${state.user.admin?'管理员':'普通用户'}`));
$('password-open').addEventListener('click',showPassword);
$('password-back').addEventListener('click',() => guarded(() => enter({user:state.user,csrf:state.csrf})));
$('password-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {await request('/password',{method:'POST',body:{current_password:$('password-current').value,new_password:$('password-new').value}}); $('password-current').value = ''; $('password-new').value = ''; signedOut(); notice('密码已修改，请重新登录。');}));});
function closeJobDetail() {
  state.detailJob = null;state.detailRevision += 1;
  $('job-detail').hidden = true;$('job-detail-backdrop').hidden = true;
}
$('job-detail-close').addEventListener('click',closeJobDetail);
$('job-detail-backdrop').addEventListener('click',closeJobDetail);
let searchTimer;
function filterJobs() {state.jobQueryRevision = (state.jobQueryRevision || 0)+1;state.jobCursor = null;guarded(() => loadJobs());}
$('job-search').addEventListener('input',() => {clearTimeout(searchTimer);searchTimer = setTimeout(filterJobs,300);});
$('job-status-filter').addEventListener('change',filterJobs);
$('new-analysis').addEventListener('click',newManualAnalysis);
$('import-data').addEventListener('click',() => openWorkbenchTab('datasets'));
let issueCursor=null, issueRequest=0;
async function openIssues(){
  const generation=state.generation;
  const projects=await request('/projects');
  if(state.generation!==generation || state.activeTab!=='issues')return;
  const select=$('issue-project');
  const project=select.value||new URLSearchParams(location.search).get('issue_project')||state.project.id;
  options(select,projects.items,p=>p.name,project);
  select.hidden=projects.items.length<2;
  await loadIssues();
}
function issueCard(issue,states){
  const card=node('article',null,'panel issue-card');
  const frame=issue.frame;
  const header=node('div',null,'row');
  const badge=node('span',issue.status,'issue-badge');
  badge.dataset.status=issue.status;
  header.append(badge,node('strong',issue.category),node('span','提交人 '+(issue.submitter||'未填写')),
    node('span','登录账号 '+issue.author+' · '+new Date(issue.created*1000).toLocaleString(),'issue-meta'));
  if(issue.current_revision===issue.revision){
    const link=node('a',frame?'定位原帧 ↗':'查看报告 ↗');
    link.href='/reports/'+encodeURIComponent(issue.artifact_id);
    if(frame)link.hash=new URLSearchParams({revision:issue.revision,section:frame.section,
      issue_key:frame.key,issue_index:frame.index,issue_side:frame.side});
    link.target='_blank';link.rel='noopener';
    header.append(link);
  }else header.append(node('span',issue.current_revision?'报告已更新，原版本不可定位':'报告已不可用','issue-meta'));
  card.append(header,node('p',issue.description,'issue-text'));
  if(frame){
    const scope=[frame.side==='baseline'?'基线帧':'目标帧',frame.label||frame.key,
      frame.vsync!=null?'Vsync ID '+frame.vsync:'',frame.app,frame.case,frame.execution,frame.operation].filter(Boolean);
    card.append(node('p',scope.join(' · '),'issue-scope'));
    const detail=[frame.platform,frame.trace_name||frame.source,frame.cause,frame.baseline_vsync!=null?'关联基线 Vsync ID '+frame.baseline_vsync:''].filter(Boolean);
    if(detail.length)card.append(node('p',detail.join(' · '),'issue-meta'));
  }
  card.append(node('p',issue.job_id+' · 报告版本 '+issue.revision.slice(0,10),'issue-meta'));
  if(issue.handled_by)card.append(node('p',issue.handled_by+' · '+new Date(issue.updated*1000).toLocaleString()+' · '+(issue.resolution||issue.status),'issue-text'));
  if(capability('analyze')){
    const edit=node('details'),status=node('select'),note=node('textarea');
    status.setAttribute('aria-label','处理状态');
    for(const state of states)status.append(new Option(state,state));
    status.value=issue.status;
    note.placeholder='填写处理说明';note.value=issue.resolution;note.maxLength=4000;
    note.setAttribute('aria-label','处理说明');
    const save=button('保存处理结果',async()=>{
      await request('/issues/'+encodeURIComponent(issue.id),{method:'POST',body:{status:status.value,resolution:note.value,updated:issue.updated}});
      await loadIssues();
      notice('处理结果已保存');
    });
    edit.append(node('summary','处理问题'),status,note,save);
    card.append(edit);
  }
  return card;
}
async function loadIssues(more=false){
  const token=++issueRequest,generation=state.generation;
  const list=$('issue-list'),next=$('issues-more');
  const params=new URLSearchParams({limit:'20',status:$('issue-status').value,category:$('issue-category').value,q:$('issue-search').value});
  if(more)params.set('cursor',issueCursor);
  next.hidden=true;
  if(!more)list.textContent='正在读取问题…';
  const data=await request('/projects/'+encodeURIComponent($('issue-project').value)+'/issues?'+params);
  if(token!==issueRequest||generation!==state.generation)return;
  for(const [id,values] of [['issue-status',data.states],['issue-category',data.categories]]){
    const select=$(id);
    if(select.options.length===1)for(const value of values)select.append(new Option(value,value));
  }
  if(!more)list.replaceChildren();
  if(!more&&!data.items.length)list.append(node('p','暂无符合条件的问题。可在在线报告的帧卡上点击「反馈此帧问题」。','issue-meta'));
  for(const issue of data.items)list.append(issueCard(issue,data.states));
  issueCursor=data.next_cursor;
  next.hidden=!issueCursor;
}
$('issue-filter').addEventListener('submit',event=>{event.preventDefault();guarded(()=>loadIssues());});
for(const id of ['issue-project','issue-status','issue-category'])$(id).addEventListener('change',()=>guarded(()=>loadIssues()));
$('issues-more').addEventListener('click',()=>guarded(()=>loadIssues(true)));

async function refreshCurrentPage() {
  const control = $('refresh');
  if(control.disabled) return;
  control.disabled = true;
  try {
    switch(state.activeTab) {
      case 'jobs': await loadJobs(); break;
      case 'issues': await openIssues(); break;
      case 'datasets': await loadDatasets(); await loadVersionDatasets(); break;
      case 'cluster': await refreshCluster(); break;
      case 'analysis': await loadDatasets(); break;
      case 'customize': await openCustomizeSection(customizeSection); break;
    }
  } finally {control.disabled = false;}
}
$('refresh').addEventListener('click',() => guarded(refreshCurrentPage));
function openWorkbenchTab(name) {
  tab(name,true);
  if(name==='issues')guarded(openIssues);
  const generation=state.generation;
  if(name==='jobs') guarded(()=>loadJobs(false,generation,true));
  if(name==='datasets') guarded(()=>readBatch([loadDatasets(false,generation,true),loadVersionDatasets(generation,true)]));
  if(name==='analysis') guarded(()=>loadDatasets(false,generation,true));
  if(name==='customize') guarded(()=>openCustomizeSection(customizeSection));
}
document.querySelectorAll('[data-tab]').forEach(x => x.addEventListener('click',() => openWorkbenchTab(x.dataset.tab)));
document.querySelectorAll('[data-close]').forEach(x => x.addEventListener('click',() => $(x.dataset.close).close()));
$('jobs-more').addEventListener('click',() => guarded(() => loadJobs(true)));
Object.assign(errors,{
  invalid_radar_threshold:'雷达丢帧阈值须为非负整数，且仅适用于整个 Trace 的雷达丢帧分析。',
  excel_selected_as_trace:'Excel 文件不能按 Trace / ZIP 上传，请将类型改为“Excel 时间窗”。',
  non_excel_selected_as_windows:'当前类型为“Excel 时间窗”，仅支持 .xlsx；Trace 或 ZIP 请将类型改为“Trace / ZIP”。'
});
$('upload-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {
  const files = [...$('upload-files').files]; const projectId = state.project.id; const generation = state.generation;
  for(const file of files) if(file.size > state.inputLimits.max_upload_bytes) throw new Error(`${file.name} 超出单文件上限 ${(state.inputLimits.max_upload_bytes/1048576).toFixed(0)} MiB，尚未上传。`);
  const kind = $('upload-kind').value;
  if(!['trace','windows'].includes(kind)) throw new Error('请选择 Trace / ZIP 或 Excel 时间窗。');
  if(kind==='trace' && files.some(file=>/\.xlsx?$/i.test(file.name))) throw new Error('Excel 文件不能按 Trace / ZIP 上传，请将类型改为“Excel 时间窗”。');
  if(kind==='windows' && files.some(file=>!/\.xlsx$/i.test(file.name))) throw new Error('当前类型为“Excel 时间窗”，仅支持 .xlsx；Trace 或 ZIP 请将类型改为“Trace / ZIP”。');
  $('upload-progress').hidden = false; $('upload-progress').max = files.length; $('upload-progress').value = 0;
  try {for (const [index,file] of files.entries()) {if(generation !== state.generation) throw new Error('项目已切换，后续文件尚未上传。');
    $('upload-status').textContent = `正在上传 ${index+1}/${files.length}：${file.name}（进度按完成文件计）`;
    const admitted=await admitAttachment(file,projectId,null,kind,generation,text=>{$('upload-status').textContent=text;});
    if(!state.recentDatasetIds) state.recentDatasetIds=new Set();state.recentDatasetIds.add(admitted.id);
    $('upload-progress').value = index+1; await loadDatasets();}
    $('upload-status').textContent = `${files.length} 个文件上传完成，准备状态请在任务管理中查看；创建分析任务时选择已上传数据。`; $('upload-files').value = '';
  } finally {$('upload-progress').hidden = true;}
}));});
  $('source-select').addEventListener('change',() => {
    const source = $('source-select').value;
    $('upload-form').hidden = source !== 'upload';
    $('link-form').hidden = source !== 'link';
    $('directory-form').hidden = source !== 'directory';
    $('version-source').hidden = source !== 'version';
  });
Object.assign(errors,{invalid_download_url:'请填写有效的 HTTP / HTTPS 下载直链，不支持账号密码或片段。',duplicate_download_url:'下载链接重复，请去掉重复行。',unsupported_trace_link:'链接文件名不是支持的 Trace 或 ZIP；下载地址不含文件名时请指定文件名。'});
let linkSubmission=null;
async function submitLinks() {
  return busy($('link-form'),async()=>{
    const urls=$('link-urls').value.split(/\r?\n/).map(value=>value.trim()).filter(Boolean),name=$('link-name').value.trim();
    if(!urls.length)throw new Error('请填写 Trace 下载链接。');
    if(name && urls.length!==1)throw new Error('指定文件名时请只填写一个链接。');
    const links=urls.map(url=>({url,...(name?{name}:{})}));
    const draft=JSON.stringify({project:state.project.id,links});
    if(linkSubmission?.draft!==draft)linkSubmission={draft,key:randomId()};
    const result=await request(`/projects/${encodeURIComponent(state.project.id)}/download-links`,{method:'POST',body:{links,request_key:linkSubmission.key}});
    state.recentDatasetIds ||= new Set();state.recentDatasetIds.add(result.id);
    $('link-status').textContent='已创建下载准备任务。请在任务管理查看进度，准备完成后在新建分析中选择这份数据。';
    linkSubmission=null;await loadDatasets();await loadJobs();return result;
  });
}
$('link-form').addEventListener('submit',event=>{event.preventDefault();guarded(submitLinks);});
let directoryBrowseRevision=0;
Object.assign(errors,{no_matching_traces:'未找到清单中的有效 Trace，请查看筛选明细。',no_common_test_cases:'目标与基线没有共同用例，请重新选择数据。'});
let directoryTraceSelection=null,directorySelectionRevision=0;
function clearDirectorySelection(){
  directorySelectionRevision++;directoryTraceSelection=null;
  $('directory-selection-file').value='';$('directory-selection-status').textContent='';
  $('directory-selection-summary').textContent='未提供 Excel，按现有逻辑准备全部数据。';
}
$('directory-selection-open').addEventListener('click',()=>$('directory-selection-dialog').showModal());
$('directory-selection-close').addEventListener('click',()=>$('directory-selection-dialog').close());
$('directory-selection-clear').addEventListener('click',clearDirectorySelection);
$('directory-selection-parse').addEventListener('click',()=>guarded(()=>busy($('directory-selection-parse'),async()=>{
  const file=$('directory-selection-file').files?.[0];
  if(!file || !/\.xlsx$/i.test(file.name))throw new Error('请选择 .xlsx 清单。');
  if(file.size>4*1024*1024)throw new Error('Excel 清单不能超过 4 MiB。');
  const draft=directoryDraft(),generation=state.generation,revision=++directorySelectionRevision;
  $('directory-selection-status').textContent='正在校验清单…';
  let result;
  try {result=await request(`/projects/${encodeURIComponent(draft.projectId)}/trace-selection/parse?`+new URLSearchParams({name:file.name}),{method:'POST',body:file});}
  catch(error){if(generation===state.generation && revision===directorySelectionRevision)$('directory-selection-status').textContent=error.message;throw error;}
  if(generation!==state.generation || revision!==directorySelectionRevision)return;
  directoryTraceSelection={selection:result.selection,projectId:draft.projectId,generation};
  $('directory-selection-summary').textContent=`${file.name}：有效 ${result.row_count} 行，去重后 ${result.unique_count} 项，重复 ${result.duplicate_count} 行。`;
  $('directory-selection-status').textContent='校验完成；提交后台准备后扫描目录并匹配。';
  $('directory-selection-dialog').close();
})));
async function browseDirectory(relative='.',cursor='') {
  const root=$('root-select').value,generation=state.generation,revision=++directoryBrowseRevision;
  if(!root) throw new Error('请先选择共享目录。');
  const result=await request(`/roots/${encodeURIComponent(root)}/browse?`+new URLSearchParams({relative_path:relative,cursor}));
  if(generation!==state.generation || revision!==directoryBrowseRevision || root!==$('root-select').value) return;
  const list=$('directory-browser');list.replaceChildren();
  $('relative-path').value=result.relative_path;
  if(relative!=='.') {const parts=relative.replace(/\\/g,'/').split('/').filter(x=>x!=='.');parts.pop();list.append(button('上一级',()=>browseDirectory(parts.join('/') || '.')));}
  for(const item of result.items || []) {
    const row=node('div');
    if(item.kind==='directory') row.append(button('打开 '+item.name,()=>browseDirectory(item.relative_path)));
    else row.append(node('span',item.name));
    row.append(button('选择',async()=>{$('relative-path').value=item.relative_path;}));list.append(row);
  }
  if(!result.items?.length) list.append(node('p','此目录没有可显示的子目录或 Trace 文件。'));
  if(result.next_cursor) list.append(button('下一页',()=>browseDirectory(relative,result.next_cursor)));
}
$('directory-browse').addEventListener('click',()=>guarded(()=>browseDirectory($('relative-path').value.trim() || '.')));
$('root-select').addEventListener('change',()=>{directoryBrowseRevision++;$('relative-path').value='.';$('directory-browser').replaceChildren();});
function directoryDraft() {
  const root=(state.roots || []).find(x=>x.id === $('root-select').value);
  if(!root || !$('relative-path').value.trim()) throw new Error('请选择已登记来源根并填写根内相对路径。');
  const relative=$('relative-path').value.trim();
  if(/^[\\/]/.test(relative) || /^[A-Za-z]:/.test(relative) || relative.replace(/\\/g,'/').split('/').includes('..')) throw new Error('请填写来源根内的相对路径，开头不要加 / 或 \\，也不要填写盘符或 ..。例如 global/trace/用例目录。');
  if(root.available === false) throw new Error('共享目录不可访问，请检查服务器挂载和服务账号的读取权限。');
  const projectId=root.project_id || state.project.id;
  if(directoryTraceSelection && (directoryTraceSelection.projectId!==projectId || directoryTraceSelection.generation!==state.generation))clearDirectorySelection();
  return {projectId,sources:[{root_id:root.id,relative_path:$('relative-path').value,kind:'trace'}],...(directoryTraceSelection?{trace_selection:directoryTraceSelection.selection}:{})};
}
async function submitDirectory() {
  if($('directory-selection-parse').dataset.busy)throw new Error('清单正在校验，请等待完成或移除清单后提交。');
  return busy($('directory-form'),async () => {const draft=directoryDraft();const admitted=await request(`/projects/${encodeURIComponent(draft.projectId)}/datasets`,{method:'POST',body:{sources:draft.sources,...(draft.trace_selection?{trace_selection:draft.trace_selection}:{})}});if(!state.recentDatasetIds) state.recentDatasetIds=new Set();state.recentDatasetIds.add(admitted.id);await loadDatasets();await loadJobs();return admitted;});
}
$('directory-form').addEventListener('submit',event => {event.preventDefault();guarded(submitDirectory);});
function analysisInstructions() {
  const text=$('analysis-intent').value.trim();
  const header=/^应用[：:]([^\n]*)(?:\n|$)/.exec(text);
  return {application:header?.[1].trim(),focus:text.slice(header?.[0].length || 0).trim()};
}
function traceTimeBasisLabel(range) {
  return range.time_basis==='trace-relative' ? '相对 Trace 开始' : range.time_basis==='trace-auto' ? '自动判定时域' : 'Trace 内核时间';
}
function analysisDraft() {
  const hasExcel=updateAnalysisRanges();
  if (!capability('analyze')) throw new Error('请重新登录后提交分析。');
  const dataset_ids = [...$('dataset-selection').querySelectorAll('input:checked')].map(x => x.value);
  if(!dataset_ids.length) throw new Error('请选择至少一个准备完成的数据集。');
  const range=state.analysisTimeRange;
  if(range && JSON.stringify(range.dataset_ids)!==JSON.stringify(dataset_ids)) throw new Error('时间窗所选数据已改变，请重新指定起止时间。');
  const kind=$('kind-select').value==='startup' ? 'startup' : hasExcel || range ? 'fence-gap' : 'trace';
  const payload = {dataset_ids,profile_id:$('profile-select').value,kind,windows:[],history_ids:[],...state.assistantOptions};
  const {application,focus}=analysisInstructions();
  if(application!==undefined && (!application || application.length>128)) throw new Error('请在“应用：”后填写不超过 128 个字符的名称或包名。');
  if(application) payload.application_name=application;
  payload.dataset_roles=Object.fromEntries(dataset_ids.map(id=>[id,state.datasetRoles?.[id] || 'target']));
  const requireCases=requiresTestCaseSelection(dataset_ids);
  if(requireCases && Object.values(payload.dataset_roles).includes('baseline') && !$('analysis-test-case').options.length)throw new Error('目标与基线没有共同用例，请重新选择数据。');
  const names=[...$('analysis-test-case').options].filter(option=>option.selected).map(option=>option.value);
  if(requireCases && $('analysis-test-case').options.length && !names.length)throw new Error('请至少选择一个测试用例。');
  if(names.length){
    const available=new Set(availableTestCases(dataset_ids));
    if(!names.every(name=>available.has(name)))throw new Error('所选用例已不属于当前数据，请重新选择。');
    payload.test_case_names=names.sort();
  }
  payload.analysis_intensity=$('analysis-intensity').value || 'medium';
  if(focus) {
    if(kind!=='trace') throw new Error('当前任务仅支持指定应用，调查关注点请使用整份 Trace 的丢帧分析。');
    if(payload.analysis_intensity==='low') throw new Error('请将分析强度改为中或高，或清空分析思路中的调查要求。');
    if(!names.length && !Object.values(payload.dataset_roles).includes('baseline')) throw new Error('定向调查需要选择测试用例或基线数据。');
    if(focus.length>4096) throw new Error('分析思路正文不能超过 4096 个字符。');
    payload.analysis_intent=focus;
  }
  if(!['low','medium','high'].includes(payload.analysis_intensity)) throw new Error('请选择低、中或高分析强度。');
  if(payload.scheduled_at && !(Date.parse(payload.scheduled_at)>Date.now())) throw new Error('预约时间已经过去，请重新指定。');
  if(range) {
    const assets=dataset_ids.flatMap(id=>(state.datasets.find(data=>data.id===id)?.assets || []).filter(asset=>asset.kind==='trace'));
    if(assets.length!==1) throw new Error('自然语言时间窗需明确对应一份 Trace，请只选择一份 Trace。');
    payload.windows=[{asset_id:assets[0].id,start_ms:range.start_ms,end_ms:range.end_ms,
      ...(range.time_basis ? {time_basis:range.time_basis} : {}),
      ...(range.start_ns!==undefined ? {start_ns:range.start_ns,end_ns:range.end_ns} : {}),application_name:'自动识别'}];
  }
  if(kind!=='startup') payload.mode=kind==='trace' ? $('mode-select').value : 'frame_duration';
  if(kind==='trace' && payload.mode==='frame_duration') {
    const threshold=Number($('duration-threshold-number').value);
    if(!Number.isFinite(threshold) || threshold<33.3) throw new Error('帧耗时阈值须至少为 33.3ms。');
    payload.duration_threshold_ms=threshold;
  }
  if(kind==='trace' && payload.mode==='frame_interval') {
    const threshold=Number($('frame-interval-threshold-number').value);
    if(!Number.isFinite(threshold) || threshold<1) throw new Error('帧间隔阈值须至少为 1ms。');
    payload.frame_interval_threshold_ms=threshold;
  }
  const selectedPlatform=$('platform-select').value || 'all';
  if(kind==='trace' && payload.mode==='jank_event_sync' && selectedPlatform!=='harmony') {
    const raw=$('radar-frames-threshold-number').value.trim();
    if(raw!=='') {
      const threshold=Number(raw);
      if(!Number.isSafeInteger(threshold) || threshold<0) throw new Error('雷达丢帧阈值须为非负整数。');
      payload.radar_frames_gt=threshold;
    }
  }
  if(kind==='fence-gap') {
    const threshold=Number($('fence-gap-threshold-number').value);
    if(!Number.isFinite(threshold) || threshold<1) throw new Error('Fence 间隔阈值须至少为 1ms。');
    payload.fence_gap_threshold_ms=threshold;
  }
  if(['guest_vs_aosp','aosp_vs_guest'].includes(selectedPlatform)) {
    if(kind!=='trace') throw new Error('跨平台对比请选择丢帧分析。');
    if(!Object.values(payload.dataset_roles || {}).includes('baseline')) throw new Error('跨平台对比需要选择目标数据和基线数据。');
    payload.frame_platform='all';
    payload.frame_platform_by_side=selectedPlatform==='guest_vs_aosp' ? {target:'guest',baseline:'aosp'} : {target:'aosp',baseline:'guest'};
  } else payload.frame_platform=selectedPlatform;
  if(!payload.profile_id) throw new Error('尚无可用分析配置。');
  if(kind!=='startup' && !['frame_duration','present_fence','jank_event_sync','frame_interval'].includes(payload.mode)) throw new Error('请选择帧耗时、Fence、雷达或帧间隔。');
  return {projectId:submissionProject(),...payload};
}
async function submitAnalysis() {
  return busy($('analysis-form'),async () => {
  const {projectId,...payload}=analysisDraft();
  const digest = JSON.stringify({projectId,...payload});
  if(state.pending?.digest !== digest) state.pending = {digest,key:randomId()};
  const job=await request(`/projects/${encodeURIComponent(projectId)}/jobs`,{method:'POST',body:{...payload,request_key:state.pending.key}});
  if(!analysisDialogContext) tab('jobs');
  notice(job.reused ? (job.status==='completed'?'已找到相同任务的报告，直接返回结果。':'相同任务正在分析，已关联现有任务。') : '任务已接受。要独立重跑，请使用任务的“重新分析”。');
  // A failed list refresh is retried by polling independently of the accepted submission.
  void loadJobs().catch(()=>{});
  return job;
  });
}
let analysisDialogContext=null;
function openAnalysisDialog(generation,investigationQuestion) {
  if($('analysis-form').dataset.busy) throw new Error('分析正在提交，请等待结果。');
  analysisDialogContext={generation,conversation:state.assistantConversation,investigationQuestion};
  if(state.datasetCursor) guarded(completeDatasetPages);
  $('analysis-dialog-error').textContent='';$('analysis-dialog-body').append($('analysis-form'));
  $('analysis-submit').textContent='确认提交分析';updateAnalysisRanges();$('analysis-dialog').showModal();
}
function closeAnalysisDialog(submitted=false) {
  const owner=assistantConversations.find(item=>item.id===analysisDialogContext?.conversation);
  if(owner && submitted) delete owner.analysisDraft;
  else if(owner) {
    const dataset_ids=[...$('dataset-selection').querySelectorAll('input:checked')].map(input=>input.value);
    const parameters={dataset_ids,dataset_roles:Object.fromEntries(dataset_ids.map(id=>[id,state.datasetRoles?.[id] || 'target'])),...state.assistantOptions,
      test_case_names:[...$('analysis-test-case').options].filter(option=>option.selected).map(option=>option.value),
      time_range:state.analysisTimeRange,profile_id:$('profile-select').value};
    const fields={};
    for(const id of ['platform-select','kind-select','mode-select','analysis-intensity','analysis-intent',
      'duration-threshold-number','frame-interval-threshold-number','radar-frames-threshold-number','fence-gap-threshold-number']) fields[id]=$(id).value;
    owner.analysisDraft={parameters,fields,investigationQuestion:analysisDialogContext.investigationQuestion};
  }
  analysisDialogContext=null;$('analysis-dialog').close();$('tab-analysis').append($('analysis-form'));
  $('analysis-submit').textContent='提交后台分析';
}
$('analysis-dialog').addEventListener('close',()=>{if(analysisDialogContext) closeAnalysisDialog();});
$('analysis-dialog').addEventListener('cancel',event=>{event.preventDefault();if(!$('analysis-form').dataset.busy) closeAnalysisDialog();});
$('analysis-dialog-close').addEventListener('click',()=>{if(!$('analysis-form').dataset.busy) closeAnalysisDialog();});
$('analysis-form').addEventListener('submit',async event => {
  event.preventDefault();
  if(!analysisDialogContext) return guarded(submitAnalysis);
  const context=analysisDialogContext;
  if($('analysis-form').dataset.busy) return;
  try {
    if(context.generation!==state.generation || context.conversation!==state.assistantConversation) throw new Error('会话已改变，请重新创建分析任务。');
    $('analysis-dialog-error').textContent='';const job=await submitAnalysis();
    if(job) {
      const owner=assistantConversations.find(item=>item.id===context.conversation);
      if(owner && context.investigationQuestion) {
        owner.pendingInvestigation={job_id:job.id,question:context.investigationQuestion};
        scheduleConversationSave(owner);
      }
      closeAnalysisDialog(true);
      if(context.generation===state.generation && context.conversation===state.assistantConversation) {
        state.selectedJob=job.id;tab('assistant',true);
        const answer=assistantMessage(`${jobTitle(job)} · ${job.reused ? (job.status==='completed'?'已复用分析结果':'已关联正在分析的任务') : '分析已提交'}`);answer.dataset.task='analysis';
        if(job.reused && job.status==='completed') await appendReportCard(answer,job.id,context.generation);
        else answer.append(assistantJobProgress(job));
      }
    }
  } catch(error) {$('analysis-dialog-error').textContent=error.message || '提交未完成，请重试。';}
});
$('project-open').addEventListener('click',() => guarded(async () => {$('project-dialog').showModal();}));
$('project-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {await request('/projects',{method:'POST',body:{name:$('project-name').value}}); $('project-dialog').close(); await enter({user:state.user,csrf:state.csrf});}));});
$('users-open').addEventListener('click',() => guarded(async () => {await loadUsers(); $('users-dialog').showModal(); await loadResources();}));
$('resources-refresh').addEventListener('click',() => guarded(loadResources));
$('user-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {await request('/admin/users',{method:'POST',body:{username:$('user-name').value,password:$('user-password').value}}); $('user-password').value = ''; $('user-name').value = ''; await loadUsers();}));});
function fetchList(path,etag) {
  return request(path,{listResponse:true,headers:etag?{'If-None-Match':etag}:{}});
}

function createPollRelay(scope) {
  if(typeof BroadcastChannel==='undefined') return null;
  const leaseMs=24000;
  let channel,storage;
  try {
    storage=window.localStorage;
    storage.getItem(scope);
    channel=new BroadcastChannel(scope);
  } catch (_) {return null;}
  const owner=randomId();
  const pending=new Map(), cache=new Map(), inflight=new Map();
  const lease=()=>JSON.parse(storage.getItem(scope) || 'null');
  function ownsLease() {
    const now=Date.now(), current=lease();
    if(current && current.owner!==owner && current.expires>now && (!current.hidden || document.hidden)) return false;
    if(current?.owner===owner && current.expires>now+leaseMs/2 && current.hidden===document.hidden) return true;
    storage.setItem(scope,JSON.stringify({owner,expires:now+leaseMs,hidden:document.hidden}));
    return lease()?.owner===owner;
  }
  async function read(path,etag) {
    const saved=cache.get(path);
    if(!saved || Date.now()-saved.fetchedAt>=foregroundPollMs-500) {
      if(!inflight.has(path)) {
        const fetchedAt=Date.now();
        inflight.set(path,fetchList(path,saved?.etag).then(result=>{
          const value={...result,body:result.body ?? saved?.body,fetchedAt};
          cache.delete(path);cache.set(path,value);
          if(cache.size>24) cache.delete(cache.keys().next().value);
          return value;
        }).finally(()=>inflight.delete(path)));
      }
    }
    const value=await (inflight.get(path) || saved);
    return etag && value.etag===etag?{etag,fetchedAt:value.fetchedAt}:value;
  }
  channel.onmessage=async ({data})=>{
    if(data.replyTo===owner) {
      pending.get(data.id)?.(data);
    } else if(data.path && lease()?.owner===owner &&
              /^\/(status$|datasets\?|jobs(?:\?|\/[^/]+(?:\/artifacts)?$)|version-datasets\?|codrax\/slots$|cluster\/(performance$|nodes\?))/.test(data.path)) {
      let result,error;
      try {result=await read(data.path,data.etag);}
      catch (failure) {error={code:failure.code,message:failure.message};}
      if(!closed) channel.postMessage({replyTo:data.sender,id:data.id,result,error});
    }
  };
  let closed=false;
  return {
    scope,
    async get(path,etag) {
      if(ownsLease()) return read(path,etag);
      const id=randomId();
      return new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>{
          pending.delete(id);
          if(ownsLease()) read(path,etag).then(resolve,reject);
          else reject(serviceError('request_timeout','自动更新等待超时。'));
        },leaseMs);
        pending.set(id,({result,error})=>{
          clearTimeout(timer);pending.delete(id);
          if(error) reject(serviceError(error.code,error.message));else resolve(result);
        });
        channel.postMessage({id,sender:owner,path,etag});
      });
    },
    close() {
      closed=true;
      for(const finish of pending.values()) finish({error:{code:'session_expired'}});
      if(lease()?.owner===owner) storage.removeItem(scope);
      channel.close();
    }
  };
}

function pollRead(path,etag) {
  const scope=state.user?.id && `codrax-workbench-poll:${pageRelease}:${state.user.id}:${state.user.revision}`;
  if(pollRelay?.scope!==scope) {
    pollRelay?.close();
    pollRelay=scope?createPollRelay(scope):null;
  }
  return pollRelay?pollRelay.get(path,etag):fetchList(path,etag);
}
window.addEventListener('pagehide',()=>{pollRelay?.close();pollRelay=null;});

async function listPage(resource,path,poll) {
  const pages=state.listPages ??= new Map();
  const previous=pages.get(resource);
  const query=path.replace(/[?&]poll=true$/,'');
  const current={query,etag:previous?.query===query?previous.etag:null,manualAt:previous?.manualAt || 0};
  if(!poll) current.manualAt=Date.now();
  pages.set(resource,current);
  const result=poll?await pollRead(path,current.etag):await fetchList(path);
  if(pages!==state.listPages || pages.get(resource)!==current) return;
  if(result.fetchedAt && result.fetchedAt<current.manualAt) return;
  current.etag=result.etag;
  return result.body;
}

async function continuePreparedInvestigation(generation) {
  const owner=assistantConversations.find(item=>item.id===state.assistantConversation);
  const pending=owner?.pendingInvestigation;
  if(!pending || owner.busy || state.assistantMutationBusy || analysisDialogContext) return;
  if(owner.waitingNotice!==pending) {
    owner.waitingNotice=pending;
    const answer=assistantMessage('等待预分析结果，完成后会继续回答原问题。');
    answer.append(button('停止等待',()=>{
      if(owner.pendingInvestigation===pending) {
        delete owner.pendingInvestigation;
        assistantMessage('已停止等待，后台分析任务可在任务列表中查看。');
        scheduleConversationSave(owner);
      }
    }));
  }
  const detail=await request('/jobs/'+encodeURIComponent(pending.job_id));
  if(generation!==state.generation || state.assistantConversation!==owner.id || owner.pendingInvestigation!==pending || owner.busy) return;
  const job=detail.job || detail;
  if(['completed','partial'].includes(job.status)) {
    guarded(()=>sendInquiry(pending.question,null,pending.job_id));
  } else if(['failed','cancelled','recovery_required'].includes(job.status)) {
    delete owner.pendingInvestigation;
    assistantMessage('预分析'+jobStatus(job)+'，已停止本轮调查。');
    scheduleConversationSave(owner);
  }
}
async function poll() {
  let delay = document.hidden ? backgroundPollMs : foregroundPollMs;
  if(releaseChanged) return;
  if((bootstrapPending || state.user) && !state.polling) {
    state.polling = true;
    try {
      // Probe once before concurrent reads during deployment recovery.
      const {body:status}=await pollRead('/status');
      if(status.status!=='ok') throw serviceError('invalid_response','服务状态响应无效，请检查服务日志。');
      if(bootstrapPending) {
        const session=await request('/bootstrap');
        if(session.user) await enter(session);
        bootstrapPending=false;
      }
      if(state.user && state.project && !state.user.must_change) {
        const generation=state.generation;
        switch(state.activeTab) {
          case 'jobs': await loadJobs(false,generation,true);break;
          case 'analysis': await loadDatasets(false,generation,true);break;
          case 'datasets':
            await readBatch([loadDatasets(false,generation,true),loadVersionDatasets(generation,true)]);break;
          case 'cluster':
            if(!document.hidden) await refreshCluster(generation,true);break;
          case 'assistant':
            await continuePreparedInvestigation(generation);
            if(state.assistantJobNodes?.some(({box})=>box.isConnected && !['completed','partial','failed','cancelled'].includes(box.dataset.status))) {
              await loadJobs(false,generation,true);
            }
            break;
        }
        if(state.activeTab==='jobs' && state.detailJob && !$('job-detail').hidden && !$('tab-jobs').hidden) await showJob(state.detailJob,{refresh:true});
        $('poll-status').textContent = `更新于 ${new Date().toLocaleTimeString('zh-CN')}`;
      }
      if(disconnected) {notice('更新已恢复。');disconnected=false;}
    }
    catch(error) {
      if(error.code==='release_changed') releaseChanged=true;
      delay=30000;disconnected=true;
      const status={
        release_changed:'服务已更新，请刷新页面',
        service_unavailable:'更新暂停，等待服务恢复',
        request_timeout:'更新超时，30 秒后重试',
      };
      $('poll-status').textContent=status[error.code] || '更新失败，30 秒后重试';
      notice(error.message);
    }
    finally {state.polling = false;}
  }
  if(!releaseChanged) setTimeout(poll,delay);
}
poll();
