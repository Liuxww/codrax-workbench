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
  openAssistant(){},renderConversationList(){},updateAssistantComposer(){},saveAssistantConversation(){},persistConversation(){},guarded:fn=>fn(),
  assistantActivity:()=>({update(){},finish(){}}),
  uploadAssistantAttachments:async()=>{},
  assistantMessage:text=>{const answer=node('div');answer.append(node('div',text));rendered.push(answer);return answer;},
  renderChatText(content,text,user,sources){content.textContent=text;content.sources=sources;},
  openReport:(...args)=>opened.push(args),
  request:async(path,options)=>{calls.push({path,body:options?.body,timeout_ms:options?.timeout_ms});return await answers.shift();}};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('async function sendInquiry('),source.indexOf("$('assistant-close').addEventListener")),context);
vm.runInContext(source.slice(source.indexOf('function appendInquirySources('),source.indexOf('function scheduleConversationSave(')),context);
(async()=>{
  answers.push({provider:'langchain',reply:'布局[1]',report_job_id:job,sources:[ref],inquiry_context:focus});
  await context.sendInquiry('布局为什么慢');
  assert.equal(calls[0].timeout_ms,null,'browser must not shorten the server investigation deadline');
  assert.equal(calls[0].body.selected_job_id,job,'must use owning conversation rather than unrelated UI selection');
  assert.equal(c1.inquiryContext.question,'RV OnLayout');
  assert.equal(rendered.at(-1).inquirySources[0].sha256,sha);
  const content=rendered.at(-1).children[0];
  assert.equal(content.textContent,'布局[1]');
  assert.equal(content.sources[0],ref);
  assert.deepEqual(rendered.at(-1).children.filter(child=>child.className!=='chat-tool-calls'),[content],'report excerpt blocks must not be appended to inquiry replies');
  assert.equal(calls.length,1,'hidden sources must not trigger report navigation requests');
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
  console.log('PASS: inquiry focus, owning conversation, delayed reply, no appended report excerpts and saved provenance');
})().catch(error=>{console.error(error);process.exitCode=1;});
