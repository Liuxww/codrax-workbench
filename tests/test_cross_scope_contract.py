import unittest



def _identity(trial="trial-1", ordinal=1):
    return {
        "test_version": "target", "test_date": "2026-09-06", "app_name": "com.example.app",
        "test_scene_name": "启动首页", "test_scene_trial_id": trial, "operation_ordinal": ordinal,
        "atom_scene_operation": "点击入口", "atom_scene_operate_id": "target-op-%s" % trial,
    }


def _operation(trial="trial-1", ordinal=1):
    value = _identity(trial, ordinal)
    value.update({
        "thread_id": 123, "atom_scene_operate_begin_time": 1000,
        "atom_scene_duration": 1.0, "current_page": "首页", "operation_type": "click", "next_page": "详情页",
    })
    return value


def _frame(trial="trial-1", name="doFrame"):
    value = _identity(trial)
    value.update({
        "trace_path_id": "trace-%s" % trial, "function_name": name, "thread_id": 123,
        "kernel_time": 1000, "function_cost": 18.0,
        "running_time": 4.0, "runnable_time": 1.0, "sleep_time": 2.0,
        "interrupt_sleep_time": 0.0, "io_cost": 0.0,
        "rt_running_time": 2.0, "rt_runnable_time": 0.0, "rt_sleep_time": 0.0,
        "rt_interrupt_sleep_time": 0.0, "is_display": True,
    })
    return value


def _side(version):
    operation = _operation()
    operation["test_version"] = version
    frame = _frame()
    frame["test_version"] = version
    event = _identity()
    event.update({"test_version": version, "timestamp": 1000, "end_timestamp": 1001, "thread_name": "main", "status": "resume"})
    jank = _identity()
    jank.update({"test_version": version, "trace_path_id": frame["trace_path_id"], "function_name": frame["function_name"]})
    return {
        "operations": [operation], "frames": [frame], "jank_frames": [jank], "events": [event],
        "trace_metadata": [{"test_version": version, "test_date": "2026-09-06", "trace_path_id": frame["trace_path_id"], "trace_begin_time": 0, "trace_duration": 2.0}],
    }


def cross_scope_input():
    return {
        "schema_version": "cross_scope_input/0.1",
        "analysis": {"analysis_run_id": "cross-scope-test", "pipeline_type": "android_app"},
        "target": _side("target"), "baseline": _side("baseline"),
    }




if __name__ == "__main__":
    unittest.main()
