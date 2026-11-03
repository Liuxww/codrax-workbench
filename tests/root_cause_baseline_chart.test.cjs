const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(require('node:path').join(__dirname, '../static/report.js'), 'utf8');
const chart = {innerHTML: ''};
const rows = Array.from({length: 8}, (_, i) => ({root_cause: `cause ${i}`, affected_frames: 8-i, baseline_count: i+1}));
const context = {document: {getElementById: id => id === 'rootCauseChart' ? chart : null},
  REPORT_DATA: {overview: {root_cause_distribution: rows}}, esc: value => String(value)};
vm.createContext(context);
vm.runInContext(source.match(/  function renderDonutChart\([\s\S]*?(?=  function renderApplicationDonutChart)/)[0], context);
vm.runInContext('renderSingleRootCauseChart()', context);
assert.match(chart.innerHTML, /基线 1 帧/);
assert.match(chart.innerHTML, /基线 21 帧/); // Other: 6 + 7 + 8.
assert.match(chart.innerHTML, /<strong>36<\/strong>/); // Target total is unchanged.
assert.match(chart.innerHTML, /其他/);
console.log('Root distribution baseline and Other counts passed');
