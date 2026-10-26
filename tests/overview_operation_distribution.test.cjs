const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/report.js'),'utf8');
const host={innerHTML:''},mounted=[];
const context={document:{getElementById:()=>host},esc:String,
  REPORT_DATA:{overview:{}},PerfSageResourceTables:{mount:element=>mounted.push(element.innerHTML)}};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function renderOverviewOperations('),source.indexOf('  function renderApplicationDonutChart(')),context);
const row=(operation_name,target_count,baseline_count)=>({app_name:'app',test_scene_name:'case',operation_name,target_count,baseline_count});
const rows=[row('normal',0,0),row('baseline-only',0,3),row('target-only',4,0),row('both',2,1),
  row('single-dataset',1,null),row('baseline-missing-target',null,2),row('missing',null,null),
  row('unrecorded'),row('normal-no-baseline',0,null)];
context.REPORT_DATA.overview.operation_distribution=rows;
const before=JSON.stringify(rows);
context.renderOverviewOperations();
for(const name of ['baseline-only','target-only','both','single-dataset','baseline-missing-target'])assert(host.innerHTML.includes(name));
for(const name of ['normal','missing</td>','unrecorded','normal-no-baseline'])assert(!host.innerHTML.includes(name));
assert.equal((host.innerHTML.match(/<tr>/g)||[]).length,6); // header + five retained operations
assert(host.innerHTML.indexOf('target-only')<host.innerHTML.indexOf('both'));
assert(host.innerHTML.indexOf('both')<host.innerHTML.indexOf('single-dataset'));
assert(host.innerHTML.includes('未记录'));
assert.equal(mounted[0],host.innerHTML); // pagination receives only retained rows
assert.equal(JSON.stringify(rows),before);
for(const empty of [[row('normal',0,0)],[],undefined]){
  context.REPORT_DATA.overview.operation_distribution=empty;
  context.renderOverviewOperations();
  assert(!host.innerHTML.includes('<table'));
  assert(host.innerHTML.includes('暂无目标或基线存在丢帧的操作统计'));
}
context.REPORT_DATA.overview.operation_distribution=[{
  ...row('未匹配到操作',3,null),operation_alignment:'unmatched',operation_ordinal:null
}];
context.renderOverviewOperations();
assert(host.innerHTML.includes('未匹配到操作'));
assert(host.innerHTML.includes('<td>3</td>'));
assert(host.innerHTML.includes('未记录'));
assert(!host.innerHTML.includes('第null步'));
console.log('Overview operation distribution keeps either-side jank and unmatched rows before sorting and pagination: passed');
