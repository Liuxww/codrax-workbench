"""Canonical frame/report assembly shared by production and demonstrations."""
from __future__ import annotations
from collections import defaultdict
import json
from typing import Any, Dict
from pathlib import Path
from copy import deepcopy
from .step_references import bind_step_references
from .frame_data import FrameDataAdapter
from .report_integration import build_issue_list_from_frames, attach_solution_portfolio, attach_operation_mining, attach_cross_scope_mining
from .operation_pattern_mining import OperationPatternMiner
from .quality_gate import TestRunQualityGate
from .system_insight_mining import CrossScopeInsightMiner
from .difference_lens import DifferenceLensAnalyzer


class FrameReportService:
    """Production orchestration; callers explicitly supply their model/workflow.

    Does not load demo credentials, synthesize traces, or grant external access.
    """
    def __init__(self, output_path, *, workflow, report_context=None, code_roots=None):
        self.output_path = Path(output_path)
        self.workflow = workflow
        self.report_context = dict(report_context or {})
        self.code_roots = code_roots
        self.last_portfolio = None

    def generate(self, frame_df, *, operation_context=None, cross_scope_context=None,
                 trace_evidence=None, jank_threshold_ms=16.6667,
                 report_title="丢帧分析报告"):
        from .reporting import ReportRenderer
        portfolio = self.workflow.run(frame_df, jank_threshold_ms=jank_threshold_ms,
            report_context=self.report_context, code_roots=self.code_roots)
        self.last_portfolio = portfolio
        report = build_report_data(frame_df, portfolio=portfolio,
            operation_context=operation_context, cross_scope_context=cross_scope_context,
            trace_evidence=trace_evidence, jank_threshold_ms=jank_threshold_ms)
        html = ReportRenderer().render(report, report_title=report_title)
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(html, encoding="utf-8")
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
    categories: Dict[str, list] = defaultdict(list)
    apps: Dict[str, int] = defaultdict(int)
    baseline_jank_by_app: Dict[str, int] = defaultdict(int)
    frames = []
    for frame in analysis.frames:
        raw, context = raw_by_key.get(frame.frame_key, ({}, {}))
        target_metrics = metrics(context.get("frame_metrics") or raw)
        baseline_metrics = metrics((context.get("comparison") or {}).get("baseline_metrics") or {})
        cause = frame.causes[0] if frame.causes else None
        if cause:
            categories[cause.category].append((frame, cause))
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
            evidence_context = _report_cause_context(
                trace_fact_overlays.get(overlay_key) or c.context
            )
            evidence_rows.append({
                "cause": c.name, "root_cause_id": c.root_cause_id,
                "rank": c.rank, "evidence": c.evidence,
                "functions": evidence_context.get("frame_func_info") or [],
                "io_file": evidence_context.get("io_file") or [],
                "blockers": evidence_context.get("blocking_threads") or [],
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
                fact['comparison_tables'] = compare_fact_tables(target_context, effective_baseline)
    root_distribution = [{"root_cause": name, "affected_frames": len(rows), "total_frame_ratio": round(len(rows) / max(1, analysis.frame_count) * 100, 1)} for name, rows in categories.items()]
    core_issues = []
    for name, rows in categories.items():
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

def build_report_data(frame_data, *, portfolio, operation_context=None,
                      cross_scope_context=None, trace_evidence=None,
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
    if operation_context is not None:
        report = attach_operation_mining(report, OperationPatternMiner().analyze(operation_context))
    if cross_scope_context is not None:
        quality = TestRunQualityGate().evaluate(cross_scope_context)
        insights = CrossScopeInsightMiner().analyze(cross_scope_context, quality)
        analyzer = DifferenceLensAnalyzer()
        lenses = {scope: analyzer.analyze(cross_scope_context, scope=scope, quality_result=quality)
                  for scope in ("version", "application", "test_case", "operation")}
        report = attach_cross_scope_mining(report, quality, insights, lenses)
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
        ('frame_func_info', 'function_name', ('running_time', 'total_time'), '函数／阶段'),
        ('blocking_threads', 'thread_name', ('cost', 'running_time', 'runnable_time', 'sleep_time', 'd_time', 'io_time', 'caller'), '阻塞线程'),
        ('io_file', 'path', ('count',), 'IO文件'),
    ):
        left, right = {}, {}
        for rows, dest in ((target.get(field) or [], left), (baseline.get(field) or [], right)):
            for row in rows:
                dest.setdefault(row[key], []).append(row)
        data = []
        for name in sorted(set(left) | set(right)):
            a, b = left.get(name, []), right.get(name, [])
            for column in columns:
                av = a[0].get(column) if len(a) == 1 else None
                bv = b[0].get(column) if len(b) == 1 else None
                numeric = lambda v: isinstance(v, (float, int)) and not isinstance(v, bool)
                data.append({'name': name, 'metric': column, 'target': av, 'baseline': bv,
                    'delta': av-bv if numeric(av) and numeric(bv) else None,
                    'unit': '次' if column == 'count' else '' if column == 'caller' else 'ms'})
        if data:
            tables.append({'title': title, 'rows': data})
    return tables


def _report_cause_context(context):
    """Normalize an aggregate feedback context to the report's cause shape."""
    value = dict(context or {})
    if "io_file" not in value and value.get("io_files"):
        value["io_file"] = value["io_files"]
    return value
