const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const source=fs.readFileSync(process.argv[2] || path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
class Element {constructor(tag,text=''){this.tag=tag;this.textContent=text;this.children=[];this.dataset={};this.hidden=false;this.scrollTop=0;this.scrollHeight=0;this.clientHeight=0;}append(...items){this.children.push(...items);}setAttribute(){}removeAttribute(key){delete this[key];}}
let now=0,serial=0;const timers=new Map(),log=new Element('log'),answers=[],seen=[];
const state={user:{id:'u'},generation:1,assistantConversation:'one',selectedJob:null};
const conversation={id:'one',title:'existing',attachments:[],history:[]};
function advance(ms){const until=now+ms;while(true){const task=[...timers].sort((a,b)=>a[1].due-b[1].due)[0];if(!task || task[1].due>until)break;now=task[1].due;timers.delete(task[0]);task[1].fn();}now=until;}
const context={state,assistantConversations:[conversation],Date:{now:()=>now},Number,Math,console,AbortController,TextEncoder,ReadableStream:function(){},TextDecoder,
 setTimeout:(fn,delay)=>{const id=++serial;timers.set(id,{fn,due:now+delay});return id;},clearTimeout:id=>timers.delete(id),
 requestAnimationFrame:fn=>context.setTimeout(fn,0),cancelAnimationFrame:id=>context.clearTimeout(id),
 $:id=>id==='assistant-messages'?log:{dataset:{},value:'profile'},
 node:(tag,text)=>new Element(tag,text),button:(text,fn)=>{const x=new Element('button',text);x.click=fn;return x;},
 assistantMessage:text=>{const answer=new Element('answer',text);answers.push(answer);return answer;},
 conversationMessage:()=>{const x=new Element('message');x.append(new Element('body'));return x;},
 renderChatText:(body,text)=>{body.textContent=text;seen.push(text);},
 openAssistant:()=>{},saveAssistantConversation:()=>{},updateAssistantComposer:()=>{},uploadAssistantAttachments:async()=>{},
 appendInquirySources:()=>{},appendInquiryToolCalls:()=>{},
 applyAssistantPlan:async()=>{},guarded:fn=>fn(),persistConversation:async()=>{},
 request:async(url,options)=>{
   assert.equal(options.timeout_ms,null); // The actual chat caller opts out of a wall deadline.
   options.onEvent({type:'status',phase:'waiting_model',message:'正在等待模型响应…'});advance(16000);
   assert.match(answers.at(-1).children.find(item=>item.tag==='small').textContent,/响应较慢/);
   advance(40*60*1000);assert.equal(options.signal.aborted,false);
   options.onEvent({type:'text',text:'RV CreateView',provisional:true});advance(0);
   const preview=log.children.at(-1);assert.equal(preview.children[0].textContent,'RV CreateView');
   options.onEvent({type:'heartbeat'});advance(2000);assert.equal(preview.children[0].textContent,'RV CreateView');
   options.onEvent({type:'status',phase:'processing',message:'正在校验回答…'});advance(0);assert.equal(preview.children[0].textContent,'RV CreateView');
   options.onEvent({type:'text',text:'RV CreateView高负载',provisional:true});advance(0);assert.equal(preview.children[0].textContent,'RV CreateView高负载');
   assert.equal(state.assistantExecuting,undefined); // Provisional text did not apply a plan.
   return {plan:{action:'chat',reply:'RV CreateView高负载'}};
 }};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('async function sendInquiry('),source.indexOf("$('assistant-close').addEventListener",source.indexOf('async function sendInquiry('))),context);
vm.runInContext(source.slice(source.indexOf('function assistantActivity(conversation) {'),source.indexOf('function assistantJobProgress(job)')),context);
vm.runInContext(source.slice(source.indexOf('async function sendAssistant(message, shortcut) {'),source.indexOf("$('assistant-toggle').addEventListener")),context);
context.sendAssistant('这个报告的原因是什么').then(async()=>{
 assert.deepEqual(seen,['RV CreateView','RV CreateView高负载']);assert.equal(timers.size,0);assert.equal(conversation.busy,false);
 assert.equal(log.children.at(-1).hidden,true);
 const jobId='job-'+'a'.repeat(32);
 conversation.pendingInvestigation={job_id:jobId,question:'继续核实卡顿原因'};
 context.uploadAssistantAttachments=()=>{throw Error('续查应复用已完成任务');};
 context.request=async (url,options)=>{
   assert.equal(url,'/chat');
   assert.equal(options.body.continue_preanalysis,true);
   assert.equal(options.body.selected_job_id,jobId);
   assert.equal(options.body.message,conversation.pendingInvestigation.question);
   return {provider:'codrax',reply:'已核实'};
 };
 await context.sendInquiry(conversation.pendingInvestigation.question,null,jobId);
 assert.equal(conversation.pendingInvestigation,undefined);
 assert.equal(answers.at(-1).textContent,'已核实');
 const before=answers.length;
 context.uploadAssistantAttachments=async()=>{};
 context.request=async()=>({plan:{action:'rerun',job_id:jobId},execution:'auto',message:'已识别明确操作，将按描述和控制台默认设置执行。'});
 context.applyAssistantPlan=async plan=>assert.equal(plan.action,'rerun');
 await context.sendInquiry('重新分析');
 assert.deepEqual(answers.slice(before).map(answer=>answer.textContent),['重新分析','']);
 const choices=new Element('div'),input=new Element('textarea');
 choices.replaceChildren=()=>{choices.children=[];};
 input.focus=()=>{input.focused=true;};
 const lookup=context.$;
 context.$=id=>id==='assistant-job-choices'?choices:id==='assistant-input'?input:lookup(id);
 context.jobStatus=job=>job.status==='failed'?'失败':'已完成';
 vm.runInContext(source.slice(source.indexOf('function renderAssistantJobChoices('),source.indexOf('function renderAssistantAttachments(')),context);
 conversation.jobChoices=[{id:jobId,status:'completed',selected:true},{id:'job-'+'b'.repeat(32),status:'failed'}];
 context.renderAssistantJobChoices(conversation);
 assert.match(choices.children[0].textContent,/当前选中/);
 choices.children[1].click();
 assert.equal(input.value,'重新分析 job-'+'b'.repeat(32));
 assert.equal(input.focused,true);
 assert.equal(choices.hidden,true);
 console.log('PASS: incremental preview, result cleanup and read-only investigation resume');
}).catch(error=>{console.error(error);process.exitCode=1;});
