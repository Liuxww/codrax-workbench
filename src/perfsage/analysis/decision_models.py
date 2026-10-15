"""State strategy boundary models, borrowing the existing evidence dictionaries."""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Tuple


@dataclass(frozen=True)
class StateEvidence:
    observation: Dict[str, Any]
    result: Dict[str, Any]
    states: Dict[str, Any]
    comparison: Dict[str, Any]
    resource_delta: Dict[str, Any]
    duration: int
    unknown: int
    constraints: Dict[str, Any]
    policy: Dict[str, Any]


@dataclass(frozen=True)
class StateDecision:
    mechanism: str
    status: str
    reason: str
    selected_function: Optional[Dict[str, Any]] = None
    other_function_details: List[Dict[str, Any]] = field(default_factory=list)
    supply: Optional[Dict[str, Any]] = None
    wait_detail: Optional[Dict[str, Any]] = None
    io_detail: Optional[Dict[str, Any]] = None
    sleep_detail: Optional[Dict[str, Any]] = None
    candidate_impact_ns: int = 0
    priority_detail: Optional[Dict[str, Any]] = None
    running_clue: Optional[Dict[str, Any]] = None
    running_mechanism: Optional[Dict[str, Any]] = None


class StateAnalyzer(Protocol):
    def __call__(self, evidence: StateEvidence, initial: StateDecision) -> StateDecision: ...


class ObservationAnalyzer(Protocol):
    """The sole capability needed to recurse into an attributed blocker."""

    def __call__(self, observation: Dict[str, Any], facts: Dict[str, Any],
                 constraints: Optional[Dict[str, Any]] = None,
                 policy: Optional[Dict[str, Any]] = None) -> Tuple[List[Dict[str, Any]],
                     List[Dict[str, Any]], Optional[Dict[str, Any]]]: ...


@dataclass(frozen=True)
class BlockerEvidence:
    result: Dict[str, Any]
    states: Dict[str, Any]
    cause: Optional[Dict[str, Any]]
    function_counts: Optional[Tuple[int, int]] = None


@dataclass(frozen=True)
class BlockerClassification:
    cause: Optional[Dict[str, Any]]
    reason: str
    priority_comparison: Dict[str, Any]


@dataclass(frozen=True)
class IOAllocation:
    """One batch of normalized events and its mutable accounting buckets."""

    by_file: Dict[str, Dict[str, Any]]
    interval_members: Dict[Tuple[int, int], List[Dict[str, Any]]]


@dataclass(frozen=True)
class FunctionLoadCandidates:
    leaves: List[Dict[str, Any]]
    candidates: List[Dict[str, Any]]
    native_selection: Optional[Any] = None
