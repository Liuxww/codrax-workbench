const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/report.js', 'utf8');
const context = vm.createContext({esc: String});
const between = (start, end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));
vm.runInContext(between('  function unmatchedPanel(', '\n  }') + '\n  }', context);
vm.runInContext(between('  function baselineTraceButtons(', '  function bindTraceOpenButtons('), context);
const urls = ['https://viewer.example/one', 'https://viewer.example/two'];
const traces = urls.map(trace_url => ({trace_url}));
const html = context.unmatchedPanel({matched:false, reason:'没有对应帧'}, [...traces, traces[0]]);
assert(html.includes('没有对应帧'));
Object.assign(context, {frameDisplayName:()=>'81', frameComparisonButton:()=>'', frameMechanismBadges:()=>'',
  codraxBaseline:()=>null, baselineOptions:()=>[], candidateIndex:()=>0, versionPanel:()=>'',
  targetFrameAnalysis:()=>'', cpuStageContext:()=>''});
vm.runInContext(between('  function frameCard(', '  async function renderFrameThumbnail('), context);
const card = context.frameCard({target:{}, baseline:null, baseline_match:{matched:false, reason:'没有对应帧'},
  baseline_traces:traces}, 0);
assert(card.includes(html) && card.includes('未匹配基线'));
const links = [...html.matchAll(/<a class="trace-open-btn" href="([^"]+)" target="_blank"/g)];
assert.deepEqual(links.map(match => match[1]), urls);
context.location = {pathname:'/api/workbench/v1/artifacts/example/online'};
assert.equal((context.unmatchedPanel({}, traces).match(/target="_self"/g) || []).length, 2);
assert(!context.unmatchedPanel({matched:false}, []).includes('href='));
