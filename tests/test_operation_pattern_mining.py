import unittest



def operation(trial, ordinal=1, tid=100):
    return {
        "test_version": "v1", "test_date": "2026-01-01", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": trial, "operation_ordinal": ordinal,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "op-%s" % trial,
        "thread_id": tid, "atom_scene_operate_begin_time": 1000, "atom_scene_duration": 1.0,
        "current_page": "A", "operation_type": "click", "next_page": "B",
    }


def frame(trial, name, time_us, cost, tid=100):
    return {
        "test_version": "v1", "test_date": "2026-01-01", "app_name": "app",
        "test_scene_name": "scene", "test_scene_trial_id": trial, "operation_ordinal": 1,
        "atom_scene_operation": "tap", "atom_scene_operate_id": "op-%s" % trial,
        "trace_path_id": "trace-%s" % trial, "function_name": name, "thread_id": tid,
        "kernel_time": time_us, "function_cost": cost,
        "running_time": 2, "runnable_time": 1, "sleep_time": 0, "interrupt_sleep_time": 0, "io_cost": 0,
        "rt_running_time": 1, "rt_runnable_time": 0, "rt_sleep_time": 0, "rt_interrupt_sleep_time": 0,
    }


def event(trial):
    result = operation(trial)
    result.update({"timestamp": 1000, "end_timestamp": 1010, "thread_name": "main", "status": "input"})
    return result


def context(target_costs=(20, 22), baseline_costs=(15, 15), trials=(1,)):
    target_ops, base_ops, target_frames, base_frames, target_jank, base_jank = [], [], [], [], [], []
    for trial in trials:
        target_ops.append(operation(trial)); base_ops.append(operation(trial))
        for index, cost in enumerate(target_costs):
            item = frame(trial, "t-%s-%s" % (trial, index), 1000 + index * 16667, cost)
            target_frames.append(item)
            if cost > 16.67:
                target_jank.append(dict(item, perfsage_category_1="io_blocking"))
        for index, cost in enumerate(baseline_costs):
            item = frame(trial, "b-%s-%s" % (trial, index), 1000 + index * 16667, cost)
            base_frames.append(item)
            if cost > 16.67:
                base_jank.append(dict(item))
    trace = [{"test_version": "v1", "test_date": "2026-01-01", "trace_path_id": "trace-%s" % trial, "trace_begin_time": 0, "trace_duration": 1.0} for trial in trials]
    return {"schema_version": "operation_context/0.1", "analysis": {"pipeline_type": "android_app"},
            "target": {"operations": target_ops, "frames": target_frames, "jank_frames": target_jank, "events": [event(t) for t in trials], "trace_metadata": trace},
            "baseline": {"operations": base_ops, "frames": base_frames, "jank_frames": base_jank, "events": [event(t) for t in trials], "trace_metadata": trace}}





if __name__ == "__main__":
    unittest.main()
