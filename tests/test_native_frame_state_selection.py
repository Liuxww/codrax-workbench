"""Duration-first native state previews preserve long spans and omission ranges."""
from test_native_frame_render_scope import execute
from test_native_parallel_1_sources_scopes import _source


def test_duration_first_state_selection_preserves_long_interval(tmp_path):
    path = tmp_path / 'dense.ftrace'
    rows = ['com.example.app-100 (100) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120\n',
            'com.example.app-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 42\n']
    stamp = 1.001
    for i in range(300):
        old, new = (100, 200) if i % 2 == 0 else (200, 100)
        if new == 100:
            rows.append(f'com.example.app-200 (100) [000] .... {stamp-.00000001:.9f}: sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0\n')
        rows.append(f'com.example.app-{old} (100) [000] .... {stamp:.9f}: sched_switch: prev_comm=com.example.app prev_pid={old} prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid={new} next_prio=120\n')
        stamp += .04 if i == 123 else .001
    rows.extend(['com.example.app-100 (100) [000] .... 1.500000000: print: E\n',
                 'com.example.app-100 (100) [000] .... 1.510000000: sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n'])
    path.write_text(''.join(rows), encoding='utf8')
    analysis = execute(tmp_path, [_source('dense', path, platform='all')], 'guest')
    frame = next(f for f in analysis['findings'] if f['metric_kind'] == 'jank' and f.get('frame_trace_window'))
    track = next(t for t in frame['frame_trace_window']['tracks'] if t['kind'] == 'state')
    assert any(abs(e['duration_ms'] - 40) < .001 for e in track['events'])
    assert track['omitted_state_count'] > 0
    assert track['omitted_state_ns'] > 0
    assert track['omitted_state_ranges']
    assert all(span['end_ms'] > span['start_ms'] for span in track['omitted_state_ranges'])
