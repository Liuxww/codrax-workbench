"""Shared, offline presentation watermark; never changes analysis payloads."""
from pathlib import Path

MARKER = '<meta name="codrax-watermark" content="1">'


def watermark_html(html):
    if MARKER in html:
        return html
    script=(Path(__file__).parent/'workbench'/'web'/'watermark.js').read_text(encoding='utf-8')
    style=MARKER+'<style>.codrax-output-watermark{position:fixed;right:16px;bottom:10px;z-index:20;color:#777;background:rgba(255,255,255,.85);padding:2px 6px;border-radius:4px;font:12px Arial,sans-serif;pointer-events:none;user-select:none}@media print{.codrax-output-watermark{position:fixed;color:#888}}</style>'
    footer='<div class="codrax-output-watermark" aria-label="由 Codrax 生成">Codrax</div><script>'+script+'</script>'
    html=html.replace('</head>',style+'</head>',1) if '</head>' in html else style+html
    return html.replace('</body>',footer+'</body>',1) if '</body>' in html else html.replace('</html>',footer+'</html>',1)
