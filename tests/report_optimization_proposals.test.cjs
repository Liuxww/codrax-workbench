const assert=require('node:assert/strict');
const fs=require('node:fs');const vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={SHOW_OPTIMIZATION_SOLUTIONS:true,esc:value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')};
vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function optimizationProposalList('),source.indexOf('  function sourceCodeGuidance(')),context);
const p={title:'<script>bad()</script>',change_target:'Callsite::initialize',readiness:'candidate',
  before_after_behavior:{after:'Move the saved repeated work out of the frame'},
  preconditions:[{status:'unknown',required:'semantic proof'}],verification_plan:['Replay the same case and check Running'],
  counterexamples:['Keep ordering'],risks:['Check memory']};
const before=JSON.stringify(p);
assert.equal(context.optimizationProposalList([]),'');
assert.equal(context.optimizationProposalList([p]),'');
assert.equal(context.optimizationProposalList([{...p,readiness:'ready_for_implementation'}]),'');
const ready={...p,readiness:'ready_for_implementation',preconditions:[]};
const html=context.optimizationProposalList([ready]);
assert(html.includes('Callsite::initialize')&&html.includes('Move the saved')&&html.includes('Replay the same'));
assert(html.includes('&lt;script&gt;')&&!html.includes('<script>'));
assert(!html.includes('href="javascript:'));
assert.equal(context.optimizationProposalList([{...ready,change_target:''}]),'');
assert.equal(context.optimizationProposalList([{...ready,verification_plan:[]}]),'');
assert.equal(context.optimizationProposalList([{...ready,before_after_behavior:{after:''}}]),'');
assert.equal(context.optimizationProposalList([null,{...ready,preconditions:'not a list'}]),'');
assert(!context.optimizationProposalList([{...ready,counterexamples:'not a list',risks:null}]).includes('not a list'));
assert.equal(JSON.stringify(p),before);
assert(!source.includes('workMeasurementComparison('));
assert(!source.includes('frameSolutionList('));
console.log('Compact native-ready advice, no generic candidates, no work-measurement block: passed');

assert(source.includes('const SHOW_OPTIMIZATION_SOLUTIONS = false;'));
context.SHOW_OPTIMIZATION_SOLUTIONS=false;
assert.equal(context.optimizationProposalList([ready]),'');
console.log('Production advice output disabled, including ready proposals: passed');
