const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const functions=source.slice(source.indexOf('  function compactCauseEvidence(fact, matched){'),source.indexOf('  function researchInspirationMarkup('));
const fixture={rank:1,cause:'DO_NOT_REPEAT_CAUSE',evidence:'DO_NOT_REPEAT_EVIDENCE',functions:[{function_name:'measure',running_time:3.25,total_time:5.5}],blockers:[{thread_name:'worker',cost:8,running_time:2,runnable_time:6}],io_file:[{path:'/config.xml',count:3}],high_load_threads:[{thread_name:'reclaim',cpu_load:4.5}]};
const hidden={esc:v=>String(v),displayNumber:v=>Number(v).toFixed(2),frameDisplayName:()=> 'frame-1'};
vm.createContext(hidden);vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=false;'+functions,hidden);
assert.equal(hidden.compactCauseEvidence(fixture,false),'');

// The renderer is retained and can be restored by changing the one feature flag.
const context={esc:v=>String(v),displayNumber:v=>Number(v).toFixed(2),frameDisplayName:()=> 'frame-1'};
vm.createContext(context);vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=true;'+functions,context);
const html=context.compactCauseEvidence(fixture,false);
assert(!html.includes('DO_NOT_REPEAT'));
for(const value of ['measure','3.25 ms','5.50 ms','worker','8.00 ms','6.00 ms','/config.xml','reclaim','4.50 ms'])assert(html.includes(value));
assert(html.includes('关键证据'));
assert(!html.includes('分析项'));
assert.equal(context.compactCauseEvidence({cause:'only text',evidence:'no data'},false),'');
const comparison=context.compactCauseEvidence({comparison_tables:[{title:'函数',rows:[{name:'measure',metric:'total_time',unit:'ms',target:21,baseline:6,delta:15}]}]},true);
for(const value of ['函数对比','measure','21.00','6.00','15.00'])assert(comparison.includes(value));
const cards=context.analysisResultList(
  [{root_cause_id:'CAUSE-A',root_cause:'A问题',evidence:'A结论'},{root_cause_id:'CAUSE-B',root_cause:'B问题',evidence:'B结论'}],
  '单帧分析',
  [{root_cause_id:'CAUSE-B',rank:2,io_file:[{path:'/b.file',count:2}]},{root_cause_id:'CAUSE-A',rank:1,io_file:[{path:'/a.file',count:1}]}],
  false
);
assert(cards.indexOf('A问题')<cards.indexOf('/a.file'));
assert(cards.indexOf('/a.file')<cards.indexOf('B问题'));
assert(cards.indexOf('B问题')<cards.indexOf('/b.file'));
const frameBody=source.slice(source.indexOf('  function frameCard('),source.indexOf('  function renderFrames('));
assert(!frameBody.includes('frameKeyEvidence(i)'));
console.log('frame key evidence: hidden by feature flag; retained renderer verified');
