const assert = require('node:assert/strict');
require('../static/frame_timeline.js');
function container(count) {
  const rows = Array.from({length:count}, (_,i)=>({dataset:{focusPage:String(Math.floor(i/3))},hidden:false}));
  const button = ()=>({disabled:false, handlers:[], addEventListener(_,fn){this.handlers.push(fn)},click(){this.handlers.forEach(fn=>fn())}});
  const prev=button(), next=button(), status={};
  return {dataset:{},rows,prev,next,status,
    querySelectorAll:()=>rows,
    querySelector:s=>({'[data-focus-prev]':prev,'[data-focus-next]':next,'[data-focus-status]':status}[s])};
}
const first=container(7), second=container(4);
const root={querySelectorAll:s=>s==='.problem-focus'?[first,second]:[]};
globalThis.PerfSageFrameTimeline.mount(root);
const visible=c=>c.rows.flatMap((r,i)=>r.hidden?[]:[i]);
assert.deepEqual(visible(first),[0,1,2]);
assert.equal(first.prev.disabled,true);
first.next.click();
assert.deepEqual(visible(first),[3,4,5]);
assert.deepEqual(visible(second),[0,1,2]);
first.next.click();
assert.deepEqual(visible(first),[6]);
assert.equal(first.next.disabled,true);
assert.match(first.status.textContent,/3 \/ 3/);
first.prev.click();
assert.deepEqual(visible(first),[3,4,5]);
globalThis.PerfSageFrameTimeline.mount(root);
assert.equal(first.next.handlers.length,1);
assert.deepEqual(visible(first),[3,4,5]);
console.log('Focus pagination passed');
