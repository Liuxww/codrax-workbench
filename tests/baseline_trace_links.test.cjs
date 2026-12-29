const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/report.js', 'utf8');
const context = vm.createContext({esc: String, executionByFrame: new Map()});
vm.runInContext(source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation(')),context);
const between = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));
vm.runInContext(between('  function unmatchedPanel(', '\n  }') + '\n  }', context);
vm.runInContext(between('  function baselineTraceButtons(', '  function cpuStageContext('), context);
const urls = ['https://viewer.example/one', 'https://viewer.example/two'];
const traces = urls.map((trace_url,index) => ({trace_url,source_id:['a','b'][index]}));
const html = context.unmatchedPanel({matched:false, reason:'没有对应帧'}, [...traces, traces[0]]);
assert(html.includes('没有对应帧'));
assert(!html.includes('当前报告未提供'));
assert.match(context.unmatchedPanel({matched:false}), /当前报告未提供同一用例、同一执行 ID、同一操作的基线 Trace 链接/);
assert(!html.includes('match-conditions'));
const target={recorded_application:'main',inferred_application:'com.real.shop',thread_name:'main',thread_role:'main',thread_id:100,platform:'guest',frame_type:'doFrame'};
const peer={recorded_application:'com.other.app',thread_name:'RenderThread',thread_role:'worker',thread_id:200,platform:'harmony',frame_type:'ReceiveVsync',rejection:'目标与基线帧平台不同'};
const evidence=context.unmatchedPanel({matched:false,reason:'帧平台不同或应用名不一致',
  matching_conditions:{target,baselines:[peer,{...peer,thread_id:300,rejection:'应用名不一致'}]}},traces);
for(const label of ['实际应用名','未确定（原始值 main）','推断应用名','com.real.shop','com.other.app','线程名','RenderThread','线程角色','主线程','工作线程','目标与基线帧平台不同','查看其余 1 组基线线程','基线 2','300']){
  assert(evidence.includes(label),label);
}
assert.match(context.unmatchedPanel({matching_conditions:{target,baselines:[]}}),/未取得该操作的基线线程信息/);
const same={...target,source_id:'right',thread_id:200};
const peers=[{...peer,source_id:'left'},same];
const panel=context.unmatchedPanel({reason:'对应阶段内的基线帧检测状态均不可用',
  matching_conditions:{target,baselines:peers}},traces,false,{baseline_source:'right',baseline_tid:200});
assert.match(panel.split('<details>')[0],/基线 1（阶段图线程）/);
assert.ok(panel.indexOf('对应阶段内的基线帧检测状态均不可用')<panel.indexOf('<details>'));
assert.ok(panel.indexOf('目标与基线帧平台不同')>panel.indexOf('<details>'));
assert.equal(peers[0].source_id,'left');
Object.assign(context, {frameDisplayName:()=>'81', frameComparisonButton:()=>'', frameMechanismBadges:()=>'',
  frameInformation:()=>'', schedulerMetrics:()=>'', kv:()=>'', frameIdentityLabel:()=>81,
  frame:{candidate_details:{}}, analysisResultList:()=>'', targetFrameAnalysis:()=>'', cpuStageContext:()=>''});
vm.runInContext(between('const radarTypes=', '  function unmatchedPanel('), context);
vm.runInContext(between('  function pairedFrameAnalysis(', '  function frameCard('), context);
vm.runInContext(between('  function frameCard(', '  async function renderFrameThumbnail('), context);
vm.runInContext(between('  function executionCoverageLabel(', '  function operationCell('), context);
const gapCard=context.frameCard({target:{},baseline:null,baseline_match:{matched:false},
  unbound_operation:{side:'baseline',execution_id:'1',index_count:4,reference_count:10,missing_ranges:[[5,10]]}},0);
assert(gapCard.includes('执行 ID 未提供 · 未绑定操作 · 目录覆盖 4/10，缺失操作序号 5–10'));
const labeled={target:{},app_name:'应用',test_scene_name:'用例',atom_scene_operation:'3、滑动'};
assert(context.frameCard({...labeled,display_execution_id:'A-17'},0).includes('应用 · 用例 · 执行 ID A-17 · 3、滑动'));
assert(context.frameCard({...labeled,capture_label:'采集目录'},0).includes('执行 ID 未提供（原始采集 采集目录） · 3、滑动'));
const card = context.frameCard({target:{}, baseline:null, baseline_match:{matched:false, reason:'没有对应帧'},
  baseline_traces:traces}, 0);
assert(card.includes(html) && card.includes('未匹配基线'));
const links = [...html.matchAll(/<a class="trace-open-btn" href="([^"]+)" target="_blank"/g)];
assert.deepEqual(links.map(match => match[1]), urls);
context.location = {pathname:'/api/workbench/v1/artifacts/example/online'};
assert.equal((context.unmatchedPanel({}, traces).match(/target="_blank" rel="noopener noreferrer"/g) || []).length, 2);
assert.match(context.traceOpenButton(traces[0]), /href="https:\/\/viewer\.example\/one" target="_blank" rel="noopener noreferrer"/);
assert.match(context.traceOpenButton({}), /disabled/);
assert(!context.unmatchedPanel({matched:false}, []).includes('href='));

const matched = {target:{}, baseline:{vsync_id:82,trace_url:urls[1]},
  baseline_match:{matched:true}, baseline_traces:traces};
function checkFrame(item, marked, expected=urls) {
  const html = context.frameCard(item, 0, 0);
  const anchors = [...html.matchAll(/<a [^>]*href="([^"]+)" target="_blank" rel="noopener noreferrer">(.*?)<\/a>/g)];
  assert.deepEqual(anchors.map(m=>m[1]), expected);
  assert.deepEqual(anchors.filter(m=>m[2].includes('匹配帧')).map(m=>m[1]), marked?[marked]:[]);
  assert.deepEqual(anchors.filter(m=>m[0].includes('trace-matched')).map(m=>m[1]), marked?[marked]:[]);
  assert(!html.includes('· 参考帧'));
  anchors.forEach((m,index)=>assert(m[2].startsWith('打开 Trace'+(expected.length>1?' '+(index+1):''))));
}
checkFrame(matched, urls[1]);
checkFrame({...matched, baseline_traces:[...traces,traces[1]]}, urls[1]);
checkFrame({...matched, baseline_traces:[traces[0]]}, urls[1]);
checkFrame({...matched, baseline_traces:undefined}, urls[1], [urls[1]]);
checkFrame({...matched, baseline_match:{reference_only:true}}, urls[1]);
checkFrame({...matched, baseline:{vsync_id:82}}, null);
checkFrame({...matched, baseline:{vsync_id:82,source_id:'b'}}, urls[1]);
checkFrame({...matched, baseline:null,baseline_match:{matched:false}}, null);
const reviewed = {...matched, baseline:null, operation_frame_match:{
  candidates:[{frame_id:83, source_id:'b', detail_key:'second'}]}};
checkFrame(reviewed, urls[1]);
checkFrame({...reviewed, operation_frame_match:{candidates:[{frame_id:83}]}}, null);
// The online projection may strip a local detail URL. The admitted candidate
// still identifies its capture even when the detail has no source of its own.
context.frame.candidate_details.second = {baseline:{vsync_id:83,trace_url:''}};
checkFrame(reviewed, urls[1]);
context.frame.candidate_details.second = {baseline:{vsync_id:83,trace_url:urls[1]}};
checkFrame(reviewed, urls[1]);
context.frame.candidate_details.first = {baseline:{vsync_id:84,trace_url:urls[0]}};
reviewed.operation_frame_match.candidates.push({frame_id:84,detail_key:'first'});
context.frame.candidate_details.second = {baseline:{vsync_id:83,trace_url:''}};
checkFrame(reviewed, urls[1]);
context.reviewed = reviewed;
vm.runInContext('candidateSelections.set(reviewed,1)',context);
checkFrame(reviewed, urls[0]);

// A saved ranked clue is visible even if no operation summary ran. A broader
// measured window aliases one physical frame, not another capture's same ID.
const clue={source_id:'b',thread_id:5,start_ns:20,end_ns:30,frame_id:82,state:0,rank:1,score:.7};
const saved={...matched,baseline_match:{...matched.baseline_match,baseline_priority:'radar_normal'},baseline:{...matched.baseline,source_id:'b',thread_id:5,start_ns:10,end_ns:30},
  preanalysis_candidates:[clue,{...clue,source_id:'a',rank:2,state:1,score:.65,baseline_priority:'jank'}],
  target:{frame_duration_ms:80},conclusion_mode:'difference',
  difference_results:[{root_cause:'高负载·pair only',impact_duration_ns:8000000}]};
context.displayNumber=String;
context.analysisResultList=()=>'<p>pair only</p>';
context.saved=saved;
const snapshot=JSON.stringify(saved);
assert(context.frameCard(saved,0,0).includes('P2 有雷达'));
for(const [priority,label] of [['long_ordinary','P3 较长普通帧'],['ordinary','P4 普通帧']]){
  assert(context.frameCard({...saved,baseline_match:{...saved.baseline_match,baseline_priority:priority}},0,0).includes(label));
}
const options=context.baselineOptions(saved,null);
assert.equal(options.length,2);
assert(options[0].original);
const narrower={...saved,baseline:{...saved.baseline,start_ns:21,end_ns:29}};
assert.equal(context.baselineOptions(narrower,null).length,2);
const separate={...saved,baseline:{...saved.baseline,start_ns:30,end_ns:40}};
assert.equal(context.baselineOptions(separate,null).length,3);
assert(context.frameCard(saved,0,0).includes('pair only'));
vm.runInContext('candidateSelections.set(saved,1)',context);
checkFrame(saved,urls[1]);
const switched=context.frameCard(saved,0,0);
assert(switched.includes('P1 基线丢帧')&&!switched.includes('P2 有雷达'));
assert(switched.includes('预分析排名 2')&&switched.includes('65.0%')&&!switched.includes('pair only'));
assert.equal(JSON.stringify(saved),snapshot);
Object.assign(context,{frs:{},frEvidence:null,frCodrax:null,switchFrameSide(){},showPage(){},
  focusedReportFrame:null,frameComparisonIndex:new Map(),frameComparisonKey:()=>''});
vm.runInContext(between('  function focusReportFrame(', '  // Page navigation'),context);
context.focusReportFrame('saved',true,saved,'target',true);
assert.equal(context.candidateIndex(saved),0);
assert(context.frameCard(saved,0,0).includes('pair only'));
const withTarget={...saved,target:{source_id:'b'},target_traces:[...traces,traces[1]]};
context.withTarget=withTarget;
for(const selection of [0,1]){
  vm.runInContext('candidateSelections.set(withTarget,'+selection+')',context);
  const panel=context.frameCard(withTarget,0,0).split('<article class="version-panel baseline">')[0];
  assert.deepEqual([...panel.matchAll(/href="([^"]+)"/g)].map(m=>m[1]),urls);
  assert(panel.includes('打开 Trace 2 · 目标帧'));
  assert.equal((panel.match(/trace-matched/g)||[]).length,1);
  assert(!panel.includes('· 匹配帧'));
}
const single=context.frameCard({target:{source_id:'a'},target_traces:traces,
  baseline_match:{not_applicable:true}},0,0);
assert(single.includes('打开 Trace 1 · 目标帧') && single.includes('打开 Trace 2</a>'));
const missing={...saved,baseline:null,baseline_match:{matched:false,reason:'采集缺口'}};
assert(context.frameCard(missing,0,0).includes(context.unmatchedPanel(missing.baseline_match,traces)));
assert(context.frameCard(missing,0,0).includes('采集缺口'));
for(const [comparison_exclusion,title] of [['business_step_only','仅对比业务步骤'],['missing_operation','数据缺口']]){
  const match={matched:false,not_applicable:true,comparison_exclusion,reason:'核对明细'};
  const card=context.frameCard({target:{},baseline_match:match},0,0);
  assert(card.includes(title)&&card.includes('核对明细')&&card.includes('不参与匹配'));
  assert(!card.includes('未找到可靠匹配帧')&&!card.includes('未匹配基线'));
  assert(context.unmatchedPanel(match,traces).includes(urls[0]));
}
const alternative={...clue,frame_id:91,original_selection:true};
delete alternative.rank;
const group={...missing,operation_frame_match:{basis:'single_control',candidates:[clue],original_selection:alternative}};
assert.equal(context.baselineOptions(group,null).length,3);
assert(context.frameCard(group,0,0).includes('单样本对照'));
assert.equal(context.baselineOptions(saved,{...clue,vsync_id:82}).length,2);
const selection={source_id:'b',thread_id:5,vsync_id:99,start_ns:40,end_ns:50};
context.frame.candidate_details['b:5:99:40:50']={baseline:{vsync_id:99,trace_url:''}};
const selected=context.baselineOptions(saved,selection)[0].detail.baseline;
assert.equal(selected.source_id,'b');
assert.equal(context.frame.candidate_details['b:5:99:40:50'].baseline.source_id,undefined);

const fallback={...matched,baseline_match:{matched:true,reason:'最长帧兜底'},
  independent_samples:[{scope:'anchors',observation:'VSync 2236 墙钟耗时'}]};
context.analysisResultList=(_,title,_facts,_matched,summary)=>title+summary;
checkFrame(fallback,urls[1]);
const local=context.frameCard(fallback,0,0);
const reference={...saved,baseline_match:{matched:false,reference_only:true}};
context.reference=reference;
for(const selection of [0,1]){
  vm.runInContext('candidateSelections.set(reference,'+selection+')',context);
  checkFrame(reference,urls[1]);
}
checkFrame(missing,null);
assert(local.includes('基线仅供参考')&&local.includes('非帧对')&&local.includes('VSync 2236 墙钟耗时'));
assert(!local.includes('差异分析'));

vm.runInContext(between('  const scopedFrameKey=', '  const frameInvestigationKey=')+';this.scopeKey=frameComparisonKey;',context);
const scope={app_name:'app',test_scene_name:'scene',atom_scene_operation:'未提供操作'};
const observation={observation_id:'saved'};
assert.equal(context.scopeKey(observation,scope),context.scopeKey({...scope,frame_key:'saved',atom_scene_operation:''}));
assert.notEqual(context.scopeKey(observation,scope),context.scopeKey({...scope,frame_key:'saved',atom_scene_operation:'other'}));
const absent = context.frameCard({target:{}, baseline:null, baseline_match:{matched:false,reason:'没有对应帧'},
  baseline_trace_missing:true},0);
assert.match(absent,/未找到可靠匹配帧[\s\S]*没有对应帧[\s\S]*基线中没有同一执行 ID、同一操作的 Trace。/);
assert(!absent.includes('当前报告未提供'));
assert(!context.unmatchedPanel({},traces,true).includes('基线中没有'));


const reverseMiss={target:{},comparison_direction:'baseline_to_target',baseline:null,baseline_trace_missing:true,
  baseline_match:{matched:false,reason:'目标线程无可用帧',matching_conditions:{target,baselines:peers}},
  drawing_timeline:{series_id:'back'}};
context.frame.drawing_series={back:{target_source:'right',target_tid:200}};
const reversePanel=context.frameCard(reverseMiss,0,0,'baseline');
assert.match(reversePanel,/未匹配目标/);
assert.match(reversePanel,/目标版本[\s\S]*目标线程无可用帧/);
assert.match(reversePanel,/<th>基线<\/th><th title="right">目标 1（阶段图线程）/);
assert.match(reversePanel,/目标中没有同一执行 ID、同一操作的 Trace/);
assert.doesNotMatch(reversePanel,/未找到可信的目标对应帧|匹配条件的基线帧/);
const reversePreview={...saved,comparison_direction:'baseline_to_target'};
context.reversePreview=reversePreview;
vm.runInContext('candidateSelections.set(reversePreview,1)',context);
const previewHtml=context.frameCard(reversePreview,0,0,'baseline');
assert.match(previewHtml,/目标候选预览/);
assert.match(previewHtml,/目标候选帧/);
assert.match(previewHtml,/P1 目标丢帧/);
assert.doesNotMatch(previewHtml,/P1 基线丢帧|预分析基线|基线候选帧/);
