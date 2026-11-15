const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const body=source.slice(source.indexOf('  function sourceCodeGuidance('),source.indexOf('  function analysisResultList('));
const context={esc:v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;')};
vm.createContext(context);vm.runInContext('const SHOW_OPTIMIZATION_SOLUTIONS=true;'+body,context);
const guide={status:'investigation_direction',implementation_locations:[{symbol:'DrawFrameTask::postAndWait',
  path:'libs/hwui/renderthread/DrawFrameTask.cpp',commit:'a'.repeat(40),line:84,url:'https://github.com/aosp-mirror/test/blob/aaaa/x.cpp#L84'}],
  direction:'仅调查，不删除同步',verification:'同帧原始事实'};
const html=context.sourceCodeGuidance({code_guidance:guide,merged_explanations:[{code_guidance:guide}]});
assert.equal((html.match(/<details/g)||[]).length,1);
assert(html.includes('尚未核验为设备源码位置')&&html.includes('#L84')&&html.includes('仅调查，不删除同步'));
assert(!context.sourceCodeGuidance({code_guidance:{...guide,implementation_locations:[{url:'javascript:alert(1)'}]}}));
assert(!context.sourceCodeGuidance({code_guidance:{...guide,implementation_locations:[{url:'https://github.com.evil.invalid/x'}]}}));
console.log('R01 pinned source guidance rendering passed');
