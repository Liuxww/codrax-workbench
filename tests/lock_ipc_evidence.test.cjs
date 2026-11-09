'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={esc:String,displayNumber:value=>Number(value).toFixed(3)};vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function workerEvidence('),source.indexOf('  function analysisResultList(')),context);
assert.equal(context.workerEvidence({lock_group:['java_monitor','site'],lock_owners:[]}), '');
const cause={waiting_thread_id:100,investigation_detail:{id:'public-ipc:7',worker_tid:200,evidence_refs:[3,4],
  worker_analysis:[{states_ns:{running:12_000_000,runnable:3_000_000},
    running_conclusion:{status:'supported',function:'parcelDeserialize',impact_duration_ns:12_000_000}}]}};
const html=context.workerEvidence(cause);
for(const text of ['TID 100','TID 200','public-ipc:7','Running 12.000 ms','Runnable 3.000 ms','parcelDeserialize','3；4'])assert(html.includes(text),text);
assert.equal(context.workerEvidence({lock_owners:[{thread_id:9999,activity_reason:'owner_process_or_lifetime_unconfirmed'}]}), '');
require('../static/frame_trace_evidence.js');
const chart={source_id:'A',start_ns:0,end_ns:20_000_000,duration_ms:20,main_thread_key:'100',
 tracks:[100,200].map(tid=>({thread_id:tid,thread_key:String(tid),thread_name:'worker'+tid,kind:'state',
  events:[{id:'state-'+tid,name:'Running',start_ms:0,end_ms:20,depth:0}]})),
 relations:[{id:'ipc-7',kind:'ipc',source_id:'A',source_thread:'100',target_thread:'200',source_ms:2,target_ms:5,
  source_anchor_status:'lifecycle_endpoint',target_anchor_status:'lifecycle_endpoint'}],
 preview_selection:{schema:'native-preview-selection/1',source_id:'A',authoritative:true,
  fixed_thread_ids:[100],causal_thread_ids:[200],relation_ids:['ipc-7']}};
const rendered=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target:chart}});
assert(rendered.includes('marker-end='),'saved IPC request draws an arrow');
assert(rendered.includes('IPC请求'),'request remains distinct from wakeup');
console.log('PASS owner gaps, worker facts, typed IPC arrow');

const scheduled=context.workerEvidence({owner_analysis:[{thread_id:20,analysis:[{states_ns:{runnable:10_000_000},running_conclusion:{status:'supported',mechanism:'cpu_scheduling_delay'}}]}]});
assert.equal(scheduled,'');
