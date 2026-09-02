from __future__ import annotations

import json
import math
from importlib import resources
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .config import Settings
from .frame_data import CauseAggregate, FrameAnalysisInput, FrameDataAdapter, FrameRecord
from .model import MockModelClient, ModelClient
from .model import ModelError
from .external_validation import assert_external_frame_is_safe
from .code_workspace import LocalCodeWorkspace
from .case_library import CaseLibrary
from .file_semantics import FileSemanticCatalog


BATCH_SYSTEM_PROMPT = """你是PerfSage，Android系统性能方案专家。输入已经由程序聚合，禁止重新统计或篡改数值。

你的职责是从候选根因中选择最值得推进的问题，并给出普通系统性能工程师可继续细化的方案初稿。

硬性约束：
1. 只能引用candidate_causes中存在的aggregate_id，不得创造根因。
2. rule_confirmed和codrax_validated可作为正式证据；oss_fallback不会出现在候选中。
3. 每个方案必须说明系统机制、修改目标、分步骤改动、风险控制和真机验证。
4. 没有代码上下文时，target只能写模块/线程/调用类型等定位提示，不得编造文件、类、函数或行号。
5. 不得直接声称归因耗时可以100%消除。recovery_ratio只能给0到1的保守区间，且必须位于pattern给出的默认区间内。
6. 精确优先级、线程数、缓存容量、TTL、绑核方案只能写成候选范围与阶梯实验；没有实验依据不得给唯一数值。
7. 必须检查主线程、Binder、锁、生命周期、进程死亡、多用户、一致性、内存、功耗、温升和上下游容量中相关的风险。
8. 最多输出5个方案；相同机制可以合并多个aggregate_id，但不能重复覆盖同一aggregate_id。
9. code_context存在源码命中时，改动步骤必须基于这些片段，并在source_refs中引用真实source_id；不得引用不存在的代码。
10. 只返回JSON对象，不要Markdown。
11. historical_cases只是可复用的工程经验：必须检查适用条件和反例，不得照抄历史收益或宣称已在当前设备验证。
12. 若方案参考了historical_cases，case_refs只能填写输入中真实存在的case_id；没有匹配案例时可以为空。
13. 每个方案只给一个主建议；读写语义、等待机制或代码责任不确定时，可在conditional_alternatives中给最多两个带前提的备选。
14. candidate_causes.context_summary是程序从当前帧数据聚合的上下文。Top文件代表出现次数最多，不代表耗时最大；Top阻塞线程按累计阻塞主线程时长选择；CPU竞争线程最多5个。
15. 默认先从Trace点位和code_context真实源码补齐语义，不要把“继续补充信息”作为主要建议。只有代码不可访问或高风险语义无法确认时才列入missing_code_context。
"""


class SolutionMiningError(ValueError):
    pass


class SolutionMiningWorkflow:
    def __init__(
        self,
        model: ModelClient,
        settings: Optional[Settings] = None,
        *,
        max_candidate_causes: int = 12,
        case_library: Optional[CaseLibrary] = None,
        category_aliases: Optional[Mapping[str, str]] = None,
    ):
        self.model = model
        self.settings = settings or Settings.from_env()
        self.max_candidate_causes = max_candidate_causes
        self.patterns = _load_patterns()
        self.case_library = case_library or CaseLibrary.bundled_public()
        self.file_semantics = FileSemanticCatalog.bundled()
        configured_aliases = category_aliases
        if configured_aliases is None:
            configured_aliases = self.settings.category_aliases
        self.category_aliases = {
            str(source).strip(): str(target).strip()
            for source, target in (configured_aliases or {}).items()
            if str(source).strip() and str(target).strip()
        }

    def run(
        self,
        frame_data: Any,
        *,
        jank_threshold_ms: float,
        report_context: Optional[Mapping[str, Any]] = None,
        code_roots: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]:
        report_context = dict(report_context or {})
        if self._requires_external_safety():
            if code_roots:
                raise SolutionMiningError("source code must never be sent to an external model")
            if report_context.get("external_validation") is not True:
                raise SolutionMiningError(
                    "external model requires report_context.external_validation=true"
                )
            for row in _raw_records(frame_data):
                assert_external_frame_is_safe(row)
        analysis = FrameDataAdapter(jank_threshold_ms).build(frame_data)
        all_candidates = analysis.cause_aggregates[: self.max_candidate_causes]
        candidates, policy_deferred = _filter_policy_deferred(
            all_candidates, self.patterns, self.category_aliases
        )
        if not candidates:
            return {
                "schema_version": 1,
                "status": "NEED_MORE_EVIDENCE",
                "summary": (
                    "候选根因当前缺少该分类生成具体建议所需的最小上下文。"
                    if policy_deferred
                    else "没有具备证据与归因耗时的正式根因，OSS补位不能单独生成优化方案。"
                ),
                "solutions": [],
                "warnings": analysis.warnings,
                "deferred_aggregate_ids": [
                    item.aggregate_id for item in policy_deferred
                ],
            }

        code_context: Dict[str, Any] = {}
        if code_roots:
            code_context = LocalCodeWorkspace(code_roots).build_context(candidates)
        historical_cases = _cases_for_candidates(
            candidates, self.case_library, self.category_aliases
        )

        feedback = None
        raw: Dict[str, Any] = {}
        model_errors: List[str] = []
        validation_history: List[List[str]] = []
        attempt_count = 0
        for _ in range(self.settings.max_model_retries + 1):
            attempt_count += 1
            messages = build_solution_messages(
                analysis,
                candidates,
                self.patterns,
                report_context,
                code_context,
                historical_cases,
                self.category_aliases,
                self.file_semantics,
                feedback,
            )
            try:
                raw = self.model.generate_json(messages)
            except ModelError as exc:
                model_errors.append(str(exc))
                feedback = ["模型调用失败或返回空内容，请重新输出完整JSON"]
                continue
            errors = validate_solution_selection(
                raw,
                candidates,
                self.patterns,
                code_context=code_context,
                historical_cases=historical_cases,
                category_aliases=self.category_aliases,
            )
            if not errors:
                portfolio = enrich_solution_portfolio(raw, analysis, candidates, self.patterns)
                portfolio["metadata"].update(
                    {
                        "model_attempts": attempt_count,
                        "validation_rejections": len(validation_history),
                        "model_call": dict(
                            getattr(self.model, "last_response_metadata", {}) or {}
                        ),
                        "code_context": code_context.get("limits", {}),
                        "retrieved_case_ids": [
                            item["case_id"] for item in historical_cases
                        ],
                        "category_resolution": _category_resolution_metadata(
                            candidates, self.patterns, self.category_aliases
                        ),
                    }
                )
                fallback_categories = [
                    item["source_category"]
                    for item in portfolio["metadata"]["category_resolution"]
                    if item["resolution"] == "generic_fallback"
                ]
                if fallback_categories:
                    portfolio["warnings"].append(
                        "以下内部根因分类未配置精确映射，已使用保守通用模式：%s"
                        % ", ".join(fallback_categories)
                    )
                if code_roots and not code_context.get("limits", {}).get("source_hit_count"):
                    portfolio["warnings"].append(
                        "已提供代码路径但未检索到源码；当前建议已降级为基于Trace证据、AOSP知识和条件假设的建议。"
                    )
                portfolio["deferred_aggregate_ids"] = _unique(
                    list(portfolio.get("deferred_aggregate_ids", []))
                    + [item.aggregate_id for item in policy_deferred]
                )
                return portfolio
            validation_history.append(errors)
            feedback = errors
        final_errors = feedback or []
        failure_detail = "；".join(final_errors[:3])
        return {
            "schema_version": 1,
            "status": "NEED_MORE_EVIDENCE",
            "summary": "模型输出未通过确定性校验%s。"
            % (("：" + failure_detail) if failure_detail else ""),
            "solutions": [],
            "required_queries": final_errors,
            "warnings": analysis.warnings
            + model_errors
            + (["确定性校验失败：" + failure_detail] if failure_detail else []),
            "metadata": {
                "rejected_model_output": raw,
                "model_attempts": attempt_count,
                "validation_history": validation_history,
                "model_call": dict(
                    getattr(self.model, "last_response_metadata", {}) or {}
                ),
            },
        }

    def _requires_external_safety(self) -> bool:
        if isinstance(self.model, MockModelClient):
            return False
        endpoint = self.settings.model_endpoint.lower()
        return self.settings.external_model or "api.deepseek.com" in endpoint


def build_solution_messages(
    analysis: FrameAnalysisInput,
    candidates: Sequence[CauseAggregate],
    patterns: Sequence[Mapping[str, Any]],
    report_context: Mapping[str, Any],
    code_context: Optional[Mapping[str, Any]] = None,
    historical_cases: Optional[Sequence[Mapping[str, Any]]] = None,
    category_aliases: Optional[Mapping[str, str]] = None,
    file_semantics: Optional[FileSemanticCatalog] = None,
    feedback: Optional[List[str]] = None,
) -> List[Dict[str, str]]:
    matched_patterns = _patterns_for_candidates(candidates, patterns, category_aliases)
    payload: Dict[str, Any] = {
        "task": "从版本级候选根因中生成并排序可评审的优化方案",
        "report_context": dict(report_context),
        "batch_summary": {
            "frame_count": analysis.frame_count,
            "matched_frame_count": analysis.matched_frame_count,
            "unmatched_frame_count": analysis.unmatched_frame_count,
            "jank_threshold_ms": analysis.jank_threshold_ms,
        },
        "candidate_causes": [
            _candidate_payload(item, file_semantics) for item in candidates
        ],
        "category_resolution": _category_resolution_metadata(
            candidates, patterns, category_aliases
        ),
        "solution_patterns": matched_patterns,
        "historical_cases": list(historical_cases or []),
        "code_context": dict(code_context or {}),
        "output_contract": {
            "schema_version": 1,
            "status": "READY_FOR_REVIEW | NEED_MORE_EVIDENCE | LOW_VALUE",
            "summary": "string",
            "solutions": [
                {
                    "solution_id": "string",
                    "title": "string",
                    "aggregate_ids": ["candidate aggregate_id"],
                    "mechanism": "string",
                    "target": {"layer": "string", "component_hint": "string"},
                    "actions": [
                        {
                            "step": 1,
                            "change": "具体改动",
                            "implementation_hint": "无代码时只写定位和改法，不编造符号",
                        }
                    ],
                    "recovery_ratio": {
                        "low": 0.0,
                        "high": 0.0,
                        "basis": "ESTIMATED",
                        "rationale": "string",
                    },
                    "risk_level": "low | medium | high",
                    "risks": ["string"],
                    "validation": ["string"],
                    "missing_code_context": ["需要内部检索的符号或调用关系"],
                    "source_refs": ["code_context中真实存在的source_id"],
                    "case_refs": ["historical_cases中真实存在的case_id"],
                    "conditional_alternatives": [
                        {"condition": "成立条件", "recommendation": "条件式备选"}
                    ],
                }
            ],
            "deferred_aggregate_ids": ["未进入方案的candidate aggregate_id"],
        },
    }
    if feedback:
        payload["validation_feedback"] = feedback
        payload["instruction"] = "只修正这些结构或事实错误，不扩大候选范围。"
    return [
        {"role": "system", "content": BATCH_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def validate_solution_selection(
    raw: Mapping[str, Any],
    candidates: Sequence[CauseAggregate],
    patterns: Sequence[Mapping[str, Any]],
    code_context: Optional[Mapping[str, Any]] = None,
    historical_cases: Optional[Sequence[Mapping[str, Any]]] = None,
    category_aliases: Optional[Mapping[str, str]] = None,
) -> List[str]:
    errors: List[str] = []
    if raw.get("schema_version") != 1:
        errors.append("schema_version必须为1")
    if raw.get("status") not in {"READY_FOR_REVIEW", "NEED_MORE_EVIDENCE", "LOW_VALUE"}:
        errors.append("status非法")
    solutions = raw.get("solutions")
    if not isinstance(solutions, list):
        return errors + ["solutions必须为数组"]
    if len(solutions) > 5:
        errors.append("方案不得超过5个")
    allowed = {item.aggregate_id: item for item in candidates}
    used = set()
    pattern_ranges = _pattern_ranges(patterns)
    sources_by_aggregate = {
        aggregate_id: {
            source.get("source_id")
            for source in context.get("sources", [])
            if source.get("source_id")
        }
        for aggregate_id, context in (code_context or {}).get("by_aggregate_id", {}).items()
    }
    allowed_case_ids = {
        str(item.get("case_id"))
        for item in historical_cases or []
        if item.get("case_id")
    }
    for index, solution in enumerate(solutions, start=1):
        if not isinstance(solution, Mapping):
            errors.append("方案%d必须为对象" % index)
            continue
        for key in ("solution_id", "title", "mechanism", "target", "actions", "recovery_ratio", "risks", "validation"):
            if not solution.get(key):
                errors.append("方案%d缺少%s" % (index, key))
        aggregate_ids = solution.get("aggregate_ids")
        if not isinstance(aggregate_ids, list) or not aggregate_ids:
            errors.append("方案%d必须引用aggregate_ids" % index)
            continue
        for aggregate_id in aggregate_ids:
            if aggregate_id not in allowed:
                errors.append("方案%d引用未知aggregate_id=%s" % (index, aggregate_id))
            if aggregate_id in used:
                errors.append("aggregate_id=%s被多个方案重复覆盖" % aggregate_id)
            used.add(aggregate_id)
        actions = solution.get("actions")
        if not isinstance(actions, list) or not actions:
            errors.append("方案%d必须包含至少一个改动步骤" % index)
        ratio = solution.get("recovery_ratio") or {}
        low = _number(ratio.get("low"))
        high = _number(ratio.get("high"))
        if low is None or high is None or not 0 <= low <= high <= 1:
            errors.append("方案%d的recovery_ratio区间非法" % index)
        elif aggregate_ids:
            limits = [
                pattern_ranges.get(
                    _canonical_category(allowed[item].category, category_aliases)
                )
                or pattern_ranges.get("*")
                for item in aggregate_ids
                if item in allowed
            ]
            limits = [item for item in limits if item]
            if limits:
                allowed_low = min(item[0] for item in limits)
                allowed_high = max(item[1] for item in limits)
                if low < allowed_low or high > allowed_high:
                    errors.append(
                        "方案%d的recovery_ratio超出模式卡允许区间[%.2f, %.2f]"
                        % (index, allowed_low, allowed_high)
                    )
        if ratio.get("basis") not in {"ESTIMATED", "CALCULATED", "MEASURED"}:
            errors.append("方案%d的收益依据非法" % index)
        if solution.get("risk_level") not in {"low", "medium", "high"}:
            errors.append("方案%d的risk_level非法" % index)
        available_source_ids = set()
        for aggregate_id in aggregate_ids:
            available_source_ids.update(sources_by_aggregate.get(aggregate_id, set()))
        source_refs = solution.get("source_refs") or []
        if available_source_ids:
            if not source_refs:
                errors.append("方案%d已有代码上下文但未引用source_refs" % index)
            elif any(source_id not in available_source_ids for source_id in source_refs):
                errors.append("方案%d引用了不存在的source_id" % index)
        case_refs = solution.get("case_refs") or []
        if not isinstance(case_refs, list):
            errors.append("方案%d的case_refs必须为数组" % index)
        elif any(str(case_id) not in allowed_case_ids for case_id in case_refs):
            errors.append("方案%d引用了不存在的case_id" % index)
        alternatives = solution.get("conditional_alternatives") or []
        if not isinstance(alternatives, list):
            errors.append("方案%d的conditional_alternatives必须为数组" % index)
        elif len(alternatives) > 2:
            errors.append("方案%d的条件式备选不得超过2个" % index)
    return errors


def enrich_solution_portfolio(
    raw: Mapping[str, Any],
    analysis: FrameAnalysisInput,
    candidates: Sequence[CauseAggregate],
    patterns: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    result = dict(raw)
    result["schema_version"] = 1
    by_id = {item.aggregate_id: item for item in candidates}
    enriched = []
    for solution in raw.get("solutions", []):
        item = dict(solution)
        selected = [by_id[value] for value in item["aggregate_ids"]]
        ratio = item["recovery_ratio"]
        derived = _estimate_solution(selected, analysis.frames, analysis.jank_threshold_ms, ratio)
        affected_frame_keys = derived.pop("frame_keys")
        item["scope"] = _solution_scope(selected)
        item["evidence_summary"] = {
            "affected_frames": len(affected_frame_keys),
            "affected_frame_keys": affected_frame_keys,
            "aggregate_count": len(selected),
            "sources": sorted(
                {source for aggregate in selected for source in aggregate.sources}
            ),
            "sample_evidence": _unique(
                evidence for aggregate in selected for evidence in aggregate.sample_evidence
            )[:5],
            "root_causes": [aggregate.cause_name for aggregate in selected],
        }
        item["estimated_result"] = derived
        enriched.append(item)
    # 影响帧数是用户可直接理解、可从输入数据复核的排序依据。
    # Python 的稳定排序会在影响帧数相同时保留模型原始顺序。
    enriched.sort(
        key=lambda item: item["evidence_summary"]["affected_frames"],
        reverse=True,
    )
    for rank, item in enumerate(enriched, start=1):
        item["rank"] = rank
    result["solutions"] = enriched
    result["warnings"] = list(analysis.warnings) + [
        "同一帧不同根因的归因耗时可能重叠，收益下界按最大单项估算，上界按求和后封顶估算。",
        "当前未接入源码，方案中的component_hint是内部代码检索入口，不是已确认代码位置。",
    ]
    result["metadata"] = {
        "frame_count": analysis.frame_count,
        "candidate_cause_count": len(candidates),
        "jank_threshold_ms": analysis.jank_threshold_ms,
    }
    return result


def _estimate_solution(
    selected: Sequence[CauseAggregate],
    frames: Sequence[FrameRecord],
    threshold_ms: float,
    ratio: Mapping[str, Any],
) -> Dict[str, Any]:
    selected_keys = {(item.cause_name, item.category) for item in selected}
    low_ratio = float(ratio["low"])
    high_ratio = float(ratio["high"])
    total_low = 0.0
    total_high = 0.0
    solved_low = 0
    solved_high = 0
    frame_keys = []
    per_frame_optimizable_ms = {}
    for frame in frames:
        impacts = [
            cause.impact_ms
            for cause in frame.causes
            if cause.actionable
            and cause.impact_ms is not None
            and (cause.name, cause.category) in selected_keys
        ]
        if not impacts:
            continue
        frame_keys.append(frame.frame_key)
        attributable_low = max(impacts)
        attributable_high = min(sum(impacts), frame.function_cost_ms)
        gain_low = attributable_low * low_ratio
        gain_high = attributable_high * high_ratio
        per_frame_optimizable_ms[frame.frame_key] = {
            "low": round(gain_low, 3),
            "high": round(gain_high, 3),
        }
        total_low += gain_low
        total_high += gain_high
        if frame.function_cost_ms - gain_low < threshold_ms:
            solved_low += 1
        if frame.function_cost_ms - gain_high < threshold_ms:
            solved_high += 1
    return {
        "optimizable_ms": {"low": round(total_low, 3), "high": round(total_high, 3)},
        "fully_solved_frames": {"low": solved_low, "high": solved_high},
        "calculation_basis": "归因耗时×保守恢复比例；同帧多根因按重叠未知区间处理",
        "frame_keys": frame_keys,
        "per_frame_optimizable_ms": per_frame_optimizable_ms,
    }


def _solution_scope(selected: Sequence[CauseAggregate]) -> Dict[str, str]:
    order = {"overview": 0, "app": 1, "test_scene": 2, "atom_operation": 3, "frame": 4}
    broadest = min(selected, key=lambda item: order[item.scope_level])
    return {"level": broadest.scope_level, "key": broadest.scope_key}


def _load_patterns() -> List[Dict[str, Any]]:
    with resources.open_text(
        "perfsage.knowledge", "solution_patterns.json", encoding="utf-8"
    ) as handle:
        return json.load(handle)


def _patterns_for_candidates(candidates, patterns, category_aliases=None):
    categories = {
        _canonical_category(item.category, category_aliases) for item in candidates
    }
    explicit = [
        item
        for item in patterns
        if "*" not in item.get("categories", [])
        and categories.intersection(item.get("categories", []))
    ]
    covered = {
        category
        for item in explicit
        for category in item.get("categories", [])
        if category in categories
    }
    if categories.difference(covered):
        explicit.extend(item for item in patterns if "*" in item.get("categories", []))
    return explicit


def _cases_for_candidates(
    candidates: Sequence[CauseAggregate],
    library: CaseLibrary,
    category_aliases: Optional[Mapping[str, str]] = None,
    *,
    max_cases: int = 6,
) -> List[Dict[str, Any]]:
    selected: List[Dict[str, Any]] = []
    seen = set()
    for candidate in candidates:
        matches = library.search(
            {
                "root_cause_categories": [
                    candidate.category,
                    _canonical_category(candidate.category, category_aliases),
                ],
                "root_cause": candidate.cause_name,
                "evidence": candidate.sample_evidence,
            },
            top_k=2,
        )
        for case in matches:
            case_id = case.get("case_id")
            if not case_id or case_id in seen:
                continue
            seen.add(case_id)
            selected.append(_compact_case(case))
            if len(selected) >= max_cases:
                return selected
    return selected


def _canonical_category(
    category: str, category_aliases: Optional[Mapping[str, str]]
) -> str:
    return str((category_aliases or {}).get(category, category)).strip() or "unmapped"


def _category_resolution_metadata(candidates, patterns, category_aliases):
    explicit_categories = {
        category
        for pattern in patterns
        if "*" not in pattern.get("categories", [])
        for category in pattern.get("categories", [])
    }
    values = []
    for source in sorted({item.category for item in candidates}):
        canonical = _canonical_category(source, category_aliases)
        values.append(
            {
                "source_category": source,
                "canonical_category": canonical,
                "resolution": (
                    "alias"
                    if canonical != source
                    else "native"
                    if canonical in explicit_categories
                    else "generic_fallback"
                ),
            }
        )
    return values


def _filter_policy_deferred(candidates, patterns, category_aliases):
    deferred = []
    ready = []
    by_category = {
        category: pattern
        for pattern in patterns
        if "*" not in pattern.get("categories", [])
        for category in pattern.get("categories", [])
    }
    for candidate in candidates:
        category = _canonical_category(candidate.category, category_aliases)
        pattern = by_category.get(category, {})
        if pattern.get("generation_policy") != "defer_until_context":
            ready.append(candidate)
            continue
        required = pattern.get("required_context", [])
        calls = candidate.context_summary.get("binder_calls", [])
        if any(
            isinstance(call, Mapping)
            and all(call.get(field) not in (None, "") for field in required)
            for call in calls
        ):
            ready.append(candidate)
        else:
            deferred.append(candidate)
    return ready, deferred


def _compact_case(case: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        key: case.get(key)
        for key in (
            "case_id",
            "title",
            "source_type",
            "review_status",
            "root_cause_categories",
            "mechanism",
            "applicability",
            "recommendation",
            "contraindications",
            "validation",
            "source_refs",
        )
    }


def _candidate_payload(
    candidate: CauseAggregate,
    file_semantics: Optional[FileSemanticCatalog],
) -> Dict[str, Any]:
    value = candidate.to_dict()
    context = value.get("context_summary") or {}
    io_top = context.get("io_top_file")
    if isinstance(io_top, dict) and io_top.get("path"):
        io_top["semantic_resolution"] = (
            file_semantics.resolve(str(io_top["path"]))
            if file_semantics
            else {"resolution": "llm_required", "semantic_type": "unknown"}
        )
    return value


def _pattern_ranges(patterns) -> Dict[str, Tuple[float, float]]:
    result = {}
    for pattern in patterns:
        ratio = pattern.get("recovery_ratio") or {}
        for category in pattern.get("categories", []):
            result[category] = (float(ratio.get("low", 0)), float(ratio.get("high", 1)))
    return result


def _number(value: Any) -> Optional[float]:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _unique(values):
    result = []
    for value in values:
        if value and value not in result:
            result.append(value)
    return result


def _raw_records(frame_data: Any) -> List[Mapping[str, Any]]:
    if hasattr(frame_data, "to_dict"):
        rows = frame_data.to_dict(orient="records")
        if isinstance(rows, list):
            return rows
    if isinstance(frame_data, list) and all(isinstance(row, Mapping) for row in frame_data):
        return frame_data
    raise SolutionMiningError("external validation requires inspectable frame records")
