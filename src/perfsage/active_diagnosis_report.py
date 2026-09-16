"""Offline rendering of investigation evidence, without any model requests."""
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape


def render_active_report(result):
    env = Environment(loader=FileSystemLoader(str(Path(__file__).resolve().parents[2] / "templates")),
                      autoescape=select_autoescape(["html"]))
    return env.get_template("active_diagnosis.html").render(result=result)
