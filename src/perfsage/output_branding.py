"""Shared, offline presentation watermark; never changes analysis payloads."""
from pathlib import Path
import os
import re
import uuid
import base64

MARKER = '<meta name="codrax-watermark" content="1">'
REPORT_NAME = 'codrax-report.html'


def report_path(directory):
    directory=Path(directory)
    branded=directory/REPORT_NAME
    return branded if branded.is_file() else directory/'report.html'


def public_output_name(name):
    return REPORT_NAME if name=='report.html' else name


def write_report(path,html,writer):
    """Publish branded output with a storage-sharing legacy entry.

    Caller supplies its atomic writer/publication guard; explicit custom names
    are preserved. Compatibility links never point outside the run.
    """
    path=Path(path)
    if path.name!='report.html':
        writer(path,html)
        return path
    branded=path.with_name(REPORT_NAME)
    writer(branded,html)
    temporary=path.with_name('.report-link-'+uuid.uuid4().hex)
    try:
        os.link(branded,temporary)
        os.replace(temporary,path)
    except OSError:
        # Mounted storage may not support links. Old readers parse the full
        # legacy HTML, so a redirect cannot replace this compatibility entry.
        writer(path,html)
    finally:
        if temporary.exists():temporary.unlink()
    return branded


def watermark_html(html):
    if MARKER in html:
        return html
    html=re.sub(r'(<title\b[^>]*>)(.*?)(</title>)',
                lambda m:m.group(0) if 'codrax' in m.group(2).lower() else
                m.group(1)+'Codrax · '+m.group(2)+m.group(3),html,count=1,flags=re.I|re.S)
    html=html.replace('</head>','<meta name="generator" content="Codrax"></head>',1)
    logo=(Path(__file__).parent/'workbench'/'web'/'codrax.svg').read_bytes()
    logo_url='data:image/svg+xml;base64,'+base64.b64encode(logo).decode('ascii')
    logo_head=('<link rel="icon" type="image/svg+xml" href="'+logo_url+'">'
               '<style>.brand-mark{width:28px;height:28px;flex-shrink:0;border-radius:8px;'
               'background:transparent url("'+logo_url+'") center/contain no-repeat}</style>')
    html=html.replace('</head>',logo_head+'</head>',1)
    script=(Path(__file__).parent/'workbench'/'web'/'watermark.js').read_text(encoding='utf-8')
    style=MARKER+'<style>.codrax-output-watermark{position:fixed;right:16px;bottom:10px;z-index:20;color:#777;background:rgba(255,255,255,.85);padding:2px 6px;border-radius:4px;font:12px Arial,sans-serif;pointer-events:none;user-select:none}@media print{.codrax-output-watermark{position:fixed;color:#888}}</style>'
    footer='<div class="codrax-output-watermark" aria-label="由 Codrax 生成">Codrax</div><script>'+script+'</script>'
    html=html.replace('</head>',style+'</head>',1) if '</head>' in html else style+html
    return html.replace('</body>',footer+'</body>',1) if '</body>' in html else html.replace('</html>',footer+'</html>',1)
