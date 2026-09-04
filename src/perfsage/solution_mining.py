from __future__ import annotations

import json
import math
import hashlib
from pathlib import Path
from importlib import resources
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .config import Settings
from .frame_data import CauseAggregate, FrameAnalysisInput, FrameDataAdapter, FrameRecord
from .model import MockModelClient, ModelClient
from .model import ModelError
from .external_validation import (
    assert_external_frame_is_safe,
    assert_public_synthetic_frame_is_safe,
)
from .code_workspace import LocalCodeWorkspace
from .case_library import CaseLibrary
from .file_semantics import FileSemanticCatalog
from .knowledge_registry import KnowledgeRegistry
from .conflicts import detect_solution_conflicts
from .solution_cache import SolutionCache


BATCH_SYSTEM_PROMPT = """你是PerfSage，系统性能优化建议专家。输入已经由程序聚合，禁止重新统计或篡改数值。

你的职责是从候选根因中选择最值得推进的问题，并给出普通系统性能工程师可继续细化的方案初稿。

硬性约束：
1. 只能引用candidate_causes中存在的frame_key与root_cause_id组合，不得创造根因或自定义问题类型ID。
2. rule_confirmed和codrax_validated可作为正式证据；oss_fallback不会出现在候选中。
3. 每个方案必须说明系统机制、修改目标、分步骤改动和风险控制；首版不生成验证方案。
4. 没有代码上下文时，target只能写模块/线程/调用类型等定位提示，不得编造文件、类、函数或行号。
5. 不得直接声称归因耗时可以100%消除。recovery_ratio只能给0到1的保守区间，且必须位于pattern给出的默认区间内。
6. 精确优先级、线程数、缓存容量、TTL、绑核方案只能写成候选范围与阶梯实验；没有实验依据不得给唯一数值。
7. 必须检查主线程、Binder、锁、生命周期、进程死亡、多用户、一致性、内存、功耗、温升和上下游容量中相关的风险。
8. 每个输入帧必须输出一条建议；每条建议先只对应一个frame_key与root_cause_id。跨帧归并和层级提升由程序完成，模型不得自行扩大scope。
9. code_context存在源码命中时，改动步骤必须基于这些片段，并在source_refs中引用真实source_id；不得引用不存在的代码。
10. 只返回JSON对象，不要Markdown。
11. historical_cases只是可复用的工程经验：必须检查适用条件和反例，不得照抄历史收益或宣称已在当前设备验证。
12. 若方案参考了historical_cases，case_refs只能填写输入中真实存在的case_id；没有匹配案例时可以为空。
13. 每个方案只给一个主建议；读写语义、等待机制或代码责任不确定时，可在conditional_alternatives中给最多两个带前提的备选。
14. candidate_causes.context_summary是程序从当前帧数据聚合的上下文。Top文件代表出现次数最多，不代表耗时最大；Top阻塞线程按累计阻塞主线程时长选择；CPU竞争线程最多5个。
15. 默认先从Trace点位和code_context真实源码补齐语义，不要把“继续补充信息”作为主要建议。只有代码不可访问或高风险语义无法确认时才列入missing_code_context。
16. 当前环境不能操作手机、不能重新访问或抓取Trace。输入是上游已从Trace提取的最终特征；不得把重抓Trace、补采点位、真机A/B或设备实验写成步骤或前置条件。
17. 首版不建设验证或仿真能力，validation必须返回空数组；不得声称真机验证、实测收益或验证通过。
18. 若现有字段不足以支持唯一改法，应给当前字段支持的主建议和条件式备选，或按策略降级；不得为了显得具体而编造线程数、队列容量、批次、优先级、时间窗口或GPU参数。
19. wakeup_blocking_threads是阻塞当前主线程的线程统计集合，可以用于识别阻塞贡献和调度状态；它不包含谁唤醒谁的边，禁止把列表顺序解释为唤醒关系或传播链。
20. 某根因存在code_context源码命中时，必须输出code_changes。每项只能引用该根因真实存在的source_id，并给出改动类型、目标符号、修改说明、实现草图、前置假设和置信度。不得输出可直接应用的完整补丁，不得编造源码片段之外的调用关系。
21. 代码分析顺序固定为：先确认trace_anchor入口，再检查one_hop_callee；优先处理performance_signals标出的同步IO、等待、锁、Binder或同步持久化操作。修改说明必须指出“当前代码行为→建议行为→关键路径为何缩短”，不能只写“异步化/增加缓存/优化代码”。
22. 对缓存必须说明失效或一致性条件；对异步边界必须说明结果交付与生命周期；对锁必须说明临界区边界；对调度只能在代码已证明工作不可移出关键路径时作为备选。
"""


class SolutionMiningError(ValueError):
    pass


class SolutionMiningWorkflow:
    def __init__(
        self,
        model: ModelClient,
        settings: Optional[Settings] = None,
        *,
        max_model_refined_frames: int = 12,
        case_library: Optional[CaseLibrary] = None,
        knowledge_platform: str = "android16",
    ):
        self.model = model
        self.settings = settings or Settings.from_env()
        self.max_model_refined_frames = max_model_refined_frames
        self.knowledge_platform = knowledge_platform
        self.patterns = _load_patterns(knowledge_platform)
        self.case_library = case_library or CaseLibrary.bundled_public()
        self.file_semantics = FileSemanticCatalog.bundled()
        self.cache = SolutionCache(Path(self.settings.solution_cache_path)) if self.settings.solution_cache_path else None

    def run(
        self,
        frame_data: Any,
        *,
        jank_threshold_ms: float,
        report_context: Optional[Mapping[str, Any]] = None,
        code_roots: Optional[Sequence[Any]] = None,
        code_index_path: Optional[Any] = None,
    ) -> Dict[str, Any]:
        report_context = dict(report_context or {})
        if self.knowledge_platform == "harmony" and code_roots:
            raise SolutionMiningError(
                "public Harmony knowledge only supports mechanism recommendations; do not supply code_roots"
            )
        if self._requires_external_safety():
            if report_context.get("external_validation") is not True:
                raise SolutionMiningError(
                    "external model requires report_context.external_validation=true"
                )
            synthetic_public = report_context.get("synthetic_public_evaluation") is True
            public_code_evaluation = report_context.get("public_code_evaluation") is True
            if code_roots and not (synthetic_public and public_code_evaluation):
                raise SolutionMiningError(
                    "source code may reach an external model only in explicitly marked public synthetic evaluation"
                )
            for row in _raw_records(frame_data):
                if synthetic_public:
                    assert_public_synthetic_frame_is_safe(row)
                else:
                    assert_external_frame_is_safe(row)
        analysis = FrameDataAdapter(jank_threshold_ms).build(frame_data)
        all_candidates = _primary_candidate_per_frame(analysis.cause_aggregates)
        all_candidates.sort(
            key=lambda item: -(item.total_attributed_ms or 0.0)
        )
        candidates = all_candidates[: self.max_model_refined_frames]
        fallback_candidates = all_candidates[self.max_model_refined_frames :]
        if not candidates:
            return _attach_reference_solutions({
                "schema_version": "2.0",
                "status": "NEED_MORE_EVIDENCE",
                "summary": (
                    "候选根因当前缺少该分类生成具体建议所需的最小上下文。"
                    "没有具备证据与归因耗时的正式根因，OSS补位不能单独生成优化方案。"
                ),
                "solutions": [],
                "warnings": analysis.warnings,
                "deferred_root_causes": [],
            }, analysis)

        code_context: Dict[str, Any] = {}
        if code_roots:
            selected_index = code_index_path or self.settings.code_index_path or None
            code_context = LocalCodeWorkspace(
                code_roots,
                index_path=selected_index,
                max_anchors_per_cause=self.settings.max_code_anchors,
                max_hits_per_cause=self.settings.max_source_queries,
                max_related_hits_per_cause=self.settings.max_call_graph_queries,
                max_context_chars=self.settings.context_char_budget,
            ).build_context(candidates)
        historical_cases = _cases_for_candidates(candidates, self.case_library)
        cache_key = ""
        if self.cache:
            cache_key = self.cache.fingerprint({
                "generator": "portfolio-v2", "analysis": analysis.to_dict(include_frames=True),
                "patterns": self.patterns, "code_context": code_context,
                "model": self.settings.model_name, "report_context": report_context,
            })
            cached = self.cache.get(cache_key)
            if cached:
                cached.setdefault("metadata", {})["cache_hit"] = True
                return _attach_reference_solutions(cached, analysis)
        if not self.settings.enable_model_refinement:
            deterministic_raw = {
                "schema_version": 1,
                "status": "READY_FOR_REVIEW",
                "summary": "模型精炼已关闭，已使用确定性知识卡生成每帧主建议。",
                "solutions": [_fallback_solution(item, self.patterns, index, code_context) for index, item in enumerate(all_candidates, 1)],
                "deferred_root_causes": [],
            }
            portfolio = enrich_solution_portfolio(deterministic_raw, analysis, all_candidates, self.patterns, code_context=code_context)
            portfolio["metadata"].update({"model_skipped": "disabled", "model_refined_frame_count": 0, "deterministic_frame_count": len(all_candidates)})
            if self.cache:
                self.cache.put(cache_key, portfolio)
            return _attach_reference_solutions(portfolio, analysis)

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
            )
            if not errors:
                combined_raw = dict(raw)
                combined_raw["solutions"] = list(raw.get("solutions", [])) + [
                    _fallback_solution(item, self.patterns, index, code_context)
                    for index, item in enumerate(fallback_candidates, 1)
                ]
                portfolio = enrich_solution_portfolio(
                    combined_raw, analysis, all_candidates, self.patterns,
                    code_context=code_context,
                )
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
                        "categories": sorted({item.category for item in candidates}),
                        "model_refined_frame_count": len(candidates),
                        "deterministic_frame_count": len(fallback_candidates),
                    }
                )
                fallback_categories = _unknown_categories(candidates, self.patterns)
                if fallback_categories:
                    portfolio["warnings"].append(
                        "以下perfsage_category没有专用模式，已使用保守通用模式：%s"
                        % ", ".join(fallback_categories)
                    )
                if not code_roots:
                    portfolio["warnings"].append(
                        "当前未接入源码，建议中的component_hint是定位入口，不是已确认代码位置。"
                    )
                if code_roots and not code_context.get("limits", {}).get("source_hit_count"):
                    portfolio["warnings"].append(
                        "已提供代码路径但未检索到源码；当前建议已降级为基于Trace证据、AOSP知识和条件假设的建议。"
                    )
                if (
                    code_context.get("limits", {}).get("index_configured")
                    and not code_context.get("limits", {}).get("index_available")
                ):
                    portfolio["warnings"].append(
                        "配置的代码索引不存在，已回退到有界ripgrep检索；请先运行index-code。"
                    )
                portfolio["deferred_root_causes"] = []
                if fallback_candidates:
                    portfolio["warnings"].append(
                        "%d帧使用确定性模式卡建议；LLM只精炼归因耗时最高的%d帧。"
                        % (len(fallback_candidates), len(candidates))
                    )
                if self.cache:
                    self.cache.put(cache_key, portfolio)
                return _attach_reference_solutions(portfolio, analysis)
            validation_history.append(errors)
            feedback = errors
        final_errors = feedback or []
        failure_detail = "；".join(final_errors[:3])
        fallback_raw = {
            "schema_version": 1,
            "status": "READY_FOR_REVIEW",
            "summary": "模型输出不稳定，已为每帧生成可继续细化的确定性保守建议。",
            "solutions": [
                _fallback_solution(item, self.patterns, index, code_context)
                for index, item in enumerate(all_candidates, 1)
            ],
            "deferred_root_causes": [],
        }
        portfolio = enrich_solution_portfolio(
            fallback_raw, analysis, all_candidates, self.patterns,
            code_context=code_context,
        )
        portfolio["required_queries"] = final_errors
        portfolio["warnings"].extend(
            model_errors
            + (["模型输出未通过确定性校验，已使用确定性建议：" + failure_detail] if failure_detail else [])
        )
        if not code_roots:
            portfolio["warnings"].append(
                "当前未接入源码，建议中的component_hint是定位入口，不是已确认代码位置。"
            )
        portfolio["metadata"].update(
            {
                "rejected_model_output": raw,
                "model_attempts": attempt_count,
                "validation_history": validation_history,
                "model_call": dict(
                    getattr(self.model, "last_response_metadata", {}) or {}
                ),
                "model_refined_frame_count": 0,
                "deterministic_frame_count": len(all_candidates),
            }
        )
        if self.cache:
            self.cache.put(cache_key, portfolio)
        return _attach_reference_solutions(portfolio, analysis)

    def _requires_external_safety(self) -> bool:
        if isinstance(self.model, MockModelClient):
            return False
        endpoint = self.settings.model_endpoint.lower()
        if self.settings.runtime_mode == "internal" and (self.settings.external_model or "api.deepseek.com" in endpoint):
            raise SolutionMiningError("internal runtime mode rejects public model endpoints")
        return self.settings.runtime_mode == "external_validation" and self.settings.external_model


def build_solution_messages(
    analysis: FrameAnalysisInput,
    candidates: Sequence[CauseAggregate],
    patterns: Sequence[Mapping[str, Any]],
    report_context: Mapping[str, Any],
    code_context: Optional[Mapping[str, Any]] = None,
    historical_cases: Optional[Sequence[Mapping[str, Any]]] = None,
    file_semantics: Optional[FileSemanticCatalog] = None,
    feedback: Optional[List[str]] = None,
) -> List[Dict[str, str]]:
    matched_patterns = _patterns_for_candidates(candidates, patterns)
    payload: Dict[str, Any] = {
        "task": "为每个输入帧的主根因生成一条帧级优化建议；不得自行做跨帧聚合",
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
                    "root_cause_refs": [
                        {"frame_key": "candidate frame_key", "root_cause_id": "candidate root_cause_id"}
                    ],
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
                    "validation": [],
                    "missing_code_context": ["需要内部检索的符号或调用关系"],
                    "source_refs": ["code_context中真实存在的source_id"],
                    "code_changes": [
                        {
                            "source_id": "code_context中真实存在的source_id",
                            "change_type": "move_off_critical_path | cache | batch | remove_redundant_work | async_boundary | scheduling | lock_scope | lifecycle | other",
                            "target_symbol": "源码片段中真实存在的符号或检索锚点",
                            "change_summary": "具体修改什么以及为何能缩短当前关键路径",
                            "implementation_sketch": "基于已给源码的实现步骤或伪代码，不输出虚构的完整补丁",
                            "preconditions": ["改法成立所需的语义条件"],
                            "confidence": "high | medium | low"
                        }
                    ],
                    "case_refs": ["historical_cases中真实存在的case_id"],
                    "conditional_alternatives": [
                        {"condition": "成立条件", "recommendation": "条件式备选"}
                    ],
                }
            ],
            "deferred_root_causes": [
                {"frame_key": "candidate frame_key", "root_cause_id": "candidate root_cause_id"}
            ],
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
) -> List[str]:
    errors: List[str] = []
    if raw.get("schema_version") != 1:
        errors.append("schema_version必须为1")
    if raw.get("status") not in {"READY_FOR_REVIEW", "NEED_MORE_EVIDENCE", "LOW_VALUE"}:
        errors.append("status非法")
    solutions = raw.get("solutions")
    if not isinstance(solutions, list):
        return errors + ["solutions必须为数组"]
    if len(solutions) > len(candidates):
        errors.append("方案数不得超过候选帧数")
    allowed = {_cause_ref_key(item): item for item in candidates}
    used = set()
    pattern_ranges = _pattern_ranges(patterns)
    sources_by_ref = {
        (str(context.get("frame_key")), str(context.get("root_cause_id"))): {
            source.get("source_id")
            for source in context.get("sources", [])
            if source.get("source_id")
        }
        for context in (code_context or {}).get("by_cause_ref", [])
    }
    source_details_by_ref = {
        (str(context.get("frame_key")), str(context.get("root_cause_id"))): {
            str(source.get("source_id")): source
            for source in context.get("sources", [])
            if source.get("source_id")
        }
        for context in (code_context or {}).get("by_cause_ref", [])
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
        for key in ("solution_id", "title", "mechanism", "target", "actions", "recovery_ratio", "risks"):
            if not solution.get(key):
                errors.append("方案%d缺少%s" % (index, key))
        root_cause_refs = solution.get("root_cause_refs")
        if not isinstance(root_cause_refs, list) or len(root_cause_refs) != 1:
            errors.append("方案%d必须且只能引用一个root_cause_refs" % index)
            continue
        ref_keys = [_raw_cause_ref_key(value) for value in root_cause_refs]
        for ref_key in ref_keys:
            if ref_key not in allowed:
                errors.append(
                    "方案%d引用未知root_cause_id=%s@%s"
                    % (index, ref_key[1], ref_key[0])
                )
            if ref_key in used:
                errors.append(
                    "root_cause_id=%s@%s被多个方案重复覆盖"
                    % (ref_key[1], ref_key[0])
                )
            used.add(ref_key)
        actions = solution.get("actions")
        if not isinstance(actions, list) or not actions:
            errors.append("方案%d必须包含至少一个改动步骤" % index)
        ratio = solution.get("recovery_ratio") or {}
        low = _number(ratio.get("low"))
        high = _number(ratio.get("high"))
        if low is None or high is None or not 0 <= low <= high <= 1:
            errors.append("方案%d的recovery_ratio区间非法" % index)
        elif root_cause_refs:
            limits = [
                pattern_ranges.get(
                    allowed[item].category
                )
                or pattern_ranges.get("*")
                for item in ref_keys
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
        for ref_key in ref_keys:
            available_source_ids.update(sources_by_ref.get(ref_key, set()))
        source_refs = solution.get("source_refs") or []
        if available_source_ids:
            if not source_refs:
                errors.append("方案%d已有代码上下文但未引用source_refs" % index)
            elif any(source_id not in available_source_ids for source_id in source_refs):
                errors.append("方案%d引用了不存在的source_id" % index)
        code_changes = solution.get("code_changes") or []
        if available_source_ids and not code_changes:
            errors.append("方案%d已有代码上下文但未输出code_changes" % index)
        if not isinstance(code_changes, list):
            errors.append("方案%d的code_changes必须为数组" % index)
            code_changes = []
        allowed_change_types = {
            "move_off_critical_path", "cache", "batch", "remove_redundant_work",
            "async_boundary", "scheduling", "lock_scope", "lifecycle", "other",
        }
        allowed_confidence = {"high", "medium", "low"}
        source_details = {}
        for ref_key in ref_keys:
            source_details.update(source_details_by_ref.get(ref_key, {}))
        for change_index, change in enumerate(code_changes, start=1):
            if not isinstance(change, Mapping):
                errors.append("方案%d的code_changes[%d]必须为对象" % (index, change_index))
                continue
            source_id = str(change.get("source_id") or "")
            if source_id not in available_source_ids:
                errors.append("方案%d的code_changes[%d]引用了不存在的source_id" % (index, change_index))
            if source_id and source_id not in source_refs:
                errors.append("方案%d的code_changes[%d].source_id必须同时出现在source_refs" % (index, change_index))
            if change.get("change_type") not in allowed_change_types:
                errors.append("方案%d的code_changes[%d]改动类型非法" % (index, change_index))
            if change.get("confidence") not in allowed_confidence:
                errors.append("方案%d的code_changes[%d]置信度非法" % (index, change_index))
            for field in ("target_symbol", "change_summary", "implementation_sketch"):
                if not str(change.get(field) or "").strip():
                    errors.append("方案%d的code_changes[%d]缺少%s" % (index, change_index, field))
            source = source_details.get(source_id) or {}
            symbol = str(change.get("target_symbol") or "").strip()
            searchable = "%s\n%s" % (source.get("anchor", ""), source.get("content", ""))
            symbol_token = symbol.rsplit("::", 1)[-1].rsplit(".", 1)[-1]
            if symbol_token and symbol_token not in searchable:
                errors.append(
                    "方案%d的code_changes[%d].target_symbol不在引用源码中"
                    % (index, change_index)
                )
            preconditions = change.get("preconditions")
            if not isinstance(preconditions, list) or not preconditions:
                errors.append("方案%d的code_changes[%d].preconditions必须为非空数组" % (index, change_index))
            if len(str(change.get("change_summary") or "").strip()) < 12:
                errors.append("方案%d的code_changes[%d].change_summary过于笼统" % (index, change_index))
            if len(str(change.get("implementation_sketch") or "").strip()) < 20:
                errors.append("方案%d的code_changes[%d].implementation_sketch过于笼统" % (index, change_index))
            signals = source.get("performance_signals") or []
            signal_types = {str(item.get("type")) for item in signals if isinstance(item, Mapping)}
            change_text = "%s %s" % (change.get("change_summary", ""), change.get("implementation_sketch", ""))
            for signal_type in signal_types:
                keywords = _SIGNAL_EXPLANATION_KEYWORDS.get(signal_type, ())
                if keywords and not any(keyword.lower() in change_text.lower() for keyword in keywords):
                    errors.append(
                        "方案%d的code_changes[%d]未解释源码中的%s信号"
                        % (index, change_index, signal_type)
                    )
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
        if solution.get("validation"):
            errors.append("方案%d首版不得生成验证或仿真计划" % index)
        offline_text = json.dumps(
            {
                "actions": solution.get("actions"),
                "validation": solution.get("validation"),
                "alternatives": alternatives,
            },
            ensure_ascii=False,
        )
        forbidden_offline_phrases = (
            "真机",
            "重抓Trace",
            "重抓trace",
            "重新抓取Trace",
            "重新抓取trace",
            "重新采集Trace",
            "重新采集trace",
            "补采Trace",
            "补采trace",
            "验证通过",
            "实测收益",
        )
        matched_offline = [
            phrase for phrase in forbidden_offline_phrases if phrase in offline_text
        ]
        if matched_offline:
            errors.append(
                "方案%d违反离线验证约束：%s"
                % (index, ", ".join(matched_offline))
            )
    missing = set(allowed) - used
    if missing:
        errors.append(
            "以下帧缺少优化建议：%s"
            % ", ".join("%s@%s" % (item[1], item[0]) for item in sorted(missing))
        )
    return errors


def enrich_solution_portfolio(
    raw: Mapping[str, Any],
    analysis: FrameAnalysisInput,
    candidates: Sequence[CauseAggregate],
    patterns: Sequence[Mapping[str, Any]],
    code_context: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    result = dict(raw)
    result["schema_version"] = "2.0"
    by_ref = {_cause_ref_key(item): item for item in candidates}
    enriched = []
    for solution in raw.get("solutions", []):
        item = dict(solution)
        item.setdefault("generation_source", "model")
        item["code_changes"] = _resolve_code_changes(
            item.get("code_changes") or [], code_context or {}
        )
        selected = [
            by_ref[_raw_cause_ref_key(value)]
            for value in item["root_cause_refs"]
        ]
        ratio = item["recovery_ratio"]
        derived = _estimate_solution(selected, analysis.frames, analysis.jank_threshold_ms, ratio)
        affected_frame_keys = derived.pop("frame_keys")
        item["scope"] = {"level": "frame", "key": selected[0].frame_key}
        item["evidence_summary"] = {
            "affected_frames": len(affected_frame_keys),
            "affected_frame_keys": affected_frame_keys,
            "root_cause_count": len(selected),
            "sources": sorted(
                {source for aggregate in selected for source in aggregate.sources}
            ),
            "sample_evidence": _unique(
                evidence for aggregate in selected for evidence in aggregate.sample_evidence
            )[:5],
            "root_causes": [aggregate.cause_name for aggregate in selected],
        }
        item["estimated_result"] = derived
        _decorate_solution_contract(item, selected, analysis.frames, patterns)
        enriched.append(item)
    enriched = _merge_frame_solutions(enriched, analysis.frames)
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
        "同一帧不同根因的归因耗时可能重叠；帧建议只使用该帧主根因估算收益。",
    ]
    result["metadata"] = {
        "frame_count": analysis.frame_count,
        "candidate_cause_count": len(candidates),
        "jank_threshold_ms": analysis.jank_threshold_ms,
        "source_backed_solution_count": sum(1 for item in enriched if item.get("code_changes")),
        "code_change_count": sum(len(item.get("code_changes", [])) for item in enriched),
        "code_level_frame_count": len({
            ref.get("frame_key")
            for item in enriched if item.get("code_changes")
            for ref in item.get("root_cause_refs", [])
            if isinstance(ref, Mapping) and ref.get("frame_key")
        }),
    }
    result["conflicts"] = detect_solution_conflicts(enriched)
    if result["conflicts"]:
        result["warnings"].append("检测到跨建议资源冲突；请查看conflicts字段中的约束。")
    return result


def _estimate_solution(
    selected: Sequence[CauseAggregate],
    frames: Sequence[FrameRecord],
    threshold_ms: float,
    ratio: Mapping[str, Any],
) -> Dict[str, Any]:
    selected_keys = {_cause_ref_key(item) for item in selected}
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
            and (frame.frame_key, cause.root_cause_id) in selected_keys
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
        if frame.function_cost_ms - gain_low <= threshold_ms:
            solved_low += 1
        if frame.function_cost_ms - gain_high <= threshold_ms:
            solved_high += 1
    return {
        "optimizable_ms": {"low": round(total_low, 3), "high": round(total_high, 3)},
        "fully_solved_frames": {"low": solved_low, "high": solved_high},
        "calculation_basis": "归因耗时×保守恢复比例；同帧多根因按重叠未知区间处理",
        "frame_keys": frame_keys,
        "per_frame_optimizable_ms": per_frame_optimizable_ms,
    }


def _fallback_solution(
    candidate: CauseAggregate,
    patterns: Sequence[Mapping[str, Any]],
    index: int,
    code_context: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    pattern = next(
        (
            item
            for item in patterns
            if candidate.category in item.get("categories", [])
        ),
        None,
    )
    if pattern is None:
        pattern = next(
            (item for item in patterns if "*" in item.get("categories", [])),
            {
                "candidate_actions": ["根据现有证据缩减当前帧关键路径同步工作"],
                "required_checks": ["检查功能正确性、并发和生命周期风险"],
                "recovery_ratio": {"low": 0.1, "high": 0.3},
            },
        )
    code_details = _deterministic_code_details(candidate, code_context or {})
    return {
        "solution_id": "fallback-frame-%d" % index,
        "generation_source": (
            "deterministic_code_pattern"
            if code_details["code_changes"]
            else "deterministic_pattern"
        ),
        "title": candidate.cause_name + "优化建议",
        "root_cause_refs": [_cause_ref(candidate)],
        "mechanism": "针对当前帧已确认根因，缩减其在关键路径中的归因耗时。",
        "target": {
            "layer": "Android system",
            "component_hint": _fallback_target_hint(candidate),
        },
        "actions": [
            {
                "step": step,
                "change": action,
                "implementation_hint": "结合当前帧证据和可访问源码进一步细化",
            }
            for step, action in enumerate(
                pattern.get("candidate_actions", [])[:3], start=1
            )
        ],
        "recovery_ratio": {
            "low": float((pattern.get("recovery_ratio") or {}).get("low", 0.1)),
            "high": float((pattern.get("recovery_ratio") or {}).get("high", 0.3)),
            "basis": "ESTIMATED",
            "rationale": "确定性兜底：按当前帧归因耗时与perfsage_category模式区间估算。",
        },
        "risk_level": "medium",
        "risks": list(pattern.get("required_checks", []))
        or ["需要检查功能正确性、并发和生命周期风险"],
        "validation": [],
        "missing_code_context": code_details["missing_code_context"],
        "source_refs": code_details["source_refs"],
        "code_changes": code_details["code_changes"],
        "case_refs": [],
        "conditional_alternatives": [],
    }


def _deterministic_code_details(
    candidate: CauseAggregate, code_context: Mapping[str, Any]
) -> Dict[str, Any]:
    entry = next(
        (
            value
            for value in code_context.get("by_cause_ref", [])
            if value.get("frame_key") == candidate.frame_key
            and value.get("root_cause_id") == candidate.root_cause_id
        ),
        {},
    )
    sources = list(entry.get("sources", []))
    if not sources:
        return {
            "source_refs": [],
            "code_changes": [],
            "missing_code_context": ["具体修改入口需要结合内部可访问源码确认"],
        }
    signaled = [source for source in sources if source.get("performance_signals")]
    source = (signaled or sources)[0]
    signal_types = {
        item.get("type")
        for item in source.get("performance_signals", [])
        if isinstance(item, Mapping)
    }
    category = candidate.category
    content = str(source.get("content") or "")
    target = str(source.get("anchor") or "")
    confidence = "medium" if signal_types else "low"
    if category == "io_blocking" or signal_types.intersection({"blocking_io", "sync_persistence"}):
        io_top = candidate.context_summary.get("io_top_file") or {}
        io_path = str(io_top.get("path") or "该状态文件")
        is_write = any(token in content for token in ("FileOutputStream", ".write(", "fsync", "flush", "commit"))
        if is_write:
            change_type = "batch"
            summary = "当前符号在帧关键路径同步写入%s或提交持久化结果；改为先更新内存态，再由有界队列合并写入并在非关键路径落盘。" % io_path
            sketch = "在调用入口生成不可变写入快照并递增版本，放入单消费者有界队列；相同键只保留最新版本，后台批量写临时文件后原子替换，失败保留旧版本并上报。"
            preconditions = ["允许短时间延迟持久化", "能够定义进程退出和队列满时的同步降级策略"]
        else:
            change_type = "cache"
            summary = "当前符号在帧关键路径同步打开并读取%s；改为在场景前加载带版本标识的内存快照，帧内只读取已发布快照。" % io_path
            sketch = "增加不可变内存快照和版本号；后台线程读取并解析文件后原子发布，帧入口只做无阻塞快照读取；文件变更、用户切换或进程重建时使快照失效并重新加载。"
            preconditions = ["能够依据文件版本、用户或配置变更定义缓存失效", "未加载完成时存在可接受的旧值或明确降级值"]
    elif category == "lock_contention" or "lock_scope" in signal_types:
        change_type = "lock_scope"
        summary = "当前符号的锁或同步块覆盖了可在锁外完成的工作；改为锁外准备不可变结果，锁内仅校验版本并提交共享状态。"
        sketch = "读取共享状态版本后退出锁，在局部对象完成计算；重新加锁比较版本并交换引用，冲突时有限重试。禁止在锁内执行IO、Binder调用和长循环。"
        preconditions = ["共享状态支持版本校验或原子替换", "锁外计算不依赖正在变化的中间状态"]
    elif category == "synchronous_binder" or "binder_sync" in signal_types:
        change_type = "async_boundary"
        summary = "当前符号把同步Binder往返放在帧关键路径；改为提前请求或异步返回，并在主线程只提交已经就绪的结果。"
        sketch = "在生命周期前置阶段发起请求并保存带请求版本的结果；帧入口命中结果后直接提交，未就绪时使用明确降级状态；回调返回时校验对象生命周期和请求版本。"
        preconditions = ["调用结果不要求在同一栈帧内立即生效", "能够定义超时、死亡通知和陈旧回调丢弃策略"]
    elif category in {"sleep_blocking", "priority_inversion"} or "blocking_wait" in signal_types:
        change_type = "async_boundary"
        summary = "当前符号在帧关键路径同步等待其他线程结果；改为事件驱动交付，避免主线程阻塞等待，并保留超时降级。"
        sketch = "把等待前的数据准备封装为带版本任务，完成后通过回调或消息提交；主线程入口不调用wait、sleep或join，超时采用上一份有效状态并丢弃过期回调。"
        preconditions = ["结果允许跨消息循环交付", "能够识别请求版本和宿主生命周期"]
    elif category in {"gc_long_pause"}:
        change_type = "remove_redundant_work"
        summary = "Trace点位位于GC影响窗口内；优先减少该符号每帧临时对象和大对象分配，避免在交互关键路径触发集中回收。"
        sketch = "把循环内临时集合改为可清空复用的有界容器，复用尺寸稳定的缓冲区，并将不随帧变化的对象提升到生命周期级缓存；保留上限并在生命周期结束时释放引用。"
        preconditions = ["静态检查或分配统计确认该符号存在高频临时分配", "复用对象不会跨线程泄漏可变状态"]
    elif category in {"jit_compilation"}:
        change_type = "move_off_critical_path"
        summary = "该符号在交互窗口触发JIT相关成本；将稳定热点路径纳入Profile或前置准备，避免首次关键交互承担解释执行和编译开销。"
        sketch = "确认该入口属于稳定高频路径后加入启动或基线Profile候选；把一次性类初始化移到场景前的有界准备阶段，并保持不常用路径按需加载，避免无边界扩大AOT。"
        preconditions = ["构建链支持Profile产物", "该方法在目标场景和版本中稳定命中且不会显著扩大安装或启动成本"]
    elif category in {"shader_compilation"}:
        change_type = "cache"
        summary = "该渲染入口在关键交互窗口承担Shader编译或产物准备；改为提前生成并按设备与版本键复用编译产物。"
        sketch = "在场景前收集本次渲染所需的有限Shader集合并预编译；缓存键至少包含程序版本、GPU/驱动和Shader源码版本，失败时回退现有同步路径并限制缓存容量。"
        preconditions = ["能够稳定识别场景所需Shader集合", "编译产物在GPU、驱动和版本维度具备明确失效规则"]
    elif category in {"phase_high_load", "compute_supply_shortage", "cpu_scheduling_delay"}:
        change_type = "remove_redundant_work"
        summary = "Trace点位显示该符号在绘制阶段占用关键CPU供给；先消除重复计算并把非本帧必需工作分批移出当前阶段。"
        sketch = "按输入版本缓存不变计算结果，对列表或节点只处理脏数据；把统计、预加载和非可见区域更新拆成有预算的后续批次，当前帧仅保留影响可见结果的最小集合。"
        preconditions = ["能够定义输入版本或脏标记", "延后任务不会破坏帧顺序、可见状态和生命周期"]
    elif category in {"gpu_long_task"}:
        change_type = "remove_redundant_work"
        summary = "Trace点位已落到GPU高耗时相关渲染入口；减少本帧不必要的绘制、离屏处理或资源更新，缩短提交给GPU的工作量。"
        sketch = "利用脏区和可见性跳过未变化节点，复用尺寸与格式稳定的渲染资源；把纹理上传或资源重建移到场景前，并保持内存上限和资源失效处理。"
        preconditions = ["源码入口确实构建或提交当前帧GPU工作", "可见性裁剪和资源复用不会改变合成结果"]
    else:
        change_type = "move_off_critical_path"
        summary = "Trace点位已定位到该源码符号，但片段未暴露唯一阻塞API；先拆分准备阶段与帧内提交阶段，减少关键路径同步工作。"
        sketch = "提取无副作用的数据准备函数并在场景前执行，保存不可变结果；帧入口只验证版本并提交。若静态检查发现IO、锁或Binder，再采用对应专用模式细化。"
        preconditions = ["准备结果可跨阶段保存", "提交前能够校验状态版本与生命周期"]
    change = {
        "source_id": source.get("source_id"),
        "change_type": change_type,
        "target_symbol": target,
        "change_summary": summary,
        "implementation_sketch": sketch,
        "preconditions": preconditions,
        "confidence": confidence,
        "evidence_signals": list(source.get("performance_signals", [])),
    }
    return {
        "source_refs": [source.get("source_id")],
        "code_changes": [change],
        "missing_code_context": [],
    }


def _decorate_solution_contract(
    item: Dict[str, Any],
    selected: Sequence[CauseAggregate],
    frames: Sequence[FrameRecord],
    patterns: Sequence[Mapping[str, Any]],
) -> None:
    """Add deterministic v2 recommendation semantics to legacy/model output."""
    primary = selected[0]
    frame = next((value for value in frames if value.frame_key == primary.frame_key), None)
    supporting = []
    if frame:
        supporting = [
            cause.root_cause_id
            for cause in sorted(frame.causes, key=lambda value: value.rank)
            if cause.actionable and cause.root_cause_id != primary.root_cause_id
        ]
    action_type = "other"
    code_changes = item.get("code_changes") or []
    if code_changes and isinstance(code_changes[0], Mapping):
        action_type = str(code_changes[0].get("change_type") or "other")
    target = item.get("target") or {}
    modification_target = str(target.get("component_hint") or "")
    if code_changes and isinstance(code_changes[0], Mapping):
        modification_target = str(code_changes[0].get("target_symbol") or modification_target)
    pattern = next((value for value in patterns if primary.category in value.get("categories", [])), None)
    pattern_id = str((pattern or {}).get("id") or primary.category)
    primary_domain = "harmony" if (pattern or {}).get("platform") == "harmony" else "android"
    fingerprint_payload = {
        "category": primary.category,
        "solution_pattern_id": item.get("solution_pattern_id") or pattern_id,
        "modification_target": modification_target,
        "action_type": action_type,
        "primary_domain": primary_domain,
    }
    marker = json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True)
    item["solution_fingerprint"] = hashlib.sha256(marker.encode("utf-8")).hexdigest()[:24]
    item["solution_pattern_id"] = pattern_id
    item["knowledge_refs"] = [pattern_id]
    item["official_knowledge_sources"] = list((pattern or {}).get("official_sources") or [])
    item["primary_root_cause_id"] = primary.root_cause_id
    item["supporting_root_cause_ids"] = supporting
    item["recommendation_status"] = (
        "conditional" if item.get("conditional_alternatives") else "confirmed"
    )
    item["recommendation_level"] = "code" if code_changes else "mechanism"
    item["primary_domain"] = primary_domain
    item["resource_effects"] = _resource_effects(primary.category, action_type)
    item["conflict_tags"] = _conflict_tags(primary.category, action_type)


def _resource_effects(category: str, action_type: str) -> Dict[str, str]:
    effects = {"cpu": "unknown", "memory": "unknown", "io": "unknown", "latency": "decrease"}
    if action_type == "cache":
        effects.update({"cpu": "decrease", "memory": "increase", "io": "decrease"})
    elif action_type in {"batch", "async_boundary", "move_off_critical_path"}:
        effects.update({"cpu": "neutral", "memory": "neutral", "io": "neutral"})
    elif action_type == "remove_redundant_work":
        effects.update({"cpu": "decrease", "memory": "neutral", "io": "neutral"})
    elif action_type == "scheduling" or category == "priority_inversion":
        effects.update({"cpu": "neutral", "memory": "neutral", "io": "neutral"})
    return effects


def _conflict_tags(category: str, action_type: str) -> List[str]:
    result = []
    if action_type == "cache":
        result.append("cache_memory_pressure")
    if action_type == "async_boundary":
        result.append("async_consistency")
    if action_type == "scheduling" or category == "priority_inversion":
        result.append("priority_seesaw")
    if category == "shader_compilation":
        result.append("precompile_storage_cost")
    return result


def _attach_reference_solutions(
    portfolio: Dict[str, Any], analysis: FrameAnalysisInput
) -> Dict[str, Any]:
    """Add one non-aggregating, non-benefit OSS reference suggestion per fallback-only frame."""
    solutions = list(portfolio.get("solutions", []))
    covered = {
        str(ref.get("frame_key"))
        for solution in solutions
        for ref in solution.get("root_cause_refs", [])
        if isinstance(ref, Mapping)
    }
    for frame in analysis.frames:
        if frame.frame_key in covered or any(cause.actionable for cause in frame.causes):
            continue
        fallback = next((cause for cause in frame.causes if cause.source == "oss_fallback"), None)
        if fallback is None:
            continue
        marker = json.dumps(
            {"category": fallback.category, "frame_key": frame.frame_key, "action": "diagnostic"},
            ensure_ascii=False,
            sort_keys=True,
        )
        solutions.append({
            "solution_id": "oss-reference-" + hashlib.sha256(marker.encode("utf-8")).hexdigest()[:16],
            "solution_fingerprint": hashlib.sha256(marker.encode("utf-8")).hexdigest()[:24],
            "generation_source": "oss_fallback_reference",
            "recommendation_status": "reference_only",
            "recommendation_level": "diagnostic",
            "primary_root_cause_id": "",
            "supporting_root_cause_ids": [],
            "primary_domain": "android",
            "title": fallback.name + "参考建议",
            "mechanism": "该内容仅来自OSS前端补位结论，根因尚未得到正式确认。",
            "target": {"layer": "Android system", "component_hint": "待正式根因确认后定位"},
            "actions": [{"step": 1, "change": "基于该OSS线索检查对应关键路径", "implementation_hint": "不得视为已确认改法"}],
            "root_cause_refs": [{"frame_key": frame.frame_key, "root_cause_id": ""}],
            "resource_effects": {"cpu": "unknown", "memory": "unknown", "io": "unknown", "latency": "unknown"},
            "conflict_tags": [],
            "scope": {"level": "frame", "key": frame.frame_key},
            "evidence_summary": {"affected_frames": 1, "affected_frame_keys": [frame.frame_key], "root_cause_count": 0, "sources": ["oss_fallback"], "sample_evidence": [fallback.evidence] if fallback.evidence else [], "root_causes": [fallback.name]},
            "estimated_result": {"optimizable_ms": {}, "fully_solved_frames": {}, "calculation_basis": "oss_fallback不参与收益估算", "per_frame_optimizable_ms": {}},
            "risks": ["根因尚未正式确认"], "validation": [], "missing_code_context": [], "source_refs": [], "code_changes": []
        })
    portfolio["solutions"] = solutions
    return portfolio


def _merge_frame_solutions(
    solutions: Sequence[Mapping[str, Any]],
    frames: Sequence[FrameRecord],
) -> List[Dict[str, Any]]:
    groups: Dict[Tuple[str, str, str], List[Mapping[str, Any]]] = {}
    order: List[Tuple[str, str, str]] = []
    for solution in solutions:
        refs = solution.get("root_cause_refs") or []
        signature = (str(solution.get("solution_fingerprint") or ""), "", "")
        if signature not in groups:
            order.append(signature)
        groups.setdefault(signature, []).append(solution)

    frame_by_key = {frame.frame_key: frame for frame in frames}
    merged = []
    for signature in order:
        members = groups[signature]
        item = dict(members[0])
        refs = _unique_dicts(
            ref
            for member in members
            for ref in member.get("root_cause_refs", [])
        )
        frame_keys = _unique(
            ref.get("frame_key") for ref in refs if isinstance(ref, Mapping)
        )
        per_frame = {}
        for member in members:
            per_frame.update(
                (member.get("estimated_result") or {}).get(
                    "per_frame_optimizable_ms", {}
                )
            )
        total_low = sum(float(value.get("low", 0)) for value in per_frame.values())
        total_high = sum(float(value.get("high", 0)) for value in per_frame.values())
        solved_low = sum(
            int((member.get("estimated_result") or {}).get("fully_solved_frames", {}).get("low", 0))
            for member in members
        )
        solved_high = sum(
            int((member.get("estimated_result") or {}).get("fully_solved_frames", {}).get("high", 0))
            for member in members
        )
        item["root_cause_refs"] = refs
        item["code_changes"] = _unique_dicts(
            change
            for member in members
            for change in member.get("code_changes", [])
            if isinstance(change, Mapping)
        )
        item["scope"] = _scope_for_frame_keys(frame_keys, frame_by_key)
        item["evidence_summary"] = {
            "affected_frames": len(frame_keys),
            "affected_frame_keys": frame_keys,
            "root_cause_count": len({ref.get("root_cause_id") for ref in refs}),
            "sources": sorted(
                {
                    source
                    for member in members
                    for source in (member.get("evidence_summary") or {}).get("sources", [])
                }
            ),
            "sample_evidence": _unique(
                evidence
                for member in members
                for evidence in (member.get("evidence_summary") or {}).get("sample_evidence", [])
            )[:5],
            "root_causes": _unique(
                cause
                for member in members
                for cause in (member.get("evidence_summary") or {}).get("root_causes", [])
            ),
        }
        item["estimated_result"] = {
            "optimizable_ms": {"low": round(total_low, 3), "high": round(total_high, 3)},
            "fully_solved_frames": {"low": solved_low, "high": solved_high},
            "calculation_basis": "逐帧估算后按相同建议归并",
            "per_frame_optimizable_ms": per_frame,
        }
        merged.append(item)
    return merged


def _scope_for_frame_keys(
    frame_keys: Sequence[str], frame_by_key: Mapping[str, FrameRecord]
) -> Dict[str, str]:
    selected = [frame_by_key[key] for key in frame_keys if key in frame_by_key]
    if len(selected) <= 1:
        return {"level": "frame", "key": frame_keys[0] if frame_keys else ""}
    apps = {item.app_name for item in selected}
    tests = {(item.app_name, item.test_scene_name) for item in selected}
    atoms = {
        (item.app_name, item.test_scene_name, item.atom_scene_operation)
        for item in selected
    }
    if len(apps) > 1:
        return {"level": "overview", "key": "all"}
    app = next(iter(apps))
    if len(tests) > 1:
        return {"level": "app", "key": app}
    _, test = next(iter(tests))
    if len(atoms) > 1:
        return {"level": "test_scene", "key": app + "::" + test}
    _, _, atom = next(iter(atoms))
    return {"level": "atom_operation", "key": app + "::" + test + "::" + atom}


def _normalized_text(value: Any) -> str:
    return "".join(str(value or "").lower().split())


def _fallback_target_hint(candidate: CauseAggregate) -> str:
    context = candidate.context_summary
    thread_names = context.get("thread_names") or []
    blocker = context.get("top_blocking_thread") or {}
    thread = thread_names[0] if thread_names else blocker.get("thread_name")
    return candidate.cause_name + ((" / " + str(thread)) if thread else "")


def _load_patterns(platform: str = "android16") -> List[Dict[str, Any]]:
    return KnowledgeRegistry.bundled(platform).cards


def _patterns_for_candidates(candidates, patterns):
    categories = {item.category for item in candidates}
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


def _unknown_categories(candidates, patterns):
    explicit_categories = {
        category
        for pattern in patterns
        if "*" not in pattern.get("categories", [])
        for category in pattern.get("categories", [])
    }
    return sorted(
        {item.category for item in candidates if item.category not in explicit_categories}
    )


def _primary_candidate_per_frame(
    candidates: Sequence[CauseAggregate],
) -> List[CauseAggregate]:
    by_frame: Dict[str, CauseAggregate] = {}
    for candidate in candidates:
        current = by_frame.get(candidate.frame_key)
        if current is None or candidate.cause_rank < current.cause_rank:
            by_frame[candidate.frame_key] = candidate
    return list(by_frame.values())


def _cause_ref(candidate: CauseAggregate) -> Dict[str, str]:
    return {
        "frame_key": candidate.frame_key,
        "root_cause_id": candidate.root_cause_id,
    }


def _cause_ref_key(candidate: CauseAggregate) -> Tuple[str, str]:
    return candidate.frame_key, candidate.root_cause_id


def _raw_cause_ref_key(value: Any) -> Tuple[str, str]:
    if not isinstance(value, Mapping):
        return "", ""
    return str(value.get("frame_key") or ""), str(value.get("root_cause_id") or "")


def _resolve_code_changes(
    changes: Sequence[Mapping[str, Any]], code_context: Mapping[str, Any]
) -> List[Dict[str, Any]]:
    """Attach trusted locations to model-authored edits; paths never come from the model."""
    sources = {
        str(source.get("source_id")): source
        for context in code_context.get("by_cause_ref", [])
        for source in context.get("sources", [])
        if source.get("source_id")
    }
    resolved = []
    for raw in changes:
        item = dict(raw)
        source = sources.get(str(item.get("source_id") or ""))
        if source:
            item["location"] = {
                "root_id": source.get("root_id"),
                "relative_path": source.get("relative_path"),
                "line": source.get("line"),
                "retrieval_anchor": source.get("anchor"),
            }
            item["location_basis"] = "RETRIEVED_SOURCE"
            item["retrieval_reason"] = source.get("retrieval_reason")
            item["retrieval_confidence"] = source.get("retrieval_confidence")
            item["parent_source_id"] = source.get("parent_source_id") or ""
            item["evidence_signals"] = list(source.get("performance_signals", []))
        resolved.append(item)
    return resolved


def _unique_dicts(values):
    result = []
    seen = set()
    for value in values:
        marker = json.dumps(value, ensure_ascii=False, sort_keys=True)
        if marker not in seen:
            seen.add(marker)
            result.append(value)
    return result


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


_SIGNAL_EXPLANATION_KEYWORDS = {
    "blocking_io": ("IO", "文件", "读取", "写入", "缓存", "异步", "read", "write"),
    "blocking_wait": ("等待", "唤醒", "阻塞", "wait", "sleep", "await", "join"),
    "lock_scope": ("锁", "临界区", "互斥", "lock", "synchronized"),
    "binder_sync": ("Binder", "IPC", "跨进程", "transact"),
    "sync_persistence": ("持久化", "落盘", "提交", "flush", "commit"),
}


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
