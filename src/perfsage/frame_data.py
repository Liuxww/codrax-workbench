from __future__ import annotations

import math
import re
import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


DEFAULT_JANK_THRESHOLD_MS = 16.67
ROOT_CAUSE_SLOTS = 3

_IMPACT_SUFFIX = re.compile(
    r"[（(]\s*影响时(?:长|差)\s*[:：]?\s*([0-9]+(?:\.[0-9]+)?)\s*ms\s*[）)]\s*$",
    re.IGNORECASE,
)

_COLUMN_ALIASES = {
    "matched_function_name": ("matched_fucntion_name",),
    "function_cost": ("fucntion_cost",),
    "matched_function_cost": ("matched_fucntion_cost",),
}


class FrameDataError(ValueError):
    """Raised when the frame table cannot satisfy the PerfSage contract."""


@dataclass(frozen=True)
class EffectiveCause:
    rank: int
    name: str
    category: str
    evidence: str
    impact_ms: Optional[float]
    source: str
    actionable: bool


@dataclass(frozen=True)
class FrameRecord:
    frame_key: str
    trace_path_id: str
    function_name: str
    matched_trace_path_id: str
    matched_function_name: str
    app_name: str
    test_scene_name: str
    atom_scene_operation: str
    function_cost_ms: float
    matched_function_cost_ms: Optional[float]
    matched_status: str
    causes: List[EffectiveCause] = field(default_factory=list)
    trace_url: str = ""
    base_trace_url: str = ""


@dataclass(frozen=True)
class CauseAggregate:
    aggregate_id: str
    cause_name: str
    category: str
    sources: List[str]
    scope_level: str
    scope_key: str
    affected_frames: int
    affected_apps: int
    affected_tests: int
    affected_atoms: int
    total_attributed_ms: Optional[float]
    max_frame_impact_ms: Optional[float]
    sample_frame_keys: List[str]
    sample_evidence: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FrameAnalysisInput:
    jank_threshold_ms: float
    frame_count: int
    matched_frame_count: int
    unmatched_frame_count: int
    frames: List[FrameRecord]
    cause_aggregates: List[CauseAggregate]
    warnings: List[str]

    def to_dict(self, include_frames: bool = False) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "jank_threshold_ms": self.jank_threshold_ms,
            "frame_count": self.frame_count,
            "matched_frame_count": self.matched_frame_count,
            "unmatched_frame_count": self.unmatched_frame_count,
            "cause_aggregates": [item.to_dict() for item in self.cause_aggregates],
            "warnings": list(self.warnings),
        }
        if include_frames:
            result["frames"] = [asdict(item) for item in self.frames]
        return result


class FrameDataAdapter:
    """Normalize the internal frame DataFrame without depending on pandas."""

    def __init__(self, jank_threshold_ms: float = DEFAULT_JANK_THRESHOLD_MS):
        if not math.isfinite(jank_threshold_ms) or jank_threshold_ms <= 0:
            raise FrameDataError("jank_threshold_ms must be finite and positive")
        self.jank_threshold_ms = float(jank_threshold_ms)

    def build(self, frame_data: Any) -> FrameAnalysisInput:
        rows = _records(frame_data)
        frames = [self._normalize_row(row, index) for index, row in enumerate(rows)]
        warnings: List[str] = []
        if any(
            cause.source == "unknown" for frame in frames for cause in frame.causes
        ):
            warnings.append(
                "部分根因缺少cause_source，已按unknown接入；生产数据应提供rule_confirmed、"
                "codrax_validated或oss_fallback"
            )
        if any(
            cause.actionable and cause.impact_ms is None
            for frame in frames
            for cause in frame.causes
        ):
            warnings.append("部分正式根因缺少impact_ms，不能参与收益时长估算")
        aggregates = aggregate_causes(frames)
        return FrameAnalysisInput(
            jank_threshold_ms=self.jank_threshold_ms,
            frame_count=len(frames),
            matched_frame_count=sum(
                1 for frame in frames if frame.matched_status != "未匹配"
            ),
            unmatched_frame_count=sum(
                1 for frame in frames if frame.matched_status == "未匹配"
            ),
            frames=frames,
            cause_aggregates=aggregates,
            warnings=warnings,
        )

    def _normalize_row(self, raw: Mapping[str, Any], index: int) -> FrameRecord:
        row = _with_aliases(raw)
        trace_id = _text(row.get("trace_path_id"))
        function_name = _text(row.get("function_name"))
        if not trace_id or not function_name:
            raise FrameDataError(
                "row %d requires trace_path_id and function_name" % index
            )
        function_cost = _required_float(row.get("function_cost"), "function_cost", index)
        causes = [
            cause
            for rank in range(1, ROOT_CAUSE_SLOTS + 1)
            for cause in [self._cause(row, rank)]
            if cause is not None
        ]
        return FrameRecord(
            frame_key=trace_id + "::" + function_name,
            trace_path_id=trace_id,
            function_name=function_name,
            matched_trace_path_id=_text(row.get("matched_trace_path_id")),
            matched_function_name=_text(row.get("matched_function_name")),
            app_name=_text(row.get("app_name")) or "未知应用",
            test_scene_name=_text(row.get("test_scene_name")) or "未知测试用例",
            atom_scene_operation=_text(row.get("atom_scene_operation")) or "未知原子操作",
            function_cost_ms=function_cost,
            matched_function_cost_ms=_optional_float(row.get("matched_function_cost")),
            matched_status=_text(row.get("matched_status")) or "未匹配",
            causes=causes,
            trace_url=_text(row.get("trace_url")),
            base_trace_url=_text(row.get("base_trace_url")),
        )

    def _cause(self, row: Mapping[str, Any], rank: int) -> Optional[EffectiveCause]:
        name = _text(row.get("codrax_cause_%d" % rank))
        source = _text(row.get("cause_source_%d" % rank))
        if not name and source == "oss_fallback":
            name = _text(row.get("oss_cause_%d" % rank))
        if not name:
            return None
        evidence = _text(row.get("evidence_%d" % rank))
        impact = _optional_float(row.get("codrax_impact_ms_%d" % rank))
        if impact is None:
            impact = parse_impact_ms(evidence)
        category = _text(row.get("codrax_category_%d" % rank)) or "unmapped"
        source = source or "unknown"
        return EffectiveCause(
            rank=rank,
            name=name,
            category=category,
            evidence=evidence,
            impact_ms=impact,
            source=source,
            actionable=source != "oss_fallback",
        )


def aggregate_causes(frames: Sequence[FrameRecord]) -> List[CauseAggregate]:
    groups: Dict[tuple, List[tuple]] = {}
    for frame in frames:
        seen = set()
        for cause in frame.causes:
            if not cause.actionable:
                continue
            key = (cause.name, cause.category)
            if key in seen:
                continue
            seen.add(key)
            groups.setdefault(key, []).append((frame, cause))

    result = []
    for (name, category), members in groups.items():
        member_frames = [item[0] for item in members]
        member_causes = [item[1] for item in members]
        scope_level, scope_key = _scope(member_frames)
        impacts = [
            cause.impact_ms for cause in member_causes if cause.impact_ms is not None
        ]
        evidence = []
        for cause in member_causes:
            if cause.evidence and cause.evidence not in evidence:
                evidence.append(cause.evidence)
            if len(evidence) == 3:
                break
        result.append(
            CauseAggregate(
                aggregate_id=_aggregate_id(name, category),
                cause_name=name,
                category=category,
                sources=sorted({cause.source for cause in member_causes}),
                scope_level=scope_level,
                scope_key=scope_key,
                affected_frames=len(member_frames),
                affected_apps=len({item.app_name for item in member_frames}),
                affected_tests=len(
                    {(item.app_name, item.test_scene_name) for item in member_frames}
                ),
                affected_atoms=len(
                    {
                        (item.app_name, item.test_scene_name, item.atom_scene_operation)
                        for item in member_frames
                    }
                ),
                total_attributed_ms=sum(impacts) if impacts else None,
                max_frame_impact_ms=max(impacts) if impacts else None,
                sample_frame_keys=[item.frame_key for item in member_frames[:3]],
                sample_evidence=evidence,
            )
        )
    return sorted(
        result,
        key=lambda item: (
            -item.affected_frames,
            -(item.total_attributed_ms or 0),
            item.cause_name,
        ),
    )


def _aggregate_id(name: str, category: str) -> str:
    raw = (name + "\x1f" + category).encode("utf-8")
    return "cause-" + hashlib.sha1(raw).hexdigest()[:12]


def parse_impact_ms(evidence: str) -> Optional[float]:
    match = _IMPACT_SUFFIX.search(evidence or "")
    return float(match.group(1)) if match else None


def _scope(frames: Sequence[FrameRecord]) -> tuple:
    apps = {item.app_name for item in frames}
    tests = {(item.app_name, item.test_scene_name) for item in frames}
    atoms = {
        (item.app_name, item.test_scene_name, item.atom_scene_operation)
        for item in frames
    }
    if len(apps) > 1:
        return "overview", "all"
    app = next(iter(apps))
    if len(tests) > 1:
        return "app", app
    _, test = next(iter(tests))
    if len(atoms) > 1:
        return "test_scene", app + "::" + test
    _, _, atom = next(iter(atoms))
    if len(frames) > 1:
        return "atom_operation", app + "::" + test + "::" + atom
    return "frame", frames[0].frame_key


def _records(frame_data: Any) -> List[Mapping[str, Any]]:
    if hasattr(frame_data, "to_dict"):
        try:
            rows = frame_data.to_dict(orient="records")
        except TypeError:
            rows = None
        if isinstance(rows, list):
            return rows
    if isinstance(frame_data, Iterable) and not isinstance(frame_data, (str, bytes, Mapping)):
        rows = list(frame_data)
        if all(isinstance(row, Mapping) for row in rows):
            return rows
    raise FrameDataError("frame_data must be a pandas DataFrame or iterable of mappings")


def _with_aliases(raw: Mapping[str, Any]) -> Dict[str, Any]:
    row = dict(raw)
    for canonical, aliases in _COLUMN_ALIASES.items():
        if canonical in row:
            continue
        for alias in aliases:
            if alias in row:
                row[canonical] = row[alias]
                break
    return row


def _text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _required_float(value: Any, field_name: str, row_index: int) -> float:
    number = _optional_float(value)
    if number is None or number < 0:
        raise FrameDataError("row %d requires non-negative numeric %s" % (row_index, field_name))
    return number
