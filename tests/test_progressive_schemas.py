import json
from pathlib import Path

import jsonschema

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from examples.service_generate_e2e_fixture import build_service_generate_inputs


ROOT = Path(__file__).resolve().parents[1]


def schema(name):
    return json.loads((ROOT / "contracts" / name).read_text(encoding="utf-8"))




