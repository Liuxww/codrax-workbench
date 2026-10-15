"""Narrow window-analysis boundaries; root rules live in the shared analysis layer.

Trace arrays and frame dictionaries cross boundaries by reference. A selection's
frame decision retains the existing mutations when a supported candidate is
ranked first. Containers are not a claim of deep immutability.
"""
from dataclasses import dataclass,field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Tuple


def overlap_ns(left, right, start, end):
    return max(0, min(right, end) - max(left, start))


@dataclass(frozen=True)
class IntervalChartPlan:
    beginning: int
    start_ns: int
    end_ns: int
    main_tid: Optional[int]
    render_tid: Optional[int]
    fence_tid: Optional[int]
    tids: List[int]
    queries: List[Dict[str, Any]]


@dataclass
class TraceBounds:
    trace_first: Optional[int]
    trace_last: Optional[int]
    physical_checked: bool = False


@dataclass(frozen=True)
class WindowTrace:
    path: Path
    source: Dict[str, Any]
    raw: Dict[str, Any]
    policy: Dict[str, Any]
    bounds: TraceBounds


@dataclass(frozen=True)
class WindowRequest:
    window: Dict[str, Any]
    kind: str
    backend: str
    frame_platform: str
    start_ns: int
    end_ns: int
    refresh_hz: Any
    constraints: Dict[str, Any]
    fence_gap_ms: Any = None


class TraceLoader(Protocol):
    def __call__(self, path, config) -> WindowTrace:
        """Load one Trace for all its windows, preserving parse cache semantics."""


class TraceBoundsReader(Protocol):
    def __call__(self, path) -> Tuple[Optional[int], Optional[int]]:
        """Read physical event bounds when decoded timestamps cannot cover a window."""


class FrameAnalyzer(Protocol):
    def __call__(self, observation, result, *, policy) -> Tuple[
            List[Dict[str, Any]], List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Return shared hypotheses, decisions and an optional optimization."""


class FrameChartProjector(Protocol):
    def __call__(self, observation, hypothesis) -> Optional[Dict[str, Any]]:
        """Project supported facts into a chart without selecting a root cause."""


@dataclass(frozen=True)
class WindowSelection:
    analysis_interval: Optional[Dict[str, Any]]
    bounds: List[Tuple[int, int]]
    candidates: List[Dict[str, Any]]
    fence_markers: List[Dict[str, Any]]
    frame_decision: Optional[Dict[str, Any]]
    frame_ids: List[str]
    frames: List[Dict[str, Any]]
    lookback_ns: int
    ownership_frames: List[Dict[str, Any]]
    present_signals: List[Dict[str, Any]]
    queries: List[Dict[str, Any]]
    submission_sequence: Optional[Dict[str, Any]]
    swaps: Optional[Dict[str, Any]]
    truncated: bool
    application_selection: Optional[Dict[str, Any]] = None


@dataclass(frozen=True)
class AnalyzedCandidates:
    details: List[Dict[str, Any]]
    unresolved_diagnostics: List[Dict[str, Any]]
    related_details: List[Dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class RankedCandidates:
    details: List[Dict[str, Any]]
    frame_ids: List[str]
    thread_interaction: Optional[Dict[str, Any]]


@dataclass(frozen=True)
class IntervalEvidence:
    explanation_diagnostics: List[Dict[str, Any]]
    explanations: List[Dict[str, Any]]
    gap_analysis: Optional[Dict[str, Any]]
    in_window_count: int
    interval_trace_evidence: Optional[Dict[str, Any]]
    interval_work: List[Dict[str, Any]]
    preceding_count: int


@dataclass(frozen=True)
class WindowExperience:
    draw_sequence: Optional[Dict[str, Any]]
    experience: Optional[Dict[str, Any]]
