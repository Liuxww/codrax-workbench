"""Presentation stage results; no analysis, backend or storage dependencies.

These containers borrow the projected lists. Frozen attributes do not imply
deep immutability and do not require copying Trace evidence between stages.
"""
from dataclasses import dataclass
from typing import Any, Dict, List, Protocol, Sequence, Set


class FrameExplanationSource(Protocol):
    """Supply supplementary conclusions from the shared analysis policy."""

    def __call__(self, findings: Sequence[Dict[str, Any]], *,
                 eligible_ids: Set[str], audit_out: Dict[str, Any]) -> Dict[str, Any]: ...


@dataclass(frozen=True)
class ReportTotals:
    target: float
    baseline: float
    impact: float
    group_count: int


@dataclass(frozen=True)
class GroupCases:
    issues: List[Dict[str, Any]]
    progressive: List[Dict[str, Any]]
    applications: Dict[str, List[float]]


@dataclass(frozen=True)
class FrameCauseSummary:
    core: List[Dict[str, Any]]
    distribution: List[Dict[str, Any]]


@dataclass(frozen=True)
class ReportAccounting:
    application_distribution: List[Dict[str, Any]]
    explained_jank: float
    global_attribution: Dict[str, Any]
    validation_by_application: Dict[str, Any]
