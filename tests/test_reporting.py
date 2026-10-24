import json
import tempfile
import unittest
from pathlib import Path

from perfsage.reporting import ReportRenderError, ReportRenderer


ROOT = Path(__file__).resolve().parents[1]


class ReportingTest(unittest.TestCase):
    def test_stage_two_review_visible_without_legacy_frame_items(self):
        data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf-8'))
        data['frame']['items']=[]
        data['stage_two_frames']=[dict(frame_key='trace::sample',scope={'app_name':'A','test_scene_name':'B'},
            detail={'summary':'尚未确认原因','evidence':[{'field':'function_cost','value':120.123,'unit':'ms'}]})]
        html=ReportRenderer(project_root=ROOT).render(data)
        self.assertNotIn('帧分析 · 逐帧复核',html)
        self.assertIn('id="frameList"',html)

    def test_renders_self_contained_report(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        html = ReportRenderer(project_root=ROOT).render(data, report_title="codrax Test")
        self.assertIn("<title>codrax Test</title>", html)
        self.assertIn("const REPORT_DATA =", html)
        self.assertIn('globalThis.PerfSageResourceTables =', html)
        self.assertIn('globalThis.PerfSageResourceTables?.mount(root)', html)
        self.assertIn('globalThis.PerfSageFrameTimeline =', html)
        self.assertIn('globalThis.PerfSageFrameTimeline?.mount(root)', html)
        self.assertIn('id="page-overview"', html)
        self.assertNotIn("{{ report_data", html)
        self.assertNotIn('id="rootCauseSolutionSummary"', html)
        self.assertNotIn('id="rootCauseSolutionList"', html)
        self.assertIn('id="rootCauseAnalysisList"', html)
        overview = html.split('id="page-overview"', 1)[1].split('id="page-root-cause"', 1)[0]
        root_cause = html.split('id="page-root-cause"', 1)[1]
        self.assertNotIn('id="rootCauseSolutionList"', overview)
        self.assertIn('id="rootCauseAnalysisList"', root_cause)

    def test_overview_omits_comparison_basis_card(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        data["comparison_audit"] = {
            "method_label": "可信配对", "qualified": True,
            "target": {"execution_count": 2, "raw": 3, "median": 1.5, "q1": 1, "q3": 2},
            "baseline": {"execution_count": 2, "raw": 2, "median": 1, "q1": 1, "q3": 1},
        }
        html = ReportRenderer(project_root=ROOT).render(data)
        overview = html.split('id="page-overview"', 1)[1].split('id="page-root-cause"', 1)[0]
        self.assertNotIn('comparison-audit-panel', overview)
        self.assertNotIn('比较口径', overview)
        self.assertIn('core-issue-panel', overview)

    def test_rejects_missing_section(self):
        with self.assertRaises(ReportRenderError):
            ReportRenderer(project_root=ROOT).render({"overview": {}})

    def test_render_file_creates_parent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "nested" / "report.html"
            rendered = ReportRenderer(project_root=ROOT).render_file(
                ROOT / "sample_report_data.json", output
            )
            self.assertTrue(rendered.is_file())

    def test_rejects_legacy_frontend_frame_id_with_exact_path(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        target = data["frame"]["items"][0]["target"]
        target["frame_id"] = target.pop("function_name")
        with self.assertRaisesRegex(
            ReportRenderError,
            r"frame\.items\[0\]\.target\.frame_id is unsupported",
        ):
            ReportRenderer(project_root=ROOT).render(data)

    def test_rejects_legacy_representative_frame_ids(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        issue = data["overview"]["issue_list"][0]
        issue["representative_frame_ids"] = issue.pop("representative_frame_keys")
        with self.assertRaisesRegex(ReportRenderError, "representative_frame_ids is unsupported"):
            ReportRenderer(project_root=ROOT).render(data)

    def test_frontend_runtime_has_no_legacy_frame_identifier_dependency(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        sample = (ROOT / "sample_report_data.json").read_text(encoding="utf-8")
        for legacy in ("frame_id", "representative_frame_ids", "data-frame-id", "dataset.frameId"):
            self.assertNotIn(legacy, script)
            self.assertNotIn(legacy, sample)

    def test_frontend_displays_target_and_baseline_function_name_as_frame_id(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn('${kv("帧 ID",frameIdentityLabel(data))}', script)
        self.assertIn('data?.frame_display_name || data?.function_name', script)
        self.assertIn('`帧 ID：${esc(frameDisplayName(i,idx))}`', script)

    def test_match_reason_is_shown_beside_frame_title_not_inside_detail_panel(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn(
            '<span class="frame-match-reason">匹配原因：${esc(matchReason)}</span>',
            script,
        )
        self.assertNotIn('kv("匹配原因",data?.match_reason)', script)

    def test_frame_key_evidence_is_enabled(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn("const SHOW_FRAME_KEY_EVIDENCE = true;", script)
        self.assertIn('class="horizontal-evidence-table"', script)
        self.assertIn("目标 / 基线 / 差值", script)
        self.assertNotIn("<th>指标</th><th>目标</th><th>基线</th><th>差值</th>", script)
        self.assertIn("function compactCauseEvidence", script)
        self.assertIn("function frameKeyEvidence", script)
        self.assertGreaterEqual(
            script.count("if(!SHOW_FRAME_KEY_EVIDENCE)return"), 2
        )

    def test_report_has_current_analysis_pages(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        data["operation_mining"] = {"canonical_insights": [], "canonical_solutions": [], "operation_pair_summaries": []}
        html = ReportRenderer(project_root=ROOT).render(data)
        for page in ("overview", "root-cause", "application", "operation", "frame"):
            self.assertIn('data-page-target="%s"' % page, html)
            self.assertIn('id="page-%s"' % page, html)
        self.assertNotIn('data-page-target="test-case"', html)
        self.assertNotIn('id="page-test-case"', html)

    def test_report_has_current_scope_dashboard_hosts(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        html = ReportRenderer(project_root=ROOT).render(data)
        self.assertIn('id="unifiedApplicationDashboard"', html)
        self.assertNotIn('id="unifiedTestCaseDashboard"', html)
        self.assertIn('id="unifiedOperationDashboard"', html)
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn("mountUnifiedScopeDashboard", script)
        self.assertNotIn("当前报告尚未接入操作级全量帧数据", script)

    def test_frontend_renders_source_change_as_content_not_only_citation(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn("AOSP参考修改点", script)
        self.assertIn("修改 ${esc(symbol)}", script)
        self.assertIn("change.implementation_sketch", script)
        self.assertIn("AOSP_UPSTREAM_REFERENCE", script)

    def test_target_worse_than_baseline_is_always_called_degradation(self):
        display_sources = "\n".join(
            path.read_text(encoding="utf-8")
            for path in [ROOT / "static" / "report.js", *sorted((ROOT / "templates" / "pages").glob("*.html"))]
        )
        self.assertNotIn("退化", display_sources)
        for obsolete_term in ("性能回归", "重复回归", "回归trial"):
            self.assertNotIn(obsolete_term, display_sources)
        self.assertIn("劣化", display_sources)
        self.assertIn('regressed:"劣化"', display_sources)
        self.assertIn('repeated_regression:"重复劣化"', display_sources)

    def test_overview_uses_ranked_priority_table_instead_of_bubble_chart(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        overview = (ROOT / "templates" / "pages" / "overview.html").read_text(encoding="utf-8")
        self.assertIn("function priorityTable", script)
        self.assertIn("受影响丢帧", script)
        self.assertIn("应用 / 用例", script)
        self.assertIn("目标 / 基线", script)
        self.assertIn("出现劣化的测试次数", script)
        self.assertIn("原子操作不在总览展开", script)
        self.assertNotIn("劣化复现", script)
        self.assertNotIn("function priorityFrontier", script)
        self.assertNotIn("优先处理右上角的大圆", script)
        self.assertIn("操作分布", overview)
        self.assertIn('id="overviewOperationDistribution"', overview)
        self.assertNotIn("<h2>场景分布</h2>", overview)
        self.assertNotIn("劣化场景优先级", overview)

    def test_overview_distributions_use_donut_charts(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        overview = (ROOT / "templates" / "pages" / "overview.html").read_text(encoding="utf-8")
        self.assertIn("function renderDonutChart", script)
        self.assertIn("conic-gradient", script)
        self.assertIn("根因计次", script)
        self.assertIn("基线", script)
        self.assertIn('const rootPalette=["#4668b0"', script)
        self.assertIn('const appPalette=["#2f7d78"', script)
        self.assertIn('[labelKey]:"其他"', script)
        self.assertNotIn("function renderComparisonChart", script)
        self.assertEqual(2, overview.count('class="distribution-donut"'))
        self.assertIn("展示前5项及其他", overview)

    def test_overview_has_one_problem_detail_entry(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        overview = (ROOT / "templates" / "pages" / "overview.html").read_text(encoding="utf-8")
        self.assertNotIn("问题分布透视表", overview)
        self.assertNotIn("pivotTableBody", overview)
        self.assertNotIn("ovFilterApplication", script)
        self.assertIn("问题清单", overview)
        self.assertIn("当前报告未生成问题清单数据", script)

    def test_overview_uses_plain_priority_investigation_title(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn('priorityInsightChart(insights,"优先排查方向与关注要点")', script)
        self.assertNotIn("系统性排查方向与关注要点", script)

    def test_priority_insights_show_problem_and_action_not_algorithm_jargon(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn("问题要点：", script)
        self.assertIn("优先检查：", script)
        self.assertIn("const selected=[],seen=new Set();", script)
        self.assertIn('lensTables(lenses.test_case||[],"整机关键指标对比",true)', script)
        self.assertIn("summaryOnly?'劣化应用 / 用例':'范围'", script)
        self.assertIn("function isLensRegression", script)
        self.assertIn('gpu_submitted:"送显",gpu_not_submitted:"未送显"', script)
        self.assertIn("前沿技术启发", script)
        self.assertIn("application_to_current_problem", script)
        self.assertIn("function lensTables", script)
        self.assertNotIn("版本级系统证据矩阵", script)
        self.assertNotIn('${esc(item.algorithm||"")} · ${esc(item.statistical_unit||"")}', script)


if __name__ == "__main__":
    unittest.main()
