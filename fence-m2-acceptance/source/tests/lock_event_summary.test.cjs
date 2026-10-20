const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const context={};vm.createContext(context);
vm.runInContext(source.slice(source.indexOf('  function groupLockEvents('),source.indexOf('  function compactCauseEvidence(')),context);
const event=(owner,start,end)=>({lock_kind:'art_runtime_lock',lock_name:'InternTable lock',thread_id:7,
  owner_tid:owner,owner_thread_name:'Worker',start_ns:start,end_ns:end,marker:'Lock contention'});
const events=[event(28600,0,100000),event(28600,50000,200000),event(28205,300000,330000)];
const before=JSON.stringify(events),groups=context.groupLockEvents(events);
assert.equal(groups.length,2);assert.equal(groups[0].count,2);assert.equal(groups[0].wall_duration_ms,.2);
assert.equal(groups[1].wall_duration_ms,.03);assert.equal(JSON.stringify(events),before);
assert.equal(context.groupLockEvents([...events,events[0]])[0].count,2);
assert.equal(context.groupLockEvents([events[0],{...events[0],thread_id:8}]).length,2);
assert.equal(context.groupLockEvents([events[0],{...events[0],lock_name:'thread list lock'}]).length,2);
assert.equal(context.groupLockEvents([events[0],{...events[1],end_ns:null}])[0].wall_duration_ms,null);
assert.equal(context.groupLockEvents([events[0],{...events[0],wait_location:'Another.java:10'}]).length,2);
console.log('Lock evidence grouping, interval union, identity and missing timestamps: passed');
