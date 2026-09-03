from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Mapping


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CANDIDATES = ROOT / "evaluation" / "public_candidates_v1.json"
DEFAULT_OUTPUT = ROOT / "evaluation" / "golden_v1.json"


def build_case(candidate: Mapping[str, Any], index: int) -> Dict[str, Any]:
    projection = dict(candidate["synthetic_frame_projection"])
    context = dict(projection.pop("cause_context_json_1", {}) or {})
    duration = float(projection["function_cost"])
    impact = float(projection["codrax_impact_ms_1"])
    baseline_duration = max(8.0, round(duration - impact, 2))
    category = str(candidate["canonical_categories"][0])
    frame = {
        "trace_path_id": "synthetic-target-%03d" % index,
        "function_name": "frame-%04d" % index,
        "matched_trace_path_id": "synthetic-base-%03d" % index,
        "matched_function_name": "base-frame-%04d" % index,
        "app_name": "synthetic-app-%03d" % index,
        "test_scene_name": "synthetic-scene-%03d" % index,
        "atom_scene_operation": "synthetic-operation-%03d" % index,
        "matched_function_cost": baseline_duration,
        "matched_status": "基线未丢帧" if baseline_duration < 16.67 else "基线丢帧",
        "codrax_cause_1": candidate["title"],
        "root_cause_id_1": candidate["candidate_id"].replace("-", "_"),
        "perfsage_category_1": category,
        "cause_source_1": "rule_confirmed",
        "evidence_1": "%s（影响时长%.1fms）" % (candidate["title"], impact),
        "cause_context_json_1": context,
    }
    frame.update(projection)
    return {
        "case_id": candidate["candidate_id"],
        "title": candidate["title"],
        "case_type": _case_type(candidate),
        "source": candidate["source"],
        "input": {
            "jank_threshold_ms": 16.67,
            "report_context": {
                "target_version": "synthetic-target",
                "baseline_version": "synthetic-baseline",
                "external_validation": True,
                "synthetic_public_evaluation": True,
                "validation_mode": "offline_simulation_only",
                "raw_trace_access": False,
                "device_access": False,
            },
            "frames": [frame],
        },
        "oracle": candidate["oracle"],
        "reported_outcome": candidate["reported_outcome"],
    }


def _case_type(candidate: Mapping[str, Any]) -> str:
    candidate_id = candidate["candidate_id"]
    if candidate_id in {"PUB-EVAL-013", "PUB-EVAL-014"}:
        return "safe_degradation"
    if candidate_id == "PUB-EVAL-012":
        return "tradeoff_boundary"
    return "recommendation"


def build_dataset(candidates_path: Path) -> Dict[str, Any]:
    source = json.loads(candidates_path.read_text(encoding="utf-8"))
    selected = set(source["selection"]["selected_candidate_ids"])
    candidates = [
        item for item in source["candidates"] if item["candidate_id"] in selected
    ]
    return {
        "schema_version": 1,
        "dataset_id": "perfsage-golden-v1",
        "status": "frozen",
        "contains_internal_data": False,
        "answer_isolation": "Only case.input may be sent to the model. oracle, source and reported_outcome are evaluator-only.",
        "cases": [build_case(item, index) for index, item in enumerate(candidates, 1)],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidates", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    dataset = build_dataset(args.candidates)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(dataset, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("%s: %d cases" % (args.output, len(dataset["cases"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
