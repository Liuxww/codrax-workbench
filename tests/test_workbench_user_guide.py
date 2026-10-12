import hashlib
from pathlib import Path
import re

import pytest

from perfsage.workbench.console_help import REFERENCES, reference_document
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.ui_assets import load_ui
from test_workbench_app import service


def test_guide_link_and_authenticated_online_reading(service):
    _, client, _, _, _ = service
    assert 'href="/help/user-guide" target="_blank" rel="noopener"' in client.get('/').text
    response = client.get('/help/user-guide')
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert '<table>' in response.text and '<h1' in response.text
    assert 'Codrax 控制台用户使用手册' in response.text
    assert '两组目标对两组基线' in response.text
    for name in REFERENCES:
        assert '/help/reference/' + name in response.text
        download = client.get('/help/reference/' + name)
        assert download.status_code == 200
        assert download.headers['content-type'].startswith('text/markdown')
    client.cookies.clear()
    assert client.get('/help/user-guide').status_code == 401
    assert client.get('/help/reference/workbench-statistics.md').status_code == 401
    assert client.get('/web/user-guide.html').status_code == 404


def test_guide_is_packaged_release_asset_and_matches_source():
    _, _, assets = load_ui()
    content = assets['user-guide.html'].decode('utf-8')
    root = Path(__file__).resolve().parents[1]
    digest = hashlib.sha256((root / 'docs/codrax-console-user-guide.md').read_bytes()).hexdigest()
    assert 'content="' + digest + '"' in content
    titles = re.findall(r'^#{1,3} (.+)$', (root / 'docs/codrax-console-user-guide.md').read_text(encoding='utf-8'), re.M)
    assert all(title in content for title in titles)
    package = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'workbench/web/*.html' in package
    assert all('docs/' + name in package for name in REFERENCES)


def test_reference_allowlist_and_installed_location(monkeypatch, tmp_path):
    import perfsage.workbench.console_help as help_module
    monkeypatch.setattr(help_module, '__file__', str(tmp_path / 'installed/lib/perfsage/workbench/console_help.py'))
    monkeypatch.setattr(help_module.sys, 'prefix', str(tmp_path / 'installed'))
    name = 'workbench-statistics.md'
    path = tmp_path / 'installed/share/perfsage/docs' / name
    path.parent.mkdir(parents=True)
    path.write_text('synthetic help', encoding='utf-8')
    assert reference_document(name) == path
    for invalid in ('deployment.json', '../service.sqlite', 'private.md'):
        with pytest.raises(WorkbenchError):
            reference_document(invalid)
