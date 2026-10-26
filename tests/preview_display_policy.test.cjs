const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const render=chart=>globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:chart}});
const track=(tid,name,states)=>({source_id:'A',thread_key:String(tid),thread_id:tid,thread_name:name,kind:'state',
  events:states.map(([name,start_ms,end_ms],i)=>({source_id:'A',id:`state:${tid}:${i}`,name,start_ms,end_ms,depth:0}))});
const edge=(id,waker,wakee,stamp,sourceIndex)=>({id,kind:'wakeup',source_id:'A',source_thread:String(waker),target_thread:String(wakee),
  source_ms:stamp,target_ms:stamp,source_event_id:`state:${waker}:${sourceIndex}`,target_event_id:`state:${wakee}:0`,
  source_anchor_status:'observed',target_anchor_status:'observed',source_lines:[id==='a'?11:22]});
const chart={source_id:'A',context_kind:'requested_window_raw_facts',source_kind:'fence_window_cohort',
  start_ns:80000000,end_ns:120000000,duration_ms:40,main_thread_key:'1',thread_order:['1','2','9','7','3'],
  analysis_range:{start_ns:100000000,end_ns:120000000,interval:'half_open'},
  display_range:{start_ns:80000000,end_ns:120000000},evidence_relations:['a','b'],
  tracks:[track(1,'main',[['Sleep',0,20],['Running',20,40]]),track(2,'intermediate',[['Sleep',0,15],['Running',15,40]]),
    track(7,'presentation',[['Running',0,40]]),track(9,'composition',[['Running',0,40]]),track(3,'waker',[['Running',0,40]]),
    {source_id:'A',thread_key:'1',thread_id:1,thread_name:'main',kind:'slice',events:[
      {source_id:'A',id:'function:1:1',name:'real parent',start_ms:5,end_ms:30,depth:0,parent_event_id:null},
      {source_id:'A',id:'function:1:2',name:'real child',start_ms:8,end_ms:25,depth:1,parent_event_id:'function:1:1'}]}],
  relations:[edge('a',2,1,20,1),edge('b',3,2,15,0)]};
const before=JSON.stringify(chart),html=render(chart);
assert.equal((html.match(/data-frame-trace-event=/g)||[]).length,9);
assert.equal((html.match(/marker-end=/g)||[]).length,2);
assert(html.indexOf('>composition(tid:9)</tspan>')<html.indexOf('>presentation(tid:7)</tspan>'));
assert.match(html,/data-frame-trace-analysis-range="true" x="640" y="28" width="460"/);
assert.equal(JSON.stringify(chart),before);
const unrelated=render({...chart,evidence_relations:[]});
assert.equal((unrelated.match(/marker-end=/g)||[]).length,0);
assert.equal((unrelated.match(/data-frame-trace-event=/g)||[]).length,9);
assert(unrelated.includes('real child')&&unrelated.includes('根因未引用唤醒关系'));
const foreign=render({...chart,relations:chart.relations.map(edge=>({...edge,source_id:'B'}))});
assert.equal((foreign.match(/marker-end=/g)||[]).length,0);
const ordinary=render({...chart,context_kind:undefined,source_kind:'vnext_frame_facts',evidence_relations:[]});
assert((ordinary.match(/marker-end=/g)||[]).length>0);
console.log('raw root arrows, identity role order, original stacks and independent yellow analysis range: passed');

const rs=track(1864,'render_service',[['Sleep',0,40]]);
const guest={...chart,frame_platform:'aosp',tracks:[...chart.tracks,rs]};
const guestBefore=JSON.stringify(guest);
for(const frame_platform of ['aosp','android','guest']){
  const drawn=render({...guest,frame_platform});
  assert(!drawn.includes('render_service(tid:1864)'));
  assert(!drawn.includes('data-frame-trace-thread="1864"'));
  assert(drawn.includes('composition(tid:9)')&&drawn.includes('presentation(tid:7)'));
}
for(const frame_platform of ['harmony','ohos',undefined])assert(render({...guest,frame_platform}).includes('render_service(tid:1864)'));
assert(render({...guest,source_kind:'vnext_frame_facts'}).includes('render_service(tid:1864)'));
assert.equal(JSON.stringify(guest),guestBefore);
console.log('guest Fence hides render_service only; Harmony, ordinary views and saved facts preserved: passed');
