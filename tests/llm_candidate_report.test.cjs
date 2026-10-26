const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const script = fs.readFileSync(path.join(__dirname, '../static/report.js'), 'utf8');
const helpers = script.slice(script.indexOf('const displayNumber'), script.indexOf('  const uniq'));
const start = script.indexOf('  function frameCard(');
const frameCard = script.slice(start, script.indexOf('\n  }', start) + 4);
const received = [];
const context = {
  reportFrameRoots: () => null,
  frameDisplayName: () => 'synthetic', versionPanel: () => '', unmatchedPanel: () => '',
  frameSolutionList: () => '', crossFrameInsightList: () => '',
  analysisResultList: rows => { received.push(rows); return '原始根因'; },
};
vm.createContext(context);
const analysisHelpers = script.slice(script.indexOf('  function targetFrameAnalysis('), start);
const diagnosisHelpers = script.slice(script.indexOf('  function ohFrameDiagnosis('), script.indexOf('  function frameKeyEvidence('));
vm.runInContext(helpers + diagnosisHelpers + analysisHelpers + frameCard, context);
const roots = [{root_cause: '确定性结论'}];
const candidate = {conclusion: '<script>候选</script>', reason: '<未知因果>', evidence_ids: ['fact<1>']};
for (const matched of [true, false]) {
  const html = context.frameCard({target: {analysis_results: roots, llm_candidates: [candidate]},
    baseline_match: {matched}, conclusion_mode: matched ? 'difference' : 'target', difference_results: roots}, 0);
  assert.equal(received.at(-1), roots);
  assert(html.includes('模型候选解释（待验证）'));
  assert(html.includes('不计入已确认影响统计'));
  assert(html.indexOf('原始根因') < html.indexOf('模型候选解释'));
  assert(html.includes('&lt;script&gt;候选&lt;/script&gt;'));
  assert(!html.includes('<script>候选'));
}
assert(!context.frameCard({target: {analysis_results: roots}}, 0).includes('模型候选解释'));
