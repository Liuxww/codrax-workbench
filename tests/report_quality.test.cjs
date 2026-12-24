const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={esc:v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'),
  displayNumber:v=>Number(v).toFixed(2),causeTitle:String,frameDisplayName:()=> 'frame',items:[]};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('// BEGIN SHARED FRAME PROJECTION'),source.indexOf('// END SHARED FRAME PROJECTION')),context);
vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=true;'+source.slice(
  source.indexOf('  function groupLockEvents('),source.indexOf('  function functionNameFromFrameKey(')),context);
const rows=Array.from({length:9},(_,i)=>({root_cause:'cause '+i,evidence:'summary'}));
rows[0].evidence_details='<script>full investigation</script>';
const markup=context.analysisResultList(rows,'分析结论',[],false);
assert.equal((markup.match(/class="analysis-result-item"/g)||[]).length,5);
assert(markup.includes('<summary>完整调查记录</summary>'));
assert(markup.includes('&lt;script&gt;')&&!markup.includes('<script>'));
assert(!markup.includes('cause 5'));
const io={io_detail:{file:null},state_hypothesis:{sleep_detail:{root_cause:{io_detail:{
  dev:'8:0',ino_text:'0xffffffffffffffff',count:2,impact_duration_ns:8e6}}}},
  merged_explanations:[{io_objects:[{file:'/data/config.db',count:1,thread_id:20,thread_name:'<worker>'}]}]};
const before=JSON.stringify(io),html=context.compactCauseEvidence(null,false,io);
assert(html.includes('dev 8:0 ino 0xffffffffffffffff'));
assert(html.includes('/data/config.db')&&html.includes('8.00 ms'));
assert(html.includes('&lt;worker&gt;（TID 20）')&&!html.includes('<worker>'));
assert.equal(JSON.stringify(io),before);
const placement={cpu:5,next_info:{allowed_cpus:[0,1,2,3,4,5,6,7]},allowed_higher_capacity_cpus:[6,7],
  occupied_cpus:[{cpu:6,thread_id:90,thread_name:'<render>'},{cpu:7,thread_id:91}]};
const busy={root_cause:'高算力核被占用',root_cause_id:'cpu_higher_capacity_occupied',
  evidence:'实测重叠 4.73 ms。',evidence_details:'原始记录 <raw>',
  investigation_detail:{placements:[placement,placement,
    {...placement,occupied_cpus:[placement.occupied_cpus[0],{cpu:7,thread_id:92,thread_name:'<render>'}]},
    {...placement,cpu:4,next_info:{allowed_cpus:[0,1,2,4,6,7]}}],
    placements_truncated:true,topology_basis:'trace_observed_frequency_estimate'}};
const render=cause=>context.analysisResultList([cause],'单帧分析',[],false);
const saved=JSON.stringify(busy),schedule=render(busy);
assert.equal(JSON.stringify(busy),saved);
assert.match(schedule,/实测重叠 4.73 ms。/);
assert.match(schedule,/部分调度样例.*实际运行 CPU 4、5/);
assert.match(schedule,/按本 Trace 观测频率估算/);
assert.match(schedule,/全部已确认区间/);
const table=schedule.match(/<tbody>(.*?)<\/tbody>/s)[1];
const groups=table.match(/<tr>.*?<\/tr>/gs);
assert.equal(groups.length,2);
assert.match(groups[0],/CPU 5.*CPU 0–7.*CPU 6、7/s);
assert.doesNotMatch(schedule,/TID 90|TID 91|TID 92/);
assert.match(schedule,/未记录完整占用时长/);
const ranked=render({...busy,investigation_parent:{family:'wakeup_dependency',worker_tid:15,worker_name:'<worker>',waiting_thread_id:18},
  investigation_detail:{...busy.investigation_detail,top_occupants_by_cpu:[{cpu:6,threads:[
    {thread_id:99,thread_name:'<late>',occupied_ns:3265000},{thread_id:90,occupied_ns:250000}]}]}});
assert.match(ranked,/依赖线程 &lt;worker&gt; TID 15.*等待方 TID 18/s);
assert.match(ranked,/前三名.*CPU 6.*&lt;late&gt;.*TID 99.*3.265 ms.*TID 90.*0.250 ms/s);
assert.doesNotMatch(ranked,/TID 92|<late>/);
assert.match(groups[1],/CPU 4.*CPU 0–2、4、6、7/s);
assert.doesNotMatch(groups[1],/TID 92/);
assert.doesNotMatch(schedule,/<render>|<raw>/);
assert.doesNotMatch(schedule,/原始记录/);
const idle={root_cause:'未迁大核',root_cause_id:'cpu_not_migrated_to_higher_capacity',
  investigation_detail:{placements:[{...placement,occupied_cpus:undefined,idle_cpu:{cpu:7}}]}};
const idleHtml=render(idle);
assert.match(idleHtml,/实际运行 CPU 5.*CPU 7 空闲/);
assert.match(idleHtml,/高算力候选.*空闲核.*CPU 6、7.*CPU 7/s);
assert.doesNotMatch(idleHtml,/TID|CPU 6 空闲|部分调度样例|完整调查记录/);
for(const old of [{...busy,investigation_detail:undefined},{...busy,root_cause_id:'other'}]){
  assert.match(render(old),/<summary>完整调查记录<\/summary>/);
  assert.doesNotMatch(render(old),/调度样例/);
}
console.log('Five-item cap, folded evidence, nested IO identities and escaping: passed');
