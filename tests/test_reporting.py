import json
import tempfile
import unittest
from pathlib import Path

from perfsage.reporting import ReportRenderError, ReportRenderer


ROOT = Path(__file__).resolve().parents[1]


class ReportingTest(unittest.TestCase):
    def test_renders_self_contained_report(self):
        data = json.loads((ROOT / "sample_report_data.json").read_text(encoding="utf-8"))
        html = ReportRenderer(project_root=ROOT).render(data, report_title="PerfSage Test")
        self.assertIn("<title>PerfSage Test</title>", html)
        self.assertIn("const REPORT_DATA =", html)
        self.assertIn('id="page-overview"', html)
        self.assertNotIn("{{ report_data", html)
        self.assertIn('id="solutionSummary"', html)
        self.assertIn('id="solutionList"', html)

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


if __name__ == "__main__":
    unittest.main()
