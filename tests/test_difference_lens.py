import unittest



def _identity(version):
    return {
        "test_version": version, "test_date": "2026-09-06", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": "trial", "operation_ordinal": 1,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "%s-op" % version,
    }


def _frame(version, display):
    row = _identity(version)
    row.update({
        "trace_path_id": "%s-trace" % version, "function_name": "frame", "thread_id": 9,
        "kernel_time": 1000, "function_cost": 20.0, "running_time": 4.0, "runnable_time": 1.0,
        "sleep_time": 0.0, "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 1.0, "rt_runnable_time": 0.0, "rt_sleep_time": 0.0, "rt_interrupt_sleep_time": 0.0,
        "is_display": display,
    })
    return row


def _context_data(path, count):
    return {"root_causes": [{"context": {
        "availability": {"io_file": "available", "blocking_threads": "available", "high_load_threads": "available", "frame_func_info": "available"},
        "io_file": [{"path": path, "count": count}],
        "blocking_threads": [{"thread_name": "binder:9", "cost": 5, "running_time": 1, "mean_supply": .4, "caller": "mm_lock"}],
        "high_load_threads": [{"thread_name": "kworker", "cpu_load": 4}],
        "frame_func_info": [{"function_name": "UI_Measure", "running_time": 3, "total_time": 3}],
    }}]}


def _side(version, display, path, count):
    operation = _identity(version)
    operation.update({"thread_id": 9, "atom_scene_operate_begin_time": 1000, "atom_scene_duration": 1.0, "current_page": "A", "operation_type": "click", "next_page": "B"})
    frame = _frame(version, display)
    jank = _identity(version)
    jank.update({"trace_path_id": frame["trace_path_id"], "function_name": "frame", "perfsage_context": _context_data(path, count)})
    event = _identity(version)
    event.update({"timestamp": 1000, "end_timestamp": 1001, "thread_name": "main", "status": "resume"})
    trace = {"test_version": version, "test_date": "2026-09-06", "trace_path_id": frame["trace_path_id"], "trace_begin_time": 0, "trace_duration": 2.0}
    return {"operations": [operation], "frames": [frame], "jank_frames": [jank], "events": [event], "trace_metadata": [trace]}


def _context():
    return {
        "schema_version": "cross_scope_input/0.1", "analysis": {"analysis_run_id": "lens", "pipeline_type": "android_app"},
        "target": _side("target", False, "/data/target.db", 3), "baseline": _side("baseline", True, "/data/base.db", 1),
    }




if __name__ == "__main__":
    unittest.main()
