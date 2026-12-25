const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/report.js'),'utf8');
const context={analysisResultList:(rows,title)=>`${title}: ${rows.map(r=>r.root_cause).join(',')}`};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
vm.runInContext(source.slice(source.indexOf('  function targetFrameAnalysis('),source.indexOf('  function frameCard(')),context);
const target={analysis_results:[{root_cause:'原因待确认'}]};
assert.match(context.targetFrameAnalysis(target,'目标帧根因',[]),/原因待确认/);
const scattered={duration_us:21000,totals_us:{load:21000},breakdown_us:{load:{main:21000}},
  functions:Array.from({length:21},(_,i)=>({role:'main',name:'fn'+i,load_us:1000,calls:1}))};
const unexplained={revision:5,duration_us:10000,totals_us:{supply:6000,unresolved:4000},
  breakdown_us:{supply:{ready_unknown:6000},unresolved:{missing:4000}}};
for(const frame_attribution of [scattered,unexplained]){
  const frame={frame_attribution};
  const single=context.frameAttributionRows(frame);
  assert.deepEqual(Array.from(single,r=>r.root_cause),['原因待确认']);
  assert.equal(single[0].impact_us,null);
  assert.equal(single[0].causal_claim,false);
  if(frame_attribution===scattered)assert.match(single[0].evidence,/低于.*5%.*1\.050 ms/);
  else assert.match(single[0].evidence,/6\.000 ms.*4\.000 ms/);
  assert.equal(context.frameAttributionRows(frame,false,true).reduce((sum,r)=>sum+r.impact_us,0),frame_attribution.duration_us);
  const card={target:{frame_attribution,frame_attribution_difference:{status:'new_frame'}}};
  assert.equal(context.displayedFrameRows(card,false,single).length,0);
}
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
assert.equal(rows[0].root_cause,'高负载·'+target.frame_local_observation.root_cause);
assert.match(rows[0].evidence,/30.000 ms.*缺少 CPU 频点.*函数覆盖 2.50%/);
assert.equal(rows.length,1);
assert.equal(rows[0].share,7500);
assert.equal(context.frameAttributionRows(target,false,true).reduce((sum,row)=>sum+row.impact_us,0),40000);
assert.equal(context.frameAttributionRows({frame_attribution:ledger})[0].root_cause,'高负载·未分解执行');
assert.equal(context.frameAttributionRows(target,false,false,true).length,0);
target.frame_attribution_difference={...ledger,status:'measured',target_duration_us:40000};
assert.equal(context.frameAttributionRows(target,true).length,0);
// Use the ledger's actual microseconds, before rounding percentages or cutting TOP5.
const unknown={root_cause_id:'unknown_cpu_execution',title:target.frame_local_observation.root_cause,
  observed_work_ns:20000000,coverage_ratio:0};
function mixed(impact,known=0,supply=100000-impact-known){
  return {duration_us:100000,totals_us:{load:impact+known,supply,unresolved:100000-impact-known-supply},
    breakdown_us:{load:{main:impact,render:known},supply:{frequency_ramp:supply},
      unresolved:{missing:100000-impact-known-supply}},
    functions:known?[{role:'render',name:'DrawContent',load_us:known,calls:1}]:[],
    sparse_work:{main:unknown}};
}
const hasUnknown=rows=>rows.some(r=>r.root_cause.includes(unknown.title));
for(const [impact,known,supply,expected] of [[80000,10000,10000,true],[19999,0,80001,false],
    [20000,0,80000,true],[19999,80001,0,false],[20000,80000,0,true],
    [10000,4999,0,true],[10000,5000,0,false],[5000,0,0,true],[4999,0,0,false]]){
  const frame={frame_attribution:mixed(impact,known,supply)};
  const qualified=[];
  const single=context.frameAttributionRows(frame,false,false,false,qualified);
  assert.equal(hasUnknown(single),expected,JSON.stringify({impact,known,supply}));
  assert.equal(hasUnknown(qualified),expected);
  const full=context.frameAttributionRows(frame,false,true);
  assert.ok(hasUnknown(full));
  assert.equal(full.reduce((sum,r)=>sum+r.impact_us,0),100000);
  if(known===80001)assert.deepEqual(Array.from(single,r=>r.share),[8000]);
  assert.equal(hasUnknown(context.frameAttributionRows(frame,false,false,true)),expected);
}
for(const us of [19999,20000]){
  const legacy={frame_local_observation:target.frame_local_observation,frame_attribution:{
    duration_us:100000,totals_us:{unresolved:us,supply:100000-us},
    breakdown_us:{unresolved:{running_unscaled:us},supply:{frequency_ramp:100000-us}}}};
  assert.equal(hasUnknown(context.frameAttributionRows(legacy)),us===20000);
  for(const duration_us of [100000,0,-10000]){
    const supply=duration_us-us;
    const diff={status:'measured',duration_us,target_duration_us:100000,totals_us:{load:us,supply},
      breakdown_us:{load:{main:us},supply:{frequency_ramp:30000,other_limit:supply-30000}},
      load_remainders:{main:{...unknown,delta_us:us,target_us:us,baseline_us:0}}};
    assert.equal(hasUnknown(context.frameAttributionRows({frame_attribution_difference:diff},true)),us===20000);
  }
}
context.esc=String;
const pendingStats=context.frameRootStatistics(['a','b'],new Map([['a',{target:{vsync_id:1,frame_attribution:scattered}}],
  ['b',{target:{vsync_id:2,frame_attribution:unexplained}}]]),false);
assert.match(pendingStats,/原因待确认.*2 帧.*100\.0%.*—.*—/);
assert.doesNotMatch(pendingStats,/ ms|NaN/);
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
for(const gap of [250,10000,35000]){
  const observed=40000-gap;
  const frame={frame_attribution:{duration_us:40000,impact_threshold_us:Math.ceil(observed/20),
    totals_us:{trace_truncated:gap,unresolved:observed},
    breakdown_us:{trace_truncated:{before:100,after:gap-100},unresolved:{running_unscaled:observed}},
    trace_truncation:{root_cause:'Trace 截断',root_cause_id:'trace_truncated',impact_duration_ns:gap*1000,
      evidence:'帧头缺失 0.100 ms，帧尾缺失 '+((gap-100)/1000).toFixed(3)+' ms。'}}};
  const ranked=context.frameAttributionRows(frame);
  assert.deepEqual(Array.from(ranked,r=>r.impact_us),[observed,gap].sort((a,b)=>b-a));
  assert.equal(ranked.filter(r=>r.root_cause==='Trace 截断').length,1);
  assert.match(ranked.find(r=>r.root_cause==='Trace 截断').evidence,/影响时长 .*帧头缺失 .*帧尾缺失/);
  assert.equal(ranked.reduce((sum,row)=>sum+row.share,0),10000);
  assert.equal(context.frameAttributionRows(frame,false,true).reduce((sum,row)=>sum+row.impact_us,0),40000);
  const panel=context.targetFrameAnalysis(frame,'目标帧根因',[]);
  assert.ok(panel.includes('Trace 截断')&&panel.includes('未分解执行'));
  const stats=context.frameRootStatistics(['a'],new Map([['a',{target:frame}]]),false);
  assert.match(stats,/Trace 截断/);
  assert.ok(stats.includes((gap/1000).toFixed(3)+' ms')&&stats.includes((observed/1000).toFixed(3)+' ms'));
  assert.doesNotMatch(stats,/未计入/);
}
const many=context.frameAttributionRows({frame_attribution:{duration_us:50100,
  totals_us:{load:50000,trace_truncated:100},
  breakdown_us:{load:{main:50000},trace_truncated:{before:100,after:0}},
  functions:['alpha','beta','gamma','delta','epsilon'].map(name=>({name,role:'main',load_us:10000})),
  trace_truncation:{root_cause:'Trace 截断',root_cause_id:'trace_truncated',impact_duration_ns:100000,
    evidence:'帧头缺失 0.100 ms。'}}});
assert.equal(many.length,6);
assert.equal(many[5].root_cause,'Trace 截断');
context.analysisResultList=(rows,title,facts,matched,summary)=>({title,matched,summary});
const difference=context.frameDifferenceAnalysis({target:{},baseline_match:{matched:true},
  difference_investigation:{status:'partial',explained_ns:2000000,unexplained_ns:1000000}});
assert.equal(difference.title,'差异分析');
assert.equal(difference.matched,true);
assert.match(difference.summary,/已解释 2\.000 ms，剩余 1\.000 ms/);
console.log('Explicit native frame-local observation displayed separately; original roots and relative differences preserved: passed');
