const assert=require('node:assert/strict');const fs=require('node:fs');const path=require('node:path');
require('../static/frame_trace_evidence.js');
const cases=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/fence_cause_mark_correspondence.json'),'utf8'));
for(const [name,frame] of Object.entries(cases)){
 const before=JSON.stringify(frame);const html=globalThis.PerfSageFrameTraceEvidence.render(frame);
 const events=(html.match(/data-frame-trace-event=/g)||[]).length;
 assert.equal(events,name==='foreign'?4:name==='wake'?6:2);
 if(name==='single'){assert(html.includes('data-frame-trace-cause-badge="1"'));assert(/<strong>1\. /.test(html));}
 if(name==='short-final'){assert(html.includes('data-frame-trace-cause-scope-range='));assert(html.includes('data-frame-trace-range-cause='));for(const mark of frame.trace_evidence.target.evidence_events)assert(html.includes('data-frame-trace-cause-badge="'+mark.rank+'"'));}
 if(name==='multi'){for(const rank of [2,4])assert(html.includes('data-frame-trace-cause-badge="'+rank+'"'));assert(html.includes('#b66d00')&&html.includes('#1d657d'));}
 if(name==='foreign'){
  const other=[...html.matchAll(/<g data-frame-trace-event="[^"]*" data-frame-trace-source="B"[\s\S]*?<\/g>/g)];
  assert.equal(other.length,2);assert(other.every(match=>!match[0].includes('data-frame-trace-cause-badge')));
 }
 if(name==='unlocated'){assert(!html.includes('data-frame-trace-unlocated-cause-rank'));assert(!html.includes('data-frame-trace-range-cause='));assert(!html.includes('stroke-dasharray'));assert(!html.includes('data-frame-trace-cause-badge='));}
 if(name==='wake'){assert.equal((html.match(/marker-end=/g)||[]).length,2);assert.equal((html.match(/data-frame-trace-relation-cause="3"/g)||[]).length,2);}
 assert.equal(JSON.stringify(frame),before);
}
console.log('final cause ranks, scoped original calls, ranges and saved wake correspondence passed');
