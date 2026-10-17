import sqlite3

import pytest



def snapshot(version="v1", cost=12):
    common = {"test_version": version, "test_date": "2026-09-01", "app_name": "app",
              "test_scene_name": "scene", "test_scene_trial_id": "trial-1",
              "operation_ordinal": 1}
    operation = {**common, "atom_scene_operation": "tap"}
    frame = {**common, "trace_path_id": "trace", "function_name": "frame-1",
             "kernel_time": 100, "function_cost": cost}
    return {"operations": [operation], "frames": [frame], "jank_frames": [],
            "events": [], "trace_metadata": []}






