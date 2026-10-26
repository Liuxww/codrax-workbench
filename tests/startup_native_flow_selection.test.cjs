const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const handlers={};
const document={addEventListener(k,fn){(handlers[k]??=[]).push(fn);}};
const context={document};vm.createContext(context);
vm.runInContext(fs.readFileSync('static/frame_trace_evidence.js','utf8'),context);
const api=context.PerfSageFrameTraceEvidence;
const w={source_id:'s',start_ns:0,end_ns:100000000,duration_ms:100,main_thread_key:'7',
  tracks:[{thread_key:'7',kind:'state',events:[{id:'running',name:'Running',start_ms:0,end_ms:100}]}],relations:[],
  supply_bands:[{schema:'saved-supply-band/1',source_id:'s',thread_id:7,rank:2,impact_scope:'whole_startup',
    total_impact_ms:15,aggregation_ms:1,unknown:[],segments:[{start_ms:30,end_ms:60,cpu:1,
      frequency:1000000,min_frequency:1000000,max_frequency:1000000,reference_frequency:2000000,
      compute_scale:1,compute_ratio:.5,samples:1,estimated_impact_ms:15}]}],
  process_phase_model:'harmony-startup-process/1',overview_phases:[],
  overview_stages:[{label:'JsUIAbility::OnStart',start_ms:40,end_ms:50}],
  focus_regions:[{label:'root',start_ms:0,end_ms:100,duration_ms:58.24}]};
const html=api.render({trace_evidence:{startup:true,target:w}});
const key=html.match(/data-startup-focus-panel="([^"]+)"/)[1];
const local={},detail={},picker={},buttons=[{dataset:{region:'0'},setAttribute(){}}];
const panel={dataset:{startupFocusPanel:key},closest(){return null;},
  querySelectorAll(s){return s==='[data-startup-focus]'?buttons:[];},
  querySelector(s){return s==='.startup-focus-local'?local:s==='.startup-stage-detail'?detail:picker;}};
const node={dataset:{startupStage:key,stageIndex:'0'},closest(){return panel;}};
const target={closest(s){return s==='[data-startup-stage]'?node:null;}};
for(const h of handlers.click)h({target,type:'click'});
assert.equal(panel.startupSelection.start_ms,40);
assert(local.innerHTML.includes('40.00 ～ 50.00 ms'));
assert(!local.innerHTML.includes('0.00 ～ 100.00 ms'));
assert(detail.textContent.includes('JsUIAbility::OnStart'));
assert.equal(picker.value,'0');
assert(local.innerHTML.includes('data-frame-trace-supply-segment="1"'));
assert(local.innerHTML.includes('40.00～50.00 ms'));
assert(local.innerHTML.includes('原片段影响估算（已裁切显示）'));
assert(local.innerHTML.includes('整段影响估算 15.00 ms'));
console.log('native startup flow selection stays inside the selected flow range');
