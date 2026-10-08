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
  querySelectorAll(selector) {return selector==='input:checked' ? this.children.filter(x=>x.checked) : this.children.filter(x=>x.tag==='button');}
  close() {this.open=false;}
  focus() {}
}
const nodes=new Map();
const get=id=>{if(!nodes.has(id)) nodes.set(id,new Element());return nodes.get(id);};
const calls=[];
let route=async path=>path==='/session' ? {status:401,body:{error_code:'unauthenticated'}} : {body:{items:[]}};
let uuid=0;
const context=vm.createContext({console,Blob,URLSearchParams,Date,Map,Set,JSON,Promise,Number,Error,
  crypto:{randomUUID:()=>`key-${++uuid}`},setTimeout:()=>{},clearTimeout:()=>{},
  document:{hidden:false,getElementById:get,createElement:tag=>new Element(tag),querySelectorAll:()=>[],addEventListener:()=>{}},
  window:{addEventListener:()=>{}},
  fetch:async(url,options)=>{const path=url.replace('/api/workbench/v1','');calls.push({path,...options});const result=await route(path,options);return {ok:(result.status||200)<400,status:result.status||200,json:async()=>result.body||{}};}});
const run=code=>vm.runInContext(code,context);
const text=element=>[element.textContent||'',...element.children.map(text)].join(' ');
async function main() {
  run(fs.readFileSync(process.argv[2],'utf8'));await new Promise(resolve=>setImmediate(resolve));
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
  run("state.profiles=[{id:'original-profile',name:'基础规则（无模型）'}];updateProfiles()");
  assert.equal(get('profile-select').children[0].textContent,'默认分析');assert.equal(get('profile-select').children[0].value,'original-profile');
  assert.equal(get('tab-jobs').hidden,false);assert.equal(get('tab-datasets').hidden,true);
  run("tab('codrax')");assert.equal(get('tab-codrax').hidden,false);assert.equal(get('tab-jobs').hidden,true);assert.equal(get('page-title').textContent,'Agent监控');run("tab('jobs')");assert.equal(get('tab-codrax').hidden,true);
  for(const source of ['directory','version','upload']) {
    get('source-select').value=source;get('source-select').listeners.change();
    assert.equal(get('upload-form').hidden,source!=='upload');assert.equal(get('directory-form').hidden,source!=='directory');assert.equal(get('version-source').hidden,source!=='version');
  }
  assert(calls.some(x=>x.path==='/jobs?limit=20'));assert(calls.some(x=>x.path==='/datasets?limit=20'));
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
  console.log('UI behavior checks passed: live details, downloads, stopping, stale responses, rerun retry/double-click, submission idempotency');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
