const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8'),context={};vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(source.slice(source.indexOf('  function durationDiff('),source.indexOf('  function kv(')),context);
const frame=(id,cause,duration,score)=>({id,target:{root_cause:cause,frame_duration_ms:duration},baseline:{frame_duration_ms:1},baseline_match:{matched:true,score}});
const rows=[frame('unknown','原因未明确',500,1),frame('small','layout高负载',40,.3),frame('large','GC高负载',100,.8),frame('pending','原因待确认',400,.9)];
const before=JSON.stringify(rows);
for(const order of ['target_duration_desc','match_score_desc','duration_diff_desc']) {
  assert.deepEqual([...rows].sort((a,b)=>context.compareReportFrames(a,b,order)).map(x=>x.id),['large','small','unknown','pending']);
}
assert.equal(JSON.stringify(rows),before);
assert.equal(context.frameCauseUnresolved({target:{analysis_results:[{root_cause:'原因未明确'},{root_cause:'锁竞争'}]}}),false);
assert.equal(context.frameCauseUnresolved({...rows[0],conclusion_mode:'difference',difference_results:[{root_cause:'新增GC'}]}),false);
assert.equal(context.frameCauseUnresolved({...rows[0],difference_results:[],conclusion_mode:'target_fallback'}),true);
assert.equal(context.frameCauseUnresolved({}),true);
assert.equal(context.compareReportFrames(rows[1],{...rows[1],id:'tie'},'target_duration_desc'),0);
assert(source.includes('compareReportFrames(a,b,frsort.value)'));
console.log('Unresolved frames last; existing within-group sort, fallback and data preserved: passed');
