const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.disabled=false;this.handlers={};}
  append(...rows){this.children.push(...rows);} replaceChildren(...rows){this.children=rows;}
  setAttribute(){} addEventListener(name,callback){this.handlers[name]=callback;}
}
const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
let response={configured:false,items:[]};const paths=[],opened=[];
const context=vm.createContext({console,Date,Number,Map,Set,Math,encodeURIComponent,state:{generation:0},stageLabels:{},$,
  openAssistantJob:id=>opened.push(id),
  node:(tag,text,cls)=>Object.assign(new Element(tag),{textContent:text,className:cls}),
  button:(text,action)=>Object.assign(new Element('button'),{textContent:text,action}),
  request:async (path,options)=>{
    paths.push(path);
    if(options?.method==='PUT'){
      response.items[0].dispatch_enabled=options.body.enabled;
      return {dispatch_enabled:options.body.enabled};
    }
    return response;
  }});
const source=fs.readFileSync('src/perfsage/workbench/web/app.js','utf8');
vm.runInContext(source.slice(source.indexOf("let clusterCursor="),source.indexOf('function updateAssistantScrollButton')),context);
(async()=>{
  await vm.runInContext('loadClusterNodes()',context);
  assert.match($('cluster-status').textContent,/尚未接入/);
  response={configured:true,checked_at:100,summary:{total:2,online:1,quarantined:0,workers_total:32},next_cursor:'node-a',items:[
    {node_id:'<script>node</script>',status:'offline',last_seen:90,workers_total:16,workers_reserved:4,hold_count:1,
      memory_reserved:1024,storage_reserved:2048,metrics:{cpu_percent:99,network_rx_bps:1048576},work:[]}]};
  await vm.runInContext('loadClusterNodes()',context);
  const texts=element=>[element.textContent,...element.children.flatMap(texts)].filter(Boolean);
  const rendered=texts($('cluster-nodes')).join(' ');
  assert.match(rendered,/<script>node<\/script>/); // text node, never innerHTML
  assert.match(rendered,/心跳超时/);assert.match(rendered,/Worker 4 \/ 16/);
  assert.match(rendered,/CPU 未采集/);assert.doesNotMatch(rendered,/99%/);
  assert.equal($('cluster-next').disabled,false);
  $('cluster-next').handlers.click();await new Promise(resolve=>setImmediate(resolve));
  assert.match(paths.at(-1),/after=node-a/);
  response={console:{running:2,waiting:1,jobs_per_hour:3,average_execution_seconds:120,partial:0,failed:0,cancelled:0},
    cluster:{workers_reserved:8,stages:[{stage:'trace-analysis',per_minute:.4}]}};
  await vm.runInContext('loadClusterPerformance()',context);
  const performance=texts($('cluster-performance')).join(' ');
  assert.match(performance,/3 任务\/h/);assert.match(performance,/0.40 单元\/分钟/);assert.match(performance,/近一小时平均执行耗时 120.0 秒/);
  assert.match($('cluster-performance-status').textContent,/Trace 处理速度未采集/);
  response={console:{running:2,waiting:0,jobs_per_hour:0,average_execution_seconds:null,
    last_completed_execution:{finished_at:100,execution_seconds:85},partial:0,failed:0,cancelled:0},cluster:null,cluster_available:false};
  await vm.runInContext('loadClusterPerformance()',context);
  const quiet=texts($('cluster-performance')).join(' ');
  assert.match(quiet,/等待中分析 0.*近一小时完成 0 任务\/h.*最近完成任务耗时 85.0 秒/);
  assert.match($('cluster-performance-status').textContent,/近一小时暂无执行耗时样本/);
  const html=fs.readFileSync('src/perfsage/workbench/web/index.html','utf8');
  assert.equal((html.match(/data-tab="cluster"/g)||[]).length,1);assert.doesNotMatch(html,/data-tab="codrax"/);
  assert.match(html.slice(html.indexOf('id="tab-cluster"'),html.indexOf('id="tab-datasets"')),/id="codrax-slots"/);
  response={configuration_complete:true,checked_at:100,items:[
    {id:'slot 1',name:'codrax 1',status:'busy',running_calls:1,concurrency_per_run:1,dispatch_enabled:true,job_ids:['job-20261209_120000_123456abcdef']},
    {id:'slot 2',name:'codrax 2',status:'idle',running_calls:0,dispatch_enabled:false},
    {id:'discovered',name:'discovered',status:'discovered'}]};
  const slotRows=()=> $('codrax-slots').children;
  const dispatchButton=()=>slotRows()[0].children.find(child=>child.tag==='button');
  await vm.runInContext('loadCodraxSlots()',context);
  assert.equal(dispatchButton().textContent,'关闭');
  slotRows()[0].children.find(child=>child.textContent==='查看任务 56abcdef').action();
  assert.deepEqual(opened,['job-20261209_120000_123456abcdef']);
  assert.match(texts(slotRows()[0]).join(' '),/运行调用 1 · 逐帧深查并发 1/);
  assert.equal(slotRows()[1].className,'slot-item slot-closed slot-dispatch-paused');
  assert.match(texts(slotRows()[1]).join(' '),/已关闭.*打开/);
  assert.equal(slotRows()[2].children.some(child=>child.tag==='button'),false);
  await dispatchButton().action();
  assert.equal(dispatchButton().textContent,'打开');
  assert.equal(slotRows()[0].className,'slot-item slot-busy slot-dispatch-paused');
  assert.match(texts(slotRows()[0]).join(' '),/正在运行.*已停止接收新调查/);
  assert.ok(paths.includes('/codrax/slots/slot%201/dispatch'));
  await dispatchButton().action();
  assert.equal(dispatchButton().textContent,'关闭');
  assert.equal(slotRows()[0].className,'slot-item slot-busy');
  response.items[0].status='idle';
  await vm.runInContext('loadCodraxSlots()',context);
  await dispatchButton().action();
  assert.equal(slotRows()[0].className,'slot-item slot-closed slot-dispatch-paused');
  assert.match(texts(slotRows()[0]).join(' '),/已关闭/);
  await dispatchButton().action();
  assert.equal(slotRows()[0].className,'slot-item slot-idle');
  console.log('cluster monitor UI behavior passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
