const assert = require('node:assert/strict');
require('../static/resource_tables.js');

function button() {
  return {disabled:false, handlers:[], addEventListener(type, fn) {
    assert.equal(type, 'click'); this.handlers.push(fn);
  }, click() { if (!this.disabled) this.handlers.forEach(fn => fn()); }};
}
function table(count) {
  const rows=Array.from({length:count}, (_,id)=>({id,hidden:false}));
  const previous=button(), next=button(), status={textContent:''};
  return {dataset:{},rows,previous,next,status,
    querySelectorAll(selector) { assert.equal(selector,'tbody > tr'); return rows; },
    querySelector(selector) { return {'[data-resource-page="previous"]':previous,
      '[data-resource-page="next"]':next,'[data-resource-page-status]':status}[selector]; }};
}
const long=table(12), other=table(8), exact=table(5), empty=table(0);
const root={querySelectorAll(selector) { assert.equal(selector,'.resource-table'); return [long,other,exact,empty]; }};
const visible=t=>t.rows.filter(r=>!r.hidden).map(r=>r.id);
globalThis.PerfSageResourceTables.mount(root);
assert.deepEqual(visible(long),[0,1,2,3,4]);
assert(long.previous.disabled);
assert(!long.next.disabled);
long.next.click();
assert.deepEqual(visible(long),[5,6,7,8,9]);
assert.equal(long.status.textContent,'第 2 / 3 页 · 共 12 条');
assert.deepEqual(visible(other),[0,1,2,3,4]); // Independent table state.
long.next.click();
assert.deepEqual(visible(long),[10,11]);
assert(long.next.disabled);
long.next.click();
assert.deepEqual(visible(long),[10,11]);
globalThis.PerfSageResourceTables.mount(root); // Reinitialization does not reset or duplicate handlers.
assert.equal(long.next.handlers.length,1);
assert.deepEqual(visible(long),[10,11]);
long.previous.click();
assert.deepEqual(visible(long),[5,6,7,8,9]);
long.previous.click();
assert.deepEqual(visible(long),[0,1,2,3,4]);
assert(long.previous.disabled);
other.next.click();
assert.deepEqual(visible(other),[5,6,7]);
assert(other.next.disabled);
assert(exact.previous.disabled && exact.next.disabled);
assert(empty.previous.disabled && empty.next.disabled);
assert.equal(empty.status.textContent,'第 1 / 1 页 · 共 0 条');
console.log('Resource pagination: independent five-row pages, bounds, empty and repeated mounts passed.');
