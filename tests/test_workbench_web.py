"""Static deployment and browser safety boundaries; not an E2E substitute."""
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess

import pytest
import perfsage.workbench


ROOT = Path(perfsage.workbench.__file__).parent / 'web'


def test_conversation_home_and_persistent_sidebar():
    html=(ROOT / 'index.html').read_text(encoding='utf-8')
    document=Document(html)
    ids={attrs.get('id'):attrs for _,attrs in document.tags if 'id' in attrs}
    assert ids['workspace']['data-page']=='assistant'
    assert 'hidden' not in ids['tab-assistant']
    assert ids['assistant-toggle']['aria-selected']=='true'
    assert 'Codrax 助手' not in html
    source=(ROOT / 'app.js').read_text(encoding='utf-8')
    enter=source.split('async function enter(session) {',1)[1].split('async function selectProject',1)[0]
    assert "tab('assistant')" in enter and "tab('jobs')" not in enter
    assert 'workspace-sidebar' in html


def test_product_version_choices_and_radar_label():
    html = (ROOT / 'index.html').read_text(encoding='utf-8')
    document = Document(html)
    ids = {attrs.get('id'): (tag, attrs) for tag, attrs in document.tags if 'id' in attrs}
    assert ids['version-product'][0] == 'select' and ids['version-number'][0] == 'select'
    assert 'disabled' not in ids['version-product'][1]  # Query on demand; missing provider reports unavailable.
    assert '<option value="jank_event_sync" selected>雷达</option>' in html
    assert ids['platform-select'][0]=='select'
    assert '<option value="aosp">安卓应用</option>' in html and '<option value="harmony">鸿蒙应用</option>' in html
    assert '<option value="guest">卓易通应用</option>' in html
    assert not [name for name in ids if name.endswith('-side')]  # Roles are chosen when submitting the analysis.
    assert 'version-baseline-1-product' not in ids
    for prefix in ('version-target-2',):
        assert ids[prefix+'-product'][0] == 'select'
        assert ids[prefix+'-number'][0] == 'select'
    assert '每次最多选择 2 组' in html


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
    assert scripts == [{'defer': None, 'src': '/web/chat-text.js'},
                       {'type': 'module', 'src': '/web/app.js'}, {'defer': None, 'src': '/web/watermark.js'}]
    assert (ROOT / 'chat-text.js').is_file()
    assert (ROOT / 'app.js').is_file() and (ROOT / 'style.css').is_file()
    assert [attrs['href'] for tag, attrs in document.tags if tag == 'link'] == ['/web/codrax.svg','/web/style.css']
    for tag, attrs in document.tags:
        assert not any(key.lower().startswith('on') for key in attrs)
        assert not any(attrs.get(key, '').startswith(('https:', 'http:', '//', 'file:')) for key in ('src', 'href'))
        assert tag != 'iframe'
    report = Document((ROOT / 'report.html').read_text(encoding='utf-8'))
    assistant,frame = [attrs for tag, attrs in report.tags if tag == 'iframe']
    assert assistant['id']=='assistant-view' and 'src' not in assistant
    assert frame['id']=='report-frame'
    assert set(frame['sandbox'].split()) == {'allow-scripts','allow-popups','allow-popups-to-escape-sandbox'}
    assert 'src' not in frame
    assert frame['referrerpolicy'] == 'no-referrer'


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
    for unsafe in ('innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(', 'new Function', 'sessionStorage'):
        assert unsafe not in source
    # The sole persistent write is the polling lease, scoped to an account revision.
    assert source.count('localStorage') == 1 and 'storage=window.localStorage' in source
    assert source.count('.setItem(') == 1
    assert 'storage.setItem(scope,JSON.stringify({owner,expires:now+leaseMs,hidden:document.hidden}))' in source
    assert 'codrax-workbench-poll:${pageRelease}:${state.user.id}:${state.user.revision}' in source
    assert 'textContent' in source
    assert "credentials:'same-origin'" in source
    assert "headers['X-CSRF-Token'] = state.csrf" in source
    assert "cache:'no-store'" in source


def test_report_bridge_has_source_origin_and_per_load_checks():
    source = (ROOT / 'report.js').read_text(encoding='utf-8')
    assert "event.source !== frame.contentWindow" in source
    assert "event.origin !== 'null'" in source
    assert "data.load_id !== loadId" in source
    assert "data.type !== 'perfsage.evidence'" in source
    assert 'encodeURIComponent(data.evidence_id)' in source
    assert 'window.open' not in source
    assert 'window.open' not in (ROOT / 'app.js').read_text(encoding='utf-8')
    assert 'data.url' not in source and 'data.path' not in source
    assert "(evidence.allowed_actions || []).includes('download')" in source
    assert '/assets/${encodeURIComponent(evidence.asset_id)}/download' in source
    assert 'encodeURIComponent(project)' in source


def test_actions_and_submission_remain_server_driven():
    source = (ROOT / 'app.js').read_text(encoding='utf-8')
    assert "const actions = job.allowed_actions || []" in source
    assert "actions.includes('cancel')" in source and "actions.includes('resume')" in source
    assert "(artifact.allowed_actions || []).includes('online')" in source
    assert "state.pending?.digest !== digest" in source
    assert 'request_key:state.pending.key' in source
    assert 'setTimeout(poll,delay)' in source
    assert 'foregroundPollMs=8000, backgroundPollMs=15000' in source
    assert 'document.hidden ? backgroundPollMs : foregroundPollMs' in source
    assert '?limit=20' in source and 'encodeURIComponent(state.jobCursor)' in source
    # Engine identifiers are display-only in the related IDs section.
    assert source.count('engine_run_id') == 1 and "['引擎运行',[related.engine_run_id]]" in source
    assert "windows:[]" in source
    assert "hasExcel || range ? 'fence-gap' : 'trace'" in source
    assert 'windows-input' not in source


def test_javascript_parses_when_node_is_available():
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node optional syntax checker unavailable; deployed UI does not require Node')
    completed = subprocess.run([node, '--check', str(ROOT / 'app.js')], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize('scope',[(),('--job-search',),('--analysis-draft',),('--report-platform',),('--dataset-picker',),('--dataset-manager',),('--versions',)],
                         ids=['all','job-search','analysis-draft','report-platform','dataset-picker','dataset-manager','versions'])
def test_real_ui_handlers_poll_and_retry_without_duplicate_jobs(scope):
    node=shutil.which('node')
    if node is None:pytest.skip('Node optional UI behavior runner unavailable')
    script=Path(__file__).with_name('workbench_web_behavior.cjs')
    completed=subprocess.run([node,str(script),str(ROOT/'app.js'),*scope],capture_output=True,text=True,encoding='utf-8',timeout=20)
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


def test_chat_focus_is_on_composer_not_overlapping_textarea_controls():
    css = (ROOT / 'style.css').read_text(encoding='utf-8')
    assert '.chat-main #assistant-input:focus-visible{outline:none}' in css
    assert '.chat-main #assistant-form:focus-within{border-color:#aaa;box-shadow:0 0 0 1px #aaa}' in css
    assert 'button:focus-visible' in css


def test_chat_messages_scroll_without_shrinking_and_composer_has_separate_rows():
    css = (ROOT / 'style.css').read_text(encoding='utf-8')
    assert '.chat-main .assistant-messages>*{flex-shrink:0;min-width:0}' in css
    assert '.chat-main .assistant-messages{flex:1 1 0;overflow-y:auto;overflow-x:hidden}' in css
    assert '.chat-main #assistant-form{display:flex;flex-direction:column;gap:10px}' in css
    assert '.chat-main #assistant-input{flex:none;min-height:48px;margin:0;outline:none;field-sizing:content}' in css
    assert '#assistant-panel[data-empty=false] .assistant-shortcuts{display:none}' in css
    assert '.chat-main .chat-activity{white-space:normal;min-height:0;border:0}' in css
    assert 'body:has(#workspace:not([hidden]))>header{display:none}' in css
    assert 'body:has(#workspace:not([hidden]))>.account-menu{position:fixed;top:auto' in css
