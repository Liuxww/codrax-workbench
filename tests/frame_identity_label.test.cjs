const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('static/report.js','utf8');
const start=source.indexOf('  function frameIdentityLabel('),end=source.indexOf('  function traceOpenButton(',start);
const context={};vm.createContext(context);vm.runInContext(source.slice(start,end),context);
assert.equal(context.frameDisplayName({target:{function_name:'doFrame 2649',vsync_id:2649}}),'doFrame 2649');
assert.equal(context.frameDisplayName({target:{function_name:'H:OnVsyncEvent now:123',vsync_id:42}}),'vsyncId:42');
assert.equal(context.frameIdentityLabel({platform:'harmony',frame_display_name:'ReceiveVsync 42',vsync_id:42}),'vsyncId:42');
assert.equal(context.frameIdentityLabel({platform:'openharmony',function_name:'measure',vsync_id:0}),'vsyncId:0');
assert.equal(context.frameIdentityLabel({platform:'host',function_name:'H:ReceiveVsync',vsync_id:42}),'ReceiveVsync 42');
assert.equal(context.frameIdentityLabel({frame_display_name:'ReceiveVsync 42、ReceiveVsync 43'}),'vsyncId:42、vsyncId:43');
assert.equal(context.frameIdentityLabel({platform:'harmony',frame_display_name:'未找到应用帧'}),'未找到应用帧');
assert.equal(context.frameIdentityLabel({function_name:'H:OnVsyncEvent now:123'}),'ReceiveVsync（帧号未关联）');
assert.equal(context.frameIdentityLabel({function_name:'H:OnVsyncEvent now:123',vsync_id:'42、43'}),'vsyncId:42、vsyncId:43');
assert.equal(context.frameIdentityLabel({frame_display_name:'doFrame 1、doFrame 2',function_name:'doFrame 2',vsync_id:'1、2'}),'doFrame 1、doFrame 2');
assert.equal(context.frameIdentityLabel({}),'未提供');
assert(source.includes('${kv("帧 ID",frameIdentityLabel(data))}'));
const issueContext={causeTitle:String,items:[
  {frame_key:'observation-a',target:{frame_display_name:'doFrame 2649',vsync_id:2649}},
  {frame_key:'observation-b',target:{function_name:'H:OnVsyncEvent now:123',vsync_id:42}},
  {frame_key:'observation-c',target:{function_name:'H:OnVsyncEvent now:456'}},
  {frame_key:'observation-d',interval_label:'操作窗口',target:{vsync_id:7}},
  {frame_key:'observation-e',target:{frame_display_name:'doFrame 2649',vsync_id:2649}}
]};
vm.createContext(issueContext);
vm.runInContext(source.slice(source.indexOf('  const issueFramesByKey='),end),issueContext);
assert.equal(issueContext.functionNameFromFrameKey('observation-a'),'doFrame 2649');
assert.equal(issueContext.functionNameFromFrameKey('observation-b'),'vsyncId:42');
assert.equal(issueContext.functionNameFromFrameKey('observation-c'),'ReceiveVsync（帧号未关联）');
assert.equal(issueContext.functionNameFromFrameKey('observation-d'),'操作窗口');
assert.equal(issueContext.functionNameFromFrameKey('observation-e'),'doFrame 2649');
assert.equal(issueContext.functionNameFromFrameKey('observation-missing'),'帧号未关联');
assert.equal(issueContext.functionNameFromFrameKey('trace::doFrame 99'),'doFrame 99');
vm.runInContext(source.slice(source.indexOf('  function getIssueCopyText('),source.indexOf('  function renderIssueList(')),issueContext);
const copied=issueContext.getIssueCopyText({representative_frame_keys:['observation-a','observation-b']});
assert(copied.includes('典型帧：doFrame 2649、vsyncId:42'));
assert(!copied.includes('observation-'));
assert(source.includes('data-frame-key="${esc(f)}">${esc(functionNameFromFrameKey(f))}'));
console.log('Frame Trace prefixes preserved in titles and version details');
