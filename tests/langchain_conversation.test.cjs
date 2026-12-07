const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(process.argv[2] || path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
const start=source.indexOf('async function sendInquiry(');
const end=source.indexOf("$('assistant-close').addEventListener",start);
const conversation={id:'chat',provider:'langchain',title:'新对话',history:[],attachments:[{id:'dataset-private',name:'private.ftrace'}],selectedJob:'job-'+ 'a'.repeat(32)};
const calls=[],messages=[],errors=[];
const state={generation:1,assistantProvider:'langchain',assistantConversation:'chat'};
const context={state,assistantConversations:[conversation],AbortController,TextEncoder,ReadableStream:undefined,
  $:()=>({textContent:'',value:'profile'}),renderConversationList:()=>{},
  openAssistant:()=>{},
  node:()=>({dataset:{}}),assistantMessage:text=>{messages.push(text);return {append(){}};},assistantActivity:()=>({update:(text,loaded,total,phase)=>{if(!phase) errors.push(text);},finish:()=>{}}),
  updateAssistantComposer:()=>{},saveAssistantConversation:()=>{},persistConversation:()=>{},guarded:fn=>fn(),
  uploadAssistantAttachments:async()=>{},
  request:async(url,request)=>{calls.push({url,body:request.body});return {provider:'langchain',reply:'{"action":"submit_analysis"}'};},
  appendInquirySources:()=>{},appendInquiryToolCalls:()=>{},applyAssistantPlan:()=>{throw Error('must never execute an action');}};
vm.createContext(context);vm.runInContext(source.slice(start,end),context);
(async()=>{
 await context.sendInquiry('remember 42');await context.sendInquiry('what number?');
 assert.equal(calls[0].url,'/chat?stream=false');
 assert.deepEqual(Object.keys(calls[0].body).sort(),['attachment_ids','history','message','profile_id','selected_job_id']);
 assert.equal(calls[1].body.history[0].content,'remember 42');
 assert.deepEqual(Array.from(calls[0].body.attachment_ids),['dataset-private']);
 assert.equal(calls[0].body.mode,undefined);
 assert.equal(messages[1],'{"action":"submit_analysis"}');
 assert.equal(conversation.selectedJob,'job-'+ 'a'.repeat(32));
 assert.equal(conversation.busy,false);assert.deepEqual(errors,[]);
 conversation.provider='task';await context.sendInquiry('legacy conversation continues');assert.equal(calls.length,3);assert.equal(conversation.provider,'langchain');
 let applied=0;context.applyAssistantPlan=async plan=>{assert.equal(plan.action,'analysis');assert.equal(plan.execution,'confirm');applied++;};
 context.request=async()=>({plan:{action:'analysis'},execution:'confirm'});
 await context.sendInquiry('new analysis');assert.equal(applied,1);
 const newStart=source.indexOf('function newAssistantConversation(');
 const newEnd=source.indexOf('function saveAssistantConversation(',newStart);
 context.randomId=()=>'new-chat';context.selectAssistantConversation=()=>{};
 vm.runInContext(source.slice(newStart,newEnd),context);
 let newClick;context.$=()=>({addEventListener:(_type,handler)=>{newClick=handler;}});
 vm.runInContext(source.split('\n').find(line=>line.startsWith("$('assistant-new').addEventListener")),context);
 newClick({type:'click'});
 assert.equal(context.assistantConversations[0].provider,'langchain','click event must not replace provider');
 console.log('PASS: unified chat history, legacy sessions, text-only JSON and confirmed operation plans');
})().catch(error=>{console.error(error);process.exitCode=1;});
