from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Mapping, Protocol, Sequence


QUERY_STATUSES = {"available", "empty", "unsupported", "not_extracted", "error"}
QUERY_OPERATIONS = {"filter", "project", "aggregate", "group_by", "sort", "limit", "traverse", "overlap", "compare"}
QUERY_SIDES = {"target", "baseline"}


@dataclass(frozen=True)
class TraceQuery:
    query_id: str
    frame_key: Mapping[str, str]
    fact_type: str
    operation: str
    parameters: Mapping[str, Any] = field(default_factory=dict)
    side: str = "target"

    def __post_init__(self) -> None:
        if not self.query_id or not self.fact_type:
            raise ValueError("TraceQuery requires query_id and fact_type")
        if self.operation not in QUERY_OPERATIONS:
            raise ValueError("unsupported TraceQuery operation: %s" % self.operation)
        if self.side not in QUERY_SIDES:
            raise ValueError("unsupported TraceQuery side: %s" % self.side)
        serialized = json.dumps(self.parameters, ensure_ascii=False, sort_keys=True, default=str)
        if "eval(" in serialized or "exec(" in serialized:
            raise ValueError("TraceQuery parameters must not contain executable expressions")

    @property
    def fingerprint(self) -> str:
        value = {
            "frame_key": dict(self.frame_key), "fact_type": self.fact_type,
            "operation": self.operation, "parameters": dict(self.parameters),
            "side": self.side,
        }
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TraceQueryResult:
    query_id: str
    status: str
    facts: Sequence[Mapping[str, Any]] = field(default_factory=list)
    error_code: str = ""
    message: str = ""
    coverage: Mapping[str, Any] = field(default_factory=dict)
    source: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in QUERY_STATUSES:
            raise ValueError("unsupported TraceQueryResult status: %s" % self.status)
        if self.status == "available" and not self.facts:
            raise ValueError("available TraceQueryResult requires facts")
        if self.status == "empty" and self.facts:
            raise ValueError("empty TraceQueryResult must not contain facts")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TraceContextProvider(Protocol):
    def capabilities(self) -> Sequence[str]: ...
    def query_batch(self, queries: Sequence[TraceQuery]) -> Sequence[TraceQueryResult]: ...


def execute_deduplicated_batch(
    provider: TraceContextProvider, queries: Sequence[TraceQuery]
) -> List[TraceQueryResult]:
    """Execute one bounded provider round while preserving caller query ids."""
    unique: Dict[str, TraceQuery] = {}
    for query in queries:
        unique.setdefault(query.fingerprint, query)
    requested_ids = {item.query_id for item in unique.values()}
    returned = list(provider.query_batch(list(unique.values())))
    by_id: Dict[str, TraceQueryResult] = {}
    duplicate_ids = set()
    for item in returned:
        if item.query_id not in requested_ids:
            continue
        if item.query_id in by_id:
            duplicate_ids.add(item.query_id)
        by_id[item.query_id] = item
    for query_id in duplicate_ids:
        by_id[query_id] = TraceQueryResult(
            query_id, "error", error_code="duplicate_provider_result"
        )
    by_fingerprint = {
        query.fingerprint: by_id.get(query.query_id)
        for query in unique.values()
    }
    output = []
    for query in queries:
        source = by_fingerprint.get(query.fingerprint)
        if source is None:
            output.append(TraceQueryResult(query.query_id, "error", error_code="missing_provider_result"))
        else:
            output.append(TraceQueryResult(
                query.query_id, source.status, source.facts,
                source.error_code, source.message, source.coverage, source.source,
            ))
    return output
