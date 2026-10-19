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
assert(markup.includes('mechanism_not_checked')&&markup.includes('scheduler_coverage_incomplete'));
assert(markup.includes('原首条结论')&&markup.includes('追加解释'));
assert(markup.indexOf('Original')<markup.indexOf('Additional'));
assert(markup.includes('data-sce-frame="o1"'));
assert(markup.includes('&lt;img')&&!markup.includes('<img'));
assert(!markup.includes('最可能')&&!markup.includes('已排除所有'));
assert(!markup.includes('work-measurement-comparison'));
assert(!markup.includes('双侧工作测量'));
const absent=ui.summaryMarkup({});assert(absent.includes('未记录')&&!absent.includes('>0<'));
const row=ui.caseMarkup({id:'g',title:'原因待确认',status:'insufficient',sample_ids:['o1'],member_count:1}, {samples:{o1:sample}});
assert(row.includes('当前证据尚未明确原因'));
assert(!row.includes('原因待确认'));
const nullSample=ui.sampleMarkup({observation_id:'o2',checks:[],causes:[]});
assert(nullSample.includes('不能声称已排除其他机制'));
assert(!nullSample.includes('证据支持</span>'));
console.log('root cause evidence: saved statuses, scoped objects, escaping, unknown and drilldown passed');
