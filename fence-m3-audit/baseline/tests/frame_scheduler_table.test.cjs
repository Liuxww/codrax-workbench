const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8'),context={};vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  const displayNumber'),source.indexOf('  const uniq')),context);
vm.runInContext(source.slice(source.indexOf('function schedulerMetrics('),source.indexOf('function versionPanel(')),context);
const data={metrics:[{name:'Running',value:99}],scheduler_threads:[
  {role:'main',thread_id:10,available:true,metrics:[{name:'Running',value:12,unit:' ms'}]},
  {role:'render',thread_id:20,available:true,metrics:[{name:'Running',value:7,unit:' ms'}]}]};
const before=JSON.stringify(data),html=context.schedulerMetrics(data);
assert.match(html,/主线程 · TID 10/);assert.match(html,/渲染线程 · TID 20/);
assert.match(html,/>12 ms</);assert.match(html,/>7 ms</);assert(!html.includes('99'));
assert.equal(JSON.stringify(data),before);
const legacy=context.schedulerMetrics({scheduler_accounting:'joint_thread_time',metrics:data.metrics});
assert(!legacy.includes('99'));assert.match(legacy,/暂无调度数据/);
console.log('Per-thread scheduler tables: passed');
