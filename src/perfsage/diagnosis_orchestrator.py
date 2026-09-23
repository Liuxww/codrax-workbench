"""Hypothesis-driven diagnosis for one complete test case.

The orchestrator scans every lightweight frame but retrieves expensive Trace
facts only for a bounded set of representative frames.  Existing frame causes
are evidence; they are not the control flow of the analysis.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import json
import logging
from statistics import median
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .cross_frame_diagnosis import ProgressiveCrossFrameAnalyzer
from .frame_alignment import STATE_FIELDS
from .progressive_facts import call_tree_features, wakeup_tree_features
from .trace_context import TraceQuery, TraceQueryResult, execute_deduplicated_batch


LOGGER = logging.getLogger("perfsage.pipeline")
ANALYSIS_LOGGER = logging.getLogger("perfsage.analysis.local")


def configure_local_analysis_logging() -> None:
    """Emit evidence-bearing reasoning only to the current local console.

    These records deliberately use a separate logger so business names and
    evidence never enter the safe shared pipeline diagnostic handlers.
    """
    if ANALYSIS_LOGGER.handlers:
        return
    ANALYSIS_LOGGER.propagate = False
    ANALYSIS_LOGGER.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    from .diagnostics import ConsoleProgressFilter
    handler.addFilter(ConsoleProgressFilter())
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    ANALYSIS_LOGGER.addHandler(handler)


class DiagnosisInputError(ValueError):
    pass


def _records(value: Any) -> List[Dict[str, Any]]:
    if hasattr(value, "to_dict"):
        value = value.to_dict("records")
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        raise DiagnosisInputError("test-case tables must be DataFrames or list[dict]")
    if any(not isinstance(row, Mapping) for row in value):
        raise DiagnosisInputError("test-case table rows must be objects")
    return [dict(row) for row in value]


def _number(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _frame_key(row: Mapping[str, Any]) -> str:
    return "%s::%s" % (row.get("trace_path_id", ""), row.get("function_name", ""))


def _stable_id(prefix: str, value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return "%s_%s" % (prefix, hashlib.sha256(encoded).hexdigest()[:16])


def _cause_rows(row: Mapping[str, Any]) -> List[Dict[str, Any]]:
    context = row.get("perfsage_context") or {}
    if isinstance(context, str):
        try:
            context = json.loads(context)
        except json.JSONDecodeError:
            return []
    if not isinstance(context, Mapping):
        return []
    output = []
    for cause in context.get("root_causes", []):
        if not isinstance(cause, Mapping):
            continue
        label = str(cause.get("cause") or cause.get("root_cause") or "").strip()
        category = str(cause.get("perfsage_category") or "").strip()
        if not label and not category:
            continue
        output.append({
            "cause": label or category,
            "category": category,
            "source": str(cause.get("source") or ""),
            "impact_ms": _number(cause.get("impact_ms")),
        })
    return output


def _existing_baseline_key(row: Mapping[str, Any]) -> str:
    context = row.get("perfsage_context") or {}
    if isinstance(context, str):
        try:
            context = json.loads(context)
        except json.JSONDecodeError:
            return ""
    if not isinstance(context, Mapping):
        return ""
    comparison = context.get("comparison") or {}
    baseline = comparison.get("baseline_frame_key") or {}
    if not isinstance(comparison, Mapping) or not isinstance(baseline, Mapping):
        return ""
    if comparison.get("comparison_status") not in {None, "completed"}:
        return ""
    trace_path_id = str(baseline.get("trace_path_id") or "")
    function_name = str(baseline.get("function_name") or "")
    return "%s::%s" % (trace_path_id, function_name) if trace_path_id and function_name else ""


class DiagnosisOrchestrator:
    """Analyze one app/test case with bounded, evidence-directed retrieval."""

    schema_version = "test_case_diagnosis/0.1"

    def __init__(self, trace_provider: Any = None, *, max_hypotheses: int = 3,
                 max_representatives: int = 3, query_batch_size: int = 32,
                 history_analyzer: Any = None) -> None:
        self.trace_provider = trace_provider
        self.max_hypotheses = min(3, max(1, int(max_hypotheses)))
        self.max_representatives = min(3, max(1, int(max_representatives)))
        self.query_batch_size = max(1, int(query_batch_size))
        self.history_analyzer = history_analyzer
        self._alignment = ProgressiveCrossFrameAnalyzer()._align_operations
        configure_local_analysis_logging()

    def analyze_test_case(self, context: Mapping[str, Any]) -> Dict[str, Any]:
        analysis_trace: List[Dict[str, Any]] = []
        self._trace(
            analysis_trace, "frame_alignment", "开始帧匹配",
            "按应用、用例、trial和操作分组，利用输入事件、生命周期、已有匹配先验和单调序列对齐目标与基线帧。",
            next_step="执行分组后的带状单调序列对齐",
        )
        prepared = self._prepare(context)
        alignment_summary = self._alignment_summary(prepared["alignments"])
        self._trace(
            analysis_trace, "frame_alignment", "完成帧匹配",
            "共处理%d个trial/操作组，匹配%d对帧：高置信度%d对、中置信度%d对、低置信度%d对；目标侧%d帧未匹配。" % (
                alignment_summary["group_count"], alignment_summary["matched_frame_count"],
                alignment_summary["quality_counts"].get("high", 0),
                alignment_summary["quality_counts"].get("medium", 0),
                alignment_summary["quality_counts"].get("low", 0),
                alignment_summary["unmatched_target_frame_count"],
            ),
            next_step="检查输入质量并扫描完整用例中的异常信号",
        )
        LOGGER.info(json.dumps({
            "stage": "test_case_diagnosis", "status": "started",
            "app_name": prepared["scope"]["app_name"],
            "test_scene_name": prepared["scope"]["test_scene_name"],
            "target_frame_count": len(prepared["target_frames"]),
            "baseline_frame_count": len(prepared["baseline_frames"]),
        }, ensure_ascii=False, sort_keys=True))

        quality = self._data_quality(prepared)
        self._trace(analysis_trace, "input_check", "检查输入",
                    "目标%d帧、基线%d帧，目标%d个trial、基线%d个trial；可比性为%s。" % (
                        len(prepared["target_frames"]), len(prepared["baseline_frames"]),
                        len(quality["target_trial_ids"]), len(quality["baseline_trial_ids"]),
                        quality["status"]),
                    next_step="扫描完整用例中的轻量异常信号")
        observations = self._observe(prepared)
        self._trace(analysis_trace, "observation_scan", "完成全量轻扫",
                    "扫描全部目标帧后发现%d类值得关注的现象。" % len(observations),
                    next_step="将相关现象转换为待验证假设")
        for observation in observations:
            self._trace(
                analysis_trace, "observation", "注意到",
                "%s；影响%d个丢帧、覆盖%d个trial。" % (
                    observation["description"], observation["affected_jank_frames"],
                    len(observation["trial_ids"])),
                observation_id=observation["observation_id"],
                next_step="评估其影响、复现性、版本差异和可取证性",
            )
        hypotheses = self._build_hypotheses(observations, prepared)
        for rank, hypothesis in enumerate(hypotheses, 1):
            hypothesis["priority_rank"] = rank
            hypothesis["investigation_status"] = (
                "selected" if rank <= self.max_hypotheses else "deferred"
            )
            self._trace(
                analysis_trace, "hypothesis_ranking", "提出候选假设",
                "优先级%d，评分%.2f：%s" % (rank, hypothesis["score"], hypothesis["statement"]),
                hypothesis_id=hypothesis["hypothesis_id"],
                decision=hypothesis["investigation_status"],
                next_step=("选择代表帧并探查%s" %
                           (hypothesis["evidence_plan"]["fact_type"] or "现有轻量事实")
                           if hypothesis["investigation_status"] == "selected"
                           else "本轮暂缓，保留候选等待更高优先级问题完成"),
            )
        selected = hypotheses[:self.max_hypotheses]
        for hypothesis in selected:
            plan = hypothesis["evidence_plan"]
            self._trace(
                analysis_trace, "evidence_plan", "准备探查",
                "%s；选择%d个代表帧，原因：%s。" % (
                    hypothesis["statement"], len(plan["representative_frame_keys"]),
                    plan["reason"]),
                hypothesis_id=hypothesis["hypothesis_id"],
                fact_type=plan["fact_type"],
                next_step=("调用Trace事实接口" if plan["fact_type"] else "使用已有轻量事实完成判断"),
            )
        evidence, retrieval = self._collect_evidence(selected, prepared)
        issue_cases = []
        for hypothesis in selected:
            hypothesis_evidence = evidence.get(hypothesis["hypothesis_id"], [])
            available_count = sum(item.get("status") == "available" for item in hypothesis_evidence)
            self._trace(
                analysis_trace, "evidence_result", "完成取证",
                "%s共请求%d项深度事实，成功提取%d项。" % (
                    hypothesis["statement"], len(hypothesis_evidence), available_count),
                hypothesis_id=hypothesis["hypothesis_id"],
                next_step="比较目标与基线事实并验证假设",
            )
            case = self._verify(hypothesis, hypothesis_evidence, prepared)
            issue_cases.append(case)
            deep = (case.get("evidence") or {}).get("discriminating_fact")
            if deep:
                self._trace(
                    analysis_trace, "evidence_extraction", "提取到关键证据",
                    deep["summary"], hypothesis_id=hypothesis["hypothesis_id"],
                    next_step="使用完整用例的轻量特征核算影响范围",
                )
            self._trace(
                analysis_trace, "hypothesis_verdict", "形成判断",
                "%s：%s；完整用例中命中%d个丢帧。" % (
                    case["title"], case["status"], case["impact"]["affected_jank_frames"]),
                hypothesis_id=hypothesis["hypothesis_id"], status=case["status"],
                next_step=self._next_step(case),
            )
        history = self.history_analyzer.analyze(context) if self.history_analyzer else {
            "issue_cases": [], "diagnostics": {"status": "not_configured"}
        }
        result = {
            "schema_version": self.schema_version,
            "mode": "single_test_case_active_diagnosis",
            "scope": prepared["scope"],
            "data_quality": quality,
            "alignment_summary": alignment_summary,
            "analysis_trace": analysis_trace,
            "observations": observations,
            "hypotheses": hypotheses,
            "issue_cases": issue_cases,
            "history_observations": list(history.get("issue_cases", [])),
            "summary": {
                "target_frame_count": len(prepared["target_frames"]),
                "baseline_frame_count": len(prepared["baseline_frames"]),
                "target_jank_count": len(prepared["target_jank"]),
                "observation_count": len(observations),
                "hypothesis_count": len(hypotheses),
                "investigated_hypothesis_count": len(selected),
                "deferred_hypothesis_count": max(0, len(hypotheses) - len(selected)),
                "confirmed_count": sum(item["status"] == "confirmed" for item in issue_cases),
                "suspected_count": sum(item["status"] == "suspected" for item in issue_cases),
                "needs_review_count": sum(item["status"] == "needs_review" for item in issue_cases),
                "trace_query_count": retrieval["query_count"],
                "model_calls": 0,
            },
            "diagnostics": {"retrieval": retrieval, "history": history.get("diagnostics", {})},
        }
        LOGGER.info(json.dumps({"stage": "test_case_diagnosis", "status": "completed",
                                **result["summary"]}, ensure_ascii=False, sort_keys=True))
        return result

    @staticmethod
    def _alignment_summary(alignments: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        quality = Counter()
        matched = 0
        unmatched_target = 0
        unmatched_baseline = 0
        for bundle in alignments:
            alignment = bundle.get("alignment") or {}
            matches = alignment.get("matches") or []
            matched += len(matches)
            quality.update(str(item.get("quality") or "unknown") for item in matches)
            unmatched_target += len(alignment.get("unmatched_target_frame_keys") or [])
            unmatched_baseline += len(alignment.get("unmatched_baseline_frame_keys") or [])
        return {
            "group_count": len(alignments), "matched_frame_count": matched,
            "quality_counts": dict(quality),
            "unmatched_target_frame_count": unmatched_target,
            "unmatched_baseline_frame_count": unmatched_baseline,
        }

    @staticmethod
    def _trace(storage: List[Dict[str, Any]], step: str, label: str, message: str,
               *, next_step: str, **details: Any) -> None:
        def compact(value):
            # Progress/audit events explain the decision path; full affected
            # frame inventories already live in findings and evidence artifacts.
            # Repeating thousands of IDs here creates multi-megabyte log lines
            # and makes JSON serialization a pipeline bottleneck.
            if isinstance(value, list):
                if len(value) > 12:
                    return {"count": len(value), "sample": [compact(item) for item in value[:3]]}
                return [compact(item) for item in value]
            if isinstance(value, Mapping):
                return {key: compact(item) for key,item in value.items()}
            return value
        details=compact(details)
        event = {
            "sequence": len(storage) + 1, "step": step, "label": label,
            "message": message, "next_step": next_step, "status": "running", **details,
        }
        storage.append(event)
        ANALYSIS_LOGGER.info(json.dumps({
            "stage": "test_case_analysis_trace", "status": "running", **event,
        }, ensure_ascii=False, sort_keys=True))

    @staticmethod
    def _next_step(case: Mapping[str, Any]) -> str:
        status = case.get("status")
        if status == "confirmed":
            return "将已确认问题及全量影响范围交给方案生成，并保留代表帧供审查"
        if status == "suspected":
            return "保留明确怀疑对象；补充能区分候选解释的证据后再决定是否修改"
        if status == "needs_review":
            return "交由人工确认该样本是否有效，确认后再扩大扫描"
        return "停止该假设，转向下一候选问题"

    @staticmethod
    def _data_quality(data: Mapping[str, Any]) -> Dict[str, Any]:
        target_trials = sorted({str(row.get("test_scene_trial_id") or "")
                                for row in data["target_frames"] if row.get("test_scene_trial_id") is not None})
        baseline_trials = sorted({str(row.get("test_scene_trial_id") or "")
                                  for row in data["baseline_frames"] if row.get("test_scene_trial_id") is not None})
        warnings = []
        if not data["baseline_frames"]:
            warnings.append("baseline_frames_missing")
        if len(target_trials) < 2:
            warnings.append("single_target_trial")
        if set(target_trials) != set(baseline_trials):
            warnings.append("trial_sets_differ")
        return {
            "status": "comparable" if not warnings else "limited",
            "target_trial_ids": target_trials, "baseline_trial_ids": baseline_trials,
            "warnings": warnings,
        }

    def _prepare(self, context: Mapping[str, Any], *, align=True) -> Dict[str, Any]:
        if not isinstance(context, Mapping):
            raise DiagnosisInputError("operation_context must be an object")
        target, baseline = context.get("target") or {}, context.get("baseline") or {}
        if not isinstance(target, Mapping) or not isinstance(baseline, Mapping):
            raise DiagnosisInputError("target and baseline must be objects")
        values = {}
        for side, source in (("target", target), ("baseline", baseline)):
            for table in ("frames", "jank_frames", "events", "operations"):
                values["%s_%s" % (side, table)] = _records(source.get(table, []))
        # Keep concise internal names for the two tables used repeatedly by
        # the diagnosis loop; external provider/table names stay unchanged.
        values["target_jank"] = values["target_jank_frames"]
        values["baseline_jank"] = values["baseline_jank_frames"]
        if not values["target_frames"]:
            raise DiagnosisInputError("target.frames must not be empty")
        scopes = {(str(row.get("app_name") or ""), str(row.get("test_scene_name") or ""))
                  for row in values["target_frames"]}
        scopes.discard(("", ""))
        if len(scopes) != 1:
            raise DiagnosisInputError(
                "analyze_test_case requires exactly one app_name + test_scene_name; got %d" % len(scopes)
            )
        app, scene = next(iter(scopes))
        baseline_scopes = {(str(row.get("app_name") or ""), str(row.get("test_scene_name") or ""))
                           for row in values["baseline_frames"]}
        if baseline_scopes and baseline_scopes != {(app, scene)}:
            raise DiagnosisInputError("baseline frames must belong to the same test case")
        # Existing matches are strong priors, not ground truth: their measured
        # precision is high but imperfect.  Event/lifecycle/sequence evidence
        # may overturn a contradictory prior while uncovered gaps are filled.
        priors = {_frame_key(row): _existing_baseline_key(row)
                  for row in values["target_jank"] if _existing_baseline_key(row)}
        for row in values["target_frames"]:
            baseline_key = priors.get(_frame_key(row))
            if baseline_key:
                row["_prior_baseline_frame_key"] = baseline_key
        alignments = self._alignment(
            values["target_frames"], values["baseline_frames"],
            values["target_events"], values["baseline_events"],
        ) if align else []
        matches = {}
        for bundle in alignments:
            for match in bundle["alignment"]["matches"]:
                matches[match["target_frame_key"]] = match
        values.update({
            "scope": {"app_name": app, "test_scene_name": scene},
            "alignments": alignments,
            "matches": matches,
            "target_by_key": {_frame_key(row): row for row in values["target_frames"]},
            "baseline_by_key": {_frame_key(row): row for row in values["baseline_frames"]},
            "target_jank_keys": {_frame_key(row) for row in values["target_jank"]},
        })
        return values

    def _observe(self, data: Mapping[str, Any]) -> List[Dict[str, Any]]:
        groups: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

        def add(signature, kind, frame, magnitude, description, baseline_key=None, metadata=None):
            key = tuple(signature)
            item = groups.setdefault(key, {
                "observation_id": _stable_id("obs", signature), "kind": kind,
                "signature": list(signature), "description": description,
                "frame_keys": [], "baseline_frame_keys": [], "trial_ids": set(),
                "magnitudes": [], "metadata": dict(metadata or {}),
            })
            frame_key = _frame_key(frame)
            if frame_key not in item["frame_keys"]:
                item["frame_keys"].append(frame_key)
            if baseline_key and baseline_key not in item["baseline_frame_keys"]:
                item["baseline_frame_keys"].append(baseline_key)
            item["trial_ids"].add(str(frame.get("test_scene_trial_id") or ""))
            item["magnitudes"].append(float(magnitude))

        for jank in data["target_jank"]:
            target_key = _frame_key(jank)
            frame = data["target_by_key"].get(target_key, jank)
            op = (frame.get("operation_ordinal"), frame.get("atom_scene_operation"))
            match = data["matches"].get(target_key)
            baseline_key = match.get("baseline_frame_key") if match else None
            baseline = data["baseline_by_key"].get(baseline_key) if baseline_key else None
            if baseline:
                delta = _number(frame.get("function_cost")) - _number(baseline.get("function_cost"))
                if delta >= 1.0:
                    add(("frame_duration_shift",) + op, "frame_duration_shift", frame, delta,
                        "%s中匹配帧耗时集中增加" % (op[1] or "当前操作"), baseline_key,
                        {"metric": "function_cost", "threshold_ms": 1.0})
                if frame.get("is_display") is False and baseline.get("is_display") is True:
                    add(("display_loss",) + op, "display_loss", frame, 1.0,
                        "%s中目标帧由送显变为未送显" % (op[1] or "当前操作"), baseline_key)
                for field in STATE_FIELDS:
                    if field not in frame or field not in baseline:
                        continue
                    difference = _number(frame.get(field)) - _number(baseline.get(field))
                    threshold = max(1.0, abs(_number(baseline.get(field))) * 0.5)
                    if difference >= threshold:
                        add(("scheduler_shift", field) + op, "scheduler_shift", frame, difference,
                            "%s中%s相对匹配基线集中增加" % (op[1] or "当前操作", field),
                            baseline_key, {"metric": field, "threshold_ms": threshold})
            else:
                add(("unmatched_jank",) + op, "unmatched_jank", frame,
                    _number(frame.get("function_cost")),
                    "%s中出现无法与基线可靠对应的丢帧" % (op[1] or "当前操作"))
            for cause in _cause_rows(jank):
                add(("existing_cause", cause["category"], cause["cause"]) + op,
                    "existing_cause", frame, cause["impact_ms"] or _number(frame.get("function_cost")),
                    "%s在多个帧中重复出现" % cause["cause"], baseline_key,
                    {"cause": cause["cause"], "category": cause["category"],
                     "source": cause["source"]})

        # Lifecycle order is a test-case observation, not a causal conclusion.
        def lifecycle_sequences(rows):
            grouped = defaultdict(list)
            for row in rows:
                status = str(row.get("status") or "").lower()
                if status in {"start", "resume", "pause", "stop"}:
                    key = (str(row.get("test_scene_trial_id") or ""),
                           row.get("operation_ordinal"), row.get("atom_scene_operation"))
                    grouped[key].append(row)
            return {key: [str(row.get("status") or "").lower() for row in
                          sorted(rows, key=lambda value: _number(value.get("timestamp")))]
                    for key, rows in grouped.items()}

        target_lifecycle = lifecycle_sequences(data["target_events"])
        baseline_lifecycle = lifecycle_sequences(data["baseline_events"])
        for lifecycle_key in sorted(set(target_lifecycle) & set(baseline_lifecycle), key=str):
            target_sequence = target_lifecycle[lifecycle_key]
            baseline_sequence = baseline_lifecycle[lifecycle_key]
            if target_sequence == baseline_sequence:
                continue
            trial, ordinal, operation_name = lifecycle_key
            frames = [row for row in data["target_jank"]
                      if str(row.get("test_scene_trial_id") or "") == trial
                      and row.get("operation_ordinal") == ordinal]
            for frame in frames:
                add(("lifecycle_shape_change", ordinal, operation_name),
                    "lifecycle_shape_change", frame, 1.0,
                    "%s中生命周期执行顺序发生变化" % (operation_name or "当前操作"),
                    metadata={"target_sequence": target_sequence,
                              "baseline_sequence": baseline_sequence})

        output = []
        total_trials = len({str(row.get("test_scene_trial_id") or "") for row in data["target_frames"]})
        total_jank = max(1, len(data["target_jank_keys"]))
        for item in groups.values():
            trials = sorted(value for value in item.pop("trial_ids") if value)
            magnitudes = item.pop("magnitudes")
            item["trial_ids"] = trials
            item["affected_jank_frames"] = len(item["frame_keys"])
            item["median_magnitude"] = median(magnitudes) if magnitudes else 0.0
            item["coverage_ratio"] = round(len(item["frame_keys"]) / total_jank, 4)
            item["trial_coverage_ratio"] = round(len(trials) / max(1, total_trials), 4)
            output.append(item)
        return sorted(output, key=lambda item: (-item["affected_jank_frames"], item["description"]))

    def _build_hypotheses(self, observations: Sequence[Mapping[str, Any]],
                          data: Mapping[str, Any]) -> List[Dict[str, Any]]:
        output = []
        for observation in observations:
            kind = observation["kind"]
            impact = min(40.0, observation["coverage_ratio"] * 100.0)
            repeatability = min(20.0, observation["trial_coverage_ratio"] * 20.0)
            strength = min(20.0, max(0.0, _number(observation["median_magnitude"])) * 2.0)
            baseline_quality = 10.0 if observation["baseline_frame_keys"] else 2.0
            actionability = 10.0 if kind in {"existing_cause", "scheduler_shift", "frame_duration_shift"} else 6.0
            score_parts = {
                "impact": round(impact, 2), "repeatability": round(repeatability, 2),
                "regression_strength": round(strength, 2),
                "baseline_evidence": baseline_quality, "actionability": actionability,
            }
            hypothesis_id = _stable_id("hyp", observation["signature"])
            fact_type = self._fact_type(observation)
            representatives = self._representatives(observation, data)
            output.append({
                "hypothesis_id": hypothesis_id,
                "observation_ids": [observation["observation_id"]],
                "kind": kind, "statement": self._statement(observation),
                "score": round(sum(score_parts.values()), 2), "score_parts": score_parts,
                "evidence_plan": {
                    "fact_type": fact_type,
                    "reason": self._evidence_reason(kind, fact_type),
                    "representative_frame_keys": representatives,
                },
                "impact_candidate_frame_keys": list(observation["frame_keys"]),
                "baseline_frame_keys": list(observation["baseline_frame_keys"]),
                "trial_ids": list(observation["trial_ids"]),
                "metadata": dict(observation.get("metadata") or {}),
            })
        return sorted(output, key=lambda item: (-item["score"], item["statement"]))

    @staticmethod
    def _statement(observation: Mapping[str, Any]) -> str:
        labels = {
            "frame_duration_shift": "该操作可能存在目标版本新增的帧内工作",
            "scheduler_shift": "该操作可能存在目标版本新增的调度等待或CPU竞争",
            "display_loss": "该操作可能存在帧提交或取消路径变化",
            "unmatched_jank": "该操作可能出现基线版本不存在的新绘制路径",
            "existing_cause": "已有问题在该用例中形成可重复影响",
            "lifecycle_shape_change": "生命周期变化可能触发重复初始化、资源重建或额外绘制",
        }
        cause = (observation.get("metadata") or {}).get("cause")
        return "%s：%s" % (observation["description"], cause or labels.get(observation["kind"], "需要进一步取证"))

    @staticmethod
    def _fact_type(observation: Mapping[str, Any]) -> Optional[str]:
        kind = observation["kind"]
        category = str((observation.get("metadata") or {}).get("category") or "")
        metric = str((observation.get("metadata") or {}).get("metric") or "")
        wakeup_categories = {"sleep_blocking", "priority_inversion", "lock_contention",
                             "synchronous_binder", "binder_blocking", "io_blocking",
                             "cpu_scheduling_delay"}
        if category in wakeup_categories:
            return "frame_wakeup_tree"
        if kind == "scheduler_shift" and metric in {"runnable_time", "sleep_time", "interrupt_sleep_time", "io_cost"}:
            return "frame_wakeup_tree"
        if kind in {"frame_duration_shift", "unmatched_jank", "existing_cause"}:
            return "frame_call_tree"
        return None

    @staticmethod
    def _evidence_reason(kind: str, fact_type: Optional[str]) -> str:
        if fact_type == "frame_call_tree":
            return "比较代表帧调用路径，判断是否新增或放大了帧内工作"
        if fact_type == "frame_wakeup_tree":
            return "比较代表帧依赖关系和调度状态，区分阻塞、等待与CPU竞争"
        return "当前轻量事实已经能确认现象；不额外读取Trace"

    def _representatives(self, observation: Mapping[str, Any], data: Mapping[str, Any]) -> List[str]:
        candidates = []
        for key in observation["frame_keys"]:
            frame = data["target_by_key"].get(key, {})
            candidates.append((key, _number(frame.get("function_cost")),
                               str(frame.get("test_scene_trial_id") or "")))
        if not candidates:
            return []
        candidates.sort(key=lambda item: item[1])
        chosen = [candidates[-1]]
        middle = candidates[len(candidates) // 2]
        if middle[0] != chosen[0][0]:
            chosen.append(middle)
        represented_trials = {item[2] for item in chosen}
        for item in reversed(candidates):
            if item[2] not in represented_trials:
                chosen.append(item)
                break
        return [item[0] for item in chosen[:self.max_representatives]]

    def _collect_evidence(self, hypotheses: Sequence[Mapping[str, Any]],
                          data: Mapping[str, Any]) -> Tuple[Dict[str, List[Dict[str, Any]]], Dict[str, Any]]:
        evidence: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        if self.trace_provider is None:
            return evidence, {"status": "not_configured", "query_count": 0, "status_counts": {}}
        capabilities = set(self.trace_provider.capabilities())
        queries: List[TraceQuery] = []
        meta: Dict[str, Dict[str, Any]] = {}
        for hypothesis in hypotheses:
            fact_type = hypothesis["evidence_plan"]["fact_type"]
            if not fact_type or fact_type not in capabilities:
                continue
            for target_key in hypothesis["evidence_plan"]["representative_frame_keys"]:
                frame = data["target_by_key"].get(target_key)
                if not frame:
                    continue
                match = data["matches"].get(target_key)
                entries = [("target", target_key, frame)]
                if match and match.get("quality") == "high":
                    baseline_key = match["baseline_frame_key"]
                    baseline = data["baseline_by_key"].get(baseline_key)
                    if baseline:
                        entries.append(("baseline", baseline_key, baseline))
                for side, frame_key, row in entries:
                    query_id = _stable_id("evidence", [hypothesis["hypothesis_id"], side, frame_key, fact_type])
                    start = _number(row.get("kernel_time"))
                    queries.append(TraceQuery(
                        query_id=query_id,
                        frame_key={"trace_path_id": str(row.get("trace_path_id") or ""),
                                   "function_name": str(row.get("function_name") or "")},
                        fact_type=fact_type, operation="traverse", side=side,
                        parameters={"start_time_us": start,
                                    "end_time_us": start + _number(row.get("function_cost")) * 1000.0,
                                    "thread_roles": ["main", "render_thread"],
                                    "min_duration_us": 100.0},
                    ))
                    meta[query_id] = {"hypothesis_id": hypothesis["hypothesis_id"],
                                      "side": side, "frame_key": frame_key, "fact_type": fact_type}
        results: List[TraceQueryResult] = []
        for start in range(0, len(queries), self.query_batch_size):
            batch = queries[start:start + self.query_batch_size]
            LOGGER.info(json.dumps({"stage": "test_case_evidence_query", "status": "running",
                                    "batch_index": start // self.query_batch_size + 1,
                                    "query_count": len(batch)}, ensure_ascii=False, sort_keys=True))
            results.extend(execute_deduplicated_batch(self.trace_provider, batch))
        statuses = Counter(result.status for result in results)
        for result in results:
            item_meta = meta[result.query_id]
            record = {**item_meta, "status": result.status, "error_code": result.error_code}
            if result.status == "available":
                payload = result.facts[0]
                record["features"] = (call_tree_features(payload)
                                      if item_meta["fact_type"] == "frame_call_tree"
                                      else wakeup_tree_features(payload))
            evidence[item_meta["hypothesis_id"]].append(record)
        return evidence, {"status": "completed", "query_count": len(queries),
                          "status_counts": dict(statuses)}

    def _verify(self, hypothesis: Mapping[str, Any], evidence: Sequence[Mapping[str, Any]],
                data: Mapping[str, Any]) -> Dict[str, Any]:
        available = [item for item in evidence if item["status"] == "available"]
        deep = self._discriminating_evidence(available)
        repeated = len(set(hypothesis["trial_ids"])) >= 2 or len(hypothesis["impact_candidate_frame_keys"]) >= 2
        source = str((hypothesis.get("metadata") or {}).get("source") or "")
        deterministic = hypothesis["kind"] == "existing_cause" and source == "rule_confirmed"
        if (deep and repeated) or (deterministic and repeated):
            status = "confirmed"
        elif repeated or hypothesis["baseline_frame_keys"]:
            status = "suspected"
        else:
            status = "needs_review"
        affected = list(dict.fromkeys(hypothesis["impact_candidate_frame_keys"]))
        why_parts = [
            "全量轻扫命中%d个目标丢帧，覆盖%d个trial" %
            (len(affected), len(set(hypothesis["trial_ids"])))
        ]
        if hypothesis["baseline_frame_keys"]:
            why_parts.append("其中%d帧具有目标/基线配对证据" % len(set(hypothesis["baseline_frame_keys"])))
        if deep:
            why_parts.append(deep["summary"])
        elif hypothesis["evidence_plan"]["fact_type"]:
            why_parts.append("代表帧深度事实尚未形成可区分证据")
        return {
            "issue_case_id": _stable_id("case", hypothesis["hypothesis_id"]),
            "hypothesis_id": hypothesis["hypothesis_id"],
            "title": self._case_title(hypothesis, deep),
            "status": status, "causal_claim": bool(deterministic),
            "what": hypothesis["statement"],
            "why": "；".join(why_parts) + "。",
            "action": self._action(hypothesis, deep, status),
            "evidence": {
                "representative_frame_keys": hypothesis["evidence_plan"]["representative_frame_keys"],
                "trace_query_count": len(evidence), "discriminating_fact": deep,
            },
            "impact": {
                "affected_jank_frames": len(affected), "affected_frame_keys": affected,
                "affected_trials": len(set(hypothesis["trial_ids"])),
                "trial_ids": sorted(set(hypothesis["trial_ids"])),
                "exact": True, "basis": "full_test_case_lightweight_signature_scan",
            },
            "priority_score": hypothesis["score"],
        }

    @staticmethod
    def _discriminating_evidence(evidence: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
        target = [item for item in evidence if item["side"] == "target"]
        baseline = [item for item in evidence if item["side"] == "baseline"]
        if not target:
            return None
        fact_type = target[0]["fact_type"]
        if fact_type == "frame_call_tree":
            base = Counter()
            for item in baseline:
                for feature in item.get("features", []):
                    base[tuple(feature.get("path", []))] += _number(feature.get("total_duration_us"))
            candidates = []
            for item in target:
                for feature in item.get("features", []):
                    path = tuple(feature.get("path", []))
                    if len(path) < 2:
                        continue
                    delta = _number(feature.get("total_duration_us")) - base.get(path, 0) / max(1, len(baseline))
                    if delta >= 100:
                        candidates.append((delta, path))
            if candidates:
                delta, path = max(candidates)
                return {"fact_type": fact_type, "call_path": list(path), "delta_us": round(delta, 2),
                        "summary": "代表帧中%s路径相对基线增加%.2fms" %
                                   (" → ".join(path), delta / 1000.0)}
        else:
            base = Counter()
            for item in baseline:
                for feature in item.get("features", []):
                    base[(feature.get("blocked_thread"), feature.get("dependency_thread"))] += _number(feature.get("dependency_duration_us"))
            candidates = []
            for item in target:
                for feature in item.get("features", []):
                    pair = (feature.get("blocked_thread"), feature.get("dependency_thread"))
                    if pair[0] == "<frame_root>":
                        continue
                    delta = _number(feature.get("dependency_duration_us")) - base.get(pair, 0) / max(1, len(baseline))
                    if delta >= 100:
                        candidates.append((delta, pair, feature.get("scheduler_state_us", {})))
            if candidates:
                delta, pair, states = max(candidates, key=lambda item: item[0])
                state = max(states, key=states.get) if states else "unknown"
                return {"fact_type": fact_type, "blocked_thread": pair[0],
                        "dependency_thread": pair[1], "dominant_state": state,
                        "delta_us": round(delta, 2),
                        "summary": "代表帧中%s依赖%s的时长相对基线增加%.2fms，主要状态为%s" %
                                   (pair[0], pair[1], delta / 1000.0, state)}
        return None

    @staticmethod
    def _case_title(hypothesis: Mapping[str, Any], deep: Optional[Mapping[str, Any]]) -> str:
        # Deep facts come from representative frames.  They strengthen the
        # hypothesis but must not be presented as if every affected frame had
        # been deeply queried.  The title therefore follows the fully scanned
        # lightweight signature.
        cause = str((hypothesis.get("metadata") or {}).get("cause") or "")
        return cause or hypothesis["statement"].split("：", 1)[0]

    @staticmethod
    def _action(hypothesis: Mapping[str, Any], deep: Optional[Mapping[str, Any]], status: str) -> str:
        if deep and deep.get("call_path"):
            path = " → ".join(deep["call_path"])
            return "沿%s定位目标版本新增或重复进入的业务入口；确认非本帧必需工作后移出绘制窗口，确认重复调用后在上游合并。" % path
        if deep and deep.get("dependency_thread"):
            return "从%s对%s的任务提交或同步等待入口开始核查；若该依赖不是本帧提交所必需，改为异步完成，若必须同步则缩短其%s阶段。" % (
                deep.get("blocked_thread"), deep["dependency_thread"], deep.get("dominant_state"))
        if hypothesis["kind"] == "display_loss":
            return "对照代表帧检查目标版本的帧提交条件、取消路径和相邻生命周期事件，定位由送显变为未送显的首个分支。"
        if hypothesis["kind"] == "lifecycle_shape_change":
            target = " → ".join((hypothesis.get("metadata") or {}).get("target_sequence", []))
            baseline = " → ".join((hypothesis.get("metadata") or {}).get("baseline_sequence", []))
            return "对照%s与%s的回调差异，检查新增或重复回调中的初始化、资源重建和requestLayout入口。" % (
                target or "目标生命周期", baseline or "基线生命周期")
        if status == "needs_review":
            return "当前只出现一次，先人工确认是否为有效测试样本；确认后再扩展同特征影响扫描。"
        return "围绕代表帧中已列出的差异补充区分性证据，确认责任路径后再制定代码修改；当前不指定未经证据支持的修改点。"
