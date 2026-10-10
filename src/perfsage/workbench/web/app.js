const API = '/api/workbench/v1';
const pageRelease = document.querySelector?.('meta[name="workbench-release"]')?.content;
let releaseChanged = false, bootstrapPending = true, disconnected = false;
const $ = id => document.getElementById(id);
function randomId() {
  if(typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64; bytes[8] = (bytes[8] & 63) | 128;
  const hex = [...bytes].map(value => value.toString(16).padStart(2,'0')).join('');
  return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`;
}
const state = {user: null, csrf: '', project: null, projects: [], datasets: [], jobs: [], profiles: [], generation: 0, jobCursor: null, datasetCursor: null, selectedJob: null, detailRevision: 0, pending: null, reruns: new Map(), polling: false, inputLimits: {}};
const versionGroups = [
  {id:'target-1',side:'target',product:'version-product',version:'version-number'},
  {id:'target-2',side:'target',product:'version-target-2-product',version:'version-target-2-number'}
];
let versionImportPending = null;
async function loadVersionCapacity(generation=state.generation) {
  const result=await request('/version-capacity');
  if(generation!==state.generation) return;
  state.versionCapacity=result;
  $('version-download').disabled=versionSideBlocked(result);
  $('version-release').hidden=!result.dataset_id;
  $('version-release').disabled=!result.can_release;
  $('version-capacity-status').textContent=result.dataset_id
    ? `已有版本数据：${result.dataset_id}。可继续获取缺少的目标或基线；同一用途的数据清理后才能再次获取。`
    : '每次获取目标或基线数据，各最多两组；新建分析时一起选中。工作台仅保留一套对比数据，分析完成后清理原始文件。';
}
function versionSideBlocked(capacity) {
  return Boolean(capacity?.active || (capacity?.blocked_sides ? capacity.blocked_sides.includes($('version-side').value || 'target') : capacity?.dataset_id));
}
$('version-side').addEventListener('change',()=>{for(const group of versionGroups) clearVersionGroup(group,true);versionImportPending=null;$('version-download').disabled=versionSideBlocked(state.versionCapacity);});
$('version-release').addEventListener('click',()=>guarded(async()=>{
  const dataset=state.versionCapacity?.dataset_id;
  if(!dataset || !state.versionCapacity.can_release) return;
  if(!window.confirm('放弃这项版本数据并删除其下载的原始文件？报告和历史记录会保留；恢复分析需要重新获取数据。')) return;
  await request(`/datasets/${encodeURIComponent(dataset)}/release-version`,{method:'POST',body:{}});
  await loadVersionCapacity();
}));
function clearVersionGroup(group, resetProduct=false) {
  group.revision=(group.revision || 0)+1;group.files=null;group.versionsQuery=null;group.versionsProduct=null;
  if(resetProduct) {group.productsQuery=null;group.productChoices=[];$(group.product+'-filter').value='';options($(group.product),[{id:'',name:'点击加载产品'}],x=>x.name);$(group.product).value='';}
  group.versionChoices=[];$(group.version+'-filter').value='';$(group.version+'-filter').disabled=!$(group.product).value;
  options($(group.version),[{id:'',name:'请先选择产品'}],x=>x.name);
  $(group.version).value='';$(group.version).disabled=!$(group.product).value;
  $('version-'+group.id+'-files').replaceChildren();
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
async function loadVersionFiles(group) {
  group.revision=(group.revision || 0)+1;group.files=null;
  const generation=state.generation,revision=group.revision;
  const container=$('version-'+group.id+'-files');container.replaceChildren();
  if(!$(group.version).value) return;
  if(group.versionsProduct!==$(group.product).value) throw new Error('产品已改变，请重新加载版本。');
  const result=await request(versionQueryPath()+'summary',{method:'POST',body:{parent_query_id:group.versionsQuery,selected_id:$(group.version).value}});
  if(generation!==state.generation || revision!==group.revision) return;
  group.files=result;
  if(!result.file_count) {container.append(node('p',result.status==='ambiguous'?'版本数据存在歧义，请重新选择。':'该版本没有文件。'));return;}
  container.append(node('p',`已纳入该版本全部 ${result.file_count} 个文件（${result.trace_count} 份 Trace${result.test_case_count ? `，${result.test_case_count} 个用例` : ''}），无需选择文件；运行分析时自动下载。`));
}
function versionSelectionDraft() {
  const groups=[];
  for(const group of versionGroups) {
    const product=$(group.product).value,version=$(group.version).value;
    if(!product && !version) continue;
    if(!product || !version || !group.files?.file_count) throw new Error(`${group.id} 的产品、版本尚未完成或没有文件；请等待版本加载、补齐或清空产品。`);
    const side=$('version-side').value || 'target';
    groups.push({selection_id:group.id.replace('target-',side+'-'),side,product_id:product,version_id:version,query_id:group.files.query_id});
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
$('version-download').addEventListener('click',()=>guarded(async()=>{
  if($('version-download').disabled) return;
  const groups=versionSelectionDraft(),digest=JSON.stringify(groups),generation=state.generation;
  if(!versionImportPending || versionImportPending.digest!==digest) versionImportPending={digest,key:randomId()};
  $('version-download').disabled=true;
  try {
    const result=await request(`/projects/${encodeURIComponent(state.project.id)}/version-import`,{method:'POST',body:{groups,request_key:versionImportPending.key}});
    if(generation!==state.generation) return;
    if(!state.recentDatasetIds) state.recentDatasetIds=new Set();state.recentDatasetIds.add(result.id);
    $('version-status').textContent='版本数据已创建，运行分析时自动下载。请在新建分析中选择目标和基线数据。';
    await Promise.all([loadDatasets(),loadJobs(),loadVersionCapacity()]);
  } finally {$('version-download').disabled=versionSideBlocked(state.versionCapacity);}
}));
const labels = {accepted:'已接受',queued:'排队中',preparing:'准备中',ready:'已准备',running:'执行中',submitting:'交接中',stopping:'正在停止',cancel_requested:'正在停止',cancelled:'已取消',completed:'已完成',partial:'部分完成',failed:'失败',recovery_required:'待恢复',interrupted:'已中断',pending:'待准备'};
  Object.assign(labels,{cleaned:'原始数据已清理',cleanup_pending:'正在清理'});
  labels.registered='已登记，分析时下载';
const errors = {unauthenticated:'登录已失效，请重新登录。',invalid_credentials:'用户名或密码不正确。',password_change_required:'请先修改一次性密码。',not_found:'资源不存在或当前账号无权访问。',revision_conflict:'成员修订已变化，请重新读取后修改。',last_project_admin:'项目须保留至少一位有效管理员。',last_platform_admin:'平台须保留至少一位有效管理员。',login_rate_limited:'登录尝试过于频繁，请稍后再试。',csrf_rejected:'会话校验失败，请刷新后重新登录。',capacity_exceeded:'工作区容量不足。',upload_too_large:'文件超出上传限制。',input_changed:'输入内容已变化，请重新导入。'};
Object.assign(errors,{provider_unavailable:'内部数据工具不可用，请检查 version_source 配置与服务连接。',snapshot_expired:'查询快照已变化，请重新选择产品和版本。',version_query_expired:'查询已过期，请重新加载产品和版本。',version_data_not_ready:'版本数据尚未全部准备成功，请查看下载准备任务。',version_content_changed:'下载内容与选择时的文件身份不符，已停止准备。',version_preparation_failed:'所选版本数据包含不能准备的文件，未作为完整测试发布。'});
Object.assign(errors,{analysis_memory_exhausted:'解析内存分配失败；可能触及任务进程树内存上限。请检查解析后端与服务内存预算后重试，未完成的输入不视为正常。',analysis_budget_exhausted:'分析取证预算耗尽；未完成的输入不视为正常或已排除。',analysis_failed:'分析未完成，请查看任务详情与诊断。',resource_limit:'任务触及服务资源上限，停止请求已保存。'});
function notice(message = '') {$('notice').textContent = message;}
Object.assign(errors,{window_reference_ambiguous_or_unregistered:'Excel 中的相对 Trace 引用没有唯一匹配。请填写服务器上的具体文件绝对路径或 HTTP/HTTPS 下载链接；不能填写目录。',window_trace_not_found:'Excel 引用的 Trace 文件不存在或引用了目录。路径必须能被服务运行机器访问。'});
Object.assign(errors,{invalid_relative_path:'共享目录路径必须相对于所选来源根，开头不要加 / 或 \\，也不要填写盘符或 ..。',no_supported_inputs:'所选目录没有可准备的 Trace，请检查相对路径和文件格式。'});
Object.assign(errors,{invalid_windows:'时间窗无效：请填写模板第一张表中的 Trace 文件、应用名和有效的开始/结束毫秒时间。空模板不能用于分析。',unsupported_window_format:'时间窗支持 .xlsx 或 JSON，请使用可下载的 Excel 模板。'});
Object.assign(errors,{username_exists:'用户名已存在，请换一个用户名。',registration_rate_limited:'注册过于频繁，请稍后重试。'});
Object.assign(errors,{invalid_archive:'压缩包损坏或格式不支持，请使用有效 ZIP 文件。',invalid_archive_path:'压缩包包含不合法的文件路径，请重新打包。',duplicate_archive_path:'压缩包中存在重复文件路径，请重新打包。',unsupported_archive_member:'压缩包包含加密文件或特殊文件，请使用普通文件重新打包。',archive_no_traces:'ZIP 中没有支持的 Trace 文件。'});
Object.assign(errors,{version_capacity_busy:'已有一项版本任务占用数据空间，请等待其分析完成并清理原始数据。',version_data_cleaned:'原始数据已清理或已申请清理，请按版本重新获取数据后分析。'});
Object.assign(errors,{analysis_engine_changed:'分析引擎已变更，原任务不能恢复。请点击“重新分析（新任务）”，或重新提交分析任务；原任务和报告保留。'});
function registrationForm(open) {
  $('login-title').textContent = open ? '注册 Codrax 账号' : '登录 Codrax';
  $('login-form').hidden = open; $('register-form').hidden = !open;
  $('register-open').hidden = open; $('login-open').hidden = !open;
  $('login-password').value = ''; $('register-password').value = ''; $('register-confirm').value = '';
}
function rows(result, key) {return Array.isArray(result) ? result : result?.items || result?.[key] || [];}
function node(tag, text, className) {const value = document.createElement(tag); if (text !== undefined) value.textContent = String(text); if (className) value.className = className; return value;}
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
  const controller=method==='GET' && typeof AbortController!=='undefined'?new AbortController():null;
  const timeout=controller?setTimeout(()=>controller.abort(),15000):null;
  try {response = await fetch(API + path, {method, headers, body, signal:controller?.signal, credentials:'same-origin', cache:'no-store'});}
  catch (error) {throw serviceError('service_unavailable','服务暂时无法连接，正在等待恢复。提交操作不会自动重发，请恢复后重试。');}
  finally {if(timeout!==null) clearTimeout(timeout);}
  const serverRelease=response.headers?.get('X-Workbench-Release');
  if(pageRelease && serverRelease && pageRelease!==serverRelease) {
    releaseChanged=true;
    throw serviceError('release_changed','服务已更新，请刷新页面以载入新版本。未提交的表单请先保存。');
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
  return content;
}
function serviceError(code,message) {const error=new Error(message);error.code=code;return error;}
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
  try {await action();} finally {delete form.dataset.busy; buttons.forEach(x => x.disabled = false);}
}
function signedOut() {
  state.versionCapacity=null;$('version-release').hidden=true;$('version-download').disabled=false;
  versionImportPending=null;for(const group of versionGroups) clearVersionGroup(group,true);
  state.assistantJobScope = null;
  $('assistant-panel').hidden = true; $('assistant-toggle').setAttribute('aria-expanded','false');
  $('assistant-messages').replaceChildren(); $('assistant-input').value = ''; state.assistantHistory=[];
  state.user = null; state.csrf = ''; state.project = null; state.generation += 1;
  state.pending = null; state.reruns.clear(); state.selectedJob = null;
  $('workspace').hidden = true; $('account').hidden = true; $('password-panel').hidden = true; $('login-panel').hidden = false;
  document.querySelectorAll('dialog[open]').forEach(x => x.close()); $('report-frame').removeAttribute('src');
}
function options(select, items, label, selected) {
  select.replaceChildren();
  for (const item of items) {const option = node('option', label(item)); option.value = item.id; select.append(option);}
  if (selected && items.some(x => x.id === selected)) select.value = selected;
}
function tab(name) {
  for (const item of document.querySelectorAll('[data-tab]')) item.setAttribute('aria-selected', String(item.dataset.tab === name));
    $('page-title').textContent = {jobs:'任务管理',datasets:'数据接入',analysis:'新建分析',codrax:'Agent监控'}[name];
  $('new-analysis').hidden = name === 'analysis';
    for (const item of ['datasets','analysis','jobs','codrax']) $('tab-' + item).hidden = item !== name;
}
function merge(old, incoming) {const seen = new Set(); return [...incoming,...old].filter(x => {if(seen.has(x.id)) return false; seen.add(x.id); return true;}).sort((a,b) => b.created-a.created || b.id.localeCompare(a.id));}
async function enter(session) {
  state.user = session.user || session; state.csrf = session.csrf || state.csrf;
  $('username').textContent = state.user.username; $('username').title = `公开账号 ID：${state.user.id}`; $('account').hidden = false; $('login-panel').hidden = true;
  $('users-open').hidden = false;
  $('project-open').hidden = true;
  if (state.user.must_change) {showPassword(); $('password-back').hidden = true; return;}
  $('workspace').hidden = false; $('password-panel').hidden = true; $('password-back').hidden = false;
  const [workspace,capabilities] = await readBatch([request('/workspace',{method:'POST',body:{}}),request('/capabilities')]); state.projects = [workspace];
  state.inputLimits = capabilities.input_limits || {};
  $('upload-limits').textContent = state.inputLimits.max_upload_bytes ? `单文件上限 ${(state.inputLimits.max_upload_bytes/1048576).toFixed(0)} MiB；归档输入总容量 ${(state.inputLimits.max_project_bytes/1073741824).toFixed(1)} GiB。` : '上传容量由服务器配置。';
  options($('project-select'), state.projects, x => x.name, state.project?.id);
  $('empty-project').hidden = state.projects.length > 0; $('project-content').hidden = !state.projects.length;
  if (state.projects.length) await selectProject(workspace.id);
  tab('jobs'); await readBatch([loadCodraxSlots(),loadVersionCapacity()]);
}
async function selectProject(id) {
  versionImportPending=null;for(const group of versionGroups) clearVersionGroup(group,true);
  const generation = ++state.generation;
  if(state.project?.id !== id) {state.pending = null; state.reruns.clear();}
  state.project = state.projects.find(x => x.id === id); state.datasets = []; state.jobs = []; state.selectedJob = null;
  $('job-detail').hidden = true; $('import-controls').hidden = !capability('analyze'); 
  $('analysis-submit').disabled = !capability('analyze'); $('analysis-help').textContent = capability('analyze') ? '' : '请重新登录后提交分析。';
  $('root-select').replaceChildren(); $('directory-submit').disabled = true;
  await readBatch([loadDatasets(false,generation),loadJobs(false,generation),loadProfiles(generation),loadRoots(generation)]);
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
function updateProfiles() {
  updateAnalysisRanges();
  let owner; try {owner = submissionProject();} catch(error) {return;}
  options($('profile-select'),state.profiles.filter(x => !x.project_id || x.project_id === owner),x => x.name === '基础规则（无模型）' ? '默认分析' : x.name,$('profile-select').value);
}
function updateAnalysisRanges() {
  const selected=new Set([...$('dataset-selection').querySelectorAll('input:checked')].map(input=>input.value));
  const hasExcel=state.datasets.some(data=>selected.has(data.id) && (data.has_excel_windows || (data.assets || []).some(asset=>asset.kind==='windows' && /\.xlsx$/i.test(asset.name || ''))));
  const previous=$('kind-select').value;
  options($('kind-select'),[{id:'trace',name:'丢帧分析'},{id:'startup',name:'应用启动分析'}],item=>item.name,previous);
  const startup=$('kind-select').value==='startup';
  $('mode-field').hidden=startup;$('mode-select').disabled=startup;
  $('analysis-input-help').textContent=startup ? (hasExcel ? '时间窗启动分析：按 Excel 的开始、结束时间分析。' : '雷达启动分析：自动识别应用启动，分析到首帧。') : (hasExcel ? '按 Excel 时间窗分析丢帧。' : '使用整个 Trace，按所选方式识别丢帧。');
  return hasExcel;
}
$('kind-select').addEventListener('change',updateAnalysisRanges);
async function loadDatasets(more = false, generation = state.generation, poll = false) {
  const suffix = more && state.datasetCursor ? '&cursor=' + encodeURIComponent(state.datasetCursor) : '';
  const result = await request(`/datasets?limit=20${suffix}`);
  if (generation !== state.generation) return;
  const items = rows(result,'datasets'); state.datasets = more ? merge(items,state.datasets) : poll ? merge(state.datasets,items) : items;
  if (!poll) state.datasetCursor = result.next_cursor || null;
  $('datasets-more').hidden = !state.datasetCursor; renderDatasets();
}
  function datasetCanAnalyze(data) {
    return ['ready','completed'].includes(data.status) ||
      (data.download_on_analysis && ['registered','failed','cancelled'].includes(data.status));
  }
  function datasetName(data) {
    return data.name || (data.assets || []).slice(0,3).map(asset=>asset.name).join('；') || data.id;
  }
  function datasetDescription(data) {
    const sides=(data.sides || [...new Set((data.assets || []).map(asset=>asset.side || 'target'))]).map(side=>side==='baseline'?'基线数据':'目标数据').join('＋');
    const created=data.created ? new Date(data.created*1000).toLocaleString('zh-CN') : '';
    return [sides,created,data.id.slice(-8)].filter(Boolean).join(' · ');
  }
  function chooseDatasetForAnalysis(id) {
    const data=state.datasets.find(item=>item.id===id);
    if(!data || !datasetCanAnalyze(data)) throw new Error('数据尚未准备完成，请先查看准备任务。');
    for(const input of $('dataset-selection').querySelectorAll('input')) input.checked=input.value===id;
    submissionProject();updateProfiles();tab('analysis');notice('已选择：'+datasetName(data)+'。可再勾选需要对比的基线数据。');
  }
  function renderDatasets() {
  const list = $('datasets-list'); list.replaceChildren();
  if (!state.datasets.length) list.append(node('p','还没有数据。上传或选择授权目录后，准备状态会显示在这里。'));
  for (const data of state.datasets) {
      const row = node('article'); row.append(node('h3',datasetName(data)));
      row.append(node('p',datasetDescription(data)));
      if(state.recentDatasetIds?.has(data.id)) row.append(node('p','本次接入'));
    row.append(node('p',`${labels[data.status] || data.status} · 修订 ${data.revision || 1}`));
    if (data.error_code) row.append(node('p',errors[data.error_code] || `准备未完成：${data.error_code}`));
      for (const asset of data.assets || []) row.append(node('p',`${asset.name} · ${asset.side==='baseline'?'基线数据':'目标数据'} · ${asset.kind || 'trace'} · ${asset.id}`));
      if(data.asset_count>(data.assets || []).length) row.append(node('p',`共 ${data.asset_count} 个文件，当前展示前 ${(data.assets || []).length} 个。`));
      if(data.prepare_job_id) row.append(button('查看准备任务',()=>showJob(data.prepare_job_id)));
      if(datasetCanAnalyze(data) && capability('analyze')) row.append(button('使用此数据新建分析',async()=>chooseDatasetForAnalysis(data.id)));
    list.append(row);
  }
  const selected = new Set([...$('dataset-selection').querySelectorAll('input:checked')].map(x => x.value));
  $('dataset-selection').replaceChildren();
    const ready = state.datasets.filter(datasetCanAnalyze);
  for (const data of ready) {
    const label = node('label',undefined,'check'); const input = node('input'); input.type = 'checkbox'; input.value = data.id; input.checked = selected.has(data.id);
    input.addEventListener('change',() => guarded(async () => {submissionProject(); updateProfiles();}));
      label.append(input,node('span',datasetName(data)+' · '+datasetDescription(data)+(state.recentDatasetIds?.has(data.id)?' · 本次接入':''))); $('dataset-selection').append(label);
  }
    if (!ready.length) $('dataset-selection').append(node('p','尚无可分析的数据，请先上传 Trace 或创建版本数据。'));
  updateProfiles();
}
async function loadJobs(more = false, generation = state.generation, poll = false) {
  const suffix = more && state.jobCursor ? '&cursor=' + encodeURIComponent(state.jobCursor) : '';
  const queryRevision = state.jobQueryRevision || 0;
  const filters = ($('job-search').value.trim() ? '&q='+encodeURIComponent($('job-search').value.trim()) : '') + ($('job-status-filter').value ? '&status='+encodeURIComponent($('job-status-filter').value) : '');
  const scope = state.assistantJobScope || {};
  const scopedFilters = Object.entries(scope).map(([key,value]) => '&'+key+'='+encodeURIComponent(value)).join('');
  const result = await request(`/jobs?limit=20${filters}${scopedFilters}${suffix}`);
  if(queryRevision !== (state.jobQueryRevision || 0)) return;
  if (generation !== state.generation) return;
  const items = rows(result,'jobs'); state.jobs = more ? merge(items,state.jobs) : poll ? merge(state.jobs,items) : items;
  if (!poll) state.jobCursor = result.next_cursor || null;
  $('jobs-more').hidden = !state.jobCursor; renderJobs();
}
function jobActions(job, only) {
  const row = node('div',undefined,'row'); const actions = (job.allowed_actions || []).filter(action => job.error_code!=='analysis_engine_changed' || action!=='resume');
  if(only) return jobActions({...job,allowed_actions:actions.filter(action => action === only)});
  if(job.kind==='analysis' && (actions.includes('resume') || job.error_code==='analysis_engine_changed')) row.append(node('p',
    job.error_code==='analysis_engine_changed' ? errors.analysis_engine_changed : '恢复原任务要求分析引擎与提交时一致。若分析引擎已更新，请选择“重新分析（新任务）”，不要恢复旧任务。'));
  if (actions.includes('cancel')) row.append(button('请求取消',async () => {await request(`/jobs/${encodeURIComponent(job.id)}/cancel`,{method:'POST',body:{}}); await loadJobs();}));
  if (actions.includes('resume')) row.append(button('恢复原任务',async () => {await request(`/jobs/${encodeURIComponent(job.id)}/resume`,{method:'POST',body:{}}); await loadJobs();}));
  if (actions.includes('rerun')) row.append(button('重新分析（新任务）',async () => {
    if(!state.reruns.has(job.id)) state.reruns.set(job.id,randomId());
    const result = await request(`/jobs/${encodeURIComponent(job.id)}/rerun`,{method:'POST',body:{request_key:state.reruns.get(job.id)}});
    await loadJobs(); await showJob(result.id);
    notice('新任务已接受，原任务及报告保留。重复点击返回同一新任务；再次分析可从新任务发起。');
  }));
  return row;
}
function jobStatus(job) {
  return job.cancel_requested && !['cancelled','completed','partial','failed'].includes(job.status)
    ? '正在停止（尚未确认退出）' : labels[job.status] || job.status;
}
function jobTitle(job) {return (job.trace_names || []).join('、') || (job.kind === 'prepare' ? '数据准备' : 'Trace 分析');}
function progressNode(job) {
  const progress=job.progress || {}, execution=progress.execution_progress || {};
  const phases={prepare:'校验输入',download:'下载输入',submit:'引擎交接',analysis:'分析',parse:'解析 Trace',investigate:'根因分析',deep_evidence:'提取证据',startup:'启动分析',windows:'区间分析',cross_frame_discovery:'跨帧分析',render:'生成报告'};
  const stage=execution.stage || progress.phase;
  const done=execution.finished ?? (progress.phase==='prepare' ? progress.prepared_files : progress.downloaded_files);
  const total=execution.total ?? (progress.phase==='prepare' ? progress.prepare_total : progress.total_files);
  const unit=execution.unit==='startups' ? ' 次启动' : execution.unit==='traces' || stage==='parse' ? ' 份 Trace' : ['investigate','deep_evidence'].includes(stage) ? ' 帧' : '';
  const box=node('div',undefined,'task-progress');
  if(job.error_code==='analysis_engine_changed') box.append(node('p','引擎已变更，不能恢复；请重新分析（新任务）。'));
  const terminal=['completed','partial','failed','cancelled','recovery_required'].includes(job.status);
  box.append(node('span',`${phases[stage] || stage || '等待执行'}${Number.isFinite(done) ? ` · ${done}${Number.isFinite(total) ? '/'+total : ''}${unit}` : ''}`));
  if(!terminal && Number.isFinite(total) && total>0 && Number.isFinite(done)) {const bar=node('progress');bar.max=total;bar.value=Math.min(done,total);bar.setAttribute('aria-label','当前阶段进度');box.append(bar);}
  return box;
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
    if(job.report_artifact_id) {const download = node('a','报告');download.href = API+`/artifacts/${encodeURIComponent(job.report_artifact_id)}/download`;download.setAttribute('download','');actions.append(download);}
    const available=job.allowed_actions || [];
    if(available.length) {const more = node('details',undefined,'actions-menu');more.append(node('summary','更多'));const menu=jobActions(job);menu.className='action-options';more.append(menu);actions.append(more);}
    row.append(status,title,actor,created,elapsed,actions);list.append(row);
  }
}
async function showJob(id) {
  const generation = state.generation;
  const revision = ++state.detailRevision;
  if(state.selectedJob !== id) {$('job-detail-content').replaceChildren(); $('artifact-list').replaceChildren();}
  state.selectedJob = id;
  const [detail,artifacts] = await Promise.all([request(`/jobs/${encodeURIComponent(id)}`),request(`/jobs/${encodeURIComponent(id)}/artifacts`)]);
  if (generation !== state.generation || state.selectedJob !== id || revision !== state.detailRevision) return;
  $('job-detail').hidden = false; $('job-detail-content').replaceChildren();
  const job = detail.job || detail; $('job-detail-content').append(node('h3',jobTitle(state.jobs.find(item => item.id === id) || job)),node('p',`${job.id} · ${jobStatus(job)}`,'detail-identity'),jobActions(job));
  $('job-detail-content').append(progressNode({...job,progress:detail.progress || job.progress}));
  const phases = {prepare:'输入准备',download:'下载输入数据',submit:'引擎交接',analysis:'分析执行',launch:'启动进程'};
  if(detail.progress) {
    const progress = detail.progress, resources = progress.resources || {};
    $('job-detail-content').append(node('p',`当前阶段：${phases[progress.phase] || progress.phase || '尚未开始'}`));
    if(Number.isFinite(resources.elapsed_seconds)) $('job-detail-content').append(node('p',`本次执行已用 ${resources.elapsed_seconds.toFixed(1)} 秒 · 采样峰值内存 ${Number.isFinite(resources.peak_rss_bytes) ? (resources.peak_rss_bytes/1048576).toFixed(1) : '—'} MiB`));
    for(const error of progress.input_errors || []) $('job-detail-content').append(node('p',
      `${error.name || '输入文件'}：${error.message || errors[error.error_code] || error.error_code}`));
  }
  if(job.error_code) $('job-detail-content').append(node('p',errors[job.error_code] || `任务信息：${job.error_code}`));
  if(detail.analysis_diagnostic?.resource_limit_kind === 'memory') {
    const diagnostic=detail.analysis_diagnostic;
    $('job-detail-content').append(node('p',`活动分析进程合计内存 ${(diagnostic.memory_observed_bytes/1073741824).toFixed(1)} GiB，超过服务预算 ${(diagnostic.memory_budget_bytes/1073741824).toFixed(1)} GiB。`));
  }
  if(detail.analysis_diagnostic?.resource_limit_kind === 'wall_time') {
    const diagnostic=detail.analysis_diagnostic;
    $('job-detail-content').append(node('p',`任务已运行 ${Math.round(diagnostic.time_observed_seconds)} 秒，超过配置的整体运行时限 ${diagnostic.time_budget_seconds} 秒。`));
  }
  if(job.status === 'completed') $('job-detail-content').append(node('p','本轮执行结束；是否充分检查须看报告中的证据、覆盖与预算限制，未知不等于正常或已排除。'));
  if(job.cancel_requested && !['cancelled','completed','partial','failed'].includes(job.status)) $('job-detail-content').append(node('p','停止请求已保存，等待后台确认进程退出。'));
  if(detail.analysis_diagnostic?.analysis_error_code && !job.error_code) $('job-detail-content').append(node('p',errors[detail.analysis_diagnostic.analysis_error_code] || '部分分析未完成。'));
  if(detail.analysis_diagnostic?.analysis_coverage) $('job-detail-content').append(node('pre',JSON.stringify(detail.analysis_diagnostic.analysis_coverage,null,2)));
  if (detail.coverage) $('job-detail-content').append(node('pre',JSON.stringify(detail.coverage,null,2)));
  if (job.status === 'partial') $('job-detail-content').append(node('p','部分来源未完成；已生成的结果不代表全部输入已检查。'));
  if (job.status === 'recovery_required') $('job-detail-content').append(node('p','任务失联，等待明确恢复。恢复沿用原任务和预算；重新分析会建立新任务。'));
  if((detail.attempts || []).length) {
    $('job-detail-content').append(node('h3','执行尝试（最新在前）'));
    for(const attempt of detail.attempts) $('job-detail-content').append(node('p',`第 ${attempt.number} 次 · ${labels[attempt.status] || attempt.status} · ${phases[attempt.phase] || attempt.phase || '未知阶段'} · ${new Date(attempt.started*1000).toLocaleString('zh-CN')}${attempt.finished ? ' → ' + new Date(attempt.finished*1000).toLocaleString('zh-CN') : ''}${attempt.reason ? ' · ' + attempt.reason : ''}`));
    if(detail.attempts_truncated) $('job-detail-content').append(node('p','仅显示最近 20 次执行尝试。'));
  }
  $('artifact-list').replaceChildren();
  for (const artifact of rows(artifacts,'artifacts')) {
    if(artifact.name==='result.json' || (job.analysis_kind==='startup' && artifact.name==='analysis.json')) continue;
    const row = node('p'); row.append(node('span',artifact.name + ' '));
    if (artifact.media_type === 'text/html' && (artifact.allowed_actions || []).includes('online')) row.append(button('在线阅读',() => openReport(artifact,id,job.project_id)));
    if ((artifact.allowed_actions || []).includes('download')) {const link = node('a','下载'); link.href = API + `/artifacts/${encodeURIComponent(artifact.id)}/download`; link.setAttribute('download',''); row.append(link);}
    $('artifact-list').append(row);
  }
  if (!rows(artifacts,'artifacts').length) $('artifact-list').append(node('p','暂无已发布产物；失败或取消的任务可能没有报告。证据不足的已完成分析仍可报告其缺口。'));
  return job;
}
let reportBridge = null;
function openReport(artifact, jobId, projectId) {
  const loadId = randomId(); reportBridge = {loadId,jobId,artifactId:artifact.id,projectId};
  $('report-title').textContent = artifact.name; $('evidence-status').textContent = '证据定位仅限服务登记项；未登记时提供摘要或下载，不自动打开查看器。';
  $('report-frame').src = API + `/artifacts/${encodeURIComponent(artifact.id)}/online?load_id=${encodeURIComponent(loadId)}`;
  $('report-dialog').showModal();
}
window.addEventListener('message',event => {
  if (!reportBridge || !$('report-dialog').open || event.source !== $('report-frame').contentWindow || event.origin !== 'null') return;
  const data = event.data;
  if (!data || data.type !== 'perfsage.evidence' || data.load_id !== reportBridge.loadId || typeof data.evidence_id !== 'string') return;
  // The host resolves registered evidence; it never opens a report-supplied URL.
  document.dispatchEvent(new CustomEvent('workbench-evidence',{detail:{...reportBridge,evidenceId:data.evidence_id}}));
});
document.addEventListener('workbench-evidence',event => guarded(async () => {
  const reference = event.detail;
  const evidence = await request(`/jobs/${encodeURIComponent(reference.jobId)}/evidence/${encodeURIComponent(reference.evidenceId)}`);
  if (reportBridge?.loadId !== reference.loadId) return;
  $('evidence-status').replaceChildren(node('pre',JSON.stringify(evidence.summary || evidence,null,2)));
  if ((evidence.allowed_actions || []).includes('download') && typeof evidence.asset_id === 'string' && evidence.asset_id) {
    const link = node('a','下载该证据的原始 Trace');
    link.href = API + `/projects/${encodeURIComponent(reference.projectId)}/assets/${encodeURIComponent(evidence.asset_id)}/download`;
    link.setAttribute('download',''); $('evidence-status').append(link);
  }
}));
function showPassword() {$('workspace').hidden = true; $('password-panel').hidden = false; $('password-current').focus();}
async function loadUsers() {const users = rows(await request('/admin/users'),'users'); $('users-list').replaceChildren(); for(const user of users) $('users-list').append(node('p',`${user.username} · ${user.enabled ? '有效' : '已禁用'} · ${user.id}`));}
async function loadCodraxSlots(generation = state.generation) {
  try {
    const result = await request('/codrax/slots');
    if(generation !== state.generation) return;
    const slots = result.items || [], statuses = {busy:'分析运行占用',idle:'工作台空闲',unknown:'占用状态未知',disabled:'未启用',unavailable:'不可用'};
    $('codrax-slots').replaceChildren();
    $('codrax-summary').textContent = !result.configuration_complete ? '部分配置无法读取，槽位信息可能不完整。' : !slots.length ? '当前未发现或配置 Codrax 槽位。' : `${slots.length} 个槽位 · ${slots.filter(x => x.status === 'busy').length} 个由分析任务占用 · 更新于 ${new Date(result.checked_at*1000).toLocaleTimeString('zh-CN')}`;
    for(const slot of slots) {
      const status = slot.status === 'discovered' ? `已发现，未接入分析 · ${{running:'正在独立运行',idle:'当前无运行进程',unknown:'运行状态未知'}[slot.runtime_status] || '运行状态未知'}` : statuses[slot.status] || '占用状态未知';
      const visual = slot.status === 'discovered' ? (slot.runtime_status === 'running' ? 'busy' : slot.runtime_status === 'idle' ? 'idle' : 'unknown') : Object.hasOwnProperty.call(statuses,slot.status) ? slot.status : 'unknown';
      const row = node('div',undefined,`slot-item slot-${visual}`); row.title = `${slot.name}：${status}`; row.tabIndex = 0; row.setAttribute('aria-label',row.title);
      const meter = node('span',undefined,'slot-meter'); meter.setAttribute('aria-hidden','true');
      meter.append(node('span',undefined,'slot-block'));
        row.append(node('strong',slot.name),meter);
        const variant = agentIconVariant(slot);
        const icon = node('span',undefined,`codrax-icon robot-color-${variant % 5} robot-expression-${variant % 5} robot-detail-${Math.floor(variant / 5)}`); icon.setAttribute('aria-hidden','true');
        const head = node('span',undefined,'robot-head'), face = node('span',undefined,'robot-face');
        face.append(node('span',undefined,'robot-smile')); head.append(face);
        const body = node('span',undefined,'robot-body'); body.append(node('span',undefined,'robot-core'));
        icon.append(head,body); row.append(icon);
        row.append(node('p',{busy:'正在运行',idle:'空闲',unknown:'状态未知',disabled:'未启用',unavailable:'不可用'}[visual],'slot-state'));
        if(slot.concurrency_per_run) row.append(node('p',`运行调用 ${slot.running_calls ?? '未知'} · 每任务并发 ${slot.concurrency_per_run}`,'slot-count'));
        const performance = slot.performance;
        const rate = performance?.throughput_per_minute;
        row.append(node('p',speedLabel(rate)+(performance?.source === 'last_run' ? '（最近一次）' : ''),'slot-speed'));
        if(performance) row.append(node('p',`本轮完成 ${performance.successful} 次 · 失败 ${performance.failed} 次`,'slot-count'));
      for(const id of slot.job_ids || []) {const action = button('查看任务',async () => {tab('jobs');await showJob(id);});action.title = id;row.append(action);}
      $('codrax-slots').append(row);
    }
  } catch(error) {if(generation === state.generation) {
      const message = '槽位状态读取失败，无法确认是否占用。';$('codrax-summary').textContent = message;
      const row = node('div',undefined,'slot-item slot-unknown');row.title = message;row.tabIndex = 0;row.setAttribute('aria-label',message);
      const meter = node('span',undefined,'slot-meter');meter.setAttribute('aria-hidden','true');meter.append(node('span',undefined,'slot-block'));row.append(meter);$('codrax-slots').replaceChildren(row);
      row.append(node('p','状态未知','slot-state'),node('p','分析速度 暂无数据','slot-speed'));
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
    ? `分析速度 ${rate.toFixed(1)} 次/分钟` : '分析速度 1.0 次/分钟（默认参考）';
}
function assistantMessage(text, user = false) {
  const log = $('assistant-messages');
  const message = node('div',text,user ? 'assistant-question' : 'assistant-answer');log.append(message);
  while(log.children.length > 30) log.firstElementChild.remove();
  log.scrollTop = log.scrollHeight; return message;
}
function openAssistant(open) {
  $('assistant-panel').hidden = !open; $('assistant-toggle').setAttribute('aria-expanded',String(open));
  if(open) $('assistant-input').focus(); else $('assistant-toggle').focus();
}
async function applyAssistantPlan(plan, generation) {
  if(generation !== state.generation || !state.user) return;
  const {action,status = '',query = '',job_id = ''} = plan;
  if(action==='chat') {assistantMessage(plan.reply);return;}
  if(['reports','download','evidence'].includes(action)) {
    tab('jobs');const job=await showJob(job_id);
    if(generation !== state.generation) return;
    if(action === 'evidence') {
      const id = plan.parameters?.evidence_id;
      if(!id) {assistantMessage('请提供该任务中已登记的证据 ID。');return;}
      const evidence = await request(`/jobs/${encodeURIComponent(job_id)}/evidence/${encodeURIComponent(id)}`);
      if(generation === state.generation) {
        const answer=assistantMessage(JSON.stringify(evidence.summary || evidence,null,2));
        if((evidence.allowed_actions || []).includes('download') && evidence.asset_id) {const link=node('a','下载该证据的原始 Trace');link.href=API+`/projects/${encodeURIComponent(job.project_id)}/assets/${encodeURIComponent(evidence.asset_id)}/download`;link.setAttribute('download','');answer.append(link);}
      }return;
    }
    const artifacts = rows(await request(`/jobs/${encodeURIComponent(job_id)}/artifacts`),'artifacts');
    if(generation !== state.generation) return;
    const answer = assistantMessage(artifacts.length ? '该任务已发布的输出文件如下，请选择下载或在线阅读。' : '该任务暂无已发布报告或输出文件。');
    for(const artifact of artifacts) {
      const row = node('p',artifact.name+' ');
      if((artifact.allowed_actions || []).includes('download')) {const link=node('a','下载');link.href=API+`/artifacts/${encodeURIComponent(artifact.id)}/download`;link.setAttribute('download','');row.append(link);}
      if(action === 'reports' && artifact.media_type === 'text/html' && (artifact.allowed_actions || []).includes('online')) row.append(button('在线阅读',() => openReport(artifact,job_id,job.project_id)));
      answer.append(row);
    }return;
  }
  if(['cancel','resume','rerun','job'].includes(action)) {
    const detail = await request(`/jobs/${encodeURIComponent(job_id)}`);
    if(generation !== state.generation) return;
    const job = detail.job || detail;
    tab('jobs');
    if(action === 'job') {await showJob(job.id);assistantMessage('已打开任务详情，报告下载入口在“报告与输出文件”中。');return;}
    const message = assistantMessage(`任务 ${job.id} 当前${jobStatus(job)}。${action === 'rerun' ? '重新分析会创建新任务。' : ''}`);
    if(!(job.allowed_actions || []).includes(action)) {message.append(node('p','当前状态不支持该操作，请刷新任务详情。'));return;}
    message.append(node('p','点击下方按钮执行；服务会再次检查任务状态。'),jobActions(job,action));return;
  }
  if(action === 'jobs') {
    state.assistantJobScope = plan.period || plan.kind ? {period:plan.period || '',kind:plan.kind || '',time_basis:plan.time_basis || 'created'} : null;
    tab('jobs');$('job-search').value = query;$('job-status-filter').value = status;
    state.jobQueryRevision = (state.jobQueryRevision || 0)+1;state.jobCursor = null;await loadJobs();
    if(generation === state.generation) {
      const periods = {today:'今天',today_morning:'今天上午（北京时间 00:00–12:00）',yesterday:'昨天',yesterday_morning:'昨天上午（北京时间 00:00–12:00）'};
      const scopeText = state.assistantJobScope ? `${periods[plan.period] || ''}${plan.time_basis === 'started' ? '开始执行的' : '提交的'}${plan.kind === 'analysis' ? '分析任务' : '任务'}：` : '';
      const message = assistantMessage(`${scopeText}已筛选任务，当前加载 ${state.jobs.length} 条匹配记录。可从列表直接下载已发布的报告。`);
      if(state.assistantJobScope) message.append(button('清除时间和类型筛选',async () => {state.assistantJobScope=null;state.jobQueryRevision=(state.jobQueryRevision || 0)+1;state.jobCursor=null;await loadJobs();}));
    }return;
  }
  if(action === 'agents') {tab('codrax');await loadCodraxSlots();if(generation === state.generation) assistantMessage('已打开 Agent监控，状态与速度会自动更新。');return;}
  if(action === 'analysis' || action === 'submit_analysis') {
    tab('analysis');await fillAssistantAnalysis(plan.parameters || {});
    if(generation !== state.generation) return;
    if(action === 'submit_analysis') {
      let draft;try {draft=analysisDraft();}catch(error) {assistantMessage(error.message);return;}
      const answer=assistantMessage('请确认以下分析配置，点击按钮后才会提交后台任务。');answer.append(node('pre',JSON.stringify(draft,null,2)));
      assistantConfirm(answer,'确认提交分析',generation,() => {if($('analysis-form').dataset.busy) throw new Error('分析表单正在提交，请等待结果。');if(JSON.stringify(analysisDraft()) !== JSON.stringify(draft)) throw new Error('分析表单已改变，请重新确认。');return submitAnalysis();});
    } else assistantMessage('已打开分析表单。请确认目标数据、基线数据、平台、分析类型和故障识别方式后提交。');return;
  }
  if(action === 'import_directory') {
    await fillAssistantDirectory(plan.parameters || {});if(generation !== state.generation) return;
    const draft=directoryDraft(), answer=assistantMessage('确认从登记目录导入以下数据：');answer.append(node('pre',JSON.stringify(draft,null,2)));
    assistantConfirm(answer,'确认导入',generation,() => {if($('directory-form').dataset.busy) throw new Error('目录表单正在提交，请等待结果。');if(JSON.stringify(directoryDraft()) !== JSON.stringify(draft)) throw new Error('目录表单已改变，请重新确认。');return submitDirectory();});return;
  }
  if(['upload','directory','version'].includes(action)) {
    tab('datasets');$('source-select').value = action;$('source-select').dispatchEvent(new Event('change'));
    if(action === 'directory') await fillAssistantDirectory(plan.parameters || {});
    if(action === 'upload') {if(plan.parameters?.side) $('upload-side').value=plan.parameters.side;if(plan.parameters?.kind) {if(!['trace','windows'].includes(plan.parameters.kind)) throw new Error('当前上传入口仅支持 Trace / ZIP 和 Excel 时间窗。');$('upload-kind').value=plan.parameters.kind;}}
    assistantMessage(action === 'version' ? '已打开按版本获取。请逐组选择产品、版本和文件，下载并准备成功后提交分析。' : '已打开数据接入，请选择文件或确认登记目录内的相对路径。');return;
  }
  if(action === 'datasets' || action === 'more_datasets') {tab('datasets');await loadDatasets(action === 'more_datasets');if(generation !== state.generation) return;const answer=assistantMessage(`当前加载 ${state.datasets.length} 个数据集。`);for(const data of state.datasets) answer.append(node('p',`${data.id} · ${labels[data.status] || data.status} · ${(data.assets || []).map(x=>x.name).join('、')}`));return;}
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
    for(const value of values || []) answer.append(node('p',`${value.name || value.label || value.id} · ${value.id}`));
    if(!values?.length) answer.append(node('p','当前没有可用项。'));return;
  }
  if(action === 'more_jobs') {tab('jobs');if(!state.jobCursor) {assistantMessage('当前筛选范围没有更多任务。');return;}await loadJobs(true);if(generation === state.generation) assistantMessage(`当前加载 ${state.jobs.length} 条任务。`);return;}
  if(action === 'resources' || action === 'accounts') {await loadUsers();if(generation !== state.generation) return;$('users-dialog').showModal();await loadResources();if(generation !== state.generation) return;assistantMessage(action === 'resources' ? '已打开服务状态与活动任务。' : '已打开账号管理，请在表单中完成账号操作；不要在对话中发送密码。');if(action === 'resources') {const resources=await request('/admin/resources');if(generation === state.generation) assistantMessage(JSON.stringify({limits:resources.limits,jobs:resources.jobs},null,2));}return;}
  if(action === 'audit') {const value=await request('/admin/audit?limit=20');if(generation !== state.generation) return;const answer=assistantMessage('最近 20 条操作记录：');for(const item of value.items || []) answer.append(node('p',`${new Date(item.created*1000).toLocaleString('zh-CN')} · ${item.actor || '系统'} · ${item.action} · ${item.object_id || ''}`));if(!value.items?.length) answer.append(node('p','暂无操作记录。'));return;}
  if(action === 'password') {showPassword();assistantMessage('已打开修改密码表单，请在表单中输入密码。');return;}
  if(action === 'reset_account' || action === 'disable_account') {
    const id=plan.parameters?.account_id;
    if(!id) {assistantMessage('请提供账号 ID 或明确用户名，先查询账号管理可查看可用账号。');return;}
    const users=rows(await request('/admin/users'),'users');if(generation !== state.generation) return;
    const account=users.find(x=>x.id===id);if(!account) throw new Error('指定账号不存在。');
    const answer=assistantMessage(action === 'disable_account' ? `确认禁用 ${account.username}（${id}）？其会话将失效，后台任务会请求取消。` : `重置 ${account.username}（${id}）的密码。请在下方密码框填写，不会发送给对话模型。`);
    if(action === 'disable_account') assistantConfirm(answer,'确认禁用账号',generation,async () => {await request(`/admin/users/${encodeURIComponent(id)}/disable`,{method:'POST',body:{}});if(id===state.user?.id) signedOut();});
    else {
      const label=node('label','新密码'), input=node('input');input.type='password';input.autocomplete='new-password';input.minLength=12;input.maxLength=1024;label.append(input);answer.append(label);
      assistantConfirm(answer,'确认重置密码',generation,async () => {if(input.value.length<12) throw new Error('密码至少 12 个字符。');await request(`/admin/users/${encodeURIComponent(id)}/reset`,{method:'POST',body:{password:input.value}});input.value='';if(id===state.user?.id) signedOut();});
    }return;
  }
  if(action === 'account') {assistantMessage(`当前登录账号：${state.user.username || state.user.id} · ${state.user.id}`);return;}
  if(action === 'logout') {const answer=assistantMessage('退出后需要重新登录，后台任务继续执行。');assistantConfirm(answer,'确认退出登录',generation,async () => {await request('/logout',{method:'POST',body:{}});signedOut();});return;}
  if(action === 'refresh') {await Promise.all([loadJobs(),loadDatasets(),loadCodraxSlots()]);if(generation === state.generation) assistantMessage('任务、数据和 Agent 状态已刷新。');return;}
  if(action === 'model_info') return;
  assistantMessage(plan.target_required ? '请提供任务 ID，或先打开任务详情后明确说“这个任务”。多个结果请先查询并选择。' : '支持任务查询、详情、报告与证据、终止/恢复/重跑、数据接入、分析表单填写与提交确认、Agent、服务状态、操作记录和账号入口。修改任务需先明确目标；历史只使用你显式选择的 ID。');
}
function assistantConfirm(answer,label,generation,action) {
  const control=node('button',label);control.type='button';control.addEventListener('click',async () => {
    if(control.disabled) return;control.disabled=true;
    try {if(generation !== state.generation || !state.user) throw new Error('登录状态已改变，请重新发起操作。');await action();if(generation === state.generation) assistantMessage('操作已提交，实际结果请查看工作台状态。');}
    catch(error) {if(generation === state.generation) {assistantMessage(error.message);control.disabled=false;}}
  });answer.append(control);
}
async function fillAssistantAnalysis(parameters) {
  const generation=state.generation;
  if(parameters.dataset_ids) {
    await loadAssistantDatasets(parameters.dataset_ids);const wanted=new Set(parameters.dataset_ids);
    if(generation !== state.generation || !state.user) throw new Error('登录状态已改变。');
    const inputs=[...$('dataset-selection').querySelectorAll('input')];
    if([...wanted].some(id=>!inputs.some(input=>input.value===id))) throw new Error('指定数据未准备完成或不在当前加载范围，请先选择数据。');
    for(const input of inputs) input.checked=wanted.has(input.value);updateProfiles();
  }
  if(parameters.profile_id) {if(![...$('profile-select').options].some(x=>x.value===parameters.profile_id)) throw new Error('分析配置不适用于所选数据。');$('profile-select').value=parameters.profile_id;}
  if(parameters.analysis_kind) { const hasExcel=updateAnalysisRanges(); if(!['trace','fence-gap','startup'].includes(parameters.analysis_kind)) throw new Error('请选择丢帧分析或应用启动分析。'); if(parameters.analysis_kind==='fence-gap' && !hasExcel) throw new Error('时间窗分析需要先选择 Excel 数据。'); $('kind-select').value=parameters.analysis_kind==='startup' ? 'startup' : 'trace';updateAnalysisRanges(); }
  if(parameters.mode) { if(!['frame_duration','present_fence','jank_event_sync','frame_interval'].includes(parameters.mode)) throw new Error('当前控制台不提供此故障识别方式，请选择帧耗时、Fence、雷达或帧间隔。'); $('mode-select').value=parameters.mode; }
  if(parameters.history_ids) $('history-input').value=parameters.history_ids.join('\n');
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
  if(parameters.side) $('directory-side').value=parameters.side;
}
async function sendAssistant(message, shortcut) {
  if(!state.user || $('assistant-form').dataset.busy) return;
  openAssistant(true); assistantMessage(message,true);
  const generation = state.generation;
  await busy($('assistant-form'),async () => {
    try {
      if(shortcut) {await applyAssistantPlan(shortcut,generation);return;}
      const result = await request('/assistant/plan',{method:'POST',body:{message,history:state.assistantHistory || [],profile_id:$('profile-select').value,...(state.selectedJob ? {selected_job_id:state.selectedJob} : {})}});
      if(generation !== state.generation) return;
      state.assistantHistory=[...(state.assistantHistory || []),{role:'user',content:message},
        {role:'assistant',content:result.plan?.action==='chat'?result.plan.reply:`已返回操作建议：${result.plan?.action || 'help'}`}].slice(-6);
      if(result.message) assistantMessage(result.message);
      if(result.plan) await applyAssistantPlan(result.plan,generation);
    } catch(error) {if(generation === state.generation) assistantMessage(error.message);}
  });
}
$('assistant-toggle').addEventListener('click',() => openAssistant($('assistant-panel').hidden));
$('assistant-close').addEventListener('click',() => openAssistant(false));
$('assistant-panel').addEventListener('keydown',event => {if(event.key === 'Escape') openAssistant(false);});
$('assistant-form').addEventListener('submit',event => {event.preventDefault();const message = $('assistant-input').value.trim();if(message) {$('assistant-input').value = '';sendAssistant(message);}});
const assistantShortcuts = {'查看正在运行的任务':{action:'jobs',status:'running'},'查看 Agent 状态':{action:'agents'},'新建分析':{action:'analysis'}};
document.querySelectorAll('[data-assistant]').forEach(item => item.addEventListener('click',() => sendAssistant(item.dataset.assistant,assistantShortcuts[item.dataset.assistant])));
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
$('login-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {const session = await request('/login',{method:'POST',body:{username:$('login-username').value,password:$('login-password').value}}); $('login-password').value = ''; await enter(session);}));});
$('register-open').addEventListener('click',() => {notice();registrationForm(true);});
$('login-open').addEventListener('click',() => {notice();registrationForm(false);});
$('register-form').addEventListener('submit',event => {event.preventDefault();guarded(() => busy(event.target,async () => {
  if($('register-password').value !== $('register-confirm').value) throw new Error('两次密码不一致。');
  const username=$('register-username').value;
  await request('/register',{method:'POST',body:{username,password:$('register-password').value}});
  $('login-username').value=username;registrationForm(false);notice('注册成功，请登录。');$('login-password').focus();
}));});
$('logout').addEventListener('click',() => guarded(async () => {await request('/logout',{method:'POST',body:{}}); signedOut();}));
$('account-id').addEventListener('click',() => notice(`你的公开账号 ID：${state.user.id}\n可以将此 ID 提供给项目管理员加入项目。`));
$('password-open').addEventListener('click',showPassword);
$('password-back').addEventListener('click',() => guarded(() => enter({user:state.user,csrf:state.csrf})));
$('password-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {await request('/password',{method:'POST',body:{current_password:$('password-current').value,new_password:$('password-new').value}}); $('password-current').value = ''; $('password-new').value = ''; signedOut(); notice('密码已修改，请重新登录。');}));});
$('job-detail-close').addEventListener('click',() => {state.selectedJob = null;state.detailRevision += 1;$('job-detail').hidden = true;});
let searchTimer;
function filterJobs() {state.jobQueryRevision = (state.jobQueryRevision || 0)+1;state.jobCursor = null;guarded(() => loadJobs());}
$('job-search').addEventListener('input',() => {clearTimeout(searchTimer);searchTimer = setTimeout(filterJobs,300);});
$('job-status-filter').addEventListener('change',filterJobs);
$('new-analysis').addEventListener('click',() => tab('analysis'));
$('import-data').addEventListener('click',() => tab('datasets'));
$('refresh').addEventListener('click',() => guarded(() => enter({user:state.user,csrf:state.csrf})));
document.querySelectorAll('[data-tab]').forEach(x => x.addEventListener('click',() => tab(x.dataset.tab)));
document.querySelectorAll('[data-close]').forEach(x => x.addEventListener('click',() => $(x.dataset.close).close()));
$('report-dialog').addEventListener('close',() => {reportBridge = null; $('report-frame').removeAttribute('src');});
$('datasets-more').addEventListener('click',() => guarded(() => loadDatasets(true)));
$('jobs-more').addEventListener('click',() => guarded(() => loadJobs(true)));
Object.assign(errors,{
  excel_selected_as_trace:'Excel 文件不能按 Trace / ZIP 上传，请将类型改为“Excel 时间窗”。',
  non_excel_selected_as_windows:'当前类型为“Excel 时间窗”，仅支持 .xlsx；Trace 或 ZIP 请将类型改为“Trace / ZIP”。'
});
$('upload-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {
  const files = [...$('upload-files').files]; const projectId = state.project.id; const generation = state.generation;
  for(const file of files) if(file.size > state.inputLimits.max_upload_bytes) throw new Error(`${file.name} 超出单文件上限 ${(state.inputLimits.max_upload_bytes/1048576).toFixed(0)} MiB，尚未上传。`);
  const side = $('upload-side').value, kind = $('upload-kind').value;
  if(!['trace','windows'].includes(kind)) throw new Error('请选择 Trace / ZIP 或 Excel 时间窗。');
  if(kind==='trace' && files.some(file=>/\.xlsx?$/i.test(file.name))) throw new Error('Excel 文件不能按 Trace / ZIP 上传，请将类型改为“Excel 时间窗”。');
  if(kind==='windows' && files.some(file=>!/\.xlsx$/i.test(file.name))) throw new Error('当前类型为“Excel 时间窗”，仅支持 .xlsx；Trace 或 ZIP 请将类型改为“Trace / ZIP”。');
  $('upload-progress').hidden = false; $('upload-progress').max = files.length; $('upload-progress').value = 0;
  try {for (const [index,file] of files.entries()) {if(generation !== state.generation) throw new Error('项目已切换，后续文件尚未上传。');
    $('upload-status').textContent = `正在上传 ${index+1}/${files.length}：${file.name}（进度按完成文件计）`;
    const admitted=await request(`/projects/${encodeURIComponent(projectId)}/uploads?` + new URLSearchParams({name:file.name,side,kind}),{method:'POST',body:file,headers:{'Content-Type':'application/octet-stream'}});
    if(!state.recentDatasetIds) state.recentDatasetIds=new Set();state.recentDatasetIds.add(admitted.id);
    $('upload-progress').value = index+1; await loadDatasets();}
    $('upload-status').textContent = `${files.length} 个文件上传完成，准备状态请查看数据集和任务中心。`; $('upload-files').value = '';
  } finally {$('upload-progress').hidden = true;}
}));});
  $('source-select').addEventListener('change',() => {
    const source = $('source-select').value;
    $('upload-form').hidden = source !== 'upload';
    $('directory-form').hidden = source !== 'directory';
    $('version-source').hidden = source !== 'version';
  });
let directoryBrowseRevision=0;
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
  return {projectId:root.project_id || state.project.id,sources:[{root_id:root.id,relative_path:$('relative-path').value,side:$('directory-side').value,kind:'trace'}]};
}
async function submitDirectory() {
  return busy($('directory-form'),async () => {const draft=directoryDraft();const admitted=await request(`/projects/${encodeURIComponent(draft.projectId)}/datasets`,{method:'POST',body:{sources:draft.sources}});if(!state.recentDatasetIds) state.recentDatasetIds=new Set();state.recentDatasetIds.add(admitted.id);await loadDatasets();await loadJobs();});
}
$('directory-form').addEventListener('submit',event => {event.preventDefault();guarded(submitDirectory);});
function analysisDraft() {
  const hasExcel=updateAnalysisRanges();
  if (!capability('analyze')) throw new Error('请重新登录后提交分析。');
  const dataset_ids = [...$('dataset-selection').querySelectorAll('input:checked')].map(x => x.value);
  if(!dataset_ids.length) throw new Error('请选择至少一个准备完成的数据集。');
  const kind=$('kind-select').value==='startup' ? 'startup' : hasExcel ? 'fence-gap' : 'trace';
  const payload = {dataset_ids,profile_id:$('profile-select').value,kind,windows:[],history_ids:$('history-input').value.split('\n').map(x => x.trim()).filter(Boolean)};
  if(kind!=='startup') payload.mode=$('mode-select').value;
  payload.frame_platform=$('platform-select').value || 'all';
  if(!payload.profile_id) throw new Error('尚无可用分析配置。');
  if(kind!=='startup' && !['frame_duration','present_fence','jank_event_sync','frame_interval'].includes(payload.mode)) throw new Error('请选择帧耗时、Fence、雷达或帧间隔。');
  return {projectId:submissionProject(),...payload};
}
async function submitAnalysis() {
  return busy($('analysis-form'),async () => {
  const {projectId,...payload}=analysisDraft();
  const digest = JSON.stringify({projectId,...payload});
  if(state.pending?.digest !== digest) state.pending = {digest,key:randomId()};
  await request(`/projects/${encodeURIComponent(projectId)}/jobs`,{method:'POST',body:{...payload,request_key:state.pending.key}});
  await loadJobs(); tab('jobs'); notice('任务已接受；相同表单重复提交沿用同一请求。要独立重跑，请使用任务的“重新分析”。');
  });
}
$('analysis-form').addEventListener('submit',event => {event.preventDefault();guarded(submitAnalysis);});
$('project-open').addEventListener('click',() => guarded(async () => {$('project-dialog').showModal();}));
$('project-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {await request('/projects',{method:'POST',body:{name:$('project-name').value}}); $('project-dialog').close(); await enter({user:state.user,csrf:state.csrf});}));});
$('users-open').addEventListener('click',() => guarded(async () => {await loadUsers(); $('users-dialog').showModal(); await loadResources();}));
$('resources-refresh').addEventListener('click',() => guarded(loadResources));
$('user-form').addEventListener('submit',event => {event.preventDefault(); guarded(() => busy(event.target,async () => {await request('/admin/users',{method:'POST',body:{username:$('user-name').value,password:$('user-password').value}}); $('user-password').value = ''; $('user-name').value = ''; await loadUsers();}));});
async function poll() {
  let delay = document.hidden ? 15000 : 4000;
  if(releaseChanged) return;
  if((bootstrapPending || state.user) && !state.polling) {
    state.polling = true;
    try {
      // Probe once before concurrent reads during deployment recovery.
      const status=await request('/status');
      if(status.status!=='ok') throw serviceError('invalid_response','服务状态响应无效，请检查服务日志。');
      if(bootstrapPending) {
        const session=await request('/bootstrap');
        if(session.user) await enter(session);
        bootstrapPending=false;
      }
      if(state.user && state.project && !state.user.must_change) {
        await readBatch([loadJobs(false,state.generation,true),loadDatasets(false,state.generation,true),loadCodraxSlots(),loadVersionCapacity()]);
        if(state.selectedJob) await showJob(state.selectedJob);
        $('poll-status').textContent = `更新于 ${new Date().toLocaleTimeString('zh-CN')}`;
      }
      if(disconnected) {notice('服务已恢复。');disconnected=false;}
    }
    catch(error) {delay = 30000; disconnected=true; $('poll-status').textContent=error.code==='release_changed'?'服务已更新，请刷新页面':'更新暂停，等待服务恢复'; notice(error.message);}
    finally {state.polling = false;}
  }
  if(!releaseChanged) setTimeout(poll,delay);
}
poll();
