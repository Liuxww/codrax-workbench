const assert=require('node:assert/strict');
const fs=require('node:fs');const vm=require('node:vm');const path=require('node:path');
const source=fs.readFileSync(process.argv[2] || path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
class Element {
 constructor(tag,text='') {this.tag=tag;this.textContent=text;this.children=[];this.hidden=false;this.disabled=false;this.dataset={};}
 append(...nodes){this.children.push(...nodes);}
 removeAttribute(name){delete this[name];}
}
let now=0,serial=0;const timers=new Map(),messages=[];
const context={Date:{now:()=>now},Number,Math,
 setTimeout:(fn,delay)=>{const id=++serial;timers.set(id,{fn,due:now+delay});return id;},
 clearTimeout:id=>timers.delete(id),
 node:(tag,text)=>new Element(tag,text),
 button:(label,action)=>{const item=new Element('button',label);item.click=action;return item;},
 assistantMessage:()=>{const item=new Element('answer');messages.push(item);return item;}};
vm.createContext(context);vm.runInContext(source.slice(source.indexOf('function assistantActivity(conversation) {'),source.indexOf('function assistantJobProgress(job)')),context);
function advance(ms) {const until=now+ms;while(true){const next=[...timers].sort((a,b)=>a[1].due-b[1].due)[0];if(!next || next[1].due>until)break;now=next[1].due;timers.delete(next[0]);next[1].fn();}now=until;}
const conversation={busy:true,controller:{abort:()=>{conversation.aborted=true;}}};
const activity=context.assistantActivity(conversation);const answer=messages.at(-1),[label,bar,elapsed,cancel]=answer.children;
assert.equal(label.textContent,'已收到请求');assert.equal(elapsed.textContent,'已等待 0 秒');
activity.update('正在定位数据…',undefined,undefined,'locating_data');advance(5000);
activity.update('正在等待模型响应…',undefined,undefined,'waiting_model');advance(14000);
assert.equal(label.textContent,'正在等待模型响应…');advance(1000);
assert.match(label.textContent,/响应较慢/);assert.equal(elapsed.textContent,'已等待 20 秒');
// A heartbeat never becomes body text or a new phase; timer preserves total time.
advance(2000);assert.equal(elapsed.textContent,'已等待 22 秒');
activity.update('正在生成回答（待校验）…',undefined,undefined,'generating_answer');advance(16000);
assert.equal(label.textContent,'正在生成回答（待校验）…');
activity.finish();assert.equal(timers.size,0);assert.equal(answer.hidden,true);assert.equal(bar.hidden,true);assert.equal(cancel.hidden,true);
activity.update('late response');assert.equal(label.textContent,'请求已处理。');
activity.finish();assert.equal(timers.size,0);
const failed=context.assistantActivity({busy:true});failed.update('模型超时，请重试。');failed.finish();
assert.equal(messages.at(-1).hidden,false);assert.equal(messages.at(-1).children[0].textContent,'模型超时，请重试。');assert.equal(timers.size,0);
const cancelled=context.assistantActivity(conversation);const cancelAnswer=messages.at(-1);
cancelAnswer.children[3].click();assert.equal(conversation.aborted,true);assert.equal(conversation.cancelled,true);assert.equal(timers.size,0);
cancelled.update('late status');advance(30000);assert.match(cancelAnswer.children[0].textContent,/已停止等待/);cancelled.finish();assert.equal(cancelAnswer.hidden,false);assert.equal(timers.size,0);
// Independent conversations retain their own label and cleanup timer.
const first=context.assistantActivity({busy:true}),one=messages.at(-1);const second=context.assistantActivity({busy:true}),two=messages.at(-1);
first.update('正在等待模型响应…',undefined,undefined,'waiting_model');second.update('正在定位数据…',undefined,undefined,'locating_data');advance(15000);
assert.match(one.children[0].textContent,/响应较慢/);assert.equal(two.children[0].textContent,'正在定位数据…');first.finish();second.finish();assert.equal(timers.size,0);
console.log('PASS: actual assistantActivity fake clock stages, elapsed, slow notice, finish/error/abort cleanup, isolated conversations');
