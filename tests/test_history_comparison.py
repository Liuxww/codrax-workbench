

def snapshot(version, costs, jank_count=0):
    common = {"test_version": version, "test_date": "2026-09-01", "app_name": "app",
              "test_scene_name": "打开详情", "test_scene_trial_id": "trial-1",
              "operation_ordinal": 1, "atom_scene_operation": "tap"}
    frames = [{**common, "trace_path_id": version, "function_name": "frame-%d" % index,
               "kernel_time": index * 16667, "function_cost": cost, "is_display": True}
              for index, cost in enumerate(costs)]
    return {"operations": [common], "frames": frames,
            "jank_frames": frames[:jank_count], "events": [], "trace_metadata": []}






