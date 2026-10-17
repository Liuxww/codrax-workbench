import unittest



def _identity(trial="t1"):
    return {
        "test_version": "v", "test_date": "2026-09-06", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": trial, "operation_ordinal": 1,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "op-%s" % trial,
    }


def _operation(trial="t1"):
    row = _identity(trial)
    row.update({"thread_id": 7, "atom_scene_operate_begin_time": 1000, "atom_scene_duration": 2.0, "current_page": "A", "operation_type": "click", "next_page": "B"})
    return row


def _frame(trial, index, cost, display=True):
    row = _identity(trial)
    row.update({
        "trace_path_id": "trace-%s" % trial, "function_name": "frame-%s" % index, "thread_id": 7,
        "kernel_time": 1000 + index * 16667, "function_cost": cost,
        "running_time": 2.0, "runnable_time": 0.5, "sleep_time": 0.0, "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 1.0, "rt_runnable_time": 0.0, "rt_sleep_time": 0.0, "rt_interrupt_sleep_time": 0.0,
        "is_display": display,
    })
    return row


def _side(version, trial_costs, jank_selector=None):
    operations, frames, jank, events, traces = [], [], [], [], []
    for trial, costs in trial_costs.items():
        operation = _operation(trial); operation["test_version"] = version; operations.append(operation)
        events.append(dict(_identity(trial), test_version=version, timestamp=1000, end_timestamp=1001, thread_name="main", status="input"))
        for index, item in enumerate(costs):
            cost, display = item if isinstance(item, tuple) else (item, True)
            frame = _frame(trial, index, cost, display); frame["test_version"] = version; frames.append(frame)
            if jank_selector and jank_selector(frame):
                jank_row = {name: frame[name] for name in _identity(trial)}
                jank_row.update({"test_version": version, "trace_path_id": frame["trace_path_id"], "function_name": frame["function_name"]})
                jank.append(jank_row)
        traces.append({"test_version": version, "test_date": "2026-09-06", "trace_path_id": "trace-%s" % trial, "trace_begin_time": 0, "trace_duration": 2.0})
    return {"operations": operations, "frames": frames, "jank_frames": jank, "events": events, "trace_metadata": traces}


def _context(target, baseline, jank_selector=lambda frame: frame["function_cost"] > 16.6667):
    return {
        "schema_version": "cross_scope_input/0.1",
        "analysis": {"analysis_run_id": "insight-test", "pipeline_type": "android_app"},
        "target": _side("target", target, jank_selector), "baseline": _side("baseline", baseline),
    }




if __name__ == "__main__":
    unittest.main()
