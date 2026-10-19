const assert=require('node:assert/strict');
require('../static/frame_trace_evidence.js');
const render=target=>globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target}});
const target={duration_ms:40,main_thread_key:'10',evidence_kind:'wakeup_chain',
  evidence_events:[{id:'wait',label:'等待'},{id:'worker-running',label:'工作状态'}],
  evidence_relations:['wake'],tracks:[
    {thread_key:'10',thread_name:'main',kind:'state',events:[
      {id:'wait',name:'Sleep',start_ms:10,end_ms:30},
      {id:'runnable',name:'Runnable',start_ms:30,end_ms:35}]},
    {thread_key:'20',thread_name:'worker',kind:'state',events:[
      {id:'worker-running',name:'Running',start_ms:0,end_ms:40}]},
    {thread_key:'20',thread_name:'worker',kind:'wakeup',events:[
      {id:'wake-point',name:'发出唤醒',start_ms:30,end_ms:30}]}],
  relations:[{id:'wake',kind:'wakeup',source_thread:'20',target_thread:'10',
    source_ms:30,target_ms:30,source_event_id:'worker-running',target_event_id:'wait',label:'wake'}]};
const before=JSON.stringify(target),html=render(target);
const rectY=name=>Number(html.match(new RegExp(`data-frame-trace-detail="[^"]* · ${name}：[^"]*"[^>]*><rect[^>]* y="([\\d.]+)"`))[1]);
const path=html.match(/<path d="M ([\d.]+) ([\d.]+) C [^"]*,([\d.]+) ([\d.]+)"[^>]* marker-end=/);
assert(path,'wake arrow rendered');
assert.equal(Number(path[1]),180+30/40*920);
assert.equal(Number(path[2]),rectY('Running')+9,'source is actual scheduler row');
assert.equal(Number(path[4]),rectY('Sleep')+9,'target is blocked row center');
assert(html.includes('stroke-width="3"'),'located narrow evidence remains visible');
assert(html.includes('发出唤醒')&&html.includes(' L '),'point evidence has a visible tick');
assert.equal(JSON.stringify(target),before);

const partial=structuredClone(target);
partial.evidence_events[1].ranges=[{start_ms:5,end_ms:7}];
const partialHtml=render(partial);
const range=partialHtml.match(/data-frame-trace-evidence-range="worker-running" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"/);
assert(range,'causal part has a visible outline separate from full state');
assert.equal(Number(range[1]),180+5/40*920);
assert.equal(Number(range[2]),2/40*920);

const near=structuredClone(target);
near.relations[0].target_event_id=undefined;
near.tracks[0].events[0].end_ms=29.95;
const missing=render(near);
assert(!missing.includes('marker-end='),'50us earlier wait is not falsely anchored');
assert(missing.includes('缺少可定位的事件端点'));

const badIdentity=structuredClone(target);
badIdentity.relations[0].target_event_id='worker-running';
badIdentity.tracks[0].events[0].name='Running';
assert(!render(badIdentity).includes('marker-end='),'another thread cannot supply target anchor');

const functionTarget=structuredClone(target);
functionTarget.tracks[0].kind='slice';
functionTarget.tracks[0].events=[{id:'wait',name:'ordinaryFunction',start_ms:10,end_ms:30,depth:0}];
assert(!render(functionTarget).includes('marker-end='),'a function ending at wake time is not a blocked-state proof');

const unbound=structuredClone(target);
delete unbound.relations[0].source_event_id;delete unbound.relations[0].target_event_id;
assert(render(unbound).includes('marker-end='),'legacy saved states support exact boundary fallback');
console.log('frame trace preview integrity: passed');
