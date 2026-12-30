const API = '/api/workbench/v1';
const {artifact,job,project} = document.body.dataset;
const frame = document.getElementById('report-frame');
const summaryReturn = document.getElementById('return-operation-summary');
const status = document.getElementById('evidence-status');
const loading = document.getElementById('report-loading');
let loadId, reportPlatform;
const revision = document.body.dataset.revision;
const dialog = document.getElementById('feedback-dialog');
const form = document.getElementById('feedback-form');
const result = document.getElementById('feedback-result');
const errorLabel = document.getElementById('feedback-error');
const send = document.getElementById('feedback-send');
let selection;
function openFeedback(locator, label) {
  if(dialog.open || send.disabled) return;
  selection=locator;
  form.reset();
  errorLabel.textContent='';
  result.textContent='';
  document.getElementById('feedback-context').textContent=label;
  dialog.showModal();
}
document.getElementById('report-feedback').addEventListener('click',()=>openFeedback(null,'整份报告 · '+job));
document.getElementById('feedback-cancel').addEventListener('click',()=>dialog.close());
form.addEventListener('submit',async event=>{
  event.preventDefault();
  if(send.disabled)return;
  const submitter=document.getElementById('feedback-submitter').value.trim();
  if(!submitter){errorLabel.textContent='请填写提交人的姓名或工号。';return;}
  const description=document.getElementById('feedback-description').value.trim();
  if(!description){errorLabel.textContent='请填写问题描述。';return;}
  const category=document.getElementById('feedback-category').value;
  send.disabled=true;
  errorLabel.textContent='正在提交…';
  try {
    const session=await fetch(API+'/session');
    if(!session.ok)throw new Error('请重新登录后再提交。');
    const response=await fetch(API+'/artifacts/'+encodeURIComponent(artifact)+'/issues',{
      method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':(await session.json()).csrf},
      body:JSON.stringify({revision,category,description,submitter,frame:selection})
    });
    const data=await response.json();
    if(!response.ok)throw new Error(data.message||'提交失败，请重试。');
    dialog.close();
    result.textContent='已提交，可在问题管理中查看';
  }catch(error){errorLabel.textContent=error.message;}
  finally{send.disabled=false;}
});

const assistant=document.getElementById('report-assistant');
const assistantView=document.getElementById('assistant-view');
const toggle=document.getElementById('report-assistant-toggle');
let assistantReady=false, pendingFrame=null;
function expandAssistant(expand){
  assistant.classList.toggle('collapsed',!expand);
  toggle.textContent=expand?'收起':'展开';
  toggle.setAttribute('aria-expanded',String(expand));
}
toggle.addEventListener('click',()=>expandAssistant(assistant.classList.contains('collapsed')));
function sendReportContext(){
  assistantView.contentWindow.postMessage({type:'codrax.report-context',job,selection:pendingFrame},location.origin);
  pendingFrame=null;
}

summaryReturn.addEventListener('click',()=>{
  frame.contentWindow.postMessage({type:'perfsage.return-to-summary',load_id:loadId},'*');
});
frame.addEventListener('load', () => {
  document.body.classList.remove('opening-sheet');
  loading.hidden = true;
});
frame.addEventListener('error', () => {
  loading.textContent = '报告加载失败，请刷新页面重试。';
  loading.hidden = false;
});

function loadReport(page='', platform='', issue=null) {
  const sheet=!!issue?.has('sheet');
  document.body.classList.toggle('opening-sheet',sheet);
  document.body.classList.toggle('viewing-sheet',sheet);
  loadId = crypto.getRandomValues(new Uint32Array(4)).join('-');
  reportPlatform = platform;
  summaryReturn.hidden = true;
  const params = new URLSearchParams({load_id:loadId,feedback:'1',frame_chat:'1',summary_return:'1',viewer:'compact',payload:'stream'});
  params.set('sheet_revision',revision);
  params.set('sheet_artifact',artifact);
  if(issue)for(const key of ['issue_key','issue_index','issue_side'])params.set(key,issue.get(key));
  if (platform) params.set('app_platform',platform);
  status.replaceChildren();
  loading.textContent = sheet?'正在加载问题证据单…':'正在加载分析报告…';
  loading.hidden = false;
  const fragment=issue?.has('sheet')?'#'+issue.toString():page?'#'+page:'';
  frame.src = API + `/artifacts/${encodeURIComponent(artifact)}/online?${params}` + fragment;
}

window.addEventListener('message',async event => {
  if(event.source===assistantView.contentWindow && event.origin===location.origin && event.data?.type==='codrax.assistant-ready'){
    assistantReady=true;
    sendReportContext();
    return;
  }
  if (event.source !== frame.contentWindow || event.origin !== 'null') return;
  const data = event.data;
  if (!data || data.load_id !== loadId) return;
  if(data.type==='perfsage.sheet-opened'){
    document.body.classList.add('viewing-sheet');
    return;
  }
  if(data.type==='perfsage.sheet-closed'){
    document.body.classList.remove('viewing-sheet');
    const issue=new URLSearchParams(location.hash.slice(1));
    if(!issue.has('sheet'))return;
    issue.delete('sheet');
    history.replaceState(null,'','#'+issue);
    return;
  }
  if(data.type==='perfsage.summary-return-visible'){
    summaryReturn.hidden=data.visible!==true;
    return;
  }
  if(data.type==='perfsage.report-part'){
    const {key,token,load_id}=data;
    const platformPayload=key==='platform-payload';
    if(typeof key!=='string'||(!platformPayload&&!/^codrax-(answer|trace-window|frame-evidence|baseline-evidence)-[0-9]+$/.test(key))||
       typeof token!=='string'||!/^[a-f0-9]{64}$/.test(token))return;
    const params=new URLSearchParams({viewer:'compact',view:token,part:key,payload:'stream'});
    if(data.bundle){
      params.set('bundle','1');
      if(data.extra){
        if(typeof data.extra!=='string'||!/^codrax-trace-window-[0-9]+$/.test(data.extra))return;
        params.set('extra',data.extra);
      }
    }
    if(reportPlatform)params.set('app_platform',reportPlatform);
    const reply={type:'perfsage.report-part-result',load_id,key,token};
    try{
      const response=await fetch(API+'/artifacts/'+encodeURIComponent(artifact)+'/online?'+params);
      const format=response.headers.get('X-Report-Part');
      if(response.ok&&platformPayload&&format==='platform'){
        if(load_id===loadId)frame.contentWindow.postMessage({...reply,stream:response.body},'*',[response.body]);
        return;
      }
      if(response.ok&&!platformPayload&&(data.bundle?format==='bundle':['json','gzip'].includes(format))){
        reply.body=await response.text();
        reply.packed=format==='gzip';
        reply.bundle=format==='bundle';
      }else{
        reply.error=response.ok?'报告证据格式不匹配，请刷新报告。':
          ({401:'登录已过期，请重新登录。',403:'当前账号无权读取这份证据。',
            404:'当前报告版本找不到请求的证据，请刷新报告。',409:'报告版本已变化，请刷新报告后重新选择帧。'})[response.status]
          ||'证据请求失败（HTTP '+response.status+'）。';
        reply.retryable=response.status>=500;
      }
    }catch{
      reply.error='读取报告证据时连接中断，请检查工作台服务。';
      reply.retryable=true;
    }
    if(load_id===loadId)frame.contentWindow.postMessage(reply,'*');
    return;
  }
  if(data.type==='perfsage.frame-chat' && data.frame && typeof data.label==='string'){
    const {section,side,index}=data.frame;
    pendingFrame={frame:{revision,section,side,index},label:data.label,preview:data.preview,vsync:data.vsync,application_environment:data.application_environment};
    expandAssistant(true);
    if(assistantReady)sendReportContext();
    return;
  }
  if(data.type==='perfsage.frame-feedback' && data.frame && typeof data.label==='string'){
    openFeedback(data.frame,data.label);
    return;
  }
  if(data.type==='perfsage.frame-unavailable'){
    result.textContent='原帧已无法定位，请核对报告版本。';
    return;
  }
  if (data.type === 'perfsage.report-platform') {
    // The parent must navigate the sandbox so the Strict session cookie is sent.
    if (['harmony','guest','unassigned'].includes(data.platform) && ['overview','frame'].includes(data.page)) {
      loadReport(data.page,data.platform);
    }
    return;
  }
  if (data.type !== 'perfsage.evidence' || typeof data.evidence_id !== 'string') return;
  // Only resolve registered evidence, never a URL supplied by the report.
  try {
    const response = await fetch(API+`/jobs/${encodeURIComponent(job)}/evidence/${encodeURIComponent(data.evidence_id)}`);
    const evidence = await response.json();
    if (data.load_id !== loadId) return;
    if (!response.ok) {
      status.textContent = evidence.message || '无法读取该证据。';
      return;
    }
    const summary = document.createElement('pre');
    summary.textContent = JSON.stringify(evidence.summary || evidence,null,2);
    status.replaceChildren(summary);
    if ((evidence.allowed_actions || []).includes('download') && evidence.asset_id) {
      const link = document.createElement('a');
      link.textContent = '下载该证据的原始 Trace';
      link.href = API + `/projects/${encodeURIComponent(project)}/assets/${encodeURIComponent(evidence.asset_id)}/download`;
      link.setAttribute('download','');
      status.append(link);
    }
  } catch {
    if (data.load_id === loadId) status.textContent = '证据加载失败，请稍后重试。';
  }
});
assistantView.src='/?report_assistant=1';
function openLocation(){
  const issue = new URLSearchParams(location.hash.slice(1));
  if(issue.has('issue_key') && issue.get('revision')===revision){
    loadReport('frame',issue.get('section'),issue);
  }else{
    if(issue.has('issue_key'))result.textContent='报告已更新，无法定位原帧。';
    loadReport();
  }
}
window.addEventListener('hashchange',openLocation);
openLocation();
