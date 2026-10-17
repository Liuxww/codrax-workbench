import copy
import json
from pathlib import Path

import jsonschema
import pytest

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from examples.service_generate_e2e_fixture import build_service_generate_inputs


def context():
    full = build_service_generate_inputs(False)["operation_context"]
    first = full["target"]["frames"][0]
    selected = {"analysis": full["analysis"]}
    for side in ("target", "baseline"):
        selected[side] = {name: [r for r in rows if r.get("app_name") == first["app_name"]
                                and r.get("test_scene_name") == first["test_scene_name"]]
                          for name, rows in full[side].items()}
        trace_ids = {r['trace_path_id'] for r in selected[side]['frames']}
        selected[side]['trace_metadata'] = [r for r in full[side]['trace_metadata'] if r['trace_path_id'] in trace_ids]
    return selected














