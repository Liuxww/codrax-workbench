// Execute the complete shipped script bundle, without replacing frame helpers.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
class Element {
  constructor(){this.value='';this.innerHTML='';this.textContent='';this.dataset={};this.style={};this.listeners={};this.classList={toggle(){}};}
  addEventListener(name,handler){this.listeners[name]=handler;}
  querySelector(){return null;}
  querySelectorAll(){return [];}
  scrollIntoView(){}
}
const assets=['frame_trace_evidence.js','resource_tables.js','frame_timeline.js','report.js','local_trace.js'];
for(const initial of ['#frame','#overview'])for(const matched of [false,true]){
  const nodes=new Map(['frFilterApplication','frFilterTestCase','frFilterAtomicOperation','frFilterRootCause',
    'frFilterMatchStatus','frFilterBaselineStatus','frSearch','frameSort','frameList',
    'frameResultCount','frTraceEvidenceOnly','frTraceEvidenceCount','framePager'].map(id=>[id,new Element()]));
  const tab=new Element();tab.dataset.pageTarget='frame';
  const item={frame_key:'saved-frame',app_name:'app',target:{frame_display_name:'42',frame_duration_ms:40,
    analysis_results:[]},baseline:matched?{frame_duration_ms:20,analysis_results:[]}:null,
    baseline_match:{not_applicable:!matched,matched}};
  const document={getElementById:id=>nodes.get(id)||null,querySelectorAll:q=>q==='[data-page-target]'?[tab]:[],
    querySelector:()=>null,addEventListener(){},readyState:'loading'};
  const context=vm.createContext({document,location:{hash:initial},history:{replaceState(){}},
    window:{addEventListener(){}},REPORT_DATA:{overview:{},frame:{items:[item]}},console});
  for(const name of assets)vm.runInContext(fs.readFileSync(path.join(__dirname,'../static',name),'utf8'),context,{filename:name});
  if(initial==='#overview')tab.listeners.click();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  assert.equal((nodes.get('frameList').innerHTML.match(/class="frame-card"/g)||[]).length,1);
  assert.match(nodes.get('frameList').innerHTML,/40/);
}
console.log('Complete report initialization and frame navigation render single and paired cards');
