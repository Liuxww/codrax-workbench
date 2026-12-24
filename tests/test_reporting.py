import json
import tempfile
import unittest
from pathlib import Path

from perfsage.reporting import ReportRenderError, ReportRenderer


ROOT = Path(__file__).resolve().parents[1]


class ReportingTest(unittest.TestCase):
    def test_version_retry_pending_and_failed_states_remain_explicit_after_sanitization(self):
        for status in ('pending','failed','unavailable','timeout'):
            with self.subTest(status=status):
                data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf8'))
                data['report_layout']=dict(report_kind='trace',has_baseline=True)
                data['overview']['agent_version_summary']=dict(status=status,html='PRIVATE-OLD-FAILURE')
                html=ReportRenderer(project_root=ROOT).render(data)
                overview=html.split('id="page-overview"',1)[1].split('id="page-',1)[0]
                self.assertIn('结论生成中' if status=='pending' else '版本总结生成失败',overview)
                self.assertNotIn('PRIVATE-OLD-FAILURE',html)
                self.assertNotIn('LangChain',overview)

    def test_version_summary_title_hides_implementation_framework(self):
        data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf8'))
        data['report_layout']=dict(report_kind='trace',has_baseline=True)
        data['overview']['agent_version_summary']=dict(status='succeeded',
            input_coverage='saved_operation_statistics_and_codrax_results',html='<p>已保存的逐帧调查结论</p>')
        html=ReportRenderer(project_root=ROOT).render(data)
        self.assertNotIn('LangChain',html)
        self.assertIn('已保存的逐帧调查结论',html)

    def test_no_version_generation_plan_does_not_show_pending(self):
        data=json.loads((ROOT/'sample_report_data.json').read_text(encoding='utf8'))
        data['overview'].pop('agent_version_summary',None)
        html=ReportRenderer(project_root=ROOT).render(data)
        overview=html.split('id="page-overview"',1)[1].split('id="page-',1)[0]
        self.assertNotIn('结论生成中',overview)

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
        self.assertNotIn('globalThis.PerfSageFrameTimeline =', html)
        self.assertIn('id="page-overview"', html)
        self.assertIn('id="page-frame"', html)
        self.assertNotRegex(html, r'<script\b[^>]*\bsrc=')
        self.assertNotRegex(html, r'<link\b[^>]*\brel=["\']stylesheet["\']')
        self.assertNotIn("{{ report_data", html)
        self.assertNotIn('id="rootCauseSolutionSummary"', html)
        self.assertNotIn('id="rootCauseSolutionList"', html)

    def test_overview_omits_comparison_basis_card(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        data["comparison_audit"] = {
            "method_label": "可信配对", "qualified": True,
            "target": {"execution_count": 2, "raw": 3, "median": 1.5, "q1": 1, "q3": 2},
            "baseline": {"execution_count": 2, "raw": 2, "median": 1, "q1": 1, "q3": 1},
        }
        html = ReportRenderer(project_root=ROOT).render(data)
        overview = html.split('id="page-overview"', 1)[1].split('id="page-frame"', 1)[0]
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
        # A baseline candidate and an SVG drawing point use capture-local
        # VSync IDs. Only the report card identity migrated to frame_key.
        import re
        script = re.sub(r"\b(?:candidate|c)\.frame_id\b", "", script)
        script = script.replace('<g data-drawing-point="${side}" data-frame-id="${esc(id)}"', "")
        for legacy in ("frame_id", "representative_frame_ids", "data-frame-id", "dataset.frameId"):
            self.assertNotIn(legacy, script)
            self.assertNotIn(legacy, sample)

    def test_frontend_displays_target_and_baseline_function_name_as_frame_id(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn('${kv("帧 ID",frameIdentityLabel(data))}', script)
        self.assertIn('data?.frame_display_name || data?.function_name', script)
        self.assertIn('`帧 ID：${esc(frameDisplayName(i,idx))}`', script)

    def test_only_unmatched_reason_is_shown(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertNotIn('匹配原因：', script)
        self.assertIn('${esc(match?.reason||"没有满足匹配条件的基线帧")}', script)
        self.assertNotIn('kv("匹配原因",data?.match_reason)', script)

    def test_frame_key_evidence_is_enabled(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        self.assertIn("const SHOW_FRAME_KEY_EVIDENCE = true;", script)
        self.assertIn('class="horizontal-evidence-table"', script)
        self.assertIn('class="paired-evidence-table"', script)
        self.assertIn("<th>目标</th><th>基线</th><th>差值（目标−基线）</th>", script)
        self.assertNotIn("<th>指标</th><th>目标</th><th>基线</th><th>差值</th>", script)
        self.assertIn("function compactCauseEvidence", script)
        self.assertIn("function frameKeyEvidence", script)
        self.assertGreaterEqual(
            script.count("if(!SHOW_FRAME_KEY_EVIDENCE)return"), 2
        )

    def test_target_worse_than_baseline_is_always_called_degradation(self):
        display_sources = "\n".join(
            path.read_text(encoding="utf-8")
            for path in [ROOT / "static" / "report.js", *sorted((ROOT / "templates" / "pages").glob("*.html"))]
        )
        self.assertNotIn("退化", display_sources)
        for obsolete_term in ("性能回归", "重复回归", "回归trial"):
            self.assertNotIn(obsolete_term, display_sources)
        self.assertIn("劣化", display_sources)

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
        for note in ("展示前5项及其他", "图例附基线", "快速识别目标版本", "版本 Agent 归纳",
                     "差值相同时", "目录记录不代表", "两侧分别排序", "同名问题合并展示"):
            self.assertNotIn(note, overview)

    def test_overview_has_one_problem_detail_entry(self):
        script = (ROOT / "static" / "report.js").read_text(encoding="utf-8")
        overview = (ROOT / "templates" / "pages" / "overview.html").read_text(encoding="utf-8")
        self.assertNotIn("问题分布透视表", overview)
        self.assertNotIn("pivotTableBody", overview)
        self.assertNotIn("ovFilterApplication", script)
        self.assertIn("问题清单", overview)
        self.assertIn("当前报告未生成问题清单数据", script)

if __name__ == "__main__":
    unittest.main()
