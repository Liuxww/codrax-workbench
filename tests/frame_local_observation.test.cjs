const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/report.js'),'utf8');
const context={analysisResultList:(rows,title)=>`${title}: ${rows.map(r=>r.root_cause).join(',')}`};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(source.slice(source.indexOf('  function targetFrameAnalysis('),source.indexOf('  function frameCard(')),context);
const target={analysis_results:[{root_cause:'原因待确认'}]};
assert.match(context.targetFrameAnalysis(target,'目标帧根因',[]),/原因待确认/);
target.frame_local_observation={domain:'frame_local_absolute',root_cause:'measure高负载',impact_duration_ns:null,causal_claim:false};
const before=JSON.stringify(target),html=context.targetFrameAnalysis(target,'目标帧根因',[]);
assert.match(html,/帧内执行观测（不表示版本劣化）.*measure高负载/);
assert(!html.includes('原因待确认'));
assert.equal(JSON.stringify(target),before);
target.frame_local_observation={domain:'frame_local_absolute',root_cause:'未知CPU执行耗时(函数覆盖不足)',
  evidence:'函数覆盖 2.50%；未解释 39.00 ms',impact_duration_ns:null,causal_claim:false};
assert.match(context.targetFrameAnalysis(target,'目标帧根因',[]),/未知CPU执行耗时\(函数覆盖不足\)/);
assert(!context.targetFrameAnalysis(target,'目标帧根因',[]).includes('原因待确认'));
const ledger={duration_us:40000,totals_us:{unresolved:40000},
  breakdown_us:{unresolved:{running_unscaled:30000,missing:10000}}};
target.frame_local_observation.root_cause_id='unknown_cpu_execution';
target.frame_attribution=ledger;
const rows=context.frameAttributionRows(target);
assert.equal(rows[0].root_cause,target.frame_local_observation.root_cause);
assert.equal(rows[0].causal_claim,false);
assert.equal(rows[0].impact_duration_ns,null);
assert.match(rows[0].evidence,/函数覆盖 2.50%.*运行算力未知.*30.000 ms/);
assert.doesNotMatch(rows[0].evidence,/影响时长/);
assert.equal(rows[1].root_cause,'原因待确认');
assert.equal(rows[0].share+rows[1].share,10000);
assert.equal(context.frameAttributionRows({frame_attribution:ledger})[0].root_cause,'原因待确认');
assert.equal(context.frameAttributionRows(target,false,false,true).length,0);
target.frame_attribution_difference={...ledger,status:'measured',target_duration_us:40000};
assert.equal(context.frameAttributionRows(target,true).length,0);
context.esc=String;
const cut={root_cause_id:'trace_truncated',root_cause:'Trace 截断，帧证据不完整',
  evidence:'帧头缺失 10.000 ms。仅展示采集范围内的记录，无法确定整帧根因。',causal_claim:false};
const partial={frame_information:{frame_attribution:{...ledger,trace_truncation:cut},
  frame_attribution_difference:{status:'trace_truncated',side:'baseline'}}};
const partialPanel=context.targetFrameAnalysis(partial,'目标帧根因',[]);
assert.match(partialPanel,/Trace 截断，帧证据不完整.*帧头缺失 10.000 ms/);
assert.doesNotMatch(partialPanel,/原因待确认|影响时长/);
assert.equal(context.frameAttributionRows(partial)[0].impact_us,null);
assert.equal(context.frameAttributionRows(partial,false,true).reduce((sum,row)=>sum+row.impact_us,0),40000);
const pair={target:partial,baseline_match:{matched:true}};
assert.match(context.frameDifferenceAnalysis(pair),/基线帧被 Trace 截断/);
assert.match(context.frameRootStatistics(['a'],new Map([['a',pair]]),false),/1 帧因 Trace 截断/);
assert(source.includes('analysisResultList(results,"差异分析",[],true,summary)'));
console.log('Explicit native frame-local observation displayed separately; original roots and relative differences preserved: passed');
