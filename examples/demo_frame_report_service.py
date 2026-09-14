"""Local demonstration implementation of the internal FrameReportService contract."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Dict, Mapping

from perfsage.config import Settings
from perfsage.frame_data import FrameDataAdapter
from perfsage.model import MockModelClient, OpenAICompatibleClient
from perfsage.difference_lens import DifferenceLensAnalyzer
from perfsage.operation_pattern_mining import OperationPatternMiner
from perfsage.quality_gate import TestRunQualityGate
from perfsage.report_integration import attach_cross_scope_mining, attach_operation_mining, attach_solution_portfolio, build_issue_list_from_frames
from perfsage.reporting import ReportRenderer
from perfsage.solution_mining import SolutionMiningWorkflow
from perfsage.system_insight_mining import CrossScopeInsightMiner


DEMO_CODE_ROOT = Path(__file__).resolve().parent / "demo_code_workspace"


class DemoFrameReportService:
    """Runs the real local pipelines with the same generate() argument contract."""

    def __init__(self, output_path: Any, *, use_configured_model: bool = False, trace_preview: bool = False) -> None:
        self.output_path = Path(output_path)
        self.use_configured_model = use_configured_model
        self.trace_preview = trace_preview

    def generate(self, frame_df: Any, app_summary_df: Any, *, operation_context: Mapping[str, Any], perfsage_enabled: bool = True) -> Path:
        if not perfsage_enabled:
            raise ValueError("the demonstration requires perfsage_enabled=True")
        from perfsage.local_trace import extract_chrome_trace
        trace_evidence = {}
        raw_rows = frame_df.to_dict(orient='records') if hasattr(frame_df, 'to_dict') else frame_df
        for raw_row in raw_rows:
            traces = raw_row.get('demo_raw_traces')
            if not isinstance(traces, dict):
                continue
            context = raw_row['perfsage_context']
            key = context['frame_key']['trace_path_id']+'::'+context['frame_key']['function_name']
            sides = {}
            from hashlib import sha256
            relative_dir = 'frame_trace_demo/' + sha256(key.encode('utf-8')).hexdigest()[:12]
            directory = self.output_path.parent / relative_dir
            directory.mkdir(parents=True, exist_ok=True)
            for side, raw_trace in traces.items():
                trace_path = directory / (side+'.json')
                trace_path.write_text(json.dumps(raw_trace), encoding='utf-8')
                context['trace_url' if side=='target' else 'base_trace_url'] = relative_dir+'/'+side+'.json'
                sides[side] = extract_chrome_trace(trace_path, thread_ids=[101,103], start_us=1001000, end_us=1030000,
                    source_kind='synthetic_raw_events', focus_us=(1003000,1024000 if side=='target' else 1009000))
            trace_evidence[key] = {'title':context['root_causes'][0]['cause']+' · Trace关键证据',
                'description':'合成原始 Trace 演示，与本帧输入一致；只保留主线程与相关工作线程。事件关联线不等同于锁归属证明。', **sides}
        settings, model = self._model_runtime()
        report_context = {
            "target_version": "demo-target",
            "baseline_version": "demo-baseline",
            # The fixture is deliberately synthetic and contains no internal
            # Trace, source or identifier data, so a configured external
            # validation endpoint is permitted to exercise the real path.
            "external_validation": True,
            "synthetic_public_evaluation": True,
            "public_code_evaluation": True,
        }
        portfolio = SolutionMiningWorkflow(model, settings).run(
            frame_df, jank_threshold_ms=16.6667, report_context=report_context,
            # Intentionally omit internal code: the public demo exercises the
            # built-in Android 16 AOSP fallback used when no private repository
            # is available. Dedicated code-workspace tests still cover the
            # higher-priority internal-source path.
        )
        self._write_safe_diagnostics(portfolio)
        from perfsage.report_service import build_report_data
        from perfsage.cross_frame_diagnosis import ProgressiveCrossFrameAnalyzer
        from perfsage.history_comparison import HistoricalComparisonAnalyzer
        from perfsage.history_store import HistoryStore
        from examples.progressive_trace_provider import DemoProgressiveTraceProvider
        history_store = HistoryStore(self.output_path.parent / "demo-progressive-history.sqlite3")
        history_ids = []
        baseline_source = operation_context["baseline"]
        baseline_tables = {}
        for table in ("operations", "frames", "jank_frames", "events", "trace_metadata"):
            values = baseline_source[table]
            baseline_tables[table] = values.to_dict("records") if hasattr(values, "to_dict") else deepcopy(values)
        for history_index, adjustment in enumerate((-0.2, 0.0, 0.2), 1):
            snapshot = deepcopy(baseline_tables)
            version = "demo-history-%d" % history_index
            for table_rows in snapshot.values():
                for row in table_rows:
                    if "test_version" in row:
                        row["test_version"] = version
            for row in snapshot["frames"]:
                row["function_cost"] = max(0.1, float(row["function_cost"]) + adjustment)
            history_ids.append(history_store.import_snapshot(snapshot, label=version))
        progressive_result = ProgressiveCrossFrameAnalyzer(
            DemoProgressiveTraceProvider(operation_context),
            history_analyzer=HistoricalComparisonAnalyzer(history_store, history_ids),
        ).analyze(operation_context)
        report_data = build_report_data(frame_df, portfolio=portfolio,
            operation_context=operation_context,
            progressive_result=progressive_result,
            trace_evidence=trace_evidence)
        report_data['frame']['evidence_preview_only'] = self.trace_preview
        html = ReportRenderer().render(report_data, report_title="PerfSage 全能力端到端演示")
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(html, encoding="utf-8")
        return self.output_path

    def _write_safe_diagnostics(self, portfolio: Mapping[str, Any]) -> None:
        """Persist validation facts, never prompts, source text, or model replies."""
        metadata = dict(portfolio.get("metadata") or {})
        payload = {
            "solution_summary": portfolio.get("summary", ""),
            "model_fallback_reason": metadata.get("model_fallback_reason"),
            "model_attempts": metadata.get("model_attempts", 0),
            "model_batch_size": metadata.get("model_batch_size"),
            "model_refined_frame_count": metadata.get("model_refined_frame_count", 0),
            "deterministic_frame_count": metadata.get("deterministic_frame_count", 0),
            "model_failed_batch_count": metadata.get("model_failed_batch_count", 0),
            "validation_rejections": metadata.get("validation_rejections", len(metadata.get("validation_history") or [])),
            "validation_history": metadata.get("validation_history", []),
            "model_call": metadata.get("model_call", {}),
            "source_backed_solution_count": metadata.get("source_backed_solution_count", 0),
            "code_change_count": metadata.get("code_change_count", 0),
            "code_level_frame_count": metadata.get("code_level_frame_count", 0),
            "code_ownership_counts": metadata.get("code_ownership_counts", {}),
            "aosp_mechanism_only_solution_count": metadata.get("aosp_mechanism_only_solution_count", 0),
            "research_inspiration_solution_count": metadata.get("research_inspiration_solution_count", 0),
            "research_inspiration_ids": metadata.get("research_inspiration_ids", []),
            "report_recommendation_selection": metadata.get("report_recommendation_selection", {}),
            "code_retrieval": metadata.get("code_context", {}),
            "pipeline_diagnostics": metadata.get("pipeline_diagnostics", []),
        }
        diagnostics_path = self.output_path.with_suffix(".diagnostics.json")
        diagnostics_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _model_runtime(self) -> tuple[Settings, Any]:
        """Use the configured model for the E2E demo, with an explicit safe fallback.

        Passing `use_configured_model=True` uses the approved endpoint in
        `config/perfsage.local.json`. The default Mock client still exercises
        the complete orchestration/validation path but keeps the checked-in
        demo reproducible and free of network cost.
        """
        settings = Settings.load()
        if self.use_configured_model and settings.enable_model_refinement and settings.model_endpoint and settings.model_api_key:
            return settings, OpenAICompatibleClient(settings)
        if self.use_configured_model and not settings.enable_model_refinement:
            settings = Settings(**{**settings.__dict__, "enable_model_refinement": True})
        return settings, MockModelClient()


# Compatibility alias; all field mapping lives in the production module.
from perfsage.report_service import build_frame_report_data as _report_data
