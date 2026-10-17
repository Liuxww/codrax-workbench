from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from examples.service_generate_e2e_fixture import build_service_generate_inputs


TABLES = ("operations", "frames", "jank_frames", "events", "trace_metadata")


def one_case():
    full = build_service_generate_inputs(False)["operation_context"]
    first = full["target"]["frames"][0]
    app, scene = first["app_name"], first["test_scene_name"]
    result = {"schema_version": "operation_context/0.1", "analysis": full["analysis"]}
    for side in ("target", "baseline"):
        result[side] = {}
        for table in TABLES:
            result[side][table] = [row for row in full[side][table]
                                   if row.get("app_name") == app and row.get("test_scene_name") == scene]
    return result


class CountingProvider(DemoProgressiveTraceProvider):
    def __init__(self, context):
        super().__init__(context)
        self.queries = []

    def query_batch(self, queries):
        self.queries.extend(queries)
        return super().query_batch(queries)






