"""Task 4 receipt, pattern, operation, history and legacy-codec behavior."""
import hashlib
import json
from pathlib import Path

import pytest
import uuid

from perfsage import native_unit

_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "native_parallel" / "4" / "population_history.json"
@pytest.fixture
def tmp_path():
    root = Path(__file__).parent / ".native_parallel_4_tmp"
    root.mkdir(exist_ok=True)
    path = root / uuid.uuid4().hex
    path.mkdir()
    try:
        yield path
    finally:
        for child in path.iterdir():
            if child.is_file():
                child.unlink()
        path.rmdir()
        if not any(root.iterdir()):
            root.rmdir()


def _fixture():
    return json.loads(_FIXTURE_PATH.read_text(encoding="utf-8"))


def _hypothesis(identity, mechanism, affected, *, impact=10):
    return {
        "id": identity,
        "mechanism": mechanism,
        "signature_key": mechanism + ":same-cause",
        "signature": {"cause": "same-cause"},
        "title": "same display label",
        "target_supported_observation_ids": affected,
        "baseline_supported_observation_ids": [],
        "validation_complete": True,
    }


def _receipt(unit, source, members, *, hypotheses=None, operations=None,
             normal_controls=(), selected_history=(), history_reviews=None):
    ids = [row["observation_id"] for row in members]
    candidates = [
        {
            "id": "candidate:shared",
            "candidate_key": "checkout|render|running",
            "scope": {"platform": "android", "application": "demo"},
            "clue": {"branch": "running", "leaf_function": "render"},
            "member_observation_ids": ids,
            "member_observations": members,
            "affected_frames": len(ids),
            "status": "investigate",
            "reasons": ["repeated_population_clue"],
        }
    ]
    validation_hypotheses = list(hypotheses or [])
    matrix = []
    for hypothesis in validation_hypotheses:
        for observation_id in hypothesis["target_supported_observation_ids"]:
            matrix.append(
                {
                    "hypothesis_id": hypothesis["id"],
                    "hypothesis_key": hypothesis["mechanism"] + "|" + hypothesis["signature_key"],
                    "observation_id": observation_id,
                    "side": "target",
                    "status": "supported",
                    "impact_duration_ns": 10,
                }
            )
    for control in normal_controls:
        matrix.append(
            {
                "hypothesis_id": control["hypothesis_id"],
                "hypothesis_key": control["hypothesis_key"],
                "observation_id": control["observation_id"],
                "side": "target",
                "metric_kind": "jank_control",
                "role": "normal_control",
                "status": control["status"],
                "reason": control.get("reason", "complete_exact_signature_receipt"),
                "impact_duration_ns": control.get("impact_duration_ns"),
            }
        )
    scope_views = [
        {
            "observation_id": observation_id,
            "source_id": source,
            "source_index": 0,
            "side": "target",
            "metric_kind": "jank",
            "metric_definition_id": "jank-v1",
            "scope": {
                "platform": "android",
                "application": "demo",
                "test_case_name": "checkout",
                "test_case_execution_id": "exec-" + source,
                "operation_name": "Purchase",
                "operation_index": 0,
            },
            "measurement_status": "measured",
        }
        for observation_id in ids
    ]
    for control in normal_controls:
        scope_views.append(
            {
                "observation_id": control["observation_id"],
                "source_id": source,
                "source_index": 0,
                "side": "target",
                "metric_kind": "jank_control",
                "metric_definition_id": "jank-v1",
                "operation_id": control.get("operation_id"),
                "scope": {
                    "platform": "android",
                    "application": "demo",
                    "test_case_name": "checkout",
                    "test_case_execution_id": "exec-" + source,
                    "operation_name": "Purchase",
                    "operation_index": 0,
                },
                "measurement_status": control.get("measurement_status", "measured"),
            }
        )
    operation_inventory = {
        "schema": "operation-frame-inventory/1",
        "operations": list(operations or []),
        "unassigned_frame_observations": [],
        "operation_count": len(operations or []),
        "frame_count": sum(len(row.get("frames", [])) for row in operations or []),
    }
    payload = {
        "schema": "native-analysis-unit-population-receipt/1",
        "analysis_status": "complete",
        "complete": True,
        "population_discovery": {
            "schema": "population-discovery/1",
            "target_population": len(ids),
            "candidates": candidates,
        },
        "representative_plan": {
            "schema": "representative-selection/1",
            "groups": [],
            "representative_observation_ids": [],
        },
        "deep_investigation_plan": {
            "schema": "deep-investigation-plan/1",
            "max_representatives_per_group": 3,
            "normal_control_ids": [row["observation_id"] for row in normal_controls],
            "normal_control_observations": [],
            "max_normal_control_frames_per_source": len(normal_controls),
            "materialized_validation_observation_ids": ids,
            "deep_observations": [],
            "baseline_reference_ids": [],
            "representative_population": [],
            "selected_history": list(selected_history),
            "selected_history_query_budget": 8,
            "history_dataset_id": "run-1",
            "history_evidence_snapshot": "fp",
        },
        "hypothesis_validation": {
            "schema": "hypothesis-validation/1",
            "hypotheses": validation_hypotheses,
            "matrix": matrix,
            "unkeyed_receipts": [],
        },
        "impact_attribution": {"schema": "impact-attribution/2", "problems": []},
        "pattern_impact_attribution": {"schema": "cross-frame-pattern-impact/1", "patterns": []},
        "groups": [],
        "formal_groups": [],
        "scope_views": scope_views,
        "coverage": {"status": "complete"},
        "grouping_coverage": {"accounting_complete": True},
        "operation_frame_inventory": operation_inventory,
        "operation_frame_observations": {
            "schema": "operation-frame-observations/1",
            "rows": [],
            "coverage": [],
            "alignment": [],
            "omitted": 0,
            "unscoped": 0,
            "display_sampling": "none_all_observations",
        },
        "operation_comparisons": [],
        "target_observation_ids": ids,
        "target_observation_durations": [
            {"observation_id": row["observation_id"], "duration_ns": row["duration_ns"]}
            for row in members
        ],
        "query_request_ledger": [],
        "history_reviews": history_reviews or {
            "version": "selected-history-review/1",
            "status": "not_requested",
            "selected_runs": [],
            "reviews": [],
            "queries": 0,
            "max_queries": 8,
            "persistence_requests": [],
        },
    }
    return {
        "schema": "native-analysis-unit-receipt/1",
        "unit_identity": unit,
        "analysis_fingerprint": "fp",
        "kind": "trace",
        "source_identities": [
            {"source_id": source, "sha256": hashlib.sha256(source.encode()).hexdigest(), "side": "target"}
        ],
        "budget_receipt": {},
        "payload": payload,
        "analysis": {
            "schema": "perfsage-vnext-analysis/1",
            "status": "succeeded",
            "run_id": "run-1",
            "analysis_fingerprint": "fp",
            "sources": [{"source_id": source, "side": "target"}],
            "metrics": [],
            "findings": [],
            "decisions": [],
            "optimizations": [],
            "comparison_contract": {},
            "ledgers": {},
        },
    }


def _reduce(receipts, *, sources=(), excluded=(), selected_history=()):
    history_runs = list(dict.fromkeys(row["run_id"] for row in selected_history))
    return native_unit.reduce(
        {
            "schema": "native-analysis-unit-reduce/1",
            "receipts": receipts,
            "frozen_input": {
                "kind": "trace",
                "analysis_fingerprint": "fp",
                "implementation": {},
                "manifest": {
                    "run_id": "run-1",
                    "config": {"budgets": {"max_history_queries": 8}, "history_runs": history_runs},
                    "sources": list(sources),
                    "metrics": [],
                    "selected_history": list(selected_history),
                },
                "excluded_sources": list(excluded),
            },
        }
    )


def test_rebuilds_population_medians_and_deduplicates_multimechanism_impact():
    h1 = _hypothesis("h:lock", "lock_contention", ["frame-a", "frame-b"])
    h2 = _hypothesis("h:io", "io_blocking", ["frame-a", "frame-b"])
    first = _receipt(
        "unit-a",
        "source-a",
        [
            {"observation_id": "frame-a", "duration_ns": 100},
            {"observation_id": "frame-b", "duration_ns": 300},
        ],
        hypotheses=[h1, h2],
    )
    second = _receipt(
        "unit-b",
        "source-b",
        [{"observation_id": "frame-c", "duration_ns": 1000}],
    )
    # The two confirmed mechanisms overlap on the same observations.
    second["payload"]["target_observation_ids"] = ["frame-a", "frame-b", "frame-c"]
    second["payload"]["scope_views"] = []
    result = _reduce([first, second])
    candidate = result["population_discovery"]["candidates"][0]
    assert candidate["affected_frames"] == 3
    assert candidate["median_duration_ns"] == 300
    assert result["population_discovery"]["target_population"] == 3
    assert result["pattern_impact_attribution"]["covered_union_frames"] == 2
    assert result["pattern_impact_attribution"]["overlap_frames"] == 2
    assert len([row for row in result["cross_frame_patterns"] if row["kind"] == "repeated_root_cause"]) == 2


def test_missing_units_preserves_failure_and_excluded_source():
    failed = {"source_id": "bad-source", "side": "target", "error": "parse_failed"}
    result = _reduce([], excluded=[failed])
    assert result["status"] == "failed"
    assert result["failure_reason"] == "no_valid_analysis_units"
    assert result["source_failures"] == [failed]
    assert result["sources"] == [failed]


def test_duplicate_unit_is_idempotent_but_conflicting_duplicate_is_rejected():
    receipt = _receipt(
        "unit-a",
        "source-a",
        [{"observation_id": "frame-a", "duration_ns": 100}],
    )
    assert len(_reduce([receipt, receipt])["native_scope_measurements"]) == 1
    changed = json.loads(json.dumps(receipt))
    changed["payload"]["target_observation_durations"][0]["duration_ns"] = 101
    with pytest.raises(native_unit.NativeUnitRejected):
        _reduce([receipt, changed])


def test_distinct_units_cannot_claim_the_same_source_identity():
    first = _receipt(
        "unit-a",
        "source-a",
        [{"observation_id": "frame-a", "duration_ns": 100}],
    )
    second = _receipt(
        "unit-b",
        "source-a",
        [{"observation_id": "frame-b", "duration_ns": 200}],
    )
    with pytest.raises(native_unit.NativeUnitRejected):
        _reduce([first, second])


def test_cross_unit_statistics_report_unknown_duration_instead_of_zero():
    first = _receipt(
        "unit-a",
        "source-a",
        [{"observation_id": "frame-a", "duration_ns": 100}],
    )
    second = _receipt(
        "unit-b",
        "source-b",
        [{"observation_id": "frame-b", "duration_ns": 300}],
    )
    second["payload"]["target_observation_ids"] = ["frame-a", "frame-b"]
    second["payload"]["target_observation_durations"] = []
    second["payload"]["population_discovery"]["candidates"][0]["member_observations"][0].pop("duration_ns")
    result = _reduce([first, second])
    candidate = result["population_discovery"]["candidates"][0]
    assert candidate["duration_coverage"] == {
        "known": 1,
        "total": 2,
        "unknown": 1,
        "complete": False,
    }
    assert candidate["median_duration_ns"] is None
    assert candidate["statistic_coverage"]["duration_complete"] is False


def test_missing_supported_impact_stays_unknown_in_attribution_and_patterns():
    hypothesis = _hypothesis("h:lock", "lock_contention", ["frame-a", "frame-b"])
    receipt = _receipt(
        "unit-a",
        "source-a",
        [
            {"observation_id": "frame-a", "duration_ns": 100},
            {"observation_id": "frame-b", "duration_ns": 300},
        ],
        hypotheses=[hypothesis],
    )
    receipt["payload"]["hypothesis_validation"]["matrix"][1]["impact_duration_ns"] = None

    result = _reduce([receipt])
    problem = result["impact_attribution"]["problems"][0]
    assert problem["impact_coverage"] == {"known": 1, "total": 2, "complete": False}
    assert problem["median_impact_ns"] is None
    pattern = next(row for row in result["cross_frame_patterns"] if row["kind"] == "repeated_root_cause")
    assert pattern["impact_coverage"] == {"known": 1, "total": 2, "complete": False}
    assert pattern["target"]["median_impact_ns"] is None


def test_normal_controls_confirm_or_keep_cross_frame_pattern_as_candidate():
    fixture = _fixture()
    control_fact = fixture["normal_control"]
    hypothesis = _hypothesis("h:lock", "lock_contention", ["frame-a", "frame-b"])
    control = {
        "hypothesis_id": hypothesis["id"],
        "hypothesis_key": hypothesis["mechanism"] + "|" + hypothesis["signature_key"],
        **control_fact,
    }
    receipt = _receipt(
        "unit-a",
        "source-a",
        [
            {"observation_id": "frame-a", "duration_ns": 100},
            {"observation_id": "frame-b", "duration_ns": 300},
        ],
        hypotheses=[hypothesis],
        normal_controls=[control],
    )
    result = _reduce([receipt])
    pattern = next(row for row in result["cross_frame_patterns"] if row["kind"] == "repeated_root_cause")
    assert pattern["status"] == "confirmed"
    assert pattern["normal_control_coverage"]["checked"] == 1
    assert result["hypothesis_validation"]["normal_control_matrix"][0]["status"] == "refuted"

    control["status"] = "unassessed"
    control["reason"] = "normal_control_mechanism_not_investigated"
    control["measurement_status"] = "partial"
    incomplete = _reduce(
        [
            _receipt(
                "unit-a",
                "source-a",
                [
                    {"observation_id": "frame-a", "duration_ns": 100},
                    {"observation_id": "frame-b", "duration_ns": 300},
                ],
                hypotheses=[hypothesis],
                normal_controls=[control],
            )
        ]
    )
    candidate = next(row for row in incomplete["cross_frame_patterns"] if row["kind"] == "repeated_root_cause")
    assert candidate["status"] == "candidate"
    assert candidate["unverified_control_observation_ids"] == [control["observation_id"]]


def test_selected_history_rule_upgrade_keeps_reason_and_exact_persistence_request():
    fixture = _fixture()
    revision = fixture["selected_history"][0]
    review = {
        "version": "selected-history-review/1",
        "status": "checked",
        "selected_runs": [revision["run_id"]],
        "queries": 1,
        "max_queries": 8,
        "reviews": [
            {
                "problem_id": revision["problem_id"],
                "revision_id": revision["revision_id"],
                "request_id": "history-request-1",
                "source_run_id": revision["run_id"],
                "context": {
                    "evidence_snapshot": "fp",
                    "metric_definition": revision["signature"]["metric_definition"],
                    "scope": {"platform": "android", "application": "demo"},
                    "rule_version": "rule-v2",
                    "query_version": "selected-history-review/1",
                    "budgets": {"max_queries": 8},
                    "constraints": {},
                },
                "status": "insufficient",
                "payload": {
                    "reason": "rule_semantics_require_revalidation",
                    "applicable_observations": ["frame-a"],
                    "checked_observations": ["frame-a"],
                    "evidence_refs": ["receipt:frame-a"],
                    "mechanism_check": {"status": "insufficient", "mechanism": "lock_contention"},
                    "absence_is_not_resolution": True,
                },
            }
        ],
        "persistence_requests": [],
    }
    receipt = _receipt(
        "unit-a",
        "source-a",
        [{"observation_id": "frame-a", "duration_ns": 100}],
        selected_history=[revision],
        history_reviews=review,
    )
    result = _reduce([receipt], selected_history=[revision])
    merged = result["history_reviews"]
    assert merged["reviews"][0]["payload"]["reason"] == "rule_semantics_require_revalidation"
    request = merged["persistence_requests"][0]
    assert request["revision_id"] == revision["revision_id"]
    assert request["dataset_id"] == "run-1"
    assert set(request) == {"request_id", "revision_id", "dataset_id", "context", "status", "payload"}


def test_operation_frames_and_execution_statistics_preserve_all_states_and_order():
    fixture = _fixture()
    receipts = []
    source_rows = []
    expected_states = {"target-a": [0, 1, -1], "target-b": [0, 1]}
    for source_index, (source, execution, duration) in enumerate(
        [("target-a", "exec-a", 100), ("target-b", "exec-b", 200)]
    ):
        identity = {
            "application": "demo",
            "test_case_name": "checkout",
            "test_case_execution_id": execution,
            "operation_name": "Purchase",
            "operation_index": 0,
        }
        frames = [
            {
                "thread_id": 17,
                "frame_identity": source_index * 10 + frame_index,
                "source_call": frame_index,
                "start_ns": frame_index * 20,
                "end_ns": frame_index * 20 + 10,
                "detection_state": state,
            }
            for frame_index, state in enumerate(expected_states[source])
        ]
        operation = {
            "operation_id": "operation:purchase",
            "source_id": source,
            "source_index": source_index,
            "side": "target",
            "scope": identity,
            "start_ns": 0,
            "end_ns": duration,
            "status": "observed",
            "frame_count": len(frames),
            "normal_frames": expected_states[source].count(0),
            "anomaly_frames": expected_states[source].count(1),
            "unmeasured_frames": expected_states[source].count(-1),
            "frames": frames,
        }
        receipt = _receipt(
            "unit-" + source,
            source,
            [{"observation_id": "metric-" + source, "duration_ns": duration}],
            operations=[operation],
        )
        receipt["payload"]["operation_frame_observations"]["rows"] = [
            {
                "source_id": source,
                "source_index": source_index,
                "side": "target",
                "operation_id": "operation:purchase",
                **frame,
                "scope": identity,
            }
            for frame in frames
        ]
        receipts.append(receipt)
        source_rows.append(
            {
                "source_id": source,
                "sha256": hashlib.sha256(source.encode()).hexdigest(),
                "side": "target",
            }
        )
    result = _reduce(receipts, sources=source_rows)
    rows = result["operation_frame_observations"]["rows"]
    assert [row["source_id"] for row in rows] == ["target-a"] * 3 + ["target-b"] * 2
    comparison = result["operation_execution_comparisons"][0]
    assert comparison["target_execution_count"] == 2
    assert comparison["target_frame_count"] == 5
    assert comparison["target_normal_frames"] == 2
    assert comparison["target_anomaly_frames"] == 2
    assert comparison["target_unmeasured_frames"] == 1
    assert comparison["target_median_duration_ns"] == 150
    assert comparison["target_anomaly_rate"] == pytest.approx(0.5)
    assert len(result["operation_frame_inventory"]["operations"]) == 2
    reversed_result = _reduce(list(reversed(receipts)), sources=source_rows)
    assert reversed_result["operation_frame_observations"]["rows"] == rows


def test_legacy_case_checkpoint_codec_is_verified_decoded_and_preserved(tmp_path):
    source = {"source_id": "source-a", "sha256": "a" * 64, "side": "target"}
    old_review = {"version": "selected-history-review/1", "status": "checked",
                  "reviews": [], "queries": 1, "persistence_receipts": [{"revision_id": "rev-1"}]}
    receipt = {
        "facts": {
            "sources": [source],
            "observations": [
                {"observation_id": "legacy-frame", "metric_kind": "jank",
                 "source_id": "source-a", "side": "target", "analysis_depth": "deep"}
            ],
            "metrics": [],
            "functions": [[1, 0], [1, 0]],
            "contract": {},
        },
        "evidence": {},
        "investigation": {"findings": [], "decisions": [], "optimizations": []},
        "operation_frames": {
            "schema": "operation-frame-observations/1",
            "rows": [{"source_id": "source-a", "thread_id": 3, "frame_identity": 9,
                      "start_ns": 100, "end_ns": 200, "detection_state": -1}],
            "coverage": [],
            "alignment": [],
            "omitted": 0,
            "unscoped": 1,
        },
        "history_reviews": old_review,
        "cross_frame_patterns": [],
    }
    checkpoint = {
        "schema": "case-checkpoint/1",
        "fingerprint": "fp",
        "batch_id": "legacy-batch",
        "receipt": receipt,
        "receipt_codec": {
            "version": "checkpoint-evidence/1",
            "paths": [["facts", "functions"]],
            "pool": [{"symbol": "render"}],
        },
    }
    raw = json.dumps(checkpoint, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path = tmp_path / "legacy-checkpoint.json"
    path.write_bytes(raw)
    reference = {
        "schema": "native-derived-receipt-reference/1",
        "codec": "case-checkpoint-receipt/1",
        "path": str(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "analysis_fingerprint": "fp",
    }
    result = _reduce([reference], sources=[source])
    assert result["status"] == "partial"
    assert result["operation_frame_observations"]["rows"][0]["frame_identity"] == 9
    assert result["history_reviews"]["prior_persistence_receipts"] == old_review["persistence_receipts"]
    assert result["history_reviews"]["queries"] == 1
    assert result["hypothesis_validation"]["unexplained_target_observation_ids"] == ["legacy-frame"]


def test_legacy_checkpoint_rejects_bad_codec_and_out_of_manifest_source(tmp_path):
    source = {"source_id": "source-a", "sha256": "a" * 64, "side": "target"}
    checkpoint = {
        "schema": "case-checkpoint/1",
        "fingerprint": "fp",
        "batch_id": "legacy-batch",
        "receipt": {
            "facts": {"sources": [source], "observations": [], "metrics": []},
            "evidence": {},
            "investigation": {},
        },
        "receipt_codec": {"version": "future", "paths": [], "pool": []},
    }
    raw = json.dumps(checkpoint, separators=(",", ":")).encode()
    path = tmp_path / "bad-codec.json"
    path.write_bytes(raw)
    reference = {
        "schema": "native-derived-receipt-reference/1",
        "codec": "case-checkpoint-receipt/1",
        "path": str(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "analysis_fingerprint": "fp",
    }
    with pytest.raises(native_unit.NativeUnitRejected):
        _reduce([reference], sources=[source])

    out_of_manifest = {
        "schema": "case-checkpoint/1",
        "fingerprint": "fp",
        "batch_id": "legacy-outside",
        "receipt": {
            "facts": {
                "sources": [{"source_id": "source-outside", "sha256": "b" * 64, "side": "target"}],
                "observations": [],
                "metrics": [],
            },
            "evidence": {},
            "investigation": {},
        },
    }
    raw = json.dumps(out_of_manifest, separators=(",", ":")).encode()
    path = tmp_path / "outside-source-checkpoint.json"
    path.write_bytes(raw)
    reference = {
        "schema": "native-derived-receipt-reference/1",
        "codec": "case-checkpoint-receipt/1",
        "path": str(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "analysis_fingerprint": "fp",
    }
    with pytest.raises(native_unit.NativeUnitRejected):
        _reduce([reference], sources=[source])


def test_production_outcome_reference_is_verified_before_reduction(tmp_path):
    source = {
        "source_id": "source-a",
        "sha256": hashlib.sha256(b"source-a").hexdigest(),
        "side": "target",
    }
    base = _receipt(
        "unit-a",
        "source-a",
        [{"observation_id": "frame-a", "duration_ns": 100}],
    )
    receipt = {
        "schema": "native-analysis-unit-receipt/1",
        "unit_identity": "unit-a",
        "analysis_fingerprint": "fp",
        "kind": "trace",
        "run_id": "run-1",
        "source_identities": [source],
        "budget_receipt": {},
        "payload": base["payload"],
    }
    outcome = {
        "schema": "native-analysis-unit-result/1",
        "unit_identity": "unit-a",
        "analysis_fingerprint": "fp",
        "receipt": receipt,
        "analysis": base["analysis"],
    }
    raw = json.dumps(outcome, ensure_ascii=False, separators=(",", ":")).encode()
    path = tmp_path / "native-outcome.json"
    path.write_bytes(raw)
    reference = {
        "schema": "native-analysis-unit-reference/1",
        "unit_identity": "unit-a",
        "analysis_fingerprint": "fp",
        "implementation": {},
        "source_identities": [source],
        "path": str(path),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
    }
    result = _reduce([reference], sources=[source])
    assert len(result["sources"]) == 1
    assert result["sources"][0]["source_id"] == source["source_id"]
    assert len(result["native_scope_measurements"]) == 1


def test_explicit_history_must_match_the_frozen_selected_revision():
    fixture = _fixture()
    selected = fixture["selected_history"][0]
    altered = json.loads(json.dumps(selected))
    altered["revision_id"] = "revision-not-selected"
    receipt = _receipt(
        "unit-a",
        "source-a",
        [{"observation_id": "frame-a", "duration_ns": 100}],
        selected_history=[altered],
    )
    with pytest.raises(native_unit.NativeUnitRejected):
        _reduce([receipt], selected_history=[selected])
