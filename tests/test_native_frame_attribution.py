"""Production frame projections must conserve wall time independently of CPU overlap."""
import pytest
from test_native_frame_joint_analysis import execute, joint_supply_trace, selected
from perfsage.report_frame_info import frame_information


@pytest.mark.parametrize("short,missing", [(False, False), (True, False), (True, True)])
def test_one_wall_clock(tmp_path, short, missing):
    path = joint_supply_trace(tmp_path / "joint.ftrace", short_wait=short,
                              missing_render_frequency=missing)
    outcome, _, _ = execute(tmp_path, path, final=True)
    frame = selected(outcome["analysis"])
    ledger = frame["frame_attribution"]
    assert not frame.get("frame_attribution_difference")
    assert ledger["joint"]
    assert ledger["duration_us"] == 600_000 == sum(ledger["totals_us"].values())
    for group, us in ledger["totals_us"].items():
        assert sum(ledger["breakdown_us"][group].values()) == us >= 0
    assert ledger["breakdown_us"]["load"]["main"] > 0
    assert ledger["breakdown_us"]["load"]["render"] > 0
    if missing:
        assert ledger["unscaled_running_us"]["render"] > 0
        assert "running_unscaled" not in ledger["breakdown_us"]["unresolved"]
    assert frame_information({}, finding=frame)["frame_attribution"] == ledger


def test_harmony_rs_joint_and_unmatched(tmp_path):
    from test_native_harmony_animation_radar import capture
    for render_id in (70, 72):
        (frame,) = capture(tmp_path, ui_ms=33, rs_wait="PostAndWait", render_id=render_id)["findings"]
        ledger = frame["frame_attribution"]
        assert ledger["joint"] == (render_id == 70)
        assert ledger["duration_us"] == sum(ledger["totals_us"].values())
        assert ledger["totals_us"]["sleep"] == (2_000 if render_id == 70 else 11_000)


@pytest.mark.parametrize("render_id", [70, 72])
def test_rs_surface_cpu_by_node_owner(tmp_path, render_id):
    from test_native_harmony_animation_radar import capture
    frame, = capture(tmp_path, ui_ms=33, rs_wait="PostAndWait", with_frequency=True,
        render_id=render_id, draws=[
            (1047.1,1047.9,'[Scene](0, 0, 100, 100), id:858993459201, alpha:1'),
            (1047.2,1047.6,'[App](0, 0, 100, 100), id:429496729601, alpha:1'),
            (1047.7,1047.8,'[Hidden](0, 0, 100, 100) occlusion skip, id:429496729602, alpha:1'),
        ])["findings"]
    ledger = frame["frame_attribution"]
    rows = ledger["functions"] if render_id == 70 else ledger["wait_rows"]["sleep"]
    draws = [draw for row in rows for draw in row.get("surface_draws", [])]
    assert [(d["surface"], d["pid"], d["running_us"]) for d in draws] == [
        ("App", 100, 400), ("Scene", 200, 300)]
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]


def test_harmony_rs_execution_uses_joint_exclusive_load(tmp_path):
    from test_native_harmony_animation_radar import capture
    frame, = capture(tmp_path, ui_ms=33, rs_wait="PostAndWait", with_frequency=True)["findings"]
    ledger = frame["frame_attribution"]
    assert ledger["domain"] == "rs" and ledger["joint"]
    assert {(r["role"], r["specialty"]): r["load_us"] for r in ledger["functions"] if "specialty" in r} == {
        ("main", "oh_rs_handoff_execution"): 2000,
    }
    # Render vsyncId scopes the frame. Only an actual OnDraw is drawing work.
    assert any(r.get("frame_entry") and "Render vsyncId:" in r["raw_name"]
               and r["load_us"] == 1000 for r in ledger["functions"])
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]

    # Only [1046,1055) belongs to the associated render task. The earlier
    # [1044,1046) still has an admitted wakeup edge to the same thread.
    assert ledger["totals_us"]["sleep"] == 2000
    assert "handoff" not in ledger["breakdown_us"]["sleep"]
    assert sum(row["impact_us"] for row in ledger["wait_rows"]["sleep"]
               if row["waiting_thread_id"] == 200 and row["thread_id"] == 201) == 2000


@pytest.mark.parametrize("platform", ["guest", "aosp"])
def test_entry_self_time_kept_separately_from_business_calls(tmp_path, platform):
    from test_native_frame_joint_analysis import joint_supply_trace
    from test_native_frame_report_parity import execute, _source
    path = joint_supply_trace(tmp_path / "frame-entries.ftrace")
    data = path.read_text(encoding="utf-8")
    data = data.replace("measureWork", "doFrameBusinessWork").replace(
        "shader_compile", "DrawFrames setSurfaceName Splash Screen")
    path.write_text(data, encoding="utf-8")
    result = execute(tmp_path, [_source("s", path, platform="all")], platform)
    ledger, = [f["frame_attribution"] for f in result["findings"] if f.get("frame_attribution")]
    entry = {r["raw_name"] for r in ledger["functions"] if r.get("frame_entry")}
    assert entry == {"Choreographer#doFrame 43", "DrawFrame 43"}
    work = {r["raw_name"] for r in ledger["functions"] if not r.get("frame_entry")}
    assert {"doFrameBusinessWork", "DrawFrames setSurfaceName Splash Screen"} <= work
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]


@pytest.mark.parametrize("platform", ["guest", "aosp"])
def test_joint_renderer_remains_a_blocker_outside_its_frame(tmp_path, platform):
    from test_native_frame_joint_analysis import joint_supply_trace
    from test_native_frame_report_parity import execute, _source
    path = joint_supply_trace(tmp_path / "render-wakeup.ftrace")
    result = execute(tmp_path, [_source("s", path, platform="all")], platform)
    ledger, = [f["frame_attribution"] for f in result["findings"] if f.get("frame_attribution")]
    # RT runs on a separate CPU. Its 73 ms same-frame task is delegated,
    # leaving 1 ms before and 5 ms after the task on the main wait chain.
    assert ledger["joint"] and ledger["totals_us"]["sleep"] == 485000
    assert ledger["breakdown_us"]["sleep"]["unresolved"] == 479000
    assert "handoff" not in ledger["breakdown_us"]["sleep"]
    rows = ledger["wait_rows"]["sleep"]
    assert {(r["waiting_thread_id"], r["thread_id"]) for r in rows} == {(100, 101)}
    assert sum(r["impact_us"] for r in rows) == 6000
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]


@pytest.mark.parametrize("platform,mask,busy,part", [
    ("guest", 7, True, "higher_capacity_busy"),
    ("guest", 7, False, "migration_opportunity"),
    ("guest", 3, False, "affinity_capacity"),
    ("aosp", 7, True, "lower_capacity"),  # No Harmony next_info interpretation.
])
def test_blocker_cluster_only_charges_exclusive_running(tmp_path, platform, mask, busy, part):
    from test_native_frame_joint_analysis import joint_supply_trace
    from test_native_frame_report_parity import execute, _source
    path = joint_supply_trace(tmp_path / "capacity.ftrace")
    switch = "next_pid=101 next_prio=120"
    rows = path.read_text("utf8").replace(switch, f"{switch} next_info={mask},100,1,0,0,0,0").splitlines()
    rows.extend([
        "swapper-0 (0) [002] .... 0.970000000: cpu_frequency: state=3000000 cpu_id=2",
        "swapper-0 (0) [002] .... 0.975000000: cpu_frequency: state=2100000 cpu_id=2",
    ])
    for stamp, occupied in [("0.979000000", busy), ("1.710000000", not busy)]:
        prev, pid, nxt, tid = ("swapper", 0, "CpuHog", 777) if occupied else ("CpuHog", 777, "swapper", 0)
        rows.append(f"{prev}-{pid} ({pid}) [002] .... {stamp}: sched_switch: prev_comm={prev} prev_pid={pid} "
                    f"prev_prio=120 prev_state=S ==> next_comm={nxt} next_pid={tid} next_prio=120")
    rows.sort(key=lambda line: float(line.split(".... ")[1].split(":")[0]))
    topology = [f"# /sys/devices/system/cpu/cpu{i}/cpu_capacity: {cap}" for i, cap in enumerate((384, 384, 1024))]
    path.write_text("\n".join(topology + rows) + "\n", encoding="utf8")
    result = execute(tmp_path, [_source("s", path, platform="all")], platform)
    ledger, = [f["frame_attribution"] for f in result["findings"] if f.get("frame_attribution")]
    assert ledger["breakdown_us"]["sleep"]["blocker_" + part] == 999
    assert "blocker_cluster" not in ledger["breakdown_us"]["sleep"]
    waits = ledger["wait_rows"]["sleep"]
    assert sum(r["impact_us"] for r in waits) == 6000
    groups = [group for r in waits for group in r.get("occupant_groups", [])]
    if part == "higher_capacity_busy":
        group, = groups
        assert group["thread_id"] == 101 and group["loss_us"] == 999
        # The parallel same-frame task must not count towards the 6 ms witness.
        assert group["top_occupants_by_cpu"] == [{"cpu": 2, "threads": [
            {"thread_name": "CpuHog", "thread_id": 777, "occupied_ns": 6_000_000}]}]
    else:
        assert not groups


@pytest.mark.parametrize("platform", ["guest", "aosp"])
@pytest.mark.parametrize("covered_ms", [0, 49, 50, 51])
def test_unmarked_load_uses_original_running_coverage(tmp_path, platform, covered_ms):
    from test_native_frame_local_conclusion import trace
    from test_native_frame_report_parity import execute, _source
    from perfsage.report_html_projection import project_frame_fields
    from perfsage.vnext.frame_local_projection import running_observation_text
    work = [(1_000_000, (1 + covered_ms) * 1_000_000, "measure")] if covered_ms else []
    path = trace(tmp_path / "sparse.ftrace", supply=True, work=work)
    analysis = execute(tmp_path, [_source("s", path, platform=platform)], platform)
    frame = next(f for f in analysis["findings"] if f.get("scope", {}).get("do_frame_vsync_id") == 42)
    ledger = frame["frame_attribution"]
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]
    assert 0 < ledger["totals_us"]["load"] < 100_000
    assert ("main" in ledger["sparse_work"]) == (covered_ms < 50)
    if covered_ms < 50:
        obs = ledger["sparse_work"]["main"]
        assert obs["root_cause_id"] == "unknown_cpu_execution"
        assert obs["title"] == "未知CPU执行耗时(函数覆盖不足)"
        assert obs["observed_work_ns"] == 100_000_000
        assert obs["covered_running_ns"] == covered_ms * 1_000_000
        assert obs["unexplained_running_ns"] == (100 - covered_ms) * 1_000_000
        info = project_frame_fields({"target": {"frame_attribution": ledger}})["target"]["frame_information"]
        assert info["frame_attribution"]["sparse_work"]["main"]["evidence"] == running_observation_text(obs)


@pytest.mark.parametrize("priority", [40, 41])
def test_guest_priority_at_preemption(tmp_path, priority):
    path = joint_supply_trace(tmp_path / "switch.ftrace")
    rows = path.read_text(encoding="utf8").splitlines(keepends=True)
    for second in (1.0, 1.6):
        rows.extend([
            f"com.example.app-100 (100) [000] .... {second+.002:.9f}: sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio={priority} prev_state=R+ ==> next_comm=peer next_pid=88 next_prio=80\n",
            f"peer-88 (88) [000] .... {second+.004:.9f}: sched_switch: prev_comm=peer prev_pid=88 prev_prio=80 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=80\n",
        ])
    rows.sort(key=lambda line: float(line.split(".... ")[1].split(":")[0]))
    path.write_text("".join(rows), encoding="utf8")
    frame = selected(execute(tmp_path, path)[0])
    a = frame["frame_attribution"]
    if priority == 40:
        assert a["breakdown_us"]["supply"]["priority_insufficient"] == 2000
        assert a["ready_threads"]["priority_insufficient"][0]["direct"]["thread_id"] == 88
        assert a["priority_boundary_uncertain_us"] >= 2000
        assert not a["preemptors"]
    else:
        assert a["preemptors"][0]["successor_tid"] == 88
        assert a["preemptors"][0]["direct_overlap_us"] == 2000


def test_matched_delta_and_report(tmp_path):
    from test_native_frame_difference import pair
    result, frame = pair(tmp_path, dict(duration=.08, work=[(1.005, 1.035, "layout")]),
                        dict(duration=.04, work=[(1.005, 1.015, "layout")]), threshold_ms=50)
    info = frame_information({}, finding=frame)
    delta = info["frame_attribution_difference"]
    assert result["findings"]
    assert all(r["target_us"] - r["baseline_us"] == r["delta_us"] for r in delta["ranking"])
    assert delta["duration_us"] == 40_000 == sum(delta["totals_us"].values())
    for key, value in delta["totals_us"].items():
        assert value == sum(delta["breakdown_us"][key].values())


def test_incomplete_reference_keeps_measurements_without_promoting_conclusion(tmp_path):
    from test_native_frame_difference import pair
    frequency = [(.9, 2000), (1.12, 2000)]
    result, target = pair(tmp_path, dict(duration=.08, frequency=frequency),
                          dict(duration=.04, frequency=frequency, running_start=1.003, lost=True))
    match = target["comparison"]["frame_match"]
    reference, = [row for row in result["findings"] if row["observation_id"] == match["baseline_observation_id"]]
    assert reference["primary_conclusion"]["reason"] == "incremental_scheduler_coverage_incomplete"
    assert reference["frame_attribution"]["totals_us"]["unresolved"] == 3_000
    delta = target["frame_attribution_difference"]
    assert sum(delta["totals_us"].values()) == delta["duration_us"] == 40_000
    assert all("_frame_measurements" not in row for row in result["findings"])


def test_attribution_replaces_existing_card_rows(tmp_path):
    import json
    import re
    import subprocess
    from pathlib import Path
    from perfsage.reporting import ReportRenderer
    from test_native_frame_difference import adapt, pair

    frequency = [(.9, 2000), (1.12, 2000)]
    result, _ = pair(tmp_path, dict(duration=.08, frequency=frequency, work=[(1.005, 1.035, "layout")]),
                     dict(duration=.04, frequency=frequency, work=[(1.005, 1.015, "layout")]), threshold_ms=50)
    html = "".join(ReportRenderer().chunks(adapt(result)))
    payload = json.loads(re.search(r"const REPORT_DATA = (.*?);</script>", html, re.S).group(1))
    item = next(row for row in payload["frame"]["items"] if row.get("baseline"))
    for side, length in (("target", 80000), ("baseline", 40000)):
        assert item[side]["frame_information"]["frame_attribution"]["duration_us"] == length
        assert "frame_attribution" not in item[side]
    script = r"""
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const item=JSON.parse(fs.readFileSync(0,'utf8'));
const source=fs.readFileSync(process.argv[2],'utf8');
const slice=(start,end)=>source.slice(source.indexOf(start),source.indexOf(end,source.indexOf(start)));
const context={esc:String,causeTitle:String,displayNumber:String};
vm.createContext(context);
vm.runInContext('const SHOW_FRAME_KEY_EVIDENCE=true;const SHOW_OPTIMIZATION_SOLUTIONS=false;'+
  slice('function frameAttributionRows(', 'function frameInformation(')+
  slice('function groupLockEvents(', 'const issueFramesByKey')+
  slice('function targetFrameAnalysis(', 'function candidateIndex('),context);
const legacy={analysis_results:[{root_cause:'old verdict'}]};
assert(context.targetFrameAnalysis(legacy,'单帧分析',[]).includes('old verdict'));
const boundary={frame_attribution:{duration_us:20001,impact_threshold_us:1001,
 totals_us:{supply:20001},breakdown_us:{supply:{frequency_ramp:1000,thermal_limit:1001,priority_insufficient:18000}}}};
const originalLedger=JSON.stringify(boundary);
assert.equal(context.frameAttributionRows(boundary).map(r=>r.impact_us).join(','),'18000,1001');
assert.equal(JSON.stringify(boundary),originalLedger);
const rankedLedger={
 duration_us:10000,impact_threshold_us:500,totals_us:{load:6000,unresolved:4000},
 breakdown_us:{load:{main:6000},unresolved:{missing:4000}},
 functions:[500,1000,1500,2000,1000].map((load_us,i)=>({role:'main',name:'fn'+i,load_us,calls:1}))};
const ranked=context.frameAttributionRows({frame_attribution:rankedLedger});
assert.equal(ranked.map(r=>r.impact_us).join(','),'2000,1500,1000,1000,500');
assert.equal(ranked.reduce((sum,row)=>sum+row.share,0),6000);
assert.equal(context.frameAttributionRows({frame_attribution:rankedLedger},false,true).length,6);
const tiny={...legacy,frame_attribution:{duration_us:21000,impact_threshold_us:1050,
 totals_us:{load:21000},breakdown_us:{load:{main:21000}},
 functions:Array.from({length:21},(_,i)=>({role:'main',name:'fn'+i,load_us:1000,calls:1}))}};
const emptyCard=context.targetFrameAnalysis(tiny,'单帧分析',[]);
assert(emptyCard.includes('5%')&&!emptyCard.includes('old verdict')&&!emptyCard.includes('fn0'));
assert.equal((emptyCard.match(/class="analysis-result-root"/g)||[]).length,1);
assert(emptyCard.includes('>原因待确认</div>')&&emptyCard.includes('1.050 ms'));
const pairedBoundary={frame_attribution_difference:{
 ...boundary.frame_attribution,status:'measured',target_duration_us:20001,duration_us:-4000}};
assert.equal(context.frameAttributionRows(pairedBoundary,true).map(r=>r.impact_us).join(','),'18000,1001');
assert.equal(context.frameAttributionRows(pairedBoundary,true,true).length,3);
const rankedDelta={...rankedLedger,target_duration_us:10000,
 duration_us:2000,function_changes:rankedLedger.functions.map(fn=>({...fn,delta_us:fn.load_us}))};
for(const status of ['measured','new_frame']){
 const card={baseline_match:{matched:status==='measured'},target:{frame_attribution:rankedLedger,
 frame_attribution_difference:{...rankedDelta,status}}};
 const eligible=context.displayedFrameRows(card);
 assert.equal(eligible.map(r=>r.impact_us).join(','),'2000,1500,1000,1000,500');
 assert(eligible.every(r=>r.levels.length>1));
}
item.target.analysis_results=legacy.analysis_results;
const actual=context.pairedFrameAnalysis(item);
for(const delta of [-3000,3000]){
 const onlyEntry={baseline_match:{matched:true},target:{frame_attribution_difference:{
  status:'measured',duration_us:delta,totals_us:{load:delta},breakdown_us:{load:{main:delta}},
  function_changes:[{role:'main',frame_entry:true,name:'doFrame',delta_us:delta}]}}};
 const view=context.frameDifferenceAnalysis(onlyEntry);
 assert(view.includes(delta>0?'+3.000 ms':'-3.000 ms'));
 assert(!view.includes('doFrame')&&!view.includes('耗时无变化'));
}
for(const name of ['H:ReceiveVsync name:rs','H:UIVsyncTask[timestamp:1]','Choreographer#doFrame 1','DrawFrames 2']){
 const funcs=[{role:'main',name,frame_entry:true,load_us:8000,delta_us:8000},
   {role:'main',name:'onDrawChild',calls:1,load_us:2000,delta_us:2000,target_us:3000,baseline_us:1000}];
 const data={duration_us:10000,totals_us:{load:10000},breakdown_us:{load:{main:10000}},
   functions:funcs,function_changes:funcs,status:'measured'};
 const one=context.frameAttributionRows({frame_attribution:data});
 assert.equal(one[0].share,2000);
 for(const list of [one,context.frameAttributionRows({frame_attribution_difference:data},true)]){
   assert.equal(list.length,1);
   assert.equal(list[0].root_cause,'高负载·onDrawChild');
   assert.equal(list[0].impact_us,2000);
 }
}
assert.equal((actual.match(/class="analysis-result-group"/g)||[]).length,2);
assert(!/old verdict|帧耗时分解|耗时差异（目标|NaN|undefined/.test(actual));
assert(!/frame-cause-|查看证据|本类合计/.test(actual));
assert(actual.includes('class="analysis-result-root" title="高负载·布局（layout）"'));
assert(actual.includes('class="analysis-result-evidence"'));
assert(!/高负载·(主线程|渲染线程)·/.test(actual));
assert.equal(context.displayedFrameRows(item)[0].root_cause,'高负载·布局（layout）负载增加');
assert.equal(context.frameAttributionRows(
  {frame_attribution_difference:context.framePairAttribution(item)},true)[0].root_cause,'高负载·布局（layout）');
for(const frame of [item.target,item.baseline]){
  const rows=context.frameAttributionRows(frame);
  assert(rows.length<=5);
  const full=frame.frame_information.frame_attribution;
  assert.equal(Object.values(full.totals_us).reduce((a,b)=>a+b,0),full.duration_us);
  for(const row of rows)assert(Math.abs(row.share-row.impact_us*10000/full.duration_us)<1);
}
const diff=context.frameDifferenceAnalysis(item);
assert(diff.includes('差异分析')&&!diff.includes('分析窗口'));
assert(!diff.includes('analysis-result-index">Δ'));
assert(diff.includes('analysis-result-index">1'));
assert.equal((diff.match(/class="analysis-result-group"/g)||[]).length,1);
const supplyRows=context.frameAttributionRows({frame_attribution:{
  revision:4,duration_us:5000,totals_us:{supply:5000},
  breakdown_us:{supply:{cluster:1500,priority_insufficient:1300,cpu_competition:1200,affinity_wait:700,cpu_quota:300}},
  cluster_us:{affinity_capacity:1500},competition_peers:[
    {entry:'supply',waiter_tid:1,thread_id:82,thread_name:'Worker',overlap_us:1200}]}});
assert.equal(supplyRows.map(r=>r.root_cause).join('|'),[
  '供给不足·核簇供给不足·CPU亲和性限制','供给不足·CPU调度延迟·优先级不足',
  '供给不足·CPU调度延迟·CPU竞争','供给不足·CPU调度延迟·CPU亲和性限制','供给不足·CPU调度延迟·CPU配额限制'].join('|'));
assert.match(supplyRows[2].evidence,/Worker.*82/);
const episodes=id=>[{thread_id:10,priority:100,start_us:0,end_us:1000,source_line:id,
  direct:{thread_id:id,thread_name:'actor-'+id,source_line:id,start_us:0,end_us:1000,cpu:0,priority:90}}];
const readyFrame={revision:6,duration_us:2000,totals_us:{supply:2000},breakdown_us:{
  supply:{priority_insufficient:1000,cpu_competition:1000}},
  ready_threads:{priority_insufficient:episodes(501),cpu_competition:episodes(502)}};
const readyPanel=context.targetFrameAnalysis({frame_attribution:readyFrame},'单帧分析',[]);
assert(readyPanel.includes('actor-501')&&readyPanel.includes('actor-502'));
assert.equal((readyPanel.match(/直接抢占线程（1）/g)||[]).length,2);
const pairedReady=context.frameAttributionRows({frame_attribution_difference:{...readyFrame,status:'measured'},
  targetLedger:readyFrame,baselineLedger:{...readyFrame,ready_threads:{priority_insufficient:episodes(503)}}},true,true);
const lowReady=pairedReady.find(r=>r.traceBinding.part==='priority_insufficient');
const pairedReadyHtml=context.compactCauseEvidence(null,true,lowReady);
assert(pairedReadyHtml.includes('actor-501')&&pairedReadyHtml.includes('actor-503')&&!pairedReadyHtml.includes('actor-502'));
const clusterWait=context.frameAttributionRows({frame_attribution:{revision:4,duration_us:5000,
  totals_us:{sleep:5000},breakdown_us:{sleep:{blocker_cluster:5000}},
  entry_blockers:{sleep:[{thread_name:'Worker',thread_id:82,parts_us:{cluster:5000},episodes:1}]}},
  analysis_results:[{root_cause_scope:'blocking_dependency',root_cause_id:'blocker_cpu_supply',
    root_cause_thread_id:82,root_cause:'主线程被Worker阻塞，供给不足'}]});
assert.equal(clusterWait[0].root_cause,'同步等待·主线程被Worker阻塞，核簇供给不足');
const mixed=context.frameAttributionRows({frame_attribution_difference:{
  status:'measured',duration_us:-1000,totals_us:{load:-1460,io:460},
  breakdown_us:{load:{main:-1460},io:{long_io:1703,other_short_io:-1243}}
}},true);
assert.equal(mixed.length,1);
assert.equal(mixed[0].root_cause,'同步等待·线程IO阻塞');
assert.equal(mixed[0].amount,'+0.460 ms');
const swappedCores=context.frameAttributionRows({frame_attribution_difference:{
  status:'measured',duration_us:0,totals_us:{supply:0},breakdown_us:{supply:{}},
  cluster_us:{higher_capacity_busy:900,migration_opportunity:-900}
}},true);
assert.equal(swappedCores.map(r=>r.impact_us).join(','),'900');
assert.equal(swappedCores[0].root_cause,'供给不足·高算力核被占用');
const residual=context.frameAttributionRows({frame_attribution_difference:{
  status:'measured',duration_us:7000,totals_us:{load:6000,supply:1000},
  breakdown_us:{load:{main:6000},supply:{frequency_ramp:1000}}
}},true);
const waitSwap=context.frameAttributionRows({frame_attribution_difference:{
  revision:5,status:'measured',duration_us:0,totals_us:{d:0},breakdown_us:{d:{blocker_load:0}},
  wait_rows:{d:[{part:'blocker_load',thread_name:'WorkerA',waiter:'Render',thread_id:2,
    baseline_us:0,target_us:3500,impact_us:3500},{part:'blocker_load',thread_name:'WorkerB',
    waiter:'Render',thread_id:3,baseline_us:3500,target_us:0,impact_us:-3500}]}
}},true);
assert.equal(waitSwap[0].root_cause,'同步等待·Render被WorkerA阻塞，WorkerA线程高负载');
assert.equal(waitSwap[0].impact_us,3500);
assert.equal(waitSwap.length,1);
assert(waitSwap[0].evidence.includes('新增问题'));
const numbered={part:'blocker_load',thread_name:'OS_IPC_1_2184',display_thread_name:'OS_IPC',
  waiter:'Render-23',display_waiter:'Render',thread_id:2184,episodes:1,exclusive_us:3500,impact_us:3500};
const numberedLedger={revision:5,duration_us:3500,totals_us:{sleep:3500},
  breakdown_us:{sleep:{blocker_load:3500}},wait_rows:{sleep:[numbered]}};
const numberedSingle=context.frameAttributionRows({frame_attribution:numberedLedger})[0];
assert.equal(numberedSingle.root_cause,'同步等待·Render被OS_IPC阻塞，OS_IPC线程高负载');
assert(numberedSingle.evidence.includes('OS_IPC_1_2184（TID 2184）'));
const sleeper=us=>({...numberedLedger,duration_us:100000,impact_threshold_us:5000,
  totals_us:{sleep:us},breakdown_us:{sleep:{blocker_active_sleep:us}},
  wait_rows:{sleep:[{...numbered,part:'blocker_active_sleep',impact_us:us,exclusive_us:us}]}});
const asleep=context.frameAttributionRows({frame_attribution:sleeper(5000)});
assert.equal(asleep.length,1);
assert.equal(asleep[0].root_cause,'同步等待·Render被OS_IPC阻塞，主动休眠');
assert.equal(asleep[0].impact_us,5000);
assert(asleep[0].evidence.includes('未观测到其他线程唤醒'));
const below=context.frameAttributionRows({frame_attribution:sleeper(4999)});
assert.deepEqual(Array.from(below,r=>r.root_cause),['原因待确认']);
assert.match(below[0].evidence,/低于.*5%.*4\.999 ms/);
const sleepBook=sleeper(5000);
sleepBook.source_id='s';
sleepBook.wait_rows.sleep[0].waiting_thread_id=100;
sleepBook.entry_blockers={sleep:[{...sleepBook.wait_rows.sleep[0],intervals_us:[[1000,9000]]}]};
sleepBook.trace_ranges_us=[['sleep','active_sleep',2184,2000,7000,100]];
const stateTrack=thread_id=>({thread_id,kind:'state',events:[
  {id:'s'+thread_id,name:'Sleep',start_ms:1,end_ms:9}]});
require(require('node:path').join(require('node:path').dirname(process.argv[2]),'frame_trace_evidence.js'));
const sleepWindow=PerfSageFrameTraceEvidence.attributionWindow(
  {source_id:'s',start_ns:0,duration_ms:100,tracks:[stateTrack(2184),stateTrack(100)]},
  {frame_attribution:sleepBook},context.frameAttributionRows({frame_attribution:sleepBook}));
assert.deepEqual(sleepWindow.evidence_events.map(e=>[e.thread_id,e.ranges]),[
  [2184,[{start_ms:2,end_ms:7}]],[100,[{start_ms:2,end_ms:7}]]]);
const gapBook=JSON.parse(JSON.stringify(sleepBook).replaceAll('active_sleep','wakeup_unobserved'));
const gapRows=context.frameAttributionRows({frame_attribution:gapBook});
assert.equal(gapRows[0].root_cause,'同步等待·Render被OS_IPC阻塞，未观测到下层唤醒');
const gapWindow=PerfSageFrameTraceEvidence.attributionWindow(
  {source_id:'s',start_ns:0,duration_ms:100,tracks:[stateTrack(2184),stateTrack(100)]},
  {frame_attribution:gapBook},gapRows);
assert.deepEqual(gapWindow.evidence_events.map(e=>[e.thread_id,e.ranges]),[
  [100,[{start_ms:2,end_ms:7}]]]);
const relationBook=JSON.parse(JSON.stringify(gapBook).replaceAll('wakeup_unobserved','relation_only'));
relationBook.breakdown_us.sleep={blocker_unresolved:5000,blocker_load:200};
relationBook.wait_rows.sleep.push({...relationBook.wait_rows.sleep[0],part:'blocker_load',impact_us:200});
relationBook.totals_us.sleep=5200;
const measuredRelation=context.frameAttributionRows({frame_attribution:relationBook});
assert.equal(measuredRelation.length,1);
assert.equal(measuredRelation[0].root_cause,'同步等待·Render被OS_IPC阻塞，阻塞线程根因待确认');
assert.equal(measuredRelation[0].impact_us,5000);
assert(measuredRelation[0].evidence.includes('无法确认阻塞线程自身的耗时原因'));
const legacyRelation=JSON.parse(JSON.stringify(relationBook).replaceAll('blocker_relation_only','blocker_unresolved'));
legacyRelation.duration_us=100000;
legacyRelation.totals_us.sleep=100000;
legacyRelation.breakdown_us.sleep={blocker_unresolved:98000,blocker_load:2000};
legacyRelation.wait_rows.sleep[0].impact_us=98000;
legacyRelation.wait_rows.sleep[1].impact_us=2000;
for(const worker of legacyRelation.wait_rows.sleep)worker.exclusive_us=100000;
const legacyHead=context.frameAttributionRows({frame_attribution:legacyRelation})[0];
assert.equal(legacyHead.root_cause,measuredRelation[0].root_cause);
assert.equal(legacyHead.impact_us,98000);
delete legacyRelation.wait_rows.sleep[0].thread_id;
assert.equal(context.frameAttributionRows({frame_attribution:legacyRelation})[0].root_cause,'原因待确认');
const relationWindow=PerfSageFrameTraceEvidence.attributionWindow(
  {source_id:'s',start_ns:0,duration_ms:100,tracks:[stateTrack(2184),stateTrack(100)]},
  {frame_attribution:relationBook},measuredRelation);
assert.deepEqual(relationWindow.evidence_events.map(e=>[e.thread_id,e.ranges]),[
  [100,[{start_ms:2,end_ms:7}]]]);
relationBook.wait_rows.sleep[0].impact_us=4999;
relationBook.breakdown_us.sleep.blocker_unresolved=4999;
relationBook.totals_us.sleep=5199;
assert(!context.frameAttributionRows({frame_attribution:relationBook}).some(row=>row.traceBinding?.worker));
const numberedDelta=context.frameAttributionRows({frame_attribution_difference:{...numberedLedger,
  status:'measured',wait_rows:{sleep:[{...numbered,thread_name:'cgi-ui-4',display_thread_name:'cgi-ui',
  baseline_us:500,target_us:4000}]}}},true)[0];
assert.equal(numberedDelta.root_cause,'同步等待·Render被cgi-ui阻塞，cgi-ui线程高负载');
assert.equal(numberedDelta.levels.join('·'),numberedDelta.root_cause);
assert.equal(numberedDelta.impact_us,3500);
assert.equal(context.frameTitleText('ART InternTable锁竞争，TP-CPUBound-2线程优先级反转'),
  'ART InternTable锁竞争，TP-CPUBound线程优先级反转');
assert.equal(context.frameTitleText('GLES3高负载'),'GLES3高负载');
assert.deepEqual(Array.from(residual,r=>r.impact_us),[1000]);
assert.match(residual[0].root_cause,/提频慢/);
const first=context.frameAttributionRows({function_name:'FixedA',
  analysis_results:[{root_cause:'SlowTail高负载',root_cause_id:'function_load',evidence:'SlowTail：原证据'}],
  frame_attribution:{duration_us:8000,totals_us:{load:8000},breakdown_us:{load:{main:8000}},
    functions:[{role:'main',name:'FixedA',display_title:'FixedA高负载',load_us:8000,calls:1}]}})[0];
assert.equal(first.root_cause,'高负载·FixedA');
assert(!first.evidence.includes('SlowTail'));
const dependency={analysis_results:[{root_cause_scope:'blocking_dependency',root_cause_id:'function_load',
    root_cause:'GC: Wait For Completion Alloc被Worker阻塞，ProcessMarkStack高负载'}],
  frame_attribution:{duration_us:2000,totals_us:{sleep:2000},breakdown_us:{sleep:{blocker_load:2000}},
    display_titles:{sleep:'gc_completion_wait被Worker阻塞，Worker线程高负载'},
    entry_blockers:{sleep:[{thread_name:'Worker',thread_id:25,mechanism:'load',episodes:1,exclusive_us:2000,parts_us:{load:2000}}]}}};
assert.equal(context.frameAttributionRows(dependency)[0].root_cause,'同步等待·GC: Wait For Completion Alloc被Worker阻塞，ProcessMarkStack高负载');
const workerSupply=context.frameAttributionRows({
  analysis_results:[{root_cause_scope:'blocking_dependency',root_cause_id:'cpu_supply',root_cause_thread_id:25,
    root_cause:'UI被Worker阻塞，供给不足',evidence:'累计阻塞贡献 20.77 ms'}],
  frame_attribution:{duration_us:19000,totals_us:{sleep:19000},
    breakdown_us:{sleep:{blocker_cluster:18548,blocker_other_frequency:452}},
    entry_blockers:{sleep:[{thread_name:'Worker',thread_id:25,parts_us:{cluster:18548,other_frequency:452},episodes:2}]}}});
assert.equal(workerSupply[0].root_cause,'同步等待·UI被Worker阻塞，供给不足·核簇供给损失');
assert.equal(workerSupply.length,1); // 452 us is below 5% of 19 ms.
assert.equal(workerSupply[0].share,9762);
assert(workerSupply[0].evidence.includes('核簇供给损失'));
assert(workerSupply[0].evidence.includes('18.548 ms')&&workerSupply[0].summary_evidence.includes('汇总证据'));
assert.equal(workerSupply.filter(r=>r.summary_evidence?.includes('20.77 ms')).length,1);
const blockedParts={cluster:800,other_limit:500,frequency_ramp:400,sustained_low:200,other_frequency:100};
const sleep=Object.fromEntries(Object.entries(blockedParts).map(([key,t])=>['blocker_'+key,t]));
const blocked={duration_us:2000,totals_us:{sleep:2000},breakdown_us:{sleep}};
const named=context.frameAttributionRows({frame_attribution:{...blocked,
  entry_blockers:{sleep:[{thread_name:'Worker',thread_id:25,parts_us:blockedParts,episodes:1}]}}});
const blockedDelta=context.frameAttributionRows({frame_attribution_difference:{...blocked,status:'measured'}},true);
for(const rows of [named,blockedDelta]){
  assert.equal(rows.map(r=>r.impact_us).join(','),'800,500,400,200,100');
  assert(!rows.some(r=>r.root_cause.endsWith('供给不足')));
  assert(rows.some(r=>r.root_cause.endsWith('限频'))&&rows.some(r=>r.root_cause.endsWith('提频慢')));
}
dependency.analysis_results=[];
assert.equal(context.frameAttributionRows(dependency)[0].root_cause,'同步等待·GC完成等待被Worker阻塞，Worker线程高负载');
assert.match(context.frameAttributionRows(dependency)[0].evidence,/Worker（TID 25）/);
const supply=context.frameAttributionRows({frame_attribution:{
  duration_us:11804,totals_us:{supply:11804},
  breakdown_us:{supply:{cluster:6810,wake_queue:4039,preempted:879,other_ready:76}},
  cluster_us:{higher_capacity_busy:6795,migration_opportunity:12,lower_capacity:3},
  occupant_groups:[{role:'main',thread_id:101,loss_us:6795,top_occupants_by_cpu:[
    {cpu:7,threads:[{thread_id:200,thread_name:'Other',occupied_ns:8000000}]}]}]
}});
assert.equal(supply.length,3);
assert.equal(supply[0].root_cause,'供给不足·高算力核被占用');
assert(!supply.some(r=>r.root_cause==='供给不足·未迁大核'));
const clusterDelta=context.frameAttributionRows({frame_attribution_difference:{
  status:'measured',duration_us:-7578,totals_us:{supply:-7578},breakdown_us:{supply:{cluster:-7578}}
}},true);
assert.equal(clusterDelta.length,0);
const newWork={status:'measured',duration_us:-4999,totals_us:{load:-4999},breakdown_us:{load:{main:-4999}},
  function_changes:[{name:'gone',role:'main',target_us:0,baseline_us:5000,delta_us:-5000},
    {name:'added',role:'main',observed_side:'target',target_us:1,baseline_us:0,delta_us:1}]};
const regressions=context.frameAttributionRows({frame_attribution_difference:newWork},true);
assert.equal(regressions.length,1);
assert.equal(regressions[0].impact_us,1);
assert(regressions[0].evidence.includes('新增问题，基线 0.000 ms → 目标 0.001 ms'));
assert.equal(newWork.function_changes[0].delta_us,-5000);
assert.equal(supply[1].root_cause,'供给不足·CPU调度延迟·唤醒后排队');
assert.equal(supply.map(r=>r.impact_us).join(','),'6795,4039,879');
const flat=context.analysisResultList(supply,'目标帧根因',[],false);
assert.equal((flat.match(/class="analysis-result-item"/g)||[]).length,3);
assert(!flat.includes('低算力核运行'));
assert(flat.includes('class="root-cause-evidence-title">主线程（TID 101）'));
assert(flat.includes('<div class="table-wrap"><table class="cpu-occupants">'));
assert(flat.includes('CPU 7')&&flat.includes('Other（TID 200） 8.000 ms'));
const ioCard=io=>context.analysisResultList(context.frameAttributionRows({frame_attribution:{
  duration_us:1000,totals_us:{io:1000},breakdown_us:{io:{long_io:1000}},
  io_details:[{role:'main',thread_id:101,waits:1,...io}]
}}),'目标帧根因',[],false);
const associated=ioCard({overlapping_files:['/data/a'],scope_files:['dev 1:2 ino 3']});
assert(!associated.includes('/data/a')&&!associated.includes('dev 1:2 ino 3'));
assert(!associated.includes('IO 相关文件')&&!associated.includes('折算影响时长'));
assert(ioCard({}).includes('未提供可关联的文件路径'));
assert.equal((flat.match(/class="analysis-result-evidence"/g)||[]).length,supply.length);
assert(flat.includes('<div class="analysis-result-evidence">'+supply[0].evidence+'</div>'));
const oldWork={root_cause:'图片解码',root_cause_id:'image_decode',work_source_lines:[81],evidence:'解码原始证据'};
const markedFrame={analysis_results:[oldWork],frame_attribution:{duration_us:2000,totals_us:{load:2000},
  breakdown_us:{load:{main:2000}},functions:[{role:'main',name:'decode',source_line:81,calls:1,load_us:2000}]}};
assert.equal(context.frameAttributionRows(markedFrame)[0].root_cause,'高负载·图片解码');
const prepare={role:'main',specialty:'oh_rs_prepare_execution',display_title:'RS场景准备',
 raw_name:'H:RSUniRender:QuickPrepareScreenRenderNode nodeId[7108170874880]',calls:14,
 running_us:1210,load_us:730,exclusive_leaves_us:{'nodeId[<number>]':730},example_path:'H:ReceiveVsync'};
prepare.trace_points_us={'RSUniRender:QuickPrepareScreenRenderNode':230,'RSUniRender::QuickPrepare':500};
const prepareRow=context.frameAttributionRows({frame_attribution:{duration_us:730,totals_us:{load:730},
 breakdown_us:{load:{main:730}},functions:[prepare]}})[0];
assert.equal(prepareRow.root_cause,'高负载·RSUniRender::QuickPrepare等');
const traceTitle=(raw_name,trace_points_us,specialty)=>context.frameAttributionRows({frame_attribution:{
 duration_us:730,totals_us:{load:730},breakdown_us:{load:{main:730}},
 functions:[{role:'main',raw_name,load_us:730,calls:1,trace_points_us,specialty}]}})[0].root_cause;
assert.equal(traceTitle('measure',{measure:730},'measure'),'高负载·测量（measure）');
assert.equal(traceTitle('draw',{draw:730},'draw'),'高负载·绘制（draw）');
assert.equal(traceTitle('VRI[SplashActivity]-relayoutWindow#first=true',{VRI:730}),
 '高负载·VRI[SplashActivity]-relayoutWindow');
assert.equal(traceTitle('RV OnBindView',{'RV OnBindView':730},'android_rv_bind'),
 '高负载·绑定 ViewHolder（RV OnBindView）');
assert.equal(traceTitle('RV CreateView',{'RV CreateView':300,inflate:430},'android_rv_create'),
 '高负载·inflate等');
assert.equal(prepareRow.evidence,'影响时长 0.730 ms · 100.00%，主线程，排他 Running 1.210 ms，调用 14 次');
const textPaint=context.frameAttributionRows({frame_attribution:{duration_us:730,totals_us:{load:730},
 breakdown_us:{load:{main:730}},functions:[{...prepare,raw_name:'H:[Text][id:36] paint[offset:0,0]',
 trace_points_us:{H:730}}]}})[0];
assert.equal(textPaint.root_cause,'高负载·[Text] paint');
const drawn=context.frameAttributionRows({frame_attribution:{duration_us:730,totals_us:{load:730},
 breakdown_us:{load:{render:730}},functions:[{...prepare,role:'render',specialty:'oh_rs_draw_execution',
 trace_points_us:{'RSSurfaceRenderNodeDrawable::OnDraw':730},surface_draws:[
 {pid:100,process_name:'com.example.app',surface:'App',running_us:400}]}]}})[0];
assert(drawn.evidence.includes('com.example.app（PID 100） 0.400 ms'));
assert.equal(drawn.impact_us,730);
const inflateRow=context.frameAttributionRows({frame_attribution_difference:{status:'measured',
 duration_us:100,totals_us:{load:100},breakdown_us:{load:{main:100}},function_changes:[{
 role:'main',name:'inflate',display_title:'视图创建/布局膨胀占用关键帧',baseline_us:300,target_us:400,delta_us:100,
 target_trace_points_us:{inflate:400},baseline_trace_points_us:{inflate:300}}]}
},true)[0];
assert.equal(inflateRow.root_cause,'高负载·inflate');
assert(inflateRow.evidence.includes('基线 0.300 ms → 目标 0.400 ms'));
assert.equal(context.frameAttributionRows(markedFrame)[0].evidence,'影响时长 2.000 ms · 100.00%，'+oldWork.evidence);
markedFrame.frame_attribution.functions[0].source_line=82;
assert(!context.frameAttributionRows(markedFrame)[0].evidence.includes(oldWork.evidence));
const shared=context.frameAttributionRows({function_name:'measure',analysis_results:[
  {root_cause:'测量（关联组件）高负载',root_cause_id:'function_load',evidence:'汇总两处测量'}],
  frame_attribution:{duration_us:6000,totals_us:{load:6000},breakdown_us:{load:{main:6000}},
    functions:['other','measure','measure'].map((name,i)=>({role:'main',name,calls:1,load_us:3000-i*1000}))}});
assert.equal(shared[1].root_cause,'高负载·测量（关联组件）');
assert(shared[1].summary_evidence.includes('汇总两处测量')&&!shared[2].summary_evidence);
assert(!shared[0].summary_evidence);
const ramp=context.frameAttributionRows({analysis_results:[
  {root_cause_id:'frequency_ramp_delay',root_cause:'提频慢',evidence:'原来的提频证据'}],
  frame_attribution:{duration_us:10000,totals_us:{supply:10000},
  breakdown_us:{supply:{frequency_ramp:5000,sustained_low:3000,other_ready:1500,other_limit:500}}}});
assert.equal(ramp.map(r=>r.root_cause).join(','),'供给不足·提频慢,供给不足·持续低频运行,供给不足·CPU调度延迟,供给不足·限频');
assert.equal(ramp[0].evidence,'影响时长 5.000 ms · 50.00%，原来的提频证据');
assert(ramp[1].evidence.includes('持续低频运行'));
const graded={function_name:'measure',analysis_results:[
  {root_cause:'测量高负载',root_cause_id:'function_load',root_cause_scope:'frame_thread',rank:2,
    evidence:'measure：排他 Running 10.10 ms，等效大核 10.00 ms，调用 2 次，影响时长 10.00 ms'}],
  frame_attribution:{duration_us:12000,totals_us:{load:12000},breakdown_us:{load:{main:12000}},
    functions:[{role:'main',raw_name:'measure',calls:2,load_us:10000},{role:'main',name:'other',calls:1,load_us:2000}]}};
const gradedHtml=context.targetFrameAnalysis(graded,'单帧分析',[1,2].map(rank=>({
  rank,root_cause_id:'function_load',other_functions:[{function_name:'originalFn'+rank,cnt:2,running_time:10.1}]})));
assert(gradedHtml.includes('高负载·测量')&&gradedHtml.includes(graded.analysis_results[0].evidence));
assert(gradedHtml.includes('关键证据')&&gradedHtml.includes('originalFn2')&&!gradedHtml.includes('originalFn1'));
assert(gradedHtml.includes('10.000 ms · 83.33%'));
const markedMeasure=context.frameAttributionRows({...graded,frame_attribution:{...graded.frame_attribution,
  functions:[{name:'measure',role:'main',specialty:'measure',display_title:'测量高负载',load_us:10000,calls:1}]}})[0];
assert.equal(markedMeasure.impact_us,10000);
assert(markedMeasure.summary_evidence.includes(graded.analysis_results[0].evidence));
const bound={function_name:'H:JSView: ExecuteRerender',analysis_results:[
 {root_cause:'组件重新渲染（关联 ClockWeatherCard）高负载',root_cause_id:'function_load',rank:7,
  root_cause_scope:'frame_thread',thread_id:5120,evidence:'Trace 完整性不足；原始对象绑定记录'}],
 frame_attribution:{duration_us:10000,totals_us:{load:10000},breakdown_us:{load:{main:10000}},
 functions:[{role:'main',name:'harmony_rerender',raw_name:'H:JSView: ExecuteRerender',specialty:'harmony_rerender',
 display_title:'组件重新渲染高负载',load_us:10000,calls:1}]}};
const boundHtml=context.targetFrameAnalysis(bound,'单帧分析',[{rank:1,root_cause_id:'function_load',
 root_cause_scope:'frame_thread',other_functions:[{function_name:'关联函数',running_time:2.338,cnt:1}]}]);
assert(boundHtml.includes('ClockWeatherCard')&&boundHtml.includes('原始对象绑定记录'));
assert(boundHtml.includes('关联函数')&&boundHtml.includes('10.000 ms'));
const workerCard=context.targetFrameAnalysis({frame_attribution:{duration_us:4000,totals_us:{sleep:4000},
 breakdown_us:{sleep:{blocker_load:3000,blocker_io_wait:1000}},wait_rows:{sleep:[
 {part:'blocker_load',thread_id:33,thread_name:'Worker',impact_us:3000,exclusive_us:4000,episodes:1,
  other_functions:[{function_name:'WorkerDecode',running_time:3,cpu_load:2.125,cnt:1},
   {function_name:'Uncovered',running_time:0.1,equivalent_running_status:'unavailable',cnt:1}]},
 {part:'blocker_io_wait',thread_id:33,thread_name:'Worker',impact_us:1000,exclusive_us:4000,episodes:1,
  io_objects:[{thread_id:33,file:'/worker/file'}],io_details:[{thread_id:33,overlapping_files:['/unrelated']}]}
 ]}}},'单帧分析',[]);
assert(workerCard.includes('WorkerDecode')&&workerCard.includes('/worker/file')&&!workerCard.includes('/unrelated'));
assert(workerCard.includes('Worker 函数负载')&&workerCard.includes('等效大核负载'));
assert(workerCard.includes('2.125 ms')&&workerCard.includes('无法计算（运行区间缺少频率数据）'));
assert(!boundHtml.includes('等效大核负载'));
const paired={baseline_match:{matched:true},target:{...graded,frame_attribution_difference:{
  status:'measured',duration_us:1200,totals_us:{load:1200},breakdown_us:{load:{main:1200}},
  function_changes:[{name:'measure',role:'main',display_title:'测量高负载',delta_us:1200,target_us:10000,baseline_us:8800}]}},
  difference_results:[{...graded.analysis_results[0],evidence:'双侧测量证据'}]};
const compared=context.frameDifferenceAnalysis(paired);
assert(compared.includes('双侧测量证据')&&!compared.includes('排他 Running'));
const workerDelta=context.frameDifferenceAnalysis({baseline_match:{matched:true},target:{frame_attribution_difference:{
 status:'measured',duration_us:1400,totals_us:{sleep:1400},breakdown_us:{sleep:{blocker_load:1400}},
 wait_rows:{sleep:[{part:'blocker_load',thread_name:'Worker',thread_id:33,impact_us:1400,target_us:2400,baseline_us:1000,
  target_other_functions:[{function_name:'TargetDecode',running_time:3,cpu_load:2.4,cnt:2}],
  baseline_other_functions:[{function_name:'BaselineDecode',running_time:2,cpu_load:1,cnt:1,equivalent_running_status:'partial'}]}]}
}},difference_results:[]});
assert(workerDelta.includes('TargetDecode')&&workerDelta.includes('BaselineDecode'));
assert(workerDelta.includes('2.400 ms')&&workerDelta.includes('频率覆盖不完整'));
assert.equal(workerDelta.split('Worker 函数负载').length,2);
assert(workerDelta.includes('<th>目标</th><th>基线</th><th>差值（目标−基线）</th>'));
assert(workerDelta.includes('<td>2.400</td><td>1.000</td><td>+1.400</td>'));
assert(workerDelta.includes('TargetDecode</td><td>排他 Running（ms）</td><td>3.000</td><td>未提供</td>'));
const occupied=(name,tid)=>[{role:'blocker',thread_id:33,loss_us:900,
 top_occupants_by_cpu:[{cpu:4,threads:[{thread_name:name,thread_id:tid,occupied_ns:2000000}]}]}];
const busyWorker={thread_id:33,thread_name:'Worker',waiter:'UI',part:'blocker_higher_capacity_busy',
 impact_us:900,exclusive_us:900,episodes:1};
for(const group of ['sleep','d']){
 const frame={frame_attribution:{revision:5,duration_us:3000,totals_us:{[group]:3000},
  breakdown_us:{[group]:{blocker_higher_capacity_busy:900,blocker_affinity_capacity:800,
   blocker_migration_opportunity:700,blocker_lower_capacity:600}},
  wait_rows:{[group]:[{...busyWorker,occupant_groups:occupied('CpuOwner',901)},
   ...['affinity_capacity','migration_opportunity','lower_capacity'].map((key,i)=>({
    ...busyWorker,part:'blocker_'+key,impact_us:800-i*100}))]}}};
 const html=context.targetFrameAnalysis(frame,'单帧分析',[]);
 assert(!html.includes('核簇供给不足·原因待确认'));
 for(const title of ['高算力核被占用','CPU亲和性限制','未迁大核'])
  assert(html.includes('UI被Worker阻塞，'+title),title);
 assert(html.includes('阻塞线程（TID 33）')&&html.includes('CpuOwner（TID 901） 2.000 ms'));
 assert.equal(html.split('CpuOwner').length,2);
}
const busyDelta=context.frameDifferenceAnalysis({baseline_match:{matched:true},target:{frame_attribution_difference:{
 revision:5,status:'measured',duration_us:900,totals_us:{sleep:900},breakdown_us:{sleep:{blocker_higher_capacity_busy:900}},
 wait_rows:{sleep:[{...busyWorker,target_us:1100,baseline_us:200,
 target_occupant_groups:occupied('TargetPeer',900),baseline_occupant_groups:occupied('BaselinePeer',901)}]}
}},difference_results:[]});
assert(busyDelta.includes('目标帧阻塞线程')&&busyDelta.includes('基线帧阻塞线程'));
assert(busyDelta.indexOf('TargetPeer')>0&&busyDelta.indexOf('BaselinePeer')>busyDelta.indexOf('TargetPeer'));
const sparseFrame={frame_attribution:{revision:5,duration_us:10000,totals_us:{load:10000},
 breakdown_us:{load:{main:8000,render:2000}},functions:[{role:'main',raw_name:'Known',load_us:3000,calls:1},
  {role:'main',raw_name:'doFrame',load_us:1000,calls:1,work_wrapper:true}],
 sparse_work:{main:{title:'未知CPU执行耗时(函数覆盖不足)',root_cause_id:'unknown_cpu_execution',
  thread_id:100,load_us:5000,evidence:'函数覆盖 37.50%，未解释 5.00 ms'}}}};
const sparseRows=context.frameAttributionRows(sparseFrame);
assert.equal(sparseRows[0].root_cause,'高负载·未知CPU执行耗时(函数覆盖不足)');
assert.equal(sparseRows[0].impact_us,5000);
assert.equal(sparseRows.reduce((sum,row)=>sum+row.impact_us,0),8000);
assert(sparseRows[0].evidence.includes('函数覆盖 37.50%'));
assert.equal(sparseRows.length,2);
assert.equal(sparseRows[0].share,5000);
const unclassifiedLoad={duration_us:10000,totals_us:{load:10000},breakdown_us:{load:{main:10000}}};
const unclassified=context.frameAttributionRows({frame_attribution:unclassifiedLoad});
assert.deepEqual(Array.from(unclassified,r=>r.root_cause),['原因待确认']);
assert.match(unclassified[0].evidence,/高负载 10\.000 ms/);
const filled=context.frameAttributionRows({frame_attribution:{...unclassifiedLoad,
 functions:[1400,1300,1200,1100,1000].map((load_us,i)=>({role:'main',raw_name:'work'+i,load_us,calls:1}))}});
assert.equal(filled.map(r=>r.impact_us).join(','),'1400,1300,1200,1100,1000');
assert.equal(filled[0].share,1400);
const invPairs=[{main_tid:100,main_priority:0,blocker_tid:200,blocker_priority:120,duration_us:1000},
 {main_tid:100,main_priority:null,blocker_tid:200,blocker_priority:115,duration_us:500}];
const inversion=context.targetFrameAnalysis({frame_attribution:{duration_us:1500,priority_direction:1,totals_us:{sleep:1500},
 breakdown_us:{sleep:{blocker_priority_inversion:1500}},wait_rows:{sleep:[{...busyWorker,
  part:'blocker_priority_inversion',thread_id:200,impact_us:1500,priority_pairs:invPairs,ready_threads:episodes(504)}]}}},'单帧分析',[]);
assert(inversion.includes('actor-504'));
assert(inversion.includes('主线程优先级 0（TID 100）')&&inversion.includes('阻塞线程优先级 120（TID 200）'));
assert(inversion.includes('调度优先级数值越小越高'));
assert(inversion.includes('主线程优先级 未记录')&&inversion.includes('累计 0.500 ms'));
const multi=context.frameAttributionRows({frame_attribution:{
  duration_us:100000,totals_us:{load:60000,supply:30000,io:10000},
  breakdown_us:{load:{main:60000},supply:{ipa_limit:18000,other_limit:12000},io:{long_io:10000}},
  functions:[30000,20000,6000,4000].map((load_us,i)=>({role:'main',load_us,raw_name:'fn'+i,display_title:'fn'+i+'高负载',calls:1}))
}});
assert.equal(multi.map(r=>r.impact_us).join(','),'30000,20000,18000,12000,10000');
assert.equal(multi.map(r=>r.share).reduce((a,b)=>a+b,0),9000);
assert.equal(multi[1].root_cause,'高负载·fn1');
assert(multi[1].evidence.includes('主线程'));
const io=context.frameAttributionRows({frame_attribution:{duration_us:1400,totals_us:{io:1400},
  breakdown_us:{io:{long_io:1100,other_short_io:300}},display_titles:{io:'应用线程IO阻塞'}}})[0];
assert.equal(io.root_cause,'同步等待·应用线程IO阻塞');
assert.equal(io.impact_us,1400);
assert(io.evidence.includes('IO 阻塞'));
const blockedIo=context.frameAttributionRows({frame_attribution:{duration_us:3000,totals_us:{sleep:3000},
  breakdown_us:{sleep:{blocker_long_io:2000,blocker_frequent_small_io:1000}},
  entry_blockers:{sleep:[{thread_name:'Worker',thread_id:42,episodes:3,parts_us:{long_io:2000,frequent_small_io:1000}}]}}});
assert.equal(blockedIo.length,1);
assert.equal(blockedIo[0].root_cause,'同步等待·线程被Worker阻塞，Worker线程IO阻塞');
assert.equal(blockedIo[0].impact_us,3000);
const lock=context.frameAttributionRows({frame_attribution:{duration_us:500,totals_us:{lock:500},
  breakdown_us:{lock:{blocker_priority_inversion:500}}}})[0];
assert.equal(lock.root_cause,'同步等待·阻塞线程供给不足·优先级反转');
assert(lock.evidence.includes('锁阻塞'));
const lockA=['art_runtime_lock','InternTable lock'],lockB=['art_runtime_lock','ClassLinker lock'];
const lockFrame={analysis_results:[
  {thread_id:100,lock_group:lockB,root_cause:'ART ClassLinker锁竞争',evidence:'ClassLinker原证据',root_cause_id:'art_runtime_lock',rank:1},
  {thread_id:100,lock_group:lockA,root_cause:'ART InternTable锁竞争，Worker线程CPU调度延迟',evidence:'InternTable原证据',root_cause_id:'art_runtime_lock',rank:2}],
  frame_attribution:{duration_us:4000,totals_us:{lock:4000},breakdown_us:{lock:{blocker_priority_inversion:4000}},
    lock_groups:[lockA,lockB].map((lock_group,i)=>({thread_id:100,role:'main',lock_group,duration_us:i?1000:3000,
      parts_us:{priority_inversion:i?1000:3000},leader:{title:'Worker线程优先级反转',thread_id:200,thread_name:'Worker',
      mechanism:'priority_inversion',mechanism_us:1000,contribution_us:1000,priority_pairs:i?[]:[invPairs[0]]}}))}};
const split=context.frameAttributionRows(lockFrame);
assert(split[0].evidence.includes('主线程优先级 0')&&!split[1].evidence.includes('主线程优先级'));
assert.equal(split[0].root_cause,'同步等待·ART InternTable锁竞争，Worker线程优先级反转');
assert.equal(split[1].root_cause,'同步等待·ART ClassLinker锁竞争，Worker线程优先级反转');
assert.equal(split.map(r=>r.impact_us).join(','),'3000,1000');
assert(split[0].summary_evidence.includes('InternTable原证据')&&!split[0].summary_evidence.includes('ClassLinker'));
assert(split[1].summary_evidence.includes('ClassLinker原证据'));
const otherOwner=occupied('UnrelatedCPU',902)[0];
const leaderOwner={...occupied('LeaderCPU',903)[0],thread_id:200};
lockFrame.frame_attribution.lock_groups[0].occupant_groups=[otherOwner,leaderOwner];
lockFrame.frame_attribution.lock_groups[1].occupant_groups=[otherOwner];
const ownerEvidence=context.targetFrameAnalysis(lockFrame,'单帧分析',[]);
assert(ownerEvidence.includes('阻塞线程（TID 200）')&&ownerEvidence.includes('LeaderCPU'));
assert(!ownerEvidence.includes('UnrelatedCPU'));
assert.equal(ownerEvidence.split('LeaderCPU').length,2);
const swapped=context.frameAttributionRows({frame_attribution_difference:{status:'measured',duration_us:0,
  totals_us:{lock:0},breakdown_us:{lock:{}},lock_changes:[
    {lock_group:lockA,title:'ART InternTable锁竞争',role:'main',thread_id:100,target_us:3000,baseline_us:1000,delta_us:2000},
    {lock_group:lockB,title:'ART ClassLinker锁竞争',role:'main',thread_id:100,target_us:1000,baseline_us:3000,delta_us:-2000}]}},true);
assert.equal(swapped.map(r=>r.impact_us).join(','),'2000');
const cap=context.frameAttributionRows({frame_attribution_difference:{
  status:'measured',duration_us:-900,totals_us:{supply:-900},
  breakdown_us:{supply:{ipa_limit:-900,thermal_limit:200,priority_insufficient:-200}}
}},true);
assert.equal(cap.length,1);
// A net improvement can still contain a regression. Rank by signed delta.
assert.equal(cap[0].root_cause,'供给不足·限频·温控频率上限限制');
assert.equal(cap[0].amount,'+0.200 ms');
for(const row of cap)assert(row.evidence.startsWith('影响时长 '+row.amount));
const pendingFrame={revision:5,duration_us:10000,totals_us:{supply:6000,sleep:4000},
 breakdown_us:{supply:{frequency_unknown:3000,ready_unknown:2000,other_limit:1000},sleep:{unresolved:4000}}};
const pendingRows=context.frameAttributionRows({frame_attribution:pendingFrame});
assert.deepEqual(Array.from(pendingRows,r=>r.root_cause),['供给不足·限频·限频来源待确认']);
assert.equal(pendingRows[0].share,1000);
const withIO={...pendingFrame,totals_us:{...pendingFrame.totals_us,io:1000},
 duration_us:11000,breakdown_us:{...pendingFrame.breakdown_us,io:{long_io:1000}}};
for(const rows of [context.frameAttributionRows({frame_attribution:withIO}),
 context.frameAttributionRows({frame_attribution_difference:{...withIO,status:'measured'}},true)]){
 assert.deepEqual(Array.from(rows,r=>r.attribution_group),['supply','io']);
 for(const row of rows)assert(row.evidence.startsWith('影响时长 '+row.amount));
}
paired.baseline_match={matched:false,reference_only:true,reason:'兜底'};
assert.equal(context.frameDifferenceAnalysis(paired),compared);
paired.target.frame_attribution_difference.duration_us=-1200;
assert(context.frameDifferenceAnalysis(paired).includes('整帧耗时下降，以下为局部劣化'));
paired.baseline_match={matched:false};
assert.equal(context.framePairAttribution(paired),null);
assert.equal(context.frameDifferenceAnalysis(paired),'');
const added={baseline_match:{matched:false},target:{...graded,frame_attribution_difference:{status:'new_frame',duration_us:1200}}};
const original=context.frameAttributionRows(added.target);
const increased=context.displayedFrameRows(added);
assert(original.length>0);
assert(increased.every(r=>r.root_cause.includes('新增')));
assert.deepEqual(increased.map(r=>r.root_cause.replace('新增','')),original.map(r=>r.root_cause));
assert.deepEqual(increased.map(r=>r.amount),original.map(r=>'+'+r.amount));
assert(context.frameDifferenceAnalysis(added).includes('新增问题（未匹配基线帧）'));
added.baseline_match={not_applicable:true};
assert.equal(context.frameDifferenceAnalysis(added),'');
"""
    source = Path(__file__).resolve().parents[1] / "static/report.js"
    runner = tmp_path / "frame-attribution.cjs"
    runner.write_text(script, encoding="utf8")
    process = subprocess.run(["node", str(runner), str(source)], input=json.dumps(item),
                             encoding="utf8", capture_output=True)
    assert process.returncode == 0, process.stderr


@pytest.mark.parametrize("priority,reason", [(99, "cpu_competition"), (100, "priority_insufficient")])
def test_android_priority_cutoff(tmp_path, priority, reason):
    from test_native_frame_difference import pair
    _, frame = pair(tmp_path, dict(duration=.08, work=[], switches=[
        (1.002, 100, 200, "R+", priority), (1.006, 200, 100, "S", priority)]),
        dict(duration=.04, work=[]), threshold_ms=50)
    assert frame["frame_attribution"]["breakdown_us"]["supply"][reason] == 4000
    episode, = frame["frame_attribution"]["ready_threads"][reason]
    assert episode["priority"] == priority
    assert episode["direct"]["thread_id"] == 200
    assert episode["direct"]["end_us"] - episode["direct"]["start_us"] == 4000


@pytest.mark.parametrize("state", ["R+", "R"])
def test_ready_evidence_keeps_all_following_runs_separate_from_preemption(tmp_path, state):
    from test_native_frame_difference import pair
    switches = [(1.002, 100, 200, state, 120)]
    switches += [(1.003 + i * .001, 200+i, 201+i if i < 4 else 100, "S", 90) for i in range(5)]
    _, frame = pair(tmp_path, dict(duration=.08, switches=switches), dict(duration=.04))
    ledger = frame["frame_attribution"]
    episode, = ledger["ready_threads"]["priority_insufficient"]
    assert ledger["breakdown_us"]["supply"]["priority_insufficient"] == 5000
    assert episode["scope"] == "last_cpu"
    if state == "R+":
        assert episode["direct"]["thread_id"] == 200
        assert episode["direct"]["source_line"] == episode["source_line"]
    else:
        assert "direct" not in episode
    assert [p["thread_id"] for p in episode["competitors"]] == list(range(201 if state == "R+" else 200, 205))
    assert all(p["end_us"] - p["start_us"] == 1000 for p in episode["competitors"])


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
@pytest.mark.parametrize("duration", [.08, .046])
def test_comparable_function_load_and_direction(tmp_path, platform, duration):
    from test_native_frame_difference import trace, _native
    common = dict(platform=platform, frequency=[(.9, 2000), (1.12, 2000)])
    t, b = tmp_path / "target.ftrace", tmp_path / "baseline.ftrace"
    trace(t, **common, duration=duration, work=[(1.005, 1.015, "layout"), (1.020, 1.030, "layout")])
    trace(b, **common, duration=.032, work=[(1.005, 1.017, "layout")])
    result = _native(tmp_path, t, b, config_overrides={"frame_platform": platform})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    info = frame_information({}, finding=frame)
    ledger = info["frame_attribution"]
    assert sum(ledger["stages_us"].values()) == ledger["totals_us"]["load"]
    assert sum(ledger["cluster_us"].values()) == ledger["breakdown_us"]["supply"].get("cluster", 0)
    delta = info["frame_attribution_difference"]
    assert delta["increase_us"] - delta["decrease_us"] == delta["duration_us"]
    assert sum(row["delta_us"] for row in delta["ranking"]) == delta["duration_us"]
    change, = [r for r in delta["function_changes"] if r["name"] == "layout"]
    leader = delta["function_changes"][0]
    if duration == .046:
        assert leader == change and leader["display_title"] == "布局高负载"
    else:
        assert leader["delta_us"] == 40000
        assert leader["frame_entry"] and "display_title" not in leader
        assert change["display_title"] == frame["frame_attribution"]["display_titles"]["load"]
    assert change["count_delta_us"] == 11000
    assert change["mean_delta_us"] == -3000
    assert change["delta_us"] == 8000


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
def test_frame_pair_preserves_one_sided_work_and_compares_beyond_top_five(tmp_path, platform):
    from test_native_frame_difference import trace, _native
    common = [(1.001 + i * .004, 1.005 + i * .004, "Fixed" + c) for i, c in enumerate("ABCDE")]
    t, b = tmp_path / "target.ftrace", tmp_path / "baseline.ftrace"
    for path, duration, length, name in [(t, .08, .003, "Added"), (b, .032, .001, "Removed")]:
        trace(path, duration=duration, platform=platform, frequency=[(.9, 2000), (1.12, 2000)],
              work=common + [(1.022, 1.022 + length, "Tail"), (1.026, 1.026 + length, name)])
    result = _native(tmp_path, t, b, config_overrides={"frame_platform": platform})
    target = next(f for f in result["findings"] if f.get("side") == "target" and f.get("metric_kind") == "jank")
    assert all("_frame_measurements" not in f for f in result["findings"])
    delta = target["frame_attribution_difference"]
    assert "frame_attribution_difference" not in target["comparison"]["investigation"]
    changes = {r["name"]: r for r in delta["function_changes"]}
    assert changes["Tail"]["delta_us"] == 2000
    assert changes["Added"]["delta_us"] == 3000
    assert changes["Removed"]["delta_us"] == -1000
    assert changes["Removed"]["observed_side"] == "baseline"
    assert sum(r["delta_us"] for r in changes.values()) == delta["totals_us"]["load"]


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
def test_nested_specialties_own_only_exclusive_running(tmp_path, platform):
    from test_native_frame_difference import trace, _native
    common = dict(platform=platform, frequency=[(.9, 2000), (1.12, 2000)])
    t, b = tmp_path / "target.ftrace", tmp_path / "baseline.ftrace"
    trace(t, **common, duration=.08, work=[(1.002, 1.032, "decodeImage"),
                                         (1.003, 1.031, "memcpy"),
                                         (1.007, 1.017, "JSON.parse")])
    trace(b, **common, duration=.032, work=[(1.002, 1.010, "decodeImage")])
    result = _native(tmp_path, t, b, config_overrides={"frame_platform": platform})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    info = frame_information({}, finding=frame)
    ledger = info["frame_attribution"]
    special = {r["specialty"]: r for r in ledger["functions"] if "specialty" in r}
    assert special["image_decode"]["load_us"] == 2000
    assert special["image_decode"]["exclusive_leaves_us"] == {"decodeImage": 2000}
    assert special["json_parse"]["load_us"] == 10000
    copy, = [r for r in ledger["functions"] if r["name"] == "memcpy"]
    assert copy["running_us"] == copy["load_us"] == 18000
    assert copy["calls"] == 1 and copy["execution_windows_us"] == [[1003000, 1007000], [1017000, 1031000]]
    changes = info["frame_attribution_difference"]["function_changes"]
    assert next(r for r in changes if r.get("specialty") == "image_decode")["delta_us"] == -6000
    assert next(r for r in changes if r["name"] == "memcpy")["delta_us"] == 18000


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
@pytest.mark.parametrize("with_child", [False, True])
def test_linked_markers_charge_only_owned_work(tmp_path, platform, with_child):
    from test_native_frame_difference import trace, _native
    common = dict(platform=platform, frequency=[(.9, 2000), (1.12, 2000)])
    t, b = tmp_path / "target.ftrace", tmp_path / "baseline.ftrace"
    if platform == "harmony":
        markers = [(1.001, 1.0015, "FlushDirtyNodeUpdate"), (1.002, 1.003, "AddDirtyLayoutNode name:List id:7")]
        root, point, jit = "harmony_dirty_layout", "FlushLayoutTask", "JIT::Compiler frontend"
        markers += [(1.041, 1.042, "RunningCustomAnimation num:[2]"), (1.043, 1.048, "Animate")]
    else:
        markers = [(1.001, 1.002, "requestLayout"), (1.041, 1.045, "AppImage:Updating")]
        root, point, jit = "android_repeated_traversal", "performTraversals", "JIT compiling f (kind=osr) from dex"
    if with_child:
        markers.append((1.021, 1.024, "ChildTask"))
    trace(t, **common, duration=.08, work=markers+[(1.005, 1.035, point),
          (1.010, 1.020, "JSON.parse"), (1.050, 1.060, jit)])
    trace(b, **common, duration=.032, work=[(1.005, 1.025, point)])
    result = _native(tmp_path, t, b, config_overrides={"frame_platform": platform})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    ledger = frame["frame_attribution"]
    groups = {r.get("specialty"): r for r in ledger["functions"]}
    expected = 17000 if with_child else 20000
    assert groups[root]["condition_evidence"] and groups[root]["load_us"] == expected
    if with_child:
        assert next(r for r in ledger["functions"] if r["name"] == "ChildTask")["load_us"] == 3000
    assert groups["json_parse"]["load_us"] == groups["jit_compile"]["load_us"] == 10000
    if platform == "harmony":
        assert "harmony_animation" in groups
    else:
        assert groups["art_app_image"]["load_us"] == 4000
        assert groups["art_app_image"]["trace_points_us"] == {"AppImage:Updating": 4000}
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]
    change = next(r for r in frame["frame_attribution_difference"]["function_changes"] if r.get("specialty") == root)
    assert change["target_condition_evidence"] == groups[root]["condition_evidence"]
    if platform == "harmony":
        # The dirty-node sequence supplies evidence only. Only child execution changes self time.
        assert change["target_us"] == expected and change["baseline_us"] == 20000
        assert change["delta_us"] == expected - 20000 and "load_parts" not in change
        assert "baseline_condition_evidence" not in change
    else:
        assert change["delta_us"] == expected


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
def test_frame_specialty_files_and_wait_union(tmp_path, platform):
    from test_native_frame_difference import trace, _native
    common = dict(platform=platform, frequency=[(.9, 2000), (1.12, 2000)])
    t, b = tmp_path / "target.ftrace", tmp_path / "baseline.ftrace"
    point = "ffrt::wait" if platform == "harmony" else "RenderProxy#copyLayerInto readback"
    ident = "harmony_ffrt_wait" if platform == "harmony" else "graphics_readback_wait"
    trace(t, **common, duration=.08, work=[(1.002, 1.021, "decodeImage"), (1.003, 1.016, "/images/banner.png"),
          (1.024, 1.069, point), (1.026, 1.065, point)], switches=[
          (1.03, 100, 200, "S", 120), (1.06, 200, 100, "R", 120)])
    trace(b, **common, duration=.032, work=[(1.005, 1.025, "decodeImage")])
    result = _native(tmp_path, t, b, config_overrides={"frame_platform": platform})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    ledger = frame["frame_attribution"]
    image = next(r for r in ledger["functions"] if r.get("specialty") == "image_decode")
    assert "banner.png" in image["condition_evidence"] and "/images/" not in image["condition_evidence"]
    assert ledger["wait_context_us"]["sleep"][ident] == 30000
    assert sum(ledger["breakdown_us"]["sleep"].values()) == 30000
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]


@pytest.mark.parametrize("platform", ["harmony", "guest", "aosp"])
def test_numbered_blocker_preserves_trace_identity(tmp_path, platform):
    from test_native_frame_difference import trace, _native
    target, baseline = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    frequency = [(.9, 2000), (1.12, 2000)]
    trace(target, platform=platform, duration=.08, frequency=frequency, switches=[
        (1.005, 100, 200, "S", 120), (1.035, 200, 100, "S", 120)])
    target.write_text(target.read_text(encoding="utf8").replace("Worker", "Worker123"), encoding="utf8")
    trace(baseline, platform=platform, duration=.02, frequency=frequency)
    result = _native(tmp_path, target, baseline, config_overrides={"frame_platform": platform})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    ledger = frame["frame_attribution"]
    for rows in (ledger["entry_blockers"]["sleep"], ledger["wait_rows"]["sleep"],
                 frame["frame_attribution_difference"]["wait_rows"]["sleep"]):
        worker = next(row for row in rows if row["thread_id"] == 200)
        assert worker["thread_name"] == "Worker123"
        assert worker["display_thread_name"] == "Worker"


@pytest.mark.parametrize("platform", ["harmony", "guest", "aosp"])
@pytest.mark.parametrize("pool", ["binder", "different_pid", "ipc"])
def test_pool_blockers(tmp_path, platform, pool):
    from test_native_frame_difference import trace, _native
    target, baseline = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    frequency = [(.9, 2000), (1.12, 2000)]
    trace(target, platform=platform, duration=.08, frequency=frequency, switches=[
        (1.005, 100, 200, "S", 120), (1.015, 200, 100, "S", 120),
        (1.020, 100, 201, "S", 120), (1.035, 201, 100, "S", 120),
        (1.040, 100, 200, "S", 120), (1.045, 200, 100, "S", 120)])
    data = target.read_text(encoding="utf8")
    for tid in (200, 201):
        pid = 101 if pool == "different_pid" and tid == 201 else 100
        name = f"OS_IPC_1_{tid}" if pool == "ipc" else f"binder:{pid}_{tid-199}"
        data = data.replace(f"Worker-{tid} (100)", f"{name}-{tid} ({pid})")
        for side in ("prev", "next"):
            data = data.replace(f"Worker {side}_pid={tid}", f"{name} {side}_pid={tid}")
    target.write_text(data, encoding="utf8")
    trace(baseline, platform=platform, duration=.02, frequency=frequency)
    result = _native(tmp_path, target, baseline, config_overrides={"frame_platform": platform})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    ledger = frame["frame_attribution"]
    rows = ledger["wait_rows"]["sleep"]
    assert len(ledger["entry_blockers"]["sleep"]) == 2
    assert sum(r["impact_us"] for r in rows) == 30000
    if pool == "binder":
        row, = rows
        assert row["worker_key"] == "Binder PID100"
        assert {m["thread_id"] for m in row["members"]} == {200, 201}
        assert row["episodes"] == 3
    elif pool == "different_pid":
        assert {r["worker_key"]: r["impact_us"] for r in rows} == {"Binder PID100": 15000, "Binder PID101": 15000}
    else:
        assert {r["worker_key"]: r["impact_us"] for r in rows} == {"OS_IPC TID200": 15000, "OS_IPC TID201": 15000}


def test_frame_evidence_is_not_capped_before_ledger_projection():
    from perfsage.vnext.report_conclusions import finalize_conclusions
    rows = [dict(root_cause=f"work{i}", rank=i, impact_duration_ns=i * 1000) for i in range(1, 8)]
    kept, primary, omitted = finalize_conclusions(rows, impact_order=True, evidence_only=True)
    assert [row["root_cause"] for row in kept] == [row["root_cause"] for row in rows]
    assert (primary, omitted) == (1, 0)
    assert len(finalize_conclusions(rows)[0]) == 5


def test_selected_jank_pair_uses_exact_baseline_ledger_even_with_duplicate_window(tmp_path):
    from test_native_frame_difference import pair
    result, frame = pair(tmp_path, dict(duration=.08), dict(duration=.04), threshold_ms=33.3)
    match = frame["comparison"]["frame_match"]
    assert match["status"] == "baseline_jank"
    assert match.get("correspondence_use") == "matched"
    assert len([f for f in result["findings"] if f["side"] == "baseline" and f["thread_id"] == 100]) == 2
    assert frame["frame_attribution_difference"]["duration_us"] == 40000
    assert frame["frame_attribution_difference"]["status"] == "measured"


def test_lock_objects_keep_separate_worker_contributions_and_deltas(tmp_path):
    from test_native_frame_difference import pair
    outer = "Lock contention on InternTable lock (owner tid: 200)"
    inner = "Lock contention on ClassLinker lock (owner tid: 200)"
    monitor = "monitor contention with owner Worker (200) at void App.work()(App.java:4) waiters=0 blocking from App.read()"
    _, frame = pair(tmp_path, dict(duration=.08,
        work=[(1.004, 1.036, outer), (1.010, 1.020, inner), (1.039, 1.051, monitor)],
        switches=[(1.005, 100, 200, "S", 120), (1.035, 200, 100, "S", 120),
                  (1.040, 100, 200, "S", 120), (1.050, 200, 100, "S", 120)]),
        dict(duration=.04, work=[(1.004, 1.016, outer.replace("200", "300"))],
             switches=[(1.005, 100, 200, "S", 120), (1.015, 200, 100, "S", 120)]))
    ledger = frame["frame_attribution"]
    groups = {row["lock_group"][1]: row for row in ledger["lock_groups"]}
    assert len(groups) == 3
    assert sum(r["duration_us"] for r in groups.values()) == ledger["totals_us"]["lock"] == 40000
    assert groups["InternTable lock"]["duration_us"] == 20000
    assert groups["ClassLinker lock"]["duration_us"] == 10000
    assert groups["void App.work()(App.java:4)"]["title"] == "App锁竞争"
    for row in groups.values():
        assert sum(row["parts_us"].values()) == row["duration_us"]
    delta = frame_information({}, finding=frame)["frame_attribution_difference"]
    assert sum(row["delta_us"] for row in delta["lock_changes"]) == delta["totals_us"]["lock"] == 30000
    assert {row["delta_us"] for row in delta["lock_changes"]} == {10000}


def test_guest_lock_group_excludes_render_handoff(tmp_path):
    path = joint_supply_trace(tmp_path / "guest-lock.ftrace")
    rows = path.read_text(encoding="utf8").splitlines(keepends=True)
    for start in (1.0, 1.6):
        rows.extend([
            f"com.example.app-100 (100) [000] .... {start+.0105:.9f}: print: B|100|Lock contention on View lock (owner tid: 101)\n",
            f"com.example.app-100 (100) [000] .... {start+.014:.9f}: print: E\n",
        ])
    rows.sort(key=lambda line: float(line.split(".... ")[1].split(":")[0]))
    path.write_text("".join(rows), encoding="utf8")
    ledger = selected(execute(tmp_path, path)[0])["frame_attribution"]
    group, = ledger["lock_groups"]
    assert group["thread_id"] == 100 and group["title"] == "ART View锁竞争"
    assert group["duration_us"] == ledger["totals_us"]["lock"] == 1000
    assert sum(ledger["totals_us"].values()) == ledger["duration_us"]


def test_harmony_lock_group_uses_rs_waiter(tmp_path):
    from test_native_harmony_animation_radar import capture
    (frame,) = capture(tmp_path, ui_ms=33, render_id=72,
                       rs_wait="Lock contention on Display lock (owner tid: 201)")["findings"]
    ledger = frame["frame_attribution"]
    group, = ledger["lock_groups"]
    assert group["thread_id"] == 200 and group["lock_group"] == ["art_runtime_lock", "Display lock"]
    assert group["duration_us"] == ledger["totals_us"]["lock"] > 0


def test_blocker_responsibility_and_transfer(tmp_path):
    from test_native_frame_difference import pair
    _, frame = pair(tmp_path, dict(duration=.08, switches=[
        (1.005, 100, 200, "S", 120), (1.010, 200, 300, "S", 120),
        (1.022, 300, 200, "S", 120), (1.035, 200, 100, "S", 120),
        (1.04, 100, 200, "S", 120), (1.045, 200, 100, "S", 120)],
        points=[(.91, "print: B|100|Task", 200), (.92, "print: B|100|Nested", 300),
                (1.02199, "sched_wakeup: comm=Worker pid=200 prio=120 success=1 target_cpu=0", 300)]),
        dict(duration=.04))
    ledger = frame["frame_attribution"]
    workers = {w["thread_id"]: w for w in ledger["entry_blockers"]["sleep"]}
    parent, child = workers[200], workers[300]
    assert "被" + parent["thread_name"] + "阻塞" in ledger["display_titles"]["sleep"]
    assert parent["episodes"] == 2
    assert parent["responsibility_us"] == 35000
    assert parent["delegated_us"] == child["exclusive_us"] == 11990
    assert parent["exclusive_us"] == 23010
    assert ledger["blockers"][0]["thread_id"] == 200
    for w in workers.values():
        assert w["responsibility_us"] == w["delegated_us"] + w["exclusive_us"]
        assert w["exclusive_us"] == sum(b-a for a, b in w["intervals_us"])


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
@pytest.mark.parametrize("target_hz,baseline_hz,expected", [
    (2000, 3000, (68000, 51000)),
    (1500, 1000, (51000, 17000)),
])
def test_different_reference_frequencies_compare_equivalent_load(tmp_path, platform, target_hz, baseline_hz, expected):
    from test_native_frame_difference import pair

    def side(duration, end, wait, hz, reference):
        return dict(platform=platform, duration=duration, frequency=[(.9, hz), (1.12, reference)],
                    work=[(1.001, end, "measure")],
                    switches=[(1.070, 100, 200, "D", 120), (1.070 + wait, 200, 100, "S", 120)],
                    points=[(1.0701, "sched_blocked_reason: pid=100 io_wait=1 caller=io_schedule")])

    result, frame = pair(tmp_path, side(.100, 1.069, .004, target_hz, 2000),
                         side(.080, 1.052, .001, baseline_hz, 3000))
    baseline = next(f for f in result["findings"] if f["side"] == "baseline")
    assert [f["frame_attribution"]["compute_reference"][0]["frequency"] for f in (frame, baseline)] == [2000, 3000]
    delta = frame_information({}, finding=frame)["frame_attribution_difference"]
    assert delta["comparable_compute"] and "running" not in delta["totals_us"]
    measure, = [row for row in delta["function_changes"] if row["name"] == "measure"]
    assert (measure["target_us"], measure["baseline_us"]) == expected
    assert measure["delta_us"] == expected[0] - expected[1]
    assert delta["totals_us"]["io"] == 3000
    assert sum(delta["totals_us"].values()) == delta["duration_us"] == 20000


@pytest.mark.parametrize("platform", ["aosp", "guest", "harmony"])
def test_different_cluster_scales_still_roll_up(tmp_path, platform):
    from test_native_frame_difference import pair
    common = dict(platform=platform, frequency=[(.9, 2000)], work=[(1.001, 1.020, "measure")])
    _, frame = pair(tmp_path, dict(common, duration=.08, points=[
        (.91, "cpu_frequency: state=1000 cpu_id=1")]), dict(common, duration=.04))
    delta = frame["frame_attribution_difference"]
    assert len({row["scale"] for row in frame["frame_attribution"]["compute_reference"]}) == 2
    assert not delta["comparable_compute"]
    assert delta["totals_us"]["running"] == 40000
    assert not delta["function_changes"]


@pytest.mark.parametrize("duration,shorts,expected", [
    (.024, [400, 400, 400], "frequent_small_io"),
    (.024, [400, 400, 399], "other_short_io"),
    (.024, [999, 201], "other_short_io"),
    (.080, [400, 400, 400], "other_short_io"),
])
def test_io_classification_uses_complete_waits(tmp_path, duration, shorts, expected):
    from test_native_frame_difference import pair
    waits = [(1.002, 1.003)]
    for index, length in enumerate(shorts):
        start = 1.004 + index * .001
        waits.append((start, start + length / 1_000_000))
    switches = [event for a, b in waits for event in ((a, 100, 200, "D", 120), (b, 200, 100, "S", 120))]
    points = [(a+.0001, "sched_blocked_reason: pid=100 io_wait=1 caller=io_schedule") for a, _ in waits]
    _, frame = pair(tmp_path, dict(duration=duration, switches=switches, points=points),
                    dict(duration=.012, switches=switches, points=points), threshold_ms=18)
    ledger = frame["frame_attribution"]
    assert ledger["breakdown_us"]["io"] == {"long_io": 1000, expected: sum(shorts)}
    assert ledger["io_details"][0]["longest_complete_us"] == 1000
    assert ledger["display_titles"]["io"].endswith("线程IO阻塞")
    difference = frame_information({}, finding=frame)["frame_attribution_difference"]
    change, = difference["io_changes"]
    assert change["small_delta_us"] == 0
    assert change["reclassified"] == (len(shorts) == 3 and expected == "other_short_io")


def test_preemptor_comparison_uses_roles_and_only_first_overlap(tmp_path):
    from test_native_frame_difference import pair

    def preempted(duration, worker, end):
        return dict(duration=duration, switches=[
            (1.002, 100, worker, "R+", 99), (end, worker, 400, "S", 99),
            (1.009, 400, 100, "S", 99)])

    _, frame = pair(tmp_path, preempted(.08, 200, 1.006), preempted(.04, 300, 1.004),
                    threshold_ms=50)
    delta = frame_information({}, finding=frame)["frame_attribution_difference"]
    change, = delta["preemptor_changes"]
    assert change["target"]["thread_id"] == 200 and change["baseline"]["thread_id"] == 300
    assert change["target_ready_us"] == change["baseline_ready_us"] == 7000
    assert change["target_us"] == 4000 and change["baseline_us"] == 2000
    assert change["delta_us"] == 2000
    assert sum(row["delta_us"] for row in delta["ranking"]) == 40000


@pytest.mark.parametrize("platform", ["harmony", "guest", "aosp"])
def test_cpu_mask_restricts_wait_only_when_verified(tmp_path, platform):
    from test_native_frame_difference import trace, _native
    target, baseline = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    trace(target, platform=platform, duration=.08, switches=[
        (1.002, 100, 200, "R+", 90), (1.006, 200, 100, "S", 90)])
    trace(baseline, platform=platform, duration=.032)
    lines = [line + (" next_info=1,166,1,0,0,0,3" if "next_pid=100 " in line else "")
             for line in target.read_text(encoding="utf8").splitlines()]
    for t, prev, nxt in [(.99, 0, 30), (1.003, 30, 0), (1.005, 0, 30)]:
        lines.append(f"thread-{prev} ({prev}) [001] .... {t:.9f}: sched_switch: "
                     f"prev_pid={prev} prev_prio=120 prev_state=R ==> next_pid={nxt} next_prio=120")
    lines.sort(key=lambda line: float(line.split(".... ")[1].split(":")[0]))
    target.write_text("\n".join(lines)+"\n", encoding="utf8")
    # The marker-only fixture has no guest container identity. Pin both
    # scheduler domains so automatic detection cannot turn it into AOSP.
    result = _native(tmp_path, target, baseline, config_overrides={"frame_platform": platform,
        "frame_platform_by_side": {"target": platform, "baseline": platform}})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    ledger = frame["frame_attribution"]
    assert ledger["platform"] == platform
    supply = ledger["breakdown_us"]["supply"]
    expected = 0 if platform == "aosp" else 2000
    episodes = ledger["ready_threads"]["cpu_competition"]
    assert sum(e["direct"]["end_us"] - e["direct"]["start_us"] for e in episodes) == 4000 - expected
    assert len({e["source_line"] for e in episodes}) == 1
    assert supply.get("affinity_wait", 0) == expected
    assert supply["cpu_competition"] == 4000 - expected
    assert sum(ledger["totals_us"].values()) == 80000


@pytest.mark.parametrize("platform", ["harmony", "guest", "aosp"])
def test_running_affinity_requires_mask_and_higher_tier(tmp_path, platform):
    from test_native_frame_difference import trace, _native
    target, baseline = tmp_path / "target.ftrace", tmp_path / "base.ftrace"
    trace(target, platform=platform, duration=.08)
    trace(baseline, platform=platform, duration=.032)
    lines = [line + (" next_info=1,166,1,0,0,0,3" if "next_pid=100 " in line else "")
             for line in target.read_text(encoding="utf8").splitlines()]
    for step, pair in enumerate(((400000, 800000), (600000, 1200000))):
        for cpu, freq in enumerate(pair):
            lines.append(f"idle-0 (0) [{cpu:03}] .... 0.95{step}000000: cpu_frequency: state={freq} cpu_id={cpu}")
    lines.sort(key=lambda line: float(line.split(".... ")[1].split(":")[0]))
    target.write_text("# /sys/devices/system/cpu/cpu0/cpu_capacity: 384\n"
                      "# /sys/devices/system/cpu/cpu1/cpu_capacity: 1024\n" +
                      "\n".join(lines)+"\n", encoding="utf8")
    result = _native(tmp_path, target, baseline, config_overrides={"frame_platform": platform,
        "frame_platform_by_side": {"target": platform, "baseline": platform}})
    frame = next(r for r in result["findings"] if r["side"] == "target" and r["metric_kind"] == "jank")
    a = frame["frame_attribution"]
    assert a["platform"] == platform
    loss = a["breakdown_us"]["supply"]["cluster"]
    assert loss > 0
    assert a["cluster_us"].get("affinity_capacity", 0) == (0 if platform == "aosp" else loss)
    assert sum(a["cluster_us"].values()) == loss
    assert "affinity_wait" not in a["breakdown_us"]["supply"]


def test_frequency_ceiling_and_ramp_are_disjoint(tmp_path):
    from test_native_frame_difference import pair
    freq = [(.9, 3000), (.99, 1500), (1.1, 3000)]
    _, frame = pair(tmp_path, dict(duration=.08, frequency=freq, points=[
        (.995, "cpu_frequency_limits: min=300 max=2000 cpu_id=0")]),
        dict(duration=.04, frequency=freq), threshold_ms=50)
    ledger = frame["frame_attribution"]
    parts = ledger["breakdown_us"]["supply"]
    assert parts["other_limit"] == 26667
    assert parts["frequency_ramp"] == 13333
    assert ledger["totals_us"]["load"] == 40000
    assert sum(ledger["totals_us"].values()) == 80000


@pytest.mark.parametrize("lock", [False, True])
def test_inversion_priority_pair_uses_main_and_blocker_at_wait_time(tmp_path, lock):
    from test_native_frame_difference import pair
    marker = "Lock contention on InternTable lock (owner tid: 200)"
    _, frame = pair(tmp_path, dict(duration=.08, work=[(1.004, 1.036, marker)] if lock else [],
        switches=[(1.005, 100, 200, "S", 80), (1.006, 200, 300, "R+", 120),
                  (1.034, 300, 200, "S", 90), (1.035, 200, 100, "S", 85)],
        points=[(1.016, "sched_pi_setprio: comm=com.example.app pid=100 oldprio=80 newprio=75")]),
        dict(duration=.04), threshold_ms=50)
    ledger = frame["frame_attribution"]
    row = ledger["lock_groups"][0]["leader"] if lock else next(
        r for r in ledger["wait_rows"]["sleep"] if r["part"] == "blocker_priority_inversion")
    assert row["thread_id"] == 200
    first, second = row["ready_threads"]
    assert first["source_line"] == second["source_line"]
    assert [e["direct"]["thread_id"] for e in (first, second)] == [300, 300]
    assert sum(e["direct"]["end_us"] - e["direct"]["start_us"] for e in (first, second)) == 28000
    assert all(not e.get("competitors") for e in (first, second))
    assert row["priority_pairs"] == [
        {"main_tid": 100, "main_priority": priority, "blocker_tid": 200, "blocker_priority": 120,
         "duration_us": us} for priority, us in [(75, 18000), (80, 10000)]]


def test_equal_worker_contribution_counts_on_both_sides_but_is_not_an_increase(tmp_path):
    from test_native_frame_difference import pair
    from perfsage.vnext.blocking_evidence import wait_increases
    switches = [(1.005, 100, 200, "S", 80), (1.006, 200, 300, "R+", 120),
                (1.034, 300, 200, "S", 90), (1.035, 200, 100, "S", 85)]
    common = dict(switches=switches, frequency=[(.9, 2000), (1.12, 2000)])
    _, frame = pair(tmp_path, dict(duration=.08, **common), dict(duration=.04, **common))
    delta = frame["frame_attribution_difference"]
    row, = [r for r in delta["wait_rows"]["sleep"] if r["part"] == "blocker_priority_inversion"]
    assert row["target_us"] == row["baseline_us"] == 28000
    assert row["target_ready_threads"][0]["direct"]["thread_id"] == 300
    assert row["baseline_ready_threads"][0]["direct"]["thread_id"] == 300
    assert row["impact_us"] == 0
    assert not wait_increases(delta)


def test_mid_wait_priority_change_does_not_duplicate_time(tmp_path):
    from test_native_frame_difference import pair
    _, frame = pair(tmp_path, dict(duration=.08, switches=[
        (1.002, 100, 200, "R+", 100), (1.006, 200, 100, "S", 99)],
        points=[(1.003, "sched_pi_setprio: comm=com.example.app pid=100 oldprio=100 newprio=99")]),
        dict(duration=.04), threshold_ms=50)
    ledger = frame["frame_attribution"]
    supply = ledger["breakdown_us"]["supply"]
    assert supply["priority_insufficient"] == 1000
    assert supply["cpu_competition"] == 3000
    assert ledger["preemptors"][0]["direct_overlap_us"] == 3000
    for part, expected in (("priority_insufficient", 1000), ("cpu_competition", 3000)):
        episode, = ledger["ready_threads"][part]
        direct = episode["direct"]
        assert direct["thread_id"] == 200
        assert direct["end_us"] - direct["start_us"] == expected
        assert not episode.get("competitors")


def test_duration_rs_renderer_is_measurement_only(tmp_path):
    import hashlib
    from perfsage import native_unit
    from test_native_oh_rs_frames import request

    frames = []
    for render in (99, 101):
        root = tmp_path / str(render)
        data = request(root, main_duration=.10, render_cycle=render)
        path = root / "target.ftrace"
        path.write_bytes(path.read_bytes().replace(b"UniRender", b"RSUniRenderThre"))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        data["manifest"]["sources"][0]["sha256"] = data["input_assets"][0]["sha256"] = digest
        rows = native_unit.execute(data)["analysis"]["findings"]
        frame = next(f for f in rows if f["thread_id"] == 300)
        assert frame["frame_attribution"]["joint"] == (render == 99)
        assert frame["frame_attribution"]["duration_us"] == 102000
        preview = frame["frame_trace_window"]
        assert (301 in preview["preview_selection"]["fixed_thread_ids"]) == (render == 99)
        assert any(t["thread_id"] == 301 and t["thread_role"] == "rs_render"
                   for t in preview["tracks"]) == (render == 99)
        frames.append(frame)
    for key in ("mechanism", "function", "impact_duration_ns"):
        assert frames[0]["primary_conclusion"].get(key) == frames[1]["primary_conclusion"].get(key)


@pytest.mark.parametrize("baseline_vsync", [101, 102])
def test_rs_normal_reference_uses_only_its_own_render_cycle(tmp_path, baseline_vsync):
    from test_native_frame_matching_parity import _native
    from test_native_oh_rs_frames import trace
    from test_native_parallel_1_sources_scopes import _config

    target, baseline = tmp_path / "target.ftrace", tmp_path / "baseline.ftrace"
    trace(target, main_duration=.10)
    trace(baseline, main_duration=.08, render_cycle=baseline_vsync)
    for path in (target, baseline):
        path.write_bytes(path.read_bytes().replace(b"UniRender", b"RSUniRenderThre"))
    baseline.write_bytes(baseline.read_bytes().replace(b"vsyncId:99", b"vsyncId:101"))
    detection = _config()["jank_detection"]
    detection["frame_duration_ms"] = 90
    result = _native(tmp_path, target, baseline, config_overrides={
        "frame_platform": "harmony", "jank_detection": detection})
    ref = next(f for f in result["findings"] if f["analysis_purpose"] == "baseline_frame_reference")
    cycle = ref["frame_attribution"].get("observed_renderer")
    assert (cycle or {}).get("frame_identity") == (101 if baseline_vsync == 101 else None)
    assert (301 in ref["frame_trace_window"]["preview_selection"]["fixed_thread_ids"]) == (baseline_vsync == 101)
