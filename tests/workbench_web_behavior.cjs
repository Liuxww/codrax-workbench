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
  removeAttribute(key) {delete this.attrs[key];if(key==='src') delete this.src;}
  querySelectorAll(selector) {const inputs=this.children.flatMap(x=>[...(x.tag==='input'?[x]:[]),...x.querySelectorAll('input')]);return selector==='input:checked' ? inputs.filter(x=>x.checked) : selector==='input' ? inputs : this.children.filter(x=>x.tag==='button');}
  close() {this.open=false;if(this.listeners.close)this.listeners.close();}
  showModal() {this.open=true;}
  select() {this.selected=true;}
  remove() {this.removed=true;}
  dispatchEvent(event) {if(this.listeners[event.type]) this.listeners[event.type](event);}
  focus() {}
  get options() {return this.children;}
}
const nodes=new Map();
const get=id=>{if(!nodes.has(id)) nodes.set(id,new Element());return nodes.get(id);};
const calls=[];
const alerts=[];
let route=async path=>path==='/bootstrap' ? {body:{user:null,csrf:''}} : {body:{items:[]}};
let healthResult={body:{status:'ok'}}, serverRelease=null;
let uuid=0;
const windowListeners={};
const context=vm.createContext({console,Blob,URL,URLSearchParams,Date,Map,Set,JSON,Promise,Number,Error,AbortController,TextEncoder,Event:class {constructor(type){this.type=type;}},
  location:{origin:'http://testserver',href:'http://testserver/'},
  Worker:class {postMessage(){queueMicrotask(()=>this.onmessage({data:{sha256:'a'.repeat(64)}}));}terminate(){}},
  crypto:{randomUUID:()=>`key-${++uuid}`},setTimeout:()=>{},clearTimeout:()=>{},setInterval:()=>{},clearInterval:()=>{},
  requestAnimationFrame:callback=>queueMicrotask(callback),
  document:{hidden:false,querySelector:()=>({content:'old-release'}),getElementById:get,createElement:tag=>new Element(tag),createTextNode:value=>Object.assign(new Element('#text'),{textContent:value}),createElementNS:(_,tag)=>new Element(tag),querySelectorAll:()=>[],addEventListener:()=>{}},
  window:{addEventListener:(type,handler)=>{windowListeners[type]=handler;},alert:message=>alerts.push(message)},
  fetch:async(url,options)=>{const path=url.replace('/api/workbench/v1','');calls.push({path,...options});const result=path==='/status'?healthResult:await route(path,options);let chunk=0;return {ok:(result.status||200)<400,status:result.status||200,headers:{get:key=>key==='ETag'?result.etag:serverRelease},...(result.stream?{body:{getReader:()=>({read:async()=>chunk<result.stream.length?{value:result.stream[chunk++],done:false}:{done:true},cancel:async()=>{}})}}:{}),json:async()=>{if(result.invalidJson)throw Error('invalid JSON');return result.body||{};}};}});
const run=code=>vm.runInContext(code,context);
const text=element=>[element.textContent||'',...element.children.map(text)].join(' ');
async function checkJobSearchPolling() {
  const originalRoute=route;
  get('job-search').value='music';get('job-status-filter').value='running';
  const runningJob={id:'running-search-job',kind:'analysis',created:4,status:'running'};
  route=async()=>({body:{items:[runningJob],next_cursor:'older'}});
  await run('loadJobs()');
  assert.doesNotMatch(text(get('jobs-list')), /在线查看|下载/);
  route=async()=>({body:{items:[{...runningJob,elapsed_seconds:8}]}});
  let before=calls.length;
  await run('loadJobs(false,state.generation,true)');
  assert.deepEqual(calls.slice(before).map(x=>x.path),['/jobs?limit=100&status=running&job_id=running-search-job']);
  assert.equal(run('state.jobs[0].elapsed_seconds'),8);
  assert.equal(run('state.jobCursor'),'older');
  route=async()=>({body:{items:[]}});
  await run('loadJobs(false,state.generation,true)');
  assert.equal(run('state.jobs.length'),0);
  before=calls.length;
  await run('loadJobs(false,state.generation,true)');
  assert.equal(calls.length,before);
  run('state.jobSearch.refreshedAt=0');
  await run('loadJobs(false,state.generation,true)');
  assert.equal(calls.at(-1).path,'/jobs?limit=20&q=music&status=running');
  get('job-search').value='';get('job-status-filter').value='';
  run('state.jobHead=null;state.jobSearch=null;state.listPages=new Map()');
  calls.length=0;route=originalRoute;
}
async function checkReportPlatform() {
  const reportFrame=new Element('iframe'),status=new Element();
  const controls={'report-frame':reportFrame,'evidence-status':status};
  const control=id=>controls[id]??=new Element();
  control('feedback-form').reset=()=>{};
  reportFrame.contentWindow={};
  const viewer={
    URLSearchParams,TextEncoder,TextDecoder,AbortController,crypto:require('node:crypto').webcrypto,location:{hash:'',origin:'http://testserver'},
    document:{body:{classList:{toggle(k,v){this[k]=v;},add(k){this[k]=true;},remove(k){delete this[k];}},
      dataset:{artifact:'published',job:'job',project:'p',revision:'saved'}},
      getElementById:control,createElement:tag=>new Element(tag),createTextNode:value=>Object.assign(new Element('#text'),{textContent:value})},
    window:{addEventListener:(key,handler)=>windowListeners[key]=handler},
    fetch:async url=>{
      assert.equal(url,'/api/workbench/v1/jobs/job/evidence/test%2Fid');
      return {ok:true,json:async()=>({summary:{name:'Trace'},allowed_actions:['download'],asset_id:'source'})};
    }
  };
  for(const file of ['chat-text.js','report.js'])vm.runInNewContext(fs.readFileSync(require('node:path').join(require('node:path').dirname(process.argv[2]),file),'utf8'),viewer);
  const firstReportUrl=new URL(reportFrame.src,'http://testserver');
  assert.equal(firstReportUrl.pathname,'/api/workbench/v1/artifacts/published/online');
  assert.equal(firstReportUrl.searchParams.get('viewer'),'compact');
  const reportHtml=fs.readFileSync(require('node:path').join(require('node:path').dirname(process.argv[2]),'report.html'),'utf8');
  assert.match(reportHtml,/返回工作台<\/a>\s*<button id="return-operation-summary"[^>]* hidden>← 返回操作小结<\/button>/);
  const back=control('return-operation-summary');
  assert(back.hidden);
  const switchPlatform={type:'perfsage.report-platform',load_id:firstReportUrl.searchParams.get('load_id'),platform:'guest',page:'frame'};
  const receiveReportMessage=(data,source=reportFrame.contentWindow,origin='null')=>windowListeners.message({source,origin,data});
  const summary={type:'perfsage.summary-return-visible',load_id:switchPlatform.load_id,visible:true};
  receiveReportMessage(summary,{});
  receiveReportMessage({...summary,load_id:'stale'});
  assert(back.hidden);
  receiveReportMessage(summary);
  assert(!back.hidden);
  let navigation;
  reportFrame.contentWindow.postMessage=data=>{navigation={...data};};
  back.listeners.click();
  assert.deepEqual(navigation,{type:'perfsage.return-to-summary',load_id:switchPlatform.load_id});
  receiveReportMessage({...summary,visible:false});
  assert(back.hidden);
  receiveReportMessage(summary);
  receiveReportMessage(switchPlatform,{});
  receiveReportMessage(switchPlatform,reportFrame.contentWindow,'http://testserver');
  receiveReportMessage({...switchPlatform,load_id:'stale'});
  receiveReportMessage({...switchPlatform,platform:'https://example.invalid'});
  assert.equal(new URL(reportFrame.src,'http://testserver').href,firstReportUrl.href);
  receiveReportMessage(switchPlatform);
  assert(back.hidden);
  const guestReportUrl=new URL(reportFrame.src,'http://testserver');
  assert.equal(guestReportUrl.pathname,firstReportUrl.pathname);
  assert.equal(guestReportUrl.searchParams.get('app_platform'),'guest');
  assert.equal(guestReportUrl.searchParams.get('payload'),'stream');
  assert.notEqual(guestReportUrl.searchParams.get('load_id'),switchPlatform.load_id);
  assert.equal(guestReportUrl.hash,'#frame');
  const part={type:'perfsage.report-part',key:'codrax-frame-evidence-12',token:'a'.repeat(64),
    load_id:guestReportUrl.searchParams.get('load_id')};
  const originalFetch=viewer.fetch;
  let partUrl,reply;
  reportFrame.contentWindow.postMessage=data=>{reply=data;};
  viewer.fetch=async url=>{
    partUrl=new URL(url,'http://testserver');
    return {ok:true,headers:{get:()=> 'json'},text:async()=> '{"id":12}'};
  };
  await receiveReportMessage({...part,key:'../other'});
  await receiveReportMessage({...part,load_id:'stale'});
  await receiveReportMessage({...part,token:'invalid'});
  assert.equal(partUrl,undefined);
  await receiveReportMessage(part);
  assert.equal(partUrl.pathname,firstReportUrl.pathname);
  assert.equal(partUrl.searchParams.get('app_platform'),'guest');
  assert.equal(partUrl.searchParams.get('part'),part.key);
  assert.equal(partUrl.searchParams.get('view'),part.token);
  assert.equal(reply.body,'{"id":12}');
  assert.equal(reply.type,'perfsage.report-part-result');
  const stream={};
  viewer.fetch=async url=>{
    partUrl=new URL(url,'http://testserver');
    return {ok:true,headers:{get:()=> 'platform'},body:stream};
  };
  await receiveReportMessage({...part,key:'platform-payload'});
  assert.equal(partUrl.searchParams.get('payload'),'stream');
  assert.equal(partUrl.searchParams.get('app_platform'),'guest');
  assert.equal(reply.stream,stream);
  for(const [status,message] of [[401,'登录'],[403,'无权'],[404,'找不到'],[409,'报告版本已变化'],[503,'HTTP 503']]){
    viewer.fetch=async()=>({ok:false,status,headers:{get:()=>null}});
    await receiveReportMessage(part);
    assert.equal(reply.body,undefined);
    assert(reply.error.includes(message));
    assert.equal(reply.retryable,status===503);
  }
  viewer.fetch=async()=>{throw new Error('offline');};
  await receiveReportMessage(part);
  assert(reply.retryable&&reply.error.includes('连接中断'));
  viewer.fetch=async()=>({ok:true,headers:{get:()=> 'json'}});
  await receiveReportMessage({...part,bundle:true});
  assert(reply.error.includes('格式不匹配'));
  viewer.fetch=originalFetch;
  receiveReportMessage({...switchPlatform,load_id:guestReportUrl.searchParams.get('load_id'),platform:'harmony',page:'overview'});
  const harmonyReportUrl=new URL(reportFrame.src,'http://testserver');
  assert.equal(harmonyReportUrl.searchParams.get('app_platform'),'harmony');
  assert.equal(harmonyReportUrl.hash,'#overview');
  await receiveReportMessage({type:'perfsage.evidence',load_id:harmonyReportUrl.searchParams.get('load_id'),evidence_id:'test/id'});
  assert.match(text(status),/Trace/);
  assert.equal(status.children[1].href,'/api/workbench/v1/projects/p/assets/source/download');
  const frame={side:'baseline',section:'harmony',index:12,key:'frame-12'};
  const message={type:'perfsage.frame-feedback',frame,label:'基线帧 12',load_id:harmonyReportUrl.searchParams.get('load_id')};
  receiveReportMessage({...message,load_id:'stale'});
  assert(!control('feedback-dialog').open);
  receiveReportMessage(message);
  assert(control('feedback-dialog').open);
  assert.equal(control('feedback-context').textContent,'基线帧 12');
  let saved;
  viewer.fetch=async (url,options)=>{
    if(url.endsWith('/session'))return {ok:true,json:async()=>({csrf:'test'})};
    assert.equal(url,'/api/workbench/v1/artifacts/published/issues');
    assert.equal(options.headers['X-CSRF-Token'],'test');
    saved=JSON.parse(options.body);
    return {ok:true,json:async()=>({id:'issue'})};
  };
  control('feedback-description').value='核查';
  control('feedback-category').value='帧匹配';
  await control('feedback-form').listeners.submit({preventDefault(){}});
  assert.equal(saved,undefined);
  control('feedback-submitter').value=' 张三 ';
  await control('feedback-form').listeners.submit({preventDefault(){}});
  assert.deepEqual(saved,{revision:'saved',category:'帧匹配',description:'核查',submitter:'张三',frame});
  assert(!control('feedback-dialog').open);
  const panel=control('report-assistant'),view=control('assistant-view'),toggle=control('report-assistant-toggle');
  const sent=[];
  view.contentWindow={postMessage(data,origin){assert.equal(origin,'http://testserver');sent.push(JSON.parse(JSON.stringify(data)));}};
  assert.equal(view.src,'/?report_assistant=1');
  panel.classList={toggle(key,value){this[key]=value;},contains(key){return this[key];}};
  const ask={...message,type:'perfsage.frame-chat'};
  const ready={type:'codrax.assistant-ready'};
  await receiveReportMessage(ready,reportFrame.contentWindow,viewer.location.origin);
  await receiveReportMessage(ready,view.contentWindow,'null');
  assert.equal(sent.length,0);
  await receiveReportMessage(ready,view.contentWindow,viewer.location.origin);
  assert.deepEqual(sent.pop(),{type:'codrax.report-context',job:'job',selection:null});
  toggle.listeners.click();
  assert(panel.classList.collapsed);
  await receiveReportMessage({...ask,load_id:'stale'});
  assert(panel.classList.collapsed && !sent.length);
  await receiveReportMessage(ask);
  assert(!panel.classList.collapsed);
  assert.deepEqual(sent.pop(),{type:'codrax.report-context',job:'job',selection:{frame:{revision:'saved',section:'harmony',side:'baseline',index:12},label:message.label}});
  await receiveReportMessage({...ask,application_environment:'aosp'});
  assert.equal(sent.pop().selection.application_environment,'aosp');
  await receiveReportMessage({...switchPlatform,load_id:harmonyReportUrl.searchParams.get('load_id'),platform:'unassigned'});
  assert.equal(new URL(reportFrame.src,viewer.location.origin).searchParams.get('app_platform'),'unassigned');
  assert.equal(toggle.attrs['aria-expanded'],'true');
  toggle.listeners.click();
  toggle.listeners.click();
  assert(!panel.classList.collapsed && !sent.length);
  const layout=fs.readFileSync(require('node:path').join(require('node:path').dirname(process.argv[2]),'report.html'),'utf8');
  assert.match(layout,/id="report-assistant-title">Codrax 助手/);
  assert.doesNotMatch(layout,/assistant-close|frame-chat-close|id="report-assistant" hidden/);
  const direct=new URLSearchParams({section:'guest',issue_side:'target',issue_index:12,issue_key:'abc',
    sheet:JSON.stringify({button:1,name:'锁等待',candidate:0}),revision:'saved'});
  viewer.location.hash='#'+direct;
  windowListeners.hashchange();
  const shared=new URL(reportFrame.src,viewer.location.origin);
  assert.equal(shared.searchParams.get('app_platform'),'guest');
  assert.equal(shared.searchParams.get('sheet_artifact'),'published');
  assert.equal(shared.searchParams.get('sheet_revision'),'saved');
  assert.equal(shared.hash,viewer.location.hash);
  assert(viewer.document.body.classList['viewing-sheet']);
  viewer.history={replaceState(a,b,hash){viewer.location.hash=hash;}};
  await receiveReportMessage({type:'perfsage.sheet-closed',load_id:shared.searchParams.get('load_id')});
  assert(!viewer.document.body.classList['viewing-sheet']);
  assert(!viewer.location.hash.includes('sheet='));
  const previousHash=viewer.location.hash;
  await receiveReportMessage({type:'perfsage.sheet-opened',load_id:shared.searchParams.get('load_id')});
  assert(viewer.document.body.classList['viewing-sheet']);
  await receiveReportMessage({type:'perfsage.sheet-closed',load_id:shared.searchParams.get('load_id')});
  assert(!viewer.document.body.classList['viewing-sheet']);
  assert.equal(viewer.location.hash,previousHash);
  direct.set('revision','old');
  viewer.location.hash='#'+direct;
  windowListeners.hashchange();
  assert.equal(new URL(reportFrame.src,viewer.location.origin).hash,'');
  assert.match(control('feedback-result').textContent,/报告已更新/);
}
async function checkChatCopy() {
  const raw='## 标题\n\n**原文**\n- 中文';
  const answer=run('conversationMessage("旧内容")');
  context.renderChatText(answer.children[0],raw);
  const copy=answer.children[1].children[0].listeners.click;
  let copied='';
  context.navigator={clipboard:{writeText:async value=>{copied=value;}}};
  await copy();
  assert.equal(copied,raw);
  assert.equal(get('notice').textContent,'已复制');

  context.navigator.clipboard.writeText=async()=>{throw Error('NotAllowedError');};
  const body=context.document.body=new Element('body');
  context.document.execCommand=command=>command==='copy';
  await copy();
  const dialog=body.children[0],field=dialog.children.find(item=>item.tag==='textarea');
  assert.equal(field.value,raw);
  assert.ok(field.selected && dialog.removed);
  assert.equal(get('notice').textContent,'已复制');

  delete context.navigator.clipboard;
  const question=run('conversationMessage("用户原文",true)');
  for(const blocked of [()=>false,()=>{throw Error('copy disabled');}]) {
    context.document.execCommand=blocked;
    await question.children[1].children[0].listeners.click();
    const manual=body.children.at(-1),input=manual.children.find(item=>item.tag==='textarea');
    assert.equal(get('notice').textContent,'');
    assert.ok(manual.open && input.readOnly && input.selected);
    assert.equal(input.value,'用户原文');
    await manual.children.find(item=>item.tag==='button').listeners.click();
    assert.ok(manual.removed);
  }
  delete context.document.execCommand;
  delete context.document.body;
  delete context.navigator;
}
async function main() {
  const formHtml=fs.readFileSync(require('node:path').join(require('node:path').dirname(process.argv[2]),'index.html'),'utf8');
  for(const mode of ['frame_duration','present_fence','jank_event_sync','frame_interval']) assert(formHtml.includes(`option value="${mode}"`));
  assert.match(formHtml,/<option value="jank_event_sync" selected>雷达<\/option>/);
  assert.match(formHtml,/id="analysis-range-clear" type="button"/);
  const css=fs.readFileSync(require('node:path').join(require('node:path').dirname(process.argv[2]),'style.css'),'utf8');
  assert.match(css,/#report-assistant\{[^}]*position:fixed/);
  assert.doesNotMatch(css,/#report-assistant[^{}]*#report-frame\s*\{/);
  assert.match(css,/\.task-progress\{[^}]*min-width:0;[^}]*max-width:100%;[^}]*overflow-wrap:anywhere/);
  assert.match(css,/\.runs-table th:nth-child\(1\)\{width:180px\}/);
  assert.match(css,/\.chat-prose th,\.chat-prose td\{[^}]*\bborder:1px solid/);
  assert.match(css,/\.chat-prose table\{[^}]*border-collapse:collapse/);
  run(fs.readFileSync(require('node:path').join(require('node:path').dirname(process.argv[2]),'chat-text.js'),'utf8'));
  run(fs.readFileSync(process.argv[2],'utf8'));await new Promise(resolve=>setImmediate(resolve));
  await checkReportPlatform();
  if(process.argv[3]==='--dataset-manager') {
    run("state.user={id:'me'};state.activeTab='datasets'");
    const start='2026-12-24T08:30',time=Date.parse(start)/1000;
    const data=(id,offset,extra={})=>({id,created:time+offset,creator:'me',name:id,status:'ready',...extra});
    const recent=[data('next',60),data('protected',58,{cleanup_exempt:true}),data('other',45,{creator:'someone'})];
    const older=[data('busy',59.9,{creator_name:'甲'}),data('mine',0,{assets:[{name:'OLDER.trace'}]}),data('previous',-1)];
    const deleted=[];
    route=async(path,options)=>{
      if(options.method==='DELETE') {
        assert.equal(get('dataset-delete').disabled,true);
        deleted.push(path);
        if(path==='/datasets/busy') return {status:409,body:{error_code:'dataset_in_use'}};
        return {body:{deleted:true}};
      }
      if(path.includes('cursor=older')) return {body:{items:older.filter(d=>!deleted.includes('/datasets/'+d.id) || d.id==='busy')}};
      if(path.startsWith('/datasets?')) return {body:{items:recent,next_cursor:'older'}};
      return {body:{datasets:[]}};
    };
    const boxes=()=>get('data-manager').querySelectorAll('input');
    const select=input=>{input.checked=true;input.listeners.change();};
    const filter=(id,value)=>{get(id).value=value;get(id).listeners.input();};
    await run('loadDatasets()');
    assert.equal(boxes().length,4);
    filter('dataset-from',start);filter('dataset-until',start);
    await run('state.datasetTailLoad');
    assert.deepEqual(boxes().slice(1).map(input=>input.value),['busy','protected','other','mine']);
    assert.equal(boxes()[2].disabled,true);assert.equal(boxes()[3].disabled,true);
    select(boxes()[1]);assert.ok(boxes()[0].indeterminate);
    select(boxes()[0]);assert.equal(get('dataset-selected').textContent,'已选 2 份');
    filter('dataset-search','older.TRACE');
    assert.equal(boxes().length,2);assert.equal(boxes()[1].value,'mine');
    filter('dataset-search','甲');assert.equal(boxes()[1].value,'busy');
    assert.equal(get('dataset-delete').disabled,true);
    filter('dataset-search','');filter('dataset-until','2026-12-24T08:29');
    assert.match(text(get('data-manager')),/结束时间不能早于/);
    filter('dataset-until',start);select(boxes()[0]);get('dataset-clear').onclick();
    assert.equal(get('dataset-delete').disabled,true);
    select(boxes()[0]);await run('loadDatasets(false,state.generation,true)');
    assert.equal(get('dataset-selected').textContent,'已选 2 份');
    context.confirm=()=>false;await get('dataset-delete').onclick();assert.deepEqual(deleted,[]);
    context.confirm=message=>{assert.match(message,/所选的 2 份/);return true;};
    await get('dataset-delete').onclick();
    assert.deepEqual(deleted,['/datasets/busy','/datasets/mine']);
    assert.match(get('dataset-result').textContent,/已删除 1 份，失败 1 份。.*busy.*准备或分析/s);
    assert.deepEqual(boxes().slice(1).filter(input=>input.checked).map(input=>input.value),['busy']);
    get('dataset-reset').listeners.click();
    assert.equal(boxes().length,6);
    run('state.user.admin=true;renderDatasetManager()');
    assert.ok(!boxes().find(input=>input.value==='other').disabled);
    assert.ok(boxes().find(input=>input.value==='protected').disabled);
    return;
  }
  if(process.argv[3]==='--dataset-picker') {
    for(const [reason,label] of [['import_root_disabled','共享目录已停用'],['import_root_changed','共享目录已变更']]){
      assert.equal(run(`datasetCanAnalyze({status:'ready',input_availability:'${reason}'})`),false);
      run(`state.datasets=[{id:'shared',name:'共享样本',status:'ready',input_availability:'${reason}',source_type:'shared'}];renderDatasetManager()`);
      assert.ok(text(get('data-manager')).includes(label));
    }
    const page=(start,ready)=>Array.from({length:20},(_,i)=>({
      id:'data-'+(start+i),created:100-start-i,status:i<ready?'ready':'preparing',
      assets:[{name:start===40?'older.trace':'recent.trace'}]
    }));
    route=async path=>({body:path.includes('cursor=b')?{items:page(40,12)}:
      path.includes('cursor=a')?{items:page(20,0),next_cursor:'b'}:{items:page(0,2),next_cursor:'a'}});
    await run('loadDatasets()');
    const visible=()=>get('dataset-selection').children.filter(row=>row.tag==='label' && !row.hidden);
    assert.equal(visible().length,2);
    get('new-analysis').listeners.click();
    await run('state.datasetTailLoad');
    assert.equal(visible().length,10);
    visible()[0].children[0].checked=true;
    get('analysis-dataset-filter').value='OLDER.trace';
    await get('analysis-dataset-filter').listeners.input();
    assert.equal(visible().length,10);
    const pager=get('dataset-selection').children.at(-1);
    await pager.children.at(-1).listeners.click();
    assert.equal(visible().length,2);
    assert.deepEqual(get('dataset-selection').querySelectorAll('input:checked').map(item=>item.value),['data-0']);
    return;
  }
  if(process.argv[3]==='--report-platform'){
    context.Option=class extends Element {constructor(label,value){super('option');this.textContent=label;this.value=value;}};
    run("state.project={id:'p',allowed_actions:['analyze']};state.activeTab='issues'");
    const issue={id:'feedback',revision:'abc',current_revision:'abc',artifact_id:'report',created:123,
      job_id:'job',category:'帧匹配',status:'待处理',author:'tester',description:'核对帧',updated:123,
      submitter:'张三',frame:{section:'guest',side:'baseline',index:21,key:'same key',label:'doFrame 42'}};
    route=async path=>({body:path==='/projects'?{items:[{id:'p',name:'Project'}]}:
      {items:[issue],states:['待处理','已解决'],categories:['帧匹配']}});
    await run('openIssues()');
    const card=get('issue-list').children[0];
    assert.match(text(card),/基线帧 · doFrame 42/);
    assert.match(text(card),/提交人 张三.*登录账号 tester/);
    const link=card.children[0].children.at(-1);
    assert.equal(link.href,'/reports/report');
    assert.equal(link.hash.get('issue_key'),'same key');
    assert.equal(link.hash.get('issue_side'),'baseline');
    const [summary,status,note,save]=card.children.at(-1).children;
    status.value='已解决';note.value='已核对';
    await save.listeners.click();
    const update=calls.find(entry=>entry.path==='/issues/feedback');
    assert.deepEqual(JSON.parse(update.body),{status:'已解决',resolution:'已核对',updated:123});
    return;
  }
  if(process.argv[3]==='--analysis-draft') {
    run("Object.assign(state,{user:{id:'u'},csrf:'csrf',project:{id:'p',allowed_actions:['analyze']},assistantConversation:'first',profiles:[{id:'profile'}],datasets:[{id:'data',status:'ready',assets:[],project_id:'p'}]});assistantConversations.push({id:'first',messages:[]},{id:'second',messages:[]})");
    const input=new Element('input');input.value='data';input.checked=true;get('dataset-selection').children=[input];
    run("state.profiles=[{id:'custom',project_id:'p',name:'专项验收'},{id:'profile',name:'默认分析'}];updateProfiles()");
    assert.equal(get('profile-select').value,'profile');
    get('profile-select').value='custom';run('updateProfiles()');assert.equal(get('profile-select').value,'custom');
    get('profile-select').value='profile';
    const apply=plan=>run('applyAssistantPlan('+JSON.stringify(plan)+',state.generation)');
    const submits=()=>calls.filter(call=>call.path==='/projects/p/jobs');
    await apply({action:'analysis',parameters:{dataset_ids:['data'],frame_platform:'harmony',analysis_kind:'startup',application_name:'样本'}});
    get('analysis-dialog-close').listeners.click();
    run("state.assistantConversation='second'");
    await apply({action:'analysis_draft',operation:'submit',execution:'auto'});
    assert.equal(submits().length,0);
    run("state.assistantConversation='first'");
    await apply({action:'analysis_draft',operation:'discard',execution:'confirm'});
    assert.ok(run("assistantConversations[0].analysisDraft"));
    await apply({action:'analysis_draft',operation:'edit',parameters:{frame_platform:'guest'}});
    assert.equal(get('platform-select').value,'guest');assert.equal(get('analysis-intent').value,'应用：样本');
    assert.equal(get('kind-select').value,'startup');assert.equal(submits().length,0);
    get('analysis-dialog-close').listeners.click();
    route=async()=>({body:{id:'created',status:'queued',items:[]}});
    await apply({action:'analysis_draft',operation:'submit',execution:'auto'});
    assert.equal(submits().length,1);
    const body=JSON.parse(submits()[0].body);
    assert.equal(body.kind,'startup');assert.equal(body.frame_platform,'guest');assert.deepEqual(body.dataset_ids,['data']);
    await apply({action:'analysis_draft',operation:'submit',execution:'auto'});
    assert.equal(submits().length,1);
    run("state.datasets=[{id:'data',name:'已选择',status:'ready',project_id:'p',assets:[]},{id:'second-data',name:'另一个 Trace',status:'ready',project_id:'p',assets:[]}];renderDatasets()");
    get('analysis-dataset-filter').value='second-data';
    get('analysis-dataset-filter').listeners.input();
    const dataRows=get('dataset-selection').children.filter(element=>element.tag==='label');
    assert.deepEqual(dataRows.map(element=>element.hidden),[true,false]);
    assert.deepEqual(get('dataset-selection').querySelectorAll('input:checked').map(element=>element.value),['data']);
    assert.match(formHtml,/<button data-tab="customize" aria-controls="tab-customize"/);
    assert.match(formHtml,/<section id="tab-customize" hidden/);
    let pluginEnabled=true;
    route=async (path,options)=>{
      if(path==='/agent/plugins/harmony_perf') {
        assert.equal(options.method,'PUT');pluginEnabled=JSON.parse(options.body).enabled;
        return {body:{name:'harmony_perf',enabled:pluginEnabled}};
      }
      return {body:path==='/agent/plugins'?{enabled:true,items:[{name:'harmony_perf',display_name:'Perf MCP（鸿蒙性能分析）',enabled:pluginEnabled}]}:{items:[]}};
    };
    run("tab('customize',true)");
    assert.equal(get('tab-customize').hidden,false);
    assert.equal(get('tab-assistant').hidden,true);
    await run("openCustomizeSection('plugins')");
    assert.equal(get('customize-skills').hidden,true);
    assert.equal(get('customize-plugins').hidden,false);
    assert.match(text(get('workbench-plugin-list')),/Perf MCP（鸿蒙性能分析）.*已启用/);
    const perfPlugin=get('workbench-plugin-list').children[0];
    get('catalog-search').value='没有这个插件';get('catalog-search').listeners.input();
    assert.equal(perfPlugin.hidden,true);
    assert.match(get('workbench-plugin-status').textContent,/没有匹配/);
    get('catalog-search').value='harmony_perf';get('catalog-search').listeners.input();
    assert.equal(perfPlugin.hidden,false);
    await perfPlugin.children[0].listeners.click();
    assert.equal(get('workbench-plugin-detail').open,true);
    assert.equal(get('workbench-plugin-toggle').textContent,'停用');
    await get('workbench-plugin-toggle').listeners.click();
    assert.match(text(get('workbench-plugin-list')),/可启用/);
    get('workbench-plugin-add').listeners.click();
    assert.equal(get('workbench-plugin-picker').open,true);
    await get('workbench-plugin-picker-list').children[0].children[0].listeners.click();
    assert.match(text(get('workbench-plugin-list')),/已启用/);
    await run("openCustomizeSection('skills')");
    assert.equal(get('customize-skills').hidden,false);
    assert.equal(get('customize-plugins').hidden,true);
    const perfetto=get('catalog-system-skills').children.find(item=>text(item).includes('Perfetto Trace 分析'));
    await perfetto.children[1].listeners.click();
    assert.equal(get('assistant-skills').open,true);
    assert.equal(get('assistant-skills').chosen,null);
    assert.equal(get('assistant-skill-name').value,'Perfetto Trace 分析');
    assert.match(get('assistant-skill-body').value,/Android.*Binder.*鸿蒙.*卓易通/);
    assert.match(get('assistant-skill-source-link').href,/perfetto.dev/);
    get('assistant-skill-close').listeners.click();
    for(const card of get('catalog-system-skills').children.filter(item=>!text(item).includes('Skill Creator'))) {
      await card.children[0].listeners.click();
      const skill=get('assistant-skill-body').value;
      for(const section of ['适用范围','输出与停止条件']) assert.ok(skill.includes(section),`${text(card)} missing ${section}`);
      assert.match(skill,/(调查|核验)步骤/);
      assert.ok(skill.length<=4096);
      get('assistant-skill-close').listeners.click();
    }
    get('assistant-skill-add').listeners.click();
    assert.equal(get('skill-creator-panel').hidden,false);
    assert.equal(get('assistant-skill-name').value,'');
    return;
  }
  await checkJobSearchPolling();
  if(process.argv[3]==='--job-search') return;
  const requestTimers=[];
  const idleTimer=context.setTimeout;
  context.setTimeout=(_,milliseconds)=>{requestTimers.push(milliseconds);return 1;};
  await run("request('/jobs/example/statistics?group=cause')");
  await run("request('/jobs/example/frame-matching')");
  await run("request('/jobs/example')");
  assert.deepEqual(requestTimers,[120000,120000,15000]);
  context.setTimeout=idleTimer;
  const summaryJob="({status:'running',report_artifact_id:'stable-report',progress:{execution_progress:{stage:'summarizing',finished:1,total:5}}})";
  assert.equal(run(`jobStatus(${summaryJob})`),'总结中');
  assert.match(text(run(`progressNode(${summaryJob})`)),/阶段报告已可下载，最终结论将在总结完成后发布/);
  assert.match(text(run("progressNode({status:'running',progress:{execution_progress:{stage:'summarizing',unit:'platforms',finished:1,total:2,platform_progress:{platform:'guest',finished:3,total:6}}}})")),/卓易通 · 已完成 3\/6 个操作/);
  assert.equal(run("jobStatus({status:'partial'})"),'已完成');
  assert.equal(run("jobStatus({status:'completed',progress:{execution_progress:{stage:'summary_finalization'}}})"),'已完成');
  run('registrationForm(true)');assert.equal(get('login-form').hidden,true);
  run('registrationForm(false)');assert.equal(get('login-form').hidden,false);
  const beforeLoginRoute=route;
  route=async()=>({status:401,body:{error_code:'invalid_credentials'}});
  get('login-username').value='personal';get('login-password').value='typed-password';
  const submitLogin=submitter=>get('login-form').listeners.submit({preventDefault(){},target:get('login-form'),submitter});
  await submitLogin(get('default-login'));
  assert.equal(calls.at(-1).path,'/login');
  assert.deepEqual(JSON.parse(calls.at(-1).body),{username:'guest',password:'guest123'});
  assert.match(get('notice').textContent,/默认账号不可用/);
  await submitLogin();
  assert.deepEqual(JSON.parse(calls.at(-1).body),{username:'personal',password:'typed-password'});
  assert.match(get('notice').textContent,/用户名或密码不正确/);
  route=beforeLoginRoute;
  run("state.user={id:'me',admin:false};state.datasets=[{id:'other',creator:'someone',creator_name:'同事',status:'ready'}];renderDatasetManager()");
  assert.match(text(get('data-manager')),/同事/);
  assert.doesNotMatch(text(get('data-manager')),/删除/);
  run('state.user.admin=true;renderDatasetManager()');
  assert.match(text(get('data-manager')),/删除/);
  run('state.user.admin=false');calls.length=0;

  run("state.datasets=[{id:'shared',name:'共享测试',source_type:'shared',status:'ready'},{id:'upload',creator:'me',name:'上传测试',source_type:'upload',status:'deletion_failed'},{id:'version',name:'版本测试',source_type:'version',status:'registered'}];renderDatasetManager()");
  assert.match(text(get('data-manager')),/共享测试.*共享目录.*上传测试.*重试删除.*版本获取/);
  const oldRequest=run('request'),oldLoad=run('loadDatasets'),oldCapacity=run('loadVersionDatasets');
  context.confirm=()=>false;
  await run("deleteDataset(state.datasets[0])");assert.equal(run('state.datasets.length'),3);
  let deletedPath,confirmation;
  context.confirm=message=>{confirmation=message;return true;};
  context.captureDelete=async(path,options)=>{deletedPath=path;assert.equal(options.method,'DELETE');return {deleted:true};};
  run("request=captureDelete;loadDatasets=async()=>{};loadVersionDatasets=async()=>{};state.datasetRoles={shared:'target'};state.recentDatasetIds=new Set(['shared'])");
  await run("deleteDataset(state.datasets[0])");
  assert.equal(deletedPath,'/datasets/shared');assert.match(confirmation,/共享目录源文件保持不变/);
  assert.equal(run('state.datasets.length'),2);assert.equal(run("state.recentDatasetIds.has('shared')"),false);
  assert.equal(run("state.datasetRoles.shared"),undefined);
  context.restoreRequest=oldRequest;context.restoreLoad=oldLoad;context.restoreCapacity=oldCapacity;
  run('request=restoreRequest;loadDatasets=restoreLoad;loadVersionDatasets=restoreCapacity;state.datasets=[]');
  run("$('source-select').value='link';$('source-select').dispatchEvent(new Event('change'))");
  assert.equal(get('link-form').hidden,false);assert.equal(get('upload-form').hidden,true);assert.equal(get('directory-form').hidden,true);
  const oldJobs=run('loadJobs');const linkRequests=[];
  context.admitLink=async(path,options)=>{linkRequests.push({path,...options});if(linkRequests.length===1)throw Error('temporary');return {id:'link-dataset',job:{id:'link-job'}};};
  run("request=admitLink;loadDatasets=async()=>{};loadJobs=async()=>{};state.project={id:'p'};$('link-urls').value='http://files/trace.sys';$('link-name').value=''");
  await assert.rejects(run('submitLinks()'),/temporary/);await run('submitLinks()');
  assert.equal(linkRequests[0].path,'/projects/p/download-links');
  assert.equal(linkRequests[0].body.request_key,linkRequests[1].body.request_key);
  // Ingestion carries no target/baseline role; the analysis request decides it.
  assert.equal(linkRequests[1].body.links.length,1);
  assert.equal(linkRequests[1].body.links[0].url,'http://files/trace.sys');
  assert.equal(linkRequests[1].body.links[0].side,undefined);
  assert.equal(run("state.recentDatasetIds.has('link-dataset')"),true);
  assert.match(text(run("progressNode({status:'running',progress:{phase:'download',downloaded_files:0,total_files:1,current_file:'trace.sys',downloaded_bytes:1048576}})")),/trace.sys.*1.0 MiB/);
  context.restoreJobs=oldJobs;run('request=restoreRequest;loadDatasets=restoreLoad;loadJobs=restoreJobs;state.project=null');
  const rich=run('conversationMessage("## 核心问题\\n\\n**布局高负载**影响 103 帧。\\n\\n- 检查 `RV OnLayout`\\n- 优先优化布局\\n\\n<script>alert(1)</script>").children[0]');
  assert.equal(rich.children[0].tag,'h3');
  assert.equal(rich.children[1].children[0].tag,'strong');
  assert.equal(rich.children[2].tag,'ul');
  assert.match(text(rich),/<script>alert\(1\)<\/script>/);
  assert.equal(rich.children.some(x=>x.tag==='script'),false);
  const links=run('conversationMessage("[危险](javascript:alert) [报告](https://example.com/report)").children[0]');
  assert.equal(links.children[0].children.filter(x=>x.tag==='a').length,1);
  const table=run('conversationMessage("| 根因 | 帧数 |\\n| --- | --- |\\n| **布局** | 103 |").children[0]');
  assert.equal(table.children[0].className,'chat-table-wrap');
  assert.equal(table.children[0].children[0].tag,'table');
  const orphanRows=[
    '\\| measure 切片可见历时 | 2 次，合计 281.635 ms，clipped=1 | 2 次，合计 174.291 ms，clipped=0 | 合计差 107.344 ms [2] |',
    '\\| measure 的单次可见区间 | 3186521201000→3186801914000（280.713 ms） | — | 尾段 0.922 ms [2] |',
    '\\| measure 的 running 片段数 | 1567 段，合计 178.12 ms | 843 段，合计 134.776 ms | 运行增加 [2] |',
    '\\| 最大单条锁竞争排他睡眠 | InternTable lock 10.273 ms | 1.223 ms | A\\|B [2] |'];
  const orphanReply=['部分解释与所引样本不一致，已略去。','measure 运行增加 43.344 ms [2]。',...orphanRows,'- 不能相加。'].join('\n');
  const recovered=context.conversationMessage(orphanReply).children[0];
  assert.deepEqual(recovered.children.map(x=>x.tag),['p','div','ul']);
  const recoveredTable=recovered.children[1].children[0];
  assert.deepEqual(recoveredTable.children.find(x=>x.tag==='tbody').children.map(r=>r.children.length),[4,4,4,4]);
  assert.match(text(recoveredTable),/measure 已记录的总时长.*281.635 ms，记录不完整.*174.291 ms，未截断.*A\|B/);
  assert.match(text(recoveredTable),/每次调用的起止时间.*分几段运行.*1567 段.*单次锁竞争中最长的睡眠时间/);
  assert.doesNotMatch(text(recoveredTable),/clipped=|排他睡眠|片段数|切片可见历时/);
  assert.equal(recovered.dataset.rawText,orphanReply);
  assert.equal(context.conversationMessage('正文 A | B\n另一个 A | B').children[0].children[0].tag,'p');
  assert.equal(context.conversationMessage('```\n'+orphanReply+'\n```').children[0].children[0].tag,'pre');
  const frameLabel='报告选帧 [2]，Trace 快查实测';
  const frameWindow='VSync 12 · TID 13 · 整帧 [0, 9000000) ns（仅据可见记录）（调度覆盖 8.99 ms / 9 ms，缺口未知）';
  const frameHeader=frameLabel+'\n'+frameWindow+'\n';
  const frameRows='名称 | 运行 | 等 CPU | 睡眠 | 阻塞\nmeasure | 4 ms | 1 ms | 2 ms | 0 ms';
  const frameStates='运行 5 ms，等 CPU 1 ms，睡眠 2 ms，阻塞 0 ms，I/O 等待 0.99 ms';
  const subtotal=frameLabel+'\nVSync 12，TID 13，报告窗口 9 ms。\n裁片调度覆盖 8 ms，running 5 ms，runnable 1 ms，sleep 2 ms，blocked 0 ms。\n原生量测仅读到部分记录。\n上述调度状态未覆盖 1 ms，未覆盖部分原因未知。';
  const reply=[frameHeader+frameRows,frameHeader+frameStates,subtotal,'结论〔[3]〕'].join('\n\n');
  const answerNode=context.conversationMessage(reply);
  context.appendInquirySources(answerNode,[{reference:2,text:'<script>证据</script>'},{reference:3,text:'根因'}]);
  const rendered=answerNode.children[0];
  assert.equal(rendered.dataset.rawText,reply);
  assert.deepEqual(rendered.children.filter(x=>x.className==='chat-table-wrap').map(x=>x.children[0].children[1].children[0].children.length),[5,5]);
  assert.equal(text(rendered).match(/VSync 12/g).length,1);
  assert.doesNotMatch(text(rendered),/未覆盖 1 ms|<script>/);
  assert.match(text(rendered),/I\/O 等待.*0\.99 ms.*measure/);
  assert.doesNotMatch(text(rendered),/报告选帧|Trace 快查|TID 13|9000000|调度覆盖/);
  const pair=frameLabel+'\n目标 '+frameWindow+'\n确认基线 '+frameWindow.replace('VSync 12','VSync 10')+'\n';
  const clipped=pair+'目标 | 基线 | 差值 | 目标有裁剪 | 基线有裁剪\n--- | --- | --- | --- | ---\n5 ms | 3 ms | 2 ms | 1 | 0\nclipped=1 仅为窗口内片段。';
  const clippedView=context.conversationMessage(clipped).children[0];
  assert.match(text(clippedView),/目标是否截断.*基线是否截断.*5 ms.*3 ms.*2 ms.*是.*否.*只统计了所选时间范围内的部分/);
  assert.doesNotMatch(text(clippedView),/clipped/);
  assert.equal(clippedView.dataset.rawText,clipped);
  assert.match(text(context.conversationMessage(frameHeader+'名称 | clipped\n--- | ---\nmeasure | 1')),/是否截断.*measure.*是/);
  const locks='n | lock | max | first | last\n--- | --- | --- | --- | ---\n4 | 5 ms | 2 ms | 6000 ms | 6007 ms';
  const states='state | n | overlap\n--- | --- | ---\nsleep | 3 | 2 ms';
  const delta='target_running | baseline_running | 差值\n--- | --- | ---\n5 ms | 3 ms | 2 ms。补充说明';
  const multiple='锁竞争记录\n'+frameHeader+locks+'\n'+frameHeader+states+'\n\n比较结果 '+pair+delta;
  const compact=context.conversationMessage(multiple).children[0];
  assert.equal(compact.dataset.rawText,multiple);
  assert.match(text(compact),/锁竞争记录.*VSync 12.*记录数.*锁竞争累计时长.*单次最长.*5 ms.*2 ms/s);
  assert.match(text(compact),/线程状态.*重叠时长.*睡眠.*比较结果.*目标 VSync 12 · 基线 VSync 10.*目标运行.*基线运行/s);
  assert.doesNotMatch(text(compact),/6000 ms|6007 ms|TID |9000000|调度覆盖|快查实测/);
  const comparison=pair+'target_onrun | baseline_onrun | 差值 | target_onsleep | baseline_onsleep | delta_sleep\n--- | --- | --- | --- | --- | ---\n5 ms | 4 ms | 1 ms | 2 ms | 1 ms | 1 ms';
  assert.match(text(context.conversationMessage(comparison)),/运行重叠差值.*目标睡眠重叠.*基线睡眠重叠.*睡眠差值/);
  assert.equal(compact.children.at(-1).tag,'p');
  assert.match(text(compact.children.at(-1)),/补充说明/);
  assert.match(text(context.conversationMessage(frameHeader.replace('整帧','自选区间')+locks)),/自选区间/);
  const windowEvidence=frameHeader.replace('整帧','自选区间')+'state | n | dur\n--- | --- | ---\nrunnable | 5 | 8 ms\nrunning | 1 | 0.99 ms';
  const selectedWindow=context.conversationMessage(windowEvidence).children[0];
  assert.equal(selectedWindow.dataset.rawText,windowEvidence);
  assert.match(text(selectedWindow),/VSync 12.*TID 13.*自选区间.*缺口未知.*线程状态.*记录数.*时长.*等 CPU.*8 ms.*运行.*0.99 ms/s);
  assert.doesNotMatch(text(selectedWindow),/报告选帧|Trace 快查|9000000|runnable/);
  const [frameRef,rootRef]=rendered.children.flatMap(x=>x.children).filter(x=>x.className==='chat-ref');
  frameRef.listeners.click();
  assert.equal(frameRef.attrs['aria-expanded'],'true');
  assert.match(text(rendered),/<script>证据<\/script>/);
  frameRef.listeners.click();
  assert.doesNotMatch(text(rendered),/证据/);
  rootRef.listeners.click();
  assert.match(text(rendered),/根因/);
  for(const distinct of [subtotal.replace('TID 13','TID 99'),subtotal.replace('running 5','running 4'),subtotal+'\n其他发现']){
    assert.match(text(context.conversationMessage(reply.replace(subtotal,distinct))),/裁片调度覆盖/);
  }
  assert.match(text(context.conversationMessage('```\n'+reply+'\n```')),/未覆盖 1 ms/);
  const escaped=context.conversationMessage('名称 | 运行\n--- | ---\na\\|b | 1 ms');
  assert.match(text(escaped),/a\|b/);
  const plain=run('conversationMessage("**用户原始输入**",true).children[0]');
  assert.equal(plain.textContent,'**用户原始输入**');
  const savedRich=JSON.parse(run('JSON.stringify(conversationSnapshot({transcript:[conversationMessage("**重点**\\n\\n下一段")]}))'));
  assert.equal(savedRich.messages[0].content,'**重点**\n\n下一段');
  await checkChatCopy();
  run('renderChatText(conversationMessage("旧内容").children[0],"**流式更新**")');
  const messageLog=get('assistant-messages'),latestButton=get('assistant-scroll-latest');
  const phaseActivity=run('assistantActivity({busy:true})');
  phaseActivity.finding({title:'报告摘录 · 12345678',message:'目标与基线持平'});
  phaseActivity.update('继续核对');
  phaseActivity.finding({title:'操作统计',message:'<b>布局</b> 16 条'});
  const stages=phaseActivity.element.children.find(el=>el.className==='chat-findings');
  assert.equal(stages.children.length,2);
  assert.match(text(stages.children[0]),/阶段发现 1 .*12345678.*目标与基线持平/);
  assert.equal(stages.children[1].children[1].textContent,'<b>布局</b> 16 条');
  phaseActivity.finish(true);
  assert.match(text(phaseActivity.element),/完整答复/);
  context.phaseElement=phaseActivity.element;
  assert.equal(run('conversationSnapshot({transcript:[phaseElement]}).messages.length'),0);
  const stoppedActivity=run('assistantActivity({busy:true})');
  stoppedActivity.finding({title:'已发布单帧诊断',message:'已经取得的证据'});
  stoppedActivity.finish();
  stoppedActivity.finding({title:'晚到',message:'不可追加'});
  assert.match(text(stoppedActivity.element),/已经取得的证据.*本轮未完成/);
  assert.doesNotMatch(text(stoppedActivity.element),/完整答复|不可追加/);
  messageLog.replaceChildren(...messageLog.children.filter(el=>el!==phaseActivity.element && el!==stoppedActivity.element));
  messageLog.scrollHeight=1000;messageLog.clientHeight=300;messageLog.scrollTop=100;
  run('updateAssistantScrollButton()');assert.equal(latestButton.hidden,false);
  latestButton.dispatchEvent({type:'click'});assert.equal(messageLog.scrollTop,1000);assert.equal(latestButton.hidden,true);
  messageLog.scrollTop=690;messageLog.dispatchEvent({type:'scroll'});assert.equal(latestButton.hidden,true);
  messageLog.scrollTop=400;messageLog.dispatchEvent({type:'scroll'});assert.equal(latestButton.hidden,false);
  messageLog.scrollHeight=300;messageLog.scrollTop=0;run('updateAssistantScrollButton()');assert.equal(latestButton.hidden,true);
  context.TextDecoder=TextDecoder;
  const wire=Buffer.from(JSON.stringify({type:'text',text:'中文回答'})+'\n'+JSON.stringify({type:'result',result:{plan:{action:'chat',reply:'中文回答'}}})+'\n');
  route=async()=>({stream:[wire.subarray(0,29),wire.subarray(29,31),wire.subarray(31)]});
  context.streamEvents=[];
  const streamed=await run("request('/assistant/stream',{method:'POST',body:{message:'test'},onEvent:event=>streamEvents.push(event)})");
  assert.equal(streamed.plan.reply,'中文回答');assert.equal(context.streamEvents[0].text,'中文回答');
  route=async path=>path==='/bootstrap'?{body:{user:null,csrf:''}}:{body:{items:[]}};
  context.statisticsData={job_id:'job-'+'a'.repeat(32),query:{group:'application',metric:'count',side:'target',chart:'bar'},group_label:'应用',metric_label:'记录数',unit:'条',observation_count:5,scope:'去重口径',accounting:'影响口径',rows:[
    {name:'应用A',side:'target',count:3,duration_ms:90,impact_ms:20,impact_known_count:2},
    {name:'应用B',side:'target',count:2,duration_ms:40,impact_ms:10,impact_known_count:1}]};
  const statisticsAnswer=run("assistantMessage('统计')");context.statisticsAnswer=statisticsAnswer;run('renderStatistics(statisticsAnswer,statisticsData)');
  const statisticsBox=statisticsAnswer.children[2],statisticsControls=statisticsBox.children[0],statisticsPlot=statisticsBox.children[2];
  assert.equal(statisticsPlot.children[0].tag,'svg');
  assert.equal(statisticsBox.children[3].children[0].children[1].children.length,2);
  assert(!statisticsControls.children.some(item=>item.attrs['aria-label']==='图表类型'));
  statisticsControls.children[1].value='应用A';statisticsControls.children[1].listeners.input();assert.equal(statisticsBox.children[3].children[0].children[1].children.length,1);
  assert.equal(statisticsPlot.hidden,true);
  assert.match(run("statisticsCsv([{name:'=bad',side:'target',count:1,duration_ms:2,impact_ms:0,impact_known_count:0}],'应用')"),/"'=bad"/);
  assert.equal(statisticsAnswer.statisticsRef.job_id,context.statisticsData.job_id);
  // The server permits resume for compatible saved work even after an engine change.
  const compatible=run("jobActions({id:'compatible',kind:'analysis',error_code:'analysis_engine_changed',allowed_actions:['resume','rerun']})");
  const resumeCompatible=compatible.children.find(item=>item.tag==='button' && item.textContent==='恢复原任务');
  const beforeCompatible=calls.length;
  await resumeCompatible.listeners.click();
  assert(calls.slice(beforeCompatible).some(call=>call.path==='/jobs/compatible/resume' && call.method==='POST'));
  const changed=run("jobActions({id:'old',kind:'analysis',error_code:'analysis_engine_changed',allowed_actions:['rerun']})");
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
  assert.equal(get('login-title').textContent,'注册 codrax workbench 账号');
  get('login-open').listeners.click();assert.equal(get('login-title').textContent,'登录 codrax workbench');
  get('register-open').listeners.click();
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
  const versions={workbench:'0.1.20261225',workbench_revision:'fedcba9876543210',workbench_date_source:'build',codrax_agent:[{version:'0.1.20261224',revision:'0123456789ab'},{version:'dev',revision:'abcdef123456'},null]};
  route=async path=>({body:path==='/workspace'?{id:'p',allowed_actions:['analyze']}:path==='/capabilities'?{versions}:{items:[]}});
  await run("enter({user:{id:'u',username:'synthetic'},csrf:'csrf'})");
  assert.equal(get('workbench-version').textContent,'v0.1.20261225 · fedcba98');
  assert.match(get('workbench-version').title,/构建日期.*UTC.*\nGit 提交 fedcba9876543210/);
  const [releaseAgent,devAgent,unknownAgent]=get('agent-version').children;
  assert.equal(releaseAgent.textContent,'0.1.20261224');
  assert.equal(releaseAgent.children[0].textContent.trim(),'Git 01234567');
  assert.match(releaseAgent.title,/Git 提交 0123456789ab/);
  assert.equal(devAgent.textContent,'开发版');
  assert.equal(devAgent.children[0].textContent.trim(),'Git abcdef12');
  assert.equal(unknownAgent.textContent,'未知');
  if(process.argv[3]==='--versions') {
    versions.workbench_dirty=true;
    await run("enter({user:{id:'u',username:'synthetic'},csrf:'csrf'})");
    assert.equal(get('workbench-version').textContent,'v0.1.20261225 · fedcba98-dirty');
    versions.workbench_dirty=false;
    versions.workbench_revision=null;
    await run("enter({user:{id:'u',username:'synthetic'},csrf:'csrf'})");
    assert.equal(get('workbench-version').textContent,'v0.1.20261225 · Git 未知');
    return;
  }
  const previousDatasetRoute=route;
  const newestDatasets=Array.from({length:20},(_,i)=>({id:'recent-'+i,project_id:'p',status:'ready',created:100+i,name:'Recent '+i}));
  run("state.datasets=[{id:'older-version',project_id:'p',source_type:'version',status:'ready',auxiliary_preparation_required:true,download_on_analysis:true,created:1,name:'Prepared version'}];state.datasetPage=0");
  route=async path=>({body:path.includes('cursor=older')?{items:[]}:{items:newestDatasets,next_cursor:'older'}});
  await run('loadDatasets()');
  assert.equal(run("state.datasets.some(data=>data.id==='older-version')"),true);
  assert(get('dataset-selection').querySelectorAll('input').some(input=>input.value==='older-version'));
  run("chooseDatasetForAnalysis('older-version')");
  assert.equal(get('dataset-selection').querySelectorAll('input:checked')[0].value,'older-version');
  route=async()=>({body:{items:[{id:'older-version',project_id:'p',source_type:'version',status:'preparing',created:1,name:'Prepared version'}],next_cursor:'next'}});
  await run('loadDatasets(true)');
  assert.equal(run("state.datasets.find(data=>data.id==='older-version').status"),'preparing');
  assert(!get('dataset-selection').querySelectorAll('input').some(input=>input.value==='older-version'));
  run("state.datasets=[];state.datasetCursor=null;state.datasetPage=0;tab('jobs')");route=previousDatasetRoute;
  run("state.datasets=[{id:'registered-version',project_id:'p',status:'registered',download_on_analysis:true,sides:['target'],name:'Version'}];renderDatasets()");
  assert.equal(get('dataset-selection').children.filter(x=>x.className==='check').length,1);
  assert.equal(get('dataset-selection').children.filter(x=>x.className==='row').length,1);
  await run("chooseDatasetForAnalysis('registered-version')");
  assert.equal(get('dataset-selection').querySelectorAll('input:checked')[0].value,'registered-version');
  run("state.savedDatasetPageTest=state.datasets;state.datasets=Array.from({length:25},(_,i)=>({id:'page-'+i,status:'ready',name:'Trace '+i}));state.datasetPage=0;renderDatasets()");
  assert.equal(get('dataset-selection').children.filter(x=>x.className==='check' && !x.hidden).length,10);
  run("document.getElementById('dataset-selection').querySelectorAll('input')[0].checked=true;state.datasetRoles['page-0']='baseline';state.datasetPage=1;renderDatasets()");
  assert.equal(get('dataset-selection').children.filter(x=>x.className==='check' && !x.hidden).length,10);
  assert.equal(get('dataset-selection').querySelectorAll('input:checked')[0].value,'page-0');
  assert.equal(run("state.datasetRoles['page-0']"),'baseline');
  run("state.datasets=state.savedDatasetPageTest;state.datasetPage=0;renderDatasets()");
  run("state.datasets[0].download_on_analysis=false;renderDatasets();tab('jobs')");
  assert.equal(get('dataset-selection').querySelectorAll('input').length,0);
  run("state.profiles=[{id:'original-profile',name:'基础规则（无模型）'}];updateProfiles()");
  assert.equal(get('profile-select').children[0].textContent,'默认分析');assert.equal(get('profile-select').children[0].value,'original-profile');
  assert(run("assistantAnalysisSummary({profile_id:'original-profile',dataset_ids:[],history_ids:[],windows:[],kind:'trace',mode:'frame_duration',frame_platform:'aosp'})").includes('分析配置：默认分析'));
  assert(!run("assistantAnalysisSummary({profile_id:'original-profile',dataset_ids:[],history_ids:[],windows:[],kind:'trace',mode:'frame_duration',frame_platform:'aosp'})").includes('无模型'));
  const runningTask=run("assistantJobProgress({id:'layout-job',status:'running',trace_names:['demo.ftrace'],progress:{phase:'parse',execution_progress:{finished:1,total:2,stage:'parse'}}})");
  assert.match(text(runningTask),/查看任务/);assert(!text(runningTask).includes('查看报告'));
  assert.match(text(runningTask),/分析任务/);assert.equal(runningTask.dataset.status,'running');
  assert.equal(runningTask.children.filter(x=>x.className==='chat-task-heading').length,1);
  run("state.jobs=[{id:'layout-job',status:'completed',progress:{phase:'publication'}}];updateAssistantJobs()");
  assert.match(text(runningTask),/查看报告/);
  assert.equal(runningTask.dataset.status,'completed');
  assert.equal(runningTask.children.filter(x=>x.className==='chat-task-heading').length,1);
  assert.equal(get('tab-jobs').hidden,false);assert.equal(get('tab-datasets').hidden,true);
  // Toolbar refresh updates this page, not the login/bootstrap navigation.
  get('job-search').value='demo';get('job-status-filter').value='running';
  const refreshGeneration=run('state.generation'),refreshStart=calls.length;
  await get('refresh').listeners.click();
  assert.deepEqual(calls.slice(refreshStart).map(x=>x.path),['/jobs?limit=20&q=demo&status=running']);
  assert.equal(run('state.activeTab'),'jobs');assert.equal(run('state.generation'),refreshGeneration);
  assert.equal(get('tab-jobs').hidden,false);assert.equal(get('tab-assistant').hidden,true);
  assert.equal(get('job-search').value,'demo');assert.equal(get('job-status-filter').value,'running');
  assert.equal(get('refresh').disabled,false);
  run("state.selectedJob='conversation-report';state.detailJob='open-detail';$('job-detail').hidden=false;$('job-detail-backdrop').hidden=false");
  get('job-detail-backdrop').listeners.click();
  assert.equal(get('job-detail').hidden,true);assert.equal(get('job-detail-backdrop').hidden,true);
  assert.equal(run('state.detailJob'),null);assert.equal(run('state.selectedJob'),'conversation-report');
  run("notice('已提交')");get('notice').listeners.click();assert.equal(get('notice').textContent,'');
  assert.match(css,/body>#notice[^}]*top:50%;left:50%/);
  assert.match(css,/\.detail\{top:50%;left:50%[^}]*border-radius:24px/);
  // The old side-drawer override must not move the centered panel above the viewport.
  assert.doesNotMatch(css,/body:has\(#workspace:not\(\[hidden\]\)\)\s+\.detail\{top:0\}/);
  get('job-search').value='';get('job-status-filter').value='';
  run("tab('codrax')");assert.equal(get('tab-cluster').hidden,false);assert.equal(get('tab-jobs').hidden,true);assert.equal(get('page-title').textContent,'集群监控');run("tab('jobs')");assert.equal(get('tab-cluster').hidden,true);
  for(const source of ['directory','version','upload']) {
    get('source-select').value=source;get('source-select').listeners.change();
    assert.equal(get('upload-form').hidden,source!=='upload');assert.equal(get('directory-form').hidden,source!=='directory');assert.equal(get('version-source').hidden,source!=='version');
  }
  run("openWorkbenchTab('jobs');openWorkbenchTab('datasets')");
  await new Promise(resolve=>setImmediate(resolve));
  assert(calls.some(x=>x.path==='/jobs?limit=20'));assert(calls.some(x=>x.path==='/datasets?limit=20&poll=true'));
  run("state.datasets=[{id:'data-new',name:'new-trace.sys',project_id:'p',status:'ready',created:1791500000,sides:['target'],assets:[]},{id:'data-old',name:'old-trace.sys',project_id:'p',status:'ready',sides:['baseline'],assets:[]},{id:'data-pending',name:'pending.sys',status:'preparing',assets:[]}];state.recentDatasetIds=new Set(['data-new']);renderDatasets()");
  assert.match(text(get('dataset-selection')),/new-trace.sys/);
  assert.match(text(get('dataset-selection')),/本次接入/);assert.match(text(get('dataset-selection')),/基线/);
  run("chooseDatasetForAnalysis('data-new')");
  assert.deepEqual(get('dataset-selection').querySelectorAll('input:checked').map(x=>x.value),['data-new']);
  assert.equal(get('tab-analysis').hidden,false);assert.throws(()=>run("chooseDatasetForAnalysis('data-pending')"),/尚未准备/);
  run("state.datasets.find(data=>data.id==='data-new').test_cases=['music','camera'];state.datasets.find(data=>data.id==='data-old').test_cases=['music'];renderDatasets()");
  assert.deepEqual(get('analysis-test-case').children.map(option=>option.value),['camera','music']);
  get('profile-select').value='profile';get('kind-select').value='startup';
  assert.equal(run('analysisDraft().test_case_names'),undefined);
  get('analysis-test-case-open').listeners.click();get('case-picker-clear').listeners.click();
  assert.equal(get('case-picker-confirm').disabled,false);
  get('case-picker-confirm').listeners.click();
  assert.equal(get('case-picker-dialog').open,false);
  assert.equal(run('analysisDraft().test_case_names'),undefined);
  get('kind-select').value='trace';get('mode-select').value='present_fence';get('kind-select').listeners.change();
  assert.throws(()=>run('analysisDraft()'),/请至少选择一个测试用例/);
  get('analysis-test-case').children.forEach(option=>option.selected=true);
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['camera','music']);
  // Checkbox dialog edits are a draft; search/bulk actions need no modifiers.
  get('analysis-test-case-open').listeners.click();
  assert.equal(get('case-picker-dialog').open,true);
  run('updateTestCases()');assert.equal(get('case-picker-dialog').open,true); // unchanged poll must not dismiss edits
  get('case-picker-clear').listeners.click();
  run('updateTestCases()');assert.equal(get('case-picker-dialog').open,true);
  assert.equal(get('case-picker-status').textContent,'请至少选择一个用例');
  assert.equal(get('case-picker-confirm').disabled,true);
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['camera','music']);
  get('case-picker-search').value='MUSIC';get('case-picker-search').listeners.input();
  assert.equal(get('case-picker-list').querySelectorAll('input').length,1);
  get('case-picker-all').listeners.click();get('case-picker-confirm').listeners.click();
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['music']);
  assert.equal(get('analysis-test-case-count').textContent,'已选 1 个用例');
  get('analysis-test-case-open').listeners.click();
  const camera=get('case-picker-list').querySelectorAll('input').find(input=>input.value==='camera');
  camera.checked=true;camera.listeners.change();
  assert.equal(get('case-picker-status').textContent,'已选择 2 个用例');
  get('case-picker-cancel').listeners.click();
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['music']);
  get('analysis-test-case-open').listeners.click();
  get('case-picker-search').value='absent';get('case-picker-search').listeners.input();
  assert.equal(get('case-picker-all').disabled,true);
  assert.equal(get('case-picker-list').querySelectorAll('input').length,0);
  get('case-picker-clear').listeners.click();get('case-picker-confirm').listeners.click();
  assert.equal(get('case-picker-dialog').open,true);
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['music']);
  get('case-picker-cancel').listeners.click();
  get('analysis-intent').value='应用：微信\n核查与相册交互时的调度延迟';
  assert.equal(run('analysisDraft().application_name'),'微信');
  assert.equal(run('analysisDraft().analysis_intent'),'核查与相册交互时的调度延迟');
  get('analysis-intent').value='核查微信与相册交互时的调度延迟';
  assert.equal(run('analysisDraft().application_name'),undefined);
  get('analysis-intent').value='';
  get('analysis-test-case-open').listeners.click();get('case-picker-all').listeners.click();get('case-picker-confirm').listeners.click();
  get('analysis-test-case-open').listeners.click();
  run("state.datasetRoles['data-old']='baseline';document.getElementById('dataset-selection').querySelectorAll('input').find(input=>input.value==='data-old').checked=true;updateTestCases()");
  assert.equal(get('case-picker-dialog').open,false); // a different dataset invalidates only the draft
  assert.deepEqual(get('analysis-test-case').children.map(option=>option.value),['music']);
  assert.equal(get('analysis-test-case').children[0].selected,true);
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['music']);
  assert.equal(run('analysisDraft().analysis_intent'),undefined);
  assert.equal(get('analysis-intent-field').hidden,false);
  get('analysis-intent').value='  对比首次滑动 Layout 调用  ';
  assert.equal(run('analysisDraft().analysis_intent'),'对比首次滑动 Layout 调用');
  get('analysis-intent').value='';
  run("state.datasets.find(data=>data.id==='data-old').test_cases=['other'];updateTestCases()");
  assert.equal(get('analysis-test-case').children.length,0);assert.equal(get('analysis-test-case').disabled,true);
  assert.throws(()=>run('analysisDraft()'),/目标与基线没有共同用例/);
  get('kind-select').value='startup';get('kind-select').listeners.change();
  assert.equal(get('analysis-submit').disabled,false);
  assert.equal(get('analysis-intent-field').hidden,false);
  get('analysis-intent').value='应用：微信';
  assert.equal(run('analysisDraft().application_name'),'微信');
  assert.equal(run('analysisDraft().analysis_intent'),undefined);
  get('analysis-intent').value='';
  assert.equal(run('analysisDraft().test_case_names'),undefined);
  get('kind-select').value='trace';get('kind-select').listeners.change();
  run("state.datasets.find(data=>data.id==='data-old').test_cases=[];updateTestCases()");
  assert.equal(get('analysis-submit').disabled,false);
  assert.equal(run('analysisDraft().test_case_names'),undefined);
  run("state.datasets.find(data=>data.id==='data-old').test_cases=['music'];updateTestCases()");
  run("chooseDatasetForAnalysis('data-new');state.datasets.find(data=>data.id==='data-new').test_cases=Array.from({length:21},(_,i)=>'case'+i);updateTestCases()");
  assert.throws(()=>run('analysisDraft()'),/请至少选择一个测试用例/);
  get('analysis-test-case-open').listeners.click();get('case-picker-all').listeners.click();
  assert.equal(alerts.length,1);
  assert.match(alerts[0],/超过 20 个.*LLM 超时.*成功率.*时长/);
  get('case-picker-all').listeners.click();get('case-picker-search').listeners.input();
  assert.equal(alerts.length,1); // no repeated warning while still above the threshold
  assert.match(get('case-picker-status').textContent,/超过 20 个.*LLM 超时.*成功率.*时长/);
  assert.equal(get('case-picker-confirm').disabled,false);
  get('case-picker-confirm').listeners.click();
  assert.equal(run('analysisDraft().test_case_names.length'),21);
  assert.equal(get('analysis-test-case-warning').hidden,false);
  get('analysis-test-case-open').listeners.click();
  const boundaryCase=get('case-picker-list').querySelectorAll('input')[0];boundaryCase.checked=false;boundaryCase.listeners.change();
  assert.doesNotMatch(get('case-picker-status').textContent,/LLM/);
  assert.equal(alerts.length,1); // reopening and reducing to 20 need no popup
  boundaryCase.checked=true;boundaryCase.listeners.change();
  assert.equal(alerts.length,2); // selecting the 21st case warns again
  boundaryCase.checked=false;boundaryCase.listeners.change();
  get('case-picker-confirm').listeners.click();
  assert.equal(run('analysisDraft().test_case_names.length'),20);
  assert.equal(get('analysis-test-case-warning').hidden,true);
  run("state.datasets.find(data=>data.id==='data-new').test_cases=['music','camera'];updateTestCases()");
  run("chooseDatasetForAnalysis('data-new')");get('kind-select').value='trace';
  assert.equal(get('kind-select').children.length,2);
  run("state.datasets.push({id:'data-excel',name:'windows.xlsx',project_id:'p',status:'ready',has_excel_windows:true,assets:[]});renderDatasets();chooseDatasetForAnalysis('data-excel')");
  assert.equal(get('kind-select').children.length,2);
  get('profile-select').value='profile';get('mode-select').value='frame_duration';
  get('kind-select').value='trace';assert.equal(run('analysisDraft().kind'),'fence-gap');
  // Excel windows are analysed as fence gaps, so that threshold is the one offered.
  assert.equal(get('fence-gap-threshold-field').hidden,false);
  assert.equal(get('duration-threshold-field').hidden,true);
  get('fence-gap-threshold-number').value='45';
  assert.equal(run('analysisDraft().fence_gap_threshold_ms'),45);
  assert.equal(run('analysisDraft().analysis_intensity'),'medium');
  get('analysis-intensity').value='high';assert.equal(run('analysisDraft().analysis_intensity'),'high');
  assert.match(run('assistantAnalysisSummary(analysisDraft())'),/分析强度：高/);
  assert.doesNotMatch(run('assistantAnalysisSummary(analysisDraft())'),/10%|30%|参与度/);
  get('analysis-intensity').value='medium';
  assert.deepEqual(JSON.parse(run('JSON.stringify(analysisDraft().windows)')),[]);
  get('kind-select').value='startup';assert.equal(run('analysisDraft().kind'),'startup');
  assert.equal(get('mode-field').hidden,true);assert.equal(get('mode-select').disabled,true);
  assert.equal(run('analysisDraft().mode'),undefined);assert.match(get('analysis-input-help').textContent,/时间窗启动分析/);
  await run("fillAssistantAnalysis({analysis_kind:'trace'})");assert.equal(run('analysisDraft().kind'),'fence-gap');
  get('kind-select').value='startup';run("chooseDatasetForAnalysis('data-new')");assert.equal(get('kind-select').value,'startup');assert.equal(get('kind-select').children.length,2);
  get('analysis-test-case').children[0].selected=true;run('updateTestCaseSummary()');
  get('profile-select').value='profile';assert.equal(run('analysisDraft().kind'),'startup');
  assert.match(get('analysis-input-help').textContent,/雷达启动分析/);
  context.progressJob={status:'running',progress:{execution_progress:{stage:'parse',finished:3,total:10}}};
  assert.match(text(run("progressNode({status:'running',progress:{execution_progress:{stage:'deep_representatives',finished:1,total:3}}})")),/代表帧深度分析.*1\/3/);
  assert.equal(run("stageLabel('deep_population_validation_round_2')"),'全量深度校验 · 第 2 轮');
  assert.equal(run("stageLabel('future_internal_stage')"),'处理中');
  assert.match(text(run("progressNode({status:'running',progress:{phase:'prepare',current_file:'sample.ftrace',execution_progress:{stage:'input_hash',finished:2,total:5,unit:'files'}}})")),/正在哈希.*2\/5 个文件.*sample.ftrace/);
  assert.match(text(run("progressNode({status:'running',progress:{phase:'prepare',current_file:'sample.sys',execution_progress:{stage:'input_identity',finished:0,total:1,unit:'files'}}})")),/校验文件身份.*0\/1 个文件.*sample.sys/);
  assert.equal(run("jobStatus({status:'future_internal_status'})"),'状态待确认');
  const taskProgress=run('progressNode(progressJob)');assert.match(text(taskProgress),/3\/10 份 Trace/);
    assert.equal(taskProgress.children[1].tag,'progress');assert.equal(taskProgress.children[1].value,3);
    assert.match(text(run("progressNode({status:'running',progress:{execution_progress:{stage:'startup_discovery',finished:2,total:5,unit:'windows'}}})")),/识别启动窗口.*2\/5 个窗口/);
    assert.match(text(run("progressNode({status:'running',progress:{execution_progress:{stage:'startup',finished:0,total:5,unit:'startups'}}})")),/启动分析.*0\/5 次启动/);
  // Backend task steps replace the per-stage bar: the overall position advances
  // across stage boundaries instead of restarting at each one.
  const stepJob=run("progressNode({status:'running',elapsed_seconds:252,progress:{execution_progress:{stage:'investigate',finished:3,total:40,unit:'frames',step_index:3,step_total:6,step_label:'逐用例/逐帧分析'}}})");
  assert.match(text(stepJob),/步骤 3\/6 · 逐用例\/逐帧分析/);
  assert.match(text(stepJob),/本阶段 · 根因分析 · 3\/40 帧/);
  assert.match(text(stepJob),/已用 4 分 12 秒 · 约剩 /);
  const stepBar=stepJob.children.filter(item=>item.tag==='progress');
  assert.equal(stepBar.length,1);assert.equal(stepBar[0].max,6);assert.equal(stepBar[0].value,3);
  assert.equal(stepBar[0].attrs['aria-label'],'任务整体进度');
  const laterStep=run("progressNode({status:'running',progress:{execution_progress:{stage:'analyze',finished:1,total:1,step_index:4,step_total:6,step_label:'汇总分析'}}})");
  assert.equal(laterStep.children.filter(item=>item.tag==='progress')[0].value,4);
  // Without a meaningful ratio the estimate stays withheld, and without elapsed
  // time it is not claimed at all.
  assert.match(text(run("progressNode({status:'running',elapsed_seconds:20,progress:{execution_progress:{stage:'import',finished:0,total:5,step_index:1,step_total:6,step_label:'接入数据'}}})")),/已用 20 秒 · 估算中/);
  assert.doesNotMatch(text(run("progressNode({status:'running',progress:{execution_progress:{stage:'import',finished:1,total:5,step_index:2,step_total:6,step_label:'接入数据'}}})")),/估算中|约剩|已用/);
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
  assert.match(text(get('codrax-slots').children[0]),/正在运行/);assert.match(text(get('codrax-slots').children[0]),/6.0 次\/分钟/);assert.match(text(get('codrax-slots').children[1]),/空闲/);assert.match(text(get('codrax-slots').children[1]),/暂无实测/);
  assert.match(run('speedLabel(0)'),/0.0 次\/分钟/);assert.doesNotMatch(run('speedLabel(0)'),/默认参考/);
  for(const rate of [null,undefined,-1,NaN,Infinity]) {context.testRate=rate;assert.match(run('speedLabel(testRate)'),/暂无实测/);}
  await run('loadCodraxSlots()');assert.equal(get('codrax-slots').children.length,3);for(const card of get('codrax-slots').children)assert.equal(card.children[1].children.length,1);
  route=async path=>({body:path==='/chat?stream=false'?{plan:{action:'jobs',status:'failed'}}:{items:[]}});
  await run("sendAssistant('show failed tasks')");assert.equal(get('job-status-filter').value,'failed');
  assert(calls.some(x=>x.path==='/jobs?limit=20&status=failed'));assert(calls.some(x=>x.path==='/chat?stream=false' && x.headers['X-CSRF-Token']==='csrf'));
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
  route=async()=>({body:{configuration_complete:true,checked_at:1,items:[{name:'Codrax',status:'discovered',runtime_status:'idle'}]}});await run('loadCodraxSlots()');assert.equal(get('codrax-slots').children[0].className,'slot-item slot-idle slot-discovered');assert.match(get('codrax-slots').children[0].title,/未接入分析/);assert.doesNotMatch(text(get('codrax-slots')),/当前无运行进程/);
  route=async()=>({body:{configuration_complete:true,checked_at:1,items:[{name:'Codrax',status:'discovered',runtime_status:'running'}]}});await run('loadCodraxSlots()');assert.equal(get('codrax-slots').children[0].className,'slot-item slot-busy slot-discovered');
  route=async()=>{throw Error('offline')};await run('loadCodraxSlots()');assert.match(get('codrax-summary').textContent,/无法确认/);assert.equal(get('codrax-slots').children.length,1);assert.equal(get('codrax-slots').children[0].className,'slot-item slot-unknown');
  run("state.user={id:'u'};state.csrf='csrf';state.project={id:'p',allowed_actions:['analyze']};$('workspace').hidden=false");
  let current={id:'job',status:'running',allowed_actions:['cancel'],created:1,creation_choices:[{label:'分析平台',value:'安卓应用'},{label:'分析数据',value:'<script>unsafe</script>.ftrace'}],progress:{phase:'analysis',resources:{elapsed_seconds:3,peak_rss_bytes:1048576}}};
  let artifacts=[];
  route=async path=>({body:path==='/jobs/job' ? current : path.endsWith('/artifacts') ? {items:artifacts} : {items:[]}});
  await run("showJob('job')");assert.match(text(get('job-detail-content')),/3.0 秒/);
  assert.match(text(get('job-detail-content')),/创建时的选择/);
  assert.match(text(get('job-detail-content')),/安卓应用/);
  const choicesCard=get('job-detail-content').children.find(x=>x.className==='job-creation-choices');
  assert.equal(choicesCard.children[1].children[3].textContent,'<script>unsafe</script>.ftrace');
  assert.doesNotMatch(text(get('job-detail-content')),/峰值内存|MiB|GiB|peak_rss/);
  const chatJob=run("assistantJobProgress({id:'job',status:'running'});tab('assistant');state.assistantExecuting=true;assistantJobProgress({id:'job',status:'running'})");
  chatJob.children.find(x=>x.tag==='button').listeners.click();
  await new Promise(resolve=>setImmediate(resolve));await new Promise(resolve=>setImmediate(resolve));
  assert.equal(run('state.activeTab'),'jobs');assert.equal(get('tab-jobs').hidden,false);
  assert.equal(get('job-detail').hidden,false);assert.match(text(get('job-detail-content')),/job/);
  run('state.assistantExecuting=false');
  current={...current,status:'failed',error_code:'analysis_failed',analysis_diagnostic:{analysis_error_code:'analysis_failed',analysis_coverage:{analyzed:0,failed:1,sources:1}},coverage:{analyzed:0,failed:1}};
  await run("showJob('job')");
  assert.match(text(get('job-detail-content')),/失败/);
  assert.match(text(get('job-detail-content')),/分析未完成/);
  assert.doesNotMatch(text(get('job-detail-content')),/analyzed|budget_exhausted|"failed"|"sources"/);
  current={...current,error_code:null};await run("showJob('job')");
  assert.match(text(get('job-detail-content')),/分析未完成/);
  assert.doesNotMatch(text(get('job-detail-content')),/analyzed/);
  current={...current,error_code:'analysis_startup_empty'};await run("showJob('job')");
  assert.match(text(get('job-detail-content')),/启动分析未产出可用启动记录/);
  current={...current,status:'completed',allowed_actions:['rerun']};artifacts=[{id:'art',name:'report.html',media_type:'text/html',allowed_actions:['download','online']}];
  await run('poll()');assert.match(text(get('job-detail-content')),/已完成/);assert.match(text(get('job-detail-content')),/未知不等于正常/);
  assert.equal(get('artifact-list').children[0].children.find(x=>x.tag==='a').href,'/api/workbench/v1/artifacts/art/download');
  assert.doesNotMatch(text(get('artifact-list')), /在线查看|在线阅读/);
  current={...current,status:'preparing',cancel_requested:true,allowed_actions:[]};await run("showJob('job')");assert.match(text(get('job-detail-content')),/尚未确认退出/);
  // A delayed action refresh must not reopen a detail the user already closed.
  let finishArchive;
  route=async(path,options)=>path==='/jobs/archive-job/archive'&&options.method==='POST'
    ?await new Promise(resolve=>finishArchive=resolve)
    :{body:path==='/jobs/archive-job'?{id:'archive-job',status:'completed',result_storage:{state:'local'}}:{items:[]}};
  await run("showJob('archive-job')");context.confirm=()=>true;
  const archiveAction=run("jobActions({id:'archive-job',allowed_actions:['archive']})").children[0];
  const archiving=archiveAction.listeners.click();await new Promise(setImmediate);
  get('job-detail-close').listeners.click();finishArchive({body:{accepted:true}});await archiving;
  assert.equal(get('job-detail').hidden,true);assert.equal(get('job-detail-backdrop').hidden,true);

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
  const baselineChecked=new Element('input');baselineChecked.checked=true;baselineChecked.value='baseline-dataset';
  get('dataset-selection').children=[checked,baselineChecked];
  run("state.datasetRoles={'dataset':'target','baseline-dataset':'baseline'}");
  assert.equal(run('analysisDraft().test_case_names'),undefined);
  run("state.datasets=[{id:'dataset',test_cases:['music']},{id:'baseline-dataset',test_cases:['music']}];updateTestCases()");
  get('analysis-test-case').children[0].selected=true;
  get('platform-select').value='guest';
  get('platform-select').listeners.change();
  assert.equal(get('guest-platform-help').hidden,false);
  assert.equal(run('analysisDraft().frame_platform'),'guest');
  assert.equal(run('analysisDraft().frame_platform_by_side'),undefined);
  get('platform-select').value='guest_vs_aosp';
  get('platform-select').listeners.change();
  assert.equal(get('guest-platform-help').hidden,true);
  assert.deepEqual(JSON.parse(run('JSON.stringify(analysisDraft().frame_platform_by_side)')),{target:'guest',baseline:'aosp'});
  assert.equal(run('analysisDraft().frame_platform'),'all');
  get('platform-select').value='aosp_vs_guest';
  assert.deepEqual(JSON.parse(run('JSON.stringify(analysisDraft().frame_platform_by_side)')),{target:'aosp',baseline:'guest'});
  get('dataset-selection').children=[checked];get('platform-select').value='harmony';
  run("state.datasets.find(data=>data.id==='dataset').test_cases=[];updateTestCases()");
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
  assert.equal(run("jobTitle({display_name:'版本 20261015',trace_names:['sample.ftrace']})"),'版本 20261015');
  assert.equal(run("jobTitle({display_name:'滑动测试',kind:'prepare'})"),'滑动测试');
  const reportLinks=tableRow.children[5].children.filter(x=>x.tag==='a');
  assert.deepEqual(reportLinks.map(x=>x.textContent),['在线查看','下载']);
  assert.equal(reportLinks[0].href,'/reports/report-table');
  assert.equal(reportLinks[0].target,'_blank');
  assert.match(reportLinks[0].rel,/noopener/);
  assert.equal(reportLinks[1].href,'/api/workbench/v1/artifacts/report-table/download');
  assert.equal(reportLinks[1].attrs.download,'');
  assert.equal(tableRow.children[5].children.find(x=>x.tag==='details').children[1].children.length,1);
  get('job-detail-close').listeners.click();assert.equal(get('job-detail').hidden,true);assert.equal(run('state.detailJob'),null);
  // Assistant confirmations reuse the native submit path and never dispatch on planning.
  run("state.analysisTimeRange={start_ms:1200,end_ms:3400,dataset_ids:['dataset']};state.datasets=[{id:'dataset',assets:[{id:'asset-window',kind:'trace'}]}]");
  const timedDraft=run('analysisDraft()');assert.equal(timedDraft.kind,'fence-gap');assert.equal(timedDraft.windows[0].asset_id,'asset-window');assert.equal(timedDraft.windows[0].start_ms,1200);
  assert.match(run('assistantAnalysisSummary(analysisDraft())'),/1.2s～3.4s/);
  assert.equal(get('analysis-range-field').hidden,false);
  assert.match(get('analysis-range-summary').textContent,/1.2s～3.4s/);
  assert.match(get('kind-select').options[0].textContent,/指定时间窗/);
  assert.equal(get('mode-field').hidden,true);
  // Closing a deliberate window draft does not silently broaden its range.
  run('openAnalysisDialog(state.generation)');get('analysis-dialog-close').listeners.click();
  assert.equal(run('analysisDraft().kind'),'fence-gap');
  // The explicit range action restores ordinary Trace detector selection.
  get('analysis-range-clear').listeners.click();
  assert.equal(run('analysisDraft().kind'),'trace');assert.equal(get('mode-field').hidden,false);
  assert.equal(get('mode-select').disabled,false);assert.equal(get('analysis-range-field').hidden,true);
  // A fresh manual task cannot inherit the preceding NL window or startup kind.
  run("state.analysisTimeRange={start_ms:1200,end_ms:3400,dataset_ids:['dataset']};$('kind-select').value='startup'");
  get('new-analysis').listeners.click();
  assert.equal(run('state.analysisTimeRange'),null);assert.equal(run('analysisDraft().kind'),'trace');
  assert.equal(get('mode-field').hidden,false);
  assert.equal(run('analysisDraft().mode'),'jank_event_sync');
  assert.equal(run('analysisDraft().radar_frames_gt'),undefined);
  await run("fillAssistantAnalysis({dataset_ids:['dataset']})");
  assert.equal(run('analysisDraft().mode'),'jank_event_sync');
  // All four real POST bodies preserve the explicit detector, not fence-gap.
  const detectorRoute=route;route=async()=>({body:{id:'detector-job',items:[]}});
  for(const mode of ['frame_duration','present_fence','jank_event_sync','frame_interval']) {
    get('mode-select').value=mode;get('mode-select').listeners.change();
    await run('submitAnalysis()');
    const posted=JSON.parse(calls.findLast(x=>x.path==='/projects/p/jobs').body);
    assert.equal(posted.kind,'trace');assert.equal(posted.mode,mode);assert.deepEqual(posted.windows,[]);
  }
  route=detectorRoute;
  // An accepted POST releases the form even while the jobs list refresh is pending.
  let rejectJobsRefresh;
  route=async path=>path==='/projects/p/jobs'
    ? {body:{id:'accepted-job',status:'queued'}}
    : new Promise((resolve,reject)=>{rejectJobsRefresh=reject;});
  const submitResult=await Promise.race([
    run('submitAnalysis()'),
    new Promise(resolve=>setImmediate(()=>resolve(null))),
  ]);
  assert.equal(submitResult?.id,'accepted-job');
  assert.equal(get('analysis-form').dataset.busy,undefined);
  assert.match(get('notice').textContent,/任务已接受/);
  rejectJobsRefresh(new Error('job listing unavailable'));
  await new Promise(resolve=>setImmediate(resolve));
  assert.match(get('notice').textContent,/任务已接受/);
  route=detectorRoute;
  // Empty NL "new analysis" resets stale scope; changing an existing draft does not.
  run("state.analysisTimeRange={start_ms:1200,end_ms:3400,dataset_ids:['dataset']}");
  await run('fillAssistantAnalysis({})');assert.equal(run('state.analysisTimeRange'),null);
  run("state.analysisTimeRange={start_ms:1200,end_ms:3400,dataset_ids:['dataset']}");
  await run("fillAssistantAnalysis({mode:'present_fence'})");
  assert.equal(run('analysisDraft().kind'),'fence-gap');assert.equal(get('mode-field').hidden,true);
  get('kind-select').value='startup';get('kind-select').listeners.change();
  assert.equal(run('analysisDraft().mode'),undefined);
  get('kind-select').value='trace';get('kind-select').listeners.change();
  assert.equal(run('analysisDraft().kind'),'fence-gap');
  run("state.datasets[0].has_excel_windows=true;state.analysisTimeRange=null");
  assert.equal(run('analysisDraft().kind'),'fence-gap');assert.equal(get('mode-field').hidden,true);
  assert.match(get('kind-select').options[0].textContent,/Excel 时间窗/);
  run("delete state.datasets[0].has_excel_windows;state.analysisTimeRange={start_ms:1200,end_ms:3400,dataset_ids:['dataset']}");
  const reservation=new Date(Date.now()+86400000);reservation.setSeconds(0,0);
  await run(`fillAssistantAnalysis({scheduled_at:${JSON.stringify(reservation.toISOString())}})`);
  assert.equal(new Date(run('analysisDraft().scheduled_at')).getTime(),reservation.getTime());
  assert.match(run('assistantAnalysisSummary(analysisDraft())'),/预约执行/);
  assert.match(run(`jobStatus({status:'queued',scheduled_at:${reservation.getTime()/1000}})`),/预约执行/);
  run('state.analysisTimeRange=null');
  const summary=run("assistantAnalysisSummary({dataset_ids:['internal-data'],profile_id:'internal-profile',projectId:'internal-project',kind:'trace',mode:'frame_duration',frame_platform:'all',history_ids:[]})");
  assert.match(summary,/丢帧分析/);assert.match(summary,/帧耗时/);assert.match(summary,/安卓和鸿蒙/);
  assert.doesNotMatch(summary,/internal-|dataset_ids|profile_id|projectId|windows|\{/);
  run("state.user={id:'u'};state.csrf='csrf';state.project={id:'p',allowed_actions:['analyze']};$('workspace').hidden=false");
  checked.checked=true;get('dataset-selection').children=[checked];get('mode-select').value='frame_duration';get('profile-select').value='profile';
  const beforeConfirmed=calls.filter(x=>x.path==='/projects/p/jobs').length;
  route=async()=>({body:{items:[],id:'confirmed'}});
  await run("applyAssistantPlan({action:'submit_analysis',parameters:{frame_platform:'aosp'}},state.generation)");
  assert.equal(calls.filter(x=>x.path==='/projects/p/jobs').length,beforeConfirmed);
  assert.equal(get('analysis-dialog').open,true);assert.equal(get('platform-select').value,'aosp');
  await run("fillAssistantAnalysis({frame_platform:'guest'})");
  assert.equal(get('platform-select').value,'guest');
  assert.match(run('assistantAnalysisSummary(analysisDraft())'),/卓易通应用/);
  get('platform-select').value='aosp';
  get('duration-threshold').value='50';get('duration-threshold').listeners.input();assert.equal(get('duration-threshold-number').value,'50');
  get('duration-threshold-number').value='2500';get('duration-threshold-number').listeners.input();
  assert.equal(get('duration-threshold').max,'2500');assert.equal(run('analysisDraft().duration_threshold_ms'),2500);
  // Each detector exposes exactly its own threshold field.
  get('mode-select').value='frame_interval';get('mode-select').listeners.change();
  assert.equal(get('frame-interval-threshold-field').hidden,false);
  assert.equal(get('duration-threshold-field').hidden,true);
  get('frame-interval-threshold-number').value='40';
  assert.equal(run('analysisDraft().frame_interval_threshold_ms'),40);
  assert.equal(run('analysisDraft().duration_threshold_ms'),undefined);
  get('frame-interval-threshold-number').value='0.5';
  assert.throws(()=>run('analysisDraft()'),/至少为 1ms/);
  get('frame-interval-threshold-number').value='40';
  get('mode-select').value='frame_duration';get('mode-select').listeners.change();
  get('mode-select').value='jank_event_sync';get('mode-select').listeners.change();
  assert.equal(get('duration-threshold-field').hidden,true);assert.equal(run('analysisDraft().duration_threshold_ms'),undefined);
  get('mode-select').value='frame_duration';get('mode-select').listeners.change();
  get('duration-threshold').value='50';get('duration-threshold').listeners.input();
  const submitEvent={preventDefault(){}};
  await Promise.all([get('analysis-form').listeners.submit(submitEvent),get('analysis-form').listeners.submit(submitEvent)]);
  assert.equal(calls.filter(x=>x.path==='/projects/p/jobs').length,beforeConfirmed+1);
  assert.equal(JSON.parse(calls.findLast(x=>x.path==='/projects/p/jobs').body).duration_threshold_ms,50);
  assert.equal(get('analysis-dialog').open,false);
  checked.checked=true;get('dataset-selection').children=[checked];await run("applyAssistantPlan({action:'submit_analysis'},state.generation)");
  get('mode-select').value='present_fence';get('mode-select').listeners.change();assert.equal(get('duration-threshold-field').hidden,true);
  assert.equal(run('analysisDraft().duration_threshold_ms'),undefined);
  get('analysis-dialog-close').listeners.click();assert.equal(get('analysis-dialog').open,false);
  assert.equal(calls.filter(x=>x.path==='/projects/p/jobs').length,beforeConfirmed+1);
  const stale=run("(() => {const answer=node('div');assistantConfirm(answer,'confirm',state.generation,()=>request('/logout',{method:'POST',body:{}}));return answer.children[0];})()");
  run('state.generation+=1');const beforeLogout=calls.filter(x=>x.path==='/logout').length;await stale.listeners.click();assert.equal(calls.filter(x=>x.path==='/logout').length,beforeLogout);
  // Published reports are links; planning never auto-opens the report.
  route=async path=>({body:path==='/jobs/job'?{id:'job',project_id:'p',status:'completed',allowed_actions:[]}:path.endsWith('/artifacts')?{items:[{id:'published',name:'report.html',media_type:'text/html',allowed_actions:['download','online']}]}:{items:[]}});
  await run("applyAssistantPlan({action:'download',job_id:'job'},state.generation)");
  const descendants=item=>item.children.flatMap(child=>[child,...descendants(child)]);
  assert.equal(descendants(get('assistant-messages').children.at(-1)).find(x=>x.tag==='a').href,'/api/workbench/v1/artifacts/published/download');
  assert(!nodes.has('report-frame'));
  // Report answers end with authorized links, without auto-opening or changing pages.
  route=async path=>({body:path==='/jobs/report-job'?{id:'report-job',project_id:'p',status:'completed',allowed_actions:[]}:path.endsWith('/artifacts')?{items:[{id:'summary-report',name:'105vs100.html',media_type:'text/html',allowed_actions:['download','online']},{id:'private',name:'analysis.json',allowed_actions:['download']}]}:{items:[]}});
  await run("applyAssistantPlan({action:'chat',reply:'动画回调影响103帧，占92.8%。',report_job_id:'report-job'},state.generation)");
  const reportAnswer=get('assistant-messages').children.at(-1),reportCard=reportAnswer.children.find(x=>x.className==='chat-report-card');
  assert(reportCard);assert.equal(reportAnswer.reportRef,'report-job');
  const [viewReport,downloadReport]=descendants(reportCard).filter(x=>x.tag==='a');
  assert.equal(viewReport.textContent,'在线查看');
  assert.equal(viewReport.target,'_blank');
  assert.equal(viewReport.href,'/reports/summary-report');
  assert.equal(downloadReport.href,'/api/workbench/v1/artifacts/summary-report/download');
  assert(!text(reportCard).includes('analysis.json'));assert(!nodes.has('report-frame'));
  // Directory import requires a second click and is restricted to the selected root.
  route=async path=>({body:path==='/roots'?{items:[{id:'root',project_id:'p',label:'shared'}]}:{items:[]}});
  const beforeImports=calls.filter(x=>x.path==='/projects/p/datasets' && x.method==='POST').length;
  await run("applyAssistantPlan({action:'import_directory',parameters:{root_id:'root',relative_path:'samples'}},state.generation)");
  assert.equal(calls.filter(x=>x.path==='/projects/p/datasets' && x.method==='POST').length,beforeImports);
  const importApproval=get('assistant-messages').children.at(-1).children.find(x=>x.tag==='button');await importApproval.listeners.click();await importApproval.listeners.click();
  assert.equal(calls.filter(x=>x.path==='/projects/p/datasets' && x.method==='POST').length,beforeImports+1);
  // Natural-language analysis imports immediately, waits visibly, and has only
  // the final analysis dialog confirmation (standalone imports still confirm).
  run(`var savedDirectoryFlow={submitDirectory,uploadAssistantAttachments,fillAssistantAnalysis,openAnalysisDialog};
    var releaseDirectoryPreparation;var directoryGate=new Promise(resolve=>releaseDirectoryPreparation=resolve);
    var directoryDialogOpened=false;var directoryAnalysisParameters;
    submitDirectory=async()=>({id:'prepared-directory'});
    uploadAssistantAttachments=async()=>directoryGate;
    fillAssistantAnalysis=async parameters=>{directoryAnalysisParameters=parameters;};
    openAnalysisDialog=()=>{directoryDialogOpened=true;};`);
  const directoryPlan=run("applyAssistantPlan({action:'import_directory',parameters:{root_id:'root',relative_path:'samples',analysis_kind:'trace',frame_platform:'aosp'}},state.generation)");
  await new Promise(resolve=>setImmediate(resolve));
  const loadingAnswer=get('assistant-messages').children.at(-1);
  assert.match(loadingAnswer.className,/chat-directory-loading/);
  assert.equal(loadingAnswer.attrs['aria-busy'],'true');
  assert(!text(loadingAnswer).includes('确认接入并分析'));
  assert.equal(run('directoryDialogOpened'),false);
  run('releaseDirectoryPreparation()');await directoryPlan;
  assert.equal(run('directoryDialogOpened'),true);
  assert.equal(run('directoryAnalysisParameters.frame_platform'),'aosp');
  assert.equal(run('directoryAnalysisParameters.dataset_ids[0]'),'prepared-directory');
  assert(!loadingAnswer.className.includes('chat-directory-loading'));
  assert.equal(loadingAnswer.attrs['aria-busy'],undefined);
  run('({submitDirectory,uploadAssistantAttachments,fillAssistantAnalysis,openAnalysisDialog}=savedDirectoryFlow)');
  // Literal version -> exact provider selection -> deferred registration -> one analysis dialog.
  run(`var savedVersionFlow={uploadAssistantAttachments,fillAssistantAnalysis,openAnalysisDialog};
    var versionDialogOpened=false,versionAnalysisParameters=null;
    uploadAssistantAttachments=async()=>{};
    fillAssistantAnalysis=async parameters=>{versionAnalysisParameters=parameters;};
    openAnalysisDialog=()=>{versionDialogOpened=true;};`);
  let duplicateVersion=false;
  route=async(path,options)=>({body:
    path==='/version-datasets'?{datasets:[]}:
    path.endsWith('/version/products')?{query_id:'vp',items:[{id:'p1',name:'Music'},{id:'p2',name:'Other'}]}:
    path.endsWith('/version/versions')?{query_id:'vv-'+JSON.parse(options.body).selected_id,items:[{id:'v1',name:JSON.parse(options.body).selected_id==='p1' || duplicateVersion?'1.2.3':'2.0'}]}:
    path.endsWith('/version/summary')?{query_id:'vs',status:'found',file_count:1001,trace_count:1000}:
    path.endsWith('/version-import')?{id:'registered-version',status:'registered'}:{items:[]}});
  const importsBeforeVersion=calls.filter(x=>x.path.endsWith('/version-import')).length;
  await run("applyAssistantPlan({action:'import_version',parameters:{version_name:'1.2.3',analysis_kind:'trace',frame_platform:'harmony',mode:'jank_event_sync'}},state.generation)");
  assert.equal(run('versionDialogOpened'),true);
  assert.equal(run('versionAnalysisParameters.dataset_ids[0]'),'registered-version');
  assert.equal(run('versionAnalysisParameters.frame_platform'),'harmony');
  assert.equal(run('versionAnalysisParameters.mode'),'jank_event_sync');
  const admission=calls.findLast(x=>x.path.endsWith('/version-import'));
  assert.deepEqual(JSON.parse(admission.body).groups,[{selection_id:'target-1',side:'target',product_id:'p1',version_id:'v1',query_id:'vs'}]);
  assert.equal(calls.filter(x=>x.path.endsWith('/version-import')).length,importsBeforeVersion+1);
  run('versionDialogOpened=false');duplicateVersion=true;
  await assert.rejects(run("applyAssistantPlan({action:'import_version',parameters:{version_name:'1.2.3',analysis_kind:'trace'}},state.generation)"),/多个产品/);
  assert.equal(run('versionDialogOpened'),false);
  assert.equal(calls.filter(x=>x.path.endsWith('/version-import')).length,importsBeforeVersion+1);
  await assert.rejects(run("resolveAssistantVersion({version_name:'missing'},()=>{})"),/未找到/);
  const currentOnly=JSON.parse(await run("resolveAssistantVersion({version_name:'1.2.3',product_name:'Music'},()=>{}).then(JSON.stringify)"));
  assert.equal(currentOnly[0].product_id,'p1');
  run('({uploadAssistantAttachments,fillAssistantAnalysis,openAnalysisDialog}=savedVersionFlow)');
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
  // Excel parsing creates no task; filtered and full submissions remain separate.
  run("state.roots=[{id:'root',project_id:'p',available:true}];clearDirectorySelection()");
  const selectionFile=new Blob(['synthetic xlsx']);selectionFile.name='list.xlsx';
  get('directory-selection-file').files=[selectionFile];
  let directoryCreates=0;
  route=async(path,options)=>({body:path.includes('/trace-selection/parse?')
    ?{selection:{schema:1,source_name:'list.xlsx',filenames:['one.sys']},row_count:2,unique_count:1,duplicate_count:1}
    :path==='/projects/p/datasets'&&options.method==='POST'?{id:'separate-'+(++directoryCreates)}:{items:[]}});
  get('directory-selection-open').listeners.click();assert.equal(get('directory-selection-dialog').open,true);
  await get('directory-selection-parse').listeners.click();
  assert.equal(directoryCreates,0);assert.match(get('directory-selection-summary').textContent,/去重后 1 项，重复 1 行/);
  await run('submitDirectory()');
  let directoryPayload=JSON.parse(calls.findLast(call=>call.path==='/projects/p/datasets'&&call.method==='POST').body);
  assert.deepEqual(directoryPayload.trace_selection.filenames,['one.sys']);
  get('directory-selection-clear').listeners.click();await run('submitDirectory()');
  directoryPayload=JSON.parse(calls.findLast(call=>call.path==='/projects/p/datasets'&&call.method==='POST').body);
  assert.equal(directoryPayload.trace_selection,undefined);assert.equal(directoryCreates,2);
  // Removing a selection while parsing prevents the late response from restoring it.
  let finishSelection;
  route=async()=>await new Promise(resolve=>finishSelection=resolve);
  const parsingSelection=get('directory-selection-parse').listeners.click();await new Promise(setImmediate);
  get('directory-selection-clear').listeners.click();finishSelection({body:{selection:{filenames:['stale.sys']},row_count:1,unique_count:1,duplicate_count:0}});
  await parsingSelection;assert.equal(run('directoryTraceSelection'),null);
  route=async path=>({body:path==='/admin/users'?{items:[{id:'usr-other',username:'other',enabled:true}]}:{}});
  const beforeAdmin=calls.length;
  await run("applyAssistantPlan({action:'disable_account',parameters:{account_id:'usr-other'}},state.generation)");
  assert.equal(calls.length,beforeAdmin);
  assert.match(text(get('assistant-messages').children.at(-1)),/需要管理员/);
  run('state.user.admin=true');
  const beforeDisable=calls.filter(x=>x.path.endsWith('/disable')).length;
  await run("applyAssistantPlan({action:'disable_account',parameters:{account_id:'usr-other'}},state.generation)");
  assert.equal(calls.filter(x=>x.path.endsWith('/disable')).length,beforeDisable);
  const disableApproval=get('assistant-messages').children.at(-1).children.find(x=>x.tag==='button');await disableApproval.listeners.click();
  assert.equal(calls.filter(x=>x.path.endsWith('/disable')).length,beforeDisable+1);
  await run("applyAssistantPlan({action:'reset_account',parameters:{account_id:'usr-other'}},state.generation)");
  const resetAnswer=get('assistant-messages').children.at(-1), password=resetAnswer.children.find(x=>x.tag==='label').children[0];password.value='synthetic-new-password';
  const modelRequests=calls.filter(x=>x.path==='/chat?stream=false').length;
  await resetAnswer.children.find(x=>x.tag==='button').listeners.click();
  assert.equal(password.value,'');assert.equal(calls.filter(x=>x.path==='/chat?stream=false').length,modelRequests);
  assert.equal(JSON.parse(calls.findLast(x=>x.path.endsWith('/reset')).body).password,'synthetic-new-password');
  run("state.user.admin=false");
  // Type mismatch rejects the entire batch before any upload.
  run("state.project={id:'p'};state.inputLimits={max_upload_bytes:10000}");
  get('upload-kind').value='trace';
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
  // Retry an unacknowledged import, then recreate the same selection after removal.
  const versionImports=new Map();let lostAcknowledgement=true;
  route=async (path,options)=>{
    if(path.endsWith('/version-import')) {
      const {request_key:key}=JSON.parse(options.body);
      if(!versionImports.has(key)) versionImports.set(key,`recreated-${versionImports.size}`);
      if(lostAcknowledgement) {lostAcknowledgement=false;throw Error('connection lost');}
      return {body:{id:versionImports.get(key)}};
    }
    return {body:{items:[]}};
  };
  await assert.rejects(run('submitVersionSelection(versionSelectionDraft())'));
  const firstImport=await run('submitVersionSelection(versionSelectionDraft())');
  assert.equal(versionImports.size,1);
  run(`state.datasets.push({id:'${firstImport.id}',source_type:'version',status:'ready'})`);
  context.window.confirm=()=>true;
  await run(`releaseVersion('${firstImport.id}')`);
  assert.equal(run(`state.datasets.find(item=>item.id==='${firstImport.id}').status`),'cleanup_pending');
  assert(!run(`datasetCanAnalyze(state.datasets.find(item=>item.id==='${firstImport.id}'))`));
  const secondImport=await run('submitVersionSelection(versionSelectionDraft())');
  assert.notEqual(secondImport.id,firstImport.id);
  context.confirm=()=>true;
  await run(`deleteDataset({id:'${secondImport.id}',source_type:'version'})`);
  const thirdImport=await run('submitVersionSelection(versionSelectionDraft())');
  assert.notEqual(thirdImport.id,secondImport.id);
  // Every registered version dataset is listed with its product/version, and can be released on its own.
  route=async path=>({body:path==='/version-datasets'?{datasets:[
    {dataset_id:'version-a',creator:'u',name:'音乐 / 1.2.3',status:'ready',created:2,cleanup:''},
    {dataset_id:'version-b',name:'音乐 / 2.0',status:'registered',created:1,cleanup:''}]}:{items:[]}});
  await run('loadVersionDatasets()');
  assert.equal(get('version-download').disabled,false);
  assert.match(text(get('version-registered')),/音乐 \/ 1\.2\.3/);
  assert.match(text(get('version-registered')),/音乐 \/ 2\.0/);
  assert.match(get('version-capacity-status').textContent,/已登记 2 份版本数据/);
  const postVersions=calls.findLast(x=>x.path.endsWith('/version/versions'));
  assert.deepEqual(JSON.parse(postVersions.body),{parent_query_id:'products-q',selected_id:'p1'});
  // A late file response cannot restore the old selection after product change.
  let lateFiles;route=async()=>await new Promise(resolve=>{lateFiles=resolve;});
  const loading=get('version-number').listeners.change();await new Promise(resolve=>setImmediate(resolve));
  get('version-product').value='p2';get('version-product').listeners.change();
  lateFiles({body:{query_id:'late',status:'found',file_count:1,trace_count:1}});await loading;
  assert.equal(get('version-target-1-files').children.length,0);assert.equal(get('version-number').value,'');
  // Explicit release confirmation for one listed dataset.
  const releaseButton=get('version-registered').children[0].children[1];
  context.window.confirm=()=>false;let beforeRelease=calls.length;
  await releaseButton.listeners.click();assert.equal(calls.length,beforeRelease);
  run("state.assistantVersionComparison={key:'comparison',done:true,sides:{target:{admitted:{id:'version-a'},requestKey:'old-target'},baseline:{admitted:{id:'version-b'},requestKey:'old-baseline'}}}");
  let released=false;context.window.confirm=()=>true;
  route=async path=>{if(path.endsWith('/release-version')){released=true;return {body:{accepted:true}};}return {body:{datasets:[{dataset_id:'version-b',name:'音乐 / 2.0',status:'registered'}]}};};
  await releaseButton.listeners.click();assert(released);
  assert.notEqual(run('state.assistantVersionComparison.sides.target.requestKey'),'old-target');
  assert.equal(run('state.assistantVersionComparison.sides.baseline.requestKey'),'old-baseline');
  assert(calls.some(x=>x.path==='/datasets/version-a/release-version' && x.method==='POST'));
  assert.equal(get('version-download').disabled,false);
  // A version removed from the complete registration list can also disappear in another tab.
  route=async()=>({body:{datasets:[]}});
  await run('loadVersionDatasets()');
  assert.notEqual(run('state.assistantVersionComparison.sides.baseline.requestKey'),'old-baseline');
  assert.match(text(get('version-registered')),/尚无版本数据/);
  // Model 503 retains diagnostic text, and dialogue is rendered as text only.
  route=async()=>({status:503,body:{error_code:'assistant_unavailable',message:'模型鉴权失败'}});
  await assert.rejects(run("request('/chat?stream=false',{method:'POST',body:{message:'你好'}})"),
    error=>error.code==='assistant_unavailable' && /鉴权/.test(error.message));
  run("state.user={id:'u'}");let beforeChat=calls.length;
  await run("applyAssistantPlan({action:'chat',reply:'<script>plain text</script>'},state.generation)");
  assert.equal(calls.length,beforeChat);
  assert.match(text(get('assistant-messages')),/plain text/);
  // Standalone chat retains separate conversation state and selected attachment roles.
  run("newAssistantConversation();state.assistantHistory=[{role:'user',content:'first'}]");
  const firstConversation=run('state.assistantConversation');
  run('newAssistantConversation()');assert.equal(run('state.assistantHistory.length'),0);
  context.firstConversation=firstConversation;run('selectAssistantConversation(firstConversation)');
  assert.equal(run('state.assistantHistory[0].content'),'first');assert.equal(get('tab-assistant').hidden,false);
  get('assistant-files').files=[{name:'one.ftrace',size:50},{name:'two.sys',size:60}];get('assistant-files').listeners.change();
  assert.deepEqual(Array.from(run('state.assistantAttachments.map(x=>x.side)')),['target','baseline']);
  run("state.project={id:'p',allowed_actions:['analyze']};state.inputLimits={max_upload_bytes:1000}");
  let admitted=0;
  route=async(path)=>path.startsWith('/projects/p/uploads?') ? {body:{id:'attachment-'+(++admitted)}} : {body:{items:[{id:'attachment-1',project_id:'p',status:'ready',assets:[]},{id:'attachment-2',project_id:'p',status:'ready',assets:[]}]}};
  await run('uploadAssistantAttachments(state.generation)');await run('uploadAssistantAttachments(state.generation)');
  assert.equal(admitted,2); // Retry does not upload accepted files again.
  const selectedUploads=calls.filter(x=>x.path.startsWith('/projects/p/uploads?'));
  assert(selectedUploads.at(-2).path.includes('side=target'));
  assert(selectedUploads.at(-1).path.includes('side=baseline')); // Preserve the attachment roles through preparation.
  run("state.assistantAttachments=[]");
  // Selecting a visible detail is an explicit report choice, unlike a poll refresh.
  const manualJob='job-'+'f'.repeat(32);let manualBody;
  route=async(path,options)=>{
    if(path==='/chat?stream=false'){manualBody=JSON.parse(options.body);return {body:{plan:{action:'chat',reply:'所选任务解释'}}};}
    return {body:path===`/jobs/${manualJob}`?{id:manualJob,project_id:'p',status:'completed'}:{items:[]}};
  };
  run("state.assistantConversation=null;state.selectedJob=null;tab('jobs',true)");
  await run(`showJob('${manualJob}')`);assert.equal(run('state.selectedJob'),manualJob);
  get('job-detail-close').listeners.click();await run("sendAssistant('这个任务原因是什么')");
  assert.equal(manualBody.selected_job_id,manualJob);
  assert.equal(run('assistantConversations.find(x=>x.id===state.assistantConversation).selectedJob'),manualJob);
  await run(`openAssistantJob('${manualJob}')`);
  run("state.selectedJob='new-report-anchor'");await run('poll()');
  assert.equal(run('state.selectedJob'),'new-report-anchor');
  run('newAssistantConversation()');assert.equal(run('state.selectedJob'),null);

  // Switching cards retains the conversation. Only the active card scopes the next question.
  run(`reportJob='${manualJob}';selectReportContext({label:'目标帧',frame:{revision:'saved',section:'guest',side:'target',index:19}})`);
  const pinned=run('state.assistantConversation');
  await run("sendAssistant('谁在等锁？')");
  assert.deepEqual(manualBody.report_frame,{revision:'saved',section:'guest',side:'target',index:19});
  assert.equal(manualBody.selected_job_id,manualJob);
  assert.deepEqual(manualBody.history,[]);
  const firstPin=manualBody.report_frame;
  run("selectReportContext({label:'基线帧',frame:{revision:'saved',section:'guest',side:'baseline',index:21}})");
  await run("sendAssistant('基线这一帧呢？')");
  assert.equal(run('state.assistantConversation'),pinned);
  assert.deepEqual(manualBody.report_frame,{revision:'saved',section:'guest',side:'baseline',index:21});
  assert.deepEqual(manualBody.related_frames,[{job_id:manualJob,frame:firstPin}]);
  assert(manualBody.history.some(item=>item.content==='谁在等锁？'));
  run('selectReportContext(null)');
  await run("sendAssistant('查整份报告')");
  assert.equal(manualBody.selected_job_id,manualJob);
  assert(!manualBody.report_frame);
  assert(!manualBody.related_frames);
  assert.equal(run('state.assistantConversation'),pinned);
  assert(manualBody.history.some(item=>item.content==='基线这一帧呢？'));
  run("selectReportContext({label:'目标帧',frame:{revision:'saved',section:'guest',side:'target',index:19}})");
  assert.equal(run('state.assistantConversation'),pinned);
  run("newAssistantConversation()");
  await run("sendAssistant('介绍工作台')");
  assert(!manualBody.report_frame && !manualBody.selected_job_id && !manualBody.history.length);

  // Real openAssistant -> tab -> close -> save -> send, with no critical handler stub.
  const reportJob='job-'+'d'.repeat(32),otherReportJob='job-'+'e'.repeat(32);
  for(const streamedSend of [false,true]) {
    context.ReadableStream=streamedSend?function(){}:undefined;
    run("state.user={id:'u'};state.assistantAttachments=[];newAssistantConversation()");
    const reportConversation=run('state.assistantConversation'),reportBodies=[];
    let turn=0;
    route=async(path,options)=>{
      if(path==='/chat?stream=false'||path==='/chat') {
        const body=JSON.parse(options.body);reportBodies.push(body);turn++;
        const result={plan:{action:'chat',reply:['RV OnBindView高负载','RV OnBindView解释','按已保存热点优化'][turn-1],...(turn===1?{report_job_id:reportJob}:{})}};
        const signals=turn===1?['已保存的操作小结','已核对影响范围'].map(message=>({type:'status',phase:'finding',title:'报告摘录',message})):[];
        return streamedSend?{stream:[...signals,{type:'result',result}].map(event=>Buffer.from(JSON.stringify(event)+'\n'))}:{body:result};
      }
      return {body:path===`/jobs/${reportJob}`?{id:reportJob,project_id:'p',status:'completed'}:{items:[]}};
    };
    await run("sendAssistant('ef81633e原因是什么')");
    if(streamedSend) assert.match(text(messageLog),/已保存的操作小结.*已核对影响范围.*完整答复.*RV OnBindView高负载/s);
    assert.equal(run('state.selectedJob'),reportJob);
    await run(`openAssistantJob('${reportJob}')`);
    assert.equal(get('job-detail').hidden,false);assert.equal(run('state.detailJob'),reportJob);
    await run("sendAssistant('RV OnBindView是什么')"); // Opens chat, closes detail, preserves report.
    assert.equal(get('job-detail').hidden,true);assert.equal(get('job-detail-backdrop').hidden,true);
    assert.equal(run('state.detailJob'),null);assert.equal(run('state.selectedJob'),reportJob);
    await run("sendAssistant('怎么优化')");
    assert.equal(reportBodies[0].selected_job_id,undefined);
    assert.equal(reportBodies[1].selected_job_id,reportJob);assert.equal(reportBodies[2].selected_job_id,reportJob);
    assert.equal(reportBodies[2].history[2].content,'RV OnBindView是什么');
    assert.doesNotMatch(JSON.stringify(reportBodies[2].history),/已保存的操作小结|已核对影响范围/);
    if(streamedSend) {
      const savedRoute=route;
      route=async(path,options)=>path==='/chat'?{stream:[
        {type:'status',phase:'finding',title:'报告摘录',message:'已核对测量影响'},
        {type:'result',result:{provider:'langchain',partial:true,reply:'本轮超时，已保留摘录。'}}
      ].map(event=>Buffer.from(JSON.stringify(event)+'\n'))}:savedRoute(path,options);
      await run("sendAssistant('再核对测量影响')");
      const partial=messageLog.children.filter(el=>el.className==='assistant-answer chat-activity').at(-1);
      assert.match(text(partial),/已核对测量影响.*本轮未完成/s);
      assert.doesNotMatch(text(partial),/完整答复/);
      route=savedRoute;
    }
    context.reportConversation=reportConversation;
    assert.equal(run('assistantConversations.find(x=>x.id===reportConversation).selectedJob'),reportJob);
    run('saveAssistantConversation(false)');
    assert.equal(run('conversationSnapshot(assistantConversations.find(x=>x.id===reportConversation)).selected_job_id'),reportJob);
    run('state.assistantExecuting=true');
    for(const action of ['reports','download','job','evidence']) {
      context.readPlan={action,job_id:reportJob,parameters:{evidence_id:'evidence'}};
      await run('applyAssistantPlan(readPlan,state.generation)');
      assert.equal(run('state.activeTab'),'assistant');assert.equal(get('job-detail-backdrop').hidden,true);
    }
    run('state.assistantExecuting=false');
    const priorPoll=calls.length;await run('poll()');
    assert(!calls.slice(priorPoll).some(x=>x.path===`/jobs/${reportJob}`));
    assert.equal(get('job-detail-backdrop').hidden,true);
    // Closing or switching pages invalidates an in-flight detail read.
    for(const switchPage of [false,true]) {
      let releaseDetail;route=async(path)=>path==='/jobs/late-detail'?await new Promise(resolve=>releaseDetail=resolve):{body:{items:[]}};
      run("tab('jobs',true)");const late=run("showJob('late-detail')");await new Promise(setImmediate);
      if(switchPage)run("tab('assistant',true)");else get('job-detail-close').listeners.click();
      releaseDetail({body:{id:'late-detail',status:'completed'}});await late;
      assert.equal(get('job-detail-backdrop').hidden,true);assert.equal(get('job-detail').hidden,true);
      assert.equal(run('state.selectedJob'),reportJob);
    }
  }
  context.ReadableStream=undefined;
  // A late report binding stays with its originating chat and never the newly visible chat.
  let releaseAnchor;
  route=async(path)=>path==='/chat?stream=false'?await new Promise(resolve=>releaseAnchor=resolve):{body:{items:[]}};
  const originChat=run('state.assistantConversation'),lateAnchor=run("sendAssistant('继续解释这个报告')");await new Promise(setImmediate);
  run('newAssistantConversation()');const newChat=run('state.assistantConversation');assert.notEqual(originChat,newChat);
  assert.equal(run('state.selectedJob'),null);
  releaseAnchor({body:{plan:{action:'chat',reply:'旧对话解释',report_job_id:otherReportJob}}});await lateAnchor;
  assert.equal(run('state.selectedJob'),null);context.originChat=originChat;
  assert.equal(run('assistantConversations.find(x=>x.id===originChat).selectedJob'),otherReportJob);
  run('selectAssistantConversation(originChat)');await new Promise(setImmediate);
  assert.equal(run('state.selectedJob'),otherReportJob);assert.equal(get('job-detail-backdrop').hidden,true);

  // Requests do not lock navigation, new conversations or destroy the next draft.
  let finishPlan;
  route=async path=>path==='/chat?stream=false' ? await new Promise(resolve=>{finishPlan=resolve;}) : {body:{items:[]}};
  const slowRequest=run("sendAssistant('请检查服务状态')");await new Promise(resolve=>setImmediate(resolve));
  const waitingConversation=run('state.assistantConversation');assert.equal(get('assistant-form').dataset.busy,'true');
  const composer=get('assistant-input');
  const arrow=(key,options={})=>{
    let handled=false;
    composer.listeners.keydown({key,...options,preventDefault(){handled=true;}});
    return handled;
  };
  assert.equal(arrow('ArrowUp'),true);
  assert.equal(composer.value,'请检查服务状态');
  assert.equal(arrow('ArrowDown'),true);
  assert.equal(composer.value,'');
  get('assistant-input').value='还没发出的第二条消息';get('assistant-form').listeners.submit({preventDefault(){}});
  assert.equal(get('assistant-input').value,'还没发出的第二条消息');
  run("tab('jobs',true)");assert.equal(run('state.activeTab'),'jobs');
  run('newAssistantConversation()');assert.notEqual(run('state.assistantConversation'),waitingConversation);
  assert.equal(arrow('ArrowUp'),false);
  assert.equal(composer.value,'');
  assert.equal(get('assistant-form').dataset.busy,undefined);
  finishPlan({body:{plan:{action:'chat',reply:'原会话的回复'}}});await slowRequest;
  assert(!text(get('assistant-messages')).includes('原会话的回复'));
  context.waitingConversation=waitingConversation;run('selectAssistantConversation(waitingConversation)');await new Promise(resolve=>setImmediate(resolve));
  assert.match(text(get('assistant-messages')),/原会话的回复/);
  for(const options of [{isComposing:true},{shiftKey:true},{ctrlKey:true},{metaKey:true},{altKey:true}])
    assert.equal(arrow('ArrowUp',options),false);
  arrow('ArrowUp');assert.equal(composer.value,'请检查服务状态');
  arrow('ArrowUp');assert.equal(composer.value,'继续解释这个报告');
  arrow('ArrowDown');assert.equal(composer.value,'请检查服务状态');
  arrow('ArrowDown');assert.equal(composer.value,'还没发出的第二条消息');
  assert.equal(arrow('ArrowDown'),false);
  // Persisted chats restore only text/references, not executable confirmations.
  const beforeHistory=calls.length;
  const hiddenReportSource={reference:1,job_id:'job-'+'a'.repeat(32),excerpt_id:'a'.repeat(64)+':0',sha256:'a'.repeat(64),text:'不应在回答末尾展开的报告原文',anchor:'evidence'};
  route=async path=>path.startsWith('/conversations?') ? {body:{items:[{id:'restored-chat',title:'历史分析',revision:4}]}} : path==='/conversations/restored-chat' ? {body:{id:'restored-chat',revision:4,snapshot:{title:'历史分析',messages:[{role:'user',content:'分析 trace'},{role:'assistant',content:'请确认提交分析 [1]',sources:[hiddenReportSource]}],history:[],attachments:[{dataset_id:'attachment-1',name:'one.ftrace',side:'target',kind:'trace'}],selected_job_id:'restored-job',draft:'继续追问'}}} : path==='/jobs/restored-job' ? {body:{id:'restored-job',status:'running',allowed_actions:[]}} : path.endsWith('/artifacts') ? {body:{items:[]}} : {body:{revision:5}};
  const savedCharts=run("conversationSnapshot({title:'统计',provider:'langchain',messages:[],pendingResult:{reply:'已完成统计',statistics:[{...statisticsData,job_id:'job-'+'b'.repeat(32)}]}})");
  assert.equal(savedCharts.messages[0].statistics.group,'application');
  assert(!JSON.stringify(savedCharts).includes('应用A'));
  const historyRoute=route;
  route=async path=>{
    if(path.includes('/statistics?')) return {body:{...context.statisticsData,job_id:savedCharts.messages[0].statistics.job_id}};
    const data=await historyRoute(path);
    if(path==='/conversations/restored-chat') data.body.snapshot.messages.push(...savedCharts.messages);
    return data;
  };
  await run('loadSavedConversations();');await run("openSavedConversation('restored-chat')");
  const reloadChart=descendants(get('assistant-messages')).find(x=>x.textContent==='加载图表与表格');
  assert(reloadChart);
  assert(!calls.slice(beforeHistory).some(x=>x.path.includes('/statistics?')));
  await reloadChart.listeners.click();
  assert(calls.at(-1).path.startsWith('/jobs/'+savedCharts.messages[0].statistics.job_id+'/statistics?group=application'));
  assert.match(text(get('assistant-messages')),/应用A/);
  assert.equal(get('assistant-input').value,'继续追问');assert.match(text(get('assistant-messages')),/请确认提交分析/);
  arrow('ArrowUp');assert.equal(composer.value,'分析 trace');
  arrow('ArrowUp');assert.equal(composer.value,'分析 trace');
  run('saveAssistantConversation(false)');
  assert.equal(run("conversationSnapshot(assistantConversations.find(x=>x.id==='restored-chat')).draft"),'继续追问');
  arrow('ArrowDown');assert.equal(composer.value,'继续追问');
  arrow('ArrowUp');
  composer.value+='\n补充问题';composer.listeners.input();
  composer.selectionStart=composer.selectionEnd=composer.value.length;
  assert.equal(arrow('ArrowUp'),false);
  composer.selectionStart=0;
  assert.equal(arrow('ArrowUp'),false);
  composer.selectionEnd=0;
  arrow('ArrowUp');assert.equal(composer.value,'分析 trace');
  arrow('ArrowDown');assert.equal(composer.value,'分析 trace\n补充问题');
  assert.match(text(get('assistant-messages')),/\[1\]/);
  assert.doesNotMatch(text(get('assistant-messages')),/报告摘录|查看来源报告|不应在回答末尾展开的报告原文/);
  assert(!text(get('assistant-messages')).includes(hiddenReportSource.job_id));
  assert(!descendants(get('assistant-messages')).some(x=>x.tag==='button' && x.textContent==='确认提交分析'));
  assert.equal(calls.slice(beforeHistory).filter(x=>x.method!=='GET').length,0);
  assert.equal(run('state.assistantAttachments[0].id'),'attachment-1');assert.match(text(get('assistant-attachments')),/已上传/);
  const restoredTask=descendants(get('assistant-messages')).find(x=>x.tag==='button' && x.textContent==='查看任务');
  run("tab('assistant');state.assistantExecuting=true");restoredTask.listeners.click();
  await new Promise(resolve=>setImmediate(resolve));await new Promise(resolve=>setImmediate(resolve));
  assert.equal(run('state.activeTab'),'jobs');assert.equal(get('job-detail').hidden,false);
  assert.match(text(get('job-detail-content')),/restored-job/);
  run("state.assistantExecuting=false;tab('assistant')");
  const edit=descendants(get('assistant-messages')).find(x=>x.tag==='button' && x.attrs['aria-label']==='编辑后重发');await edit.listeners.click();
  assert.equal(get('assistant-input').value,'分析 trace');
  run('saveAssistantConversation(false)');await run("persistConversation(assistantConversations.find(x=>x.id==='restored-chat'))");
  const stored=JSON.parse(calls.findLast(x=>x.path==='/conversations/restored-chat' && x.method==='PUT').body);
  assert.equal(stored.revision,4);assert.equal(stored.snapshot.attachments[0].dataset_id,'attachment-1');assert(!JSON.stringify(stored).includes('listeners'));
  assert.deepEqual(stored.snapshot.messages[1].sources,[hiddenReportSource]);
  assert.equal(stored.snapshot.messages[1].content,'请确认提交分析 [1]');
  const beforeOtherAccount=calls.length;run("state.user={id:'other-user'}");
  await run("persistConversation(assistantConversations.find(x=>x.id==='restored-chat'))");assert.equal(calls.length,beforeOtherAccount);
  // Task deletion confirms irreversible cleanup, refreshes only current data,
  // and never switches the task-management page back to chat.
  context.confirm=()=>false;
  run("state.activeTab='jobs';state.selectedJob='job-delete';state.jobs=[{id:'job-delete'}]");
  const deleteControl=run("jobActions({id:'job-delete',allowed_actions:['delete']})").children[0];
  const beforeDelete=calls.length;
  await deleteControl.listeners.click();assert.equal(calls.length,beforeDelete);
  context.confirm=()=>true;route=async()=>({body:{items:[]}});
  await deleteControl.listeners.click();
  assert(calls.slice(beforeDelete).some(x=>x.path==='/jobs/job-delete' && x.method==='DELETE'));
  assert.equal(run('state.selectedJob'),null);assert.equal(run('state.activeTab'),'jobs');
  // Exercise the real XHR upload path: a mid-stream disconnect is distinct
  // from deployment/version errors and never replays the POST.
  let xhrSends=0, xhrMode='disconnect';
  context.XMLHttpRequest=class {
    constructor(){this.events={};this.headers={};this.upload={addEventListener:(type,fn)=>{this.progress=fn;}};}
    open(method,url){this.method=method;this.url=url;}
    setRequestHeader(key,value){this.headers[key]=value;}
    getResponseHeader(){return 'old-release';}
    addEventListener(type,fn){this.events[type]=fn;}
    send(body){
      xhrSends++;assert.equal(this.method,'POST');assert.equal(this.headers['X-Workbench-Release'],'old-release');
      queueMicrotask(()=>{
        this.progress({loaded:Math.floor(body.size*.09),total:body.size,lengthComputable:true});
        if(xhrMode==='disconnect') this.events.error();
        else {this.status=507;this.responseText=JSON.stringify({error_code:'capacity_exceeded'});this.events.load();}
      });
    }
  };
  await assert.rejects(run("request('/projects/p/uploads?name=sample.ftrace',{method:'POST',body:new Blob(['synthetic trace']),onUploadProgress:()=>{}})"),error=>error.code==='upload_interrupted' && /上传连接中断/.test(error.message) && !/服务.*更新/.test(error.message));
  assert.equal(xhrSends,1);assert.equal(run('releaseChanged'),false);
  assert.equal((await run("request('/status')")).status,'ok');
  xhrMode='quota';
  await assert.rejects(run("request('/projects/p/uploads?name=sample.ftrace',{method:'POST',body:new Blob(['synthetic trace']),onUploadProgress:()=>{}})"),error=>error.code==='capacity_exceeded');
  assert.equal(xhrSends,2);delete context.XMLHttpRequest;
  // Restart failures issue only a status probe, and do not replay mutations.
  get('job-search').value='';get('job-status-filter').value='';
  run("state.user={id:'u'};state.project={id:'p'};state.selectedJob=null");
  healthResult={status:502,body:{}};let before=calls.length;
  await run('poll()');assert.deepEqual(calls.slice(before).map(x=>x.path),['/status']);
  assert.match(get('poll-status').textContent,/等待服务恢复/);
  route=async()=>({body:{items:[]}});healthResult={body:{status:'ok'}};before=calls.length;
  await run('poll()');assert(calls.slice(before).some(x=>x.path.startsWith('/jobs?')));
  assert(!calls.slice(before).some(x=>x.path.startsWith('/datasets') || x.path.startsWith('/version-datasets')));
  assert(calls.slice(before).every(x=>x.method==='GET'));assert.match(get('notice').textContent,/已恢复/);
  before=calls.length;run("state.activeTab='datasets'");await run('refreshCurrentPage()');
  assert.deepEqual(calls.slice(before).map(x=>x.path),['/datasets?limit=20','/version-datasets']);
  before=calls.length;await run('poll()');
  assert.deepEqual(calls.slice(before).map(x=>x.path),['/status','/datasets?limit=20&poll=true','/version-datasets?poll=true']);
  route=async (path,options)=>options.headers['If-None-Match']==='"same"'
    ? {status:304,invalidJson:true}
    : {etag:'"same"',body:{items:[{id:'stable-poll-dataset',status:'ready',created:1,assets:[]}]}};
  await run('loadDatasets(false,state.generation,true)');
  const stableDatasetList=run('state.datasets');
  await run('loadDatasets(false,state.generation,true)');
  assert.equal(calls.at(-1).headers['If-None-Match'],'"same"');
  assert.equal(run('state.datasets'),stableDatasetList);
  const leases=new Map(),channels=new Set();
  context.window.localStorage={
    getItem:key=>leases.get(key) ?? null,
    setItem:(key,value)=>leases.set(key,value),
    removeItem:key=>leases.delete(key)
  };
  context.BroadcastChannel=class {
    constructor(name){this.name=name;channels.add(this);}
    postMessage(data){for(const peer of channels) if(peer!==this && peer.name===this.name) queueMicrotask(()=>peer.onmessage({data}));}
    close(){channels.delete(this);}
  };
  run("globalThis.firstTab=createPollRelay('u');globalThis.secondTab=createPollRelay('u')");
  before=calls.length;
  const sharedPage=await run("firstTab.get('/datasets?limit=20&poll=true')");
  assert.equal(sharedPage.body.items[0].id,'stable-poll-dataset');
  const leader=JSON.parse(leases.get('u')).owner;
  assert.equal((await run("secondTab.get('/datasets?limit=20&poll=true','\"same\"')")).body,undefined);
  await run("secondTab.get('/jobs?limit=20&q=other-tab')");
  assert.deepEqual(calls.slice(before).map(x=>x.path),['/datasets?limit=20&poll=true','/jobs?limit=20&q=other-tab']);
  assert.equal(JSON.parse(leases.get('u')).owner,leader);
  run('firstTab.close()');
  await run("secondTab.get('/datasets?limit=20&poll=true')");
  assert.notEqual(JSON.parse(leases.get('u')).owner,leader);
  run('secondTab.close()');
  delete context.BroadcastChannel;delete context.window.localStorage;
  run("state.activeTab='jobs'");
  const pollTimer=context.setTimeout,pollClearTimer=context.clearTimeout;
  context.setTimeout=(callback,delay)=>delay===15000?setImmediate(callback):null;
  context.clearTimeout=clearImmediate;
  route=async (path,options)=>path.startsWith('/jobs?')
    ? new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new Error('aborted')),{once:true}))
    : {body:{items:[]}};
  try {
    await run('poll()');
    assert.match(get('poll-status').textContent,/更新超时/);
    assert.match(get('notice').textContent,/读取超时/);
  } finally {
    context.setTimeout=pollTimer;context.clearTimeout=pollClearTimer;
  }
  route=async path=>path.startsWith('/jobs?')?{status:500,body:{}}:{body:{items:[]}};
  await run('poll()');assert.match(get('poll-status').textContent,/更新失败/);
  assert.doesNotMatch(formHtml,/id="(?:history-review|analysis-scheduled-at|analysis-application)"/);
  assert.match(formHtml,/分析思路（选填）/);
  // Server-grounded commands submit through the normal API without a second
  // confirmation. Stale sessions and unavailable actions still never mutate.
  const autoBefore=calls.length,originalFill=run('fillAssistantAnalysis'),originalDraft=run('analysisDraft');
  context.autoFill=async()=>{};
  context.autoDraft=()=>({projectId:'p',dataset_ids:['auto-data'],dataset_roles:{'auto-data':'target'},profile_id:'profile',kind:'trace',frame_platform:'aosp',windows:[],history_ids:[]});
  run("fillAssistantAnalysis=autoFill;analysisDraft=autoDraft;state.user={id:'u'};state.project={id:'p'};state.assistantMutationBusy=false");
  get('analysis-dialog').open=false;
  route=async(path,options)=>path==='/projects/p/jobs' && options.method==='POST' ? {body:{id:'auto-job',kind:'analysis',status:'queued'}} : {body:{items:path.includes('/datasets')?[{id:'auto-data',project_id:'p',status:'ready',assets:[]}]:[]}};
  await run("applyAssistantPlan({action:'submit_analysis',execution:'auto',parameters:{dataset_ids:['auto-data']}},state.generation)");
  assert(calls.slice(autoBefore).some(item=>item.path==='/projects/p/jobs' && item.method==='POST'));
  assert.equal(get('analysis-dialog').open,false);assert.equal(run('state.assistantMutationBusy'),false);
  const cancelBefore=calls.length;
  route=async(path)=>path==='/jobs/auto-job' ? {body:{id:'auto-job',status:'running',allowed_actions:['cancel']}} : {body:{items:[]}};
  await run("applyAssistantPlan({action:'cancel',execution:'auto',job_id:'auto-job'},state.generation)");
  assert(calls.slice(cancelBefore).some(item=>item.path==='/jobs/auto-job/cancel' && item.method==='POST'));
  const staleBefore=calls.length;
  await run("applyAssistantPlan({action:'cancel',execution:'auto',job_id:'auto-job'},state.generation-1)");
  assert.equal(calls.length,staleBefore);
  route=async(path)=>path==='/jobs/auto-job' ? {body:{id:'auto-job',status:'completed',allowed_actions:[]}} : {body:{items:[]}};
  await run("applyAssistantPlan({action:'cancel',execution:'auto',job_id:'auto-job'},state.generation)");
  assert(!calls.slice(staleBefore).some(item=>item.method==='POST'));
  let finishDetail;
  route=async path=>path==='/jobs/auto-job' ? await new Promise(resolve=>{finishDetail=resolve;}) : {body:{items:[]}};
  const switching=run("applyAssistantPlan({action:'cancel',execution:'auto',job_id:'auto-job'},state.generation)");
  await new Promise(resolve=>setImmediate(resolve));run('newAssistantConversation()');
  const switchedBefore=calls.length;
  finishDetail({body:{id:'auto-job',status:'running',allowed_actions:['cancel']}});
  await assert.rejects(switching,/会话/);
  assert(!calls.slice(switchedBefore).some(item=>item.method==='POST'));
  assert.equal(run('state.assistantMutationBusy'),false);
  context.originalFill=originalFill;context.originalDraft=originalDraft;
  run('fillAssistantAnalysis=originalFill;analysisDraft=originalDraft');
  // A version source keeps whatever role the requester states, and registration
  // is no longer refused because another dataset already occupies a side. Provider matching stays exact.
  route=async path=>({body:
    path.endsWith('/products') ? {query_id:'products',items:[{id:'prod',name:'Phone'}]} :
    path.endsWith('/versions') ? {query_id:'versions',items:[{id:'v',name:'1.2.3'}]} : {query_id:'summary',file_count:1}});
  const baselineGroups=await run("resolveAssistantVersion({version_name:'1.2.3',side:'baseline'},()=>{})");
  assert.equal(baselineGroups[0].side,'baseline');
  const autoGroups=await run("resolveAssistantVersion({version_name:'1.2.3'},()=>{})");
  assert.equal(autoGroups[0].side,'target');
  // The large-file production entry uses bounded parallel chunks, skips durable
  // receipts and retries only the failed block before one finalization request.
  const realChunkRequest=run('request'),realChunkHash=run('hashAttachment'),realTimeout=context.setTimeout;
  context.chunkFile=new Blob([Buffer.alloc(17*1048576+1)]);context.chunkFile.name='large.ftrace';
  const chunkCalls=[],attempts=new Map(),confirmedChunks=new Set([0]);let activeChunks=0,maxChunks=0,completions=0;
  context.chunkProgress=[];
  context.protocolRequest=async(path,options)=>{
    if(path.endsWith('/reuse')) return {reused:false};
    if(path.endsWith('/sessions')) return {session_id:'upload-'+'a'.repeat(32),chunk_size:4*1048576,parallel_requests:4,received:[0]};
    if(path.endsWith('/complete')) {completions++;assert.equal(confirmedChunks.size,5);return {id:'chunk-dataset',status:'accepted'};}
    const index=Number(path.split('/').at(-1));chunkCalls.push(index);activeChunks++;maxChunks=Math.max(maxChunks,activeChunks);
    await new Promise(resolve=>setImmediate(resolve));activeChunks--;
    attempts.set(index,(attempts.get(index)||0)+1);
    if(index===2 && attempts.get(index)===1) throw Object.assign(new Error('synthetic lost response'),{code:'upload_interrupted'});
    options.onUploadProgress(options.body.size,options.body.size);confirmedChunks.add(index);return {status:'receiving'};
  };
  context.setTimeout=fn=>{setImmediate(fn);return 0;};
  run("request=(...args)=>protocolRequest(...args);hashAttachment=async()=> 'a'.repeat(64);state.project={id:'p'};");
  const chunkResult=await run("admitAttachment(chunkFile,'p','target','trace',state.generation,(text,loaded,total)=>chunkProgress.push({loaded,total}))");
  assert.equal(chunkResult.id,'chunk-dataset');assert.equal(maxChunks,4);assert.equal(completions,1);
  assert(!chunkCalls.includes(0));assert.equal(attempts.get(2),2);
  assert(context.chunkProgress.every(item=>item.loaded>=0 && item.loaded<=context.chunkFile.size));
  assert.equal(context.chunkProgress.at(-1).loaded,context.chunkFile.size);
  let staleChunkCalls=0;
  context.protocolRequest=async()=>{staleChunkCalls++;return {};};
  await assert.rejects(run("admitAttachment(chunkFile,'p','target','trace',state.generation,()=>{},()=>true)"),/停止上传/);
  assert.equal(staleChunkCalls,0);
  context.realChunkRequest=realChunkRequest;context.realChunkHash=realChunkHash;
  run('request=realChunkRequest;hashAttachment=realChunkHash');context.setTimeout=realTimeout;
  route=async()=>({invalidJson:true});await assert.rejects(run("request('/jobs')"),error=>error.code==='invalid_response');
  serverRelease='new-release';before=calls.length;await run('poll()');
  assert.deepEqual(calls.slice(before).map(x=>x.path),['/status']);assert.match(get('notice').textContent,/服务已更新/);
  before=calls.length;await run('poll()');assert.equal(calls.length,before);
  await assert.rejects(run("request('/projects/p/jobs',{method:'POST',body:{}})"),error=>error.code==='release_changed');assert.equal(calls.length,before);
  get('duration-threshold-number').value='55';
  await run("fillAssistantAnalysis({application_name:'微信'})");assert.equal(get('analysis-intent').value,'应用：微信');
  assert.equal(get('duration-threshold-number').value,'55');
  await run("fillAssistantAnalysis({})");assert.equal(get('analysis-intent').value,'');
  run("renderAssistantJobProgress(document.getElementById('app-check-progress'),{id:'job-check',status:'completed',progress:{application_checks:[{message:'已检查微信：未观测到启动过程，保留默认分析结果。'}]}})");
  assert.match(text(get('app-check-progress')),/已检查微信.*保留默认分析结果/);
  run("state.detailJob='last';$('job-detail').hidden=false;$('job-detail-backdrop').hidden=false;signedOut()");
  assert.equal(run('state.detailJob'),null);assert.equal(run('state.selectedJob'),null);assert.equal(get('job-detail-backdrop').hidden,true);
  assert.equal(run("datasetCanAnalyze({status:'ready',input_availability:'missing'})"),false);
  assert.equal(run("datasetCanAnalyze({status:'ready'})"),true);
  run("state.datasets=[{id:'missing-input',name:'Synthetic missing input',status:'ready',input_availability:'missing',source_type:'upload'}];renderDatasetManager()");
  assert.match(text(get('data-manager')),/原始输入缺失/);
  // Per-side unions precede the intersection; no case occurs in all four datasets.
  run("state.project={id:'p',allowed_actions:['task.submit']};state.datasets=[{id:'A',test_cases:['music']},{id:'B',test_cases:['camera','target-only']},{id:'C',test_cases:['music']},{id:'D',test_cases:['camera','baseline-only']}];state.datasetRoles={A:'target',B:'target',C:'baseline',D:'baseline'}");
  get('dataset-selection').replaceChildren(...['A','B','C','D'].map(id=>Object.assign(new Element('input'),{value:id,checked:true})));
  run('updateTestCases()');
  assert.deepEqual(get('analysis-test-case').children.map(option=>option.value),['camera','music']);
  get('analysis-test-case').children.forEach(option=>option.selected=true);
  get('profile-select').value='profile';get('kind-select').value='trace';get('platform-select').value='all';
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['camera','music']);
  run("state.datasetRoles.D='target';updateTestCases()");
  assert.deepEqual(get('analysis-test-case').children.map(option=>option.value),['music']);
  assert.deepEqual(Array.from(run('analysisDraft().test_case_names')),['music']);
  console.log('UI behavior checks passed: restart recovery, release fencing and existing flows');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
