const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8'),context={};vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  const displayNumber'),source.indexOf('  const uniq')),context);
vm.runInContext(source.slice(source.indexOf('function schedulerMetrics('),source.indexOf('function versionPanel(')),context);
const data={metrics:[{name:'Running',value:99}],scheduler_threads:[
  {role:'main',thread_id:10,available:true,metrics:[{name:'running',value:12,unit:' ms'},
    {name:'sleep',value:0,unit:' ms'},{name:'Runnable',value:2,unit:' ms',degraded:true}]},
  {role:'render',thread_id:20,available:true,metrics:[{name:'running',value:7,unit:' ms'}]},
  {role:'composition',thread_id:30,available:true,metrics:[{name:'running',value:4,unit:' ms'}]}]};
const before=JSON.stringify(data),html=context.schedulerMetrics(data);
assert.match(html,/^<details><summary>完整线程状态<\/summary>/);
assert.match(html,/主线程<small>TID 10/);assert.match(html,/渲染线程<small>TID 20/);
assert.match(html,/CompThread<small>TID 30/);
assert.match(html,/running<\/th><td>12 ms<\/td><td>7 ms<\/td><td>4 ms<\/td>/);
assert.match(html,/sleep<\/th><td>0 ms<\/td>/);
assert.match(html,/Runnable<\/th><td>2 ms <span class="degrade-badge">劣化<\/span><\/td><td>—<\/td>/);
assert(!html.includes('99'));
assert.equal(JSON.stringify(data),before);
const harmony=context.schedulerMetrics({...data,platform:'harmony'});
assert.doesNotMatch(harmony,/渲染线程/);assert.match(harmony,/CompThread<small>TID 30/);
const legacy=context.schedulerMetrics({scheduler_accounting:'joint_thread_time',metrics:data.metrics});
assert(!legacy.includes('99'));assert.match(legacy,/暂无调度数据/);
assert.match(context.schedulerMetrics({metrics:[{name:'Running',value:5,unit:' ms'}]}),/Running<\/th><td>5 ms<\/td>/);
console.log('Per-thread scheduler tables: passed');
