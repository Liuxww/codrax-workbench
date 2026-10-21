"""Complete source frame facts, not selected/preview subsets, support drawing gaps.

Final execution requires the unified native candidate and saved-primary report
projection; no test constructs a fabricated observation in Python.
"""
import hashlib
import json
import re

import pytest

from perfsage.reporting import ReportRenderer
from test_native_fence_independent_producer_label import _payload, _row, _run
from test_native_parallel_1_sources_scopes import _source


def _asset(directory, mode='all', *, count=3, cadence=.015, corrupt=None, identity='short'):
    events = []

    def event(stamp, tid, text):
        name = 'com.example.app' if tid == 100 else 'RenderThread'
        events.append((stamp, len(events), '%s-%d (100) [%03d] .... %.9f: %s\n' %
                       (name, tid, tid - 100, stamp, text)))

    def call(a, b, tid, name):
        event(a, tid, 'print: B|100|' + name)
        event(b, tid, 'print: E')

    tail = 1.010 + cadence * (count - 1) + .006
    for tid in (100, 101):
        event(1., tid, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=%d next_prio=120' % tid)
        event(tail, tid, 'sched_switch: prev_pid=%d prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120' % tid)
    for number in range(1, count + 1):
        a = 1.010 + cadence * (number - 1)
        call(a, a + .005, 100, 'Choreographer#doFrame %d' % number)
        if mode != 'drawn-last' or number == count:
            call(a + .0005, a + .0045, 100, 'KnownShortWork')
            call(a + .001, a + .004, 101, 'DrawFrames %d' % number)
        if mode == 'all' or mode in ('last', 'drawn-last') and number == count:
            call(a + .002, a + .003, 101, 'eglSwapBuffersWithDamageKHR')
    # Known raw Trace coverage extends beyond the selected observation.
    call(max(1.200, tail + .010), max(1.201, tail + .011), 100, 'trace-tail')
    if corrupt in ('open', 'open-uppercase'):
        marker = 'CHOREOGRAPHER#DOFRAME 500' if corrupt == 'open-uppercase' else 'Choreographer#doFrame 500'
        event(1.100, 100, 'print: B|100|' + marker)
    elif corrupt == 'missing-id':
        call(1.100, 1.101, 100, 'Choreographer#doFrame')
    elif corrupt == 'function-quality':
        event(1.001, 100, 'print: E')  # A real unmatched endpoint records parser quality.
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (identity + '.ftrace')
    path.write_text(''.join(line for _, _, line in sorted(events)), encoding='utf8')
    return _source(identity, path, platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _window(end=1190, identity='short'):
    return dict(_row(identity), start_ms=1010, end_ms=end)


def test_all_submitted_short_frames_and_long_tail_keep_observed_drawing_gap_first(tmp_path, monkeypatch):
    source = _asset(tmp_path)
    analysis, manifest = _run(tmp_path, [source], [_window()])
    window = analysis['window_calculations'][0]
    decision = window['frame_decision']
    observation = decision['application_drawing_observation']
    assert decision['kind'] == 'short_frames'
    assert decision['submission_classification'] == 'submitted'
    assert observation['complete'] is True and observation['frame_count'] == 3
    assert observation['source_id'] == 'short' and observation['thread_id'] == 100
    assert observation['max_gap_start_ns'] == 1045000000
    assert observation['max_gap_end_ns'] == 1190000000
    assert observation['max_gap_ns'] == 145000000 > observation['threshold_ns']
    primary = window['native_window_conclusion']
    assert window['conclusion'] == primary['summary'] == '应用长时间未绘制'
    assert primary['reason_code'] == 'drawing_gap_observed'
    assert primary['causal_claim'] is primary['presentation_claim'] is False
    main_details = [detail for detail in window['details'] if detail['thread_id'] == 100]
    assert len(main_details) == 3
    assert all(detail['analysis_status'] == 'measured' and detail['analysis_depth'] == 'window'
               and detail['states_ns']['running'] > 0 for detail in main_details)
    assert all(not detail['primary_conclusion'] and detail['hypotheses'] == []
               for detail in window['details'])
    payload = _payload(analysis, manifest, monkeypatch)
    target = payload['frame']['items'][0]['target']
    assert target['root_cause'] == target['analysis_results'][0]['root_cause'] == '应用长时间未绘制'
    assert not any(item.get('root_cause') == 'KnownShortWork高负载' for item in target['analysis_results'])
    preview = payload['frame']['items'][0]['trace_evidence']['target']
    assert any(event.get('name') == 'KnownShortWork'
               for track in preview['tracks'] for event in track.get('events') or [])
    assert payload['overview']['core_issues'][0]['root_cause'] == '应用长时间未绘制'
    html = ReportRenderer().render(payload, report_title='controlled drawing gap')
    embedded = json.loads(re.search(r'const REPORT_DATA = (.*?);</script>', html, re.S).group(1))
    assert embedded['frame']['items'][0]['target']['analysis_results'][0]['root_cause'] == '应用长时间未绘制'
    (tmp_path / 'report.html').write_text(html, encoding='utf8')


def test_continuous_short_frames_are_not_drawing_gap(tmp_path):
    analysis, _ = _run(tmp_path, [_asset(tmp_path)], [_window(end=1060)])
    window = analysis['window_calculations'][0]
    observed = window['frame_decision']['application_drawing_observation']
    assert observed['complete'] is True
    assert observed['max_gap_ns'] <= observed['threshold_ns']
    assert window['conclusion'] == '应用已提交Buffer，送显状态待确认'
    primary = window['native_window_conclusion']
    assert primary['summary'] == window['conclusion']
    assert primary['mechanism'] == 'window_presentation'
    assert primary['submission_classification'] == 'submitted'
    assert primary['causal_claim'] is primary['presentation_claim'] is False
    assert all(not detail.get('primary_conclusion') and not detail.get('hypotheses')
               for detail in window['details'])


@pytest.mark.parametrize('corrupt', ['function-quality', 'open', 'open-uppercase', 'missing-id'])
def test_partial_or_unidentified_main_frames_never_prove_drawing_absence(tmp_path, corrupt):
    analysis, _ = _run(tmp_path, [_asset(tmp_path, corrupt=corrupt)], [_window()])
    window = analysis['window_calculations'][0]
    observed = window['frame_decision']['application_drawing_observation']
    assert observed['complete'] is False and observed['status'] == 'insufficient'
    assert observed['max_gap_ns'] is None
    assert window.get('native_window_conclusion', {}).get('summary') != '应用长时间未绘制'


@pytest.mark.parametrize('mode,expected', [
    ('none', '应用未送显'), ('last', '前序帧未送显'), ('drawn-last', '前序帧未送显')])
def test_existing_window_progress_observations_remain_prior_to_drawing_gap(tmp_path, mode, expected):
    analysis, _ = _run(tmp_path, [_asset(tmp_path, mode)], [_window()])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['application_drawing_observation']['max_gap_ns'] > 100000000
    assert window['conclusion'] == window['native_window_conclusion']['summary'] == expected




def test_another_source_cannot_fill_selected_app_drawing_gap(tmp_path):
    first = _asset(tmp_path / 'selected', identity='selected')
    second = _asset(tmp_path / 'other', count=31, cadence=.006, identity='other')
    analysis, _ = _run(tmp_path, [first, second], [_window(identity='selected')])
    window = analysis['window_calculations'][0]
    assert window['conclusion'] == '应用长时间未绘制'
    assert window['native_window_conclusion']['source_id'] == 'selected'
    assert window['frame_decision']['application_drawing_observation']['frame_count'] == 3
