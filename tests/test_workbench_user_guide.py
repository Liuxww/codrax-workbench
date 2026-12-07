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
    home = client.get('/').text
    assert '<title>codrax workbench</title>' in home
    assert 'href="/help/user-guide" target="_blank" rel="noopener"' in home
    response = client.get('/help/user-guide')
    assert response.status_code == 200
    assert response.headers['content-type'].startswith('text/html')
    assert '<table>' in response.text and '<h1' in response.text
    assert 'codrax workbench 使用手册' in response.text
    assert '不要拆成四个独立分析任务' in response.text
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
    source = (root / 'docs/codrax-console-user-guide.md').read_text(encoding='utf-8')
    digest = hashlib.sha256(source.encode('utf-8')).hexdigest()
    assert 'content="' + digest + '"' in content
    titles = re.findall(r'^#{1,3} (.+)$', source, re.M)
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


def test_published_natural_language_examples_open_supported_drafts_without_model():
    from perfsage.workbench.assistant import plan
    source=Path(__file__).resolve().parents[1]/'docs/codrax-console-user-guide.md'
    examples=re.findall(r'```text\n(.*?)\n```',source.read_text(encoding='utf-8'),re.S)[:10]
    assert len(examples)==10
    context=dict(datasets=[dict(id='one'),dict(id='two')],
                 roots=[dict(id='shared',label='测试共享')])
    drafts=[]
    for message in examples:
        attachments=[dict(id='one'),dict(id='two')] if '两份' in message else [dict(id='one')]
        result=plan({},message,context=dict(context,attachments=attachments))
        assert result['source']=='builtin',message
        assert result['plan']['action'] in ('submit_analysis','import_directory','import_version'),message
        drafts.append(result['plan']['parameters'])
    assert drafts[0]['mode']=='frame_duration' and drafts[0]['duration_threshold_ms']==50
    assert drafts[2]['analysis_kind']=='startup'
    assert drafts[3]['time_range']==dict(start_ms=12000,end_ms=18000)
    assert drafts[5]['frame_platform_by_side']==dict(target='guest',baseline='aosp')
    assert drafts[6]['relative_path']=='music_01/hitrace'
    assert drafts[8]['product_name']=='示例手机' and drafts[8]['version_name']=='build-20261014'


def test_guide_navigation_targets_existing_headings():
    _,_,assets=load_ui();html=assets['user-guide.html'].decode('utf-8')
    links=re.findall(r'href="#([^"]+)"',html)
    ids=set(re.findall(r'id="([^"]+)"',html))
    assert len(links)>=10 and set(links)<=ids
