const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/report.js'),'utf8');
const context={
  workerEvidence:()=>'',esc:String,causeTitle:v=>v,mergedConclusionDetails:()=>'',sourceCodeGuidance:()=>'',
  compactCauseEvidence:fact=>fact?`FACT:${fact.label}`:'',
};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function runtimeIssue('),source.indexOf('  function loadPointTitle(')),context);
vm.runInContext(source.slice(source.indexOf('  function analysisResultList('),source.indexOf('  const issueFramesByKey')),context);
const rows=[
  {root_cause:'GC暂停',root_cause_id:'first',evidence:'FIRST_DETAIL',evidence_details:'FIRST_RECORD'},
  {root_cause:'GC暂停',root_cause_id:'other',rank:20,evidence:'DUPLICATE_DETAIL',evidence_details:'DUPLICATE_RECORD',priority_competitors:[{thread_name:'OTHER_THREAD'}]},
  ...['IO阻塞','锁等待','布局高负载','绘制高负载','额外结论'].map(root_cause=>({root_cause})),
];
const facts=rows.map((r,i)=>({rank:i+1,label:`original-${i+1}`}));
const before=JSON.stringify({rows,facts});
for(const matched of [false,true]){
  const html=context.analysisResultList(rows,matched?'差异分析':'单帧分析',facts,matched);
  assert.equal((html.match(/class="analysis-result-root"/g)||[]).length,5);
  assert(html.includes('FIRST_DETAIL')&&html.includes('FIRST_RECORD'));
  for(const hidden of ['DUPLICATE_DETAIL','DUPLICATE_RECORD','OTHER_THREAD','original-2','额外结论'])assert(!html.includes(hidden));
  for(const rank of [1,3,4,5,6])assert(html.includes(`FACT:original-${rank}`));
  assert(html.indexOf('GC暂停')<html.indexOf('IO阻塞'));
  assert(html.includes('<div class="analysis-result-index">5</div>'));
}
assert.equal(JSON.stringify({rows,facts}),before);
const cut={root_cause:'Trace 截断',levels:['Trace 截断'],attribution_group:'trace_truncated',
  evidence:'影响时长 0.100 ms，帧头缺失 0.100 ms。'};
const partial=context.analysisResultList([...rows,cut],'单帧分析',facts,false);
assert.equal((partial.match(/class="analysis-result-root"/g)||[]).length,6);
assert.match(partial,/analysis-result-index">6<[^]*Trace 截断[^]*帧头缺失 0.100 ms/);
assert(!partial.includes('额外结论'));
// Exact text only: do not normalize whitespace or merge different conclusions with identical details.
const exact=context.analysisResultList(['GC暂停','GC暂停 ','gc暂停'].map(root_cause=>({root_cause,evidence:'SAME'})),'单帧分析',[],false);
assert.equal((exact.match(/class="analysis-result-root"/g)||[]).length,3);
assert.equal(context.analysisResultList(null,'单帧分析',[],false),'');
console.log('Frame conclusions deduplicate by exact text, preserve first evidence and apply cap afterwards: passed');
