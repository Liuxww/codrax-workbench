'use strict';
const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('assert');
const text=fs.readFileSync(path.join(__dirname,'../src/perfsage/workbench/web/app.js'),'utf8');
const production=text.slice(text.indexOf('function traceTimeBasisLabel('),text.indexOf('async function submitAnalysis()'));
const controls={
 'dataset-selection':{querySelectorAll:()=>[{value:'data'}]},'kind-select':{value:'trace'},
 'profile-select':{value:'profile'},'analysis-application':{value:''},'analysis-test-case':{options:[]},
 'analysis-intensity':{value:'medium'},'analysis-scheduled-at':{value:''},
 'mode-select':{value:'jank_event_sync'},'fence-gap-threshold-number':{value:'33.3'},'platform-select':{value:'guest'}
};
const state={datasets:[{id:'data',assets:[{id:'asset',kind:'trace'}]}],historySelected:new Map()};
const context={state,$:key=>controls[key],updateAnalysisRanges:()=>false,requiresTestCaseSelection:()=>false,capability:()=>true,submissionProject:()=>'project'};
vm.createContext(context);vm.runInContext(production,context);
state.analysisTimeRange={dataset_ids:['data'],start_ms:10000000000,end_ms:10000000000,
 start_ns:'10000000000000001',end_ns:'10000000000000002',time_basis:'trace-local'};
let result=JSON.parse(JSON.stringify(vm.runInContext('analysisDraft()',context)));
assert.equal(result.windows[0].start_ns,'10000000000000001');
assert.equal(result.windows[0].end_ns,'10000000000000002');
assert.equal(result.windows[0].time_basis,'trace-local');
assert.equal(result.kind,'fence-gap');
assert.equal(result.mode,'frame_duration');
state.analysisTimeRange={dataset_ids:['data'],start_ms:5000,end_ms:6000,time_basis:'trace-relative'};
result=JSON.parse(JSON.stringify(vm.runInContext('analysisDraft()',context)));
assert.equal(result.windows[0].time_basis,'trace-relative');
assert.equal(vm.runInContext('traceTimeBasisLabel(state.analysisTimeRange)',context),'相对 Trace 开始');
delete state.analysisTimeRange.time_basis;
result=JSON.parse(JSON.stringify(vm.runInContext('analysisDraft()',context)));
assert.ok(!('time_basis' in result.windows[0]));
state.analysisTimeRange.dataset_ids=['other'];
assert.throws(()=>vm.runInContext('analysisDraft()',context),/数据已改变/);
console.log('PASS: real analysisDraft preserves basis/exact ns, old local and source binding');
