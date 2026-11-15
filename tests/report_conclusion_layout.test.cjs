const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/report.js', 'utf8');
const context = {
  workerEvidence:()=>'',esc: String, causeTitle: String, mergedConclusionDetails: () => '',
  sourceCodeGuidance: () => '', compactCauseEvidence: () => '',
};
vm.createContext(context);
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
console.log('Conclusion title/evidence layout checks passed');
