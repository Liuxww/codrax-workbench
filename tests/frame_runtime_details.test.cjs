const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const esc=v=>String(v??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const ctx={esc,causeTitle:v=>v,workerEvidence:()=>'',mergedConclusionDetails:()=>'',
  sourceCodeGuidance:()=>'',SHOW_FRAME_KEY_EVIDENCE:true,displayNumber:v=>Number(v).toFixed(2)};
vm.createContext(ctx);
vm.runInContext(source.slice(source.indexOf('  function groupLockEvents('),source.indexOf('  function mergedConclusionDetails(')),ctx);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),ctx);
vm.runInContext(source.slice(source.indexOf('  function analysisResultList('),source.indexOf('  const issueFramesByKey')),ctx);
const ledger={duration_us:8000,totals_us:{load:8000},breakdown_us:{load:{main:8000}}};
const fn={role:'main',name:'Work',calls:1,load_us:8000};
const item={component:'<Card>',calls:2,running_us:4200,load_us:3200};
const single=specialty=>ctx.frameAttributionRows({frame_attribution:{...ledger,functions:[
  {...fn,specialty,build_items:specialty==='harmony_custom_build'?[item]:undefined}]}});
const render=rows=>ctx.analysisResultList(rows,'单帧分析',[],false);
const html=render(single('harmony_custom_build'));
assert.match(html,/BuildItem TOP5.*?&lt;Card&gt;.*?4\.200.*?3\.200/s);
assert(!html.includes('<Card>'));
const build={...single('harmony_custom_build')[0],root_cause_id:'harmony_custom_build',io_objects:[{file:'/shared'}]};
const mixed=ctx.analysisResultList([build,{root_cause:'IO阻塞',io_objects:build.io_objects}],'单帧分析',
  [{root_cause_id:build.root_cause_id,io_file:[{path:'/unrelated'}]}],false);
assert.equal((mixed.match(/\/shared/g)||[]).length,1);
assert(!mixed.includes('/unrelated'));
assert.match(html,/关键证据.*root-cause-evidence-title">BuildItem TOP5.*class="horizontal-evidence-table"/s);
const pair=ctx.frameAttributionRows({frame_attribution_difference:{...ledger,status:'measured',
  function_changes:[{...fn,specialty:'harmony_custom_build',delta_us:8000,target_us:9000,baseline_us:1000,
    target_build_items:[item],baseline_build_items:[{component:'Base',calls:1,running_us:1000}]}]}},true);
assert.match(render(pair),/目标帧 BuildItem TOP5.*基线帧 BuildItem TOP5.*Base.*—/s);
const paired=ctx.analysisResultList([{...pair[0],target_io_objects:build.io_objects,baseline_io_objects:build.io_objects}],'对比',[],true);
assert(!paired.includes('/shared'));
assert.equal((paired.match(/root-cause-evidence-label/g)||[]).length,1);
assert.match(paired,/目标帧 BuildItem TOP5.*基线帧 BuildItem TOP5.*函数负载对比/s);
for(const [id,label] of [['gc_execution','GC·执行高负载'],['shader_compile','Shader·编译'],
  ['shader_cache_miss','Shader·缓存未命中（Cache Miss）'],['shader_cache_cpu','Shader·缓存处理（命中情况未知）']]){
  assert.equal(single(id)[0].root_cause,label);
  assert(!render(single(id)).includes('BuildItem TOP5'));
}
const worker={part:'blocker_load',worker_key:'Binder PID100',display_thread_name:'Binder PID100',
  thread_name:'binder:100_1',thread_id:201,waiter:'UI',impact_us:8000,episodes:2,
  members:[201,202].map((thread_id,i)=>({thread_id,thread_name:'binder:100_'+(i+1),impact_us:4000}))};
const rows=ctx.frameAttributionRows({frame_attribution:{duration_us:8000,totals_us:{sleep:8000},
  breakdown_us:{sleep:{blocker_load:8000}},wait_rows:{sleep:[worker]}}});
assert.match(rows[0].root_cause,/Binder PID100/);
assert.match(rows[0].evidence,/TID 201.*TID 202/);
