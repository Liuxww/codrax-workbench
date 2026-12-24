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
assert(source.includes('analysisResultList(results,"差异分析",[],true,summary)'));
console.log('Explicit native frame-local observation displayed separately; original roots and relative differences preserved: passed');
