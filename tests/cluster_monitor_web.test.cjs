const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.disabled=false;this.handlers={};this.attrs={};}
  append(...rows){this.children.push(...rows);} replaceChildren(...rows){this.children=rows;}
  setAttribute(k,v){this.attrs[k]=v;} getAttribute(k){return this.attrs[k];} addEventListener(name,callback){this.handlers[name]=callback;}
}
const nodes=new Map(),$=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
let response;const paths=[],opened=[];
const context=vm.createContext({console,Date,Number,Map,Set,Math,encodeURIComponent,state:{generation:0},stageLabels:{},$,
  document:{createElementNS:(_,tag)=>new Element(tag)},stageLabel:s=>s,jobStatus:j=>j.status,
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
const html=fs.readFileSync('src/perfsage/workbench/web/index.html','utf8');
assert.doesNotMatch(html,/整体分析效率|cluster-efficiency/);
assert.match(html.match(/<aside class="studio-side">[\s\S]*?<\/aside>/)[0],/id="studio-jobs"[\s\S]*id="studio-completed"[\s\S]*id="cluster-performance"[\s\S]*id="studio-storage"/);
vm.runInContext(source.slice(source.indexOf("let clusterPerformancePending="),source.indexOf('function updateAssistantScrollButton')),context);
(async()=>{
  assert.match(html,/class="studio-director"[\s\S]*id="studio-main"[\s\S]*class="studio-staff"[\s\S]*id="studio-office"[\s\S]*id="studio-operation"[\s\S]*id="studio-version"[\s\S]*id="codrax-slots"/);
  assert.match(html,/id="studio-courier"[\s\S]*href="#studio-bot"[\s\S]*class="courier-file"[\s\S]*>Trace<\/text>/);
  const at=(left,top,width,height)=>({getBoundingClientRect:()=>({left,top,width,height})});
  $('codrax-slots').children=[at(250,600,100,100)];
  $('rest-slots').children=[at(780,950,120,100)];
  // Complete one leg at a time, including the pause at the destination.
  const pet=(id,parentElement,clientWidth)=>({
    id,parentElement,clientWidth,dataset:{},classList:{toggle(_,value){this.walking=value;}},
    animate(frames,options){return this.motion={...frames,...options,cancel(){}};}
  });
  const dog=pet('studio-dog',at(100,350,480,110),64);
  const cat=pet('studio-cat',at(100,50,480,300),60);
  context.Math=Object.create(Math);
  context.Math.random=()=>.9;
  context.walkPet(dog);
  context.walkPet(cat);
  const leg=(animal,x,y,speed)=>{
    const motion=animal.motion;
    const [from,to]=motion.transform.map(t=>t.match(/[\d.]+/g).map(Number));
    assert.ok(Math.abs(to[0]-x)<.01 && Math.abs(to[1]-y)<.01);
    assert.ok(from[0]===to[0] || from[1]===to[1]);
    assert.equal(animal.dataset.direction,from[0]===to[0]?(y>from[1]?'down':'up'):(x>from[0]?'right':'left'));
    assert.equal(animal.classList.walking,true);
    assert.ok(Math.abs(Math.hypot(to[0]-from[0],to[1]-from[1])*1000/motion.duration-speed)<.01);
    motion.onfinish();
  };
  leg(dog,38,146,48);
  leg(dog,38,594,48);
  leg(dog,707.6,594,48);
  assert.equal(dog.classList.walking,false);
  assert.ok(dog.motion.duration>=3000);
  leg(cat,36,62,40);
  leg(cat,36,894,40);
  leg(cat,772.4,894,40);
  assert.equal(cat.classList.walking,false);
  $('rest-slots').children=[];
  context.Math.random=()=>0;
  dog.motion.onfinish();
  leg(dog,38,594,48);
  leg(dog,38,244,48);
  leg(dog,173,244,48);
  $('codrax-slots').children=[];
  dog.motion.onfinish();
  leg(dog,38,244,48);
  leg(dog,38,146,48);
  leg(dog,76.8,146,48);
  dog.motion.onfinish();
  leg(dog,355.2,146,48);
  const classes=()=>({
    add(k){this[k]=true;},remove(...keys){for(const k of keys)this[k]=false;},toggle(k,v){this[k]=v;}
  });
  const courier=Object.assign(pet('studio-courier',at(0,0,600,30),50),{classList:classes(),clientHeight:46});
  $('studio-office').setAttribute('class','absent');
  const director=$('studio-main').parentElement=at(70,20,160,100);
  director.parentElement={getBoundingClientRect:()=>({bottom:120})};
  const operation=$('studio-operation').parentElement=Object.assign(at(250,200,100,100),{classList:classes()});
  $('studio-version').parentElement=Object.assign(at(400,200,100,100),{classList:classes()});
  const finish=async()=>{courier.motion.onfinish();await new Promise(resolve=>setImmediate(resolve));};
  const slot={...at(250,700,100,100),slotId:'worker',matches:()=>true};
  $('codrax-slots').children=[{matches:()=>false},slot];
  context.routeCourier(courier,true);
  assert.equal(courier.dataset.role,'operation');
  assert.equal(operation.classList['in-transit'],true);
  assert.equal(courier.classList.trace,true);
  leg(courier,300,197,116);
  leg(courier,31,197,116);
  leg(courier,31,697,116);
  leg(courier,300,697,116);
  // A refresh at the destination keeps the same seat, now with a new DOM element.
  $('codrax-slots').children[1]={...slot};
  await finish();
  assert.equal(courier.classList['handing-off'],true);
  await finish();
  assert.equal(courier.classList.returning,true);
  leg(courier,31,697,116);
  leg(courier,31,197,116);
  leg(courier,300,197,116);
  leg(courier,300,248,116);
  await finish();
  assert.equal(operation.classList['in-transit'],false);
  await finish();
  assert.equal(courier.dataset.role,'version');
  assert.equal(courier.classList.trace,false);
  leg(courier,450,197,116);
  leg(courier,150,197,116);
  leg(courier,150,157,116);
  await finish();
  assert.equal(courier.classList['handing-off'],true);
  await finish();
  leg(courier,150,197,116);
  leg(courier,450,197,116);
  leg(courier,450,248,116);
  await finish();
  await finish();
  $('codrax-slots').children[1].matches=()=>false;
  for(let i=0;i<5;i++) await finish();
  assert.equal(courier.classList['handing-off'],false);
  $('codrax-slots').children=[];
  context.Math=Math;
  assert.deepEqual(paths,[]);
  assert.doesNotMatch(html,/计算节点|资源工坊|cluster-machines|studio-rack|cluster-nodes|cluster-next|cluster-prev/);
  const texts=element=>[element.textContent,...element.children.flatMap(texts)].filter(Boolean);
  response={console:{running:0,waiting:0,jobs_per_hour:0,active_jobs:[],failed:0,cancelled:0},
    cluster:null,configuration_complete:true,items:[],filesystems:{},checked_at:100};
  await context.refreshCluster();
  assert.deepEqual(paths.slice().sort(),['/cluster/performance','/cluster/storage','/codrax/slots']);
  context.pollRead=async path=>{paths.push(path);return {body:response};};
  await context.refreshCluster(0,true);
  assert.deepEqual(paths.slice(3).sort(),['/cluster/performance','/codrax/slots']);
  response={console:{running:2,waiting:1,jobs_per_hour:3,average_execution_seconds:120,partial:0,failed:0,cancelled:0},
    cluster:{workers_reserved:8,stages:[{stage:'trace-analysis',per_minute:.4}]}};
  await vm.runInContext('loadClusterPerformance()',context);
  const performance=texts($('cluster-performance')).join(' ');
  assert.equal($('studio-completed').textContent,'近一小时完成 3 个任务');
  assert.doesNotMatch(performance,/运行中分析|等待中分析/);
  assert.match(performance,/0.40 单元\/分钟/);assert.match(performance,/近一小时平均执行耗时 120.0 秒/);
  assert.match($('cluster-performance-status').textContent,/Trace 处理速度未采集/);
  response={console:{running:2,waiting:0,jobs_per_hour:0,average_execution_seconds:null,
    last_completed_execution:{finished_at:100,execution_seconds:85},partial:0,failed:0,cancelled:0},cluster:null,cluster_available:false};
  await vm.runInContext('loadClusterPerformance()',context);
  const quiet=texts($('cluster-performance')).join(' ');
  assert.equal($('studio-checked').textContent,'2 个运行中 · 0 个等待中');
  assert.equal($('studio-completed').textContent,'近一小时完成 0 个任务');
  assert.match(quiet,/最近完成任务耗时 85.0 秒/);
  assert.match($('cluster-performance-status').textContent,/近一小时暂无执行耗时样本/);
  for(const [hour,phase] of [[0,'night'],[6,'dawn'],[8,'day'],[17,'dusk'],[20,'night']]) {
    context.studioLighting(hour);assert.equal($('studio').attrs['data-light'],phase);
  }
  context.showStudioJobs({running:1,waiting:2,active_jobs:[{id:'job-7',status:'running',phase:'parse',finished:3,total:5}]},
                         {enabled:true,installed:true,running_calls:1,capacity:2});
  assert.match($('studio-assistant').textContent,/1 \/ 2/);
  assert.equal($('studio-office').attrs.class,'working');
  assert.match(texts($('studio-jobs')).join(' '),/job-7.*parse 3\/5/);
  assert.match(texts($('role-main')).join(' '),/未采集/);
  context.showStudioJobs({running:2,waiting:0,active_jobs:[
    {id:'job-8',display_name:'相机',status:'running',phase:'summarizing',agent_calls:{main:0,operation:3,version:0}},
    {id:'job-9',status:'running',phase:'summarizing',agent_calls:{main:1,operation:0,version:0}}],
    replay_calls:[{role:'version',job_id:'job-10'}]},
    {enabled:true,installed:true,running_calls:1,capacity:2,tasks:[{activity:'report',job_ids:['job-7']}]});
  assert.match(texts($('role-office')).join(' '),/调用 1 \/ 2.*报告追问.*job-7/);
  assert.match(texts($('role-operation')).join(' '),/运行 × 3.*相机/);
  assert.match(texts($('role-main')).join(' '),/运行 × 1.*job-9/);
  assert.match(texts($('role-version')).join(' '),/运行 × 1.*回放.*job-10/);
  assert.match(texts($('studio-jobs')).join(' '),/操作调查 × 3.*规划复核 × 1/);
  $('role-operation').children[1].action();assert.equal(opened.pop(),'job-8');
  context.showStudioJobs({running:0,waiting:0,active_jobs:[]},{enabled:false});
  assert.equal(texts($('role-main')).join(' '),'空闲');
  assert.equal($('studio-office').attrs.class,'absent');
  response={checked_at:100,filesystems:{workspace:{total_bytes:2**40,free_bytes:2**30},'shared_traces_roots:2':{unavailable:true}}};
  await context.loadStudioStorage(0);
  assert.match(texts($('studio-storage')).join(' '),/剩余 1.0 GiB.*共 1.00 TiB.*共享 Trace 分片 2.*容量不可读/);
  assert.equal((html.match(/data-tab="cluster"/g)||[]).length,1);assert.doesNotMatch(html,/data-tab="codrax"/);
  assert.match(html.slice(html.indexOf('id="tab-cluster"'),html.indexOf('id="tab-datasets"')),/id="codrax-slots"/);
  response={configuration_complete:true,checked_at:100,items:[
    {id:'slot 1',name:'codrax 1',status:'busy',running_calls:1,concurrency_per_run:1,dispatch_enabled:true,job_ids:['job-20261209_120000_123456abcdef']},
    {id:'slot 2',name:'codrax 2',status:'idle',running_calls:0,dispatch_enabled:false},
    {id:'discovered',name:'discovered',status:'discovered'}]};
  const slotRows=()=> $('codrax-slots').children;
  const restRows=()=>$('rest-slots').children;
  const desk=row=>row.children.find(child=>child.className==='slot-desk');
  const art=row=>desk(row).children[0].children[0].attrs.href;
  const dispatchButton=(row=slotRows()[0])=>row.children.find(child=>child.className==='slot-dispatch');
  await vm.runInContext('loadCodraxSlots()',context);
  assert.equal(dispatchButton().textContent,'关闭');
  assert.match(dispatchButton().attrs['aria-label'],/关闭 codrax 1，停止接单/);
  slotRows()[0].children.find(child=>child.textContent==='查看任务 56abcdef').action();
  assert.deepEqual(opened,['job-20261209_120000_123456abcdef']);
  assert.match(texts(slotRows()[0]).join(' '),/运行调用 1.*逐帧深查并发 1/);
  assert.equal(restRows()[0].className,'slot-item slot-closed slot-dispatch-paused');
  assert.match(texts(restRows()[0]).join(' '),/已关闭.*开启/);
  assert.equal(art(slotRows()[1]),'#studio-empty-desk');
  assert.equal(art(restRows()[0]),'#studio-sofa');
  assert.equal(slotRows()[1].slotId,restRows()[0].slotId);
  assert.equal(dispatchButton(slotRows()[1]).textContent,'开启');
  assert.equal(dispatchButton(slotRows()[2]),undefined);
  await dispatchButton().action();
  assert.equal(dispatchButton().textContent,'开启');
  assert.match(dispatchButton().attrs['aria-label'],/开启 codrax 1，恢复接单/);
  assert.equal(slotRows()[0].className,'slot-item slot-busy slot-dispatch-paused');
  assert.equal(art(slotRows()[0]),'#studio-desk');
  assert.equal(restRows().length,1);
  assert.match(texts(slotRows()[0]).join(' '),/收尾中.*已停止接收新调查/);
  assert.ok(paths.includes('/codrax/slots/slot%201/dispatch'));
  await dispatchButton().action();
  assert.equal(dispatchButton().textContent,'关闭');
  assert.equal(slotRows()[0].className,'slot-item slot-busy');
  response.items[0].status='idle';
  await vm.runInContext('loadCodraxSlots()',context);
  const neighbor=slotRows()[1];
  await dispatchButton().action();
  assert.equal(art(slotRows()[0]),'#studio-empty-desk');
  assert.equal(slotRows()[1],neighbor);
  assert.equal($('studio-count').textContent,'3 个工位 · 2 个空位');
  assert.equal(restRows()[0].className,'slot-item slot-closed slot-dispatch-paused');
  assert.match(texts(restRows()[0]).join(' '),/已关闭/);
  await dispatchButton(restRows()[0]).action();
  assert.equal(slotRows()[0].className,'slot-item slot-idle');
  assert.equal(art(slotRows()[0]),'#studio-desk');
  await dispatchButton().action();
  await dispatchButton().action();
  assert.equal(art(slotRows()[0]),'#studio-desk');
  assert.equal(restRows().length,1);
  assert.equal(slotRows()[1],neighbor);
  response.items=Array.from({length:48},(_,i)=>({id:String(i),name:'Agent '+i,status:i<12?'busy':'idle',dispatch_enabled:i%2===0}));
  await context.loadCodraxSlots();
  assert.equal(slotRows().length,48);assert.equal(restRows().length,18);
  assert.equal(slotRows().filter(row=>art(row)==='#studio-empty-desk').length,18);
  const stable=slotRows()[0];
  await context.loadCodraxSlots();assert.equal(slotRows()[0],stable);
  response.items[1].status='idle';await context.loadCodraxSlots();
  assert.equal(restRows().length,19);
  assert.equal(art(slotRows()[1]),'#studio-empty-desk');
  desk(slotRows()[0]).handlers.click();
  response.items[0].running_calls=2;
  response.items.reverse();
  await context.loadCodraxSlots();
  assert.equal(desk(slotRows().at(-1)).getAttribute('aria-expanded'),'true');
  assert.equal(desk(slotRows()[0]).getAttribute('aria-expanded'),'false');
  response.items=[];await context.loadCodraxSlots();
  assert.equal(slotRows().length,0);assert.equal($('studio-rest').hidden,true);
  console.log('cluster monitor UI behavior passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
