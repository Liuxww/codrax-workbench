// Execute the complete shipped script bundle, without replacing frame helpers.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {gzipSync}=require('node:zlib');
class Element {
  constructor(){this.value='';this.innerHTML='';this.textContent='';this.dataset={};this.style={};this.listeners={};this.classList={toggle(){}};}
  addEventListener(name,handler){this.listeners[name]=handler;}
  querySelector(){return null;}
  querySelectorAll(){return [];}
  scrollIntoView(){}
}
const assets=['frame_trace_evidence.js','resource_tables.js','report.js','local_trace.js'];
const traceWindow={start_ns:0,end_ns:1000000,tracks:[]};
const compressedWindow=gzipSync(JSON.stringify(traceWindow)).toString('base64');
async function checkReport(){
for(const initial of ['#frame','#overview'])for(const matched of [false,true])for(const sandboxed of [false,true])for(const readyState of ['loading','complete'])
for(const jump of (sandboxed && initial==='#frame' && readyState==='complete' ? [false,true] : [false])){
  const nodes=new Map(['frFilterApplication','frFilterTestCase','frFilterAtomicOperation','frFilterRootCause',
    'frFilterMatchStatus','frFilterBaselineStatus','frFilterMechanism','frSearch','frFirstCauseOnly','frameSort','frameList',
    'frameResultCount','frTraceEvidenceOnly','frTraceEvidenceCount','frCodraxAnalysisOnly','frCodraxAnalysisCount','framePager',
    'issueSearch','issueList','frViewSide','frameViewCount','frameViewCountLabel','frameObservedCount','baselineExcludedCount',
    'frameViewDescription'].map(id=>[id,new Element()]));
  const tab=new Element();tab.dataset.pageTarget='frame';
  const item={frame_key:'saved-frame',app_name:'app',target:{frame_display_name:'doFrame 1234',
    function_name:'Choreographer#doFrame',vsync_id:1234,frame_duration_ms:40,trace_url:'https://example.invalid/target.trace',
    analysis_results:[],agent_investigation:{status:'succeeded',result_status:'unknown',
      reason_code:'valid_model_root_cause_selection_unavailable',
      answer_markdown:'Public investigation <script>unsafe()</script>'}},baseline:matched?{frame_display_name:'doFrame 5678',
      function_name:'Choreographer#doFrame',vsync_id:5678,frame_duration_ms:20,analysis_results:[]}:null,
    baseline_match:{not_applicable:!matched,matched}};
  const domReady=[];
  const framePanel=new Element();
  nodes.set('frame-thumbnail-0',framePanel);
  const traceView=new Element();
  traceView.isConnected=true;
  traceView.removeAttribute=()=>{};
  framePanel.firstElementChild=traceView;
  framePanel.replaceChildren=()=>{traceView.innerHTML='';};
  const pagination={prev:new Element(),next:new Element()};
  nodes.get('framePager').querySelector=selector=>selector.includes('next')?pagination.next:pagination.prev;
  let traceReads=0;
  nodes.set('baseline-window',{type:'application/gzip',get textContent(){traceReads++;return compressedWindow;}});
  const document={getElementById:id=>nodes.get(id)||null,querySelectorAll:q=>q==='[data-page-target]'?[tab]:[],
    querySelector:()=>null,addEventListener(name,handler){if(name==='DOMContentLoaded')domReady.push(handler);},readyState};
  const messages=[];
  const context=vm.createContext({document,URLSearchParams,parent:{postMessage:data=>messages.push(data)},
    location:{hash:initial,search:sandboxed?'?feedback=1&frame_chat=1&load_id=online'+(jump?'&issue_side=baseline&issue_index=21&issue_key=unpaired-21':''):''},history:{replaceState(){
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
      special_frame_tags:i===0?[{id:'shader_compile'}]:[],
      analysis_results:[{root_cause:'Baseline CPU',status:'supported',evidence:'BASELINE_SAVED'}]},
    trace_evidence:i===0?{target:{_codrax_lazy_window:'baseline-window'}}:null,
    baseline_match:{not_applicable:true}
  }))}},console,atob,Blob,Response,DecompressionStream});
  for(const name of assets)vm.runInContext(fs.readFileSync(path.join(__dirname,'../static',name),'utf8'),context,{filename:name});
  const baselineTimeline=context.PerfSageFrameTraceEvidence.render({trace_evidence:{target:{
    start_ns:0,end_ns:1000000,tracks:[]}}},'baseline');
  assert.match(baselineTimeline,/基线版本/);
  assert.doesNotMatch(baselineTimeline,/目标版本/);
  domReady.forEach(handler=>handler());
  if(jump){
    assert.equal(nodes.get('frViewSide').value,'baseline');
    assert.equal(nodes.get('frSearch').value,'unpaired-21');
    assert.equal(nodes.get('frameResultCount').textContent,1);
    assert.match(nodes.get('frameList').innerHTML,/baselineFrame 21/);
    await nodes.get('frameList').listeners.click({target:{closest:s=>s==='[data-chat-card]'?{dataset:{chatCard:'0'}}:null}});
    assert.equal(messages.at(-1).type,'perfsage.frame-chat');
    assert.deepEqual({...messages.at(-1).frame},{section:'report',side:'baseline',index:21,key:'unpaired-21'});
    continue;
  }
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
  const detail=nodes.get('frameList').innerHTML;
  assert.equal(detail.includes('对此帧提问'),sandboxed);
  if(sandboxed){
    await nodes.get('frameList').listeners.click({target:{closest:s=>s==='[data-chat-card]'?{dataset:{chatCard:'0'}}:null}});
    const selected=messages.at(-1);
    assert.equal(selected.type,'perfsage.frame-chat');
    assert.equal(selected.load_id,'online');
    assert.equal(selected.vsync,1234);
    assert.deepEqual({...selected.frame},{section:'report',side:'target',index:0,key:'saved-frame'});
  }
  assert.doesNotMatch(detail,/data-frame-thumbnail|<svg/);
  assert.match(detail,/根因未确认/);
  assert.doesNotMatch(detail,/已完成调查，但未提交结构化根因/);
  assert.match(detail,/codrax agent 分析结果/);
  assert.match(detail,/Public investigation &lt;script&gt;unsafe\(\)&lt;\/script&gt;/);
  assert.doesNotMatch(detail,/<script>unsafe/);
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
  item.baseline_match={matched:false,not_applicable:true,comparison_exclusion:'missing_case',reason:'缺少同一用例'};
  matchFilter.value='unmatched';matchFilter.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,0);
  matchFilter.value='excluded';matchFilter.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,1);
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
  item.target.frame_display_name='ReceiveVsync 1234';
  search('frSearch','vsyncId:1234');
  assert.equal(nodes.get('frameResultCount').textContent,1);
  assert.match(nodes.get('frameList').innerHTML,/帧 ID：vsyncId:1234/);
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
  item.target.special_frame_tags.push(
    {id:'background_frame',evidence:'window_hidden',duration_ns:7500000},
    {id:'not_presented_frame',evidence:'dropped_surface_frame'},
    {id:'test_influenced_frame',evidence:'hidumper_frame_call',duration_ns:2000000},
    {id:'first_frame',evidence:'first_draw_marker'}
  );
  item.target.frame_information={nearby_events:[{side:'before',offset_ns:2000000,label:'ActivityResume'}],
    cpu_frequency:[{role:'main',thread_id:120,running_ns:4000000,covered_running_ns:3000000,
      domains:[{domain:4,min_khz:1000000,max_khz:2050000,caps_khz:[2050000]}]}]};
  for(const [query,badge] of [['后台帧',/后台帧.*7\.5\s*ms/],['未送显帧',/>未送显帧</],['测试影响帧',/测试影响帧.*2\s*ms/],['首帧',/>首帧</]]){
    search('frSearch',query);
    assert.equal(nodes.get('frameResultCount').textContent,1);
    assert.match(nodes.get('frameList').innerHTML,badge);
  }
  search('frSearch','');
  assert.equal(nodes.get('frameResultCount').textContent,1);
  const mechanism=nodes.get('frFilterMechanism');
  assert.match(mechanism.innerHTML,/<option value="">全部<\/option>/);
  assert.match(mechanism.innerHTML,/<option value="not_presented_frame">未送显帧<\/option>/);
  assert.match(mechanism.innerHTML,/<option value="first_frame">首帧<\/option>/);
  mechanism.value='first_frame';mechanism.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  const frameInfo=nodes.get('frameList').innerHTML;
  const frameInfoRegion=frameInfo.match(/<section class="frame-info-grid"[^>]*>([\s\S]*?)<\/section>/)?.[1];
  assert.ok(frameInfoRegion);
  assert.match(frameInfoRegion,/<details><summary>帧前后事件 <span>1 条<\/span>/);
  assert.match(frameInfoRegion,/<details><summary>CPU 与频率 <span>主线程频点覆盖 75%<\/span>/);
  assert.match(frameInfo,/class="trace-open-btn" href="https:\/\/example\.invalid\/target\.trace" target="_blank" rel="noopener noreferrer"/);
  assert.doesNotMatch(frameInfoRegion,/trace-open-btn|frame-mechanism-badge/);
  assert.match(frameInfo,/<strong>帧前<\/strong>.*>2\s*ms<\/strong>.*ActivityResume/);
  assert.doesNotMatch(frameInfo,/<strong>帧后<\/strong>/);
  assert.match(frameInfo,/频点覆盖 75%/);
  assert.match(frameInfo,/调频域 4 · 运行 1000 MHz ～ 2050 MHz；上限 2050 MHz/);
  item.target.frame_information.nearby_events=[{side:'after',offset_ns:2000000,label:'Draw callback'}];
  mechanism.listeners.change();
  assert.match(nodes.get('frameList').innerHTML,/<strong>帧后<\/strong>.*Draw callback/);
  assert.doesNotMatch(nodes.get('frameList').innerHTML,/<strong>帧前<\/strong>/);
  item.target.frame_information.nearby_events=[];
  mechanism.listeners.change();
  assert.doesNotMatch(nodes.get('frameList').innerHTML,/<summary>帧前后事件/);
  assert.match(nodes.get('frameList').innerHTML,/<summary>CPU 与频率/);
  mechanism.value='jit_compile';mechanism.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,matched?1:0,'match tags shown on the paired baseline');
  mechanism.value='background_frame';mechanism.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  search('frSearch','missing');assert.equal(nodes.get('frameResultCount').textContent,0);
  search('frSearch','1234');assert.equal(nodes.get('frameResultCount').textContent,1);
  mechanism.value='shader_compile';mechanism.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,0,'search cannot override the mechanism filter');
  mechanism.value='';mechanism.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  search('frSearch','');
  // First-cause search excludes supplementary conclusions and unrelated metadata.
  const firstOnly=nodes.get('frFirstCauseOnly');
  const originalTarget=item.target,originalMode=item.conclusion_mode,originalDifference=item.difference_results;
  const savedCauses=[{root_cause:'Primary CPU',evidence:'Primary evidence'},
    {root_cause:'Secondary IO',evidence:'Secondary evidence'}];
  item.target={...item.target,analysis_results:savedCauses,problem_causes:[{label:'Other problem'}]};
  // Keep both differences visible on a 40 ms frame (two levels and >= 2 ms impact).
  item.conclusion_mode='difference';item.difference_results=savedCauses.map(row=>({
    ...row,levels:['Rendering',row.root_cause],impact_duration_ns:3000000
  }));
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
  const baselineDetail=nodes.get('frameList').innerHTML;
  assert.match(baselineDetail,/基线版本/);
  assert.match(baselineDetail,/基线帧根因/);
  assert.match(baselineDetail,/BASELINE_SAVED/);
  assert.match(baselineDetail,/data-frame-thumbnail="0" aria-expanded="false"/);
  assert.doesNotMatch(baselineDetail,/<svg/);
  pagination.next.listeners.click();
  assert.equal(nodes.get('frameList').innerHTML.includes('反馈此帧问题'),sandboxed);
  if(sandboxed){
    await nodes.get('frameList').listeners.click({target:{closest:s=>s==='[data-feedback-card]'?{dataset:{feedbackCard:'1'}}:null}});
    const message=messages.at(-1);
    assert.equal(message.type,'perfsage.frame-feedback');
    assert.equal(message.load_id,'online');
    assert.equal(message.frame.side,'baseline');
    assert.equal(message.frame.index,21);
    assert.equal(message.frame.key,'unpaired-21');
    await nodes.get('frameList').listeners.click({target:{closest:s=>s==='[data-chat-card]'?{dataset:{chatCard:'1'}}:null}});
    assert.equal(messages.at(-1).type,'perfsage.frame-chat');
    assert.deepEqual(messages.at(-1).frame,message.frame);
  }
  assert.equal((nodes.get('frameList').innerHTML.match(/class="frame-card"/g)||[]).length,5);
  assert.doesNotMatch(nodes.get('frameList').innerHTML,/data-frame-thumbnail|<svg/);
  pagination.prev.listeners.click();
  assert.equal(traceReads,0);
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
  search('frSearch','');
  mechanism.value='shader_compile';mechanism.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,3,'mechanism filter preserves baseline frame weight');
  assert.equal(traceReads,0,'rendering, paging and filtering leave compressed Trace unread');
  const attrs={'aria-controls':'frame-thumbnail-0','aria-expanded':'false'};
  const button={dataset:{frameThumbnail:'0'},getAttribute:key=>attrs[key],setAttribute:(key,value)=>attrs[key]=value};
  const thumbnailClick={target:{closest:selector=>selector==='[data-frame-thumbnail]'?button:null}};
  await nodes.get('frameList').listeners.click(thumbnailClick);
  assert.equal(traceReads,1);
  assert.equal(attrs['aria-expanded'],'true');
  assert.match(traceView.innerHTML,/<svg/);
  assert.match(traceView.innerHTML,/基线版本/);
  await nodes.get('frameList').listeners.click(thumbnailClick);
  assert.equal(attrs['aria-expanded'],'false');
  const retained=traceView.innerHTML;
  assert.match(retained,/<svg/);
  traceView.innerHTML+='<!-- retained -->';
  await nodes.get('frameList').listeners.click(thumbnailClick);
  assert.equal(traceView.innerHTML,retained+'<!-- retained -->');
  await nodes.get('frameList').listeners.click(thumbnailClick);
  assert.match(nodes.get('frameList').innerHTML,/BASELINE_SAVED/);
  side.value='target';side.listeners.change();
  assert.equal(mechanism.value,'shader_compile');
  assert.equal(nodes.get('frSearch').value,'');
  assert.equal(nodes.get('frameResultCount').textContent,0,'keep a filter even when the other side has no match');
  mechanism.value='';mechanism.listeners.change();
  assert.equal(nodes.get('frameResultCount').textContent,1);
  const reverse=context.REPORT_DATA.frame.baseline_items[0];
  Object.assign(reverse,{comparison_direction:'baseline_to_target',baseline_match:{matched:true,baseline_priority:'jank'},
    baseline:{frame_display_name:'doFrame 7788',frame_status:'jank',frame_duration_ms:120,analysis_results:[]},
    difference_investigation:{status:'no_regression'}});
  side.value='baseline';side.listeners.change();
  const reverseHtml=nodes.get('frameList').innerHTML;
  assert.match(reverseHtml,/基线版本[\s\S]*目标版本[\s\S]*doFrame 7788/);
  assert.match(reverseHtml,/基线帧根因[\s\S]*目标帧根因[\s\S]*基线 − 目标/);
  assert.match(reverseHtml,/基线帧时长不高于目标/);
  assert.match(reverseHtml,/P1 目标丢帧/);
  Object.assign(reverse,{baseline:null,baseline_match:{matched:false}});
  side.listeners.change();
  assert.match(nodes.get('frameList').innerHTML,/未匹配目标/);
  assert.doesNotMatch(nodes.get('frameList').innerHTML,/按零记账/);
  reverse.baseline_match={matched:false,not_applicable:true,comparison_exclusion:'missing_case',reason:'目标缺少相同测试用例'};
  side.listeners.change();
  assert.equal(nodes.get('baselineExcludedCount').textContent,reverse.frame_count+' 帧不参与匹配');
  assert.match(nodes.get('frameList').innerHTML,/目标缺少相同测试用例/);
  assert.doesNotMatch(nodes.get('frameList').innerHTML,/未匹配目标/);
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
}
checkReport().catch(error=>{console.error(error);process.exitCode=1;});
