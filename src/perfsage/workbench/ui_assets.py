"""Freeze a coherent UI and identify the installed workbench release at startup."""
import hashlib
from pathlib import Path


def load_ui():
    root = Path(__file__).parent
    web = root / 'web'
    assets = {name: (web / name).read_bytes() for name in (
        'app.js', 'chat-text.js', 'style.css', 'codrax.svg', 'watermark.js', 'upload-hash.js',
        'user-guide.html', 'report.html', 'report.js')}
    html = (web / 'index.html').read_text(encoding='utf-8')
    digest = hashlib.sha256()
    for path in sorted(root.glob('*.py')):
        digest.update(path.name.encode()); digest.update(path.read_bytes())
    digest.update(html.encode())
    for name, content in sorted(assets.items()):
        digest.update(name.encode()); digest.update(content)
    release = digest.hexdigest()[:24]
    html = html.replace('</head>', '<meta name="workbench-release" content="' + release + '"></head>')
    for name in assets:
        html = html.replace('/web/' + name, '/web/' + name + '?v=' + release)
    return release, html, assets
