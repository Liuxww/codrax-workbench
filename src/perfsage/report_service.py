"""Canonical frame/report assembly shared by production and demonstrations."""
from __future__ import annotations
from collections import defaultdict
import json
from typing import Any, Dict
from pathlib import Path
from copy import deepcopy
from .step_references import bind_step_references
from .frame_data import FrameDataAdapter
from .report_integration import build_issue_list_from_frames, attach_solution_portfolio, attach_operation_mining, attach_cross_scope_mining, attach_progressive_diagnosis, attach_unified_case_analyses
from .operation_pattern_mining import OperationPatternMiner
from .quality_gate import TestRunQualityGate
from .system_insight_mining import CrossScopeInsightMiner
from .difference_lens import DifferenceLensAnalyzer
from .diagnostics import LOGGER_NAME, configure_debug_logging
import logging


class FrameReportService:
    """Production orchestration; callers explicitly supply their model/workflow.

    Does not load demo credentials, synthesize traces, or grant external access.
    """
    def __init__(self, output_path, *, workflow, report_context=None, code_roots=None,
                 default_jank_threshold_ms=16.6667, default_report_title="codrax分析报告",
                 configuration_locked=False, progressive_analyzer=None,
                 context_validation_mode="continue", recovery_state_path=None, recovery_batch_size=32,
                 on_checkpoint=None):
        self.output_path = Path(output_path)
        self.workflow = workflow
        self.report_context = dict(report_context or {})
        self.code_roots = code_roots
        self.default_jank_threshold_ms = float(default_jank_threshold_ms)
        self.default_report_title = str(default_report_title)
        self.configuration_locked = bool(configuration_locked)
        self.progressive_analyzer = progressive_analyzer
        self.last_portfolio = None
        if context_validation_mode not in {"continue", "strict"}:
            raise ValueError("context_validation_mode must be continue or strict")
        self.context_validation_mode = context_validation_mode
        self.recovery_state_path = Path(recovery_state_path) if recovery_state_path else self.output_path.with_suffix(".state.sqlite3")
        self.recovery_batch_size = max(1, int(recovery_batch_size))
        self.last_processing_status = None
        self.on_checkpoint = on_checkpoint

    @classmethod
    def from_config(cls, config_path=None, *, trace_context_provider=None):
        """Create the production service from PerfSage-owned deployment config."""
        from .config import DEFAULT_CONFIG_PATH, Settings
        from .model import MockModelClient, OpenAICompatibleClient
        from .solution_mining import SolutionMiningWorkflow

        # The production entry is intentionally file-config only. Falling back
        # to environment variables would recreate a second configuration
        # surface in the integrating application.
        settings = Settings.from_file(config_path or DEFAULT_CONFIG_PATH)
        has_model_api = bool(settings.model_endpoint or settings.model_apis)
        if settings.enable_model_refinement and not has_model_api:
            raise ValueError("model endpoint must be configured when model refinement is enabled")
        model = OpenAICompatibleClient(settings) if has_model_api else MockModelClient()
        workflow = SolutionMiningWorkflow(
            model,
            settings,
            knowledge_platform=settings.knowledge_platform,
            trace_context_provider=trace_context_provider,
            trace_query_timeout_seconds=settings.trace_query_timeout_seconds,
            trace_query_max_rows=settings.trace_query_max_rows,
        )
        progressive_analyzer = None
        if settings.enable_progressive_analysis:
            from .cross_frame_diagnosis import ProgressiveCrossFrameAnalyzer
            history_analyzer = None
            if settings.history_enabled:
                from .history_comparison import HistoricalComparisonAnalyzer
                from .history_store import HistoryStore
                history_analyzer = HistoricalComparisonAnalyzer(
                    HistoryStore(settings.history_database_path),
                    selected_dataset_ids=settings.history_selected_dataset_ids,
                    minimum_comparable_datasets=settings.history_minimum_comparable_datasets,
                )
            progressive_analyzer = ProgressiveCrossFrameAnalyzer(
                trace_provider=trace_context_provider,
                query_batch_size=settings.progressive_query_batch_size,
                history_analyzer=history_analyzer,
            )
            if settings.progressive_engine == "active":
                from .active_diagnosis import ActiveDiagnosisOrchestrator
                progressive_analyzer = ActiveDiagnosisOrchestrator(
                    trace_context_provider, analysis_mode=settings.progressive_analysis_mode,
                    max_trace_queries=settings.progressive_max_trace_queries,
                    history_analyzer=history_analyzer)
        report_context = (
            {"external_validation": True}
            if settings.runtime_mode == "external_validation" else {}
        )
        return cls(
            settings.report_output_path,
            workflow=workflow,
            report_context=report_context,
            code_roots=settings.code_roots,
            default_jank_threshold_ms=settings.jank_threshold_ms,
            default_report_title=settings.report_title,
            configuration_locked=True,
            progressive_analyzer=progressive_analyzer,
            context_validation_mode=settings.report_context_validation_mode,
            recovery_state_path=settings.report_state_path or None,
            recovery_batch_size=settings.report_recovery_batch_size,
        )

    def generate(self, frame_df, *, operation_context=None, operation_context_provider=None,
                 trace_evidence=None, jank_threshold_ms=None,
                 report_title=None):
        from .reporting import ReportRenderer
        if self.configuration_locked and (jank_threshold_ms is not None or report_title is not None):
            raise ValueError(
                "configured FrameReportService does not accept report_title or "
                "jank_threshold_ms overrides; edit config/perfsage.local.json"
            )
        jank_threshold_ms = (
            self.default_jank_threshold_ms
            if jank_threshold_ms is None else float(jank_threshold_ms)
        )
        report_title = self.default_report_title if report_title is None else report_title
        if operation_context is not None and operation_context_provider is not None:
            raise ValueError("pass operation_context or operation_context_provider, not both")
        recovery = None
        if self.context_validation_mode == "continue":
            from .report_recovery import ReportState
            from .frame_data import _records
            if not logging.getLogger(LOGGER_NAME).handlers:
                configure_debug_logging()
            recovery = ReportState(self.recovery_state_path)
            frame_df = _records(frame_df)
            recovery.replace_inputs(frame_df)
            recovery.put("options", {"jank_threshold_ms": jank_threshold_ms, "report_title": report_title,
                "report_stage": "base_frames",
                "operation_stage": "pending" if operation_context is not None or operation_context_provider is not None else "not_requested"})
            logging.getLogger(LOGGER_NAME).info(json.dumps({"stage": "report_intake", "status": "saved",
                "frame_count": len(frame_df), "state_path": str(self.recovery_state_path)}, ensure_ascii=False))
            from .report_recovery import process_saved
            from .operation_batching import analyze_operation_batches, InMemoryOperationProvider
            recovery.put("extras", {"trace_evidence": trace_evidence})
            process_saved(self, recovery, recovery.get("options"), analyze_frames=False)
            provider = operation_context_provider
            if operation_context is not None:
                provider = InMemoryOperationProvider(operation_context)
            if provider is not None:
                def publish_case(artifacts):
                    recovery.put("extras", {"operation_mining_result": artifacts["operation_mining_result"],
                        "cross_scope_results": artifacts, "progressive_result": artifacts.get("progressive_result"),
                        "trace_evidence": trace_evidence})
                    options = recovery.get("options")
                    options["report_stage"] = artifacts["checkpoint"]["stage"]
                    if options["report_stage"] == "operation_complete":
                        options["operation_stage"] = "completed"
                    recovery.put("options", options)
                    process_saved(self, recovery, options, analyze_frames=False)
                try:
                    artifacts = analyze_operation_batches(provider, progressive_analyzer=self.progressive_analyzer,
                                                         on_checkpoint=publish_case)
                except Exception:
                    logging.getLogger(LOGGER_NAME).exception(json.dumps({"stage": "report_operation_analysis",
                        "status": "failed", "report_preserved": str(self.output_path),
                        "last_report_stage": recovery.get("options").get("report_stage")}, ensure_ascii=False))
                    raise
                publish_case(artifacts)
            options = recovery.get("options")
            options["report_stage"] = "frame_advice"
            recovery.put("options", options)
            return process_saved(self, recovery, options)
        # Fail fast on the independent operation contract before code retrieval
        # or model refinement, then reuse the deterministic mining result.
        if (operation_context is not None or operation_context_provider is not None) and not logging.getLogger(LOGGER_NAME).handlers:
            configure_debug_logging()
        batch_artifacts = None
        if operation_context_provider is not None:
            from .operation_batching import analyze_operation_batches
            batch_artifacts = analyze_operation_batches(
                operation_context_provider, progressive_analyzer=self.progressive_analyzer
            )
        operation_mining_result = (batch_artifacts or {}).get("operation_mining_result") or (
            OperationPatternMiner().analyze(operation_context) if operation_context is not None else None)
        portfolio = self.workflow.run(frame_df, jank_threshold_ms=jank_threshold_ms,
            report_context=self.report_context, code_roots=self.code_roots)
        self.last_portfolio = portfolio
        report = build_report_data(frame_df, portfolio=portfolio,
            operation_context=operation_context,
            operation_mining_result=operation_mining_result,
            cross_scope_results=batch_artifacts,
            progressive_result=(batch_artifacts or {}).get("progressive_result") or (
                self.progressive_analyzer.analyze(operation_context)
                if self.progressive_analyzer is not None and operation_context is not None else None),
            trace_evidence=trace_evidence, jank_threshold_ms=jank_threshold_ms)
        html = ReportRenderer().render(report, report_title=report_title)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(html, encoding="utf-8")
        return self.output_path

    def resume(self):
        """Resume received frames without reading upstream providers or caches."""
        from .report_recovery import ReportState, process_saved
        if not self.recovery_state_path.is_file():
            raise ValueError("no saved report intake exists")
        state = ReportState(self.recovery_state_path)
        options = state.get("options")
        if not options:
            raise ValueError("saved intake has no report options; call generate first")
        return process_saved(self, state, options)

    def append_frames(self, frame_df):
        """Receive newly finished frame analyses while preserving earlier report stages."""
        from .report_recovery import ReportState
        from .frame_data import _records
        if not self.recovery_state_path.is_file():
            raise ValueError("call generate first, with [] if frame analyses are not ready")
        state = ReportState(self.recovery_state_path)
        state.append(_records(frame_df))
        options = state.get("options")
        options["report_stage"] = "frame_advice"
        state.put("options", options)
        return self.resume()

    def repair_frames(self, frame_df=(), *, replacements=None):
        """Replace only incomplete rows, then reuse successful batches."""
        from .report_recovery import ReportState
        from .frame_data import _records
        if not self.recovery_state_path.is_file():
            raise ValueError("no saved report intake exists")
        ReportState(self.recovery_state_path).repair(_records(frame_df), replacements)
        return self.resume()

    def render_saved_report(self):
        """Refresh templates only; performs no validation, provider or model calls."""
        from .report_recovery import ReportState, atomic_text
        from .reporting import ReportRenderer
        if not self.recovery_state_path.is_file():
            raise ValueError("no saved report intake exists")
        state = ReportState(self.recovery_state_path)
        report = state.get("report")
        if report is None:
            raise ValueError("no report checkpoint exists; use resume first")
        title = (state.get("options") or {}).get("report_title", self.default_report_title)
        atomic_text(self.output_path, ReportRenderer().render(report, report_title=title))
        return self.output_path

def build_frame_report_data(analysis: Any, frame_df=None, trace_fact_overlays=None) -> Dict[str, Any]:
    trace_fact_overlays = trace_fact_overlays or {}
    raw_rows = frame_df.to_dict(orient="records") if hasattr(frame_df, "to_dict") else (frame_df or [])
    raw_by_key = {}
    for row in raw_rows:
        context = row.get("perfsage_context") or {}
        if isinstance(context, str):
            context = json.loads(context)
        key = context.get("frame_key") or row
        raw_by_key[str(key.get("trace_path_id", "")) + "::" + str(key.get("function_name", ""))] = (row, context)
    def metrics(values):
        aliases = (("running", "running_ms", "running_time"), ("runnable", "runnable_ms", "runnable_time"),
                   ("sleep", "sleep_ms", "sleep_time"), ("d", "d_ms", "interrupt_sleep_time"), ("io", "io_ms", "io_cost"))
        result = []
        for name, canonical, internal in aliases:
            value = values.get(canonical, values.get(internal, values.get(name)))
            if value is not None:
                result.append({"name": name, "value": value, "unit": " ms"})
        return result
    causes: Dict[str, list] = defaultdict(list)
    from .report_cause_identity import cause_cluster_key
    apps: Dict[str, int] = defaultdict(int)
    baseline_jank_by_app: Dict[str, int] = defaultdict(int)
    frames = []
    for frame in analysis.frames:
        raw, context = raw_by_key.get(frame.frame_key, ({}, {}))
        target_metrics = metrics(context.get("frame_metrics") or raw)
        baseline_metrics = metrics((context.get("comparison") or {}).get("baseline_metrics") or raw.get('baseline_metrics') or {})
        cause = frame.causes[0] if frame.causes else None
        # Overview root-cause statistics use every actual cause name. Rank only
        # expresses impact order inside one frame; it must not hide rank 2/3
        # causes from cross-frame counting. One frame contributes at most once
        # to the same displayed cause.
        causes_in_frame = {}
        for candidate in frame.causes:
            cluster_key = cause_cluster_key(candidate.name)
            existing = causes_in_frame.get(cluster_key)
            if existing is None or candidate.rank < existing.rank:
                causes_in_frame[cluster_key] = candidate
        for cause_name, candidate in causes_in_frame.items():
            causes[cause_name].append((frame, candidate))
        apps[frame.app_name] += 1
        baseline_is_jank = frame.matched_status == "基线丢帧"
        if baseline_is_jank:
            baseline_jank_by_app[frame.app_name] += 1
        delta_ms = round(frame.function_cost_ms - (frame.matched_function_cost_ms or 0), 3)
        # One authoritative cause/evidence set for both the conclusion and its
        # detailed facts. Frame-duration difference is not attribution evidence.
        cause_results = [{"root_cause": c.name, "root_cause_id": c.root_cause_id,
                          "rank": c.rank, "evidence": c.evidence} for c in frame.causes]
        comparison_summary = ("目标 %.2f ms，基线 %.2f ms，帧时长差 %.2f ms；%s" % (
            frame.function_cost_ms, frame.matched_function_cost_ms or 0, delta_ms, frame.matched_status))
        evidence_rows = []
        for c in frame.causes:
            overlay_key = frame.frame_key + "||" + c.root_cause_id
            full_evidence_context = _report_cause_context(
                trace_fact_overlays.get(overlay_key) or c.context
            )
            required_fields = _key_evidence_fields(c)
            for required_field in sorted(required_fields):
                if not full_evidence_context.get(required_field):
                    logging.getLogger(LOGGER_NAME).warning(json.dumps({
                        "stage": "frame_key_evidence",
                        "status": "missing",
                        "reason_code": "REQUIRED_KEY_EVIDENCE_MISSING",
                        "frame_key": frame.frame_key,
                        "root_cause_id": c.root_cause_id,
                        "perfsage_category": c.category,
                        "required_field": required_field,
                        "remediation": "在对应root cause context中提供真实%s数据；不要用空数组代替未提取。" % required_field,
                    }, ensure_ascii=False, sort_keys=True))
            evidence_context, _ = _select_key_evidence_contexts(
                full_evidence_context, {}, c
            )
            evidence_rows.append({
                "cause": c.name, "root_cause_id": c.root_cause_id,
                "rank": c.rank, "evidence": c.evidence,
                "functions": evidence_context.get("frame_func_info") or [],
                "io_file": evidence_context.get("io_file") or [],
                "blockers": evidence_context.get("blocking_threads") or [],
                "high_load_threads": evidence_context.get("high_load_threads") or [],
                "trace_query_outcomes": evidence_context.get("trace_query_outcomes") or [],
            })
        frames.append({
            "frame_key": frame.frame_key, "app_name": frame.app_name,
            "test_scene_name": frame.test_scene_name, "atom_scene_operation": frame.atom_scene_operation,
            "target": {"function_name": frame.function_name, "root_cause": cause.name if cause else "未分类",
                       "frame_duration_ms": frame.function_cost_ms, "metrics": target_metrics,
                       "trace_url": frame.trace_url,
                       "analysis_results": cause_results},
            "baseline": {"function_name": frame.matched_function_name, "frame_duration_ms": frame.matched_function_cost_ms or 0,
                         "frame_status": "jank" if baseline_is_jank else "normal", "match_reason": frame.match_reason, "metrics": baseline_metrics,
                         "trace_url": frame.base_trace_url},
            "key_evidence": evidence_rows,
            "baseline_match": {"matched": frame.matched_status != "未匹配", "reason": frame.match_reason, "score": None},
            "difference_results": cause_results if frame.matched_status != "未匹配" else [],
            "comparison_summary": comparison_summary if frame.matched_status != "未匹配" else "",
        })
        if frame.matched_status == "未匹配":
            frames[-1]["baseline"] = None
        else:
            target_values = {m['name']: m['value'] for m in target_metrics}
            base_values = {m['name']: m['value'] for m in baseline_metrics}
            target_values['帧耗时'] = frame.function_cost_ms
            base_values['帧耗时'] = frame.matched_function_cost_ms
            frames[-1]['comparison_evidence'] = [
                {'name': name, 'target': target_values.get(name), 'baseline': base_values.get(name),
                 'delta': (target_values[name] - base_values[name])
                    if target_values.get(name) is not None and base_values.get(name) is not None else None}
                for name in ('帧耗时', 'running', 'runnable', 'sleep', 'd', 'io')]
            baseline_context = (context.get('comparison') or {}).get('baseline_context')
            for fact, cause in zip(frames[-1]['key_evidence'], frame.causes):
                overlay_key = frame.frame_key + "||" + cause.root_cause_id
                overlay = trace_fact_overlays.get(overlay_key) or {}
                target_context = _report_cause_context(overlay or cause.context)
                effective_baseline = _report_cause_context(
                    overlay.get("comparison_baseline_context") or baseline_context
                )
                target_context, effective_baseline = _select_key_evidence_contexts(
                    target_context, effective_baseline, cause
                )
                fact['functions'] = target_context.get('frame_func_info') or []
                fact['io_file'] = target_context.get('io_file') or []
                fact['blockers'] = target_context.get('blocking_threads') or []
                fact['high_load_threads'] = target_context.get('high_load_threads') or []
                fact['comparison_tables'] = compare_fact_tables(target_context, effective_baseline)
    root_distribution = [
        {
            "root_cause": rows[0][1].name,
            "affected_frames": len(rows),
            "total_frame_ratio": round(
                len(rows) / max(1, analysis.frame_count) * 100, 1
            ),
        }
        for name, rows in sorted(
            causes.items(), key=lambda item: (-len(item[1]), item[0])
        )
    ]
    core_issues = []
    for name, rows in sorted(
        causes.items(), key=lambda item: (-len(item[1]), item[0])
    ):
        name = rows[0][1].name
        # Derive the locations from frame facts. The internal adapter must pass
        # the same top-three aggregation instead of a pre-rendered string.
        atom_counts: Dict[tuple, int] = defaultdict(int)
        for frame, _cause in rows:
            atom_counts[(frame.app_name, frame.test_scene_name, frame.atom_scene_operation)] += 1
        main_atoms = [
            {
                "app_name": app_name,
                "test_scene_name": test_scene_name,
                "atom_scene_operation": atom_operation,
                "affected_frames": affected_frames,
            }
            for (app_name, test_scene_name, atom_operation), affected_frames in sorted(
                atom_counts.items(), key=lambda item: (-item[1], item[0])
            )[:3]
        ]
        first = main_atoms[0] if main_atoms else {}
        core_issues.append({
            "root_cause": name,
            "perfsage_categories": sorted({cause.category for _, cause in rows}),
            "summary": "由已确认的逐帧根因汇总。",
            "main_app_name": first.get("app_name", rows[0][0].app_name),
            "main_test_scene_name": first.get("test_scene_name", rows[0][0].test_scene_name),
            "main_atom_scene_operation": first.get("atom_scene_operation", rows[0][0].atom_scene_operation),
            "affected_frames": len(rows),
            "total_frame_ratio": round(len(rows) / max(1, analysis.frame_count) * 100, 1),
            "main_atom_operations": main_atoms,
        })
    issue_list = build_issue_list_from_frames(analysis)
    baseline_jank_count = sum(baseline_jank_by_app.values())
    return {"overview": {"version_comparison": {"target_version_name": "目标版本", "baseline_version_name": "基线版本",
            "target_frame_count": analysis.frame_count, "baseline_frame_count": baseline_jank_count, "frame_count_delta": analysis.frame_count - baseline_jank_count,
            "frame_count_delta_ratio": round((analysis.frame_count - baseline_jank_count) / max(1, baseline_jank_count) * 100, 1)},
            "core_issues": core_issues, "root_cause_distribution": root_distribution,
            "application_distribution": [{"app_name": app, "target_count": count, "baseline_count": baseline_jank_by_app.get(app, 0)} for app, count in apps.items()],
            "issue_list": issue_list}, "frame": {"overview": {
                "target_frame_count": analysis.frame_count,
                "matched_frame_count": analysis.matched_frame_count,
                "unmatched_frame_count": analysis.unmatched_frame_count,
                "match_ratio": round(analysis.matched_frame_count / max(1, analysis.frame_count) * 100, 1),
                "unmatched_ratio": round(analysis.unmatched_frame_count / max(1, analysis.frame_count) * 100, 1),
            }, "items": frames}}

def build_report_data(frame_data, *, portfolio, operation_context=None, operation_mining_result=None,
                      cross_scope_results=None,
                      progressive_result=None,
                      unified_case_analyses=None,
                      unified_scope_previews=None,
                      trace_evidence=None,
                      jank_threshold_ms=16.6667):
    """Build template data without model calls, demo flags, or network access."""
    analysis = FrameDataAdapter(jank_threshold_ms).build(frame_data)
    trace_fact_overlays = (portfolio.get("metadata") or {}).get("trace_fact_overlays") or {}
    report = build_frame_report_data(analysis, frame_data, trace_fact_overlays)
    for frame in report["frame"]["items"]:
        if frame["frame_key"] in (trace_evidence or {}):
            frame["trace_evidence"] = trace_evidence[frame["frame_key"]]
    portfolio = deepcopy(portfolio)
    for solution in portfolio.get('solutions', []):
        bind_step_references(solution)
    report = attach_solution_portfolio(report, portfolio)
    if operation_context is not None and operation_mining_result is None:
        operation_mining_result = OperationPatternMiner().analyze(operation_context)
    if operation_mining_result is not None:
        report = attach_operation_mining(report, operation_mining_result)
    if cross_scope_results is not None:
        report = attach_cross_scope_mining(
            report,
            cross_scope_results["quality_result"],
            cross_scope_results["insight_result"],
            cross_scope_results["lenses_by_scope"],
        )
    if progressive_result is not None:
        report = attach_progressive_diagnosis(report, progressive_result)
    elif operation_context is not None:
        quality = TestRunQualityGate().evaluate(operation_context)
        insights = CrossScopeInsightMiner().analyze(operation_context, quality)
        analyzer = DifferenceLensAnalyzer()
        lenses = {scope: analyzer.analyze(operation_context, scope=scope, quality_result=quality)
                  for scope in ("version", "application", "test_case", "operation")}
        report = attach_cross_scope_mining(report, quality, insights, lenses)
    if unified_case_analyses is not None:
        # New scope analysis supersedes the old progressive sidecar for the
        # same report slots; frame analysis and all legacy six-page data stay
        # intact.
        report = attach_unified_case_analyses(report, unified_case_analyses)
        report['stage_two_frames']=[dict(item, scope=value.get('scope',{}))
            for value in unified_case_analyses for item in value.get('frame_results',[])]
        reviews={item['frame_key']:item for item in report['stage_two_frames']}
        for frame in report['frame']['items']:
            review=reviews.get(frame['frame_key'])
            if review and not frame['target'].get('analysis_results'):
                detail=review.get('detail') or {}
                if detail.get('summary'):
                    result={'rank':1,'root_cause':'原因待确认' if review.get('status')!='explained' else '逐帧分析结论',
                            'evidence':detail['summary']}
                    frame['target']['analysis_results']=[result]
                    if frame['baseline_match']['matched']:
                        frame['difference_results']=[result]
    if unified_scope_previews is not None:
        if unified_scope_previews.get("schema_version") != "unified_scope_previews/0.1":
            raise ValueError("unsupported unified scope preview payload")
        report["unified_scope_previews"] = deepcopy(dict(unified_scope_previews))
    attach_scope_handling(report)
    return report


def attach_scope_handling(report):
    """Bind recommendations only to observed frame keys, not to category labels."""
    by_frame = report.get("solutions", {}).get("frame", {})
    pairs = report.get("operation_mining", {}).get("operation_pair_summaries", [])
    for pair in pairs:
        keys = {p.get("frame_key") for p in pair.get("target", {}).get("timeline", {}).get("points", [])}
        groups = {}
        for key in sorted(k for k in keys if k):
            for solution in by_frame.get(key, [])[:1]:
                actions = [a["change"] for a in solution.get("actions", []) if a.get("change")]
                if not actions:
                    continue
                identity = json.dumps([solution.get("evidence_identity"), solution.get("root_causes"),
                                       solution.get("recommendation_mode"), actions], sort_keys=True, ensure_ascii=False)
                group = groups.setdefault(identity, {"title": solution.get("title", ""),
                    "mode": solution.get("recommendation_mode", "verify"), "actions": actions,
                    "frame_keys": [], "root_causes": solution.get("root_causes", [])})
                group["frame_keys"].append(key)
        pair["handling_advice"] = sorted(groups.values(), key=lambda g: -len(g["frame_keys"]))


def compare_fact_tables(target, baseline):
    """Exact-key comparisons only. Missing or ambiguous identity is never zero."""
    baseline = baseline or {}
    tables = []
    for field, key, columns, title in (
        ('frame_func_info', 'function_name', ('cnt', 'running_time', 'total_time'), '函数／阶段'),
        ('blocking_threads', 'thread_name', ('cost', 'running_time', 'runnable_time', 'sleep_time', 'd_time', 'io_time', 'caller'), '阻塞线程'),
        ('io_file', 'path', ('count',), 'IO文件'),
        ('high_load_threads', 'thread_name', ('cpu_load',), '高负载线程'),
    ):
        left, right = {}, {}
        for rows, dest in ((target.get(field) or [], left), (baseline.get(field) or [], right)):
            for row in rows:
                dest.setdefault(row[key], []).append(row)
        data = []
        # Preserve the evidence projection order.  In particular,
        # frame_func_info is already target-ranked by running_time, so an
        # alphabetical re-sort here would destroy the TOP5 meaning.
        names = list(left)
        names.extend(name for name in right if name not in left)
        for name in names:
            a, b = left.get(name, []), right.get(name, [])
            for column in columns:
                av = a[0].get(column) if len(a) == 1 else None
                bv = b[0].get(column) if len(b) == 1 else None
                numeric = lambda v: isinstance(v, (float, int)) and not isinstance(v, bool)
                data.append({'name': name, 'metric': column, 'target': av, 'baseline': bv,
                    'delta': av-bv if numeric(av) and numeric(bv) else None,
                    'unit': '次' if column in {'count', 'cnt'} else '' if column == 'caller' else 'ms'})
        if data:
            tables.append({'title': title, 'rows': data})
    return tables


def _report_cause_context(context):
    """Normalize an aggregate feedback context to the report's cause shape."""
    value = dict(context or {})
    if "io_file" not in value and value.get("io_files"):
        value["io_file"] = value["io_files"]
    return value


def _select_key_evidence_contexts(target, baseline, cause):
    """Keep only conclusion-bearing facts for the frame card.

    The complete context remains available to solution mining and Trace
    inspection.  This projection is deliberately small and deterministic so
    key evidence does not become a second raw-data dump.
    """
    target = _report_cause_context(target)
    baseline = _report_cause_context(baseline)
    evidence_fields = _key_evidence_fields(cause)

    specs = (
        ('frame_func_info', 'function_name', 'running_time', 5),
        ('blocking_threads', 'thread_name', 'cost', 3),
        ('io_file', 'path', 'count', 3),
        ('high_load_threads', 'thread_name', 'cpu_load', 5),
    )
    selected = {}
    for field, identity, magnitude, limit in specs:
        if field not in evidence_fields:
            selected[field] = []
            continue
        candidates = {}
        # Target-version evidence determines the TOP ordering.  Baseline rows
        # only fill identities when the target side is unavailable, and are
        # otherwise retained solely for like-for-like comparison.
        for side, context in enumerate((target, baseline)):
            for row in context.get(field) or []:
                if (
                    field == 'frame_func_info'
                    and str(row.get('func_tag') or '').strip().lower() == 'unknown'
                ):
                    continue
                name = str(row.get(identity) or '')
                if not name:
                    continue
                try:
                    amount = float(row.get(magnitude) or 0)
                except (TypeError, ValueError):
                    amount = 0.0
                priority = (side, -amount, name)
                if name not in candidates or priority < candidates[name]:
                    candidates[name] = priority
        selected[field] = sorted(candidates, key=candidates.__getitem__)[:limit]

    def project(context):
        value = dict(context)
        for field, identity, _magnitude, _limit in specs:
            allowed = selected[field]
            rows = {str(row.get(identity) or ''): row
                    for row in context.get(field) or []
                    if row.get(identity) and not (
                        field == 'frame_func_info'
                        and str(row.get('func_tag') or '').strip().lower() == 'unknown'
                    )}
            value[field] = [rows[name] for name in allowed if name in rows]
        return value

    return project(target), project(baseline)


def _key_evidence_fields(cause):
    """Select the smallest fact family that directly supports one conclusion."""
    category = str(getattr(cause, 'category', '') or '')
    cause_text = ' '.join((
        str(getattr(cause, 'name', '') or ''),
        str(getattr(cause, 'evidence', '') or ''),
    ))
    # Both conclusions use phase_high_load, but they describe different
    # responsibility domains:
    #   "X高负载"                 -> the frame/UI or RenderThread itself is hot;
    #   "X被Y阻塞，高负载"        -> Y is the hot blocking thread.
    # frame_func_info only describes the frame threads, so showing it for the
    # second form would attach unrelated work to the blocker conclusion.
    blocked_thread_high_load = (
        category == 'phase_high_load'
        and '高负载' in cause_text
        and '被' in cause_text
        and '阻塞' in cause_text
    )
    # Evidence is selected by the conclusion it supports.  In particular,
    # scheduling conclusions must not turn into a dump of every function and
    # blocker, while a phase-high-load conclusion is supported by its hottest
    # functions rather than unrelated system-thread statistics.
    return {
        'priority_inversion': {'high_load_threads'},
        'cpu_scheduling_delay': {'high_load_threads'},
        'compute_supply_shortage': {'high_load_threads'},
        'phase_high_load': {'blocking_threads'} if blocked_thread_high_load else {'frame_func_info'},
    }.get(category, set())
