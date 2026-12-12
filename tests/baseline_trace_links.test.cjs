const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/report.js', 'utf8');
const context = vm.createContext({esc: String});
const between = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));
vm.runInContext(between('  function unmatchedPanel(', '\n  }') + '\n  }', context);
vm.runInContext(between('  function baselineTraceButtons(', '  function bindTraceOpenButtons('), context);
const urls = ['https://viewer.example/one', 'https://viewer.example/two'];
const traces = urls.map((trace_url,index) => ({trace_url,source_id:['a','b'][index]}));
const html = context.unmatchedPanel({matched:false, reason:'没有对应帧'}, [...traces, traces[0]]);
assert(html.includes('没有对应帧'));
Object.assign(context, {frameDisplayName:()=>'81', frameComparisonButton:()=>'', frameMechanismBadges:()=>'',
  frameInformation:()=>'', schedulerMetrics:()=>'', kv:()=>'', frameIdentityLabel:()=>81,
  frame:{candidate_details:{}}, pairedFrameAnalysis:()=>'', targetFrameAnalysis:()=>'', cpuStageContext:()=>''});
vm.runInContext(between('function versionPanel(', '  function unmatchedPanel('), context);
vm.runInContext(between('  const candidateSelections=', '  function frameCard('), context);
vm.runInContext(between('  function frameCard(', '  async function renderFrameThumbnail('), context);
const card = context.frameCard({target:{}, baseline:null, baseline_match:{matched:false, reason:'没有对应帧'},
  baseline_traces:traces}, 0);
assert(card.includes(html) && card.includes('未匹配基线'));
const links = [...html.matchAll(/<a class="trace-open-btn" href="([^"]+)" target="_blank"/g)];
assert.deepEqual(links.map(match => match[1]), urls);
context.location = {pathname:'/api/workbench/v1/artifacts/example/online'};
assert.equal((context.unmatchedPanel({}, traces).match(/target="_self"/g) || []).length, 2);
assert(!context.unmatchedPanel({matched:false}, []).includes('href='));

const matched = {target:{}, baseline:{vsync_id:82,trace_url:urls[1]},
  baseline_match:{matched:true}, baseline_traces:traces};
function checkFrame(item, expected) {
  const html = context.frameCard(item, 0, 0);
  assert.deepEqual([...html.matchAll(/href="([^"]+)" target="_self"/g)].map(m=>m[1]), expected);
  assert(!html.includes('打开 Trace 1'));
}
checkFrame(matched, [urls[1]]);
checkFrame({...matched, baseline_match:{reference_only:true}}, [urls[1]]);
checkFrame({...matched, baseline:{vsync_id:82}}, []);
const reviewed = {...matched, baseline:null, operation_frame_match:{
  candidates:[{frame_id:83, source_id:'b', detail_key:'second'}]}};
checkFrame(reviewed, [urls[1]]);
checkFrame({...reviewed, operation_frame_match:{candidates:[{frame_id:83}]}}, []);
context.frame.candidate_details.second = {baseline:{vsync_id:83,trace_url:urls[1]}};
checkFrame(reviewed, [urls[1]]);
context.frame.candidate_details.first = {baseline:{vsync_id:84,trace_url:urls[0]}};
reviewed.operation_frame_match.candidates.push({frame_id:84,detail_key:'first'});
checkFrame(reviewed, [urls[1]]);
context.reviewed = reviewed;
vm.runInContext('candidateSelections.set(reviewed,1)',context);
checkFrame(reviewed, [urls[0]]);
