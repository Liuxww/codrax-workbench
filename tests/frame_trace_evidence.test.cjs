const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const fullCause='binder transaction被foundation阻塞，H:OHOS::ErrCode OHOS::AppExecFwk::OverlayManagerHost::HandleGetTargetOverlayModuleInfo(OHOS::MessageParcel &, OHOS::MessageParcel &)高负载';
const shortCause=globalThis.PerfSageFrameTraceEvidence.causeTitle(fullCause);
assert.equal(shortCause,'binder transaction被foundation阻塞，HandleGetTarge…高负载');
assert.equal(Array.from(shortCause.split('，')[1].replace('高负载','')).length,15);
assert.equal(globalThis.PerfSageFrameTraceEvidence.causeTitle('measure高负载'),'measure高负载');
const buildTitle='构建 ToolBoxPanelViewV3 组件高负载';
assert.equal(globalThis.PerfSageFrameTraceEvidence.causeTitle(buildTitle),buildTitle);
for (const title of ['ToolBoxPanelViewV3组件状态更新高负载','组件出现回调（部分关联 ToolBoxPanelViewV3）高负载',
  '组件重新渲染（关联 ToolBoxPanelViewV3、MapHomePageView 等）高负载','UI布局任务（Stack、SymbolGlyph 等）高负载',
  '创建 ToolBoxPanelViewV3 节点测量任务高负载','复用构建 ToolBoxPanelViewV3、SearchBar 组件高负载']) {
  assert.equal(globalThis.PerfSageFrameTraceEvidence.causeTitle(title),title);
}
assert(fullCause.includes('OHOS::MessageParcel')); // source evidence stays intact
const tracks=['main','worker'].map((name,i)=>({thread_key:String(i),thread_name:name,kind:'state',events:[{name:'S',start_ms:0,end_ms:8,duration_ms:8,depth:0}]}));
const orderedWakeWindow={duration_ms:12,main_thread_key:'0',thread_order:['0','1','4','3','2'],
  tracks:['main','early','latest','upstream','future'].map((name,index)=>({thread_key:String(index),thread_name:name,
    kind:'state',events:[{name:'Sleep',start_ms:0,end_ms:10,depth:0}]})),
  relations:[
    {id:'early',kind:'wakeup',source_thread:'1',target_thread:'0',source_ms:3,target_ms:3},
    {id:'late',kind:'wakeup',source_thread:'2',target_thread:'0',source_ms:9,target_ms:9},
    {id:'upstream',kind:'wakeup',source_thread:'3',target_thread:'2',source_ms:8,target_ms:8},
    {id:'future',kind:'wakeup',source_thread:'4',target_thread:'2',source_ms:9.5,target_ms:9.5},
    {id:'cycle',kind:'wakeup',source_thread:'0',target_thread:'3',source_ms:7,target_ms:7}]};
const wakeBefore=JSON.stringify(orderedWakeWindow);
const wakeHtml=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:orderedWakeWindow}});
const wakeLabels=['main(tid:0)','latest(tid:2)','upstream(tid:3)','early(tid:1)','future(tid:4)'];
for(let index=1;index<wakeLabels.length;index++){
  assert(wakeHtml.indexOf('>'+wakeLabels[index-1]+'</tspan>')<wakeHtml.indexOf('>'+wakeLabels[index]+'</tspan>'));
}
assert.equal(JSON.stringify(orderedWakeWindow),wakeBefore);

const fenceWindow={...orderedWakeWindow,source_kind:'fence_chain_facts'};
const fenceHtml=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:fenceWindow}});
const fenceLabels=['main(tid:0)','early(tid:1)','future(tid:4)','upstream(tid:3)','latest(tid:2)'];
for(let index=1;index<fenceLabels.length;index++){
  assert(fenceHtml.indexOf('>'+fenceLabels[index-1]+'</tspan>')<fenceHtml.indexOf('>'+fenceLabels[index]+'</tspan>'));
}
const w={duration_ms:10,tracks,relations:[{kind:'wakeup',label:'唤醒',source_thread:'1',target_thread:'0',source_ms:8,target_ms:8,evidence_id:'event:1'}]};
let html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:w,description:'合成Trace'}});
assert(html.includes('marker-end='));assert(html.includes('调度唤醒'));assert(html.includes('event:1'));
assert(html.includes('main'));assert(html.includes('worker'));
const reversed={...w,main_thread_key:'0',tracks:[tracks[1],tracks[0]]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:reversed}});
assert(html.indexOf('>main(tid:0)</tspan>')<html.indexOf('>worker(tid:1)</tspan>'));
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:{...reversed,thread_order:['0']}}});
assert(html.indexOf('>main(tid:0)</tspan>')<html.indexOf('>worker(tid:1)</tspan>'));
const wakeup={...reversed,evidence_kind:'wakeup_chain',
  evidence_events:[{id:'wait',label:'等待'}],
  evidence_relations:['wake'],
  tracks:[...reversed.tracks,{thread_key:'1',thread_name:'worker',kind:'wakeup',events:[
    {id:'wake-point',name:'发出唤醒',start_ms:8,end_ms:8,depth:0}]}],
  relations:[{...w.relations[0],id:'wake'}]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:wakeup}});
assert(!html.includes('<circle'));
assert(!html.includes('stroke-width="3"'));
assert(!html.includes(' · 唤醒链'));
assert(html.includes('stroke="#c92539"'));
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:{...w,relations:[]}}});
assert(!html.includes('marker-end='));assert(!html.includes('不绘制阻塞箭头'));
assert.equal(globalThis.PerfSageFrameTraceEvidence.render({}), '');
const pairedHtml=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:w,baseline:w}});
assert(pairedHtml.includes('基线版本 · 对应帧'));
assert.equal((pairedHtml.match(/<details[^>]* open/g)||[]).length,2);
const rawNames=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:{duration_ms:10,tracks:[
  {thread_key:'4948',thread_name:'RenderThread · TID 4948',kind:'state',events:[{name:'Running',start_ms:0,end_ms:8}]},
  {thread_key:'99',thread_name:'线程 99',kind:'state',events:[{name:'Sleep',start_ms:0,end_ms:8}]}]}}});
assert(rawNames.includes('RenderThread(tid:4948)'));
assert(!rawNames.includes('线程 4948')&&!rawNames.includes('线程 99')&&!rawNames.includes(' · TID '));
assert(rawNames.includes('&lt;...&gt;(tid:99)'));
const ownerChart={duration_ms:10,main_thread_key:'0',evidence_relations:['owner'],tracks:[
  {thread_key:'0',thread_name:'main',kind:'slice',events:[{id:'lock-wait',name:'Lock wait',start_ms:0,end_ms:8,depth:0}]},
  {thread_key:'1',thread_name:'owner',kind:'state',events:[{id:'owner-state',name:'Runnable',start_ms:0,end_ms:8}]}],
  relations:[{id:'owner',kind:'lock_owner',label:'owner tid: 42',source_thread:'0',target_thread:'1',
    source_event_id:'lock-wait',target_event_id:'owner-state',source_ms:4,target_ms:4,evidence_id:'owner tid: 42'}]};
const ownerHtml=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:ownerChart}});
assert(ownerHtml.includes('锁持有关系'));
const waitY=Number(ownerHtml.match(/data-frame-trace-detail="[^"]*Lock wait[^"]*"[^>]*><rect[^>]* y="([\d.]+)"/)[1]);
const ownerPath=ownerHtml.match(/<path d="M ([\d.]+) ([\d.]+) C/);
assert.equal(Number(ownerPath[2]),waitY+9);
const overlapping={duration_ms:12,main_thread_key:'1',tracks:[{thread_key:'1',thread_name:'main',kind:'slice',events:[
  {id:'parent',name:'parent',start_ms:0,end_ms:10,depth:0},
  {id:'child',name:'child',start_ms:2,end_ms:8,depth:0},
  {id:'next',name:'next',start_ms:10,end_ms:12,depth:0}]}]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:overlapping}});
const barY=name=>Number(html.match(new RegExp('data-frame-trace-detail="[^"]*'+name+'[^"]*"[^>]*><rect[^>]* y="(\\d+)"'))?.[1]);
assert.notEqual(barY('parent'),barY('child'));
assert.equal(barY('parent'),barY('next'));
const twoParents={duration_ms:12,main_thread_key:'1',tracks:[{thread_key:'1',thread_name:'main',kind:'slice',events:[
  {id:'first',name:'first root',start_ms:0,end_ms:8,depth:0,parent_event_id:null},
  {id:'first-child',name:'first child',start_ms:2,end_ms:7,depth:1,parent_event_id:'first'},
  {id:'second',name:'second root',start_ms:4,end_ms:12,depth:0,parent_event_id:null},
  {id:'second-child',name:'second child',start_ms:5,end_ms:10,depth:1,parent_event_id:'second'}]}]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:twoParents}});
assert.notEqual(barY('first child'),barY('second root'));
assert.notEqual(barY('second child'),barY('first root'));
assert.equal(barY('first child')-barY('first root'),22);
assert.equal(barY('second child')-barY('second root'),22);
const counterWindow={duration_ms:12,main_thread_key:'1',thread_order:['1'],tracks:[{
  thread_key:'1',thread_name:'app main',kind:'slice',events:[
    {id:'frame',name:'doFrame',start_ms:0,end_ms:12,depth:0},
    {id:'work',name:'drawWork',start_ms:2,end_ms:10,depth:1,parent_event_id:'frame'},
    {id:'counter',name:'print: C|123|bufferCount|2',start_ms:3,end_ms:9,depth:2,parent_event_id:'work'},
    {id:'raw-counter',name:'C|123|frameCount|5',start_ms:4,end_ms:8,depth:3,parent_event_id:'work'},
    {id:'typed-counter',name:'typedCounter',marker_type:'C',start_ms:4,end_ms:5,depth:2,parent_event_id:'work'}]},
    {thread_key:'2',thread_name:'counter-only-thread',kind:'counter',events:[
      {id:'counter-track',name:'separateCounter',start_ms:0,end_ms:12}]}]};
const originalCounterWindow=JSON.stringify(counterWindow);
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:counterWindow}});
assert(!html.includes('print: C'));
assert.equal(barY('drawWork')-barY('doFrame'),22);
for(const name of ['bufferCount','frameCount','typedCounter','separateCounter','counter-only-thread']){
  assert(!html.includes(name));
}
for(const evidence of [{baseline:counterWindow},{startup:true,target:counterWindow}]){
  const counterHtml=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:evidence});
  assert(counterHtml.includes('drawWork'));
  assert(!counterHtml.includes('bufferCount'));
  assert(!counterHtml.includes('separateCounter'));
}
assert.equal(JSON.stringify(counterWindow),originalCounterWindow);
const markedWindow={duration_ms:10,main_thread_key:'main',evidence_events:[{id:'work',rank:1,label:'work高负载'}],
  evidence_relations:['wake'],tracks:[
    {thread_key:'main',thread_name:'application',kind:'slice',events:[{id:'work',name:'work',start_ms:0,end_ms:8,depth:0}]},
    {thread_key:'worker',thread_name:'blocking worker',kind:'state',events:[{id:'running',name:'Running',start_ms:0,end_ms:8}]},
    {thread_key:'unused',thread_name:'unrelated service',kind:'state',events:[{id:'sleep',name:'Sleep',start_ms:0,end_ms:8}]}],
  relations:[{id:'wake',kind:'wakeup',source_thread:'worker',target_thread:'main',source_ms:8,target_ms:8,evidence_id:'wake'}]};
const beforeMarked=JSON.stringify(markedWindow);
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:markedWindow}});
assert(html.includes('application')&&html.includes('blocking worker'));
assert(html.includes('应用主线程')&&html.includes('blocking worker → application：唤醒'));
assert(html.includes('unrelated service')); // already bounded native context remains visible
assert(!html.includes('省略 1 条上下文轨道'));
assert.equal(JSON.stringify(markedWindow),beforeMarked);
const crowded={...markedWindow,evidence_relations:['crowd0','crowd1','crowd2'],tracks:markedWindow.tracks.map(t=>t.thread_key==='main'?{...t,kind:'state',events:[
  {name:'Sleep',start_ms:0,end_ms:8},{name:'Sleep',start_ms:8.2,end_ms:8.3},{name:'Sleep',start_ms:8.5,end_ms:8.6}]}:t),relations:[8,8.3,8.6].map((time,i)=>({id:'crowd'+i,kind:'wakeup',source_thread:'worker',target_thread:'main',source_ms:time,target_ms:time,evidence_id:'wake'+i}))};
const crowdedBefore=JSON.stringify(crowded);
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:crowded}});
assert.equal((html.match(/marker-end=/g)||[]).length,1);
assert(html.includes('展示 1 条主要关联（已提取 3 条）'));
assert(html.includes('合并 3 条相邻关联'));
assert.equal(JSON.stringify(crowded),crowdedBefore);
const severalWorkers={duration_ms:20,main_thread_key:'0',tracks:['0','1','2','3'].map(key=>({
  thread_key:key,thread_name:'raw'+key,kind:'state',events:key==='0'?
    [{name:'Sleep',start_ms:0,end_ms:3},{name:'Sleep',start_ms:3.1,end_ms:8},
     {name:'Sleep',start_ms:8.1,end_ms:13}]:[{name:'Running',start_ms:0,end_ms:20}]})),
  relations:['1','2','3'].map((key,i)=>({id:'worker'+key,kind:'wakeup',source_thread:key,target_thread:'0',
    source_ms:3+i*5,target_ms:3+i*5,evidence_id:'sched'+key}))};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:severalWorkers}});
assert.equal((html.match(/marker-end=/g)||[]).length,3); // all evidenced worker pairs, not only two roots
const mixedDirections={...crowded,evidence_relations:[...crowded.evidence_relations,'reverse','flow'],relations:[...crowded.relations,
  {id:'reverse',kind:'wakeup',source_thread:'main',target_thread:'worker',source_ms:8.4,target_ms:8.4,evidence_id:'reverse'},
  {id:'flow',kind:'flow',source_thread:'worker',target_thread:'main',source_ms:8.4,target_ms:8.4,evidence_id:'flow'}]};
mixedDirections.tracks=crowded.tracks.map(track=>track.thread_key==='main'?{...track,events:[
  ...track.events,{name:'Running',start_ms:8.3,end_ms:8.5}]}:track.thread_key==='worker'?{...track,events:[
  {name:'Running',start_ms:0,end_ms:8.3},{name:'Sleep',start_ms:8.3,end_ms:8.4},
  {name:'Running',start_ms:8.4,end_ms:10}]}:track);
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:mixedDirections}});
assert.equal((html.match(/marker-end=/g)||[]).length,3); // two observed wakes and a distinct recorded flow
assert(!html.includes('data-frame-trace-relation="flow"'));
const bareCounterWindow={duration_ms:10,tracks:[{thread_key:'1',thread_name:'main',kind:'slice',events:[
  {id:'bare-name',name:'inputconsumer',marker_type:'C',start_ms:0,end_ms:10},
  {id:'phase-name',name:'phaseCounter',ph:'C',start_ms:0,end_ms:10},
  {id:'hm-name',name:'H:print: C|1|hmCounter|2',start_ms:0,end_ms:10},
  {id:'space-name',name:'print C 1 spaceCounter 2',start_ms:0,end_ms:10},
  {id:'async-name',name:'asyncWork',async_marker:true,start_ms:0,end_ms:10},
  {id:'start-name',name:'startWork',marker_type:'S',start_ms:0,end_ms:10},
  {id:'finish-name',name:'finishWork',ph:'F',start_ms:0,end_ms:10},
  {id:'raw-start',name:'S|1|rawAsync|2',start_ms:0,end_ms:10},
  {id:'raw-finish',name:'print: F|1|rawFinish|2',start_ms:0,end_ms:10},
  {id:'normal-name',name:'normalWork',start_ms:0,end_ms:10}]}]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:bareCounterWindow}});
assert(html.includes('normalWork'));
for(const name of ['inputconsumer','phaseCounter','hmCounter','spaceCounter',
                   'asyncWork','startWork','finishWork','rawAsync','rawFinish'])assert(!html.includes(name));
console.log('frame Trace evidence: 10 assertions passed');
const startupMarkerWindow={...bareCounterWindow,source_kind:'startup_trace_facts',
  tracks:[...bareCounterWindow.tracks,{thread_key:'async:1:drawnCompleted',thread_name:'app',kind:'slice',
    events:[{id:'legacy-async',name:'H:drawnCompleted reportTime:123',start_ms:0,end_ms:10}]}]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:startupMarkerWindow}});
assert(html.includes('normalWork'));
for(const name of ['inputconsumer','phaseCounter','hmCounter','spaceCounter','asyncWork',
                  'startWork','finishWork','rawAsync','rawFinish','drawnCompleted'])assert(!html.includes(name));
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:{...startupMarkerWindow,
  evidence_kind:'wakeup_chain',focus_regions:[{label:'normalWork高负载',start_ms:0,end_ms:10,duration_ms:10,
    evidence_events:[{id:'normal-name',rank:1,label:'normalWork高负载'}]}]}}});
assert(html.includes('data-startup-focus=')&&html.includes('normalWork高负载'));
assert(!html.includes('data-startup-phase-cause='),'retired phase-local causal buttons must stay absent');
const startup={...w,source_kind:'startup_trace_facts',overview_phases:[{label:'响应',start_ms:0,end_ms:3}],
  overview_stages:[{label:'初始化',start_ms:3,end_ms:9}],focus_regions:[{label:'工作线程阻塞',start_ms:4,end_ms:6,duration_ms:2}]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:startup}});
assert(html.includes('启动全程概览'));
assert(html.includes('data-startup-focus='));
assert(html.includes('完整启动过程 · 0.00 ～ 10.00 ms'));
assert(html.includes('<details class="frame-trace-side" ><summary>完整时序（按需展开）'));
assert(!html.includes('完整时序（按需展开） ·'));
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:{...startup,evidence_kind:'wakeup_chain'}}});
assert(!html.includes('完整时序（按需展开） · 唤醒链'));
assert(html.includes('2.00 ms'));
assert(html.includes('启动阶段'));
assert(html.includes('role="button"><rect'));
const narrowPhase={...startup,overview_phases:[{label:'响应',start_ms:0,end_ms:.01}]};
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:narrowPhase}});
assert(html.includes('font-size="11">响应</text>'));
html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:{...startup,overview_phases:[]}}});
assert(html.includes('阶段边界未观测'));
assert(!html.includes('0.00ms～10.00ms'));
assert(!html.includes('送显及完成边界未确认'));
assert(!html.includes('fill="#eef1f4"'));
console.log('startup overview/focus: 5 assertions passed');
{
  const statuses=[{label:'响应',duration_ms:null,reason:'缺少桌面送显边界'},
    {label:'首帧提交',duration_ms:675.139,time_origin:'自启动开始',definition:'已保存的应用提交端点'},
    {label:'完成',duration_ms:null,reason:'缺少启动完成边界'}];
  const markup=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,
    target:{...startup,phase_status:statuses}}});
  assert(markup.includes('<strong>首帧</strong><span>边界未观测</span><small>自启动开始至首帧提交 · 675.14 ms</small>'));
  assert(markup.includes('<strong>响应</strong><span>边界未观测</span><small>缺少桌面送显边界</small>'));
  assert(markup.includes('<strong>完成</strong><span>边界未观测</span><small>缺少启动完成边界</small>'));
}
{
  const vm=require('node:vm'),fs=require('node:fs'),listeners={};
  const context={document:{addEventListener:(type,handler)=>{(listeners[type]??=[]).push(handler);}}};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(require.resolve('../static/frame_trace_evidence.js'),'utf8'),context);
  const view={...startup,main_thread_key:'0',focus_regions:[{label:'本阶段根因',start_ms:4,end_ms:4.01,duration_ms:.01},{label:'其他阶段根因',thread_name:'worker',start_ms:5,end_ms:6,duration_ms:1}],overview_phases:[{label:'响应',start_ms:0,end_ms:3},{label:'首帧',start_ms:3,end_ms:10}],overview_stages:[{label:'极短的完整流程名称',start_ms:4,end_ms:4.01}]};
  const markup=context.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:view}});
  const key=markup.match(/data-startup-focus-panel="([^"]+)"/)[1];
  assert(markup.includes('aria-label="极短的完整流程名称'));
  assert(markup.includes('data-startup-stage-picker='));
  const info={textContent:''},attrs={},picker={value:'',dataset:{startupStagePicker:key},closest:()=>panel};
  const rect={setAttribute:(k,v)=>{attrs[k]=v;}};
  const node={dataset:{startupStage:key,stageIndex:'0'},closest:()=>panel,
    querySelector:()=>rect,setAttribute:(k,v)=>{attrs[k]=v;}};
  const status={hidden:true,textContent:''};
  const problems=[{dataset:{startupProblemStart:'4',startupProblemEnd:'5'}},{dataset:{startupProblemStart:'5',startupProblemEnd:'6'}}];
  const article={querySelectorAll:()=>problems,querySelector:()=>status};
  const local={innerHTML:''},focusButtons=[0,1].map(i=>({dataset:{region:String(i)},setAttribute:()=>{}}));
  const panel={closest:()=>article,querySelector:selector=>selector==='.startup-stage-detail'?info:selector==='.startup-focus-local'?local:picker,querySelectorAll:selector=>selector==='[data-startup-focus]'?focusButtons:[node]};
  const target={closest:selector=>selector==='[data-startup-stage]'?node:null};
  for(const handler of listeners.click)handler({target,type:'click'});
  assert(info.textContent.includes('极短的完整流程名称'));
  assert(info.textContent.includes('首帧'));
  assert(info.textContent.includes('耗时 0.01 ms'));
  assert.equal(picker.value,'0');assert.equal(attrs['aria-pressed'],'true');
  assert.equal(problems[0].hidden,false);assert.equal(problems[1].hidden,true);
  assert.equal(status.textContent,'');assert(status.hidden);
  assert.equal(focusButtons[0].hidden,false);assert.equal(focusButtons[1].hidden,true);
  assert(local.innerHTML.includes('局部放大 · 4.00 ～ 4.01 ms'));
  info.textContent='';let prevented=false;
  for(const handler of listeners.keydown)handler({target,type:'keydown',key:'Enter',preventDefault:()=>{prevented=true;}});
  assert(prevented&&info.textContent.includes('极短的完整流程名称'));
  info.textContent='';
  for(const handler of listeners.change)handler({target:{closest:()=>picker}});
  assert(info.textContent.includes('极短的完整流程名称'));
  assert(markup.includes('data-stage-index="phase:0"'));
  picker.value='phase:0';
  for(const handler of listeners.change)handler({target:{closest:()=>picker}});
  assert(info.textContent.startsWith('响应 ·'));
  assert(problems.every(p=>p.hidden));assert(focusButtons.every(b=>b.hidden));
  assert(local.innerHTML.includes('阶段全景 · 响应 · 0.00 ～ 3.00 ms'));
  assert(!local.innerHTML.includes('data-startup-phase-cause='));
  picker.value='phase:1';
  for(const handler of listeners.change)handler({target:{closest:()=>picker}});
  assert(local.innerHTML.includes('阶段全景 · 首帧 · 3.00 ～ 10.00 ms'));
  assert(!local.innerHTML.includes('根因分布'));
  assert(!local.innerHTML.includes('data-startup-phase-cause='));
  assert.equal(problems[0].hidden,false);assert.equal(problems[1].hidden,false);
  assert(focusButtons.every(button=>!button.hidden),'saved cause controls remain usable outside the timeline');
  assert(local.innerHTML.includes('>3.00 ms</text>'));
  assert(local.innerHTML.includes('>10.00 ms</text>'));
  picker.value='';
  for(const handler of listeners.change)handler({target:{closest:()=>picker}});
  assert(problems.every(p=>!p.hidden));assert(status.hidden);
  assert(focusButtons.every(b=>!b.hidden));
  assert(local.innerHTML.includes('完整启动过程 · 0.00 ～ 10.00 ms'));
  const limited={...view,focus_regions:[...view.focus_regions,
    {label:'最大影响问题',start_ms:4,end_ms:7,impact_ms:5,duration_ms:3},
    {label:'第二大影响问题',start_ms:3.5,end_ms:6,impact_ms:3,duration_ms:2.5},
    {label:'极小影响问题',start_ms:6,end_ms:7,impact_ms:.001,duration_ms:1}]};
  const limitedMarkup=context.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:limited}});
  picker.dataset.startupStagePicker=limitedMarkup.match(/data-startup-focus-panel="([^"]+)"/)[1];
  picker.value='phase:1';
  for(const handler of listeners.change)handler({target:{closest:()=>picker}});
  assert(!local.innerHTML.includes('data-startup-phase-cause='));
  assert(limitedMarkup.includes('最大影响问题')&&limitedMarkup.includes('第二大影响问题'));
  assert(local.innerHTML.includes('阶段全景 · 首帧'));
  assert(!local.innerHTML.includes('本阶段根因'));
  assert(!local.innerHTML.includes('极小影响问题'));
  const baselineView={...view,comparison_side:'baseline',duration_ms:30,
    focus_regions:[{label:'两侧差异',start_ms:12,end_ms:18,impact_ms:6}],
    overview_phases:[{label:'首帧',start_ms:0,end_ms:30}]};
  const baselineMarkup=context.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target:baselineView}});
  const baselineKey=baselineMarkup.match(/data-startup-focus-panel="([^"]+)"/)[1];
  const baselineLocal={innerHTML:''};
  const baselinePanel={...panel,dataset:{startupFocusPanel:baselineKey},
    querySelector:selector=>selector==='.startup-focus-local'?baselineLocal:picker};
  problems[0].dataset.startupCauseTitle='两侧差异';
  problems[1].dataset.startupCauseTitle='本阶段根因';
  picker.closest=()=>baselinePanel;
  picker.dataset.startupStagePicker=baselineKey;picker.value='phase:0';
  for(const handler of listeners.change)handler({target:{closest:()=>picker}});
  assert.equal(problems[0].hidden,false);assert.equal(problems[1].hidden,true);
  assert(baselineLocal.innerHTML.includes('阶段全景 · 首帧 · 0.00 ～ 30.00 ms'));
  panel.dataset={startupFocusPanel:key};
  const pairedArticle={querySelectorAll:()=>[panel,baselinePanel]};
  for(const handler of listeners['startup-root-selection'])handler({target:pairedArticle,
    detail:{label:'两侧差异',start_ms:4,end_ms:6}});
  assert(baselineLocal.innerHTML.includes('局部放大 · 12.00 ～ 18.00 ms'));
  for(const handler of listeners['startup-root-selection'])handler({target:pairedArticle,
    detail:{label:'基线不存在',start_ms:4,end_ms:6}});
  assert(baselineLocal.innerHTML.includes('本侧未定位对应证据 · 完整启动过程'));
  assert(!baselineLocal.innerHTML.includes('局部放大 · 12.00 ～ 18.00 ms'));
  console.log('startup stage click / keyboard / picker: passed');
}
if(process.argv[2]){
  const fs=require('node:fs');
  const report=fs.readFileSync(process.argv[2],'utf8');
  const match=report.match(/const REPORT_DATA = ([\s\S]*?);\s*<\/script>/);
  assert(match,'report payload exists');
  const data=JSON.parse(match[1]);
  const frames=data.frame.items.filter(f=>f.trace_evidence);
  const preview=Boolean(data.frame.evidence_preview_only);
  assert.equal(frames.length,preview?3:1);
  const frame=frames.find(f=>f.trace_evidence.target.tracks.some(t=>t.thread_name==='ResourceWorker'));
  assert.equal(frame.target.frame_duration_ms,27);
  assert.equal(frame.baseline.frame_duration_ms,12);
  assert.equal(frame.trace_evidence.target.relations.length,3);
  assert(/^frame_trace_demo\/[a-f0-9]{12}\/target.json$/.test(frame.target.trace_url));
  assert.equal(new Set(frames.map(f=>f.target.trace_url)).size,frames.length);
  assert(globalThis.PerfSageFrameTraceEvidence.render(frame).includes('ResourceWorker'));
  assert(report.includes('各次执行丢帧差值'));
  assert(report.includes('frTraceEvidenceOnly'));
  console.log('generated report: 8 assertions passed');
}

// A frame marker is an overlay, never a filter for the saved native call stack.
const boundedStack={start_ns:1000000000,end_ns:1010000000,duration_ms:10,
  source_kind:'fence_window_cohort',main_thread_key:'7',evidence_events:[],selection_events:[{id:'root',label:'frame'}],
  tracks:[{source_id:'A',thread_key:'7',thread_name:'main',kind:'slice',events:[
    {id:'root',name:'doFrame',start_ms:0,end_ms:10,depth:0,parent_event_id:null},
    {id:'child',name:'measure',start_ms:1,end_ms:7,depth:1,parent_event_id:'root',clipped:true},
    {id:'leaf',name:'layout',start_ms:2,end_ms:6,depth:2,parent_event_id:'child',open_end:true}]},
    {source_id:'B',thread_key:'7',thread_name:'other source',kind:'slice',events:[
      {id:'root',name:'different recorded call',start_ms:0,end_ms:10,depth:0,parent_event_id:null}]}],relations:[]};
const stackBefore=JSON.stringify(boundedStack);
for(const source_kind of ['fence_window_cohort','vnext_frame_facts']){
  const chart={...boundedStack,source_kind};
  const rendered=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:chart}});
  assert.equal((rendered.match(/data-frame-trace-event=/g)||[]).length,4);
  assert(rendered.includes('measure')&&rendered.includes('layout')&&rendered.includes('different recorded call'));
  assert(rendered.includes('事件结束未知')&&rendered.includes('事件被窗口截断'));
  assert(rendered.includes('data-frame-trace-depth="2"'));
}
assert.equal(JSON.stringify(boundedStack),stackBefore);
console.log('bounded native frame call stacks and overlays: passed');
