from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Union


CODRAX_ROOT_CAUSE_SCHEMA_VERSION = 2
CODRAX_ARTIFACT_SCHEMA_VERSION = 1

VALID_ROOT_CAUSE_CATEGORIES = {
    "io_blocking",
    "lock_contention",
    "synchronous_binder",
    "priority_inversion",
    "gc_long_pause",
    "cpu_scheduling_delay",
    "phase_high_load",
    "jit_compilation",
    "shader_compilation",
    "sleep_blocking",
    "compute_supply_shortage",
}

THREAD_CATEGORIES = {
    "io_blocking",
    "synchronous_binder",
    "priority_inversion",
    "cpu_scheduling_delay",
    "jit_compilation",
    "shader_compilation",
    "sleep_blocking",
}


class CodraxContractError(ValueError):
    """Raised when a Codrax artifact violates the supported wire contract."""


@dataclass(frozen=True)
class CodraxRootCause:
    rank: int
    category: str
    impact_seconds: float
    summary: str
    evidence: List[str]
    thread_name: str = ""
    resource_name: str = ""
    phase_name: str = ""

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        return {key: value for key, value in result.items() if value not in ("", None)}


@dataclass(frozen=True)
class CodraxRootCauseArtifact:
    status: str
    root_causes: List[CodraxRootCause]
    reason_code: str = ""
    delivery: str = "guaranteed"

    @property
    def available(self) -> bool:
        return self.status == "available"

    def to_frame_fields(
        self,
        *,
        max_legacy_causes: int = 3,
        evidence_separator: str = "；",
    ) -> Dict[str, Any]:
        """Project the dynamic Codrax result into one frame DataFrame row.

        The complete dynamic result is always retained. The numbered columns
        are compatibility projections only and must not be treated as lossless.
        """
        report = {
            "schema_version": CODRAX_ROOT_CAUSE_SCHEMA_VERSION,
            "root_causes": [cause.to_dict() for cause in self.root_causes],
        }
        fields: Dict[str, Any] = {
            "codrax_root_cause_status": self.status,
            "codrax_root_cause_reason_code": self.reason_code,
            "codrax_root_causes_json": json.dumps(report, ensure_ascii=False),
            "codrax_root_cause_count": len(self.root_causes),
        }
        for index in range(1, max_legacy_causes + 1):
            if index <= len(self.root_causes):
                cause = self.root_causes[index - 1]
                fields[f"codrax_cause_{index}"] = cause.summary
                fields[f"evidence_{index}"] = evidence_separator.join(cause.evidence)
                fields[f"codrax_impact_ms_{index}"] = cause.impact_seconds * 1000.0
                fields[f"codrax_category_{index}"] = cause.category
            else:
                fields[f"codrax_cause_{index}"] = ""
                fields[f"evidence_{index}"] = ""
                fields[f"codrax_impact_ms_{index}"] = None
                fields[f"codrax_category_{index}"] = ""
        return fields


def load_codrax_root_causes(
    source: Union[str, Path, Mapping[str, Any]],
) -> CodraxRootCauseArtifact:
    """Load a guaranteed envelope or a legacy optional bare v2 sidecar."""
    raw = _load_json_object(source)
    if "artifact_schema_version" in raw or "status" in raw:
        return _parse_envelope(raw)
    report = _parse_report(raw)
    return CodraxRootCauseArtifact(
        status="available",
        root_causes=report,
        delivery="optional_sidecar",
    )


def _load_json_object(source: Union[str, Path, Mapping[str, Any]]) -> Dict[str, Any]:
    if isinstance(source, Mapping):
        return dict(source)
    if isinstance(source, Path):
        raw = json.loads(source.read_text(encoding="utf-8"))
    elif isinstance(source, str):
        candidate = source.strip()
        if candidate.startswith("{"):
            raw = json.loads(candidate)
        else:
            raw = json.loads(Path(source).read_text(encoding="utf-8"))
    else:
        raise TypeError("Codrax artifact must be a mapping, JSON string, or file path")
    if not isinstance(raw, dict):
        raise CodraxContractError("Codrax artifact must be a JSON object")
    return raw


def _parse_envelope(raw: Mapping[str, Any]) -> CodraxRootCauseArtifact:
    version = raw.get("artifact_schema_version")
    if version != CODRAX_ARTIFACT_SCHEMA_VERSION:
        raise CodraxContractError(
            "unsupported Codrax artifact_schema_version=%r, expected %d"
            % (version, CODRAX_ARTIFACT_SCHEMA_VERSION)
        )
    status = raw.get("status")
    if status == "available":
        report = raw.get("trace_root_causes")
        if not isinstance(report, Mapping):
            raise CodraxContractError(
                "available Codrax artifact requires trace_root_causes"
            )
        return CodraxRootCauseArtifact(status=status, root_causes=_parse_report(report))
    if status == "unavailable":
        reason = str(raw.get("reason_code") or "").strip()
        if not reason:
            raise CodraxContractError(
                "unavailable Codrax artifact requires reason_code"
            )
        if raw.get("trace_root_causes") is not None:
            raise CodraxContractError(
                "unavailable Codrax artifact must not contain trace_root_causes"
            )
        return CodraxRootCauseArtifact(
            status=status,
            root_causes=[],
            reason_code=reason,
        )
    raise CodraxContractError("Codrax artifact status must be available or unavailable")


def _parse_report(raw: Mapping[str, Any]) -> List[CodraxRootCause]:
    version = raw.get("schema_version")
    if version != CODRAX_ROOT_CAUSE_SCHEMA_VERSION:
        raise CodraxContractError(
            "unsupported Codrax schema_version=%r, expected %d"
            % (version, CODRAX_ROOT_CAUSE_SCHEMA_VERSION)
        )
    roots = raw.get("root_causes")
    if not isinstance(roots, list):
        raise CodraxContractError("Codrax root_causes must be an array")
    parsed = [_parse_cause(item, index) for index, item in enumerate(roots, start=1)]
    summaries = [item.summary for item in parsed]
    if len(summaries) != len(set(summaries)):
        raise CodraxContractError("Codrax root_causes contains duplicate summaries")
    return parsed


def _parse_cause(raw: Any, expected_rank: int) -> CodraxRootCause:
    if not isinstance(raw, Mapping):
        raise CodraxContractError("root_causes[%d] must be an object" % (expected_rank - 1))
    rank = raw.get("rank")
    if rank != expected_rank:
        raise CodraxContractError(
            "root cause rank=%r, expected contiguous rank %d" % (rank, expected_rank)
        )
    category = str(raw.get("category") or "").strip()
    if not category or len(category) > 80 or re.search(r"[\x00-\x1f\x7f]", category):
        raise CodraxContractError("invalid Codrax root cause category %r" % category)
    thread_name = str(raw.get("thread_name") or "").strip()
    resource_name = str(raw.get("resource_name") or "").strip()
    phase_name = str(raw.get("phase_name") or "").strip()
    if category in THREAD_CATEGORIES and not thread_name:
        raise CodraxContractError("category %s requires thread_name" % category)
    if category == "lock_contention" and not resource_name:
        raise CodraxContractError("lock_contention requires resource_name")
    if category == "phase_high_load" and not phase_name:
        raise CodraxContractError("phase_high_load requires phase_name")
    try:
        impact = float(raw.get("impact_seconds"))
    except (TypeError, ValueError):
        raise CodraxContractError("impact_seconds must be a number")
    if not math.isfinite(impact) or impact <= 0:
        raise CodraxContractError("impact_seconds must be finite and positive")
    summary = str(raw.get("summary") or "").strip()
    if not summary:
        raise CodraxContractError("root cause summary is required")
    evidence_raw = raw.get("evidence")
    if not isinstance(evidence_raw, list) or not 1 <= len(evidence_raw) <= 4:
        raise CodraxContractError("root cause evidence must contain 1 to 4 entries")
    evidence = [str(item).strip() for item in evidence_raw]
    if any(not item or len(item) > 240 for item in evidence):
        raise CodraxContractError("each evidence entry must contain 1 to 240 characters")
    return CodraxRootCause(
        rank=rank,
        category=category,
        impact_seconds=impact,
        summary=summary,
        evidence=evidence,
        thread_name=thread_name,
        resource_name=resource_name,
        phase_name=phase_name,
    )
