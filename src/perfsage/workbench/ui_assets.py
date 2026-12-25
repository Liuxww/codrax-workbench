"""Freeze a coherent UI and identify the installed workbench release at startup."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess


def workbench_version(root, *, building=False):
    """Capture a build once. A source checkout has only a commit date."""
    identity = root / 'interpreter.json'
    if not building and identity.is_file():
        return json.loads(identity.read_text(encoding='utf-8'))['workbench_build']

    date = datetime.now(timezone.utc) if building else None
    origin = 'build'
    revision = None
    timestamp = None
    dirty = False
    receipt = root / 'release.json'
    if (root / '.git').exists():
        git = ['git', '--no-optional-locks', '-C', str(root)]
        try:
            commit = subprocess.check_output([*git, 'log', '-1', '--format=%H %ct'],
                                             stderr=subprocess.PIPE, timeout=5)
            dirty = bool(subprocess.check_output([*git, 'status', '--porcelain', '--untracked-files=normal',
                         '--', 'src', 'native', 'templates', 'static', 'deploy/workbench-linux', 'pyproject.toml',
                         'docs', 'scripts/build_workbench_linux_bundle.py'], stderr=subprocess.PIPE, timeout=5))
        except (OSError, subprocess.SubprocessError):
            # Git may be unavailable to the service account.
            pass
        else:
            revision, timestamp = commit.decode('ascii').split()
    elif archived := re.fullmatch(r'([0-9a-f]{40}) (\d+)', '$Format:%H %ct$'):
        # git archive expands the placeholder before the checkout is lost.
        revision, timestamp = archived.groups()
    elif receipt.is_file():
        data = json.loads(receipt.read_text(encoding='utf-8'))
        if data.get('schema') == 'perfsage-linux-http-bundle/1' and 'workbench_build' in data:
            return data['workbench_build']
        revision = data.get('git_revision')
        if not isinstance(revision, str) or not re.fullmatch('[0-9a-fA-F]{7,40}', revision):
            revision = None
        dirty = bool(data.get('local_change_count') or data.get('local_overlay'))
        if not building and revision:
            date = datetime.fromtimestamp(receipt.stat().st_mtime, timezone.utc)
            origin = 'receipt'
    if not building and timestamp:
        date = datetime.fromtimestamp(int(timestamp), timezone.utc)
        origin = 'commit'
    return dict(workbench='0.1.' + date.strftime('%Y%m%d') if date else 'dev',
                workbench_revision=revision, workbench_dirty=dirty, workbench_date_source=origin)


def guide_files(html):
    """Only publish local resources referenced by the packaged manual."""
    return set(re.findall(r'(?:src|href|poster)="guide/([a-z0-9-]+\.(?:css|js|png|mp4))"', html.decode('utf-8')))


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
    for name in sorted(guide_files(assets['user-guide.html'])):
        digest.update(name.encode())
        digest.update((web / 'guide' / name).read_bytes())
    release = digest.hexdigest()[:24]
    html = html.replace('</head>', '<meta name="workbench-release" content="' + release + '"></head>')
    for name in assets:
        html = html.replace('/web/' + name, '/web/' + name + '?v=' + release)
    return release, html, assets
