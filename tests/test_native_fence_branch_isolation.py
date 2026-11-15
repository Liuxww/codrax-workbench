"""Real Fence execute/receipt/reduce/report isolate short and long decisions.

The CPU functions and submission markers below are observed ftrace calls, not
saved hypotheses inserted by the test. Raw preview facts remain available when
the short-window branch deliberately skips the long-frame root-cause kernel.
"""
import hashlib
import re
from copy import deepcopy

import pytest

from test_native_fence_independent_producer_label import _payload, _run
from test_native_fence_submission_classification import SHORT_TITLES, _short
from test_native_window_drawing_observation import _window


def _mixed(directory):
    source = _short(directory, submitted=())
    path = directory / 'short.ftrace'
    lines = path.read_text(encoding='utf8').splitlines(True)
    rows = [
        (1.059, 100, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120'),
        (1.060, 100, 'print: B|100|Choreographer#doFrame 4'),
        (1.061, 100, 'print: B|100|KnownLongWork'),
        (1.119, 100, 'print: E'),
        (1.120, 100, 'print: E'),
        (1.121, 100, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120'),
        (1.061, 101, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120'),
        (1.062, 101, 'print: B|100|DrawFrames 4'),
        (1.117, 101, 'print: B|100|eglSwapBuffersWithDamageKHR'),
        (1.118, 101, 'print: E'),
        (1.119, 101, 'print: E'),
        (1.120, 101, 'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120'),
    ]
    for stamp, tid, body in rows:
        name = 'com.example.app' if tid == 100 else 'RenderThread'
        lines.append('%s-%d (100) [%03d] .... %.9f: %s\n' % (name, tid, tid-100, stamp, body))
    lines.sort(key=lambda line: float(re.search(r' (\d+\.\d+):', line).group(1)))
    path.write_text(''.join(lines), encoding='utf8')
    return dict(source, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def _events(chart):
    return [event for track in chart.get('tracks', []) for event in track.get('events', [])]


@pytest.mark.parametrize('submitted,expected', [
    ((), '应用未送显'), ((3,), '前序帧未送显')])
def test_multiple_cpu_busy_short_frames_keep_window_verdict_and_original_calls(tmp_path, monkeypatch, submitted, expected):
    analysis, manifest = _run(tmp_path, [_short(tmp_path, submitted)], [_window(end=1050)])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['kind'] == 'short_frames'
    assert len(window['frame_decision']['candidate_frames']) == 3
    assert window['conclusion'] == expected
    assert window['details']
    for detail in window['details']:
        assert not detail.get('hypotheses')
        assert not detail.get('validation_hypotheses')
        assert not detail.get('native_frame_explanations')
    assert any(event.get('name') == 'KnownShortWork' for event in _events(window['raw_trace_window']))
    payload = _payload(analysis, manifest, monkeypatch)
    item = payload['frame']['items'][0]
    assert item['target']['root_cause'] == expected
    assert not any('KnownShortWork' in cause['root_cause'] for cause in item['target']['analysis_results'])
    assert any(event.get('name') == 'KnownShortWork' for event in _events(item['trace_evidence']['target']))


def test_selected_long_frame_does_not_publish_short_predecessor_conclusions(tmp_path, monkeypatch):
    analysis, manifest = _run(tmp_path, [_mixed(tmp_path)], [_window(end=1130)])
    window = analysis['window_calculations'][0]
    decision = window['frame_decision']
    assert decision['kind'] == 'long_frame'
    assert [frame['frame_identity'] for frame in decision['candidate_frames']] == [1, 2, 3, 4]
    assert decision['representative']['frame_identity'] == 4
    main = [detail for detail in window['details'] if detail['thread_id'] == 100]
    # The existing pre-frame admission includes the observed 2 ms Running
    # before this already-long frame. It must still exclude prior short work.
    assert decision['pre_frame_scope']['pre_frame_included_ns'] == 2_000_000
    assert [(detail['start_ns'], detail['end_ns']) for detail in main] == [(1045000000, 1120000000)]
    assert main[0]['primary_conclusion']['status'] == 'supported'
    assert window['conclusion'] not in SHORT_TITLES
    payload = _payload(analysis, manifest, monkeypatch)
    target = payload['frame']['items'][0]['target']
    assert target['root_cause'] not in SHORT_TITLES
    assert all(cause.get('root_cause') not in SHORT_TITLES for cause in target['analysis_results'])
    assert not any('KnownShortWork' in cause.get('root_cause', '') for cause in target['analysis_results'])
    assert any('KnownLongWork' in cause.get('root_cause', '') for cause in target['analysis_results'])
    # Current reports publish the saved causes on each frame card, rather
    # than recreating the removed whole-report root-cause evidence pool.
    assert 'root_cause_evidence' not in payload
    assert all(cause.get('root_cause') not in SHORT_TITLES
               for item in payload['frame']['items']
               for cause in item['target']['analysis_results'])


def test_same_trace_short_and_long_window_rows_remain_independent(tmp_path, monkeypatch):
    rows = [dict(_window(end=1050), row=2), dict(_window(end=1130), row=130)]
    original = deepcopy(rows)
    analysis, manifest = _run(tmp_path, [_mixed(tmp_path)], rows)
    short, long = analysis['window_calculations']
    assert [window['window']['row'] for window in (short, long)] == [2, 130]
    assert short['frame_decision']['kind'] == 'short_frames'
    assert long['frame_decision']['kind'] == 'long_frame'
    assert all(not detail.get('hypotheses') for detail in short['details'])
    assert any(detail.get('hypotheses') for detail in long['details'])
    payload = _payload(analysis, manifest, monkeypatch)
    assert len(payload['frame']['items']) == 2
    first, second = payload['frame']['items']
    assert first['target']['root_cause'] == '应用未送显'
    assert second['target']['root_cause'] not in SHORT_TITLES
    assert first['trace_evidence']['target']['tracks']
    assert second['trace_evidence']['target']['tracks']
    assert rows == original
