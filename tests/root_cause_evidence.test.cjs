const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context={};vm.createContext(context);
vm.runInContext(fs.readFileSync('static/root_cause_evidence.js','utf8'),context);
const ui=context.CodraxRootCauseEvidence;
const sample={observation_id:'o1',frame_key:'o1',label:'76795',app_name:'test',source_id:'s1',
  objects:[{kind:'阻塞线程',name:'<img src=x onerror="bad()">',thread_id:72}],
  causes:[{title:'Original',status:'supported',mechanism:'sleep_dependency',impact_duration_ns:26209000,evidence:'saved proof'},
    {title:'Additional',status:'supported',mechanism:'function_load',impact_duration_ns:null,evidence:'extra proof'}],
  checks:[{title:'IO',status:'refuted',status_label:'有反证',reason:'完整检查'},
    {title:'Lock',status:'not_applicable',status_label:'不适用',reason:'前提不满足'},
    {title:'CPU',status:'unassessed',status_label:'未检查',reason:'尚未执行',reason_code:'mechanism_not_checked',next_step:'继续检查'}],
  gaps:[{reason:'调度状态覆盖不完整',reason_code:'scheduler_coverage_incomplete',next_step:'核对覆盖'}]};
const markup=ui.sampleMarkup(sample);
assert(markup.includes('26.21 ms'));
assert(markup.includes('有反证')&&markup.includes('不适用')&&markup.includes('未检查'));
assert(!markup.includes('mechanism_not_checked')&&!markup.includes('scheduler_coverage_incomplete'));
assert(!markup.includes('检查原因代码'));
assert(markup.includes('原首条结论')&&markup.includes('追加解释'));
assert(markup.indexOf('Original')<markup.indexOf('Additional'));
assert(markup.includes('data-sce-frame="o1"'));
assert(markup.includes('&lt;img')&&!markup.includes('<img'));
assert(!markup.includes('最可能')&&!markup.includes('已排除所有'));
assert(!markup.includes('work-measurement-comparison'));
assert(!markup.includes('双侧工作测量'));
const absent=ui.summaryMarkup({});assert(absent.includes('未记录')&&!absent.includes('>0<'));
const counts=ui.summaryMarkup({analyzed:2,explained_union_frames:0,unexplained_frames:7,overlap_frames:0,
  coverage_status:'partial',signature_catalogue_complete:false});
assert(counts.includes('已分析Trace数')&&counts.includes('通过验证的目标观测'));
assert(counts.includes('未获完整验证的目标观测')&&counts.includes('多原因重叠观测'));
assert(counts.includes('不等于没有逐帧支持结论')&&!counts.includes('全量验证'));
assert(counts.includes('<strong>2</strong>')&&counts.includes('<strong>7</strong>'));
const row=ui.caseMarkup({id:'g',title:'原因待确认',status:'insufficient',sample_ids:['o1'],member_count:1}, {samples:{o1:sample}});
assert(row.includes('当前证据尚未明确原因'));
assert(!row.includes('原因待确认'));
const nullSample=ui.sampleMarkup({observation_id:'o2',checks:[],causes:[]});
assert(nullSample.includes('暂无机制检查记录'));
assert(!nullSample.includes('证据支持</span>'));
console.log('root cause evidence: saved statuses, scoped objects, escaping, unknown and drilldown passed');

const scoped={...sample,dependencies:[{thread_id:72,thread_name:'SavedWorker',status:'supported',
  nested_mechanism:'native_updated_mechanism',nested_status:'supported',contribution_ns:26209000,
  sleep_segment_count:31,scope:{basis:'saved_check_scope',source_id:'s1',thread_id:72,start_ns:100,end_ns:300},
  coverage:{complete:true,requested_ns:32852000,known_ns:32852000,unknown_ns:0},
  states_ns:{runnable:26209000,running:6643000},function_count:0}],
  checks:[],gaps:[
    {mechanism:'lock_contention',status:'insufficient',reason_code:'scheduler_coverage_incomplete',
     reason:'调度状态覆盖不完整',next_step:'check1',scope:{basis:'observation_scope',source_id:'s1',thread_id:11,start_ns:0,end_ns:400}},
    {mechanism:'sleep_dependency',status:'insufficient',reason_code:'scheduler_coverage_incomplete',
     reason:'调度状态覆盖不完整',next_step:'check2',scope:{basis:'saved_check_scope',source_id:'s1',thread_id:72,start_ns:100,end_ns:300}},
    {mechanism:'sleep_dependency',status:'insufficient',reason_code:'scheduler_coverage_incomplete',
     reason:'调度状态覆盖不完整',next_step:'check3',scope:{basis:'saved_check_scope',source_id:'s2',thread_id:72,start_ns:100,end_ns:300}}]};
const scopedMarkup=ui.sampleMarkup(scoped);
assert(!scopedMarkup.includes('native_updated_mechanism')&&!scopedMarkup.includes('priority_inversion'));
assert(scopedMarkup.includes('31 段 Sleep')&&scopedMarkup.includes('调度覆盖完整'));
assert(scopedMarkup.includes('未知 0.00 ms')&&scopedMarkup.includes('暂无函数点位'));
assert(scopedMarkup.includes('check1')&&scopedMarkup.includes('check2')&&scopedMarkup.includes('check3'));
assert(scopedMarkup.includes('原观测范围（未提供独立子区间）'));
assert(scopedMarkup.includes('当前Trace')&&scopedMarkup.includes('Trace 2'));
assert(scopedMarkup.indexOf('Original')<scopedMarkup.indexOf('其余机制检查与缺口'));
assert(scopedMarkup.includes('调度状态覆盖不完整'));
const duplicated=ui.sampleMarkup({...scoped,gaps:[scoped.gaps[0],scoped.gaps[0]]});
assert.equal((duplicated.match(/check1/g)||[]).length,1);
// Mount through the actual page entry, not just an isolated formatter.
const host={innerHTML:''},summary={innerHTML:''},count={textContent:''};
const document={getElementById:id=>({rootEvidenceCases:host,rootEvidenceSummary:summary,rootEvidenceCount:count}[id]||null),
  querySelectorAll:()=>[]};
ui.mount(document,{schema:'root-cause-evidence/1',cases:[{id:'g',title:'saved group',sample_ids:['o1'],member_count:1}],samples:{o1:scoped}});
assert(host.innerHTML.includes('SavedWorker')&&host.innerHTML.includes('check3'));
assert(count.textContent.includes('1 个问题分组'));
const internal={...scoped,checks:[],gaps:[{mechanism:'native_missing_interface',reason_code:'validator_contract_missing',
  reason:'部分所需证据暂未取得',next_step:'只对这一范围保留未知。'}],
  responsibility:[{status:'native_validator_missing',gaps:{unsupported_rules:['private_interface_not_bound']}}]};
const publicMarkup=ui.sampleMarkup(internal);
for(const token of ['validator_contract_missing','native_missing_interface','native_validator_missing',
  'private_interface_not_bound','检查原因代码','source-s1'])assert(!publicMarkup.includes(token));
assert(publicMarkup.includes('部分所需证据暂未取得')&&publicMarkup.includes('Cookie')===false);
assert(publicMarkup.includes('Original')&&publicMarkup.includes('SavedWorker'));
console.log('root guidance: mechanism/source/scope separation, saved dependency facts and DOM mount passed');

// Exact application ownership, late cards and repeat mounting are independent of selectors.
const apps=[{dataset:{rootEvidenceApp:'reader / exact'},innerHTML:'',hidden:false},
 {dataset:{rootEvidenceApp:'reader'},innerHTML:'',hidden:false},
 {dataset:{rootEvidenceApp:'B'},innerHTML:'',hidden:false}];
const appData={schema:'root-cause-evidence/1',scope_views:{application:[
 {app_name:'reader / exact',label:'not the identity',sample_ids:['a','foreign'],sample_count:30},
 {app_name:'B',sample_ids:['b'],sample_count:2}]},samples:{
 a:{...sample,app_name:'reader / exact',label:'only-A'},
 b:{...sample,app_name:'B',label:'only-B'},foreign:{...sample,app_name:'B',label:'foreign'}}};
const original=JSON.stringify(appData),appDoc={querySelectorAll:()=>apps};
ui.mountApplications({querySelectorAll:()=>[]},appData); // script initializes before cards
ui.mountApplications(appDoc,appData);
assert(apps[0].innerHTML.includes('only-A')&&!apps[0].innerHTML.includes('foreign')&&!apps[0].innerHTML.includes('only-B'));
assert(apps[1].hidden&&apps[1].innerHTML==='');assert(apps[2].innerHTML.includes('only-B'));
const mounted=apps.map(x=>x.innerHTML);ui.mountApplications(appDoc,appData);
assert.deepEqual(apps.map(x=>x.innerHTML),mounted);assert.equal(JSON.stringify(appData),original);
assert(apps[0].innerHTML.includes('关联帧 30 个')&&apps[0].innerHTML.includes('only-A'));
console.log('application evidence: exact identity, no foreign sample, late/repeated mount passed');

const windowSummary=ui.summaryMarkup({analyzed:1,analyzed_window_count:3});
assert(windowSummary.includes('已分析Trace数')&&windowSummary.includes('已分析窗口数'));
assert(!ui.summaryMarkup({analyzed:1}).includes('已分析窗口数'));

const versionRow={id:'v1',title:'same-root',target_count:5,baseline_count:2,delta:3,target_observed_count:5,baseline_observed_count:2,
 applications:[{app_name:'A',target_count:5,baseline_count:2,delta:3}],operations:[]};
const versionMarkup=ui.overallMarkup({cases:[],version_comparison:{coverage:{baseline:{expected:2}},rows:[versionRow]}});
assert(versionMarkup.includes('版本对比')&&versionMarkup.includes('data-root-select="v1"'));
assert(versionMarkup.includes('增加 3')&&versionMarkup.includes('<th>基线丢帧</th>'));
const partialMarkup=ui.overallMarkup({cases:[],version_comparison:{coverage:{baseline:{expected:2}},rows:[{...versionRow,baseline_count:null,delta:null}]}});
assert(partialMarkup.includes('<td>5</td><td>2</td>')&&partialMarkup.includes('不可比较')&&!partialMarkup.includes('目标新增'));
assert(!partialMarkup.includes('≥')&&!partialMarkup.includes('>='));
for(const side of ['target','baseline']){
  for(const observed of [0,undefined]){
    const zeroRow={...versionRow,[side+'_count']:null,[side+'_observed_count']:observed,delta:null};
    const zeroMarkup=ui.overallMarkup({cases:[],version_comparison:{coverage:{baseline:{expected:2}},rows:[zeroRow]}});
    const cells=side==='target'?'<td>0</td><td>2</td>':'<td>5</td><td>0</td>';
    assert(zeroMarkup.includes(cells));
    assert(!zeroMarkup.includes('≥')&&!zeroMarkup.includes('未测量'));
    assert(zeroMarkup.includes('不可比较')&&!zeroMarkup.includes('目标新增'));
  }
}
assert(ui.rootDistribution({id:'v1',version_comparison:versionRow},'application').includes('<th>基线</th>'));
console.log('root version comparison: dual counts, exact selection, partial unknowns passed');

const manyVersions={cases:[],version_comparison:{coverage:{baseline:{expected:20}},rows:Array.from({length:12},(_,i)=>({...versionRow,id:'version-'+i,title:'root-'+i}))}};
assert.equal((ui.overallMarkup(manyVersions).match(/data-root-select=/g)||[]).length,5);
assert(ui.overallMarkup(manyVersions,1).includes('version-5'));
assert(!ui.overallMarkup(manyVersions,1).includes('data-root-select="version-0"'));
const unknownVersions=ui.overallMarkup({cases:[],version_comparison:{coverage:{target:{unclassified_observed:2},baseline:{expected:3,unclassified_observed:3}},rows:[]}});
assert(unknownVersions.includes('暂无可比较根因')&&unknownVersions.includes('目标 2 帧'));
console.log('root overview: independent five-row pages and all-unclassified state passed');

assert(ui.caseMarkup({id:'v1',title:'same-root',sample_ids:[],member_count:5,version_comparison:versionRow}, {samples:{}}).includes('<th>基线丢帧</th>'));
const localObject=ui.overallMarkup({cases:[],version_comparison:{coverage:{baseline:{expected:1}},rows:[{...versionRow,baseline_count:null,baseline_observed_count:0,delta:null,comparison_status:'unmatched_trace_local_object'}]}});
assert(localObject.includes('对象未对应')&&!localObject.includes('目标新增'));
console.log('root legacy detail and trace-local object correspondence states passed');
