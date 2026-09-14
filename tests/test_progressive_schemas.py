import json
from pathlib import Path

import jsonschema

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from perfsage.cross_frame_diagnosis import ProgressiveCrossFrameAnalyzer
from perfsage.trace_context import TraceQuery


ROOT = Path(__file__).resolve().parents[1]


def schema(name):
    return json.loads((ROOT / "contracts" / name).read_text(encoding="utf-8"))


def test_synthetic_real_logic_payloads_match_checked_in_contracts():
    context = build_service_generate_inputs()["operation_context"]
    provider = DemoProgressiveTraceProvider(context)
    frame = context["target"]["jank_frames"][0]
    base = dict(query_id="q", frame_key={"trace_path_id": frame["trace_path_id"],
                                         "function_name": frame["function_name"]},
                operation="traverse", side="target", parameters={"start_time_us": 0, "end_time_us": 30000})
    call = provider.query_batch([TraceQuery(fact_type="frame_call_tree", **base)])[0].facts[0]
    wake = provider.query_batch([TraceQuery(fact_type="frame_wakeup_tree", **base)])[0].facts[0]
    jsonschema.validate(call, schema("frame-call-tree.schema.json"))
    jsonschema.validate(wake, schema("frame-wakeup-tree.schema.json"))


def test_progressive_result_requires_closed_loop_text():
    context = build_service_generate_inputs()["operation_context"]
    result = ProgressiveCrossFrameAnalyzer(DemoProgressiveTraceProvider(context)).analyze(context)
    jsonschema.validate(result, schema("progressive-cross-frame-result.schema.json"))
    assert all(item["what"] and item["why"] and item["action"] for item in result["issue_cases"])
