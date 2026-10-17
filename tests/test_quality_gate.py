import unittest



def _identity(trial, app="app.one", ordinal=1):
    return {
        "test_version": "v", "test_date": "2026-09-06", "app_name": app,
        "test_scene_name": "scene", "test_scene_trial_id": trial, "operation_ordinal": ordinal,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "op-%s-%s" % (app, trial),
    }


def _operation(trial, app="app.one"):
    row = _identity(trial, app)
    row.update({"thread_id": 42, "atom_scene_operate_begin_time": 1000, "atom_scene_duration": 1.0, "current_page": "A", "operation_type": "click", "next_page": "B"})
    return row


def _frame(trial, app="app.one", cost=10.0):
    row = _identity(trial, app)
    row.update({
        "trace_path_id": "trace-%s-%s" % (app, trial), "function_name": "frame", "thread_id": 42,
        "kernel_time": 1000, "function_cost": cost, "running_time": 2.0, "runnable_time": 1.0,
        "sleep_time": 0.0, "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 1.0, "rt_runnable_time": 0.0, "rt_sleep_time": 0.0, "rt_interrupt_sleep_time": 0.0,
        "is_display": True,
    })
    return row


def _event(trial, app="app.one", status="input", timestamp=1000):
    row = _identity(trial, app)
    row.update({"timestamp": timestamp, "end_timestamp": timestamp + 1, "thread_name": "main", "status": status})
    return row


def _side(version, trials=("t1",), app="app.one", cost=10.0):
    operations = [_operation(trial, app) for trial in trials]
    frames = [_frame(trial, app, cost) for trial in trials]
    for row in operations + frames:
        row["test_version"] = version
    events = [_event(trial, app) for trial in trials]
    for row in events:
        row["test_version"] = version
    return {
        "operations": operations, "frames": frames, "jank_frames": [], "events": events,
        "trace_metadata": [{"test_version": version, "test_date": "2026-09-06", "trace_path_id": "trace-%s-%s" % (app, trial), "trace_begin_time": 0, "trace_duration": 2.0} for trial in trials],
    }


def _context(trials=("t1",), app="app.one"):
    return {
        "schema_version": "cross_scope_input/0.1",
        "analysis": {"analysis_run_id": "quality-test", "pipeline_type": "android_app"},
        "target": _side("target", trials, app), "baseline": _side("baseline", trials, app),
    }




if __name__ == "__main__":
    unittest.main()
