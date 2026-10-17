from copy import deepcopy



def _frame(side, index, *, cost, trial="trial-1", runnable=1.0):
    return {
        "test_version": "target" if side == "target" else "baseline",
        "test_date": "2026-09-01", "app_name": "DemoApp",
        "test_scene_name": "打开详情", "test_scene_trial_id": trial,
        "operation_ordinal": 1, "atom_scene_operation": "点击详情",
        "atom_scene_operate_id": "%s-op" % side,
        "trace_path_id": "%s-trace" % side, "function_name": "frame_%d" % index,
        "thread_id": 100, "kernel_time": index * 16667, "function_cost": cost,
        "is_display": True, "running_time": 3.0, "runnable_time": runnable,
        "sleep_time": 1.0, "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 2.0, "rt_runnable_time": 0.5, "rt_sleep_time": 0.0,
        "rt_interrupt_sleep_time": 0.0,
    }


def _context():
    target_frames = [_frame("target", 0, cost=24, runnable=8),
                     _frame("target", 1, cost=25, runnable=9),
                     _frame("target", 2, cost=10)]
    baseline_frames = [_frame("baseline", 0, cost=12),
                       _frame("baseline", 1, cost=13),
                       _frame("baseline", 2, cost=10)]
    target_jank = [deepcopy(target_frames[0]), deepcopy(target_frames[1])]
    for row in target_jank:
        row["perfsage_context"] = {"root_causes": [{
            "cause": "RenderWorker线程优先级反转", "perfsage_category": "priority_inversion",
            "source": "rule_confirmed",
        }]}
    return {
        "schema_version": "operation_context/0.1", "analysis": {"pipeline_type": "android_app"},
        "target": {"frames": target_frames, "jank_frames": target_jank},
        "baseline": {"frames": baseline_frames, "jank_frames": []},
    }


def _call_tree(side):
    children = []
    if side == "target":
        children.append({"node_id": "measure", "event_name": "UI_Measure",
                         "start_time_us": 100, "duration_us": 1300, "children": []})
    return {"schema_version": "frame_call_tree/0.1", "threads": [{
        "thread_role": "main", "thread_id": 100, "thread_name": "main",
        "roots": [{"node_id": "root", "event_name": "Choreographer#doFrame",
                   "start_time_us": 0, "duration_us": 2000, "children": children}],
    }]}


def _wakeup_tree(side):
    children = []
    if side == "target":
        children.append({
            "node_id": "worker", "thread_id": 222, "thread_name": "RenderWorker_7",
            "dependency_start_time_us": 100, "dependency_end_time_us": 2100,
            "scheduler_slices": [{"state": "runnable", "start_time_us": 100,
                                  "duration_us": 2000}], "children": [],
        })
    return {"schema_version": "frame_wakeup_tree/0.1",
            "direction": "blocked_thread_to_upstream_dependency", "roots": [{
        "node_id": "main", "thread_id": 100, "thread_name": "main",
        "dependency_start_time_us": 0, "dependency_end_time_us": 2200,
        "scheduler_slices": [{"state": "sleep", "start_time_us": 0, "duration_us": 2200}],
        "children": children,
    }]}












