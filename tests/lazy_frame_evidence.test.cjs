const assert=require('node:assert/strict');
const {gzipSync}=require('node:zlib');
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

async function checkCompressedWindows(){
  const window={duration_ms:16,tracks:[],evidence_events:[
    {label:'IO阻塞',events:[{id:'1'},{id:'2'}]}
  ]};
  const packed=gzipSync(JSON.stringify(window)).toString('base64');
  const saved={trace_evidence:{target:{_codrax_lazy_window:'gzip'},baseline:{_codrax_lazy_window:'legacy'}}};
  document.getElementById=key=>key==='legacy'
    ? {type:'application/json',textContent:JSON.stringify(window)}
    : {type:'application/gzip',get textContent(){
      reads.set(key,(reads.get(key)||0)+1);
      return packed;
    }};
  const [first,second]=await Promise.all([evidence.resolveEvidence(saved),evidence.resolveEvidence(saved)]);
  assert.deepEqual(first,second);
  assert.deepEqual(first.target,first.baseline);
  assert.deepEqual(first.target.evidence_events,[{label:'IO阻塞',id:'1'},{label:'IO阻塞',id:'2'}]);
  assert.equal(reads.get('gzip'),1,'concurrent reads share one decode');
  assert((await evidence.render(saved)).includes('frame-trace-evidence'));
}
checkCompressedWindows().catch(error=>{console.error(error);process.exitCode=1;});
