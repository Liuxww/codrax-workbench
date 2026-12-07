const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

test('replacing Trace attachments immediately sends only the new files', async () => {
  const source=fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
  const old=[{id:'dataset-old',name:'prior.ftrace'}];
  const job='job-'+'a'.repeat(32);
  const history=[{role:'assistant',content:'旧问题的结论'}];
  const conversation={id:'one',title:'已有对话',history,attachments:old,selectedJob:job,
    pendingInvestigation:{job_id:job},inquiryContext:{job_ids:[job]},analysisDraft:{parameters:{dataset_ids:['dataset-old']}}};
  const state={generation:1,assistantConversation:'one',user:{id:'user'},selectedJob:job,assistantAttachments:old,assistantHistory:history};
  const fresh=[{file:{name:'qqmusic_trace.ftrace'}},{file:{name:'trace.ftrace'}}];
  const messages=[];
  const node=(tag,text='')=>({tag,text,dataset:{},children:[],append(value){this.children.push(value);}});
  const noop=()=>{};
  const context=vm.createContext({state,assistantConversations:[conversation],node,TextEncoder,AbortController,
    $:()=>({value:'profile',dataset:{}}),openAssistant:noop,updateAssistantComposer:noop,renderAssistantJobChoices:noop,
    renderAssistantAttachments:noop,saveAssistantConversation:noop,appendInquirySources:noop,appendInquiryToolCalls:noop,
    assistantMessage(text){const message=node('div',text);messages.push(message);return message;},
    assistantActivity:()=>({update:noop,finish:noop}),
    uploadAssistantAttachments:async(_,items)=>{
      assert.deepEqual(Array.from(items,item=>item.file.name),['qqmusic_trace.ftrace','trace.ftrace']);
      items[0].id='dataset-new-one';items[1].id='dataset-new-two';
      state.assistantAttachments=[{id:'dataset-other-chat'}];
    },
    request:async(_,options)=>{
      assert.deepEqual(Array.from(options.body.attachment_ids),['dataset-new-one','dataset-new-two']);
      assert.equal(options.body.history.length,0);
      assert.equal(options.body.selected_job_id,undefined);
      assert.equal(options.body.inquiry_context,undefined);
      assert.equal(options.body.has_analysis_draft,undefined);
      return {provider:'codrax',reply:'新文件的结论'};
    },
  });
  for(const [start,end] of [['function setAssistantAttachments(','function renderAssistantAttachments('],
    ['async function sendInquiry(',"$('assistant-close').addEventListener"]]) {
    vm.runInContext(source.slice(source.indexOf(start),source.indexOf(end)),context);
  }
  context.setAssistantAttachments(fresh);
  assert.equal(conversation.attachments,fresh);
  assert.equal(conversation.pendingInvestigation,undefined);
  await context.sendInquiry('这两个 Trace 的性能问题差异是什么？');
  assert.match(messages[0].children[0].text,/qqmusic_trace\.ftrace、trace\.ftrace/);
  assert.equal(messages.at(-1).text,'新文件的结论');
});

test('frame replay evidence remains downloadable from a saved answer', () => {
  const source=fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
  const context={API:'/api/workbench/v1',node:(tag,text)=>({tag,text}),TextEncoder};
  vm.createContext(context);
  for(const [start,end] of [['function appendReplayEvidence(','function appendInquirySources('],
    ['function conversationSnapshot(','function scheduleConversationSave(']]) {
    vm.runInContext(source.slice(source.indexOf(start),source.indexOf(end)),context);
  }
  const ref={job_id:'job-held',id:'replay-held'};
  const answer={className:'assistant-answer',toolCalls:[],children:[{dataset:{rawText:'有 5 帧证据不足。'}}],
    append(item){this.children.push(item);}};
  context.appendReplayEvidence(answer,ref);
  assert.equal(answer.children[1].href,'/api/workbench/v1/jobs/job-held/frame-issue-replays/replay-held');
  assert.equal(answer.children[1].download,'replay-held.json');
  const snapshot=context.conversationSnapshot({transcript:[answer],history:[]});
  assert.deepEqual(snapshot.messages[0].frame_replay,ref);
});

test('the composer submits a private Skill version and keeps terminal progress in the originating chat', async () => {
  const source = fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
  const node = (tag,text='') => ({tag,textContent:text,value:'',children:[],append(...items){this.children.push(...items);}});
  const controls = new Map();
  const $ = id => {
    if(!controls.has(id)) controls.set(id,node('div'));
    return controls.get(id);
  };
  const state = {generation:1,assistantConversation:'one',user:{id:'analyst'}};
  const conversation = {id:'one',title:'查询',selectedJob:'job-one',attachments:[],history:[]};
  const activityNode = node('div');
  const chosen = {id:'skill-one',version:2,name:'调度等待',body:'选择 Runnable 最大的帧'};
  $('assistant-skills').activeSkill=chosen;
  const noop=()=>{};
  const context = {
    state,assistantConversations:[conversation],$,node,TextDecoder,TextEncoder,AbortController,ReadableStream,
    setActiveSkill:()=>{$('assistant-skills').activeSkill=null;},openAssistant:noop,assistantMessage:()=>node('div'),
    uploadAssistantAttachments:async()=>{},updateAssistantComposer:noop,saveAssistantConversation:noop,
    assistantActivity:()=>({element:activityNode,update:noop,finish:noop}),persistConversation:async()=>{},guarded:fn=>fn(),
    request:async(url,options)=>{
      assert.equal(url,'/chat');
      assert.deepEqual(JSON.parse(JSON.stringify(options.body.skill)),{id:'skill-one',version:2});
      assert.equal(options.body.selected_job_id,'job-one');
      options.onEvent({type:'status',phase:'allocated',endpoint:'worker-2',message:'已分配调查实例 worker-2'});
      state.assistantConversation='two';
      options.onEvent({type:'investigation_log',endpoint:'worker-2',elapsed_seconds:8,message:'→ 正在收集证据'});
      return {provider:'codrax',reply:'已查到保存帧。'};
    }
  };
  vm.createContext(context);
  const start=source.indexOf('async function sendInquiry(');
  vm.runInContext(source.slice(start,source.indexOf("$('assistant-close').addEventListener",start)),context);
  await context.sendInquiry('按这个方法查');
  assert.equal($('assistant-skills').activeSkill,null);
  const details=activityNode.children[0];
  assert.equal(details.tag,'details');
  assert.match(details.children[0].textContent,/worker-2.*8s.*正在收集证据/);
  assert.equal(conversation.pendingResult.provider,'codrax');
  assert(!JSON.stringify(conversation.history).includes('正在收集证据'));
});
