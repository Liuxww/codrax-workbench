from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

from examples.service_generate_e2e_fixture import build_service_generate_inputs


class FixtureBatchProvider:
    def __init__(self, context):
        self.context = context
        self.calls = []

    def load_operation_catalog(self):
        return {side: self.context[side]["operations"] for side in ("target", "baseline")}

    def load_test_case_batch(self, *, app_name, test_scene_name,
                             target_trial_ids, baseline_trial_ids):
        self.calls.append((app_name, test_scene_name, tuple(target_trial_ids), tuple(baseline_trial_ids)))
        result = {}
        for side, trials in (("target", set(target_trial_ids)), ("baseline", set(baseline_trial_ids))):
            source = self.context[side]
            selected = {}
            for table in ("frames", "jank_frames", "events"):
                selected[table] = [row for row in source[table]
                                   if row["app_name"] == app_name
                                   and row["test_scene_name"] == test_scene_name
                                   and row["test_scene_trial_id"] in trials]
            trace_ids = {str(row["trace_path_id"]) for row in selected["frames"]}
            selected["trace_metadata"] = [row for row in source["trace_metadata"]
                                          if str(row["trace_path_id"]) in trace_ids]
            result[side] = selected
        return result


def _lens_rows(bundle, scope, lens):
    return [row for row in bundle[scope]["results"] if row["lens"] == lens]














