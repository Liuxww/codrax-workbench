const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={SHOW_OPTIMIZATION_SOLUTIONS:true,esc:value=>String(value).replaceAll('<','&lt;').replaceAll('>','&gt;')};
vm.createContext(context);
const start=source.indexOf('  function optimizationProposalList('),end=source.indexOf('\n  }',start)+4;
assert(start>=0&&end>start);
vm.runInContext(source.slice(start,end),context);
const proposal={title:'saved advice',readiness:'ready_for_implementation',change_target:'Callsite',
 before_after_behavior:{after:'Use saved work'},verification_plan:['Replay evidence'],preconditions:[],
 reference_materials:[{title:'unbound',url:'https://unknown.invalid/'}],reference_urls:['https://unknown.invalid/']};
const before=JSON.stringify(proposal),html=context.optimizationProposalList([proposal]);
assert(html.includes('Callsite')&&html.includes('Replay evidence'));
assert(!html.includes('unknown.invalid')&&!html.includes('solution-citation'),'unbound references must not become evidence citations');
assert.equal(context.optimizationProposalList([{...proposal,preconditions:[{status:'unverified'}]}]),'');
assert.equal(JSON.stringify(proposal),before);
assert(!source.includes('function stepCitations('),'retired citation projection must not be restored');
console.log('Current saved advice keeps evidence admission and does not invent citations');
