from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


VALID_STATUSES = {
    "READY_FOR_REVIEW",
    "NEED_MORE_EVIDENCE",
    "NOT_ACTIONABLE",
    "LOW_VALUE",
}


@dataclass
class Metric:
    name: str
    current: float
    unit: str
    baseline: Optional[float] = None
    target: Optional[float] = None
    statistic: str = "p95"

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "Metric":
        return cls(
            name=str(raw.get("name") or raw.get("metric") or ""),
            current=float(raw.get("current", raw.get("value", 0))),
            unit=str(raw.get("unit", "")),
            baseline=_optional_float(raw.get("baseline")),
            target=_optional_float(raw.get("target")),
            statistic=str(raw.get("statistic", "p95")),
        )


@dataclass
class IssueCard:
    issue_id: str
    scenario: str
    build_id: str
    metrics: List[Metric]
    codrax_findings: List[Dict[str, Any]] = field(default_factory=list)
    performance_facts: Dict[str, Any] = field(default_factory=dict)
    critical_path: List[Dict[str, Any]] = field(default_factory=list)
    code_anchors: List[Dict[str, Any]] = field(default_factory=list)
    constraints: List[str] = field(default_factory=list)
    evidence_refs: List[str] = field(default_factory=list)
    device_profile: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "IssueCard":
        metrics_raw = raw.get("metrics")
        if metrics_raw is None and raw.get("symptom"):
            metrics_raw = [raw["symptom"]]
        return cls(
            issue_id=str(raw.get("issue_id", "")),
            scenario=str(raw.get("scenario", "")),
            build_id=str(raw.get("build_id", "")),
            metrics=[Metric.from_dict(item) for item in (metrics_raw or [])],
            codrax_findings=list(raw.get("codrax_findings", [])),
            performance_facts=dict(raw.get("performance_facts", {})),
            critical_path=list(raw.get("critical_path", [])),
            code_anchors=list(raw.get("code_anchors", [])),
            constraints=[str(item) for item in raw.get("constraints", [])],
            evidence_refs=[str(item) for item in raw.get("evidence_refs", [])],
            device_profile=str(raw.get("device_profile", "")),
            metadata=dict(raw.get("metadata", {})),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class OptimizationProposal:
    status: str
    issue_id: str
    problem: Dict[str, Any] = field(default_factory=dict)
    causal_chain: List[Dict[str, Any]] = field(default_factory=list)
    solutions: List[Dict[str, Any]] = field(default_factory=list)
    missing_evidence: List[str] = field(default_factory=list)
    required_queries: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any], issue_id: str = "") -> "OptimizationProposal":
        return cls(
            status=str(raw.get("status", "NEED_MORE_EVIDENCE")),
            issue_id=str(raw.get("issue_id") or issue_id),
            problem=dict(raw.get("problem", {})),
            causal_chain=list(raw.get("causal_chain", [])),
            solutions=list(raw.get("solutions", [])),
            missing_evidence=[str(item) for item in raw.get("missing_evidence", raw.get("missing", []))],
            required_queries=[str(item) for item in raw.get("required_queries", [])],
            warnings=[str(item) for item in raw.get("warnings", [])],
            metadata=dict(raw.get("metadata", {})),
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    return float(value)

