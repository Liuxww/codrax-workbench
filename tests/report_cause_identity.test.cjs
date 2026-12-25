const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const helper=source.match(/function causeClusterKey\(title\)\{[\s\S]*?\n  \}/)[0];
const key=vm.runInNewContext(`(${helper})`);
assert.equal(key('task id[123]高负载'),key('task id[456]高负载'));
assert.equal(key('DrawFrames 123高负载'),key('DrawFrames 456高负载'));
assert.notEqual(key('GLES2高负载'),key('GLES3高负载'));
assert(source.includes('!roots.has(causeClusterKey(getFrameFirstConclusion(i)))'));
const helpers=source.slice(source.indexOf('function frameAttributionRows('),source.indexOf('function frameInformation('))+
  source.slice(source.indexOf('function legacyDifferenceRows('),source.indexOf('function frameDifferenceAnalysis('));
const roots=vm.runInNewContext(helpers+`\n(${source.match(/function getFrameRootCauses\(item\)\{[\s\S]*?\n  \}/)[0]})`);
assert(Array.from(roots({target:{analysis_results:[{root_cause:'SmallWork高负载'}],
  problem_causes:[{label:'Shader 编译'}]}})).includes('Shader 编译'));
assert(Array.from(roots({baseline_match:{matched:true},difference_results:[{root_cause:'Difference'}],
  target:{problem_causes:[{label:'Shader 编译'}]}})).includes('Shader 编译'));
console.log('Root-cause drill-down normalization checks passed');
