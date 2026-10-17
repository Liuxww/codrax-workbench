"""Render the unchanged overview template and assets with synthetic input only."""
import json
import sys
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape

root = Path(__file__).resolve().parents[2]
data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
env = Environment(loader=FileSystemLoader(str(root / "templates")),
                  autoescape=select_autoescape(["html"]))
body = env.get_template("pages/overview.html").render(
    report_data=data, layout=data["report_layout"])
css = (root / "static/report.css").read_text(encoding="utf-8")
scripts = "\n".join((root / "static" / name).read_text(encoding="utf-8")
                    for name in ("frame_trace_evidence.js", "report.js"))
encoded = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
document = '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>原总览页面 合成数据</title><style>''' + css + '''</style>
<style>body{background:transparent}.page-container{width:100%;padding:0;margin:0}</style>
</head><body><main class="page-container">''' + body + '''</main>
<script>const REPORT_DATA = ''' + encoded + ''';
// The containing design page owns its URL; the original renderer stays unchanged.
history.replaceState = function() {};
</script><script>''' + scripts + '''</script>
<script>
new ResizeObserver(()=>parent.postMessage({type:'report-overview-height',height:Math.ceil(document.body.getBoundingClientRect().height)},'*')).observe(document.body);
</script></body></html>'''
sys.stdout.buffer.write(document.encode("utf-8"))
