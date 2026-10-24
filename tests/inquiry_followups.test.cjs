const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
const job='job-'+'a'.repeat(32),other='job-'+'b'.repeat(32),sha='c'.repeat(64);
const ref={reference:1,job_id:job,sha256:sha,excerpt_id:sha+':2',text:'RV OnLayout <script>bad()</script>',anchor:'layout'};
const focus={job_ids:[job],question:'RV OnLayout'};
const c1={id:'one',provider:'langchain',title:'已有对话',history:[],attachments:[],selectedJob:job};
const c2={id:'two',provider:'langchain',title:'另一对话',history:[],attachments:[],selectedJob:other};
const state={generation:1,assistantConversation:'one',selectedJob:other};
const calls=[],answers=[],rendered=[],opened=[];
function node(tag,text,className=''){return {tag,textContent:text||'',className,dataset:{},children:[],append(...items){this.children.push(...items);},setAttribute(){},replaceWith(next){this.replaced=next;}};}
const context={state,assistantConversations:[c1,c2],TextEncoder,AbortController,ReadableStream:undefined,
  $:()=>({}),node,button:(label,click)=>({label,click}),rows:(data)=>data.items,
  renderConversationList(){},updateAssistantComposer(){},saveAssistantConversation(){},persistConversation(){},guarded:fn=>fn(),
  assistantActivity:()=>({update(){},finish(){}}),
  uploadAssistantAttachments:async()=>{},
  assistantMessage:text=>{const answer=node('div',text);rendered.push(answer);return answer;},
  openReport:(...args)=>opened.push(args),
  request:async(path,options)=>{calls.push({path,body:options?.body,timeout_ms:options?.timeout_ms});return await answers.shift();}};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('async function sendInquiry('),source.indexOf("$('assistant-provider').addEventListener")),context);
vm.runInContext(source.slice(source.indexOf('function appendInquirySources('),source.indexOf('function scheduleConversationSave(')),context);
(async()=>{
  answers.push({provider:'langchain',reply:'布局[1]',report_job_id:job,sources:[ref],inquiry_context:focus});
  await context.sendInquiry('布局为什么慢');
  assert.ok(calls[0].timeout_ms>=605000,'browser must leave the server its full 600-second turn budget');
  assert.equal(calls[0].body.selected_job_id,job,'must use owning conversation rather than unrelated UI selection');
  assert.equal(c1.inquiryContext.question,'RV OnLayout');
  assert.equal(rendered.at(-1).inquirySources[0].sha256,sha);
  const detail=rendered.at(-1).children[0];
  assert.equal(detail.children[1].textContent,ref.text,'source text is passed as text, not HTML');
  answers.push({project_id:'p'},{items:[{id:'artifact',name:'codrax-report.html',sha256:sha,allowed_actions:['online']}]});
  await detail.children[2].click();assert.equal(opened[0][3],'layout');
  answers.push({project_id:'p'},{items:[{id:'artifact',name:'codrax-report.html',sha256:'changed',allowed_actions:['online']}]});
  await assert.rejects(detail.children[2].click(),/来源报告已变化/);
  let resolve;answers.push(new Promise(r=>resolve=r));
  const pending=context.sendInquiry('再解释它');await new Promise(setImmediate);
  assert.equal(calls.at(-1).body.inquiry_context.question,'RV OnLayout');
  state.assistantConversation='two';state.selectedJob=other;
  resolve({provider:'langchain',reply:'补充[1]',report_job_id:job,sources:[ref],inquiry_context:focus});
  await pending;assert.equal(state.selectedJob,other);assert.equal(c1.selectedJob,job);
  const snapshot=context.conversationSnapshot({...c1,transcript:[],input:''});
  assert.equal(snapshot.inquiry_context.question,'RV OnLayout');
  assert.equal(snapshot.messages[0].sources[0].excerpt_id,ref.excerpt_id);
  assert.equal(c2.inquiryContext,undefined);
  console.log('PASS: inquiry focus, owning conversation, delayed reply, source text, hash-checked navigation and saved provenance');
})().catch(error=>{console.error(error);process.exitCode=1;});
