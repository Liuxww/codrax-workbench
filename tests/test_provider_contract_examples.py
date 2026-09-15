import json
from dataclasses import asdict
from pathlib import Path

import jsonschema

from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.trace_provider_contract_example import (
    CALL_TREE_FACT_EXAMPLE,
    QUERY_EXAMPLE,
    RESULT_EXAMPLE,
    WAKEUP_TREE_FACT_EXAMPLE,
)
from perfsage.progressive_facts import validate_call_tree, validate_wakeup_tree


ROOT = Path(__file__).resolve().parents[1]


def test_operation_context_fixture_matches_machine_contract():
    context = build_service_generate_inputs()["operation_context"]
    schema = json.loads(
        (ROOT / "contracts" / "operation-context.schema.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(context, schema)


def test_minimal_operation_provider_example_matches_machine_contract():
    context = json.loads(
        (ROOT / "examples" / "operation_provider_contract_example.json").read_text(
            encoding="utf-8"
        )
    )
    schema = json.loads(
        (ROOT / "contracts" / "operation-context.schema.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(context, schema)


def test_trace_provider_examples_match_runtime_validators():
    assert validate_call_tree(CALL_TREE_FACT_EXAMPLE)["threads"]
    assert validate_wakeup_tree(WAKEUP_TREE_FACT_EXAMPLE)["roots"]


def test_progressive_trace_query_example_matches_machine_contract():
    schema = json.loads(
        (ROOT / "contracts" / "progressive-trace-query.schema.json").read_text(
            encoding="utf-8"
        )
    )
    jsonschema.validate(asdict(QUERY_EXAMPLE), schema)


def test_progressive_trace_result_example_is_coupled_to_query():
    schema = json.loads(
        (ROOT / "contracts" / "progressive-trace-result.schema.json").read_text(
            encoding="utf-8"
        )
    )
    call_schema = json.loads(
        (ROOT / "contracts" / "frame-call-tree.schema.json").read_text(encoding="utf-8")
    )
    wakeup_schema = json.loads(
        (ROOT / "contracts" / "frame-wakeup-tree.schema.json").read_text(encoding="utf-8")
    )
    resolver = jsonschema.RefResolver(
        base_uri=(ROOT / "contracts").resolve().as_uri() + "/",
        referrer=schema,
        store={
            "https://perfsage.dev/contracts/frame-call-tree.schema.json": call_schema,
            "https://perfsage.dev/contracts/frame-wakeup-tree.schema.json": wakeup_schema,
            call_schema["$id"]: call_schema,
            wakeup_schema["$id"]: wakeup_schema,
        },
    )
    jsonschema.validate(RESULT_EXAMPLE.to_dict(), schema, resolver=resolver)
    assert RESULT_EXAMPLE.query_id == QUERY_EXAMPLE.query_id
    assert RESULT_EXAMPLE.status == "available"
    assert len(RESULT_EXAMPLE.facts) == 1
    assert validate_call_tree(RESULT_EXAMPLE.facts[0])["threads"]
    assert RESULT_EXAMPLE.coverage["complete"] is True
    assert RESULT_EXAMPLE.source["mode"] in {
        "pre_extracted", "on_demand_trace", "cache"
    }
