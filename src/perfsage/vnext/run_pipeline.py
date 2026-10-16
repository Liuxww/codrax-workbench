"""Explicit boundaries for the run pipeline, without copies of Trace facts.

Containers prevent field rebinding. Their dictionaries and lists intentionally
retain the existing mutable evidence protocol; this is not deep immutability.
Only facts needed by later stages cross a boundary. No engine runtime import
or generic workflow registry is needed.
"""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Set, Tuple, TYPE_CHECKING
from perfsage.query_runtime import QueryExecution

if TYPE_CHECKING:
    from perfsage.stage_cache_vnext import StageCache
    from .source_lifecycle import BatchSourceLifecycle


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


class InvestigationExecution(Protocol):
    """Pure root calculation and bounded pool lifetime, not publication."""
    def capacity(self, workers): ...
    def compute_many(self, jobs): ...
    def pairs(self, pairs, constraints, policy): ...


class ParseExecution(Protocol):
    """Submit small parser jobs; pool lifetime belongs to the run owner."""
    def submit(self, function, task): ...


@dataclass(frozen=True)
class RootCalculations:
    """Borrow completed pure calculations; no publication or external budget."""
    observations: List[Dict[str, Any]]
    results: List[Any]
    cache: 'StageCache'
    policy: Dict[str, Any]
    support_source_ids: Set[str]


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
    query_runtime: Optional[QueryExecution] = None
    publication_guard: Callable = nullcontext
    investigation_runtime: Optional[InvestigationExecution] = None
    source_lifecycle: Optional['BatchSourceLifecycle'] = None
    parse_executor: Optional[ParseExecution] = None
    root_calculations: Optional[RootCalculations] = None


@dataclass(frozen=True)
class ParsedSources:
    """Parse each content digest once; preserve ordered aliases and pool retry behavior."""
    budgets: Dict[str, Any]
    max_threads_per_metric: int
    parsed: List[Tuple[Dict[str, Any], Optional[Dict[str, Any]], Dict[str, Any]]]
    metric_authority: Optional[MetricAuthority] = None


class BatchStageCache(Protocol):
    """Only cache probing and ordered batch execution used by shallow preparation."""
    def lookup_many(self, stage, version, inputs, dependencies=()):
        """Return saved results or None in input order, without executing jobs."""

    def run_many(self, stage, version, jobs, dependencies=()):
        """Execute unresolved jobs and retain input order and cache diagnostics."""


@dataclass(frozen=True)
class MetricAuthority:
    metrics: List[Dict[str, Any]]
    jank_config: Dict[str, Any]
    external_frame_resolution: List[Dict[str, Any]]


@dataclass(frozen=True)
class SourceFactInventory:
    sources: List[Dict[str, Any]]
    stage_metrics: List[Dict[str, Any]]
    raw_by_source: Dict[str, Any]
    source_by_id: Dict[str, Any]
    shallow_entries: List[Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]]


@dataclass(frozen=True)
class ShallowQueryJobs:
    """Deferred queries reference existing facts; no Trace materialization in planning."""
    planned_entries: List[Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]],
                                Optional[Dict[str, Any]], Dict[str, Any]]]
    shallow_jobs: List[Tuple[Dict[str, Any], Callable[[], Any]]]
    control_entries: List[Tuple[Dict[str, Any], Dict[str, Any], List[Dict[str, Any]]]]
    control_jobs: List[Tuple[Dict[str, Any], Callable[[], Any]]]
    max_controls: int


@dataclass(frozen=True)
class PreparedFacts:
    """Resolve metric authority, shallow facts, controls and comparison references."""
    contract: Dict[str, Any]
    external_frame_resolution: List[Dict[str, Any]]
    fact_query_cache: StageCache
    fact_query_version: List[Any]
    fence_quality: List[Dict[str, Any]]
    fragment_plan: Dict[str, Any]
    has_baseline: bool
    iterative_config: Dict[str, Any]
    jank_config: Dict[str, Any]
    metrics: List[Dict[str, Any]]
    observations: List[Dict[str, Any]]
    raw_by_source: Dict[str, Any]
    source_by_id: Dict[str, Any]
    sources: List[Dict[str, Any]]
    stage_metrics: List[Dict[str, Any]]


@dataclass(frozen=True)
class DeepEvidence:
    """Select the population and hydrate bounded deep evidence, then enrich IO."""
    deep_ids: Set[str]
    deep_investigation_plan: Dict[str, Any]
    io_conversion: Dict[str, Any]
    population_discovery: Dict[str, Any]
    representative_plan: Dict[str, Any]


@dataclass(frozen=True)
class DeepQueryPlan:
    """Observation references and the profile/reference sets shared by extraction rounds."""
    by_observation: Dict[str, Dict[str, Any]]
    profiles: Dict[str, Set[str]]
    reference_ids: Dict[str, Set[str]]
    population: Set[str]


@dataclass(frozen=True)
class InvestigationResults:
    """Apply shared root rules and optional external explanations to concrete facts."""
    codrax_summary: Dict[str, Any]
    decisions: List[Dict[str, Any]]
    findings: List[Dict[str, Any]]
    investigation_cache: StageCache
    llm_summary: Dict[str, Any]
    optimizations: List[Dict[str, Any]]


@dataclass(frozen=True)
class PopulationValidation:
    """Candidate diagnostics and formally attributed population results."""
    hypothesis_validation: Dict[str, Any]
    validated_signatures: Set[Optional[str]]
    cross_frame_patterns: List[Dict[str, Any]]
    impact_attribution: Dict[str, Any]
    pattern_impact_attribution: Dict[str, Any]


@dataclass(frozen=True)
class GroupedFindings:
    """Complete target groups plus the separately validated subset and coverage."""
    groups: List[Dict[str, Any]]
    formal_groups: List[Dict[str, Any]]
    scope_views: List[Dict[str, Any]]
    grouping_coverage: Dict[str, Any]


@dataclass(frozen=True)
class RunAssessment:
    """Completeness of imported inputs and resolved metrics, independent of causes."""
    run_status: str
    acceptance_status: str
    observed_count: int
    unresolved_metrics: int
    unresolved_fences: int


@dataclass(frozen=True)
class ValidatedAnalysis:
    """Validate population coverage and construct the unchanged analysis contract."""
    result: Dict[str, Any]
    groups: List[Dict[str, Any]]


@dataclass(frozen=True)
class ContinuedEvidence:
    """Frontier query receipt; Trace facts and cache resources stay in their stage."""
    started: float
    observations: List[Dict[str, Any]]
    stage_metrics: List[Dict[str, Any]]


