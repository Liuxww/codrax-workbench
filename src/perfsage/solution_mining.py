from __future__ import annotations

import json
import math
import hashlib
import re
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
from .diagnostics import PipelineDiagnostics, model_error_code
from .expert_playbooks import evaluate_expert_playbook
from .category_taxonomy import category_lineage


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
23. candidate_causes.expert_decision是程序根据确定性事实命中的专家分支。必须遵守该分支的mechanism、code_strategy、risks和global_prohibitions；不得把priority_inversion统一改写为“提高优先级”。
24. cpu_scheduling_delay表示Runnable等待，只能使用Runnable时长、优先级和Top5 CPU竞争事实；禁止读取或提及mean_supply。mean_supply只用于Running类问题。
25. sleep_blocking必须遵守expert_decision识别的等待原语。Sleeping不等于调用sleep；nativePollOnce/epoll_wait且无下游阻塞事实时必须保持消息循环、收益为0，不得生成忙轮询或伪代码改动。
26. gc_long_pause必须按gc_name和expert_decision区分显式GC、分配失败、Young、Full/压缩、time-to-suspend和HeapTaskDaemon并发CPU竞争。并发GC总时长不等于Stop-The-World暂停；不得统一建议对象池、扩大堆、手动GC、修改ART参数或压制HeapTaskDaemon。
27. jit_compilation必须区分普通应用CUJ、启动DEX布局、Profile交付失败、JIT code cache压力与system_server/boot classpath。Baseline Profile规则必须来自可重复CUJ，不能凭一个方法名手写；Startup Profile只用于启动DEX布局；不得统一speed编译所有包、关闭JIT或修改全局ART阈值。
28. compute_supply_shortage只允许使用Running期间的target_supply与baseline_supply；1表示大核满频等效供给。目标不低于基线时不得声称供给退化；不得写死频率、核心、affinity、priority或uclamp，应用周期工作优先使用正确生命周期的PerformanceHint Session。
29. phase_high_load必须以phase_name选择专家分支，phase_name本身就是Trace叶子事实，不得要求更细函数才能给建议。measure/layout/draw不得移到后台；dequeueBuffer、queueBuffer、Fence和SurfaceFlinger必须遵守BufferQueue与合成责任边界。
30. gpu_long_task必须先区分Fence、BufferQueue、应用GPU资源/填充率/Shader执行和SurfaceFlinger/HWC；GPU总时长、GPU型号不能证明责任。不得直接提频、扩缓冲、降画质或把Shader编译当作执行优化。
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
        diagnostics = PipelineDiagnostics()
        diagnostics.event(
            "workflow_start",
            "started",
            knowledge_platform=self.knowledge_platform,
            model_refinement_enabled=self.settings.enable_model_refinement,
            code_roots_configured=bool(code_roots),
        )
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
        try:
            analysis = FrameDataAdapter(jank_threshold_ms).build(frame_data)
        except Exception:
            diagnostics.event("input_contract", "failed", reason_code="INPUT_ADAPTER_ERROR")
            raise
        diagnostics.event(
            "input_contract",
            "passed",
            frame_count=analysis.frame_count,
            warning_count=len(analysis.warnings),
        )
        all_candidates = _primary_candidate_per_frame(analysis.cause_aggregates)
        all_candidates.sort(
            key=lambda item: -(item.total_attributed_ms or 0.0)
        )
        candidates = all_candidates[: self.max_model_refined_frames]
        fallback_candidates = all_candidates[self.max_model_refined_frames :]
        diagnostics.event(
            "candidate_selection",
            "completed",
            candidate_count=len(all_candidates),
            model_candidate_count=len(candidates),
            deterministic_candidate_count=len(fallback_candidates),
        )
        if not candidates:
            result = _attach_reference_solutions({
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
            diagnostics.event("workflow_complete", "completed", reason_code="NO_FORMAL_CANDIDATE", solution_count=len(result.get("solutions", [])))
            return diagnostics.attach(result)

        code_context: Dict[str, Any] = {}
        if code_roots:
            diagnostics.event("code_retrieval", "started")
            selected_index = code_index_path or self.settings.code_index_path or None
            code_context = LocalCodeWorkspace(
                code_roots,
                index_path=selected_index,
                max_anchors_per_cause=self.settings.max_code_anchors,
                max_hits_per_cause=self.settings.max_source_queries,
                max_related_hits_per_cause=self.settings.max_call_graph_queries,
                max_context_chars=self.settings.context_char_budget,
            ).build_context(candidates)
            diagnostics.event(
                "code_retrieval",
                "completed",
                source_hit_count=code_context.get("limits", {}).get("source_hit_count", 0),
                index_available=bool(code_context.get("limits", {}).get("index_available")),
            )
        else:
            diagnostics.event("code_retrieval", "skipped", reason_code="NO_CODE_ROOTS")
        historical_cases = _cases_for_candidates(candidates, self.case_library)
        diagnostics.event("knowledge_selection", "completed", historical_case_count=len(historical_cases), category_count=len({item.category for item in candidates}))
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
                diagnostics.event("solution_cache", "hit")
                result = _attach_reference_solutions(cached, analysis)
                diagnostics.event("workflow_complete", "completed", reason_code="CACHE_HIT", solution_count=len(result.get("solutions", [])))
                return diagnostics.attach(result)
            diagnostics.event("solution_cache", "miss")
        if not self.settings.enable_model_refinement:
            diagnostics.event("llm_call", "skipped", reason_code="MODEL_REFINEMENT_DISABLED")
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
            result = _attach_reference_solutions(portfolio, analysis)
            diagnostics.event("deterministic_fallback", "completed", solution_count=len(result.get("solutions", [])), reason_code="MODEL_REFINEMENT_DISABLED")
            diagnostics.event("workflow_complete", "completed", solution_count=len(result.get("solutions", [])))
            return diagnostics.attach(result)

        feedback = None
        raw: Dict[str, Any] = {}
        model_errors: List[str] = []
        validation_history: List[List[str]] = []
        attempt_count = 0
        for _ in range(self.settings.max_model_retries + 1):
            attempt_count += 1
            diagnostics.event("llm_call", "started", attempt=attempt_count, candidate_count=len(candidates))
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
                diagnostics.event("llm_call", "failed", attempt=attempt_count, reason_code=model_error_code(exc))
                feedback = ["模型调用失败或返回空内容，请重新输出完整JSON"]
                continue
            diagnostics.event(
                "llm_call",
                "completed",
                attempt=attempt_count,
                response_solution_count=len(raw.get("solutions", [])) if isinstance(raw, Mapping) else 0,
                latency_ms=(getattr(self.model, "last_response_metadata", {}) or {}).get("elapsed_ms"),
            )
            errors = validate_solution_selection(
                raw,
                candidates,
                self.patterns,
                code_context=code_context,
                historical_cases=historical_cases,
            )
            if not errors:
                diagnostics.event("llm_validation", "passed", attempt=attempt_count)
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
                result = _attach_reference_solutions(portfolio, analysis)
                diagnostics.event("portfolio_build", "completed", solution_count=len(result.get("solutions", [])), model_solution_count=len(candidates), deterministic_solution_count=len(fallback_candidates))
                diagnostics.event("workflow_complete", "completed", solution_count=len(result.get("solutions", [])))
                return diagnostics.attach(result)
            validation_history.append(errors)
            diagnostics.event("llm_validation", "failed", attempt=attempt_count, reason_code="LLM_OUTPUT_REJECTED", error_count=len(errors))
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
        result = _attach_reference_solutions(portfolio, analysis)
        diagnostics.event("deterministic_fallback", "completed", solution_count=len(result.get("solutions", [])), reason_code="LLM_ATTEMPTS_EXHAUSTED")
        diagnostics.event("workflow_complete", "completed", solution_count=len(result.get("solutions", [])))
        return diagnostics.attach(result)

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
        elif ref_keys and ref_keys[0] in allowed:
            candidate = allowed[ref_keys[0]]
            actionability_error = _actionability_error(solution, candidate.category)
            if actionability_error:
                errors.append("方案%d%s" % (index, actionability_error))
            expert_error = _expert_decision_error(solution, candidate)
            if expert_error:
                errors.append("方案%d%s" % (index, expert_error))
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
        abstain_from_code_change = bool(
            ref_keys
            and ref_keys[0] in allowed
            and _expert_decision(allowed[ref_keys[0]]).get("code_strategy")
            in {
                "preserve_idle_message_loop",
                "abstain_missing_target_supply",
                "abstain_missing_supply_facts",
            }
        )
        source_refs = solution.get("source_refs") or []
        if available_source_ids and not abstain_from_code_change:
            if not source_refs:
                errors.append("方案%d已有代码上下文但未引用source_refs" % index)
            elif any(source_id not in available_source_ids for source_id in source_refs):
                errors.append("方案%d引用了不存在的source_id" % index)
        code_changes = solution.get("code_changes") or []
        if available_source_ids and not code_changes and not abstain_from_code_change:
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
                "main_recommendation": "当前类别没有经过审核的专用干预模式；从真实Trace锚点定位同步边界，并按阻塞原语选择缓存、异步、锁范围或调度治理。",
                "candidate_actions": ["从调用栈首个真实业务符号定位阻塞原语，再选择对应的专用干预模式"],
                "required_checks": ["检查功能正确性、并发和生命周期风险"],
                "recovery_ratio": {"low": 0.1, "high": 0.3},
            },
        )
    code_details = _deterministic_code_details(candidate, code_context or {})
    expert = _expert_decision(candidate)
    abstain = expert.get("code_strategy") in {
        "preserve_idle_message_loop",
        "abstain_missing_target_supply",
        "abstain_missing_supply_facts",
    }
    return {
        "solution_id": "fallback-frame-%d" % index,
        "generation_source": (
            "deterministic_code_pattern"
            if code_details["code_changes"]
            else "deterministic_pattern"
        ),
        "title": candidate.cause_name + "优化建议",
        "root_cause_refs": [_cause_ref(candidate)],
        "mechanism": expert.get("mechanism") or _deterministic_mechanism(candidate, pattern),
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
                expert.get("actions") or _deterministic_actions(candidate, pattern), start=1
            )
        ],
        "recovery_ratio": {
            "low": 0.0 if abstain else float((pattern.get("recovery_ratio") or {}).get("low", 0.1)),
            "high": 0.0 if abstain else float((pattern.get("recovery_ratio") or {}).get("high", 0.3)),
            "basis": "ESTIMATED",
            "rationale": (
                "当前专家分支不支持安全的代码修改或收益估算。"
                if abstain
                else "确定性兜底：按当前帧归因耗时与perfsage_category模式区间估算。"
            ),
        },
        "risk_level": "medium",
        "risks": list(expert.get("risks") or pattern.get("required_checks", []))
        or ["需要检查功能正确性、并发和生命周期风险"],
        "validation": [],
        "missing_code_context": code_details["missing_code_context"],
        "source_refs": code_details["source_refs"],
        "code_changes": code_details["code_changes"],
        "case_refs": [],
        "conditional_alternatives": _deterministic_alternatives(candidate),
        "expert_decision": expert,
    }


def _deterministic_actions(candidate: CauseAggregate, pattern: Mapping[str, Any]) -> List[str]:
    actions = list(pattern.get("candidate_actions", [])[:3])
    context = candidate.context_summary
    if candidate.category == "sleep_blocking":
        stacks = " ".join(str(value) for value in context.get("call_stack_functions", []))
        blocker = context.get("top_blocking_thread") or {}
        name = str(blocker.get("thread_name") or "被等待线程")
        if any(token in stacks.lower() for token in ("future", ".get", "await", "join", "wait")):
            return [
                "取消主线程在%s上的同步等待；后台任务完成后通过带请求版本的回调或消息交付结果，主线程未就绪时使用明确的旧值或占位状态。" % stacks,
                "在宿主销毁、请求替换或超时时取消任务并丢弃过期回调，防止异步化后出现生命周期泄漏和旧结果覆盖。",
            ]
        io_time = _number(blocker.get("io_time")) or 0.0
        other = max((_number(blocker.get(key)) or 0.0) for key in ("running_time", "runnable_time", "sleep_time", "d_time"))
        if io_time > other:
            return [
                "%s主要处于IO等待，提高线程优先级不能缩短设备IO；取消主线程同步等待，并根据Top1文件语义选择场景前预取或带版本和失效条件的内存快照。" % name,
                "读取失败或快照未就绪时保留上一份有效值或明确降级值，禁止无限等待和永久缓存。",
            ]
        return [
            "Sleeping状态本身不能证明代码调用Thread.sleep；先从现有调用栈或源码锚点区分消息队列空闲、锁、Binder和结果等待，再选择事件驱动、异步结果交付或对应专用机制。",
        ]
    if candidate.category == "shader_compilation":
        resource = " ".join(str(value) for value in context.get("resource_names", []))
        stacks = " ".join(str(value) for value in context.get("call_stack_functions", []))
        evidence = (resource + " " + stacks).lower()
        if any(token in evidence for token in ("shaderc", "vkcreateshadermodule", "glsl", "spir-v")):
            return [
                "将稳定GLSL在构建期AOT编译为SPIR-V并随版本打包，帧内直接加载已编译模块；动态Shader或校验失败时才回退运行时编译。",
                "产物键至少包含应用版本、Shader源码版本和图形接口版本；设备相关管线缓存还必须包含GPU与驱动标识，并设置容量上限和失效处理。",
            ]
        if "finite" in evidence or "pipeline_set" in evidence:
            return [
                "只在场景前预热目标交互需要的有限Shader或管线集合，禁止启动时编译应用全部Shader。",
                "缓存键至少包含程序版本、GPU或驱动及Shader版本；设置容量上限、OTA/驱动变化失效和运行时编译回退。",
            ]
        return [
            "当前缺少Shader身份、图形API和源码入口，只能条件式评估构建期AOT或场景前有限预热；不得指定虚构Shader文件或断言一定使用Vulkan。",
            "任何编译产物都必须定义程序版本、设备/GPU/驱动和Shader版本兼容键，以及校验失败后的运行时回退。",
        ]
    if candidate.category != "priority_inversion":
        return actions
    return _expert_decision(candidate).get("actions") or actions


def _deterministic_mechanism(candidate: CauseAggregate, pattern: Mapping[str, Any]) -> str:
    if candidate.category == "sleep_blocking":
        return "先判定Sleeping对应的实际等待原语和被等待线程状态，再消除主线程同步依赖；线程处于Sleeping并不等同于代码调用sleep。"
    if candidate.category == "shader_compilation":
        return "把可稳定识别的Shader编译或有限管线准备移出首帧关键路径，并用版本化、设备兼容且可失效的产物替代现场编译。"
    expert = _expert_decision(candidate)
    if expert:
        return str(expert["mechanism"])
    return str(pattern.get("main_recommendation") or "必须定位可改变的同步边界和具体干预机制；不能把降低耗时本身当作建议。")


def _deterministic_alternatives(candidate: CauseAggregate) -> List[Dict[str, str]]:
    context = candidate.context_summary
    if candidate.category == "sleep_blocking" and not context.get("call_stack_functions"):
        return [{"condition": "源码确认存在主线程结果等待", "recommendation": "改为带版本和生命周期的异步结果交付；若只是MessageQueue正常空闲则不做优化。"}]
    if candidate.category == "shader_compilation" and not context.get("resource_names") and not context.get("call_stack_functions"):
        return [{"condition": "代码确认使用运行时Shader编译", "recommendation": "再选择构建期AOT或场景前有限预热，不能在当前证据下指定唯一实现。"}]
    return []


_CONCRETE_INTERVENTIONS = (
    "缓存", "预取", "批量", "异步", "移出", "队列", "快照", "失效", "回调",
    "拆锁", "锁外", "事件驱动", "优先级继承", "task profile", "调度组", "uclamp",
    "限流", "错峰", "预编译", "profile", "复用", "裁剪", "取消同步", "原子替换",
)


def _actionability_error(solution: Mapping[str, Any], category: str) -> str:
    actions = solution.get("actions") or []
    action_text = " ".join(
        str(item.get("change") or "") if isinstance(item, Mapping) else str(item)
        for item in actions
    )
    text = "%s %s" % (solution.get("mechanism") or "", action_text)
    vague_outcome = re.search(
        r"(?:减少|降低|缩减|优化|提升|提高|避免).{0,24}(?:耗时|占时|时延|性能|效率|阻塞)",
        text,
    )
    concrete = any(token.lower() in text.lower() for token in _CONCRETE_INTERVENTIONS)
    if vague_outcome and not concrete:
        return "只是复述优化目标，没有给出缓存、异步、锁、调度、预编译等具体干预机制"
    if category == "priority_inversion":
        priority_actions = ("优先级继承", "task profile", "调度组", "uclamp", "限流", "错峰", "取消同步", "移出")
        if not any(token.lower() in text.lower() for token in priority_actions):
            return "的优先级翻转建议没有给出有界继承、调度组、竞争治理或取消同步依赖等实际动作"
    return ""


def _expert_decision(candidate: CauseAggregate) -> Dict[str, Any]:
    return evaluate_expert_playbook(
        candidate.category,
        candidate.context_summary,
        candidate.sample_evidence,
        cause_name=candidate.cause_name,
        sources=candidate.sources,
    )


def _expert_decision_error(
    solution: Mapping[str, Any], candidate: CauseAggregate
) -> str:
    decision = _expert_decision(candidate)
    if not decision:
        return ""
    text = json.dumps(
        {
            "mechanism": solution.get("mechanism"),
            "actions": solution.get("actions"),
            "code_changes": solution.get("code_changes"),
        },
        ensure_ascii=False,
    )
    if candidate.category == "cpu_scheduling_delay" and (
        "mean_supply" in text.lower() or "供给不足" in text
    ):
        return "cpu_scheduling_delay的Runnable建议错误使用了仅属于Running的供给事实"
    terms = decision.get("required_action_terms") or []
    if terms and not any(str(term).lower() in text.lower() for term in terms):
        return "未遵守专家分支%s，缺少对应的实际干预机制" % decision["branch_id"]
    if re.search(r"(?:priority|优先级|uclamp)(?:\s|[=:：])*-?\d+", text, re.IGNORECASE):
        return "在没有产品实验依据时给出了唯一调度数值"
    return ""


def _deterministic_code_details(
    candidate: CauseAggregate, code_context: Mapping[str, Any]
) -> Dict[str, Any]:
    decision = _expert_decision(candidate)
    if decision.get("code_strategy") in {
        "preserve_idle_message_loop",
        "abstain_missing_target_supply",
        "abstain_missing_supply_facts",
    }:
        return {"source_refs": [], "code_changes": [], "missing_code_context": []}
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
        decision = _expert_decision(candidate)
        strategy = decision.get("code_strategy")
        if strategy == "shorten_binder_service_handler":
            change_type = "remove_redundant_work"
            summary = "当前源码锚点处于Running占主导的同步Binder路径；缩短服务端handler在回复前的计算、序列化和嵌套调用。"
            sketch = "把非返回值必需的统计和后处理移到reply之后；检查Parcel构造、复制和嵌套Binder，只保留形成当前返回值的最小工作，禁止持锁发起Binder调用。"
            preconditions = ["源码锚点属于真实AIDL服务实现或调用入口", "延后工作不改变接口可见语义"]
        elif strategy == "remove_binder_io_from_sync_path":
            change_type = "async_boundary"
            summary = "当前源码锚点处于IO或D状态占主导的同步Binder路径；把服务端IO移出同步回复，并取消主线程同步等待。"
            sketch = "读取改为场景前生成带版本快照，写入改为先更新内存态再合并落盘；调用方未就绪时使用明确降级，并处理死亡、超时和失效。"
            preconditions = ["能够定义缓存版本和一致性", "D状态真实资源不可见时保持条件式结论"]
        elif strategy == "resolve_nested_binder_wait":
            change_type = "async_boundary"
            summary = "当前源码锚点处于Sleep占主导的Binder处理路径；消除handler内的锁、结果等待或嵌套同步Binder链。"
            sketch = "检查wait、Future、锁和嵌套transact；可延后结果先回复最小必要状态，再以带版本回调交付，且不得在持锁状态调用Binder。"
            preconditions = ["源码能确认真实等待原语", "提前回复不改变接口一致性"]
        elif strategy == "split_binder_cpu_competition_from_pool_saturation":
            change_type = "async_boundary"
            summary = "当前源码锚点处于Runnable占主导的Binder线程集合；先移除主线程同步依赖，再区分CPU竞争与线程池排队。"
            sketch = "非本帧必需结果改为带版本回调或快照；无法异步时检查重叠CPU竞争和二次线程转交。只有队列与可重入性共同证明饱和后才评估线程池上限。"
            preconditions = ["能够确认同步返回语义", "没有排队事实时不得调整线程池大小"]
        else:
            change_type = "async_boundary"
            summary = "当前符号把同步Binder往返放在帧关键路径；改为提前请求或异步返回，并在主线程只提交已经就绪的结果。"
            sketch = "在生命周期前置阶段发起请求并保存带请求版本的结果；沿AIDL定位真实服务实现，按IO、锁、嵌套Binder或计算继续分流。"
            preconditions = ["调用结果不要求在同一栈帧内立即生效", "能够定义超时、死亡通知和陈旧回调丢弃策略"]
    elif category == "priority_inversion":
        decision = _expert_decision(candidate)
        strategy = decision.get("code_strategy")
        if strategy == "lock_scope_or_owned_pi_mutex":
            change_type = "lock_scope"
            summary = "该源码锚点位于优先级翻转的锁等待路径；先把IO、Binder和可预计算工作移出临界区，避免把提优传递到下一持锁者。"
            sketch = "以waiting_lock和当前锚点检索加锁/解锁边界；锁外准备不可变结果，锁内只校验版本并提交。只有源码确认native有所有者互斥锁且无法拆分时，才评估PI-capable mutex。"
            preconditions = ["源码能确认等待锁类型与临界区边界", "不得把Java monitor或semaphore假设为PI mutex"]
        elif strategy == "audit_binder_inheritance_boundary":
            change_type = "scheduling"
            summary = "该源码锚点处于同步Binder优先级翻转路径；确认事务继承是否到达真实处理线程，并消除服务端二次转交或下游同步等待。"
            sketch = "从caller/server/transaction定位同步transact与服务端入口；保留transaction priority inheritance，检查是否转交其他线程或继续等锁/IO。仅在节点全部事务均需最低服务等级时评估setMinSchedulerPolicy。"
            preconditions = ["源码确认是同步Binder而不是异步事务", "节点级或RT策略必须经过整机公平性审查"]
        elif strategy == "remove_sync_io_dependency":
            change_type = "async_boundary"
            summary = "该源码锚点等待的线程主要处于IO或不可中断状态；调度提优无效，应移除主线程同步结果依赖。"
            sketch = "沿锚点定位结果读取或提交边界，改为场景前预取、版本化快照或合并写入；主线程未就绪时使用明确降级，并处理失效、超时和生命周期。"
            preconditions = ["能定义未就绪降级和数据一致性", "D状态资源若不可见则保持条件式结论"]
        elif strategy == "bounded_task_scheduling":
            change_type = "scheduling"
            summary = "该源码锚点对应的被等待任务主要Runnable；将调度干预绑定到单笔任务，而不是永久提升线程。"
            sketch = "在任务入队/开始时应用已有且已评审的task profile，在完成、超时、取消和宿主销毁时恢复；同时限制重叠窗口非关键线程池并发，并检查下游同步等待。"
            preconditions = ["工作确实无法移出主线程依赖", "内部存在经过评审且可恢复的task profile接口"]
        elif strategy == "split_supply_from_compute":
            change_type = "scheduling"
            summary = "该源码锚点对应线程已在Running；用mean_supply与同场景基线区分供给不足和真实计算量，禁止统一提优。"
            sketch = "供给明显低于可比基线时，平台线程仅切换已有task profile；同应用周期产帧线程可建立PerformanceHintSession并上报实际时长。供给正常则在锚点消除重复计算或拆分非本帧工作。"
            preconditions = ["存在同场景可比供给或代码能证明周期工作语义", "没有基线时不得自造统一供给阈值"]
        else:
            change_type = "async_boundary"
            summary = "当前源码锚点只能定位同步依赖入口，阻塞线程事实不足以证明提优有效；按真实等待原语分流。"
            sketch = "检查该锚点下的wait、Binder、锁或结果获取；确认Runnable后才接入有界task profile，否则按IO、锁或事件等待机制移除同步依赖。"
            preconditions = ["需由已有源码确认等待原语", "不得在当前证据下给唯一优先级数值"]
    elif category == "sleep_blocking" or "blocking_wait" in signal_types:
        strategy = decision.get("code_strategy")
        if strategy == "replace_fixed_sleep_with_event":
            change_type = "async_boundary"
            summary = "当前源码使用固定sleep等待状态或执行退避；改为由生产者完成事件驱动下一步，主线程不阻塞，也不只是缩短sleep常量。"
            sketch = "生产者更新带版本状态后发送消息或回调；消费者重新校验请求版本。若原sleep用于节流，则调度下一次尝试并合并重复请求，超时、替换或宿主销毁时取消。"
            preconditions = ["源码能确认固定sleep的状态等待或节流语义", "能够定义完成事件、超时和取消"]
        elif strategy == "repair_condition_protocol_or_remove_main_wait":
            change_type = "async_boundary"
            summary = "当前源码通过条件变量或wait等待结果；修复谓词更新与通知协议，并移除主线程无限等待。"
            sketch = "生产者在同步域内先写状态再通知；等待方使用while重新检查谓词以处理虚假唤醒。主线程改为带版本消息接收，必须同步时使用有语义的超时和降级。"
            preconditions = ["能够定位共享谓词及全部写入点", "异步结果具备顺序、超时和生命周期语义"]
        elif strategy == "remove_or_shorten_sync_binder_wait":
            change_type = "async_boundary"
            summary = "当前源码在主线程执行同步Binder往返；非本帧结果改为提前请求或异步交付，必要同步路径只保留形成回复的最小工作。"
            sketch = "沿AIDL transaction定位服务实现；调用方保存请求版本并处理死亡、超时和旧回调。服务端将IO、嵌套Binder及非返回值计算移出reply前；无排队证据不改线程池。"
            preconditions = ["源码能确认同步transaction和返回值语义", "oneway仅在顺序与错误语义允许时使用"]
        elif strategy in {
            "remove_indirect_lock_wait_from_main",
            "locate_named_thread_lock_wait",
            "shrink_explicit_downstream_lock",
        }:
            change_type = "lock_scope"
            summary = "规则已将该D状态锁等待归入sleep_blocking；当前源码锚点用于消除主线程同步依赖并缩短真实锁域，不修改上游类别。"
            sketch = "先把非本帧必需结果改为带版本回调；再沿thread_name、waiting_lock和caller定位加锁/解锁边界，锁外准备结果，锁内只校验版本并提交。"
            preconditions = ["源码能够定位等待点或锁域", "统计列表不用于推测锁持有者链"]
        elif strategy in {"split_d_lock_from_uninterruptible_wait", "remove_uninterruptible_resource_dependency"}:
            change_type = "async_boundary"
            summary = "规则已确认sleep_blocking且关键线程D状态最长；当前源码锚点需区分锁等待与IO/驱动不可中断等待。"
            sketch = "有waiting_lock时定位临界区并移出锁内IO/Binder；否则沿提交资源定位D状态来源。两种情况都先移除主线程同步取结果。"
            preconditions = ["不能仅凭D状态假定用户态锁", "不得把该根因重分类为lock_contention"]
        elif strategy in {"remove_sleep_io_with_file_semantics", "remove_sleep_io_dependency"}:
            change_type = "async_boundary"
            summary = "被等待线程主要处于IO；取消主线程同步取结果，并在真实读写入口按文件语义选择版本快照或合并写入。"
            sketch = "读取在场景前发布带版本快照，主线程只取已就绪版本；写入进入有容量上限的单消费者队列。定义缓存失效、队列满、进程退出、失败恢复和未就绪降级。"
            preconditions = ["有文件事实时必须由源码区分read与write", "没有io_file时不得指定缓存或批量写"]
        elif strategy == "remove_wait_then_bound_runnable_scheduling":
            change_type = "scheduling"
            summary = "下游线程Runnable导致主线程等待；先移除同步结果依赖，无法移除时仅对单笔任务实施可恢复调度。"
            sketch = "任务完成后以带版本消息交付；必须同步时应用已有task profile，并在完成、超时、取消和宿主销毁时恢复，同时治理Top5非关键竞争任务。禁止读取mean_supply。"
            preconditions = ["代码证明工作无法前置或异步", "具备已评审且可恢复的task profile"]
        elif strategy == "shrink_running_result_workset":
            change_type = "remove_redundant_work"
            summary = "下游线程已在Running并执行回复前计算；只保留当前帧可见结果所需工作，复用不变结果并拆出后处理。"
            sketch = "用输入版本或脏标记跳过未变化节点；非返回值必需的统计、预加载和后处理放到结果交付后或有预算批次，主线程接收不可变版本结果。"
            preconditions = ["能定义结果版本或脏标记", "拆批不改变可见顺序和生命周期"]
        elif strategy == "flatten_nested_sleep_wait":
            change_type = "async_boundary"
            summary = "下游线程仍在等待更下游事件；沿真实源码调用边把多层同步转交改成可组合异步结果链。"
            sketch = "逐层定位Future、Condition、消息队列或嵌套Binder；正常队列空闲不修改，其余完成事件直接向原请求者传播请求版本、取消和错误，禁止依据统计列表编造链路。"
            preconditions = ["源码能确认真实下一等待原语", "异步链具备错误与取消传播"]
        else:
            change_type = "async_boundary"
            summary = "当前符号在帧关键路径同步等待其他线程结果；改为事件驱动交付，避免主线程阻塞等待，并保留超时降级。"
            sketch = "把等待前的数据准备封装为带版本任务，完成后通过回调或消息提交；主线程入口不调用wait、sleep或join，超时采用上一份有效状态并丢弃过期回调。"
            preconditions = ["结果允许跨消息循环交付", "能够识别请求版本和宿主生命周期"]
    elif category == "gc_long_pause":
        strategy = decision.get("code_strategy")
        if strategy == "remove_or_relocate_explicit_gc":
            change_type = "move_off_critical_path"
            summary = "当前GC名称或源码指向显式回收请求；移除交互关键路径对立即回收的依赖，确有阶段收缩契约时移到生命周期维护边界。"
            sketch = "定位System.gc、Runtime.getRuntime().gc或VMRuntime请求；普通业务路径删除调用并按真实宿主生命周期解除大对象引用。平台组件确需收缩时，在UI隐藏或操作完成后合并触发，禁止固定延时和轮询GC。"
            preconditions = ["源码确认该调用是本次显式GC入口", "删除或错峰后仍满足组件的资源收缩契约"]
        elif strategy == "shorten_time_to_suspend_blocker":
            change_type = "lifecycle"
            summary = "该GC主要线索是time-to-suspend；缩短线程到达安全挂起点前的长JNI、无界循环或大临界区，而不是调整GC堆参数。"
            sketch = "沿当前真实native/JNI入口把无界工作拆成可取消小段，缩短持锁和关键数组区间，并周期性返回普通JNI或受管代码边界；不要把长方法标成FastNative/CriticalNative。"
            preconditions = ["源码锚点能关联到GC挂起延迟窗口中的执行线程", "拆分不破坏原子性、异常和资源释放语义"]
        elif strategy == "reduce_allocation_failure_peak":
            change_type = "lifecycle"
            summary = "该GC由分配失败触发；在当前入口降低大数组、Bitmap或缓冲扩容峰值，并解除跨生命周期持有，而不是只扩大堆。"
            sketch = "按最终尺寸一次分配，避免循环扩容和重复格式转换；稳定尺寸缓冲仅在有容量上限时复用。检查集合、回调、缓存和静态引用，在宿主结束时解除，并避免同阶段保留新旧两份大资源。"
            preconditions = ["源码命中真实大分配、扩容或长期持有入口", "缓冲上限和生命周期可由现有业务语义定义"]
        elif strategy == "remove_hot_loop_allocation_churn":
            change_type = "remove_redundant_work"
            summary = "Young/Sticky GC指向短命对象抖动；消除该入口每帧或紧密循环中的重复构造，只复用尺寸稳定且生命周期明确的数据。"
            sketch = "检查循环内集合、装箱、字符串格式化、绘制对象和临时数组；不随帧变化的结果按宿主生命周期保存，变化数据用脏标记更新。仅当创建昂贵且命中率高时采用有上限、无全局锁的对象池。"
            preconditions = ["源码确认分配发生在每帧或紧密循环", "任何复用都能清理外部引用和跨帧可变状态"]
        elif strategy == "reduce_live_set_and_large_object_peak":
            change_type = "lifecycle"
            summary = "Full或压缩类GC更偏向存活集和大对象峰值；缩短跨页面、窗口或用户持有，并避免资源替换时新旧副本重叠。"
            sketch = "检查监听器、回调、集合、Bitmap和大缓冲所有者；在真实生命周期结束时解除引用。缓存按可重建成本设置容量和分级淘汰；新资源提交成功后立即释放旧资源，禁止无上限池化。"
            preconditions = ["源码能确认对象所有者与宿主生命周期", "释放和分级淘汰不会破坏并发可见性或用户隔离"]
        elif strategy == "avoid_work_burst_during_collector_transition":
            change_type = "move_off_critical_path"
            summary = "Collector transition与场景状态切换重叠；把非首帧必需的缓存重建、批量初始化和资源释放移到操作后的有预算维护批次。"
            sketch = "在前后台或页面切换入口只保留首帧依赖，其他任务按容量和时间预算分批并支持取消；业务代码不写死collector、heap growth或GC线程参数。"
            preconditions = ["源码能确认状态切换与批量工作的重叠入口", "错峰任务具有背压、取消和下一操作边界"]
        elif strategy == "reduce_concurrent_gc_cpu_pressure":
            change_type = "remove_redundant_work"
            summary = "HeapTaskDaemon在当前窗口消耗CPU，但不等于同等时长STW暂停；降低同期分配率和解码、扩容浪涌，保留Daemon及时回收。"
            sketch = "从当前入口移除循环临时对象、重复解码和逐步扩容；非本帧数据改为有界批次。禁止停止或永久降级HeapTaskDaemon，也不得把其全部运行时间计作可回收收益。"
            preconditions = ["源码锚点存在与该窗口重叠的分配或资源构建", "延后工作后仍满足内存水位和下一帧预算"]
        else:
            change_type = "other"
            summary = "当前只确认GC影响且源码锚点尚未证明触发类型；先在真实入口区分显式GC、循环分配、大对象峰值与生命周期持有，再选择唯一改法。"
            sketch = "检查当前叶子入口的System.gc、集合/数组/Bitmap构造、装箱、字符串格式化、重复解码和缓存持有；未命中时保持条件式建议，不新增对象池、堆大小或ART参数改动。"
            preconditions = ["当前源码命中只能作为候选入口，不能证明分配归属", "确认真实触发类型后才能生成具体代码修改"]
    elif category == "jit_compilation":
        strategy = decision.get("code_strategy")
        change_type = "move_off_critical_path"
        if strategy == "repair_profile_packaging_and_compilation":
            summary = "已有Profile交付或匹配失败证据；先修复产物打包、DEX校验和安装后编译链路，避免继续扩大Profile规则掩盖失效。"
            sketch = "检查release产物中的baseline.prof及对应DEX校验，修复variant合并和ProfileInstaller/安装交付；确认实际编译状态为speed-profile。Profile不匹配时重新从当前版本CUJ生成，禁止复用旧版本二进制Profile。"
            preconditions = ["证据明确指向Profile缺失或DEX不匹配", "修改目标是release/系统实际交付链路而非仅benchmark变体"]
        elif strategy == "generate_system_runtime_profile":
            summary = "JIT发生在system_server或boot classpath责任域；用多设备关键场景生成并聚合系统Profile，接入对应dexpreopt，而不是套用应用Baseline Profile插件。"
            sketch = "将真实关键操作涉及的方法纳入boot image或system server profile输入，按同一boot classpath版本聚合；保持Android 16默认speed-profile策略并检查模块class-loader context，禁止全局改为speed或关闭JIT。"
            preconditions = ["process_name或源码确认属于system_server/boot classpath", "平台构建链能更新对应Profile且保证版本校验"]
        elif strategy == "reduce_jit_code_cache_churn":
            summary = "证据指向JIT code cache回收或压力；减少动态生成、大量低复用代码路径和版本抖动，并把稳定CUJ交给Profile引导AOT。"
            sketch = "沿真实入口检查反射/动态代码生成、短生命周期ClassLoader或大量低复用变体；稳定路径由可重复CUJ生成Baseline Profile，不稳定路径保持按需执行。不得直接增大code cache或修改全局JIT阈值。"
            preconditions = ["证据明确包含JIT code cache回收而非普通GC", "源码能确认动态路径的生命周期或变体来源"]
        elif strategy == "baseline_and_startup_profile_for_launch":
            summary = "启动场景在关键窗口触发JIT；用启动CUJ生成Baseline Profile前移热点编译，并用其Startup Profile子集优化启动代码DEX布局。"
            sketch = "在profile生成模块复现真实启动入口并生成规则，不手写猜测方法列表；Baseline Profile随release交付给ART，Startup Profile仅保留启动必需路径并由R8布局到启动DEX。通知、深链等入口按真实占比有限覆盖。"
            preconditions = ["场景明确属于启动且可被确定性CUJ复现", "构建链支持Baseline Profile与R8 Startup Profile布局"]
        elif strategy == "baseline_profile_for_interaction_cuj":
            summary = "稳定交互场景在关键窗口触发JIT；为该真实CUJ生成最小Baseline Profile，让ART对命中路径执行基于Profile的AOT。"
            sketch = "以当前应用、用例和原子操作编写可重复profile生成旅程，从入口运行到首个稳定结果；由工具采集规则，不凭frame_func_info手写方法。限制在高频关键路径，保留低频动态路径JIT以控制安装时间和代码内存。"
            preconditions = ["该交互可稳定复现且跨版本仍有业务价值", "应用或预装模块的release构建能交付Profile"]
        else:
            change_type = "other"
            summary = "当前只有JIT影响时长，缺少可归属场景或运行时责任域；只能定位真实模块后选择应用Profile或系统dexpreopt，不能直接给编译参数。"
            sketch = "用process_name、场景和源码入口判断是应用CUJ、system_server还是boot classpath；应用路径生成最小Baseline Profile，系统路径进入对应系统Profile。无法确认时不写Startup Profile、speed过滤器或ART全局参数。"
            preconditions = ["当前源码锚点不等于被JIT编译方法", "必须先确认产物所有者和可重复关键场景"]
    elif category in {"shader_compilation"}:
        strategy = decision.get("code_strategy")
        change_type = "cache"
        if strategy == "build_stable_spirv_artifacts":
            summary = "当前源码在Vulkan关键窗口调用运行时GLSL编译工具；将稳定Shader移到构建期生成SPIR-V，动态或校验失败路径保留运行时回退。"
            sketch = "构建任务从真实Shader源生成SPIR-V并随版本打包；运行时按应用、Shader源码、API和编译选项校验。设备相关管线缓存另加GPU/驱动键、容量上限和淘汰。"
            preconditions = ["源码确认目标为稳定Vulkan GLSL而非动态生成", "构建链支持对应编译器并保留失败回退"]
        elif strategy == "prewarm_finite_scene_pipelines":
            summary = "当前场景首次使用才准备有限Shader或管线集合；在场景准备阶段按可见优先级分批预热，而非启动时全量编译。"
            sketch = "从真实创建入口登记本场景有限变体，放入有时间、数量和容量预算的可取消队列；缓存键覆盖应用/资源、Shader配置、GPU和驱动版本，失效或未完成时按需编译。"
            preconditions = ["源码能枚举场景真实有限变体", "预热具有取消点、预算和按需回退"]
        elif strategy == "deduplicate_identified_shader_variant":
            summary = "当前源码已定位真实Shader变体；消除相同版本键的重复源码构建、模块创建或管线准备，并限制动态组合数量。"
            sketch = "规范化真实变体键，对成功且兼容的模块或准备结果做有容量上限缓存；资源、源码、编译选项、GPU或驱动变化即失效，失败继续原按需路径。"
            preconditions = ["输入Shader身份能映射到当前源码入口", "可定义完整兼容键和生命周期"]
        else:
            change_type = "other"
            summary = "当前源码命中只能作为Shader创建入口候选，尚缺Shader身份或图形API；先在该入口复用已有标识建立可追溯变体键，不直接指定预编译实现。"
            sketch = "沿真实调用方确认图形API、Shader来源和创建参数；只有稳定有限集合才接入有预算预热，只有Vulkan运行时GLSL工具链才接入构建期SPIR-V，并统一定义容量、失效、取消和回退。"
            preconditions = ["不能从线程名或GPU型号推断图形API", "确认真实Shader身份前不创建新缓存"]
    elif category == "cpu_scheduling_delay":
        decision = _expert_decision(candidate)
        strategy = decision.get("code_strategy")
        if strategy == "remove_allocation_burst_before_scheduler_tuning":
            change_type = "remove_redundant_work"
            summary = "Top CPU竞争指向内存回收工作；先减少该源码入口在操作窗口内的临时分配和缓冲扩容，避免以永久提优掩盖回收压力。"
            sketch = "把循环内临时对象改为有容量上限、随宿主生命周期释放的复用缓冲；只更新脏数据，并将非必要trim/compact放到操作结束后的有界维护队列。"
            preconditions = ["源码锚点存在分配、扩容或批量释放行为", "延后维护后仍满足内存水位和OOM约束"]
        elif strategy == "prewarm_bounded_shader_variants":
            change_type = "cache"
            summary = "Top CPU竞争指向Shader编译；把目标场景真实使用的有限变体移到场景前准备，并复用兼容的编译产物。"
            sketch = "从当前入口收集有限变体键并进入有上限的预热队列；缓存键包含GPU、驱动、资源/应用版本和编译选项，失配或失败时回退现有编译路径。"
            preconditions = ["能够确定目标场景使用的Shader变体", "具备设备和版本维度的失效条件"]
        elif strategy == "avoid_runtime_compilation_collision":
            change_type = "move_off_critical_path"
            summary = "Top CPU竞争指向运行时编译；将稳定热路径纳入Profile或场景前准备，避免编译维护与关键交互重叠。"
            sketch = "确认该符号为稳定热路径后加入Baseline/Startup Profile候选；非紧急Profile处理移出交互窗口，保留动态路径JIT和产物失效回退。"
            preconditions = ["构建链支持Profile产物", "该路径跨版本和目标场景稳定命中"]
        elif strategy == "resolve_cpu_heavy_binder_transaction":
            change_type = "remove_redundant_work"
            summary = "Top CPU竞争来自Binder类线程；在真实transaction处理入口减少回复前的序列化、复制和重复计算，而不是扩大线程池。"
            sketch = "沿AIDL transaction定位服务实现，只保留形成返回值所需工作；稳定只读结果使用带版本、用户和权限边界的快照，非返回值必需的统计移到reply之后。"
            preconditions = ["源码锚点属于真实调用或服务处理入口", "没有排队证据时不得修改Binder线程池"]
        else:
            change_type = "move_off_critical_path"
            summary = "Top CPU线程对应的任务与关键线程Runnable窗口存在帧级竞争嫌疑；从线程或任务提交入口移走非本帧必需工作，并对同一任务池实施可恢复的并发预算。"
            sketch = "在任务入队点标注当前帧必需性；非必需任务进入有上限队列并在帧提交或操作结束后分批执行，相同键任务合并。交互结束、超时、取消和宿主销毁时恢复正常预算。"
            preconditions = ["线程名或源码能定位Thread/Executor任务入口", "帧级统计不作为精确重叠证明", "具体并发数由内部整机实验确定"]
    elif category == "compute_supply_shortage":
        strategy = decision.get("code_strategy")
        if strategy == "restore_running_supply_to_baseline_boundary":
            change_type = "scheduling"
            summary = "目标Running供给低于同义基线；在该任务真实生命周期内恢复供给边界，应用周期线程使用PerformanceHint Session，平台线程复用已有task profile。"
            sketch = "应用周期工作将共同完成一帧的长生命周期同进程线程加入Session，按真实deadline设置target并每周期reportActualWorkDuration，后台或结束时close；平台任务在入队时切换已有profile，完成、超时、取消和销毁时恢复。"
            preconditions = ["目标与基线供给来自同义帧且单位一致", "源码确认任务归属及应用/平台边界"]
        elif strategy == "reject_supply_tuning_and_reduce_compute_delta":
            change_type = "remove_redundant_work"
            summary = "目标Running供给不低于基线；禁止继续调度提振，改为在该入口减少相对基线新增调用、重复计算和数据规模。"
            sketch = "按输入版本或脏标记跳过未变化节点，把非本帧统计和预加载拆出；同时把供给对比冲突交上游复核，不把计算收益记成供给恢复。"
            preconditions = ["源码可与同义基线工作量比较", "目标供给确实不低于基线"]
        elif strategy == "use_deadline_driven_hint_for_periodic_work":
            change_type = "scheduling"
            summary = "缺少基线但源码属于长期周期渲染工作；使用deadline驱动的PerformanceHint Session表达需求，不写死频率或核心。"
            sketch = "创建Session时只包含同一应用线程组的长期线程，target取真实工作deadline并逐周期上报actual；线程集合变化用setThreads，后台、结束或销毁时close。"
            preconditions = ["源码确认周期工作和线程归属", "存在真实deadline且调用方能完整管理Session生命周期"]
        else:
            change_type = "other"
            summary = "当前供给事实不足以确定调度代码改法；该源码只作为任务责任入口，先移除非本帧工作，再由内部已有档位做可恢复调度。"
            sketch = "检查该入口的任务提交和生命周期；不可移除工作才选择应用Hint或平台task profile。禁止输出唯一priority、uclamp、频率或CPU核心。"
            preconditions = ["需要确认任务不可移出关键路径", "缺少可比供给时不能量化调度恢复边界"]
    elif category == "phase_high_load":
        strategy = decision.get("code_strategy")
        change_type = "remove_redundant_work"
        phase_changes = {
            "minimize_and_coalesce_input_work": (
                "该输入回调承担了非当前事件可见工作；保留手势边界并按事件序号合并连续状态更新。",
                "移除回调内IO、Binder、解析和全量重算；MOVE只提交最新有效状态，DOWN/UP/CANCEL完整保留，异步结果按事件序号丢弃陈旧值。",
                ["源码锚点属于真实输入回调", "合并不破坏手势状态机"],
            ),
            "replace_layout_animation_with_draw_properties": (
                "该动画阶段触发布局或每帧业务工作；可等价部分改为绘制属性并限制状态传播。",
                "将margin/padding/尺寸动画改为translation/scale/rotation/alpha；不可等价时限制requestLayout子树。每帧回调只更新预计算属性并在销毁时取消。",
                ["绘制属性能保持视觉、点击和无障碍语义", "不可替代的布局变化有最小子树边界"],
            ),
            "coalesce_view_tree_invalidations": (
                "该遍历入口同帧传播了重复布局或重绘请求；合并状态写入并缩小失效边界。",
                "把同一消息周期的属性和层级变化一次提交；区分requestLayout与invalidate，列表按稳定身份只更新变化项，禁止直接篡改框架脏标记。",
                ["能够识别同周期批量写入边界", "失效缩小后仍覆盖全部可见变化"],
            ),
            "eliminate_repeated_measure_passes": (
                "该measure叶子阶段已定位尺寸计算入口；减少相同约束下重复遍历和多遍测量。",
                "自定义onMeasure按MeasureSpec与内容版本复用纯尺寸结果；移除循环临时对象。真实层级存在weight/相对依赖时再扁平化，不能机械替换容器。",
                ["缓存键覆盖MeasureSpec和内容版本", "布局重构保持原测量约束"],
            ),
            "bound_layout_propagation": (
                "该layout入口传播范围过大；跳过未变化值触发并将布局变化限制到最小独立子树。",
                "状态setter先比较新旧值，批量节点变化一次提交；onLayout只放置变化节点，不执行IO/Binder/解析。动画优先绘制属性。",
                ["能确认未变化值和受影响子树", "跳过布局不造成错位或无障碍错误"],
            ),
            "reduce_display_list_rerecording": (
                "该draw/record入口重复记录DisplayList或执行复杂CPU绘制；缩小invalidate并复用不变绘制数据。",
                "onDraw/dispatchDraw移除Bitmap CPU重绘、路径重建和临时对象；缓存按尺寸、主题、资源和内容版本失效，只invalidate真实变化节点。",
                ["源码属于UI线程record而非GPU执行", "缓存失效覆盖全部视觉输入"],
            ),
            "reduce_renderthread_sync_payload": (
                "该RenderThread sync入口一次同步过多RenderNode、DisplayList或资源变化；仅提交可见脏节点。",
                "用版本和脏标记减少同帧RenderNode更新，大资源在场景前有界准备；沿syncAndDrawFrame区分CPU同步和后续Fence，禁止重复计量。",
                ["能识别本帧真实变化节点", "资源缓存具有容量和上下文丢失恢复"],
            ),
            "resolve_buffer_dequeue_backpressure": (
                "该dequeueBuffer入口等待空闲缓冲；稳定Surface配置并按VSync节奏消除生产过快或消费者未释放。",
                "避免尺寸/格式/usage每帧变化；合并尚未展示的陈旧状态。沿release fence确认GPU、SurfaceFlinger或HWC消费者，禁止先增加缓冲数。",
                ["源码属于真实BufferQueue生产者", "帧合并不丢失必须展示的状态"],
            ),
            "stabilize_and_pace_buffer_submission": (
                "该queueBuffer/Swap入口提交不稳定或队列堆积；稳定缓冲配置并只提交最新可见状态。",
                "保持尺寸、格式、dataspace和变换稳定，按VSync提交；检查Fence交接和消费者释放，发生背压时不在应用侧盲目扩队列。",
                ["源码命中真实提交边界", "Surface配置变化若为功能必需则不得消除"],
            ),
            "attribute_gpu_fence_before_change": (
                "该GPU completion入口只有Fence依赖；先确定应用GPU、SurfaceFlinger或DisplayHAL责任，再生成改动。",
                "使用Fence名、Layer和FrameTimeline flow定位生产者/消费者；责任未证明时不修改当前符号，应用GPU与系统合成分别进入专用分支。",
                ["Fence可关联到真实进程和Layer", "不得把等待时长全部计作当前模块收益"],
            ),
            "reduce_system_composition_complexity": (
                "该入口属于SurfaceFlinger/HWC合成；减少每帧Layer事务和导致client composition的组合。",
                "结合FrameTimeline区分SF CPU/GPU/DisplayHAL；在保持安全、裁剪和色彩语义下合并稳定Layer，减少透明重叠、旋转和虚拟显示回退。",
                ["源码与FrameTimeline确认系统合成责任", "HWC能力按设备配置处理"],
            ),
        }
        summary, sketch, preconditions = phase_changes.get(strategy, (
            "当前绘制叶子阶段尚未映射到唯一机制；保留真实点位并先补充标准化别名。",
            "确认属于input、measure/layout、draw/record、RenderThread、BufferQueue或系统合成后再改动，不要求更深Trace栈。",
            ["phase_name需要映射到已审核阶段", "不得用通用减少耗时替代机制"],
        ))
    elif category == "gpu_long_task":
        strategy = decision.get("code_strategy")
        gpu_changes = {
            "trace_fence_owner_before_gpu_change": ("other", "当前源码位于Fence等待边界；先沿FrameTimeline、Layer和Fence名称确定异步生产者，禁止跨进程猜改动。", "区分acquire/release/present fence；应用GPU、SurfaceFlinger和DisplayHAL分别路由，责任未证实时不改当前符号。", ["Fence能关联进程或Layer", "Fence可能属于更早帧"]),
            "pace_gpu_producer_and_resolve_consumer": ("async_boundary", "当前入口存在BufferQueue背压；按VSync合并陈旧帧并稳定Surface配置。", "保持尺寸/格式/usage稳定，只提交最新可见状态；沿release fence定位消费者，禁止先扩缓冲数。", ["源码属于真实生产者", "帧合并保持内容语义"]),
            "reduce_client_composition_fallback": ("remove_redundant_work", "当前源码属于SurfaceFlinger/HWC合成责任；减少Layer变化和client composition回退。", "用FrameTimeline确认SF CPU/GPU或DisplayHAL；在设备HWC能力内减少透明重叠、旋转和独立Layer，保留安全与色彩语义。", ["责任已由系统合成证据确认", "修改经过整机显示回归"]),
            "reuse_and_incrementally_upload_gpu_resources": ("cache", "当前入口重复上传GPU资源；复用稳定资源并只更新版本化脏区。", "缓存键覆盖资源版本、尺寸、格式、颜色空间和设备条件，设置容量、淘汰、上下文丢失重建和上传失败回退。", ["源码命中真实上传API", "资源生命周期和同步Fence明确"]),
            "reduce_overdraw_and_offscreen_blending": ("remove_redundant_work", "当前入口存在过度绘制或离屏混合；裁掉完全遮挡工作并缩小效果范围。", "移除重复背景，合并可等价saveLayer，限制模糊/阴影/透明范围；默认不降分辨率，画质档位仅作条件备选。", ["遮挡关系和混合语义可证明", "视觉结果保持一致"]),
            "reduce_shader_execution_cost": ("remove_redundant_work", "当前证据指向Shader执行而非编译；减少采样、动态分支和覆盖面积。", "从真实Shader入口减少重复采样和分支，将不随像素变化的计算前移到顶点/预计算数据；不能用预编译产物冒充执行收益。", ["真实Shader与当前提交关联", "精度和视觉误差可控"]),
        }
        change_type, summary, sketch, preconditions = gpu_changes.get(strategy, (
            "other", "当前只有GPU总耗时，源码锚点不足以证明应用、Fence或系统合成责任。", "沿phase、resource、process和提交API定位责任；未确认前不提频、不扩队列、不降画质、不虚构Shader或Layer。", ["必须先确认GPU责任域", "机型和GPU型号不构成代码归属证据"]
        ))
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
    expert = _expert_decision(primary)
    expert_branch_id = str(expert.get("branch_id") or "")
    if expert.get("code_strategy") in {
        "preserve_idle_message_loop",
        "abstain_missing_target_supply",
        "abstain_missing_supply_facts",
    }:
        item["source_refs"] = []
        item["code_changes"] = []
        item["missing_code_context"] = []
        item["recovery_ratio"] = {
            "low": 0.0,
            "high": 0.0,
            "basis": "ESTIMATED",
            "rationale": "当前专家分支不支持安全的代码修改或收益估算。",
        }
        code_changes = []
        action_type = "other"
        modification_target = str(target.get("component_hint") or "")
    primary_domain = "harmony" if (pattern or {}).get("platform") == "harmony" else "android"
    fingerprint_payload = {
        "category": primary.category,
        "solution_pattern_id": item.get("solution_pattern_id") or pattern_id,
        "modification_target": modification_target,
        "action_type": action_type,
        "primary_domain": primary_domain,
        "expert_branch_id": expert_branch_id,
    }
    marker = json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True)
    item["solution_fingerprint"] = hashlib.sha256(marker.encode("utf-8")).hexdigest()[:24]
    item["solution_pattern_id"] = pattern_id
    item["knowledge_refs"] = [pattern_id]
    if expert_branch_id:
        item["knowledge_refs"].append(expert_branch_id)
    item["official_knowledge_sources"] = list((pattern or {}).get("official_sources") or [])
    if expert:
        known_urls = {source.get("url") for source in item["official_knowledge_sources"]}
        item["official_knowledge_sources"].extend(
            source for source in expert.get("official_sources", [])
            if source.get("url") not in known_urls
        )
        item["expert_decision"] = expert
        item["aosp_source_evidence"] = list(expert.get("aosp_source_evidence") or [])
    item["reference_materials"] = _reference_materials(
        item["official_knowledge_sources"], item.get("aosp_source_evidence") or []
    )
    item["primary_root_cause_id"] = primary.root_cause_id
    item["category_lineage"] = expert.get("category_lineage") or [primary.category]
    item["accounting_category"] = primary.category
    item["supporting_root_cause_ids"] = supporting
    item["recommendation_status"] = "conditional" if (
        item.get("conditional_alternatives")
        or expert.get("recommendation_status") == "conditional"
    ) else "confirmed"
    item["recommendation_level"] = "code" if code_changes else "mechanism"
    item["primary_domain"] = primary_domain
    item["resource_effects"] = _resource_effects(primary.category, action_type)
    item["conflict_tags"] = _conflict_tags(primary.category, action_type)


def _reference_materials(
    documents: Sequence[Mapping[str, Any]], aosp_evidence: Sequence[Mapping[str, Any]]
) -> List[Dict[str, Any]]:
    """Make auditable, display-ready sources without exposing internal code."""
    result: List[Dict[str, Any]] = []
    seen = set()
    for source in documents:
        url = str(source.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        result.append({
            "kind": "documentation", "title": str(source.get("title") or "公开技术文档"),
            "url": url, "note": "机制参考",
        })
    for mechanism in aosp_evidence:
        mechanism_id = str(mechanism.get("id") or "android16_aosp")
        for source in mechanism.get("source_files") or []:
            url = str(source.get("url") or "")
            if not url or url in seen:
                continue
            seen.add(url)
            anchors = list(source.get("local_anchors") or [])
            symbols = [str(value.get("symbol")) for value in anchors if value.get("symbol")]
            lines = [str(value.get("line")) for value in anchors if value.get("line")]
            result.append({
                "kind": "aosp_source", "title": "AOSP Android 16 · " + str(source.get("path") or "source"),
                "url": url, "branch": str(source.get("branch") or "android16-release"),
                "path": str(source.get("path") or ""), "local_path": str(source.get("local_path") or ""),
                "mechanism_id": mechanism_id, "symbols": symbols, "lines": lines,
                "note": "Android 16 源码实现",
            })
    return result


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
    phase_names = context.get("phase_names") or []
    phase = phase_names[0] if phase_names else ""
    suffixes = [str(value) for value in (thread, phase) if value]
    return candidate.cause_name + ((" / " + " / ".join(suffixes)) if suffixes else "")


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
        if current is None:
            by_frame[candidate.frame_key] = candidate
            continue
        candidate_is_specialization = current.category in category_lineage(candidate.category)[:-1]
        current_is_specialization = candidate.category in category_lineage(current.category)[:-1]
        if candidate_is_specialization or (
            not current_is_specialization and candidate.cause_rank < current.cause_rank
        ):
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
    for io_file in context.get("io_files", []) or []:
        if isinstance(io_file, dict) and io_file.get("path"):
            io_file["semantic_resolution"] = (
                file_semantics.resolve(str(io_file["path"]))
                if file_semantics
                else {"resolution": "llm_required", "semantic_type": "unknown"}
            )
    expert = _expert_decision(candidate)
    if expert:
        value["expert_decision"] = expert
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
