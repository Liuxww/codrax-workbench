// Execute the real UI handlers against a small DOM/transport double. This
// covers request races and polling; it is not a browser layout/upload test.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Element {
  constructor(tag='div') {this.tag=tag;this.children=[];this.listeners={};this.dataset={};this.value='';this.disabled=false;this.hidden=false;this.attrs={};}
  append(...items) {this.children.push(...items);}
  replaceChildren(...items) {this.children=items;}
  addEventListener(type,fn) {this.listeners[type]=fn;}
  setAttribute(key,value) {this.attrs[key]=value;}
  removeAttribute(key) {delete this.attrs[key];}
  querySelectorAll(selector) {const inputs=this.children.flatMap(x=>[...(x.tag==='input'?[x]:[]),...x.querySelectorAll('input')]);return selector==='input:checked' ? inputs.filter(x=>x.checked) : selector==='input' ? inputs : this.children.filter(x=>x.tag==='button');}
  close() {this.open=false;}
  showModal() {this.open=true;}
  dispatchEvent(event) {if(this.listeners[event.type]) this.listeners[event.type](event);}
  focus() {}
}
const nodes=new Map();
const get=id=>{if(!nodes.has(id)) nodes.set(id,new Element());return nodes.get(id);};
const calls=[];
let route=async path=>path==='/bootstrap' ? {body:{user:null,csrf:''}} : {body:{items:[]}};
let healthResult={body:{status:'ok'}}, serverRelease=null;
let uuid=0;
const context=vm.createContext({console,Blob,URLSearchParams,Date,Map,Set,JSON,Promise,Number,Error,Event:class {constructor(type){this.type=type;}},
  crypto:{randomUUID:()=>`key-${++uuid}`},setTimeout:()=>{},clearTimeout:()=>{},
  document:{hidden:false,querySelector:()=>({content:'old-release'}),getElementById:get,createElement:tag=>new Element(tag),querySelectorAll:()=>[],addEventListener:()=>{}},
  window:{addEventListener:()=>{}},
  fetch:async(url,options)=>{const path=url.replace('/api/workbench/v1','');calls.push({path,...options});const result=path==='/status'?healthResult:await route(path,options);return {ok:(result.status||200)<400,status:result.status||200,headers:{get:()=>serverRelease},json:async()=>{if(result.invalidJson)throw Error('invalid JSON');return result.body||{};}};}});
const run=code=>vm.runInContext(code,context);
const text=element=>[element.textContent||'',...element.children.map(text)].join(' ');
async function main() {
  const css=fs.readFileSync(require('node:path').join(require('node:path').dirname(process.argv[2]),'style.css'),'utf8');
  assert.match(css,/\.task-progress\{[^}]*min-width:0;[^}]*max-width:100%;[^}]*overflow-wrap:anywhere/);
  assert.match(css,/\.runs-table th:nth-child\(1\)\{width:180px\}/);
  run(fs.readFileSync(process.argv[2],'utf8'));await new Promise(resolve=>setImmediate(resolve));
  const changed=run("jobActions({id:'old',kind:'analysis',error_code:'analysis_engine_changed',allowed_actions:['resume','rerun']})");
  assert(!text(changed).includes('分析引擎已变更'));
  const resumeChanged=changed.children.find(item=>item.tag==='button' && item.textContent==='恢复原任务');
  assert(resumeChanged);
  const beforeResume=calls.length;
  resumeChanged.listeners.click();await new Promise(resolve=>setImmediate(resolve));
  assert.match(get('notice').textContent,/分析引擎已变更.*重新提交分析任务/);
  assert.equal(calls.length,beforeResume); // Message only; incompatible recovery is not submitted.
  assert(changed.children.some(item=>item.tag==='button' && item.textContent==='重新分析（新任务）'));
  assert(!text(run("progressNode({error_code:'analysis_engine_changed',status:'failed'})")).includes('不能恢复'));
  const variants=[];
  for(let number=1;number<=15;number++) {
    context.iconSlot={id:`slot-${number}`,name:`Codrax ${String(number).padStart(2,'0')}`};
    const variant=run('agentIconVariant(iconSlot)');variants.push(variant);
    assert.equal(run('agentIconVariant({...iconSlot,status:"busy"})'),variant);
    assert.equal(run('agentIconVariant({...iconSlot,status:"idle"})'),variant);
  }
  assert.equal(new Set(variants).size,15);
  get('register-open').listeners.click();assert.equal(get('register-form').hidden,false);assert.equal(get('login-form').hidden,true);
  get('register-username').value='new-user';get('register-password').value='synthetic-password';get('register-confirm').value='different';
  const submitRegistration=()=>get('register-form').listeners.submit({preventDefault(){},target:get('register-form')});
  submitRegistration();await new Promise(resolve=>setImmediate(resolve));
  assert(!calls.some(x=>x.path==='/register'));assert.match(get('notice').textContent,/两次密码不一致/);
  get('register-confirm').value='synthetic-password';
  route=async path=>({body:{user:{username:'new-user'}}});
  submitRegistration();submitRegistration();await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls.filter(x=>x.path==='/register').length,1);
  assert.equal(get('register-form').hidden,true);assert.equal(get('login-username').value,'new-user');assert.equal(get('register-password').value,'');
  assert.match(get('notice').textContent,/注册成功/);
  // HTTP private-IP contexts lack randomUUID; run every UI handler below with
  // only the cryptographically strong getRandomValues API available.
  context.crypto={getRandomValues:require('node:crypto').webcrypto.getRandomValues.bind(require('node:crypto').webcrypto)};
  const generated=run('randomId()');assert.match(generated,/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  assert.notEqual(generated,run('randomId()'));
  route=async path=>({body:path==='/workspace'?{id:'p',allowed_actions:['analyze']}:path==='/capabilities'?{}:{items:[]}});
  await run("enter({user:{id:'u',username:'synthetic'},csrf:'csrf'})");
  run("state.datasets=[{id:'registered-version',project_id:'p',status:'registered',download_on_analysis:true,sides:['target'],name:'Version'}];renderDatasets()");
  assert.equal(get('dataset-selection').children.length,1);
  await run("chooseDatasetForAnalysis('registered-version')");
  assert.equal(get('dataset-selection').querySelectorAll('input:checked')[0].value,'registered-version');
  run("state.datasets[0].download_on_analysis=false;renderDatasets();tab('jobs')");
  assert.equal(get('dataset-selection').querySelectorAll('input').length,0);
  run("state.profiles=[{id:'original-profile',name:'基础规则（无模型）'}];updateProfiles()");
  assert.equal(get('profile-select').children[0].textContent,'默认分析');assert.equal(get('profile-select').children[0].value,'original-profile');
  assert.equal(get('tab-jobs').hidden,false);assert.equal(get('tab-datasets').hidden,true);
  run("tab('codrax')");assert.equal(get('tab-codrax').hidden,false);assert.equal(get('tab-jobs').hidden,true);assert.equal(get('page-title').textContent,'Agent监控');run("tab('jobs')");assert.equal(get('tab-codrax').hidden,true);
  for(const source of ['directory','version','upload']) {
    get('source-select').value=source;get('source-select').listeners.change();
    assert.equal(get('upload-form').hidden,source!=='upload');assert.equal(get('directory-form').hidden,source!=='directory');assert.equal(get('version-source').hidden,source!=='version');
  }
  assert(calls.some(x=>x.path==='/jobs?limit=20'));assert(calls.some(x=>x.path==='/datasets?limit=20'));
  run("state.datasets=[{id:'data-new',name:'new-trace.sys',project_id:'p',status:'ready',created:1791500000,sides:['target'],assets:[]},{id:'data-old',name:'old-trace.sys',project_id:'p',status:'ready',sides:['baseline'],assets:[]},{id:'data-pending',name:'pending.sys',status:'preparing',assets:[]}];state.recentDatasetIds=new Set(['data-new']);renderDatasets()");
  assert.match(text(get('datasets-list')),/new-trace.sys/);assert.match(text(get('dataset-selection')),/new-trace.sys/);
  assert.match(text(get('dataset-selection')),/本次接入/);assert.match(text(get('dataset-selection')),/基线/);
  run("chooseDatasetForAnalysis('data-new')");
  assert.deepEqual(get('dataset-selection').querySelectorAll('input:checked').map(x=>x.value),['data-new']);
  assert.equal(get('tab-analysis').hidden,false);assert.throws(()=>run("chooseDatasetForAnalysis('data-pending')"),/尚未准备/);
  assert.equal(get('kind-select').children.length,2);
  run("state.datasets.push({id:'data-excel',name:'windows.xlsx',project_id:'p',status:'ready',has_excel_windows:true,assets:[]});renderDatasets();chooseDatasetForAnalysis('data-excel')");
  assert.equal(get('kind-select').children.length,2);
  get('profile-select').value='profile';get('mode-select').value='frame_duration';
  get('kind-select').value='trace';assert.equal(run('analysisDraft().kind'),'fence-gap');
  assert.deepEqual(JSON.parse(run('JSON.stringify(analysisDraft().windows)')),[]);
  get('kind-select').value='startup';assert.equal(run('analysisDraft().kind'),'startup');
  assert.equal(get('mode-field').hidden,true);assert.equal(get('mode-select').disabled,true);
  assert.equal(run('analysisDraft().mode'),undefined);assert.match(get('analysis-input-help').textContent,/时间窗启动分析/);
  await run("fillAssistantAnalysis({analysis_kind:'trace'})");assert.equal(run('analysisDraft().kind'),'fence-gap');
  get('kind-select').value='startup';run("chooseDatasetForAnalysis('data-new')");assert.equal(get('kind-select').value,'startup');assert.equal(get('kind-select').children.length,2);
  get('profile-select').value='profile';assert.equal(run('analysisDraft().kind'),'startup');
  assert.match(get('analysis-input-help').textContent,/雷达启动分析/);
  context.progressJob={status:'running',progress:{execution_progress:{stage:'parse',finished:3,total:10}}};
  const taskProgress=run('progressNode(progressJob)');assert.match(text(taskProgress),/3\/10 份 Trace/);
    assert.equal(taskProgress.children[1].tag,'progress');assert.equal(taskProgress.children[1].value,3);
    assert.match(text(run("progressNode({status:'running',progress:{execution_progress:{stage:'startup_discovery',finished:2,total:5,unit:'windows'}}})")),/识别启动窗口.*2\/5 个窗口/);
    assert.match(text(run("progressNode({status:'running',progress:{execution_progress:{stage:'startup',finished:0,total:5,unit:'startups'}}})")),/启动分析.*0\/5 次启动/);
  await run("fillAssistantAnalysis({analysis_kind:'startup'})");assert.equal(run('analysisDraft().kind'),'startup');
  get('kind-select').value='trace';assert.equal(run('analysisDraft().kind'),'trace');
  assert.equal(get('mode-field').hidden,false);assert.equal(get('mode-select').disabled,false);
  run("state.datasets=[{id:'legacy-data',project_id:'legacy'}];state.profiles=[{id:'global',name:'global'},{id:'legacy-profile',project_id:'legacy',name:'legacy'}]");
  const legacyChecked=new Element('input');legacyChecked.checked=true;legacyChecked.value='legacy-data';get('dataset-selection').children=[legacyChecked];
  assert.equal(run('submissionProject()'),'legacy');await run('updateProfiles()');assert.equal(get('profile-select').children.length,2);
  run("state.datasets.push({id:'other-data',project_id:'other'})");const otherChecked=new Element('input');otherChecked.checked=true;otherChecked.value='other-data';get('dataset-selection').children.push(otherChecked);
  assert.throws(()=>run('submissionProject()'),/分别提交/);get('dataset-selection').children=[];run('state.datasets=[]');
  assert.equal(run('merge([],Array.from({length:250},(_,i)=>({id:String(i),created:i}))).length'),250);
  route=async()=>({body:{configuration_complete:true,checked_at:1,items:[{name:'slot-1',status:'busy',job_ids:['job']},{name:'slot-2',status:'unknown'}]}});
  await run('loadCodraxSlots()');assert.equal(get('codrax-slots').children[0].className,'slot-item slot-busy');assert.match(get('codrax-slots').children[0].attrs['aria-label'],/分析运行占用/);assert.equal(get('codrax-slots').children[1].className,'slot-item slot-unknown');assert.equal(get('codrax-slots').children.length,2);assert.equal(get('codrax-slots').children[0].children[1].children.length,1);
  route=async()=>({body:{configuration_complete:true,checked_at:1,items:[{name:'Codrax A',status:'busy',job_ids:['job'],performance:{successful:3,failed:1,throughput_per_minute:6}},{name:'Codrax B',status:'idle'},{name:'Codrax C',status:'idle'}]}});
  await run('loadCodraxSlots()');assert.deepEqual(Array.from(get('codrax-slots').children,x=>x.className),['slot-item slot-busy','slot-item slot-idle','slot-item slot-idle']);
  assert.match(text(get('codrax-slots').children[0]),/正在运行/);assert.match(text(get('codrax-slots').children[0]),/6.0 次\/分钟/);assert.match(text(get('codrax-slots').children[1]),/空闲/);assert.match(text(get('codrax-slots').children[1]),/1.0 次\/分钟（默认参考）/);
  assert.match(run('speedLabel(0)'),/0.0 次\/分钟/);assert.doesNotMatch(run('speedLabel(0)'),/默认参考/);
  for(const rate of [null,undefined,-1,NaN,Infinity]) {context.testRate=rate;assert.match(run('speedLabel(testRate)'),/默认参考/);}
  await run('loadCodraxSlots()');assert.equal(get('codrax-slots').children.length,3);for(const card of get('codrax-slots').children)assert.equal(card.children[1].children.length,1);
  route=async path=>({body:path==='/assistant/plan'?{plan:{action:'jobs',status:'failed'}}:{items:[]}});
  await run("sendAssistant('show failed tasks')");assert.equal(get('job-status-filter').value,'failed');
  assert(calls.some(x=>x.path==='/jobs?limit=20&status=failed'));assert(calls.some(x=>x.path==='/assistant/plan' && x.headers['X-CSRF-Token']==='csrf'));
  await run("applyAssistantPlan({action:'jobs',period:'today_morning',kind:'analysis',time_basis:'started'},state.generation)");
  assert(calls.some(x=>x.path==='/jobs?limit=20&period=today_morning&kind=analysis&time_basis=started'));
  assert.match(text(get('assistant-messages')),/北京时间 00:00–12:00/);
  await run("applyAssistantPlan({action:'jobs'},state.generation)");
  assert.equal(run('state.assistantJobScope'),null);
  const beforeMutation=calls.filter(x=>x.path.endsWith('/cancel')).length;
  route=async()=>({body:{id:'job',status:'running',allowed_actions:['cancel']}});
  await run("applyAssistantPlan({action:'cancel',job_id:'job'},state.generation)");
  assert.equal(calls.filter(x=>x.path.endsWith('/cancel')).length,beforeMutation);
  assert.match(text(get('assistant-messages')),/请求取消/);
  route=async()=>({body:{configuration_complete:true,checked_at:1,items:[{name:'Codrax',status:'discovered',runtime_status:'idle'}]}});await run('loadCodraxSlots()');assert.equal(get('codrax-slots').children[0].className,'slot-item slot-idle');assert.match(get('codrax-slots').children[0].title,/未接入分析/);assert.doesNotMatch(text(get('codrax-slots')),/当前无运行进程/);
  route=async()=>({body:{configuration_complete:true,checked_at:1,items:[{name:'Codrax',status:'discovered',runtime_status:'running'}]}});await run('loadCodraxSlots()');assert.equal(get('codrax-slots').children[0].className,'slot-item slot-busy');
  route=async()=>{throw Error('offline')};await run('loadCodraxSlots()');assert.match(get('codrax-summary').textContent,/无法确认/);assert.equal(get('codrax-slots').children.length,1);assert.equal(get('codrax-slots').children[0].className,'slot-item slot-unknown');
  run("state.user={id:'u'};state.csrf='csrf';state.project={id:'p',allowed_actions:['analyze']}");
  let current={id:'job',status:'running',allowed_actions:['cancel'],created:1,progress:{phase:'analysis',resources:{elapsed_seconds:3,peak_rss_bytes:1048576}}};
  let artifacts=[];
  route=async path=>({body:path==='/jobs/job' ? current : path.endsWith('/artifacts') ? {items:artifacts} : {items:[]}});
  await run("showJob('job')");assert.match(text(get('job-detail-content')),/3.0 秒/);
  current={...current,status:'completed',allowed_actions:['rerun']};artifacts=[{id:'art',name:'report.html',media_type:'text/html',allowed_actions:['download','online']}];
  await run('poll()');assert.match(text(get('job-detail-content')),/已完成/);assert.match(text(get('job-detail-content')),/未知不等于正常/);
  assert.equal(get('artifact-list').children[0].children.find(x=>x.tag==='a').href,'/api/workbench/v1/artifacts/art/download');
  current={...current,status:'preparing',cancel_requested:true,allowed_actions:[]};await run("showJob('job')");assert.match(text(get('job-detail-content')),/尚未确认退出/);
  // A response for the previous selection must not overwrite a newer detail.
  let release;route=async path=>path==='/jobs/old' ? await new Promise(resolve=>release=resolve) : {body:path==='/jobs/new' ? {id:'new',status:'queued'} : {items:[]}};
  const old=run("showJob('old')");await run("showJob('new')");release({body:{id:'old',status:'completed'}});await old;assert.match(text(get('job-detail-content')),/new/);assert.doesNotMatch(text(get('job-detail-content')),/old/);
  // A lost rerun response retries the same key; double clicks are suppressed.
  let rerunCount=0;
  route=async(path)=>{if(path.endsWith('/rerun')) {if(++rerunCount===1) throw Error('lost response');return {body:{id:'new'}};}return {body:path==='/jobs/new'?{id:'new',status:'queued'}:{items:[]}};};
  const actions=run("jobActions({id:'job',allowed_actions:['rerun']})");const rerun=actions.children[0];
  await rerun.listeners.click();await Promise.all([rerun.listeners.click(),rerun.listeners.click()]);
  const retries=calls.filter(x=>x.path.endsWith('/rerun'));assert.equal(retries.length,2);assert.equal(JSON.parse(retries[0].body).request_key,JSON.parse(retries[1].body).request_key);
  // Unchanged form submission remains idempotent after success and UI refresh.
  const checked=new Element('input');checked.checked=true;checked.value='dataset';get('dataset-selection').children=[checked];
  get('profile-select').value='profile';get('kind-select').value='trace';get('mode-select').value='frame_duration';get('windows-input').value='[]';
  get('platform-select').value='harmony';assert.equal(run('analysisDraft().frame_platform'),'harmony');
  route=async()=>({body:{items:[],id:'submitted'}});
  const form=get('analysis-form');const event={preventDefault(){},target:form};await form.listeners.submit(event);
  // The event wrapper doesn't return the guarded promise; drain microtasks.
  await new Promise(resolve=>setImmediate(resolve));await form.listeners.submit(event);await new Promise(resolve=>setImmediate(resolve));
  const submissions=calls.filter(x=>x.path==='/projects/p/jobs' && x.method==='POST');assert.equal(submissions.length,2);assert.equal(JSON.parse(submissions[0].body).request_key,JSON.parse(submissions[1].body).request_key);
  run('state.inputLimits={max_upload_bytes:10}');get('upload-files').files=[{name:'oversized.ftrace',size:11}];
  const uploadForm=get('upload-form');uploadForm.listeners.submit({preventDefault(){},target:uploadForm});await new Promise(resolve=>setImmediate(resolve));
  assert.match(get('notice').textContent,/尚未上传/);assert.equal(calls.filter(x=>x.path.includes('/uploads?')).length,0);
  route=async()=>({body:{items:[{id:'table-job',kind:'analysis',created:1,status:'completed',creator_name:'synthetic',trace_names:['music.ftrace'],elapsed_seconds:12.5,report_artifact_id:'report-table',allowed_actions:['rerun']}]}});
  get('job-search').value='music';get('job-status-filter').value='completed';await run('loadJobs()');
  assert(calls.some(x=>x.path==='/jobs?limit=20&q=music&status=completed'));
  const tableRow=get('jobs-list').children[0];assert.equal(tableRow.tag,'tr');assert.equal(tableRow.children.length,6);assert.match(text(tableRow),/music.ftrace/);assert.match(text(tableRow),/12.5 s/);
  assert.equal(tableRow.children[5].children.find(x=>x.tag==='a').href,'/api/workbench/v1/artifacts/report-table/download');
  assert.equal(tableRow.children[5].children.find(x=>x.tag==='details').children[1].children.length,1);
  get('job-detail-close').listeners.click();assert.equal(get('job-detail').hidden,true);assert.equal(run('state.selectedJob'),null);
  // Assistant confirmations reuse the native submit path and never dispatch on planning.
  run("state.user={id:'u'};state.csrf='csrf';state.project={id:'p',allowed_actions:['analyze']}");
  checked.checked=true;get('dataset-selection').children=[checked];get('mode-select').value='frame_duration';get('profile-select').value='profile';
  const beforeConfirmed=calls.filter(x=>x.path==='/projects/p/jobs').length;
  route=async()=>({body:{items:[],id:'confirmed'}});
  await run("applyAssistantPlan({action:'submit_analysis'},state.generation)");
  assert.equal(calls.filter(x=>x.path==='/projects/p/jobs').length,beforeConfirmed);
  const approval=get('assistant-messages').children.at(-1).children.find(x=>x.tag==='button');
  await Promise.all([approval.listeners.click(),approval.listeners.click()]);
  assert.equal(calls.filter(x=>x.path==='/projects/p/jobs').length,beforeConfirmed+1);assert.equal(approval.disabled,true);
  checked.checked=true;get('dataset-selection').children=[checked];await run("applyAssistantPlan({action:'submit_analysis'},state.generation)");
  const changedApproval=get('assistant-messages').children.at(-1).children.find(x=>x.tag==='button');get('mode-select').value='present_fence';await changedApproval.listeners.click();
  assert.equal(calls.filter(x=>x.path==='/projects/p/jobs').length,beforeConfirmed+1);assert.match(text(get('assistant-messages')),/表单已改变/);
  const stale=run("(() => {const answer=node('div');assistantConfirm(answer,'confirm',state.generation,()=>request('/logout',{method:'POST',body:{}}));return answer.children[0];})()");
  run('state.generation+=1');const beforeLogout=calls.filter(x=>x.path==='/logout').length;await stale.listeners.click();assert.equal(calls.filter(x=>x.path==='/logout').length,beforeLogout);
  // Published reports are links; planning never auto-opens the report.
  route=async path=>({body:path==='/jobs/job'?{id:'job',project_id:'p',status:'completed',allowed_actions:[]}:path.endsWith('/artifacts')?{items:[{id:'published',name:'report.html',media_type:'text/html',allowed_actions:['download','online']}]}:{items:[]}});
  await run("applyAssistantPlan({action:'download',job_id:'job'},state.generation)");
  assert.equal(get('assistant-messages').children.at(-1).children[0].children.find(x=>x.tag==='a').href,'/api/workbench/v1/artifacts/published/download');
  assert.equal(get('report-frame').src,undefined);
  // Directory import requires a second click and is restricted to the selected root.
  route=async path=>({body:path==='/roots'?{items:[{id:'root',project_id:'p',label:'shared'}]}:{items:[]}});
  const beforeImports=calls.filter(x=>x.path==='/projects/p/datasets' && x.method==='POST').length;
  await run("applyAssistantPlan({action:'import_directory',parameters:{root_id:'root',relative_path:'samples'}},state.generation)");
  assert.equal(calls.filter(x=>x.path==='/projects/p/datasets' && x.method==='POST').length,beforeImports);
  const importApproval=get('assistant-messages').children.at(-1).children.find(x=>x.tag==='button');await importApproval.listeners.click();await importApproval.listeners.click();
  assert.equal(calls.filter(x=>x.path==='/projects/p/datasets' && x.method==='POST').length,beforeImports+1);
  // Mounted directory browsing selects root-relative inputs without submitting.
  route=async path=>({body:path.startsWith('/roots/root/browse?')?{relative_path:'.',items:[{name:'case_01',relative_path:'case_01',kind:'directory'}],next_cursor:null}:{items:[]}});
  get('root-select').value='root';await run("browseDirectory('.')");
  assert(calls.some(x=>x.path==='/roots/root/browse?relative_path=.&cursor='));
  const directoryRow=get('directory-browser').children.find(x=>x.tag==='div');
  await directoryRow.children[1].listeners.click();assert.equal(get('relative-path').value,'case_01');
  get('relative-path').value='\\global\\trace';assert.throws(()=>run('directoryDraft()'),/相对路径/);get('relative-path').value='case_01';
  assert.equal(calls.filter(x=>x.path==='/projects/p/datasets' && x.method==='POST').length,beforeImports+1);
  run("state.roots=[{id:'root',project_id:'p',available:false}]");
  assert.throws(()=>run('directoryDraft()'),/共享目录不可访问/);
  route=async path=>({body:path==='/admin/users'?{items:[{id:'usr-other',username:'other',enabled:true}]}:{}});
  const beforeDisable=calls.filter(x=>x.path.endsWith('/disable')).length;
  await run("applyAssistantPlan({action:'disable_account',parameters:{account_id:'usr-other'}},state.generation)");
  assert.equal(calls.filter(x=>x.path.endsWith('/disable')).length,beforeDisable);
  const disableApproval=get('assistant-messages').children.at(-1).children.find(x=>x.tag==='button');await disableApproval.listeners.click();
  assert.equal(calls.filter(x=>x.path.endsWith('/disable')).length,beforeDisable+1);
  await run("applyAssistantPlan({action:'reset_account',parameters:{account_id:'usr-other'}},state.generation)");
  const resetAnswer=get('assistant-messages').children.at(-1), password=resetAnswer.children.find(x=>x.tag==='label').children[0];password.value='synthetic-new-password';
  const modelRequests=calls.filter(x=>x.path==='/assistant/plan').length;
  await resetAnswer.children.find(x=>x.tag==='button').listeners.click();
  assert.equal(password.value,'');assert.equal(calls.filter(x=>x.path==='/assistant/plan').length,modelRequests);
  assert.equal(JSON.parse(calls.findLast(x=>x.path.endsWith('/reset')).body).password,'synthetic-new-password');
  // Type mismatch rejects the entire batch before any upload.
  run("state.project={id:'p'};state.inputLimits={max_upload_bytes:10000}");
  get('upload-kind').value='trace';get('upload-side').value='target';
  get('upload-files').files=[new Blob(['trace']),new Blob(['sheet'])];
  get('upload-files').files[0].name='sample.ftrace';get('upload-files').files[1].name='windows.XLSX';
  route=async()=>({body:{items:[]}});
  get('upload-form').listeners.submit({preventDefault(){},target:get('upload-form')});
  for(let i=0;i<15;i++) await new Promise(resolve=>setImmediate(resolve));
  const uploaded=calls.filter(x=>x.path.includes('/uploads?'));
  assert.equal(uploaded.length,0);
  get('upload-kind').value='windows';
  get('upload-form').listeners.submit({preventDefault(){},target:get('upload-form')});
  for(let i=0;i<15;i++) await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls.filter(x=>x.path.includes('/uploads?')).length,0);
  get('upload-files').files=[get('upload-files').files[1]];
  get('upload-form').listeners.submit({preventDefault(){},target:get('upload-form')});
  for(let i=0;i<15;i++) await new Promise(resolve=>setImmediate(resolve));
  assert.match(calls.findLast(x=>x.path.includes('/uploads?')).path,/kind=windows/);
  // Product click -> version click -> files -> explicit four-group draft.
  route=async path=>({body:path.endsWith('/version/products')?{query_id:'products-q',items:[{id:'p1',name:'产品1'}]}:
    path.endsWith('/version/versions')?{query_id:'versions-q',items:[{id:'b1',name:'版本1'}]}:
    path.endsWith('/version/summary')?{query_id:'files-q',status:'found',file_count:1001,trace_count:1000,test_case_count:1}:{items:[]}});
  await get('version-product').listeners.focus();get('version-product').value='p1';get('version-product').listeners.change();
  // Partial names/IDs, case and whitespace-separated terms filter only choices.
  run("versionGroups[0].productChoices=[{id:'p1',name:'产品1'},{id:'phone-2',name:'Alpha Phone'},{id:'p3',name:'Beta'}]");
  get('version-product-filter').value='ALP pho';get('version-product-filter').listeners.input();
  assert.deepEqual(get('version-product').children.map(item=>item.value),['','p1','phone-2']);
  assert.equal(get('version-product').value,'p1');
  get('version-product-filter').value='不存在';get('version-product-filter').listeners.input();
  assert.equal(get('version-product').children[0].textContent,'没有匹配项');assert.equal(get('version-product').value,'p1');
  get('version-product-filter').value='';get('version-product-filter').listeners.input();
  assert.equal(get('version-number').disabled,false);
  await get('version-number').listeners.focus();get('version-number').value='b1';await get('version-number').listeners.change();
  get('version-number-filter').value='b1';get('version-number-filter').listeners.input();assert.equal(get('version-number').value,'b1');
  assert.equal(get('version-target-1-files').children.length,1);
  assert.match(text(get('version-target-1-files')),/1001/);
  const versionDraft=JSON.parse(run('JSON.stringify(versionSelectionDraft())'));
  assert.deepEqual(versionDraft,[{selection_id:'target-1',side:'target',product_id:'p1',version_id:'b1',query_id:'files-q'}]);
  get('version-side').value='baseline';
  assert.equal(JSON.parse(run('JSON.stringify(versionSelectionDraft())'))[0].side,'baseline');
  assert.equal(run("versionSideBlocked({dataset_id:'target-data',blocked_sides:['target'],active:false})"),false);
  assert.equal(run("versionSideBlocked({dataset_id:'target-data',blocked_sides:['target'],active:true})"),true);
  get('version-side').value='target';
  const postVersions=calls.findLast(x=>x.path.endsWith('/version/versions'));
  assert.deepEqual(JSON.parse(postVersions.body),{parent_query_id:'products-q',selected_id:'p1'});
  // A late file response cannot restore the old selection after product change.
  let lateFiles;route=async()=>await new Promise(resolve=>{lateFiles=resolve;});
  const loading=get('version-number').listeners.change();await new Promise(resolve=>setImmediate(resolve));
  get('version-product').value='p2';get('version-product').listeners.change();
  lateFiles({body:{query_id:'late',status:'found',file_count:1,trace_count:1}});await loading;
  assert.equal(get('version-target-1-files').children.length,0);assert.equal(get('version-number').value,'');
  // Workspace-wide version occupancy and explicit release confirmation.
  route=async()=>({body:{dataset_id:'version-data',status:'ready',can_release:true}});
  await run('loadVersionCapacity()');assert.equal(get('version-download').disabled,true);
  assert.equal(get('version-release').hidden,false);assert.match(get('version-capacity-status').textContent,/已有版本数据/);
  context.window.confirm=()=>false;let beforeRelease=calls.length;
  await get('version-release').listeners.click();assert.equal(calls.length,beforeRelease);
  let released=false;context.window.confirm=()=>true;
  route=async path=>{if(path.endsWith('/release-version')){released=true;return {body:{accepted:true}};}return {body:released?{dataset_id:null,status:'idle'}:{dataset_id:'version-data',status:'ready',can_release:true}};};
  await get('version-release').listeners.click();assert(released);
  assert(calls.some(x=>x.path==='/datasets/version-data/release-version' && x.method==='POST'));
  assert.equal(get('version-download').disabled,false);assert.equal(get('version-release').hidden,true);
  // Model 503 retains diagnostic text, and dialogue is rendered as text only.
  route=async()=>({status:503,body:{error_code:'assistant_unavailable',message:'模型鉴权失败'}});
  await assert.rejects(run("request('/assistant/plan',{method:'POST',body:{message:'你好'}})"),
    error=>error.code==='assistant_unavailable' && /鉴权/.test(error.message));
  run("state.user={id:'u'}");let beforeChat=calls.length;
  await run("applyAssistantPlan({action:'chat',reply:'<script>plain text</script>'},state.generation)");
  assert.equal(calls.length,beforeChat);
  assert.match(text(get('assistant-messages')),/plain text/);
  // Restart failures issue only a status probe, and do not replay mutations.
  run("state.user={id:'u'};state.project={id:'p'};state.selectedJob=null");
  healthResult={status:502,body:{}};let before=calls.length;
  await run('poll()');assert.deepEqual(calls.slice(before).map(x=>x.path),['/status']);
  assert.match(get('poll-status').textContent,/等待服务恢复/);
  route=async()=>({body:{items:[]}});healthResult={body:{status:'ok'}};before=calls.length;
  await run('poll()');assert(calls.slice(before).some(x=>x.path.startsWith('/jobs?')));
  assert(calls.slice(before).every(x=>x.method==='GET'));assert.match(get('notice').textContent,/已恢复/);
  route=async()=>({invalidJson:true});await assert.rejects(run("request('/jobs')"),error=>error.code==='invalid_response');
  serverRelease='new-release';before=calls.length;await run('poll()');
  assert.deepEqual(calls.slice(before).map(x=>x.path),['/status']);assert.match(get('notice').textContent,/服务已更新/);
  before=calls.length;await run('poll()');assert.equal(calls.length,before);
  await assert.rejects(run("request('/projects/p/jobs',{method:'POST',body:{}})"),error=>error.code==='release_changed');assert.equal(calls.length,before);
  console.log('UI behavior checks passed: restart recovery, release fencing and existing flows');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
