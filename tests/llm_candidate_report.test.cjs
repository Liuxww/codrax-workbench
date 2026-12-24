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
  frame: {},
  cpuStageContext:()=>'',frameDisplayName: () => 'synthetic', versionPanel: () => '', unmatchedPanel: () => '',
  frameSolutionList: () => '', frameMechanismBadges: () => '', frameComparisonButton: () => '',
  analysisResultList: rows => { received.push(rows); return '原始根因'; },
};
vm.createContext(context);
const analysisHelpers = script.slice(script.indexOf('  function targetFrameAnalysis('), start);
const diagnosisHelpers = script.slice(script.indexOf('  function ohFrameDiagnosis('), script.indexOf('  function frameKeyEvidence('));
vm.runInContext(script.slice(script.indexOf('function frameAttributionRows('),script.indexOf('function frameInformation(')),context);
vm.runInContext(helpers + diagnosisHelpers + analysisHelpers + frameCard, context);
const roots = [{root_cause: '确定性结论'}];
const candidate = {conclusion: '<script>候选</script>', reason: '<未知因果>', evidence_ids: ['fact<1>']};
for (const matched of [true, false]) {
  const first = received.length;
  const html = context.frameCard({target: {analysis_results: roots, llm_candidates: [candidate]},
    baseline_match: {matched}, conclusion_mode: matched ? 'difference' : 'target', difference_results: roots}, 0);
  assert.equal(received[first], roots);
  assert(!received.slice(first).flat().includes(candidate));
  assert(html.includes('模型候选解释（待验证）'));
  assert(!html.includes('不计入已确认影响统计'));
  assert(html.indexOf('原始根因') < html.indexOf('模型候选解释'));
  assert(html.includes('&lt;script&gt;候选&lt;/script&gt;'));
  assert(!html.includes('<script>候选'));
}
assert(!context.frameCard({target: {analysis_results: roots}}, 0).includes('模型候选解释'));
const agentHtml=context.frameCard({target:{analysis_results:roots,agent_investigation:{status:'succeeded',result_status:'unknown'}},
  baseline:{analysis_results:roots,agent_investigation:{status:'failed',error:'<timeout>'},llm_candidates:[candidate]},baseline_match:{matched:true}},0);
assert(agentHtml.includes('目标帧 codrax agent：未确认目标帧根因'));
assert(agentHtml.includes('基线帧 codrax agent：调查失败'));
assert(agentHtml.includes('&lt;timeout&gt;') && !agentHtml.includes('<timeout>'));
assert(agentHtml.includes('基线帧模型候选解释（待验证）'));
