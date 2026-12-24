const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/report.js', 'utf8');
const context = {
  workerEvidence:()=>'',esc: String, causeTitle: String, mergedConclusionDetails: () => '',
  sourceCodeGuidance: () => '', compactCauseEvidence: () => '',
};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function runtimeIssue('), source.indexOf('  function loadPointTitle(')), context);
const start=source.indexOf('  function analysisResultList(');
const end=source.indexOf('\n  }',start+1)+4;
assert.ok(start>=0 && end>start);
vm.runInContext(source.slice(start,end), context);
for (const scheduler_state of ['running', 'runnable', 'sleep']) {
  const row = {root_cause: 'measure高负载', scheduler_state,
    impact_duration_ns: 73085000, impact_duration_ms: 73.085,
    impact_threshold_ns: 28800000, evidence: 'measure 调用 2 次，影响时长 73.08 ms'};
  const before = JSON.stringify(row);
  const html = context.analysisResultList([row], '分析结论', [], null);
  assert(html.includes('measure高负载'));
  assert(html.includes(row.evidence));
  assert(!html.includes('CPU 执行'));
  assert(!html.includes('门槛'));
  assert(!html.includes('<small'));
  assert(!html.includes('<div class="muted">影响时长'));
  assert.equal(JSON.stringify(row), before);
}
assert.equal(context.analysisResultList([], '分析结论'), '');
assert.match(context.analysisResultList([{root_cause_id:'gc_execution',root_cause:'GC执行耗时'}], '分析结论'),
  />高负载·GC<\/div>/);
const cap = {root_cause: '限频', root_cause_id: 'resource_frequency_cap',
  investigation_detail: {intervals: [
    {domain_id: 0, cpu: 2, frequency_cap: 1400000, observed_running_frequency: 1234000},
    {domain_id: 0, cpu: 3, frequency_cap: 1400000},
    {domain_id: 4, cpu: 5, frequency_cap: 2050000},
    {domain_id: 4, cpu: 6, frequency_cap: 2049500},
  ]}};
const capHtml = context.analysisResultList([cap], '分析结论');
assert.match(capHtml, /频率上限：调频域 0 1400 MHz；调频域 4 2049.5 MHz、2050 MHz/);
assert.doesNotMatch(capHtml, /1234 MHz/);
assert.match(context.analysisResultList([{...cap, investigation_detail: {frequency_cap: 1400000}}], '分析结论'),
  /频率上限：1400 MHz/);
assert.match(context.analysisResultList([{...cap, investigation_detail: {}}], '分析结论'), /频率上限未记录/);
console.log('Conclusion title/evidence layout checks passed');
