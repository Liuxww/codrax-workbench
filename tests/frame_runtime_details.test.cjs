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
const sparseDelta=ctx.frameAttributionRows({targetDurationUs:153097,
  targetLedger:{sparse_work:{main:{root_cause_id:'unknown_cpu_execution',coverage_ratio:2387/151483}}},
  frame_attribution_difference:{status:'measured',duration_us:29889,totals_us:{load:41569},
    breakdown_us:{load:{main:41569}},function_changes:[{role:'main',name:'lcom',delta_us:-17131,target_us:2483,baseline_us:19614}]}
},true);
assert.equal(sparseDelta[0].impact_us,58700);
assert.match(sparseDelta[0].evidence,/净变化 \+41\.569 ms.*已标记函数合计变化 -17\.131 ms.*无法定位到具体函数.*1\.58%/);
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
for(const [id,label] of [['gc_execution','高负载·GC'],['shader_compile','高负载·Shader编译'],
  ['shader_cache_miss','高负载·Shader缓存未命中（Cache Miss）'],['shader_cache_cpu','高负载·Shader缓存处理（命中情况未知）']]){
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
worker.work_specialty='gc_execution';
const blocked=ctx.frameAttributionRows({frame_attribution:{duration_us:8000,totals_us:{sleep:8000},
  breakdown_us:{sleep:{blocker_load:8000}},wait_rows:{sleep:[worker]}}});
assert.equal(blocked[0].root_cause,'同步等待·UI被Binder PID100阻塞，GC高负载');
const member={name:'Lcom/a;',calls:3,load_us:8000,running_us:8200};
const groupedWorker={...worker,work_specialty:'lcom',work_label:'lcom',
  functions:[{name:'lcom',load_members:[member]}],
  other_functions:[{function_name:'lcom',cnt:3,cpu_load:8,running_time:8.2}]};
const workerLedger={duration_us:8000,totals_us:{sleep:8000},breakdown_us:{sleep:{blocker_load:8000}}};
const wSingle=ctx.frameAttributionRows({frame_attribution:{...workerLedger,wait_rows:{sleep:[groupedWorker]}}});
assert.equal(wSingle[0].root_cause,'同步等待·UI被Binder PID100阻塞，lcom高负载');
assert.match(render(wSingle),/lcom 负载明细.*Lcom\/a;/s);
const wDelta=ctx.frameAttributionRows({frame_attribution_difference:{...workerLedger,status:'measured',
  wait_rows:{sleep:[{...groupedWorker,target_us:9000,baseline_us:1000,
    function_changes:[{name:'lcom',target_load_members:[member],baseline_load_members:[{...member,name:'Lcom/b;'}]}]}]}}},true);
assert.match(ctx.analysisResultList(wDelta,'对比',[],true),/目标帧 lcom 负载明细.*Lcom\/a;.*基线帧 lcom 负载明细.*Lcom\/b;/s);
const many=n=>Array.from({length:n},(_,i)=>({...member,name:'point-'+i,load_us:i}));
const largeGroups=ctx.frameAttributionRows({frame_attribution_difference:{...workerLedger,status:'measured',
  wait_rows:{sleep:[{...groupedWorker,target_us:9000,baseline_us:1000,
    function_changes:[{name:'lcom',target_load_members:many(279),baseline_load_members:many(148)},
                      {name:'lx',target_load_members:many(56)}]}]}}},true);
const expanded=ctx.analysisResultList(largeGroups,'对比',[],true);
assert.equal(expanded.match(/<summary>负载明细/g).length,1);
assert.match(expanded,/目标帧 lcom 负载明细（279 项）.*point-278.*point-274.*其余 274 项.*point-273.*基线帧 lcom 负载明细（148 项）.*其余 143 项.*目标帧 lx 负载明细（56 项）.*其余 51 项/s);
assert.equal(expanded.match(/<td>point-/g).length,483);
assert.equal(expanded.replace(/<details><summary>其余 .*?<\/details>/gs,'').match(/<td>point-/g).length,15);
const grouped={...fn,name:'graphics_api_work',specialty:'graphics_api_work',execution_call_indices:[11,13,17],
  execution_windows_us:[[0,5000],[5000,6500],[6500,8000]],execution_member_names:['glFinish','glFlush','glDrawArrays'],
  load_members:['glFinish','glFlush','glDrawArrays'].map((name,i)=>({name,calls:1,load_us:i?1500:5000,running_us:i?1500:5000})),
  load_parts:[{name:'glFinish',load_us:5000,load_label:'glFinish',calls:1},
    {name:'graphics_api_work',load_us:3000,load_label:'其他图形接口',remaining_members:['glFlush','glDrawArrays'],calls:2}]};
const groupedRows=ctx.frameAttributionRows({frame_attribution:{...ledger,functions:[grouped]}});
assert.equal(groupedRows.length,2);
assert.equal(groupedRows[0].traceBinding.fn.execution_call_indices.join(','),'11');
assert.equal(groupedRows[1].traceBinding.fn.execution_call_indices.join(','),'13,17');
assert.equal(groupedRows[1].traceBinding.fn.execution_windows_us[0][0],5000);
assert.match(render([groupedRows[1]]),/负载明细（2 项）.*glFlush.*glDrawArrays/s);
assert(!render([groupedRows[1]]).includes('glFinish'));
const uploads=[{name:'glTexImage2D(2) 128x64',label:'glTexImage2D',call_details:[[30,101,2500,2000]]},
  {name:'texture upload(1) 64x64',label:'texture upload',call_details:[[10,101,3500,3000],[50,101,3000,3000]]}];
const upload={...fn,name:'texture_upload',load_label:'纹理上传',calls:3,load_members:uploads};
const uploadRows=ctx.frameAttributionRows({frame_attribution:{...ledger,functions:[upload]}});
assert.equal(uploadRows.length,1);
assert.equal(uploadRows[0].root_cause,'高负载·纹理上传');
const uploadHtml=render(uploadRows);
assert.match(uploadHtml,/接口及原始点位.*texture upload<br>.*glTexImage2D<br>.*glTexImage2D\(2\) 128x64/s);
assert(!uploadHtml.includes('高负载·glTexImage2D'));
assert.match(uploadHtml,/关键证据.*逐次调用（3 次）.*尺寸（宽 × 高）.*64 × 64.*3\.500.*3\.000.*128 × 64.*2\.500.*2\.000.*64 × 64/s);
assert.equal(uploadHtml.match(/<td>64 × 64<\/td>/g).length,2);
const repeated=[
  ...Array.from({length:6},(_,i)=>({name:'api-'+i+'(arg)',label:'api-'+i,call_details:[[10+i,201,100+i,10+i]]})),
  ...[201,202].map(tid=>({name:'upload '+tid+'x64',label:'upload',call_details:
    Array.from({length:174},(_,i)=>[100+i,tid,20,10])}))
];
const workerCalls=ctx.frameAttributionRows({frame_attribution:{...workerLedger,wait_rows:{sleep:[{
  ...worker,work_specialty:'texture_upload',work_label:'纹理上传',
  functions:[{...upload,calls:354,load_members:repeated}]}]}}});
assert.match(workerCalls[0].root_cause,/被Binder PID100阻塞，纹理上传高负载/);
const callHtml=render(workerCalls);
const [summary,details]=callHtml.split('<details><summary>查看全部 354 次调用</summary>');
assert.equal(summary.match(/<tbody>(.*?)<\/tbody>/s)[1].match(/<tr>/g).length,5);
assert.match(summary,/调用汇总（354 次）.*<td>upload<\/td><td>348<\/td><td>6\.960<\/td><td>3\.480<\/td>.*api-5.*api-4.*api-3.*<td>其他 3 个接口<\/td><td>3<\/td><td>0\.303<\/td><td>0\.033<\/td>/s);
assert.equal(details.match(/<tbody>(.*?)<\/tbody>/s)[1].match(/<tr>/g).length,354);
assert.match(details,/api-0\(arg\).*api-5\(arg\).*201 × 64.*202 × 64/s);
const sides=ctx.compactCauseEvidence(null,true,{traceBinding:{workerFn:{
  target_load_members:repeated.slice(6),baseline_load_members:repeated.slice(0,5)}}});
assert.match(sides,/目标帧 调用汇总（348 次）.*查看全部 348 次调用.*基线帧 逐次调用（5 次）/s);
assert.equal(sides.match(/<summary>/g).length,1);
const missingSize=render(ctx.frameAttributionRows({frame_attribution:{...ledger,functions:[{
  ...upload,load_label:'图片解码',load_members:[{...uploads[0],label:'doDecode',name:'doDecode(<unavailable> 0x1234)'}]}]}}));
assert.match(missingSize,/doDecode\(&lt;unavailable&gt; 0x1234\)/);
assert(!missingSize.includes('尺寸（宽 × 高）'));
const uploadDiff=ctx.frameAttributionRows({frame_attribution_difference:{...ledger,status:'measured',
  function_changes:[{...upload,load_members:undefined,target_load_members:uploads,baseline_load_members:[uploads[0]],
    target_us:8000,baseline_us:2000,delta_us:6000}]}},true);
assert.match(ctx.analysisResultList(uploadDiff,'对比',[],true),/目标帧 逐次调用（3 次）.*基线帧 逐次调用（1 次）/s);
// Explicit evidence keys are presentation-only. Equal dimensions can span
// several marker names, while different interface codes remain separate.
const observed=(name,object,n,load)=>({name,label:'transact',evidence_object:object,
  calls:n,running_us:load*n,load_us:load*n,call_details:Array.from({length:n},(_,i)=>[i,101,load,load])});
const markerRows=[observed('Texture upload(2) 64x64','64 × 64',2,1000),
  observed('Texture upload(4) 64x64','64 × 64',3,2000),
  observed('Texture upload(4) 16x16','16 × 16',1,300)];
const objectSummary=ctx.compactCauseEvidence(null,false,{traceBinding:{fn:{load_members:markerRows}}});
assert.match(objectSummary,/证据对象或原始点位.*64 × 64<\/td><td>5<\/td><td>8\.000<\/td><td>8\.000.*16 × 16.*查看全部 6 次调用.*Texture upload\(2\).*Texture upload\(4\)/s);
const ipcRows=[observed('transact[app.IFoo:5]','接口 / 事务码 app.IFoo:5',3,1000),
  observed('transact[app.IFoo:6]','接口 / 事务码 app.IFoo:6',2,1000),observed('transact[1/1]',undefined,1,10)];
const ipcSummary=ctx.compactCauseEvidence(null,true,{traceBinding:{workerFn:{target_load_members:ipcRows,
  baseline_object_members:[observed('JIT compiling <init>','方法 <init>',1,10)]}}});
assert.match(ipcSummary,/目标帧 调用汇总.*app.IFoo:5.*app.IFoo:6.*transact\[1\/1\].*查看全部 6 次调用.*基线帧 逐次调用.*方法 &lt;init&gt;/s);
assert(!ipcSummary.includes('方法 <init>'));
const contextWait=ctx.compactCauseEvidence(null,true,{traceBinding:{worker:{
  target_wait_objects:[{name:'transact[app.IFoo:5]',calls:2,evidence_object:'接口 / 事务码 app.IFoo:5'}],
  baseline_wait_objects:[{name:'WaitForGcToComplete',calls:1}]}}});
assert.match(contextWait,/目标帧 等待上下文.*app.IFoo:5.*基线帧 等待上下文.*WaitForGcToComplete/s);
const partial=ctx.compactCauseEvidence(null,false,{traceBinding:{fn:{
  load_members:[{name:'Measure',calls:3,running_us:6000,load_us:5000}],
  object_members:[{...observed('H:Measure[Row]','Row · 节点 8',2,1500),parent_member:'Measure'}]}}});
assert.match(partial,/Row · 节点 8.*2<\/td><td>3\.000.*Measure<\/td><td>1<\/td><td>3\.000<\/td><td>2\.000/s);
const newItem={target:{frame_attribution:{...ledger,functions:[{...fn,name:'lcom',load_label:'lcom'}]},
  frame_attribution_difference:{status:'new_frame'}},baseline_match:{matched:false}};
assert.equal(ctx.displayedFrameRows(newItem)[0].root_cause,'高负载·新增lcom');
