from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional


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
        self.template_dir = template_dir or root / "templates"
        self.static_dir = static_dir or root / "static"

    def render(self, report_data: Dict[str, Any], report_title: str = "丢帧分析报告") -> str:
        self._validate_data(report_data)
        try:
            from jinja2 import Environment, FileSystemLoader, select_autoescape
        except ImportError as exc:
            raise ReportRenderError(
                "Jinja2 is required for report rendering; install the 'report' extra"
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
        return template.render(
            report_title=report_title,
            report_data=report_data,
            report_css=css_path.read_text(encoding="utf-8"),
            report_js=js_path.read_text(encoding="utf-8"),
        )

    def render_file(
        self,
        input_path: Path,
        output_path: Path,
        report_title: str = "丢帧分析报告",
    ) -> Path:
        try:
            report_data = json.loads(input_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ReportRenderError("cannot read report data: %s" % exc) from exc
        html = self.render(report_data, report_title=report_title)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(html, encoding="utf-8")
        return output_path

    @staticmethod
    def _validate_data(report_data: Dict[str, Any]) -> None:
        if not isinstance(report_data, dict):
            raise ReportRenderError("report_data must be an object")
        missing = [key for key in ("overview", "frame") if key not in report_data]
        if missing:
            raise ReportRenderError("report_data missing sections: %s" % ", ".join(missing))
        if not isinstance(report_data["overview"], dict) or not isinstance(report_data["frame"], dict):
            raise ReportRenderError("overview and frame must be objects")
