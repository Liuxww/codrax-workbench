"""Stage results for operation-first case analysis; evidence remains by reference."""
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Set


@dataclass(frozen=True)
class CasePreparation:
    context: Dict[str, Any]
    prepared: Dict[str, Any]
    history_token: Any
    selection: Dict[str, Any]
    source: str
    selected_keys: Set[str]
    deferred_keys: Set[str]
    statistics_backend: Dict[str, Any]


@dataclass(frozen=True)
class CasePopulation:
    scan: Dict[str, Any]
    resource_audit: List[Dict[str, Any]]
    statistics: Dict[str, Any]
    statistics_events: List[Dict[str, Any]]
    hypotheses: List[Dict[str, Any]]


@dataclass(frozen=True)
class CaseInvestigation:
    problems: List[Dict[str, Any]]
    traces: List[Dict[str, Any]]
    investigations: List[Dict[str, Any]]
    measured_cache: Dict[Any, Any]
    explain_wait: Callable[[Dict[str, Any]], Dict[str, Any]]


@dataclass(frozen=True)
class CaseResolution:
    resolved: Dict[str, Any]
    deferred_features: List[Dict[str, Any]]
