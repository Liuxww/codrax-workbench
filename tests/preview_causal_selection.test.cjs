'use strict';
const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const render=chart=>globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:chart}});
const state=(tid)=>({source_id:'A',thread_id:tid,thread_key:String(tid),thread_name:'thread-'+tid,kind:'state',
  events:(tid===100?[['Sleep',0,5],['Running',5,6],['Sleep',6,10],['Running',10,11],['Sleep',11,15],['Running',15,20]]:
    tid===200?[['Sleep',0,4],['Running',4,20]]:[['Running',0,20]]).map(([name,start_ms,end_ms],index)=>({
      source_id:'A',id:`state:${tid}:${index}`,name,start_ms,end_ms,depth:0}))});
const edge=(id,source,target,stamp)=>({id,source_id:'A',kind:'wakeup',source_thread:String(source),target_thread:String(target),
  source_ms:stamp,target_ms:stamp,source_event_id:`state:${source}:${source===200?1:0}`,
  target_event_id:`state:${target}:${target===100?({5:0,10:2,15:4}[stamp]??4):0}`,
  source_anchor_status:'observed',target_anchor_status:'observed'});
const chart={source_id:'A',source_kind:'fence_window_cohort',context_kind:'requested_window_raw_facts',
  start_ns:100000000,end_ns:120000000,duration_ms:20,main_thread_key:'100',
  tracks:[100,200,400,300,101,302,303].map(state),
  relations:[edge('selected-1',200,100,5),edge('selected-2',200,100,10),edge('selected-3',200,100,15),
    edge('nested',400,200,4),edge('noise',300,100,12)],
  preview_selection:{schema:'native-preview-selection/1',source_id:'A',authoritative:true,
    fixed_thread_ids:[100,101,302,303],causal_thread_ids:[200,400],relation_ids:['selected-1','selected-2','selected-3','nested']}};
const original=JSON.stringify(chart),html=render(chart);
assert.equal((html.match(/marker-end=/g)||[]).length,4,'all three exact same-pair relations retained');
assert(!html.includes('thread-300(tid:300)'),'unselected graph candidate removed');
for(const tid of [100,101,200,302,303,400])assert(html.includes(`thread-${tid}(tid:${tid})`));
assert.equal((html.match(/data-frame-trace-event=/g)||[]).length,12);
assert.equal(JSON.stringify(chart),original,'render cannot mutate saved facts');
const cpu=render({...chart,preview_selection:{...chart.preview_selection,causal_thread_ids:[],relation_ids:[]}});
assert.equal((cpu.match(/marker-end=/g)||[]).length,0);
assert.equal((cpu.match(/data-frame-trace-event=/g)||[]).length,9);
assert(!cpu.includes('thread-200(tid:200)')&&!cpu.includes('thread-400(tid:400)'));
const foreign={...state(200),source_id:'B',thread_name:'foreign-source-worker',events:state(200).events.map(e=>({...e,source_id:'B'}))};
const namespaced=render({...chart,tracks:[...chart.tracks,foreign],relations:[...chart.relations,{...chart.relations[0],source_id:'B'}]});
assert(!namespaced.includes('foreign-source-worker'));
assert.equal((namespaced.match(/marker-end=/g)||[]).length,4);
const ordinary=render({...chart,source_kind:'vnext_frame_facts',context_kind:undefined});
assert.equal((ordinary.match(/marker-end=/g)||[]).length,4,'ordinary entry obeys same native contract');
const startupView={...chart,source_kind:'startup_trace_facts',preview_profile:'startup_support_evidence/1',
  startup_root_relations_only:true,focus_regions:[]};
const renderStartup=target=>globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target}});
const startup=renderStartup(startupView);
assert.equal((startup.match(/marker-end=/g)||[]).length,0,'startup candidates alone cannot draw arrows');
const blocking=renderStartup({...startupView,evidence_relation_marks:chart.relations
  .filter(edge=>['selected-1','nested','noise'].includes(edge.id))
  .map(edge=>({...edge,rank:1,label:'blocking root'}))});
assert.equal((blocking.match(/marker-end=/g)||[]).length,4,'each startup view keeps the two owned and allowed edges');
assert(!startup.includes('thread-300(tid:300)'),'startup cannot restore unrelated tracks');
for(const tid of [100,101,200,302,303,400])assert(startup.includes(`thread-${tid}(tid:${tid})`));
const legacy=render({...chart,preview_selection:undefined});
assert(legacy.includes('thread-300(tid:300)'),'no-contract old reports keep their saved timeline compatibility');
console.log('PASS native causal selection: exact four arrows, fixed tracks, CPU zero arrows, source namespace, startup/ordinary/legacy, immutable input');
if(process.argv.includes('--chrome')){
  (async()=>{
    const {chromium}=require('playwright');
    const browser=await chromium.launch({headless:true,chromiumSandbox:true,
      ...(process.env.PERFSAGE_TEST_CHROME?{executablePath:process.env.PERFSAGE_TEST_CHROME}:{channel:'chrome'})});
    try{
      const page=await browser.newPage();await page.setContent(html);
      assert.equal(await page.locator('[data-frame-trace-event]').count(),12);
      assert.equal(await page.locator('[marker-end]').count(),4);
      assert(!await page.locator('body').innerText().then(text=>text.includes('thread-300(tid:300)')));
      await page.setContent(cpu);
      assert.equal(await page.locator('[data-frame-trace-event]').count(),9);
      assert.equal(await page.locator('[marker-end]').count(),0);
      console.log('PASS sandboxed Chrome SVG DOM: twelve original states/four exact arrows; CPU nine fixed states/zero arrows');
    }finally{await browser.close();}
  })().catch(error=>{console.error(error);process.exitCode=1;});
}
