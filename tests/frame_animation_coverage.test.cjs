const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/report.js', 'utf8');
const context = vm.createContext({
  frameInformation:()=>'', schedulerMetrics:()=>'', traceOpenButton:()=>'', baselineTraceButtons:()=>'',
});
for (const [start,end] of [
  ['const displayNumber =', 'const hostGeneration ='],
  ['function kv(', 'function schedulerStateList('],
  ['function frameIdentityLabel(', 'function frameDisplayName('],
  ['const radarTypes=', 'function unmatchedPanel('],
]) {
  const offset = source.indexOf(start);
  vm.runInContext(source.slice(offset, source.indexOf(end, offset)), context);
}
const render = (data,side='target') => context.versionPanel(side,data,'帧',false);
const scene = {scene_id:'APP_LIST_FLING',owner:'ui',animator_type:'EXPLICIT_ANIMATOR',
  bundle_name:'com.example.app',page_name:'pages/<Home>'};
const ui = render({animation_coverage:[scene]});
assert.match(ui,/UI 覆盖动效/);
assert.match(ui,/APP_LIST_FLING · 显式 · com.example.app · pages\/&lt;Home&gt;/);
assert.doesNotMatch(ui,/动效丢帧/);
assert.match(render({harmony_radar_hits:[{kind:'ui_animation',reported_ms:55}]}),/UI 动效丢帧/);
const rs = render({frame_status:'normal',animation_coverage:[
  {...scene,owner:'rs'}, {scene_id:'SPRINGBACK',owner:'rs'}]},'baseline');
assert.equal(rs.match(/RS 覆盖动效/g).length,2);
assert.match(rs,/SPRINGBACK/);
assert.doesNotMatch(rs,/隐式/);
const guest = render({animation_coverage:[{...scene,owner:'host_rs'}]});
assert.match(guest,/同期宿主 RS 动效（仅时间重叠）/);
assert.doesNotMatch(guest,/UI 覆盖动效|动效丢帧/);
assert.doesNotMatch(render({}),/动效/);
