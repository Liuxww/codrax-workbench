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
for(const initial of ['#frame','#overview'])for(const matched of [false,true])for(const sandboxed of [false,true])for(const readyState of ['loading','complete']){
  const nodes=new Map(['frFilterApplication','frFilterTestCase','frFilterAtomicOperation','frFilterRootCause',
    'frFilterMatchStatus','frFilterBaselineStatus','frSearch','frameSort','frameList',
    'frameResultCount','frTraceEvidenceOnly','frTraceEvidenceCount','framePager',
    'issueSearch','issueList'].map(id=>[id,new Element()]));
  const tab=new Element();tab.dataset.pageTarget='frame';
  const item={frame_key:'saved-frame',app_name:'app',target:{frame_display_name:'doFrame 1234',
    function_name:'Choreographer#doFrame',vsync_id:1234,frame_duration_ms:40,
    analysis_results:[]},baseline:matched?{frame_display_name:'doFrame 5678',
      function_name:'Choreographer#doFrame',vsync_id:5678,frame_duration_ms:20,analysis_results:[]}:null,
    baseline_match:{not_applicable:!matched,matched}};
  const domReady=[];
  const document={getElementById:id=>nodes.get(id)||null,querySelectorAll:q=>q==='[data-page-target]'?[tab]:[],
    querySelector:()=>null,addEventListener(name,handler){if(name==='DOMContentLoaded')domReady.push(handler);},readyState};
  const context=vm.createContext({document,location:{hash:initial},history:{replaceState(){
    if(sandboxed)throw Object.assign(new Error('Sandboxed document has an opaque origin'),{name:'SecurityError'});
  }},window:{addEventListener(){}},REPORT_DATA:{overview:{issue_list:[
    {root_cause:'CPU busy',app_name:'app',representative_frame_keys:['saved-frame'],main_atom_operations:[
      {app_name:'抖音',test_scene_name:'case1',atom_scene_operation:'抖音启动',affected_frames:1},
      {app_name:'抖音',test_scene_name:'case1',atom_scene_operation:'抖音关闭',affected_frames:2},
      {app_name:'抖音',test_scene_name:'case2',atom_scene_operation:'抖音启动',affected_frames:4}
    ]},
    {root_cause:'IO wait',app_name:'other',representative_frame_keys:[]}
  ]},frame:{items:[item]}},console});
  for(const name of assets)vm.runInContext(fs.readFileSync(path.join(__dirname,'../static',name),'utf8'),context,{filename:name});
  domReady.forEach(handler=>handler());
  if(initial==='#overview')tab.listeners.click();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  assert.equal((nodes.get('frameList').innerHTML.match(/class="frame-card"/g)||[]).length,1);
  assert.match(nodes.get('frameList').innerHTML,/40/);
  const search=(id,value)=>{const node=nodes.get(id);node.value=value;node.listeners.input({type:'input'});};
  for(const query of ['1234','doFrame 1234','DOFRAME 1234']){
    search('frSearch',query);
    assert.equal(nodes.get('frameResultCount').textContent,1,`visible frame identity: ${query}`);
    assert.match(nodes.get('frameList').innerHTML,/doFrame 1234/);
  }
  search('frSearch','5678');
  assert.equal(nodes.get('frameResultCount').textContent,matched?1:0);
  // Saved reports can have a numeric Vsync ID without a preformatted display name.
  delete item.target.frame_display_name;
  search('frSearch','1234');
  assert.equal(nodes.get('frameResultCount').textContent,1,'raw numeric Vsync ID');
  item.target.frame_display_name='doFrame 1234';
  search('frSearch','missing');
  assert.equal(nodes.get('frameResultCount').textContent,0);
  search('frSearch','APP');
  assert.equal(nodes.get('frameResultCount').textContent,1);
  search('frSearch','');
  assert.equal(nodes.get('frameResultCount').textContent,1);
  search('issueSearch','CPU');
  assert.match(nodes.get('issueList').innerHTML,/CPU busy/);
  const issueMarkup=nodes.get('issueList').innerHTML;
  assert.match(issueMarkup,/<div>抖音\/抖音启动\/5帧<\/div><div>抖音\/抖音关闭\/2帧<\/div>/);
  assert(issueMarkup.indexOf('class="issue-evidence"')<issueMarkup.indexOf('class="issue-path"'));
  assert.doesNotMatch(issueMarkup,/case1|case2/);
  assert.doesNotMatch(nodes.get('issueList').innerHTML,/IO wait/);
  search('issueSearch','missing');
  assert.match(nodes.get('issueList').innerHTML,/没有符合当前筛选条件的问题/);
  search('issueSearch','');
  assert.match(nodes.get('issueList').innerHTML,/IO wait/);
}
console.log('Complete report bundle: navigation and both search inputs work offline and in an opaque-origin sandbox');
