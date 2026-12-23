// Exercise the actual shared statistics renderer with a small DOM double.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
class Element {
  constructor(tag='div',text=''){this.tag=tag;this.textContent=text;this.children=[];this.listeners={};this.attrs={};this.value='';}
  append(...items){this.children.push(...items);}
  replaceChildren(...items){this.children=items;}
  addEventListener(type,fn){this.listeners[type]=fn;}
  setAttribute(name,value){this.attrs[name]=value;}
}
const node=(tag,text)=>new Element(tag,text);
const button=(text,fn)=>{const element=node('button',text);element.addEventListener('click',fn);return element;};
const text=element=>String(element.textContent||'')+element.children.map(text).join(' ');
const source=fs.readFileSync(process.argv[2] || 'src/perfsage/workbench/web/app.js','utf8');
const start=source.indexOf('function statisticsColumns('),end=source.indexOf('\nasync function copyChatMessage(',start);
assert(start>=0 && end>start);
const context=vm.createContext({node,button,document:{createElementNS:(_,tag)=>node(tag)},
  Blob,URL,URLSearchParams,console,API:'/api',openAssistantJob(){},setTimeout(){}});
vm.runInContext(source.slice(start,end),context);
context.data={job_id:'job-test',query:{group:'startup_cohort',metric:'first_frame_ms',side:'all',chart:'auto'},
  group_label:'启动分组（完整业务身份）',metrics:{count:'启动次数',first_frame_ms:'首帧中位数',complete_ms:'完成中位数'},
  chart:'bar',scope:'完整业务分组',accounting:'中位数不跨组求和或平均',rows:[
    {name:'same-app / case A',side:'target',count:3,first_frame_ms:120.5,complete_ms:null},
    {name:'same-app / case A',side:'baseline',count:2,first_frame_ms:100.25,complete_ms:200},
    {name:'same-app / case B',side:'target',count:1,first_frame_ms:null,complete_ms:null}]};
context.answer=node('div');vm.runInContext('renderStatistics(answer,data)',context);
const cards=[];
context.assistantMessage=label=>{const card=node('div',label);cards.push(card);return card;};
context.data.metric_label='首帧中位数';
vm.runInContext('renderAgentStatistics({statistics:[data,{...data,job_id:"job-next"}]})',context);
assert.equal(cards.length,2);
assert.match(cards[0].textContent,/job-test.*首帧中位数/);
assert.equal(cards[1].statisticsRef.job_id,'job-next');
assert.equal(cards[1].statisticsRef.side,'all');
const box=context.answer.children[0],controls=box.children[0],caption=box.children[1],plot=box.children[2],table=box.children[3].children[0];
assert.match(text(caption),/中位数不跨组求和或平均/);
assert(!text(caption).includes('合计'));
assert.match(text(table),/未观测/);
assert.equal(table.children[1].children.length,3);
assert.equal(plot.children[0].children.filter(element=>element.tag==='rect').length,2);
assert.match(text(plot),/未观测项仅在表格显示/);
controls.children[0].value='count';controls.children[0].listeners.change();
assert.match(text(caption),/合计 6 次/);
controls.children[0].value='complete_ms';controls.children[0].listeners.change();
assert(!text(caption).includes('合计'));
assert.equal(plot.hidden,true); // A single observed median remains a table.
assert.equal(context.answer.statisticsRef.metric,'complete_ms');
const csv=vm.runInContext('statisticsCsv(data.rows,data.group_label,statisticsColumns(data))',context);
assert.match(csv,/首帧中位数\(ms\)/);assert.match(csv,/未观测/);
assert(!csv.includes('impact_ms'));
controls.children[1].value='case B';controls.children[1].listeners.input();
assert.equal(table.children[1].children.length,1);
assert.match(text(table.children[1]),/未观测/);
console.log('startup statistics UI behavior passed');
