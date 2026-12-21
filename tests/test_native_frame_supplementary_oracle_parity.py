"""Actual native frame additions checked against the retained rule oracle."""
import hashlib
from copy import deepcopy
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def _execute(tmp_path, marker, *, waiting=False, extra=(), wakeup=True):
    events=[]
    def event(t, body):
        events.append((t, "com.example.app-100 (100) [000] .... %.9f: %s\n" % (t, body)))
    event(.9, "sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120")
    event(.999, "print: B|100|Choreographer#doFrame 0")
    event(1., "print: E")
    event(1., "print: B|100|Choreographer#doFrame 1")
    event(1.01, "print: B|100|"+marker)
    if waiting:
        event(1.011, "sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120")
        if wakeup:
            event(1.044, "sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0")
        event(1.045, "sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120")
    event(1.05, "print: E")
    for time, body in extra:event(time, body)
    event(1.1, "print: E")
    event(1.11, "sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120")
    path=tmp_path/"frame.ftrace"
    path.write_text("".join(line for _,line in sorted(events, key=lambda row: row[0])),encoding="utf-8")
    source=dict(_source("target",path),sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config("frame_duration");config["frame_platform"]="aosp"
    manifest=dict(run_id="frame-supplementary",config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,"frame-supplementary","frame-supplementary",native_unit.implementation_identity())
    request["input_assets"]=[dict(source,cache_directory=str(tmp_path/"facts"))]
    result=native_unit.execute(request)["analysis"]
    finding=next(row for row in result["findings"] if row.get("metric_kind")=="jank" and row.get("side")=="target")
    return finding, config.get("analysis_policy",{})


def test_generic_render_marker_is_not_platform_causal_proof(tmp_path):
    finding,_=_execute(tmp_path,"DrawFrame")
    assert not any(row["root_cause_id"] in {"shader_compile","harmony_dirty_layout","texture_upload"}
                   for row in finding["native_frame_explanations"])


def test_async_and_counter_shader_labels_are_not_cpu_work(tmp_path):
    finding,_=_execute(tmp_path,"BusinessWork",extra=[
        (1.01,"print: S|100|glCompileShader|7"),
        (1.02,"print: C|100|glCompileShader|100"),
        (1.08,"print: F|100|glCompileShader|7"),
    ])
    assert not any(row['root_cause_id']=='shader_compile' for row in finding['native_frame_explanations'])


def test_missing_wait_endpoint_remains_unknown_not_completed_mechanism_check(tmp_path):
    finding,_=_execute(tmp_path,"dequeueBuffer",waiting=True,wakeup=False)
    assert finding["native_frame_work_facts"]["unknown_ns"] > 0
    assert not any(row["root_cause_id"] == "bufferqueue_wait"
                   for row in finding["native_frame_explanations"])
