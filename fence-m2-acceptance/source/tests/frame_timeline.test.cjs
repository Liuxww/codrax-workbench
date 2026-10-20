const assert = require('node:assert/strict');
require('../static/frame_timeline.js');
function element(dataset={}) {
  return {dataset, handlers:{}, attrs:{}, addEventListener(event,handler) {
    (this.handlers[event] ||= []).push(handler);
  }, setAttribute(key,value) {this.attrs[key]=value;},
  trigger(event,detail={}) {(this.handlers[event]||[]).forEach(handler=>handler(detail));}};
}
function trial() {
  const detail={open:false};
  const select=element(); select.value='0';
  const panels=[0,1,2].map(index=>({...element({timelinePanel:String(index)}),hidden:false}));
  const marks=[0,1,2].map(index=>element({timelineSelect:String(index)}));
  return {dataset:{},select,panels,marks,detail,
    querySelector(selector) {return selector==='.timeline-optional-detail' ? detail : select;},
    querySelectorAll(selector) {return selector==='[data-timeline-panel]' ? panels : marks;}};
}
const first=trial(), second=trial();
const root={querySelectorAll:selector=>selector==='.timeline-trial'?[first,second]:[]};
const visible=t=>t.panels.filter(panel=>!panel.hidden).map(panel=>panel.dataset.timelinePanel);
PerfSageFrameTimeline.mount(root);
assert.equal(first.detail.open,false);
assert.deepEqual(visible(first),['0']);
first.select.value='2'; first.select.trigger('change');
assert.deepEqual(visible(first),['2']);
assert.deepEqual(visible(second),['0']);
first.marks[1].trigger('click');
assert.equal(first.detail.open,true);
assert.equal(second.detail.open,false);
assert.equal(first.select.value,'1');
assert.deepEqual(visible(first),['1']);
let prevented=false;
first.marks[0].trigger('keydown',{key:'Enter',preventDefault(){prevented=true;}});
assert(prevented);
assert.deepEqual(visible(first),['0']);
assert.equal(first.marks[0].attrs['aria-pressed'],'true');
PerfSageFrameTimeline.mount(root);
assert.equal(first.select.handlers.change.length,1);
first.select.value='invalid'; first.select.trigger('change');
assert.deepEqual(visible(first),['0']);
console.log('Timeline controls: independent panels, mouse/keyboard, bounds and repeated mounts passed.');
