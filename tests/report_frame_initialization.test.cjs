// Execute the complete shipped script bundle, without replacing frame helpers.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
class Element {
  constructor(){this.value='';this.innerHTML='';this.textContent='';this.dataset={};this.style={};this.listeners={};this.classList={toggle(){}};}
  addEventListener(name,handler){this.listeners[name]=handler;}
  querySelector(){return null;}
  querySelectorAll(){return [];}
  scrollIntoView(){}
}
const assets=['frame_trace_evidence.js','resource_tables.js','report.js','local_trace.js'];
for(const initial of ['#frame','#overview'])for(const matched of [false,true])for(const sandboxed of [false,true])for(const readyState of ['loading','complete']){
  const nodes=new Map(['frFilterApplication','frFilterTestCase','frFilterAtomicOperation','frFilterRootCause',
    'frFilterMatchStatus','frFilterBaselineStatus','frSearch','frFirstCauseOnly','frameSort','frameList',
    'frameResultCount','frTraceEvidenceOnly','frTraceEvidenceCount','frCodraxAnalysisOnly','frCodraxAnalysisCount','framePager',
    'issueSearch','issueList','frViewSide','frameViewCount','frameViewCountLabel','frameObservedCount',
    'frameViewDescription'].map(id=>[id,new Element()]));
  const tab=new Element();tab.dataset.pageTarget='frame';
  const item={frame_key:'saved-frame',app_name:'app',target:{frame_display_name:'doFrame 1234',
    function_name:'Choreographer#doFrame',vsync_id:1234,frame_duration_ms:40,
    analysis_results:[],agent_investigation:{status:'succeeded',result_status:'unknown',
      reason_code:'valid_model_root_cause_selection_unavailable',
      answer_markdown:'Public investigation <script>unsafe()</script>'}},baseline:matched?{frame_display_name:'doFrame 5678',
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
  ],operation_comparison:{rows:[{app_name:'app',agent_analysis:{frame_comparisons:[{
    status:'succeeded',answer_markdown:'Saved Codrax answer',target_frame:{observation_id:'saved-frame'},baseline_frames:[]
  }]}}]}},frame:{items:[item],baseline_items_available:true,baseline_items:Array.from({length:25},(_,i)=>({
    frame_key:'unpaired-'+i,app_name:'baseline-app',frame_count:i===0?3:1,
    target:{function_name:'baselineFrame '+i,frame_duration_ms:100-i,
      analysis_results:[{root_cause:'Baseline CPU',status:'supported',evidence:'BASELINE_SAVED'}]},
    trace_evidence:i===0?{target:{start_ns:0,end_ns:1000000,tracks:[]}}:null,
    baseline_match:{not_applicable:true}
  }))}},console});
  for(const name of assets)vm.runInContext(fs.readFileSync(path.join(__dirname,'../static',name),'utf8'),context,{filename:name});
  const baselineTimeline=context.PerfSageFrameTraceEvidence.render({trace_evidence:{target:{
    start_ns:0,end_ns:1000000,tracks:[]}}},'baseline');
  assert.match(baselineTimeline,/基线版本/);
  assert.doesNotMatch(baselineTimeline,/目标版本/);
  domReady.forEach(handler=>handler());
  if(initial==='#overview')tab.listeners.click();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  assert.equal(nodes.get('frCodraxAnalysisCount').textContent,1);
  nodes.get('frCodraxAnalysisOnly').checked=true;nodes.get('frCodraxAnalysisOnly').listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  nodes.get('frTraceEvidenceOnly').checked=true;nodes.get('frTraceEvidenceOnly').listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,0,'Codrax and Trace evidence filters intersect');
  nodes.get('frCodraxAnalysisOnly').checked=false;nodes.get('frCodraxAnalysisOnly').listeners.change();
  nodes.get('frTraceEvidenceOnly').checked=false;nodes.get('frTraceEvidenceOnly').listeners.change();
  assert.equal((nodes.get('frameList').innerHTML.match(/class="frame-card"/g)||[]).length,1);
  assert.match(nodes.get('frameList').innerHTML,/40/);
  assert.match(nodes.get('frameList').innerHTML,/已完成调查，但未提交结构化根因/);
  assert.match(nodes.get('frameList').innerHTML,/codrax agent 分析结果/);
  assert.match(nodes.get('frameList').innerHTML,/Public investigation &lt;script&gt;unsafe\(\)&lt;\/script&gt;/);
  assert.doesNotMatch(nodes.get('frameList').innerHTML,/<script>unsafe/);
  const matchFilter=nodes.get('frFilterMatchStatus');
  const originalMatch=item.baseline_match;
  for(const [match,expected] of [
    [{matched:true},1],[{matched:false,reference_only:true},1],
    [{matched:false},0],[{not_applicable:true},0]
  ]){
    item.baseline_match=match;
    matchFilter.value='matched';matchFilter.listeners.change();
    assert.equal(nodes.get('frameResultCount').textContent,expected,'matched filter includes operation references');
    matchFilter.value='unmatched';matchFilter.listeners.change();
    assert.equal(nodes.get('frameResultCount').textContent,!match.matched&&!match.reference_only&&!match.not_applicable?1:0);
  }
  item.baseline_match=originalMatch;
  matchFilter.value='';matchFilter.listeners.change();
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
  item.target.special_frame_tags=[{id:'gc_activity',evidence:'gc_dependency'}];
  if(matched)item.baseline.special_frame_tags=[{id:'jit_compile',evidence:'process_overlap'}];
  for(const query of ['GC 活动','gc活动']){
    search('frSearch',query);
    assert.equal(nodes.get('frameResultCount').textContent,1);
    assert.match(nodes.get('frameList').innerHTML,/GC 活动/);
  }
  search('frSearch','jit 编译');
  assert.equal(nodes.get('frameResultCount').textContent,matched ? 1 : 0);
  const firstCauseFilter=nodes.get('frFirstCauseOnly');
  firstCauseFilter.checked=true;firstCauseFilter.listeners.change();
  search('frSearch','GC 活动');
  assert.equal(nodes.get('frameResultCount').textContent,0);
  firstCauseFilter.checked=false;firstCauseFilter.listeners.change();
  search('frSearch','');
  assert.equal(nodes.get('frameResultCount').textContent,1);
  // First-cause search excludes supplementary conclusions and unrelated metadata.
  const firstOnly=nodes.get('frFirstCauseOnly');
  const originalTarget=item.target,originalMode=item.conclusion_mode,originalDifference=item.difference_results;
  const savedCauses=[{root_cause:'Primary CPU',evidence:'Primary evidence'},
    {root_cause:'Secondary IO',evidence:'Secondary evidence'}];
  item.target={...item.target,analysis_results:savedCauses,problem_causes:[{label:'Other problem'}]};
  item.conclusion_mode='difference';item.difference_results=savedCauses;
  search('frSearch','Secondary');assert.equal(nodes.get('frameResultCount').textContent,1);
  firstOnly.checked=true;firstOnly.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,0);
  for(const query of ['PRIMARY CPU','primary evidence']){
    search('frSearch',query);assert.equal(nodes.get('frameResultCount').textContent,1);
  }
  for(const query of ['Secondary evidence','Other problem','1234']){
    search('frSearch',query);assert.equal(nodes.get('frameResultCount').textContent,0);
  }
  search('frSearch','');assert.equal(nodes.get('frameResultCount').textContent,1);
  assert.equal(item.target.analysis_results.length,2,'saved conclusions remain intact');
  // A paired frame without difference conclusions searches its own first cause.
  item.conclusion_mode='single';item.difference_results=[];
  search('frSearch','primary evidence');assert.equal(nodes.get('frameResultCount').textContent,1);
  item.target.frame_local_observation={domain:'frame_local_absolute',root_cause:'Local observation',evidence:'Local evidence'};
  search('frSearch','primary');assert.equal(nodes.get('frameResultCount').textContent,0);
  search('frSearch','local evidence');assert.equal(nodes.get('frameResultCount').textContent,1);
  firstOnly.checked=false;firstOnly.listeners.change();
  search('frSearch','Secondary');assert.equal(nodes.get('frameResultCount').textContent,matched?0:1);
  item.target=originalTarget;item.conclusion_mode=originalMode;item.difference_results=originalDifference;
  search('frSearch','');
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
  const side=nodes.get('frViewSide');side.value='baseline';side.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,27,'baseline weights include unpaired frames');
  assert.equal(nodes.get('frameViewCount').textContent,25,'located baseline records');
  assert.equal((nodes.get('frameList').innerHTML.match(/class="frame-card"/g)||[]).length,20);
  assert.match(nodes.get('framePager').innerHTML,/1 \/ 2/);
  assert.match(nodes.get('frameList').innerHTML,/基线版本/);
  assert.match(nodes.get('frameList').innerHTML,/基线帧根因/);
  assert.match(nodes.get('frameList').innerHTML,/BASELINE_SAVED/);
  assert.match(nodes.get('frFilterRootCause').innerHTML,/Baseline CPU/);
  assert.doesNotMatch(nodes.get('frameList').innerHTML,/目标版本|未匹配基线|差异分析/);
  assert.equal(nodes.get('frameSort').value,'target_duration_desc');
  assert.equal(nodes.get('frTraceEvidenceCount').textContent,1);
  nodes.get('frTraceEvidenceOnly').checked=true;nodes.get('frTraceEvidenceOnly').listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,3,'baseline evidence-only count uses baseline weight');
  nodes.get('frTraceEvidenceOnly').checked=false;nodes.get('frTraceEvidenceOnly').listeners.change();
  nodes.get('frCodraxAnalysisOnly').checked=true;nodes.get('frCodraxAnalysisOnly').listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,0,'no saved Codrax answer does not pass the filter');
  nodes.get('frCodraxAnalysisOnly').checked=false;nodes.get('frCodraxAnalysisOnly').listeners.change();
  search('frSearch','baselineFrame 24');assert.equal(nodes.get('frameResultCount').textContent,1);
  search('frSearch','1234');assert.equal(nodes.get('frameResultCount').textContent,0);
  side.value='target';side.listeners.change();
  assert.equal(nodes.get('frSearch').value,'');
  assert.equal(nodes.get('frameResultCount').textContent,1);
  // Missing historical inventory is distinguishable from an empty baseline.
  context.REPORT_DATA.frame.baseline_items_available=false;
  context.REPORT_DATA.frame.baseline_items=[];
  side.value='baseline';side.listeners.change();
  assert.match(nodes.get('frameList').innerHTML,/未保存完整基线丢帧卡片/);
  assert.equal(nodes.get('frameViewCount').textContent,'不可用');
  context.REPORT_DATA.frame.baseline_items_available=true;
  side.listeners.change();assert.match(nodes.get('frameList').innerHTML,/暂无已保存的基线丢帧记录/);
}
console.log('Complete report bundle: navigation and both search inputs work offline and in an opaque-origin sandbox');
