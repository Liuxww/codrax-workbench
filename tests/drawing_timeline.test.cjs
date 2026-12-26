const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/report.js', 'utf8');
const series = {
  target: '200000,4000;1300000,60000,1;3000000,5000;',
  baseline: '200000,6000;1600000,5000;2700000,7000,1;3000000,4000;',
  events:{target:[[900000,'click','',1]],baseline:[[1350000,'click','',1]]},
  intervals: [{signal:'density', click:false,
    missing:[{side:'target',start_us:2000000,end_us:4000000,context_start_us:0,context_end_us:6000000}],
    target:[[0,2000000,1,1,false],[2000000,4000000,-1,0,true],[4000000,6000000,1,0,false]],
    baseline:[[0,6000000,1,1,false]]}]
};
series.baseline_jank_cards={'2700000':'extra'};
const context = vm.createContext({esc:String, frame:{drawing_series:{op:series},
  baseline_items:[{frame_key:'extra',target:{platform:'harmony',frame_display_name:'ReceiveVsync 37'}}]},
  drawingLanes:new Map(), drawingPeers:new Map()});
vm.runInContext(source.match(/const drawingBaselineFrames=.*;/)[0],context);
vm.runInContext(source.slice(source.indexOf('  function hasFrameMatch('),source.indexOf('  function framePairAttribution(')),context);
vm.runInContext(source.slice(source.indexOf('  function frameIdentityLabel('),source.indexOf('  function frameDisplayName(')),context);
vm.runInContext(source.slice(source.indexOf('  function drawingTimeline('),source.indexOf('  function frameCard(')),context);
const item = {target:{vsync_id:11,frame_display_name:'doFrame 11'},baseline:{vsync_id:22,frame_display_name:'doFrame 22'},baseline_match:{matched:true},
  drawing_timeline:{series_id:'op',positions:[1300000,1600000]}};
const full = context.drawingTimeline(item,false);
const focus = context.drawingTimeline(item,false,true);
for(const html of [full,focus]){
  assert.equal(html.match(/<svg /g).length,1);
  assert.match(html,/绘制稀疏，基线 0.00 s – 6.00 s 持续绘制.*无对应稀疏段/);
  assert.match(html,/帧长（ms）/);
  assert.doesNotMatch(html,/data-missing-stage="baseline"/);
  assert.equal(html.match(/data-drawing-event="click"/g).length,2);
  assert.doesNotMatch(html,/已拦截|活跃|低活动|NaN/);
  assert.match(html,/2 帧 · 1\.0Hz/);
  assert.match(html,/4 帧 · 0\.7Hz/);
  assert.doesNotMatch(html,/帧\/秒/);
  assert.match(html,/本次目标帧 doFrame 11/);
  assert.match(html,/本次匹配帧 doFrame 22/);
  assert.match(html,/基线丢帧 vsyncId:37 · 2\.70 s · 7\.00 ms/);
}
assert.match(full,/聚焦选帧/);
assert.match(full,/操作时长（s）/);
assert.match(full,/data-missing-stage="target"/);
assert.equal(full.match(/data-drawing-stage=/g).length,4);
assert.match(full,/目标 3 帧，共 3 段/);
assert.match(full,/基线 4 帧，共 1 段/);
assert.match(full,/第3段　4.00 s – 6.00 s/);
assert.match(full,/data-drawing-jank="target"/);
assert.match(full,/data-drawing-jank="baseline"/);
assert.match(full,/data-drawing-jank="target" opacity="1"/);
assert.match(full,/data-drawing-jank="baseline" opacity="0.4"/);
assert.doesNotMatch(full,/◆ 目标异常帧/);
assert.equal(full.match(/width="9" height="9" fill="#bd402c"/g).length,2);
assert.match(focus,/操作时长（s）/);
assert.match(focus,/>0s</);
assert.doesNotMatch(focus,/>-\d+ (ms|s)<|相对选帧时间/);
assert.match(focus,/data-center=/);
assert.match(full,/data-drawing-focus="full" aria-pressed="true">全程/);
assert.match(focus,/data-drawing-focus="focus" aria-pressed="true">聚焦选帧/);
assert.match(focus,/data-drawing-focus="full" aria-pressed="false">全程/);
const selectedX=[...focus.matchAll(/data-frame-id="\d+" transform="translate\(([\d.]+) /g)].map(m=>Number(m[1]));
assert.equal(selectedX.length,2);
assert.ok(selectedX[0]<selectedX[1]);
assert.equal(context.drawingTimeline(item,false),full);
assert.equal(context.drawingLanes.size,1);
const unpaired = context.drawingTimeline({...item,baseline_match:{matched:false},
  drawing_timeline:{series_id:'op',positions:[3000000]}},false);
assert.doesNotMatch(unpaired,/data-drawing-point="baseline"|聚焦选帧/);
assert.match(unpaired,/基线丢帧 vsyncId:37/);
assert.equal(context.drawingTimeline({...item,baseline_match:{reference_only:true}},true),
  context.drawingTimeline(item,true));
series.events={target:[[0,'resume','',3],[518702,'navigation','MSG_WINDOW_FOCUS_CHANGED',4]],
  baseline:[[0,'resume','',3],[467619,'navigation','MSG_WINDOW_FOCUS_CHANGED',4]]};
const annotated=context.drawingTimeline(item,false);
assert.doesNotMatch(annotated,/E[34]|同编号/);
assert.equal(annotated.match(/>恢复<\/text>/g).length,2);
assert.equal(annotated.match(/>窗口焦点变化<\/text>/g).length,2);
assert.match(annotated,/恢复（resume）/);
assert.match(annotated,/窗口焦点变化（MSG_WINDOW_FOCUS_CHANGED）<\/b>　目标 519 ms \/ 基线 468 ms/);
series.intervals=[
  {signal:'event',target:[[0,518702,0,0,false]],baseline:[[0,467619,0,0,false]]},
  {signal:'density',target:[[518702,2000000,1,1,false],[2000000,6000000,-1,2,false]],
    baseline:[[467619,6000000,1,1,false]]}
];
context.drawingLanes.clear();
const split=context.drawingTimeline(item,false);
assert.equal(split.match(/· 对齐的关键事件/g).length,2);
assert.equal(split.match(/· 绘制行为变化/g).length,1);
assert.match(split,/目标第1段　0.00 s – 0.52 s/);
assert.match(split,/基线第1段　0.00 s – 0.47 s/);
series.intervals[1].target[1][4]=true;
series.intervals[1].missing=[{side:'target',signal:'coverage',start_us:2000000,end_us:6000000,
  anchor_us:1500000,context_start_us:5500000,context_end_us:6000000}];
context.drawingLanes.clear();
const tail=context.drawingTimeline(item,false);
assert.match(tail,/目标 2.00 s – 6.00 s 仍在绘制.*目标 1.50 s、基线 5.50 s.*超出基线观测范围/);
assert.doesNotMatch(tail,/绘制稀疏|绘制负荷低/);
series.intervals[1].target[1]=[2000000,6000000,1,1,false];
delete series.intervals[1].missing;
context.drawingLanes.clear();
const local=context.drawingTimeline(item,false);
assert.match(local,/目标第3段（2.00 s 起）与前段共享匹配范围/);
assert.doesNotMatch(local,/data-missing-stage/);
assert.match(full,/data-stage-status="不可对比"/);
assert.match(full,/data-stage-status="对应不确定"/);
assert.match(split,/可对比 ↔ 基线第1段/);
series.intervals[1].target=[[518702,1000000,1,1,false],[1000000,6000000,1,2,false]];
series.intervals[1].baseline=[[467619,1000000,1,1,false],[1000000,3000000,1,2,false],[3000000,6000000,1,2,false]];
context.drawingLanes.clear();
const partial=context.drawingTimeline(item,false);
assert.match(partial,/目标第3段 ↔ 基线第3段/);
assert.match(partial,/起点可对比 ↔ 基线第3段/);
assert.match(partial,/data-drawing-stage="4" data-stage-status="对应不确定"/);
series.intervals[1].baseline[2]=[3000000,6000000,1,0,true];
series.intervals[1].missing=[
  {signal:'short_tail',side:'baseline',start_us:3000000,end_us:6000000,context_start_us:3000000,context_end_us:6000000},
  {signal:'continued_tail',side:'target',start_us:3000000,end_us:6000000,context_start_us:3000000,context_end_us:6000000}
];
context.drawingLanes.clear();
const suffix=context.drawingTimeline(item,false);
assert.match(suffix,/data-drawing-stage="3" data-stage-status="部分可对比"/);
assert.match(suffix,/data-missing-stage="target" x="513"/);
assert.match(suffix,/3.00 s 起不可对比/);
assert.match(suffix,/持续绘制极短帧/);
assert.match(context.drawingTimeline(item,false,true),/data-missing-stage=/);
series.intervals[1].baseline[2]=[3000000,6000000,1,2,false];
series.intervals[1].missing=[
  {signal:'event_tail',side:'target',start_us:3000000,end_us:6000000,context_start_us:900000,context_end_us:1200000}
];
context.drawingLanes.clear();
const restart=context.drawingTimeline(item,false);
assert.match(restart,/data-missing-stage="target" x="513"/);
assert.match(restart,/按最后一个对齐事件计算，基线绘制只持续到事件后 0.30 s/);
assert.doesNotMatch(restart,/data-missing-stage="baseline"/);
series.operation_duration_us=[7500000,6200000];
context.drawingLanes.clear();
for(const zoom of [true,false]){
  const timed=context.drawingTimeline(item,false,zoom);
  assert.match(timed,/>7.50 s 结束</);
  assert.match(timed,/>6.20 s 结束</);
  assert.doesNotMatch(timed,/>-\d+ (ms|s)<|范围外/);
}
series.operation_duration_us=[1000000,1000000];
series.events={target:[[400000,'gesture','',0],[900000,'animation_start["ui"]','animation_start:LAUNCHER_APP_LAUNCH_FROM_ICON',1]],
  baseline:[[800000,'animation_start["ui"]','animation_start:LAUNCHER_APP_LAUNCH_FROM_ICON',1]]};
context.drawingLanes.clear();
const repaired=context.drawingTimeline(item,false);
assert.match(repaired,/桌面图标启动应用动效开始/);
assert.match(repaired,/触摸手势/);
assert.doesNotMatch(repaired,/方向未知|轨迹未知/);
assert.match(repaired,/仅标记本侧时间/);
assert.match(repaired,/两侧对齐，作为时间参照，事件处未切段/);
assert.match(repaired,/未覆盖全部回调/);
for(const [,px] of repaired.matchAll(/data-frame-id="\d+" transform="translate\(([\d.]+) /g))
  assert.ok(+px>=55&&+px<=971);

series.events.target=[[10000,'gesture','DispatchTouchEvent:stationary',1],[900000,'gesture','DispatchTouchEvent:up',0]];
const touch=context.drawingTimeline(item,false);
assert.match(touch,/原地触摸（DispatchTouchEvent）/);
assert.match(touch,/触点向上移动（DispatchTouchEvent）/);

const edge=(t,kind,id='ui')=>[t,'animation_'+kind+'["'+id+'"]','animation_'+kind+':LAUNCHER_APP_LAUNCH_FROM_ICON',kind==='start'?1:2];
series.events={target:[edge(100000,'start'),edge(700000,'end')],baseline:[edge(300000,'start'),edge(800000,'end')]};
const bars=context.drawingTimeline(item,false);
assert.equal(bars.match(/data-drawing-span="animation"/g).length,2);
assert.match(bars,/目标 100 – 700 ms，持续 600 ms/);
assert.match(bars,/基线 300 – 800 ms，持续 500 ms/);
series.events={target:[edge(100000,'start'),edge(200000,'start'),edge(500000,'end'),edge(800000,'end')],
  baseline:[edge(100000,'start'),edge(800000,'end','other')]};
const incomplete=context.drawingTimeline(item,false);
assert.doesNotMatch(incomplete,/data-drawing-span/);
assert.equal(incomplete.match(/data-drawing-event=/g).length,6);

series.captures={
  target:[{source_id:'t1',start_us:0,end_us:1700000},{source_id:'t2',start_us:2400000,end_us:6000000}],
  baseline:[{source_id:'b1',start_us:0,end_us:3000000},{source_id:'b2',start_us:2900000,first_us:3000000,end_us:6000000}]
};
for(const zoom of [false,true]){
  const html=context.drawingTimeline(item,false,zoom);
  assert.equal(html.match(/data-capture-boundary=/g).length,4);
  assert.equal(html.match(/data-capture-gap=/g).length,1);
  assert.match(html,/目标采集空洞 1.700000 – 2.400000 s/);
  assert.match(html,/基线 Trace 2 · b2 · 首帧 3.00 s/);
  assert.doesNotMatch(html,/NaN|基线采集空洞/);
}
series.captures.target[1]={source_id:'t2',first_us:3000000};
const unknown=context.drawingTimeline(item,false);
assert.doesNotMatch(unknown,/data-capture-gap=|灰底/);
assert.match(unknown,/部分采集边界未知/);

for(const view of [full,focus,unpaired]){
  assert.match(view,/data-drawing-replay>▷ 用户操作回放<\/button>/);
}


const reverse={...item,comparison_direction:'baseline_to_target',
  target:{vsync_id:37,platform:'harmony',frame_display_name:'ReceiveVsync 37'},baseline:item.target,
  drawing_timeline:{series_id:'op',positions:[1300000,2700000]}};
const reverseChart=context.drawingTimeline(reverse,false,true);
assert.match(reverseChart,/已匹配 · 基线 vsyncId:37 2.70 s → 目标 doFrame 11 1.30 s/);
assert.match(reverseChart,/本次基线帧 vsyncId:37/);
assert.match(reverseChart,/本次匹配帧 doFrame 11/);
assert.match(reverseChart,/data-drawing-point="baseline" data-frame-id="37"/);
assert.match(reverseChart,/data-drawing-point="target" data-frame-id="11"/);
assert.match(reverseChart,/聚焦选帧/);
const missing=context.drawingTimeline({...reverse,baseline:null,baseline_match:{matched:false},
  drawing_timeline:{series_id:'op',positions:[null,2700000]}},false);
assert.match(missing,/未匹配 · 基线 vsyncId:37 2.70 s/);
assert.match(missing,/data-drawing-jank="baseline" opacity="1"/);
assert.doesNotMatch(missing,/NaN|本次目标帧|本次匹配帧|data-drawing-point="target"|聚焦选帧/);

assert.match(context.drawingTimeline({...reverse,baseline_match:{matched:true,
  reason:'同一对齐事件后的第一帧，目标距事件 2 ms，基线 5 ms'}},false),/基线距事件 2 ms，目标 5 ms/);
