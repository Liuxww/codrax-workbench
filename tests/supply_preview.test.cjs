const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const chart={source_id:'A',start_ns:0,duration_ms:5,main_thread_key:'10',evidence_causes:[{rank:1,title:'供给不足',unlocated:true}],tracks:[
  {thread_key:'10',thread_name:'main',kind:'state',events:[
    {id:'run',name:'Running',start_ms:0,end_ms:2},{id:'sleep',name:'Sleep',start_ms:2,end_ms:3}]},
  {thread_key:'10',thread_name:'main',kind:'slice',events:[{id:'work',name:'measure',start_ms:0,end_ms:2,depth:0}]}],
  supply_bands:[{schema:'saved-supply-band/1',source_id:'A',thread_id:10,rank:1,total_impact_ms:1.24,aggregation_ms:1,
    segments:[{start_ms:0,end_ms:1,cpu:0,frequency:640000,min_frequency:400000,max_frequency:1600000,
      reference_frequency:2000000,compute_scale:1,compute_ratio:.32,samples:2,estimated_impact_ms:.68}],
    unknown:[{start_ms:4,end_ms:5}]}]};
const frame={trace_evidence:{target:chart}},before=JSON.stringify(frame);
const html=PerfSageFrameTraceEvidence.render(frame);
assert.equal((html.match(/data-frame-trace-supply-band=/g)||[]).length,1);
assert.equal((html.match(/data-frame-trace-supply-segment=/g)||[]).length,1);
assert(html.includes('data-frame-trace-supply-unknown="true"'));
assert(html.includes('patternUnits="userSpaceOnUse"'));
assert(html.includes('影响估算 1.24 ms')&&html.includes('1 ms 聚合'));
assert(html.includes('供给不足 · 模型估算细条'));
assert(html.includes('平均频率 0.64 GHz')&&html.includes('范围 0.40 GHz～1.60 GHz'));
assert(html.includes('估算供给 32.0%')&&html.includes('合并 2 段频点记录'));
assert(html.includes('fill="#64ac8c"')&&html.includes('fill="#7cabc0"'));
assert(!html.includes('stroke-dasharray'));
assert.equal((html.match(/data-frame-trace-event=/g)||[]).length,3);
assert.equal(JSON.stringify(frame),before);
const foreign=PerfSageFrameTraceEvidence.render({trace_evidence:{target:{...chart,source_id:'B'}}});
assert(!foreign.includes('data-frame-trace-supply-band='));
// Saved cap witnesses decorate the supply bar, with the usual cause badge.
const capped=structuredClone(chart);
capped.supply_bands.push({...structuredClone(chart.supply_bands[0]),label:'限频',rank:3,total_impact_ms:.25,
  segments:[{...chart.supply_bands[0].segments[0],start_ms:-1,end_ms:2,estimated_impact_ms:.25}],unknown:[]});
const capBefore=JSON.stringify(capped);
const capHtml=PerfSageFrameTraceEvidence.render({trace_evidence:{target:capped}});
assert.equal((capHtml.match(/data-frame-trace-supply-band=/g)||[]).length,1);
assert.equal((capHtml.match(/data-frame-trace-supply-cap="3"/g)||[]).length,1);
assert(capHtml.includes('data-frame-trace-cause-badge="3"'));
assert(capHtml.includes('3. 限频 · 0.00～1.00 ms'));
assert(capHtml.includes('原片段影响估算（已裁切显示） 0.25 ms'));
assert(capHtml.includes('与供给不足估算不可相加'));
assert.equal(JSON.stringify(capped),capBefore);
const otherThread=structuredClone(capped);
otherThread.supply_bands[1].thread_id=20;
assert(!PerfSageFrameTraceEvidence.render({trace_evidence:{target:otherThread}}).includes('data-frame-trace-supply-cap='));
const otherSource=structuredClone(capped);
otherSource.supply_bands[1].source_id='B';
assert(!PerfSageFrameTraceEvidence.render({trace_evidence:{target:otherSource}}).includes('data-frame-trace-supply-cap='));
const gapCap=structuredClone(capped);
gapCap.supply_bands[1].segments[0].start_ms=4;
gapCap.supply_bands[1].segments[0].end_ms=5;
assert(!PerfSageFrameTraceEvidence.render({trace_evidence:{target:gapCap}}).includes('data-frame-trace-supply-cap='));
console.log('saved supply bands: millisecond aggregation, scoped identity, tooltip, unknown and existing events passed');
const ramped=structuredClone(capped);
ramped.supply_bands[1].label='提频慢';
const rampHtml=PerfSageFrameTraceEvidence.render({trace_evidence:{target:ramped}});
assert(rampHtml.includes('3. 提频慢 · 0.00～1.00 ms'));
assert(rampHtml.includes('data-frame-trace-cause-badge="3"'));
assert.equal((rampHtml.match(/data-frame-trace-supply-band=/g)||[]).length,1);
assert(rampHtml.includes('data-frame-trace-supply-problem="1"'));
assert(rampHtml.includes('1. 供给不足 · 0.00～1.00 ms'));
const observation=structuredClone(capped);
observation.supply_bands[0].observation_only=true;
const observationHtml=PerfSageFrameTraceEvidence.render({trace_evidence:{target:observation}});
assert(!observationHtml.includes('data-frame-trace-supply-problem='));
assert(observationHtml.includes('已保存频率证据'));
assert(observationHtml.includes('data-frame-trace-supply-cap="3"'));
