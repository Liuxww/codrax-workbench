const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const functions=source.slice(source.indexOf('  function runtimeIssue('),source.indexOf('  function loadPointTitle('))+
  source.slice(source.indexOf('  function groupLockEvents('),source.indexOf('  const issueFramesByKey'));
const fixture={rank:1,cause:'DO_NOT_REPEAT_CAUSE',evidence:'DO_NOT_REPEAT_EVIDENCE',functions:[{function_name:'measure',running_time:3.25,total_time:5.5}],blockers:[{thread_name:'worker',cost:8,running_time:2,runnable_time:6}],io_file:[{path:'/config.xml',count:3}],high_load_threads:[{thread_name:'reclaim',cpu_load:4.5}]};
const hidden={esc:v=>String(v),displayNumber:v=>Number(v).toFixed(2),frameDisplayName:()=> 'frame-1'};
vm.createContext(hidden);vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=false;'+functions,hidden);
assert.equal(hidden.compactCauseEvidence(fixture,false),'');

// The renderer is retained and can be restored by changing the one feature flag.
const context={esc:v=>String(v),causeTitle:v=>v,displayNumber:v=>Number(v).toFixed(2),frameDisplayName:()=> 'frame-1'};
vm.createContext(context);vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=true;'+functions,context);
const html=context.compactCauseEvidence(fixture,false);
const unavailable=context.compactCauseEvidence({high_load_threads:[
  {thread_name:'sysevent_store',running_time:11.33,equivalent_running_status:'unavailable'},
  {thread_name:'TurboNet',running_time:4.759,cpu_load:3.612689,equivalent_running_status:'complete'},
  {thread_name:'old-report',running_time:1},
  {thread_name:'partial',cpu_load:2,equivalent_running_status:'partial'}]},false);
for(const text of ['11.33 ms','3.61 ms','无法计算（运行区间缺少频率数据）',
  '未记录（需使用新版分析重新生成）','2.00 ms（频率覆盖不完整，缺失段未折算）'])assert(unavailable.includes(text));
assert.equal(context.equivalentRunningText({cpu_load:0}),'0.00 ms');
assert(!context.equivalentRunningText({cpu_load:NaN}).includes('NaN'));
const lockHtml=context.compactCauseEvidence(null,false,{lock_events:[
  {lock_kind:'art_runtime_lock',lock_name:'InternTable lock',owner_tid:28600,start_ns:0,end_ns:30000},
  {lock_kind:'art_runtime_lock',lock_name:'InternTable lock',owner_tid:28600,start_ns:50000,end_ns:90000}]});
assert(lockHtml.includes('累计等待时长')&&lockHtml.includes('查看 2 个片段'));
assert(lockHtml.includes('0.07 ms（墙钟并集）'));
assert.equal((lockHtml.match(/<tbody><tr>/g)||[]).length,1);
assert(!html.includes('DO_NOT_REPEAT'));
for(const value of ['measure','3.25 ms','5.50 ms','worker','8.00 ms','6.00 ms','/config.xml','reclaim','4.50 ms'])assert(html.includes(value));
assert(html.includes('关键证据'));
assert(!html.includes('分析项'));
assert.equal(context.compactCauseEvidence({cause:'only text',evidence:'no data'},false),'');
const readyEpisodes=Array.from({length:5},(_,i)=>{
  const peer={thread_id:100+i,thread_name:'dispatch-'+i,process_id:99,process_name:'app',
    cpu:2,priority:80,start_us:1000*i,end_us:1000*i+100*(i+1),source_line:300+i};
  return {thread_id:10,priority:120,scope:'last_cpu',source_line:300+i,direct:peer,
    competitors:[{...peer,thread_id:200+i,thread_name:'other-'+i,source_line:400+i,
      start_us:peer.end_us,end_us:peer.start_us+600}]};
});
const readyHtml=context.compactCauseEvidence(null,false,{ready_threads:readyEpisodes});
const visible=readyHtml.replace(/<details class="ready-more">[\s\S]*?<\/table><\/div><\/details>/g,'');
assert.equal((readyHtml.match(/class="ready-more"/g)||[]).length,2);
for(let i=0;i<5;i++){
  assert.equal(visible.includes('dispatch-'+i),i>=2);
  assert.equal(visible.includes('other-'+i),i<3);
  for(const name of ['dispatch-','other-'])assert(readyHtml.includes(name+i));
}
assert(readyHtml.includes('上次运行核')&&readyHtml.includes('切入记录 #304'));
const noDirect=context.compactCauseEvidence(null,true,{target_ready_threads:[{thread_id:1,priority:7}],
  baseline_ready_threads:readyEpisodes});
assert(noDirect.includes('目标帧 直接抢占线程（0）')&&noDirect.includes('未观测到直接抢占'));
assert(noDirect.includes('基线帧 竞争线程（5）'));
const comparison=context.compactCauseEvidence({comparison_tables:[{title:'函数',rows:[{name:'measure',metric:'total_time',unit:'ms',target:21,baseline:6,delta:15}]}]},true);
for(const value of ['函数对比','measure','21.00','6.00','15.00'])assert(comparison.includes(value));
assert(comparison.includes('<th>目标</th><th>基线</th><th>差值（目标−基线）</th>'));
assert(comparison.includes('<td>21.000</td><td>6.000</td><td>+15.000</td>'));
const many=Array.from({length:8},(_,i)=>({file:'wait-'+i,name:'row-'+i,metric:'count',count:i+1}));
const capped=context.compactCauseEvidence({comparison_tables:[{title:'差异',rows:many}]},true,{io_objects:many});
assert.deepEqual([...capped.matchAll(/<tbody>(.*?)<\/tbody>/gs)].map(m=>(m[1].match(/<tr>/g)||[]).length),[5,5]);
assert.equal(many.length,8);
const ioDiff=context.compactCauseEvidence(null,true,{
  target_io_objects:[{file:'/wait-target',count:2}],baseline_io_objects:[{file:'/wait-base',count:1}],
  target_io_details:[{role:'main',waits:3,overlapping_files:['/target']}],
  baseline_io_details:[{role:'main',waits:2,overlapping_files:['/base']}]
});
assert(!ioDiff.includes('/target')&&!ioDiff.includes('/base'));
assert(ioDiff.includes('/wait-target')&&!ioDiff.includes('/wait-base'));
assert(ioDiff.includes('<td>请求次数</td><td>2</td><td>0</td><td>+2</td>'));
assert(ioDiff.includes('<td>3</td><td>2</td><td>+1</td>'));
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
const file=(file,count,ms)=>({file,count,impact_duration_ns:ms*1e6});
const topFiles=[file('sixth',1,90),file('shared',3,5),file('added',5,9),file('third',4,3),
  file('fourth',3,4),file('fifth',2,1),file('shared',3,3)];
const baseFiles=[...Array.from({length:6},(_,i)=>file('base-only-'+i,10,10)),file('shared',2,6),file('shared',1,4)];
const ioPair={baseline_match:{matched:true},target:{
  frame_attribution:{duration_us:120000,totals_us:{io:115000},breakdown_us:{io:{long_io:115000}},io_objects:topFiles},
  frame_attribution_difference:{status:'measured',duration_us:45000,totals_us:{io:45000},breakdown_us:{io:{long_io:45000}},
    io_changes:[{target:{role:'main',waits:3},baseline:{role:'main',waits:2},role:'main'}]}},
  baseline:{frame_information:{frame_attribution:{totals_us:{io:70000},io_objects:baseFiles}}}};
const original=JSON.stringify(ioPair);
const [ioRow]=context.displayedFrameRows(ioPair);
const table=context.compactCauseEvidence(null,true,ioRow);
assert.deepEqual([...table.matchAll(/rowspan="2">([^<]+)/g)].map(m=>m[1]),['shared','added','third','fourth','fifth']);
assert(!table.includes('base-only')&&!table.includes('sixth'));
assert(table.includes('<td>6</td><td>3</td><td>+3</td>'));
assert(table.includes('<td>8.000</td><td>10.000</td><td>-2.000</td>'));
assert(table.includes('<td>9.000</td><td>0.000</td><td>+9.000</td>'));
assert(table.includes('<td>等待次数</td><td>3</td><td>2</td><td>+1</td>'));
assert.equal(JSON.stringify(ioPair),original);
assert.equal(context.compactCauseEvidence(null,true,{target_io_objects:baseFiles,baseline_io_objects:topFiles},true)
  .split('IO 文件对比')[1],table.split('IO 文件对比')[1]);
const [newIo]=context.displayedFrameRows({target:{...ioPair.target,frame_attribution_difference:{status:'new_frame'}}});
assert(context.compactCauseEvidence(null,false,newIo).includes('<td>8.000</td><td>0.000</td><td>+8.000</td>'));
const cards=context.analysisResultList(
  [{root_cause_id:'CAUSE-A',root_cause:'A问题',evidence:'A结论'},{root_cause_id:'CAUSE-B',root_cause:'B问题',evidence:'B结论'}],
  '单帧分析',
  [{root_cause_id:'CAUSE-B',rank:2,io_file:[{path:'/b.file',count:2}]},{root_cause_id:'CAUSE-A',rank:1,io_file:[{path:'/a.file',count:1}]}],
  false
);
assert(cards.indexOf('A问题')<cards.indexOf('/a.file'));
assert(cards.indexOf('/a.file')<cards.indexOf('B问题'));
assert(cards.indexOf('B问题')<cards.indexOf('/b.file'));
const lockCause={root_cause:'Java锁竞争',lock_events:[{lock_kind:'art_runtime_lock',lock_name:'InternTable lock',owner_tid:42,owner_thread_name:'worker',start_ns:0,end_ns:2e6}]};
const lockOnly=context.compactCauseEvidence(null,false,lockCause);
assert(lockOnly.includes('root-cause-evidence-table'));
assert(lockOnly.includes('horizontal-evidence-table'));
assert(lockOnly.includes('InternTable lock')&&lockOnly.includes('worker')&&lockOnly.includes('2.00 ms'));
const combined=context.analysisResultList([lockCause],'单帧分析',[fixture],false);
assert.equal((combined.match(/root-cause-evidence-label/g)||[]).length,1);
assert(combined.includes('InternTable lock')&&combined.includes('measure'));
const internalPolicy=context.analysisResultList([{root_cause:'test',scheduler_state_analysis:{selected_states:['sleep'],shares:{sleep:.87}}}],'test',[],false);
assert(!internalPolicy.includes('TOP1')&&!internalPolicy.includes('按调度状态占比分析'));
const ioCause={root_cause:'主线程IO阻塞',state_hypothesis:{io_detail:{file:'dev 123:456 ino 0x123',count:2,
  impact_duration_ns:94e6,other_files:[{file:'dev 123:789 ino 0x456',count:1,impact_duration_ns:48e6}]}}};
const ioHtml=context.compactCauseEvidence(null,false,ioCause);
for(const value of ['dev 123:456 ino 0x123','dev 123:789 ino 0x456','94.00 ms','48.00 ms','折算影响时长'])assert(ioHtml.includes(value));
assert(!ioHtml.includes('其他IO文件'));
const merged=context.analysisResultList([{root_cause_id:'gc_pause',root_cause:'GC暂停',root_cause_scope:'frame_thread',
  merged_explanations:[{root_cause_scope:'blocking_dependency',root_cause_thread_id:42,evidence:'Worker GC等待',impact_duration_ms:4}]}],
  '单帧分析',[{root_cause_id:'gc_pause',root_cause_scope:'blocking_dependency',functions:[{function_name:'WaitForGc',running_time:1}]}],false);
assert.equal((merged.match(/analysis-result-root/g)||[]).length,1);
for(const value of ['其他来源的证据','上游阻塞线程','TID 42','Worker GC等待','WaitForGc'])assert(merged.includes(value));
const frameBody=source.slice(source.indexOf('  function frameCard('),source.indexOf('  function renderFrames('));
assert(!frameBody.includes('frameKeyEvidence(i)'));
console.log('frame key evidence: hidden by feature flag; retained renderer verified');
