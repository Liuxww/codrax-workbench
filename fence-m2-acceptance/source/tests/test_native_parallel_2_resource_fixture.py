import json
from pathlib import Path


FIXTURES = Path(__file__).parent / "fixtures" / "native_parallel" / "2"
RESOURCE_FIELDS = {
    "median_cpu_frequency",
    "median_cpu_max_limit",
    "competing_running_ns",
    "interrupt_ns",
    "cpu_idle_ns",
    "io_duration_ns",
    "blocked_callers",
    "binder_pair_count",
}
PER_FIELD_COVERAGE = {
    "status",
    "requested_ns",
    "known_ns",
    "unknown_ns",
    "complete",
    "evidence_refs",
}


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def assert_resource_shape(value):
    assert value["schema"] == "native-resource-measurements/1"
    assert set(value["summary"]) == RESOURCE_FIELDS
    assert set(value["coverage"]) == RESOURCE_FIELDS
    for field, coverage in value["coverage"].items():
        assert set(coverage) == PER_FIELD_COVERAGE
        assert coverage["requested_ns"] == coverage["known_ns"] + coverage["unknown_ns"]
        assert coverage["complete"] == (
            coverage["status"] == "complete"
            and coverage["known_ns"] == coverage["requested_ns"]
            and coverage["unknown_ns"] == 0
        )
        assert isinstance(coverage["evidence_refs"], list)


def test_complete_resource_fixture_uses_bounded_summaries_and_ns_units():
    value = load_fixture("resource_measurements_complete.json")
    assert_resource_shape(value)
    assert value["summary"]["median_cpu_frequency"] == 1_200_000
    assert value["summary"]["median_cpu_max_limit"] == 1_800_000
    assert value["summary"]["competing_running_ns"]["RenderThread"] == 400
    assert value["summary"]["interrupt_ns"]["hwirq:44"] == 100
    assert value["summary"]["cpu_idle_ns"]["cpu:0"] == 100
    assert value["summary"]["io_duration_ns"] == 100
    assert value["summary"]["blocked_callers"]["Mutex::wait"] == 1
    assert value["summary"]["binder_pair_count"] == 1
    assert not any(key in value for key in ("events", "raw_events", "trace_rows"))


def test_unavailable_resource_fixture_preserves_unknown_instead_of_zero():
    value = load_fixture("resource_measurements_unavailable.json")
    assert_resource_shape(value)
    for field in RESOURCE_FIELDS:
        coverage = value["coverage"][field]
        assert coverage["status"] == "unavailable"
        assert coverage["known_ns"] == 0
        assert coverage["unknown_ns"] == coverage["requested_ns"]
        assert not coverage["complete"]
    assert value["summary"]["median_cpu_frequency"] is None
    assert value["summary"]["io_duration_ns"] is None
