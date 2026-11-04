const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(process.argv[2] || path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
const start=source.indexOf('async function sendAssistant(message, shortcut) {');
const finish=source.indexOf("$('assistant-toggle').addEventListener",start);
const c1={id:'one',title:'existing',attachments:[],history:[],selectedJob:null};
const c2={id:'two',title:'existing',attachments:[],history:[],selectedJob:null};
const state={user:{id:'u'},generation:1,assistantConversation:'one',selectedJob:null};
const calls=[],answers=[],errors=[];
const context={state,assistantConversations:[c1,c2],console,
  $:id=>({dataset:{},value:'profile'}),openAssistant:()=>{},assistantMessage:()=>{},
  saveAssistantConversation:()=>{},updateAssistantComposer:()=>{},uploadAssistantAttachments:async()=>{},
  assistantActivity:()=>({update:x=>errors.push(x),finish:()=>{}}),
  request:async(url,request)=>{calls.push(request.body);return await answers.shift();},
  appendInquirySources:()=>{},appendInquiryToolCalls:()=>{},
  appendInquirySources:()=>{},appendInquiryToolCalls:()=>{},
 applyAssistantPlan:async()=>{},guarded:fn=>fn(),persistConversation:async()=>{},
  cancelAnimationFrame:()=>{},AbortController,TextEncoder,ReadableStream:undefined};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('async function sendInquiry('),source.indexOf("$('assistant-close').addEventListener",source.indexOf('async function sendInquiry('))),context);vm.runInContext(source.slice(start,finish),context);
const job='job-'+'a'.repeat(32),other='job-'+'b'.repeat(32);
const answer=(id)=>({plan:{action:'chat',reply:'RV CreateView高负载23.34ms',report_job_id:id}});
(async()=>{
 for(const message of ['ef81633e的丢帧原因是什么','RV CreateView是什么意思','如何解决这个高负载的问题']) {
   answers.push(answer(job));await context.sendAssistant(message);
 }
 assert.equal(calls[0].selected_job_id,undefined);
 assert.equal(calls[1].selected_job_id,job);assert.equal(calls[2].selected_job_id,job);
 assert.equal(calls[2].history[2].content,'RV CreateView是什么意思');
 assert.equal(c1.selectedJob,job);assert.equal(c1.history.length,6);
 // Independent conversation does not inherit c1's verified report.
 state.assistantConversation='two';state.selectedJob=null;answers.push(answer(other));
 await context.sendAssistant('其他报告的原因');
 assert.equal(calls[3].selected_job_id,undefined);assert.equal(c2.selectedJob,other);
 // A delayed response updates its originating conversation, not the visible one.
 state.assistantConversation='one';state.selectedJob=job;
 let resolve;answers.push(new Promise(r=>resolve=r));
 const pending=context.sendAssistant('再解释');await new Promise(setImmediate);
 state.assistantConversation='two';state.selectedJob=other;resolve(answer(job));await pending;
 assert.equal(state.selectedJob,other);assert.equal(c1.selectedJob,job);assert.equal(c2.selectedJob,other);
 assert.equal(c1.pendingResult.plan.report_job_id,job);
 // Restoring an older snapshot recovers its last verified report reference.
 const assign=source.split('\n').find(line=>line.includes('Object.assign(item,{...data,title:value.title,transcript'));
 const restored={};context.item=restored;context.data={};context.transcript=[];
 context.value={title:'old',history:[],attachments:[],draft:'',selected_job_id:null,messages:[{report_job_id:other},{report_job_id:job}]};
 vm.runInContext(assign,context);assert.equal(restored.selectedJob,job);
 // codrax follows the same history and late-response isolation contract.
 const traceReply='Trace 补充调查：worker-123 [000]，Running 7ms。';
 const direct={provider:'codrax',reply:traceReply,report_job_id:other,
   inquiry_context:{job_ids:[other],question:'已核验的帧范围',references:[]}};
 state.assistantConversation='two';state.selectedJob=other;
 answers.push(direct);await context.sendAssistant('为什么供给不足');
 assert.equal(c2.history.at(-1).content,traceReply);
 assert.equal(c2.inquiryContext.question,'已核验的帧范围');
 let finishTrace;answers.push(new Promise(r=>finishTrace=r));
 const lateTrace=context.sendAssistant('继续解释');await new Promise(setImmediate);
 state.assistantConversation='one';state.selectedJob=job;finishTrace(direct);await lateTrace;
 assert.equal(state.selectedJob,job);assert.equal(c2.pendingResult.reply,traceReply);
 const snapshotStart=source.indexOf('function conversationSnapshot(');
 vm.runInContext(source.slice(snapshotStart,source.indexOf('function scheduleConversationSave(',snapshotStart)),context);
 const snapshot=context.conversationSnapshot(c2);
 assert.equal(snapshot.messages.at(-1).content,traceReply);
 assert.equal(snapshot.inquiry_context.question,'已核验的帧范围');
 assert(!errors.some(text=>/TypeError|Error|没有/.test(text)),errors.join('\n'));
 console.log('PASS: report anchors, isolated conversations, delayed codrax reply and saved scope, legacy snapshot restore');
})().catch(error=>{console.error(error);process.exitCode=1;});
