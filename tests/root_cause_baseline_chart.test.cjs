const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../static/report.js'), 'utf8');
const chart = {innerHTML: '', dataset: {}};
const applicationChart = {innerHTML: '', dataset: {}};
const charts = {rootCauseChart: chart, applicationChart};
const rows = Array.from({length: 8}, (_, i) => ({root_cause: `cause ${i}`, affected_frames: 8-i, baseline_count: i+1}));
const context = {document: {getElementById: id => charts[id]},
  REPORT_DATA: {overview: {root_cause_distribution: rows}}, esc: value => String(value)};
vm.createContext(context);
vm.runInContext(source.match(/  function renderDonutChart\([\s\S]*?(?=  if\(document.readyState)/)[0], context);
vm.runInContext('renderSingleRootCauseChart()', context);
assert.match(chart.innerHTML, /基线 1 帧/);
assert.match(chart.innerHTML, /基线 21 帧/); // Other: 6 + 7 + 8.
assert.match(chart.innerHTML, /<strong>36<\/strong>/); // Target total is unchanged.
assert.match(chart.innerHTML, /其他/);
context.REPORT_DATA.overview.root_cause_distribution = [
  {root_cause: 'shared', affected_frames: 50, baseline_count: 110},
  {root_cause: 'baseline only', affected_frames: 0, baseline_count: 20},
  {root_cause: '原因待确认', affected_frames: 0, baseline_count: 10}
];
vm.runInContext('renderSingleRootCauseChart()', context);
const baselineTotal = () => [...chart.innerHTML.matchAll(/基线 (\d+) 帧/g)].reduce((total, row) => total + Number(row[1]), 0);
assert.equal(baselineTotal(), 140);
assert.match(chart.innerHTML, /<strong>50<\/strong>/);
context.REPORT_DATA.overview.root_cause_distribution.forEach(row => row.affected_frames = 0);
vm.runInContext('renderSingleRootCauseChart()', context);
assert.equal(baselineTotal(), 140);
assert.match(chart.innerHTML, /<strong>0<\/strong>/);
assert.doesNotMatch(chart.innerHTML, /NaN|Infinity/);
context.REPORT_DATA.overview.root_cause_distribution = rows.concat([
  {root_cause: 'baseline only', affected_frames: 0, baseline_count: 100}
]);
vm.runInContext('renderSingleRootCauseChart()', context);
assert.equal(baselineTotal(), 136);
assert.match(chart.innerHTML, /基线 121 帧/); // Other also retains baseline-only roots.

const comparisonRows = [
  ['large decrease', 30, 50],
  ['small decrease', 6, 8],
  ['new', 4, 0],
  ['steady', 10, 10],
  ['increase', 20, 12],
  ['baseline only', 0, 1],
  ['tied increase', 8, 4]
];
context.REPORT_DATA.overview.root_cause_distribution = comparisonRows.map(([root_cause, affected_frames, baseline_count]) =>
  ({root_cause, affected_frames, baseline_count}));
context.REPORT_DATA.overview.application_distribution = comparisonRows.map(([app_name, target_count, baseline_count]) =>
  ({app_name, target_count, baseline_count}));
const renderBoth = () => vm.runInContext('renderSingleRootCauseChart();renderApplicationDonutChart()', context);
const labels = el => [...el.innerHTML.matchAll(/<span title="([^"]+)">/g)].map(match => match[1]);
renderBoth();
for (const el of Object.values(charts)) {
  assert.deepEqual(labels(el), ['large decrease', 'increase', 'steady', 'tied increase', 'small decrease', '其他']);
  el.dataset.sortByDelta = 'true';
}
renderBoth();
for (const el of Object.values(charts)) {
  assert.deepEqual(labels(el), ['increase', 'tied increase', 'new', 'steady', 'baseline only', '其他']);
  assert.match(el.innerHTML, /<strong>78<\/strong>/);
  assert.match(el.innerHTML, /其他<\/span><strong>36 帧<\/strong>.*基线 58 帧/);
}
console.log('Distribution ordering and totals passed');
