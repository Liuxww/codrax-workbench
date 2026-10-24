const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
const start=source.indexOf('async function sendInquiry(');
const end=source.indexOf("$('assistant-provider').addEventListener",start);
const conversation={id:'chat',provider:'langchain',title:'新对话',history:[],attachments:[{dataset_id:'private'}],selectedJob:'job-'+ 'a'.repeat(32)};
const calls=[],messages=[],errors=[];
const state={generation:1,assistantProvider:'langchain',assistantConversation:'chat'};
const context={state,assistantConversations:[conversation],AbortController,TextEncoder,ReadableStream:undefined,
  $:()=>({textContent:''}),renderConversationList:()=>{},
  assistantMessage:text=>messages.push(text),assistantActivity:()=>({update:text=>errors.push(text),finish:()=>{}}),
  updateAssistantComposer:()=>{},saveAssistantConversation:()=>{},persistConversation:()=>{},guarded:fn=>fn(),
  uploadAssistantAttachments:async()=>{},
  request:async(url,request)=>{calls.push({url,body:request.body});return {provider:'langchain',reply:'{"action":"submit_analysis"}'};},
  appendInquirySources:()=>{},appendInquiryToolCalls:()=>{},applyAssistantPlan:()=>{throw Error('must never execute an action');}};
vm.createContext(context);vm.runInContext(source.slice(start,end),context);
(async()=>{
 await context.sendInquiry('remember 42','langchain');await context.sendInquiry('what number?','langchain');
 assert.equal(calls[0].url,'/agent/chat?stream=false');
 assert.deepEqual(Object.keys(calls[0].body).sort(),['attachment_ids','history','message','mode','selected_job_id']);
 assert.equal(calls[1].body.history[0].content,'remember 42');
 assert.equal(calls[0].body.mode,'inquiry');
 assert.equal(messages[1],'{"action":"submit_analysis"}');
 assert.equal(conversation.selectedJob,'job-'+ 'a'.repeat(32));
 assert.equal(conversation.busy,false);assert.deepEqual(errors,[]);
 conversation.provider='task';await context.sendInquiry('do not send','langchain');assert.equal(calls.length,2);
 const newStart=source.indexOf('function newAssistantConversation(');
 const newEnd=source.indexOf('function saveAssistantConversation(',newStart);
 context.randomId=()=>'new-chat';context.selectAssistantConversation=()=>{};
 vm.runInContext(source.slice(newStart,newEnd),context);
 let newClick;context.$=()=>({addEventListener:(_type,handler)=>{newClick=handler;}});
 vm.runInContext(source.split('\n').find(line=>line.startsWith("$('assistant-new').addEventListener")),context);
 newClick({type:'click'});
 assert.equal(context.assistantConversations[0].provider,'langchain','click event must not replace provider');
 console.log('PASS: LangChain inquiry two-turn history, text-only replies, no task/data dispatch, provider isolation');
})().catch(error=>{console.error(error);process.exitCode=1;});
