"""One native frame boundary for analysis, loading and published card duration."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('count,renders,expected_end', [
    (2, [], 100),
    (2, [(101, 100, 80, 120)], 120),
    (2, [(101, 100, 110, 130)], 130),
    (2, [(101, 100, 80, 90), (101, 100, 110, 130)], 130),
    (2, [(100, 100, 70, 71), (101, 100, 110, 130)], 130),
    (2, [(101, 100, 40, 60)], None),
    (2, [(101, 200, 80, 120)], 100),
    (2, [(101, 100, 80, 120), (102, 100, 90, 130)], None),
    (9, [], 100),
    (9, [(101, 100, 80, 120)], 120),
])
def test_actual_start_and_same_frame_render_end(tmp_path, format, window, count, renders, expected_end):
    _assert_frame_bounds(tmp_path, format, window, count, renders, expected_end)


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200, 500])
def test_sleep_crossing_fact_window_before_do_frame(tmp_path, format, window):
    _assert_frame_bounds(tmp_path, format, window, 14, [(101, 100, 110, 130)], 130, carry_sleep=True)


@pytest.mark.parametrize('side', ['target', 'baseline'])
@pytest.mark.parametrize('frames', [9, 18])
def test_truncated_pair_keeps_match_without_delta(tmp_path, side, frames):
    from test_native_frame_matching_parity import _native, _trace
    target, baseline = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    for name, path in (('target', target), ('baseline', baseline)):
        count = frames if name == side else 2
        _trace(path, [(41, 1., .02, [f'jank_event_sync: jank_frames={count}', 'SharedBusiness'])], render=True)
    detection = dict(mode='jank_event_sync', jank_frames_gt=0, refresh_hz=60, jank_frame_period_ms=16)
    result = _native(tmp_path, target, baseline, config_overrides={'jank_detection': detection}, frame_cards=True)
    target_row, = [r for r in result['analysis']['findings'] if r['side'] == 'target']
    card = target_row['frame_card']
    assert card['baseline_match']['matched']
    assert (card[side]['root_cause'] == 'Trace 截断') == (frames == 18)
    gap = card[side]['frame_attribution']['trace_truncation']
    assert gap['impact_duration_ns'] == gap['missing_before_ns'] > 0
    assert sum(r.get('root_cause_id')=='trace_truncated' for r in card[side]['analysis_results']) == 1
    delta = card['target']['frame_attribution_difference']
    assert (delta['status'], delta['side']) == ('trace_truncated', side)
    assert card['ledger_heads']['difference'] is None and not card['difference_results']
    from perfsage.vnext.version_summary import _frame
    from perfsage.workbench.statistics import finding_problem
    assert _frame(target_row)['frame_metrics']['frame_attribution_difference'] == delta
    if side == 'target':
        # The two 50 us markers are separate from the sparse execution row.
        assert finding_problem(target_row) == (card[side]['root_cause'], max(119_900_000, gap['impact_duration_ns']))
        from types import SimpleNamespace
        from perfsage.vnext.operation_behavior_report import target_frame_balance
        plan = SimpleNamespace(rows={'pair':_frame(target_row)}, targets=['pair'], sources={}, operation={})
        entry, = target_frame_balance(plan, dict(executions=[]))['target_frames']
        assert entry['cause'] == card['ledger_heads']['single']['label']
        assert entry['evidence'] == card['ledger_heads']['single']['evidence']
        assert 'Trace 截断' in entry['costs'] and entry['attribution_gap'] == 'trace_truncated'


def _assert_frame_bounds(tmp_path, format, window, count, renders, expected_end,
                         main_marker='Choreographer#doFrame 42', render_marker='DrawFrames 42',
                         carry_sleep=False):
    events = []
    def event(ms, tid, pid, body):
        name = 'com.example.app' if tid == 100 else 'RenderThread' if tid else 'swapper'
        events.append((ms, f'{name}-{tid} ({pid}) [000] .... {1+ms/1000:.9f}: {body}\n'))
    switch_in = 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120'
    if carry_sleep:
        event(-750, 0, 0, switch_in)
        event(-700, 100, 100, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
        event(-2, 0, 0, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=000')
        event(-1.5, 0, 0, switch_in)
    else:
        event(-20, 0, 0, switch_in)
    event(-1, 100, 100, 'print: B|100|Choreographer#doFrame 41')
    event(0, 100, 100, 'print: E')
    event(0, 100, 100, 'print: B|100|' + main_marker)
    event(1, 100, 100, 'print: B|100|longWork')
    event(90, 100, 100, 'print: E')
    event(95, 100, 100, f'print: B|100|jank_event_sync: jank_frames={count}')
    event(96, 100, 100, 'print: E')
    event(100, 100, 100, 'print: E')
    event(150, 100, 100, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    for tid, pid, start, end in renders:
        event(start, tid, pid, f'print: B|{pid}|' + render_marker)
        event(end, tid, pid, 'print: E')
    lines = [line for _, line in sorted(events, key=lambda item: item[0])]
    if format == 'text_ftrace':
        path = tmp_path / 'bounds.ftrace'; path.write_text(''.join(lines), encoding='utf8')
    else:
        rows = []
        for line in lines:
            tid, stamp, kind, body = re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            rows.append((round(float(stamp)*1e9), kind, int(tid), fields))
        path = capture(tmp_path / 'bounds.sys', rows,
                       names={100: 'com.example.app', **{t: 'RenderThread' for t, _, _, _ in renders if t != 100}},
                       processes={100: 100, **{t: p for t, p, _, _ in renders}})
    source = _source('bounds', path, format=format, platform='all',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(); config['frame_platform'] = 'guest'
    manifest = dict(run_id='bounds', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'bounds', 'bounds', native_unit.implementation_identity(), output_profile='report')
    request.update(final_frame_results=True, frame_cards_only=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path / 'facts'))])
    if window is not None: request['frame_fact_window_ms'] = window
    raw = native_unit.execute(request)
    if carry_sleep:
        finding, = raw['analysis']['findings']
        assert finding['frame_display_unknown_ns'] == 0
        assert finding['frame_attribution']['totals_us']['sleep'] == 135_400
        track = finding['frame_trace_window']['tracks'][0]
        first = track['events'][0]
        do_frame = finding['frame_trace_window']['frame_links'][0]['start_ns']
        assert (first['name'], first['start_ns'], first['end_ns']) == (
            'sleep', do_frame - 137_400_000, do_frame - 2_000_000)
    result = prepare(raw, manifest)
    row = next(f for f in result['analysis']['findings'] if f['frame_card']['target']['vsync_id'] == 42)
    card = row['frame_card']
    cut = card['target'].get('frame_attribution', {}).get('trace_truncation')
    if count == 9:
        # 95 - 9 * 16.6 = -54.4 ms, but this capture starts at -20 ms.
        assert cut['missing_before_ns'] == 34_400_000
        assert cut['missing_after_ns'] == 0
        assert cut['impact_duration_ns'] == 34_400_000
        ledger = card['target']['frame_attribution']
        assert ledger['totals_us']['trace_truncated'] == 34_400
        assert ledger['impact_threshold_us'] == (expected_end+20)*50
        assert card['ledger_heads']['single']['label'] == card['target']['root_cause']
        assert card['ledger_heads']['single']['impact_us'] > 34_400
        assert sum(r.get('root_cause_id')=='trace_truncated' for r in card['target']['analysis_results']) == 1
    else:
        assert cut is None
    scope = row['scope']
    assert row['count'] == 1
    assert scope['do_frame_end_ns'] - scope['do_frame_start_ns'] == 100_000_000
    if expected_end is None:
        assert scope['frame_window_status'] == 'unavailable'
        assert scope['frame_window_reason'] == 'jank_marker_or_unique_same_frame_render_end_unavailable'
        assert row['frame_card']['target']['frame_duration_ms'] is None
        assert row['frame_card']['trace_evidence'] is None
        assert (row['start_ns'], row['end_ns']) == (scope['do_frame_start_ns'], scope['do_frame_end_ns'])
        return
    if expected_end==100:
        assert scope['analysis_window_basis']=='jank_marker_lookback_to_do_frame_end'
        assert scope['analysis_end_basis']=='closed_do_frame_end_no_matching_draw'
    else:
        assert scope['analysis_window_basis']=='jank_marker_lookback_to_render_end'
    link = next(link for link in row['frame_card']['trace_evidence']['target']['frame_links']
                if link['frame_identity'] == 42 and link['thread_id'] == 100)
    actual_start = link['start_ns']
    assert actual_start == scope['do_frame_start_ns']
    expected_start = actual_start + 95_000_000 - count*16_600_000
    assert row['start_ns'] == expected_start
    assert row['end_ns'] == actual_start + expected_end*1_000_000
    assert row['frame_card']['target']['frame_duration_ms'] == (row['end_ns'] - expected_start) / 1_000_000
    assert link['end_ns']-actual_start == 100_000_000


@pytest.mark.parametrize('main_marker,render_marker,expected_end', [
    ('Choreographer#doFrame 42', 'DrawFrames 42', 130),
    ('doFrame 42', 'syncAndDrawFrame 42', 100),
    ('Choreographer#doFrame 42', 'DrawFrames 43', 100),
    ('Choreographer#doFrame 42', 'DrawFrame', 100),
])
def test_numbered_identity_not_nearest_time(tmp_path, main_marker, render_marker, expected_end):
    _assert_frame_bounds(tmp_path, 'text_ftrace', None, 2, [(101, 100, 110, 130)],
                         expected_end, main_marker, render_marker)


@pytest.mark.parametrize('mode', ['frame_duration', 'jank_event_sync'])
@pytest.mark.parametrize('platform', ['guest', 'aosp'])
def test_splashscreen_jank_excluded(tmp_path, mode, platform):
    lines = []
    for start, tid, pid, name, vsync in [
        (1., 27116, 26706, 'll.splashscreen', 42),
        (2., 100, 100, 'com.example.app', 52),
    ]:
        for offset, body in [
            (0., f'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={name} next_pid={tid} next_prio=120'),
            (.003, f'print: B|{pid}|Choreographer#doFrame {vsync - 1}'),
            (.004, 'print: E'),
            (.010, f'print: B|{pid}|Choreographer#doFrame {vsync}'),
            (.105, f'print: B|{pid}|jank_event_sync: jank_frames=9'),
            (.106, 'print: E'),
            (.110, 'print: E'),
            (.150, f'sched_switch: prev_comm={name} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120'),
        ]:
            lines.append(f'{name}-{tid} ({pid}) [000] .... {start + offset:.9f}: {body}\n')
    path = tmp_path / 'splashscreen.ftrace'
    path.write_text(''.join(lines), encoding='utf8')
    source = _source('splashscreen', path, platform=platform)
    config = _config(mode)
    config['frame_platform'] = platform
    manifest = dict(run_id='splashscreen', config=config, sources=[source], metrics=[],
                    local_scopes=[], comparison_context={})
    request = _request(manifest, 'splashscreen', 'splashscreen', native_unit.implementation_identity(),
                       output_profile='report')
    request.update(final_frame_results=True, frame_cards_only=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path / 'facts'))])
    analysis = prepare(native_unit.execute(request), manifest)['analysis']
    assert analysis['status'] == 'succeeded'
    cards = [row['frame_card'] for row in analysis['findings'] if row.get('frame_card')]
    assert [card['target']['vsync_id'] for card in cards] == [52]
