"""Solution workflow results. References retain the existing evidence/cache protocol."""
from dataclasses import dataclass
from typing import Any, Dict, List, Tuple
from .frame_data import CauseAggregate, FrameAnalysisInput


@dataclass(frozen=True)
class SolutionCandidates:
    analysis: FrameAnalysisInput
    candidates: List[CauseAggregate]
    all_candidates: List[CauseAggregate]
    fallback_candidates: List[CauseAggregate]
    suppressed_candidates: List[Tuple[CauseAggregate, str]]
    trace_feedback: Dict[str, Any]


@dataclass(frozen=True)
class CandidateSources:
    code_context: Dict[str, Any]
    effective_code_roots: List[Any]


@dataclass(frozen=True)
class ModelRefinement:
    raw: Any
    model_errors: List[str]
    model_failure_codes: List[str]
    validation_history: List[List[str]]
    attempt_count: int
    model_solutions: List[Dict[str, Any]]
    model_refined_candidates: List[CauseAggregate]
    failed_model_candidates: List[CauseAggregate]
    model_call_history: List[Dict[str, Any]]
    batch_size: int
    model_concurrency: int
