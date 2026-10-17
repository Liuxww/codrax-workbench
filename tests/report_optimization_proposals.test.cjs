const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={esc:value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function optimizationProposalList('),source.indexOf('  function sourceCodeGuidance(')),context);
assert.equal(context.optimizationProposalList([]),'');
const p={title:'<script>bad()</script>',goal:'目标',change_target:'调用方',
  before_after_behavior:{before:'适用情形',after:'具体改法'},
  preconditions:[{status:'unknown',required:'语义前提'}],counterexamples:['排除条件'],
  verification_plan:['验证结果'],risks:['检查资源代价'],
  component_locations:[{url:'javascript:alert(1)'},{url:'https://developer.android.com/topic/performance/issues/render'}]};
const before=JSON.stringify(p),html=context.optimizationProposalList([p]);
assert(!html.includes('<script>')&&!html.includes('href="javascript:'));
for(const text of ['具体改法','语义前提','排除条件','验证结果','检查资源代价','条件待核实','上游参考依据'])assert(html.includes(text));
assert.equal(JSON.stringify(p),before);
assert(source.includes('optimizationProposalList(i.target?.optimization_proposals)'));
console.log('Native optimization candidate rendering, source links and escaping passed');
