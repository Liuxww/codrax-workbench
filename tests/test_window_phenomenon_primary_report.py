"""Real native saved window verdicts stay first through payload and HTML."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
import re
import pytest
from perfsage import native_unit
from perfsage.reporting import ReportRenderer
from perfsage.vnext.native_checkpoints import _save_outcome
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_result_projection import mode_result
from perfsage.vnext.report_conclusions import finalize_conclusions
from perfsage.vnext.window_report import build_fence_window_payload
from test_native_content_paths import guest_fence_trace
from test_native_parallel_1_sources_scopes import _config, _source


def _asset(directory, identity='video', *, producer=True, linked=True,
           current_ui=False, supported=False):
    directory.mkdir(parents=True, exist_ok=True)
    path = guest_fence_trace(directory / (identity + '.ftrace'))
    text = path.read_text(encoding='utf8')
    if not producer:
        text = text.replace('onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)',
                            'OrdinaryVideoCallback').replace(
                                'ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: 2', 'OrdinaryVideoWork')
    if not linked:
        text = text.replace('seq = 8.', 'seq = 999.')
    if current_ui:
        # Extend the original main-thread frame, retaining a legal B/E pair.
        # Unlike end==1150, end==1200 overlaps the requested [1150,1251).
        lines = []
        for line in text.splitlines(True):
            if 'com.example.app-100 ' in line and '1.150000000: print: E' in line:
                line = line.replace('1.150000000:', '1.200000000:')
            if 'com.example.app-100 ' in line and '1.151000000: sched_switch:' in line:
                line = line.replace('1.151000000:', '1.201000000:')
            lines.append(line)
        text = ''.join(lines)
    if supported:
        text += ('com.example.app-100 (100) [000] .... 1.092000000: print: B|100|KnownCompile\n'
                 'com.example.app-100 (100) [000] .... 1.148000000: print: E\n')
    lines = text.splitlines(True)
    lines.sort(key=lambda line: float(re.search(r' (\d+\.\d+):', line).group(1)))
    path.write_text(''.join(lines), encoding='utf8')
    return _source(identity, path, platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _row(identity='video', number=2):
    return dict(row=number, source_id=identity, kind='fence-gap', start_ms=1150, end_ms=1251,
                platform='guest', thread_id=100, application_name='com.example.app', refresh_hz=60)


def _run(directory, sources, rows):
    config = _config()
    identity = native_unit.implementation_identity()
    manifest = dict(run_id='independent-producer-label', config=config, sources=sources,
                    metrics=[], local_scopes=[], window_rows=rows)
    request = _request(manifest, 'independent-producer-label-unit', 'independent-producer-label-fp',
                       identity, kind='fence-gap', rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(directory / ('facts-' + source['source_id'])))
                               for source in sources]
    before = deepcopy(request)
    outcome = native_unit.execute(request)
    assert request == before
    reference = _save_outcome(directory / 'receipts', request, outcome, nullcontext, lambda: False)
    reduced = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[reference],
        frozen_input=dict(manifest=manifest, analysis_fingerprint=request['analysis_fingerprint'],
                          implementation=identity, kind='fence-gap')))
    assert reduced['scope_findings'] == outcome['analysis']['scope_findings']
    for initial, saved in zip(outcome['analysis']['window_calculations'], reduced['window_calculations']):
        assert initial['conclusion'] == saved['conclusion']
        assert initial.get('native_window_conclusion') == saved.get('native_window_conclusion')
        assert initial['frame_decision'] == saved['frame_decision']
    return reduced, manifest


def _payload(analysis, manifest, monkeypatch):
    before = deepcopy(analysis)
    result = mode_result(analysis, manifest, 'fence-gap')
    result['trace_count'] = len(manifest['sources'])
    def forbidden(*args, **kwargs):
        raise AssertionError('Saved window report must not reexecute/reduce native analysis')
    monkeypatch.setattr(native_unit, 'execute', forbidden)
    monkeypatch.setattr(native_unit, 'reduce', forbidden)
    payload = build_fence_window_payload(result)
    assert analysis == before
    return payload


def _short_source(directory, mode, count=3):
    directory.mkdir(parents=True, exist_ok=True)
    events = []
    def event(stamp, tid, text):
        name = 'com.example.app' if tid == 100 else 'RenderThread'
        events.append((stamp, len(events), '%s-%d (100) [%03d] .... %.9f: %s\n' %
                       (name, tid, tid - 100, stamp, text)))
    def call(start, end, tid, name):
        event(start, tid, 'print: B|100|' + name)
        event(end, tid, 'print: E')
    for tid in (100, 101):
        event(1., tid, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=%d next_prio=120' % tid)
        event(1.061, tid, 'sched_switch: prev_pid=%d prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120' % tid)
    for identity in range(1, count + 1):
        start = 1.010 + .015 * (identity - 1)
        call(start, start + .005, 100, 'Choreographer#doFrame %d' % identity)
        if mode != 'drawn-last' or identity == count:
            call(start + .0005, start + .0045, 100, 'KnownShortWork')
            call(start + .001, start + .004, 101, 'DrawFrames %d' % identity)
        if mode in ('all', 'normal') or mode in ('last', 'drawn-last') and identity == count:
            call(start + .002, start + .003, 101, 'eglSwapBuffersWithDamageKHR')
    call(1.200, 1.201, 100, 'trace-tail')
    path = directory / 'controlled.ftrace'
    path.write_text(''.join(line for _, _, line in sorted(events)), encoding='utf8')
    return _source('short', path, platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _short_row(end=1190):
    return dict(_row('short'), start_ms=1010, end_ms=end)


def _html_payload(payload):
    html = ReportRenderer().render(payload, report_title='controlled window regression')
    match = re.search(r'const REPORT_DATA = (.*?);</script>', html, re.S)
    assert match, 'The actual renderer must embed a report payload'
    return html, json.loads(match.group(1))


@pytest.mark.parametrize('mode,expected,count', [
    ('none', '应用未送显', 2), ('last', '前序帧未送显', 3), ('drawn-last', '前序帧未送显', 3)])
def test_short_frame_work_cannot_outrank_saved_window_phenomenon(tmp_path, monkeypatch, mode, expected, count):
    source = _short_source(tmp_path, mode, count)
    analysis, manifest = _run(tmp_path, [source], [_short_row()])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['kind'] == 'short_frames'
    assert window['conclusion'] == window['native_window_conclusion']['summary'] == expected
    assert window['native_window_conclusion']['causal_claim'] is False
    frames = [item for item in window['details'] if item['thread_id'] == 100]
    # Short-frame fallback measures work and submission, without requesting
    # frame root decisions. Measured work must remain expandable evidence.
    assert frames and all(item['analysis_depth']=='window' for item in frames)
    assert all(not item['primary_conclusion'] and not item['hypotheses'] for item in frames)
    work = [function for item in frames for function in item['functions']
            if function['name']=='KnownShortWork']
    assert work and all(function['inclusive_running_ns']==4_000_000 for function in work)
    payload = _payload(analysis, manifest, monkeypatch)
    target = payload['frame']['items'][0]['target']
    assert target['root_cause'] == target['analysis_results'][0]['root_cause'] == expected
    assert not any(item['root_cause']=='KnownShortWork高负载' for item in target['analysis_results'])
    view = payload['root_cause_evidence']
    assert [case['title'] for case in view['cases']] == [expected]
    core = payload['overview']['core_issues']
    distribution = payload['overview']['root_cause_distribution']
    assert len(core) == 1 and core[0]['root_cause'] == expected
    assert core[0]['affected_frames'] == 1
    assert distribution == [dict(root_cause=expected, affected_frames=1,
        total_frame_ratio=100.0, aggregation_basis='displayed_first_conclusion')]
    html, rendered = _html_payload(payload)
    assert rendered['frame']['items'][0]['target']['analysis_results'][0]['root_cause'] == expected
    assert [case['title'] for case in rendered['root_cause_evidence']['cases']] == [expected]
    assert rendered['overview']['core_issues'][0]['affected_frames'] == 1
    assert 'KnownShortWork' in html
    (tmp_path / 'report.html').write_text(html, encoding='utf8')


@pytest.mark.parametrize('mode,end', [('all', 1190), ('normal', 1060)])
def test_unlinked_submission_uses_window_not_presented_label_after_drawing_gap(tmp_path, monkeypatch, mode, end):
    source = _short_source(tmp_path, mode)
    analysis, manifest = _run(tmp_path, [source], [_short_row(end)])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['kind'] == 'short_frames'
    assert window['conclusion'] == ('应用长时间未绘制' if end == 1190 else '应用未送显')
    assert window['frame_decision']['submission_classification'] == 'submitted'
    if end == 1190:
        assert window['native_window_conclusion']['presentation_claim'] is False
    payload = _payload(analysis, manifest, monkeypatch)
    assert payload['frame']['items'][0]['target']['root_cause'] == window['conclusion']
    assert payload['overview']['core_issues'][0]['root_cause'] == window['conclusion']
    html, rendered = _html_payload(payload)
    assert rendered['frame']['items'][0]['target']['root_cause'] == window['conclusion']
    assert '应用已提交Buffer，送显状态待确认' not in html


def test_real_supported_long_frame_keeps_original_primary_and_impact_order(tmp_path, monkeypatch):
    source = _asset(tmp_path, supported=True)
    analysis, manifest = _run(tmp_path, [source], [_row()])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['kind'] == 'long_frame'
    assert window['native_window_conclusion']['function'] == 'KnownCompile'
    payload = _payload(analysis, manifest, monkeypatch)
    assert payload['frame']['items'][0]['target']['analysis_results'][0]['root_cause'] == 'KnownCompile高负载'


def test_explicit_primary_order_preserves_secondary_impact_order_and_normal_default():
    rows = [dict(root_cause='应用未送显', root_cause_id='window_presentation', rank=1),
            dict(root_cause='Small', rank=2, impact_duration_ns=1),
            dict(root_cause='Large', rank=3, impact_duration_ns=100)]
    protected, rank, _ = finalize_conclusions(rows, impact_order=True, primary_first=True)
    assert [item['root_cause'] for item in protected] == ['应用未送显', 'Large', 'Small']
    assert rank == 1
    ordinary, rank, _ = finalize_conclusions(rows, impact_order=True)
    assert ordinary[0]['root_cause'] == 'Large' and rank != 1
