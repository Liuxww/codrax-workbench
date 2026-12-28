import hashlib
from pathlib import Path
import re

import pytest

from perfsage.workbench.console_help import REFERENCES, reference_document
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.ui_assets import guide_files, load_ui
from test_workbench_app import service


def test_public_guide_and_authenticated_references(service):
    _, client, _, _, _ = service
    home = client.get('/').text
    assert '<title>codrax workbench</title>' in home
    assert 'href="/help/user-guide" target="_blank" rel="noopener"' in home
    assert '/help/user-guide' in home.split('id="login-panel"')[1].split('</section>')[0]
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
    assert client.get('/help/user-guide').content == response.content
    assert client.get('/api/workbench/v1/projects').status_code == 401
    assert client.get('/help/reference/workbench-statistics.md').status_code == 401
    assert client.get('/web/user-guide.html').status_code == 404


def test_anonymous_demo_links_and_assets(service):
    _, client, _, _, _ = service
    client.cookies.clear()
    guide = client.get('/help/user-guide')
    assert 'style-src \'self\'' in guide.headers['content-security-policy']
    assert '<style>' not in guide.text
    demos = ('login', 'analysis', 'reports', 'shared', 'version', 'create',
             'reading', 'operation', 'filters', 'evidence', 'issues', 'transfer', 'replay', 'matching',
             'askframe', 'feedback', 'starttask', 'startread', 'single', 'coverage', 'candidates',
             'chatdemo', 'personal', 'sheet', 'reverse')
    # Keep existing links to the lessons following the retired step 26.
    lessons = dict(enumerate(demos, 1))
    lessons.update({27: 'startcompare', 28: 'recheck', 29: 'followup'})
    assert guide.text.count('<video ') == len(lessons)
    for step, name in lessons.items():
        section = guide.text.split(f'<h2 id="step-{step}">')[1].split('<h2')[0]
        assert f'href="#step-{step}"' in guide.text
        assert f'poster="guide/{name}.png"' in section
        assert f'src="guide/{name}.mp4"' in section
        assert '<video controls playsinline preload="none"' in section
        if name == 'reading':
            assert 'href="guide/reading-en.mp4" hreflang="en"' in section
        assert '无配音' not in section
        if step >= 15:
            assert '含中文讲解和操作提示' in section
            assert 'hreflang=' not in section and 'data-captions=' not in section
    resources = set(re.findall(r'(?:src|poster|href)="guide/([^"]+)"', guide.text))
    assert resources == guide_files(guide.content)
    assert {'manual.css', 'manual.js', 'compare.png', 'results.png'} <= resources
    assert {'shared-ready.png', 'directory-form.png', 'version-form.png', 'version-chosen.png'} <= resources
    assert {'direct.png', 'retention.png', 'plug.png', 'admin.png'} <= resources
    for name in resources:
        response = client.get('/help/guide/' + name)
        assert response.status_code == 200
        if name.endswith('.mp4'):
            assert response.headers['content-type'] == 'video/mp4'
            assert response.content[4:8] == b'ftyp'
            assert b'vide' in response.content
            assert b'soun' in response.content and b'mp4a' in response.content
        elif name.endswith('.png'):
            assert response.headers['content-type'] == 'image/png'
            assert response.content.startswith(b'\x89PNG')
    for name in ('review.mp4', 'review.png', 'private.mp4', 'app.js', 'user-guide.html', 'codrax-windows-template.xlsx'):
        assert client.get('/help/guide/' + name).status_code == 404


def test_guide_is_packaged_release_asset_and_matches_source():
    _, _, assets = load_ui()
    content = assets['user-guide.html'].decode('utf-8')
    root = Path(__file__).resolve().parents[1]
    source = (root / 'docs/codrax-console-user-guide.md').read_text(encoding='utf-8')
    digest = hashlib.sha256(source.encode('utf-8')).hexdigest()
    assert 'content="' + digest + '"' in content
    titles = re.findall(r'^#{1,3} (.+?)(?: \{#[a-z0-9-]+\})?$', source, re.M)
    assert all(title in content for title in titles)
    package = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'workbench/web/*.html' in package
    assert all('workbench/web/guide/*' + Path(name).suffix in package for name in guide_files(assets['user-guide.html']))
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
    assert drafts[3]['time_range']==dict(start_ms=12000,end_ms=18000,
        start_ns='12000000000',end_ns='18000000000',time_basis='trace-auto')
    assert drafts[5]['frame_platform_by_side']==dict(target='guest',baseline='aosp')
    assert drafts[6]['relative_path']=='music_01/hitrace'
    assert drafts[8]['product_name']=='示例手机' and drafts[8]['version_name']=='build-20261014'


def test_guide_navigation_targets_existing_headings():
    _, _, assets = load_ui()
    html = assets['user-guide.html'].decode('utf-8')
    links = re.findall(r'href="#([^"]+)"', html)
    ids = set(re.findall(r'id="([^"]+)"', html))
    assert set(links) <= ids
    nav = html.split('<nav aria-label="手册目录">')[1].split('</nav>')[0]
    assert '视频示例' not in nav and '功能参考' not in nav
    assert not re.search(r'<a [^>]+>\d+ ', nav)
    groups = re.findall(r'<details name="guide-category"><summary>([^<]+)</summary>(.*?)</details>', nav, re.S)
    sections = re.findall(r'<section aria-label="([^"]+)">(.*?)</section>', html, re.S)
    assert [name for name, _ in groups] == [name for name, _ in sections]
    assert re.findall(r'href="#([^"]+)"', nav) == re.findall(r'<h2 id="([^"]+)">', html)
    for (_, menu), (_, section) in zip(groups, sections):
        assert re.findall(r'<a href="#([^"]+)">([^<]+)</a>', menu) == re.findall(r'<h2 id="([^"]+)">([^<]+)</h2>', section)
    menus = dict(groups)
    assert '校验帧匹配结果' in menus['操作回放与帧匹配']
    assert {'report-help', 'tools', 'differences', 'retention', 'account-help', 'admin'} <= ids
    assert re.findall(r'href="#([^"]+)"', menus['创建分析任务']) == [
        'step-6', 'compare', 'options', 'step-24', 'windows', 'schedule']
    assert 'href="#direct"' in menus['数据接入'] and 'href="#resume"' in menus['数据接入']
    assert 'href="#commands"' in menus['对话与技能'] and '#step-24' not in menus['对话与技能']
    assert 'href="#report-help"' in menus['报告分享与问题反馈']
    assert '应用丢帧数量对比' in dict(sections)['应用与操作统计']
    assert '操作丢帧数量对比' in dict(sections)['应用与操作统计']
    assert 'step-26' not in html and '回放验收' not in html and '验收操作回放' not in html
    for name, steps in [('帧分析与取证', (25,)), ('操作回放与帧匹配', (13, 14)),
                        ('应用启动分析', (27,)), ('任务与数据管理', (28, 29))]:
        assert all(f'href="#step-{step}"' in menus[name] for step in steps)
    assert {'reverse-frames', 'recheck', 'followup'} <= ids
    assert '问题清单' not in html and '主要问题' not in html
