"""Real native producer and checkpoint projection, with no secondary Trace read."""
import pytest

from perfsage.vnext.frame_card_records import prepare
from test_native_frame_matching_m02 import actual_m02_candidate, run_raw


@pytest.mark.parametrize('paired', [False, True])
def test_replay_preserves_callback_clock_and_operation_ownership(tmp_path, paired):
    frames = [(41, 1., .08, ('performResume:com.example.app.Home', 'RV Scroll')),
              (42, 1.1, .07, ('RV OnLayout', 'draw-VRI[Home]'))]
    populations = [('main', 'target', frames)]
    if paired:
        populations.append(('ref', 'baseline', [(21, 1., .01, ('RV Scroll',))]))
    outcome, manifest, _ = run_raw(tmp_path, populations, operations=True, frame_cards=True)
    records = prepare(outcome, manifest)['analysis']
    projections = records['user_operation_replays']
    assert {r['source_id'] for r in projections} == {p[0] for p in populations}
    assert len(projections) == len(populations)
    row = next(r for r in projections if r['side'] == 'target')
    assert row['platform'] == 'android'
    assert row['test_scene_name'] == 'case'
    assert row['atom_scene_operation'] == 'open'
    assert row['gestures'] == []
    assert [s.split(',')[0] for s in row['frames'].split(';') if s] == ['100000', '200000']
    assert {'performResume', 'scroll', 'list_layout', 'draw'} <= {e[1] for e in row['events']}
    assert all(e[2] == 'android' for e in row['events'])


def test_replay_only_accepts_named_cuj_and_discards_user_tags(tmp_path):
    frames = [(41, 1., .08, ('J<LAUNCHER_APP_LAUNCH_FROM_WIDGET::private>',
                              'J<NOTIFICATION_SHADE_QS_EXPAND_COLLAPSE>',
                              'J<NOTIFICATION_SHADE_EXPAND_COLLAPSE_EXTRA>',
                              'LauncherOverlayService', 'AppWidgetService', 'J<UNKNOWN>'))]
    outcome, manifest, _ = run_raw(tmp_path, [('main', 'target', frames)],
                                   operations=True, frame_cards=True)
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    assert [e[3]['scene'] for e in row['events'] if e[1] == 'system_interaction'] == [
        'LAUNCHER_APP_LAUNCH_FROM_WIDGET', 'NOTIFICATION_SHADE_QS_EXPAND_COLLAPSE']
    assert 'private' not in str(row)


def test_replay_systemui_async_track_does_not_need_application_pid(tmp_path, monkeypatch):
    import test_native_frame_matching_m02 as m02
    trace = m02._trace

    def write(path, frames):
        trace(path, frames)
        rows = path.read_text(encoding='utf8').splitlines(keepends=True)
        rows.extend([
            ' systemui-321 (321) [000] .... 1.001000000: print: S|321|J<SPLIT_SCREEN_RESIZE::private>|1\n',
            ' systemui-321 (321) [000] .... 1.011000000: print: F|321|J<SPLIT_SCREEN_RESIZE::private>|1\n',
        ])
        path.write_text(''.join(sorted(rows, key=lambda line: float(line.split('.... ')[1].split(':')[0]))),
                        encoding='utf8')

    monkeypatch.setattr(m02, '_trace', write)
    outcome, manifest, _ = run_raw(tmp_path, [('main', 'target', [(41, 1., .08, ('RV Scroll',))])],
                                   operations=True, frame_cards=True)
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    point, = [e for e in row['events'] if e[1] == 'system_interaction']
    assert point[2:5] == ['android', {'scene': 'SPLIT_SCREEN_RESIZE', 'duration_us': 10000}, 'context']


def test_smooth_operation_still_has_a_replay(tmp_path):
    frames = [(21, 1., .01, ('RV Scroll',)), (22, 1.1, .01, ('RV OnLayout',))]
    outcome, manifest, _ = run_raw(tmp_path, [('smooth', 'target', frames)],
                                   operations=True, frame_cards=True)
    records = prepare(outcome, manifest)['analysis']
    assert not records['findings']
    row, = records['user_operation_replays']
    assert row['frames'].count(';') == 2


def test_replay_survives_checkpoint_and_offline_report(tmp_path):
    from contextlib import nullcontext
    import json
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_report import compose, render_chunks
    from perfsage.vnext.result_store import write_result

    populations = [('main', 'target', [(41, 1., .08, ('RV Scroll',))]),
                   ('ref', 'baseline', [(21, 1., .01, ('RV Scroll',))])]
    outcome, manifest, request = run_raw(tmp_path, populations, operations=True, frame_cards=True)
    prepared = prepare(outcome, manifest)
    ref = completed_frames.save(tmp_path, request, prepared, nullcontext, lambda: False)
    result = compose(manifest, [ref], 'batch', request['implementation'], cancelled=lambda: False)
    path = tmp_path / 'analysis.json'
    try:
        write_result(path, result)
    finally:
        result['findings'].close()
    html = ''.join(render_chunks(path))
    data = json.JSONDecoder().raw_decode(html.split('const REPORT_DATA = ', 1)[1])[0]
    assert data['frame']['user_operation_replays'] == prepared['analysis']['user_operation_replays']
    assert data['frame']['items'][0]['replay_clock']['source_id'] == 'main'
    assert 'globalThis.PerfSageReplay=' in html


@pytest.mark.parametrize('package,expected', [('com.example.app', True), ('com.unrelated.app', False)])
def test_pre_operation_launch_requires_application_evidence(tmp_path, monkeypatch, package, expected):
    import test_native_frame_matching_m02 as harness

    original = harness._trace

    def with_touch(path, frames):
        trace = original(path, frames)
        calls = [(0.5, 'H:DispatchTouchEvent id:0, pointX=50 pointY=71 type=0'),
                 (0.55, 'H:DispatchTouchEvent id:0, pointX=50 pointY=71 type=1'),
                 (0.56, 'H:startSceneFromIcon bundleName:' + package)]
        before = ''.join(f'launcher-202 (202) [000] .... {ts:.9f}: print: B|202|{name}\n'
                         f'launcher-202 (202) [000] .... {ts+.001:.9f}: print: E\n'
                         for ts, name in calls)
        path.write_text(before + path.read_text('utf8'), 'utf8')
        return trace

    monkeypatch.setattr(harness, '_trace', with_touch)
    frames = [(21, 1., .08, ('RV Scroll',))]
    outcome, manifest, _ = run_raw(tmp_path, [('gesture', 'target', frames)], operations=True,
                                   frame_cards=True, overrides={'frame_platform': 'guest'})
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    assert row['start_ns'] == 900000000
    assert row['frames'].startswith('100000,')
    assert bool(row['gestures']) == expected
    if expected:
        assert row['context_launch_us'] == -340000
        assert row['gestures'][0][2][0] == [-400000, 50, 71]
        assert row['prelude_start_us'] <= -400000
    else:
        assert 'prelude_start_us' not in row


@pytest.mark.parametrize('status,association,visible', [
    ('observed', 'unique_do_frame_ending_in_present_gap', True),
    ('candidate', 'unique_do_frame_ending_in_present_gap', False),
    ('observed', 'ambiguous', False),
])
def test_display_gap_needs_observation_and_unique_callback(status, association, visible):
    from types import SimpleNamespace
    from perfsage.vnext.frame_card_report import SavedFrameCards

    scope = dict(detector='present_fence', presentation_status=status, frame_association=association,
                 previous_fence_signal_ns=1000000, next_fence_signal_ns=7000000, do_frame_start_ns=1200000)
    reader = SimpleNamespace(finding_at=lambda _: dict(frame_card={}, scope=scope))
    clock = SavedFrameCards(reader, positions=[0])[0]['replay_clock']
    assert clock['callback_us'] == 1200
    assert clock.get('display_gap_us') == ([1000, 7000] if visible else None)
