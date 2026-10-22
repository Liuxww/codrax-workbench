const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const context={};vm.createContext(context);
vm.runInContext(fs.readFileSync('static/root_cause_evidence.js','utf8'),context);
const ui=context.CodraxRootCauseEvidence;
const load={label:'frame1',category_member:true,app_name:'app-A',objects:[{kind:'函数',name:'SavedFunction'}],
 causes:[{title:'SavedFunction高负载',mechanism:'function_load',status:'supported',impact_duration_ns:12000000,evidence:'已保存函数事实'}],
 checks:[],dependencies:[]};
const category={id:'native-one',category_index:0,native_category:true,title:'SavedFunction高负载',
 mechanism:'function_load',status:'supported',member_count:2,source_count:2,sample_ids:['only-load'],
 application_distribution:[{app_name:'app-A',observation_count:1,source_count:1},{app_name:'app-B',observation_count:1,source_count:1}],
 contribution_union_ns:24000000,contribution_union_status:'saved_exact_intervals',
 proposals:[{title:'OnlyBoundAdvice',application:'app-A',presentation_note:'方案条件尚未全部确认，未实施修改，也未验证优化收益。',
 goal:'核对保存的负载点',benefit_verified:false,estimated_gain_ns:null}]};
const data={samples:{'only-load':load,'other':{...load,causes:[{title:'UnrelatedLockCause'}]}}};
const html=ui.caseMarkup(category,data);
for(const label of ['应用分布','问题现象','影响范围','操作分布','app-A','app-B','24.00 ms'])assert(html.includes(label));
assert(!html.includes('UnrelatedLockCause'));
assert(html.includes('当前类别对应原因')&&!html.includes('原首条结论'));
assert(!html.includes('逐机制检查与排除边界'));
assert(!html.includes('OnlyBoundAdvice')&&!html.includes('<h3>优化建议</h3>'));
assert(html.includes('跨应用出现不等于由同一处代码缺陷造成'));
const missing=ui.caseMarkup({...category,binding_incomplete:true,sample_ids:[],proposals:[],contribution_union_ns:null},data);
assert(missing.includes('部分保存证据暂未完整读取'));
assert(missing.includes('尚未单独完整量化')&&!missing.includes('0.00 ms'));
assert(!missing.includes('<h3>优化建议</h3>'));
const many={...category,application_distribution:Array.from({length:53},(_,i)=>({app_name:'app-'+i,observation_count:i+1,source_count:1}))};
const first=ui.categoryApplications(many),last=ui.categoryApplications(many,2);
assert.equal((first.match(/<tbody><tr>|<\/tr><tr>/g)||[]).length,20);
assert(first.includes('app-19')&&!first.includes('app-20'));
assert(last.includes('app-52')&&!last.includes('app-39'));
assert(first.includes('共 53 个应用')&&last.includes('第 3 / 3 页'));
// Actual mount keeps independent category table paging, with one handler after remount.
const listeners=new Set(),host={innerHTML:'',addEventListener:(_,fn)=>listeners.add(fn),removeEventListener:(_,fn)=>listeners.delete(fn)};
const summary={innerHTML:''},count={textContent:''};
const document={getElementById:id=>({rootEvidenceCases:host,rootEvidenceSummary:summary,rootEvidenceCount:count}[id]||null),querySelectorAll:()=>[]};
const mounted={schema:'root-cause-evidence/1',cases:[many],samples:data.samples};
ui.mount(document,mounted);ui.mount(document,mounted);assert.equal(listeners.size,1);
const container={dataset:{rootCategoryApps:'0'},innerHTML:''};
const button={disabled:false,dataset:{rootAppPage:'1'},closest:()=>container};
[...listeners][0]({target:{closest:()=>button}});
assert(container.innerHTML.includes('app-20')&&!container.innerHTML.includes('app-40'));
console.log('native categories: exact cause-only markup, conditional advice, units, legacy compatibility and bounded app pagination passed');
const windowSample={...load,window_ref:{window_id:'native-window',source_id:'A',input_row:2},frame_key:'window-2'};
const windowData={samples:{window:windowSample}};
const windowHtml=ui.caseMarkup({...category,observation_unit:'window',member_count:1,sample_ids:['window']},windowData);
assert(windowHtml.includes('关联窗口')&&windowHtml.includes('查看窗口'));
assert(windowHtml.includes('该窗口的已保存取证')&&!windowHtml.includes('未记录逐帧配对'));
const outcome=ui.caseMarkup({native_window_outcome:true,title:'已保存独立提交',status:'supported',causal_claim:false,
    observation_unit:'window',sample_ids:['window']},windowData);
assert(outcome.includes('1 个窗口')&&outcome.includes('窗口观测'));
assert(!outcome.includes('应用分布')&&!outcome.includes('优化建议'));
console.log('window directory: window units, exact card navigation, saved noncausal outcome retained');

const distribution={id:'root-ops',operation_distribution:Array.from({length:12},(_,i)=>({app_name:'app',test_case_name:'case',operation_index:i,operation_name:'op-'+i,observation_count:12-i,source_count:1}))};
const operationTable=ui.rootDistribution(distribution,'operation');
assert(!operationTable.includes('Trace来源'));
assert.equal((operationTable.match(/<th>/g)||[]).length,4);
assert.equal((operationTable.match(/<td>/g)||[]).length,20);
assert(ui.rootDistribution(category,'application').includes('Trace来源'));
assert(ui.rootDistribution(distribution,'operation').includes('op-4'));
assert(!ui.rootDistribution(distribution,'operation').includes('op-5'));
assert(ui.rootDistribution(distribution,'operation',1).includes('op-5'));
assert(!ui.rootDistribution(distribution,'operation',1).includes('op-10'));
assert(ui.rootDistribution(distribution,'operation',99).includes('op-11'));
console.log('Root operation distribution: five-row pages and bounds passed');

const overallData={cases:[
  {id:'small',title:'Small',member_count:2},
  {id:'large',title:'Large',member_count:12},
  {id:'tie',title:'Tie',member_count:2},
  {id:'window',title:'Window',member_count:99,native_window_outcome:true},
  {id:'zero',title:'Zero'},
]};
const overallBefore=JSON.stringify(overallData),overallHtml=ui.overallMarkup(overallData);
assert.deepEqual([...overallHtml.matchAll(/data-root-select="([^"]+)"/g)].map(match=>match[1]),['large','small','tie','zero']);
assert.equal(JSON.stringify(overallData),overallBefore);
assert(!ui.overallMarkup({cases:[]}).includes('root-overall-row'));
console.log('Overall root distribution: descending member count, stable ties and saved input preserved');
