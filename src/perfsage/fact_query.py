"""Narrow contracts for shared Trace queries and composable evidence collectors.

These containers hold references to the existing fact model. They neither copy
Trace arrays nor establish a second interpretation of scheduler evidence.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Protocol, Sequence, Tuple


class IntervalQuery(Protocol):
    def query(self, windows: Sequence[Tuple[int, int]], backend: str) -> Any:
        """Return state durations for the requested windows, in their order."""


class FactsQuery(Protocol):
    def __call__(self, raw: Dict[str, Any], queries: Sequence[Dict[str, Any]],
                 backend: str) -> List[Dict[str, Any]]:
        """Query shared facts without changing request order or scope semantics."""


class CompactFactsReader(Protocol):
    def __call__(self, raw: Dict[str, Any], windows: Sequence[Sequence[int]]) -> Dict[str, Any]: ...


class WakeupGraphQuery(Protocol):
    def __call__(self, raw: Dict[str, Any], thread_id: int, start_ns: int, end_ns: int,
                 *, max_depth: int, max_nodes: int, prior: Dict[str, Any],
                 backend: str, operators: Dict[str, IntervalQuery]) -> Dict[str, Any]: ...


@dataclass(frozen=True)
class HydrationPlan:
    coverage: Sequence[Sequence[int]]
    cached_facts: Any = None
    reuse: bool = False


@dataclass(frozen=True)
class FunctionWindowBatch:
    selected: Dict[int, List[int]]
    keys: List[Tuple[int, int]]
    windows: List[Tuple[int, int]]


@dataclass(frozen=True)
class CompetitorWindows:
    locals: List[int]
    windows: List[Tuple[int, int]]
    runnable_windows: List[Tuple[int, int]]
    runnable_owners: List[int]


@dataclass(frozen=True)
class WakeupGraphRequest:
    thread_id: int
    start_ns: int
    end_ns: int
    max_depth: int
    max_nodes: int
    prior: Dict[str, Any]


@dataclass(frozen=True)
class QueryRuntime:
    raw: Dict[str, Any]
    queries: Sequence[Dict[str, Any]]
    backend: str
    state_operators: Dict[str, IntervalQuery]
    state_operator: Callable[[str], IntervalQuery]
    fact_index: Any = None


@dataclass(frozen=True)
class ThreadMeasurements:
    tid: str
    items: List[Any]
    totals: Any
    functions: List[Dict[str, Any]]
    selected: Dict[int, List[int]]
    values: Dict[Any, Any]
    competing_by_local: Dict[int, List[Dict[str, Any]]]
    runnable_competing_by_local: Dict[int, Dict[int, Dict[str, Any]]]
    native_batch: Any = None


@dataclass(frozen=True)
class EvidencePolicy:
    profile: Any
    need_wakeup: bool
    need_supply: bool
    need_priority: bool
    need_kernel: bool
    need_filemap: bool
    need_binder: bool
    need_interrupts: bool
    need_idle: bool

    @classmethod
    def for_query(cls, query):
        deep = query.get('analysis_depth', 'deep') == 'deep'
        profile = query.get('investigation_profile', 'all') if deep else 'shallow'
        requested=query.get('investigation_profiles') if deep else None
        if requested is not None:
            if (not isinstance(requested,(list,tuple)) or not requested or
                    any(item not in ('all','running','runnable','sleep','d','io') for item in requested)):
                raise ValueError('invalid investigation profiles')
        profiles=set(requested) if requested is not None else {profile}
        def needs(*states):return bool(profiles.intersection(('all',)+states))
        return cls(profile, needs('sleep'), needs('running','runnable'),
                   needs('runnable','sleep'), needs('d','io'), needs('io'),
                   needs('sleep'), needs('running'), needs('runnable'))


@dataclass(frozen=True)
class QueryWindow:
    runtime: QueryRuntime
    thread: ThreadMeasurements
    local: int
    position: int
    start_ns: int
    end_ns: int
    policy: EvidencePolicy

    @property
    def query(self) -> Dict[str, Any]:
        return self.runtime.queries[self.position]


@dataclass
class CollectedEvidence:
    functions: List[Dict[str, Any]]
    sleep_analysis: Dict[str, Any] = field(default_factory=dict)
    wakeup_source_graph: Dict[str, Any] = field(default_factory=dict)
    resource_context: Dict[str, Any] = field(default_factory=dict)
    kernel_wait_context: Dict[str, Any] = field(default_factory=dict)
    binder_context: Dict[str, Any] = field(default_factory=dict)
    thread_identity: Dict[str, Any] = field(default_factory=dict)
    additional: Dict[str, Any] = field(default_factory=dict)


class EvidenceCollector(Protocol):
    def __call__(self, window: QueryWindow, evidence: CollectedEvidence) -> None:
        """Populate one evidence family; preserve facts collected before it."""
