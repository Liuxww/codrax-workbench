const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const evidence=globalThis.PerfSageFrameTraceEvidence;
const reads=new Map();
globalThis.document={getElementById:key=>({get textContent(){
  reads.set(key,(reads.get(key)||0)+1);
  return JSON.stringify({title:key,target:{duration_ms:1,tracks:[],relations:[]}});
}})};
const frame=key=>({trace_evidence:{_codrax_lazy_evidence:key}});
const first=evidence.resolveEvidence(frame('a'));
assert.equal(evidence.resolveEvidence(frame('a')),first);
assert.equal(reads.get('a'),1);
for(let i=0;i<8;i++)evidence.resolveEvidence(frame('other-'+i));
assert.deepEqual(evidence.resolveEvidence(frame('a')),first);
assert.equal(reads.get('a'),2); // Bounded decoded residency, offline re-read.
assert(evidence.render(frame('a')).includes('frame-trace-evidence'));
assert.equal(evidence.resolveEvidence({trace_evidence:first}),first);
document.getElementById=()=>null;
assert.throws(()=>evidence.resolveEvidence(frame('missing')),/数据缺失/);
console.log('Offline lazy evidence identity, bounded residency and missing-data checks passed');
