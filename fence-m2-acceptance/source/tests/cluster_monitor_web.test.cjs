const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.disabled=false;this.handlers={};}
  append(...rows){this.children.push(...rows);} replaceChildren(...rows){this.children=rows;}
  setAttribute(){} addEventListener(name,callback){this.handlers[name]=callback;}
}
const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
let response={configured:false,items:[]};const paths=[];
const context=vm.createContext({console,Date,Number,Map,Set,Math,encodeURIComponent,state:{generation:0},stageLabels:{},$,
  node:(tag,text,cls)=>Object.assign(new Element(tag),{textContent:text,className:cls}),
  request:async path=>{paths.push(path);return response;}});
const source=fs.readFileSync('src/perfsage/workbench/web/app.js','utf8');
vm.runInContext(source.slice(source.indexOf("let clusterCursor="),source.indexOf('async function loadCodraxSlots')),context);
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
  assert.match(performance,/3 任务\/h/);assert.match(performance,/0.40 单元\/分钟/);assert.match(performance,/未采集/);
  const html=fs.readFileSync('src/perfsage/workbench/web/index.html','utf8');
  assert.equal((html.match(/data-tab="cluster"/g)||[]).length,1);assert.doesNotMatch(html,/data-tab="codrax"/);
  assert.match(html.slice(html.indexOf('id="tab-cluster"'),html.indexOf('id="tab-datasets"')),/id="codrax-slots"/);
  console.log('cluster monitor UI behavior passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
