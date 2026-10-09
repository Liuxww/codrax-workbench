"""Static deployment and browser safety boundaries; not an E2E substitute."""
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import perfsage.workbench


ROOT = Path(perfsage.workbench.__file__).parent / 'web'


def test_product_version_choices_and_radar_label():
    html = (ROOT / 'index.html').read_text(encoding='utf-8')
    document = Document(html)
    ids = {attrs.get('id'): (tag, attrs) for tag, attrs in document.tags if 'id' in attrs}
    assert ids['version-product'][0] == 'select' and ids['version-number'][0] == 'select'
    assert 'disabled' not in ids['version-product'][1]  # Query on demand; missing provider reports unavailable.
    assert '<option value="jank_event_sync">雷达</option>' in html
    assert '创建数据，运行分析时再下载' in html
    assert ids['platform-select'][0]=='select'
    assert '<option value="aosp">AOSP</option>' in html and '<option value="harmony">鸿蒙</option>' in html
    assert ids['version-side'][0]=='select'
    assert 'version-baseline-1-product' not in ids
    for prefix in ('version-target-2',):
        assert ids[prefix+'-product'][0] == 'select'
        assert ids[prefix+'-number'][0] == 'select'
    assert '每次获取一种用途的数据，最多选择 2 组' in html


class Document(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_static_assets_are_local_and_do_not_load_reports_automatically():
    document = Document((ROOT / 'index.html').read_text(encoding='utf-8'))
    scripts = [attrs for tag, attrs in document.tags if tag == 'script']
    assert scripts == [{'type': 'module', 'src': '/web/app.js'}]
    assert (ROOT / 'app.js').is_file() and (ROOT / 'style.css').is_file()
    assert [attrs['href'] for tag, attrs in document.tags if tag == 'link'] == ['/web/style.css']
    for tag, attrs in document.tags:
        assert not any(key.lower().startswith('on') for key in attrs)
        assert not any(attrs.get(key, '').startswith(('https:', 'http:', '//', 'file:')) for key in ('src', 'href'))
        if tag == 'iframe':
            assert attrs['sandbox'] == 'allow-scripts'
            assert 'src' not in attrs


def test_javascript_ids_resolve_and_fields_have_labels():
    document = Document((ROOT / 'index.html').read_text(encoding='utf-8'))
    ids = [attrs['id'] for _, attrs in document.tags if 'id' in attrs]
    assert len(ids) == len(set(ids))
    source = (ROOT / 'app.js').read_text(encoding='utf-8')
    assert set(re.findall(r"\$\('([^']+)'\)", source)) <= set(ids)
    assert 'aria-live="polite"' in (ROOT / 'index.html').read_text(encoding='utf-8')
    assert ':focus-visible' in (ROOT / 'style.css').read_text(encoding='utf-8')
    assert '@media' in (ROOT / 'style.css').read_text(encoding='utf-8')


def test_dynamic_content_has_no_html_or_code_execution_sinks():
    source = (ROOT / 'app.js').read_text(encoding='utf-8')
    for unsafe in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(', 'new Function', 'localStorage', 'sessionStorage'):
        assert unsafe not in source
    assert 'textContent' in source
    assert "credentials:'same-origin'" in source
    assert "headers['X-CSRF-Token'] = state.csrf" in source
    assert "cache:'no-store'" in source


def test_report_bridge_has_source_origin_and_per_load_checks():
    source = (ROOT / 'app.js').read_text(encoding='utf-8')
    assert "event.source !== $('report-frame').contentWindow" in source
    assert "event.origin !== 'null'" in source
    assert "data.load_id !== reportBridge.loadId" in source
    assert "data.type !== 'perfsage.evidence'" in source
    assert 'encodeURIComponent(reference.evidenceId)' in source
    assert 'window.open' not in source
    assert 'data.url' not in source and 'data.path' not in source
    assert "(evidence.allowed_actions || []).includes('download')" in source
    assert '/assets/${encodeURIComponent(evidence.asset_id)}/download' in source
    assert 'encodeURIComponent(reference.projectId)' in source


def test_actions_and_submission_remain_server_driven():
    source = (ROOT / 'app.js').read_text(encoding='utf-8')
    assert "const actions = job.allowed_actions || []" in source
    assert "actions.includes('cancel')" in source and "actions.includes('resume')" in source
    assert "(artifact.allowed_actions || []).includes('online')" in source
    assert "state.pending?.digest !== digest" in source
    assert 'request_key:state.pending.key' in source
    assert 'setTimeout(poll,delay)' in source
    assert 'document.hidden ? 15000 : 4000' in source
    assert '?limit=20' in source and 'encodeURIComponent(state.jobCursor)' in source
    assert 'engine_run_id' not in source
    assert "windows:[]" in source
    assert "hasExcel ? 'fence-gap' : 'trace'" in source
    assert 'windows-input' not in source


def test_javascript_parses_when_node_is_available():
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node optional syntax checker unavailable; deployed UI does not require Node')
    completed = subprocess.run([node, '--check', str(ROOT / 'app.js')], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_real_ui_handlers_poll_and_retry_without_duplicate_jobs():
    node=shutil.which('node')
    if node is None:pytest.skip('Node optional UI behavior runner unavailable')
    script=Path(__file__).with_name('workbench_web_behavior.cjs')
    completed=subprocess.run([node,str(script),str(ROOT/'app.js')],capture_output=True,text=True,encoding='utf-8',timeout=20)
    assert completed.returncode==0,completed.stdout+completed.stderr


def test_service_stop_surface_does_not_grant_report_access():
    source = (ROOT / 'app.js').read_text(encoding='utf-8')
    body = source.split('async function loadResources()', 1)[1].split("$('login-form')", 1)[0]
    assert 'if (!state.user) return' in body
    assert "request('/admin/health')" in body and "request('/admin/resources')" in body
    assert '/admin/jobs/${encodeURIComponent(job.id)}/stop' in body
    assert 'reason.length > 256' in body and 'body:{reason}' in body
    assert 'openReport' not in body and 'showJob' not in body
    assert 'project_id' not in body and 'engine_run_id' not in body
