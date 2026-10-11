from __future__ import annotations

import json
import logging
from pathlib import Path
import sys
from typing import Any, Dict, Optional


LOGGER = logging.getLogger("perfsage.pipeline")


class ReportRenderError(RuntimeError):
    pass


class ReportRenderer:
    """Render the bundled Jinja report as one self-contained offline HTML file."""

    def __init__(
        self,
        project_root: Optional[Path] = None,
        template_dir: Optional[Path] = None,
        static_dir: Optional[Path] = None,
    ):
        root = project_root or Path(__file__).resolve().parents[2]
        source_templates=root / "templates"
        source_static=root / "static"
        installed_root=Path(sys.prefix)
        self.template_dir = template_dir or (source_templates if source_templates.is_dir() else installed_root / "templates")
        self.static_dir = static_dir or (source_static if source_static.is_dir() else installed_root / "static")

    def render(self, report_data: Dict[str, Any], report_title: str = "codrax分析报告") -> str:
        LOGGER.info(json.dumps({"stage": "html_render", "status": "started"}, ensure_ascii=False, sort_keys=True))
        self._validate_data(report_data)
        try:
            from jinja2 import Environment, FileSystemLoader, select_autoescape
        except ImportError as exc:
            raise ReportRenderError(
                "Jinja2 is required for report rendering; reinstall the complete PerfSage package"
            ) from exc

        template_path = self.template_dir / "report.html"
        css_path = self.static_dir / "report.css"
        js_path = self.static_dir / "report.js"
        for path in (template_path, css_path, js_path):
            if not path.is_file():
                raise ReportRenderError("report asset not found: %s" % path)

        environment = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )
        template = environment.get_template("report.html")
        html = template.render(
            report_title=report_title,
            report_data=report_data,
            report_css=css_path.read_text(encoding="utf-8"),
            report_js="\n".join(p.read_text(encoding="utf-8") for p in (
                js_path.with_name("frame_trace_evidence.js"), js_path.with_name("operation_evidence.js"),
                js_path.with_name("resource_tables.js"),
                js_path.with_name("frame_timeline.js"),
                js_path, js_path.with_name("local_trace.js")) if p.exists()),
        )
        LOGGER.info(json.dumps({
            "stage": "html_render", "status": "completed",
            "html_bytes": len(html.encode("utf-8")),
            "frame_solution_count": len((report_data.get("solutions") or {}).get("frame", {})),
            "overview_solution_count": len((report_data.get("solutions") or {}).get("overview", [])),
        }, ensure_ascii=False, sort_keys=True))
        from .output_branding import watermark_html
        return watermark_html(html)

    def render_file(
        self,
        input_path: Path,
        output_path: Path,
        report_title: str = "codrax分析报告",
    ) -> Path:
        try:
            report_data = json.loads(input_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ReportRenderError("cannot read report data: %s" % exc) from exc
        html = self.render(report_data, report_title=report_title)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        from .output_branding import write_report
        from .report_recovery import atomic_text
        return write_report(output_path,html,atomic_text)

    @staticmethod
    def _validate_data(report_data: Dict[str, Any]) -> None:
        if not isinstance(report_data, dict):
            raise ReportRenderError("report_data must be an object")
        missing = [key for key in ("overview", "frame") if key not in report_data]
        if missing:
            raise ReportRenderError("report_data missing sections: %s" % ", ".join(missing))
        if not isinstance(report_data["overview"], dict) or not isinstance(report_data["frame"], dict):
            raise ReportRenderError("overview and frame must be objects")
        items = report_data["frame"].get("items", [])
        if not isinstance(items, list):
            raise ReportRenderError("frame.items must be an array")
        for index, item in enumerate(items):
            path = "frame.items[%d]" % index
            if not isinstance(item, dict):
                raise ReportRenderError("%s must be an object" % path)
            frame_key = item.get("frame_key")
            if not isinstance(frame_key, str) or not frame_key:
                raise ReportRenderError("%s.frame_key is required" % path)
            target = item.get("target")
            if not isinstance(target, dict):
                raise ReportRenderError("%s.target must be an object" % path)
            if "frame_id" in target:
                raise ReportRenderError(
                    "%s.target.frame_id is unsupported; use target.function_name" % path
                )
            function_name = target.get("function_name")
            if not isinstance(function_name, str) or not function_name:
                raise ReportRenderError("%s.target.function_name is required" % path)
            baseline = item.get("baseline")
            if baseline is not None:
                if not isinstance(baseline, dict):
                    raise ReportRenderError("%s.baseline must be an object or null" % path)
                if "frame_id" in baseline:
                    raise ReportRenderError(
                        "%s.baseline.frame_id is unsupported; use baseline.function_name" % path
                    )
                if not isinstance(baseline.get("function_name"), str) or not baseline.get("function_name"):
                    raise ReportRenderError("%s.baseline.function_name is required" % path)

        issue_list = report_data["overview"].get("issue_list", [])
        if not isinstance(issue_list, list):
            raise ReportRenderError("overview.issue_list must be an array")
        for index, issue in enumerate(issue_list):
            if not isinstance(issue, dict):
                raise ReportRenderError("overview.issue_list[%d] must be an object" % index)
            if "representative_frame_ids" in issue:
                raise ReportRenderError(
                    "overview.issue_list[%d].representative_frame_ids is unsupported; "
                    "use representative_frame_keys" % index
                )
            frame_keys = issue.get("representative_frame_keys", [])
            if not isinstance(frame_keys, list) or any(
                not isinstance(value, str) or not value for value in frame_keys
            ):
                raise ReportRenderError(
                    "overview.issue_list[%d].representative_frame_keys must be an array of strings"
                    % index
                )
