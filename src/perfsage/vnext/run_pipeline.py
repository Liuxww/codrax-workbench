"""Console task identity and native-result publication boundaries."""
from __future__ import annotations
from dataclasses import dataclass,field
from functools import wraps
from contextlib import nullcontext
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any, Callable, ContextManager, Dict, List, Optional, Protocol, TYPE_CHECKING
if TYPE_CHECKING:
    from .source_lifecycle import BatchSourceLifecycle
    from .operation_forecast import OperationForecast


class RunCatalog(Protocol):
    """Only the catalog operations used by the run stages, without SQLite APIs."""

    def stage(self, run_id, stage, status, artifact=None, error=None, elapsed_ms=None):
        """Record an execution stage durably."""

    def annotate_history(self, run_id, groups, selected_run_ids=None):
        """Attach the requested historical evidence to groups."""

    def save_groups(self, run_id, groups):
        """Persist completed groups for subsequent history queries."""

    def selected_problem_revisions(self, selected_run_ids):
        """Read only explicitly selected historical records for native comparison."""

    def review_problem(self, request_id, revision_id, dataset_id, context, status, payload):
        """Commit a native review under revision/idempotency storage guards."""


class ComputeAdmission(Protocol):
    capacity: int

    def acquire(self, required: int, check: Callable) -> ContextManager[int]:
        """Borrow the full compute width for an already-ready stage."""

    def reserve_input(self, required: int, check: Callable) -> ContextManager[int]:
        """Try to account for prepared input bytes before allocating the buffer."""



def summary_worker(worker, slots):
    """Hold shared capacity only while executing one item, never while joining a batch."""
    if slots is None:
        return worker

    @wraps(worker)
    def admitted(*args, **kwargs):
        with slots:
            return worker(*args, **kwargs)
    return admitted


@dataclass(frozen=True)
class SummaryResources:
    """One run's concurrency limits and acquisition owners across report platforms."""
    source_locks: Dict[str, Lock]
    query_slots: BoundedSemaphore
    statistics_slots: BoundedSemaphore
    prose_slots: BoundedSemaphore


@dataclass(frozen=True)
class AnalysisContext:
    """Run identity, imported configuration snapshot and orchestration resources."""
    run: Path
    manifest: Dict[str, Any]
    config: Dict[str, Any]
    workers: int
    backend: str
    analysis_fingerprint: str
    catalog: RunCatalog
    started: float
    publication_guard: Callable = nullcontext
    source_lifecycle: Optional['BatchSourceLifecycle'] = None
    summary_model: Optional[Dict[str, Any]] = field(default=None,repr=False,compare=False)
    summary_observer: Optional[Callable] = field(default=None,repr=False,compare=False)
    compute_admission: Optional[ComputeAdmission] = field(default=None,repr=False,compare=False)

    report_platform: Optional[str] = None
    operation_forecast: Optional['OperationForecast'] = field(default=None,repr=False,compare=False)
    summary_resources: Optional[SummaryResources] = field(default=None,repr=False,compare=False)
    resumed_summary: Optional[dict] = None

    def execution_input(self):
        """Borrow frozen input and execution resources, without exposing Catalog."""
        return NativeRun(self.run,self.manifest,self.workers,self.analysis_fingerprint,
                         self.started,self.publication_guard,self.source_lifecycle,self.compute_admission)


def summary_directory(context):
    platform=getattr(context,'report_platform',None)
    return context.run/'platforms'/platform if platform else context.run


@dataclass(frozen=True)
class NativeRun:
    """Native scheduling input; no history repository or report publisher."""
    run: Path
    manifest: Dict[str, Any]
    workers: int
    analysis_fingerprint: str
    started: float
    publication_guard: Callable = nullcontext
    source_lifecycle: Optional['BatchSourceLifecycle'] = None
    compute_admission: Optional[ComputeAdmission] = None

    @property
    def config(self):
        return self.manifest['config']



@dataclass(frozen=True)
class ValidatedAnalysis:
    """Validate population coverage and construct the unchanged analysis contract."""
    result: Dict[str, Any]
    groups: List[Dict[str, Any]]

