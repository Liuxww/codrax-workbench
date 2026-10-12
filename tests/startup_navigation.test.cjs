const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const listeners = {};
class Element {
  constructor(dataset = {}) { this.dataset=dataset; this.children=[]; this.attrs={}; this.hidden=false; this.classList={toggle(){}}; }
  append(child) { this.children.push(child); }
  setAttribute(k,v) { this.attrs[k]=v; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(k,fn) { (this.events ||= {})[k]=fn; }
  querySelector(selector) { return selector==='summary'?(this.summary || null):null; }
  before(label) { this.label=label; }
  get options() { return this.children; }
  closest(selector) { return selector==='article'?(this.article || this):(this.page || this); }
  scrollIntoView() {}
  dispatchEvent(event) { event.target=this; listeners[event.type]?.(event); }
}
const overview=new Element(), details=new Element(); overview.id='overview';details.id='details';
const sidebar=new Element(); sidebar.querySelectorAll=()=>sidebar.children;
function instance(id) {
  const article=new Element({startupInstance:'app'}); article.id=id;article.page=details;
  article.panels=[new Element({startupCauseTitle:'draw高负载',startupProblemStart:'0',startupProblemEnd:'10'}),
    new Element({startupCauseTitle:'供给不足',startupProblemStart:'20',startupProblemEnd:'30'})];
  article.panels.forEach(panel=>panel.article=article);
  article.querySelectorAll=()=>article.panels;
  return article;
}
const instances=[instance('startup-0'),instance('startup-1')];
const document={
  querySelectorAll(selector){return selector==='[data-startup-instance]'?instances:selector.includes('report-page')?[overview,details]:[];},
  querySelector(){return sidebar;},
  createElement(){return new Element();},createTextNode(text){return text;},
  addEventListener(k,fn){listeners[k]=fn;},
  getElementById(id){return [overview,details,...instances].find(x=>x.id===id);}
};
const location={hash:'#details'},window={addEventListener(k,fn){listeners[k]=fn;},scrollTo(){}};
vm.runInNewContext(fs.readFileSync('static/startup_navigation.js','utf8'),{document,location,window,CustomEvent:class{constructor(type,options){this.type=type;Object.assign(this,options);}}});
assert.equal(sidebar.children.length,2);
assert.equal(sidebar.children[1].textContent,'app · 第2次启动');
assert.equal(instances[0].hidden,false);assert.equal(instances[1].hidden,true);
location.hash='#startup-1';listeners.hashchange();
assert.equal(instances[0].hidden,true);assert.equal(instances[1].hidden,false);
assert.equal(sidebar.children[1].attrs['aria-current'],'true');
const article=instances[1],panels=article.panels;
assert.ok(panels.every(panel=>!panel.label));
assert.ok(panels.every(panel=>panel.hidden));
listeners['startup-focus-selection']({target:article,detail:{label:'供给不足',start_ms:20,end_ms:30}});
assert.equal(panels[0].hidden,true);assert.equal(panels[1].hidden,false);
listeners['startup-stage-selection']({target:article,detail:{stage:{start_ms:0,end_ms:12}}});
assert.equal(panels[0].hidden,false);assert.equal(panels[1].hidden,true);
listeners['startup-stage-selection']({target:article,detail:{stage:{start_ms:40,end_ms:50}}});
assert.ok(panels.every(panel=>panel.hidden));
// A baseline interval can lie outside the target interval. Use the paired
// cause identity, not the baseline coordinates, to select target details.
listeners['startup-stage-selection']({target:article,detail:{stage:{start_ms:100,end_ms:120},labels:['供给不足']}});
assert.equal(panels[0].hidden,true);assert.equal(panels[1].hidden,false);
listeners['startup-stage-selection']({target:article,detail:{stage:{start_ms:0,end_ms:30},labels:[]}});
assert.ok(panels.every(panel=>panel.hidden));
listeners['startup-stage-selection']({target:article,detail:{stage:null}});
listeners['startup-stage-selection']({target:article,detail:{stage:{start_ms:0,end_ms:30},overview:true}});
assert.ok(panels.every(panel=>panel.hidden));
listeners['startup-focus-selection']({target:article,detail:{label:'供给不足',start_ms:20,end_ms:30}});
assert.equal(panels[0].hidden,true);assert.equal(panels[1].hidden,false);
console.log('startup sidebar / root evidence / stage and focus selection: passed');
// The chart enhancer is optional; navigation above worked without that script.
// When available, truncation changes display only, never the causal identity.
instances.forEach(article=>article.panels.forEach(panel=>{
  panel.summary=new Element();panel.summary.textContent=panel.dataset.startupCauseTitle;
}));
vm.runInNewContext(fs.readFileSync('static/startup_navigation.js','utf8'),{
  document,location,window,PerfSageFrameTraceEvidence:{causeTitle:text=>text.slice(0,3)},
  CustomEvent:class{constructor(type,options){this.type=type;Object.assign(this,options);}}
});
assert.equal(instances[0].panels[0].summary.textContent,'dra');
assert.equal(instances[0].panels[0].summary.title,'draw高负载');
assert.equal(instances[0].panels[0].dataset.startupCauseTitle,'draw高负载');
