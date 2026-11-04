const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/report.js'),'utf8');
const context={analysisResultList:(rows,title)=>`${title}: ${rows.map(r=>r.root_cause).join(',')}`};
vm.createContext(context);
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
assert(source.includes('analysisResultList(i.difference_results,"差异分析",[],true)'));
console.log('Explicit native frame-local observation displayed separately; original roots and relative differences preserved: passed');
