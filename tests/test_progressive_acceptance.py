from pathlib import Path
from types import SimpleNamespace

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from examples.service_generate_e2e_fixture import build_service_generate_inputs
import perfsage.progressive_acceptance as acceptance


class BatchProvider:
    def __init__(self, context):
        self.context = context

    def load_operation_catalog(self):
        return {side: self.context[side]["operations"] for side in ("target", "baseline")}

    def load_test_case_batch(self, *, app_name, test_scene_name,
                             target_trial_ids, baseline_trial_ids):
        result = {}
        for side, trials in (("target", set(target_trial_ids)), ("baseline", set(baseline_trial_ids))):
            source = self.context[side]
            selected = {}
            for table in ("frames", "jank_frames", "events"):
                selected[table] = [row for row in source[table]
                                   if row["app_name"] == app_name
                                   and row["test_scene_name"] == test_scene_name
                                   and row["test_scene_trial_id"] in trials]
            trace_ids = {row["trace_path_id"] for row in selected["frames"]}
            selected["trace_metadata"] = [row for row in source["trace_metadata"]
                                          if row["trace_path_id"] in trace_ids]
            result[side] = selected
        return result


CONTEXT = build_service_generate_inputs()["operation_context"]


def create_operation_context_provider():
    return BatchProvider(CONTEXT)


def create_trace_context_provider():
    return DemoProgressiveTraceProvider(CONTEXT)


def test_live_gate_consumes_both_real_factory_outputs(monkeypatch):
    module = SimpleNamespace(
        create_operation_context_provider=create_operation_context_provider,
        create_trace_context_provider=create_trace_context_provider,
    )
    monkeypatch.setattr(acceptance.importlib, "import_module", lambda _name: module)
    result = acceptance.run_progressive_live_acceptance(
        module_name="real_adapter", engineering_root=Path(__file__).resolve().parents[1]
    )
    assert result["status"] == "PASS"
    assert result["uses_real_provider_factories"] is True
    assert result["trace_status_counts"]["available"] >= 2
    assert result["target_jank_count"] > 0
