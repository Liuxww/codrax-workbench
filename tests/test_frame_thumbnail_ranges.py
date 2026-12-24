import re

import pytest

from perfsage.report_frame_info import display_ledger
from test_native_frame_joint_analysis import execute, joint_supply_trace, selected


def test_compact_scheduler_keeps_only_located_subranges():
    row = dict(entry='sleep', thread_id=22, start_us=100, end_us=160,
               parts_us={'cpu_competition': 40, 'idle_wait': 20})
    ledger = display_ledger({'scheduler': [row, dict(row, parts_intervals_us=[
        ['cpu_competition', 100, 140], ['idle_wait', 140, 160]])]})
    assert 'scheduler' not in ledger
    assert ledger['ready_ranges_us'] == [
        ['sleep', 'cpu_competition', 22, 100, 140], ['sleep', 'idle_wait', 22, 140, 160]]
    assert display_ledger(ledger) is ledger


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
@pytest.mark.parametrize('state,entry', [('S', 'sleep'), ('D', 'd')])
def test_blocker_preview_keeps_exact_transferred_wakes(tmp_path, platform, state, entry):
    from test_native_frame_difference import pair
    _, frame = pair(tmp_path, dict(platform=platform, duration=.08, switches=[
        (1.005, 100, 200, state, 120), (1.010, 200, 300, 'S', 120),
        (1.032, 300, 200, 'S', 120), (1.035, 200, 100, 'S', 120)],
        points=[(.91, 'print: B|100|Task', 200), (.92, 'print: B|100|Nested', 300),
                (1.03199, 'sched_wakeup: comm=Worker pid=200 prio=120 success=1 target_cpu=0', 300)]),
        dict(platform=platform, duration=.04))
    owner = next(w for w in frame['frame_attribution']['entry_blockers'][entry] if w['thread_id'] == 300)
    window = frame['frame_trace_window']
    edges = {(int(e['target_thread']), int(e['source_thread']), *e['source_lines']): e
             for e in window['relations'] if e['kind'] == 'wakeup'}
    path, = owner['wake_paths']
    assert [edge[:2] for edge in path[2:]] == [[100, 200], [200, 300]]
    for ref in path[2:]:
        edge = edges[tuple(ref)]
        assert edge['source_anchor_status'] == edge['target_anchor_status'] == 'observed'
        assert edge['id'] in window['preview_selection']['relation_ids']


def test_repeated_relay_wakes_leave_room_for_the_third_hop(tmp_path):
    from test_native_frame_difference import pair
    switches = [(1.005, 100, 200, 'S', 120)]
    points = [(.91, 'print: B|100|Worker', tid) for tid in (200, 300, 400)]
    for i in range(70):
        start = 1.006 + i * .001
        switches.extend([(start, 200, 300, 'S', 120), (start+.0001, 300, 400, 'S', 120),
                         (start+.0008, 400, 300, 'R', 120), (start+.0009, 300, 200, 'R', 120)])
        for offset, source, target in [(.00079, 400, 300), (.00089, 300, 200)]:
            points.append((start+offset, f'sched_wakeup: comm=Worker pid={target} prio=120 success=1 target_cpu=0', source))
    switches.append((1.078, 200, 100, 'S', 120))
    _, frame = pair(tmp_path, dict(duration=.08, switches=switches, points=points), dict(duration=.04))
    window = frame['frame_trace_window']
    assert window['relations_truncated'] and len(window['relations']) == 64
    edges = {(int(e['target_thread']), int(e['source_thread']), *e['source_lines']) for e in window['relations']}
    worker = next(w for w in frame['frame_attribution']['entry_blockers']['sleep'] if w['thread_id'] == 400)
    assert any(len(path) == 5 and all(tuple(ref) in edges for ref in path[2:]) for path in worker['wake_paths'])


def test_native_execution_windows_are_bound_to_running_threads(tmp_path):
    trace = joint_supply_trace(tmp_path / 'thumb.ftrace')
    outcome, _, _ = execute(tmp_path, trace, final=True)
    frame = selected(outcome['analysis'])
    book = frame['frame_attribution']
    runs = [r for r in book['trace_ranges_us'] if r[0] == 'load']
    assert {r[1] for r in runs} == {'main', 'render'}
    work = [f for f in book['functions'] if f['load_us'] > 0]
    assert work
    for fn in work:
        assert fn['execution_windows_us']
        for (start, end), call in zip(fn['execution_windows_us'], fn['execution_call_indices'], strict=True):
            assert any(role == fn['role'] and tid == fn['thread_id'] and max(start, l) < min(end, r)
                       for _, role, tid, l, r in runs)
            assert any(event['source_call_index'] == call and event['name'] == fn['raw_name']
                       for track in frame['frame_trace_window']['tracks']
                       if track['kind'] == 'slice' and track['thread_id'] == fn['thread_id']
                       for event in track['events'])


@pytest.mark.parametrize('final', [False, True])
def test_callback_group_survives_preview_budget_with_original_addresses(tmp_path, final):
    path = joint_supply_trace(tmp_path / 'callbacks.ftrace', frequency=2_000_000)
    # Two adjacent callbacks contribute independently. Longer slices during
    # postAndWait occupy all 80 preview slots under duration-only selection.
    lines = []
    for line in path.read_text(encoding='utf8').splitlines(keepends=True):
        stamp = float(line.split('.... ')[1].split(':')[0])
        offset = .6 if stamp > 1.5 else 0
        prefix = 'com.example.app-100 (100) [000] .... '
        if 'measureWork' in line:
            line = line.replace('measureWork', 'TimerCallback CallbackInfo address:0x11')
            lines.extend([prefix + f'{offset+1.005:.9f}: print: E\n',
                          prefix + f'{offset+1.005:.9f}: print: B|100|TimerCallback CallbackInfo address:0x22\n'])
        if 'print: B|100|postAndWait' in line:
            for i in range(85):
                lines.extend([prefix + f'{offset+1.012+i*.00001:.9f}: print: B|100|waiting\n',
                              prefix + f'{offset+1.089-i*.00001:.9f}: print: E\n'])
        lines.append(line)
    lines.sort(key=lambda s: float(s.split('.... ')[1].split(':')[0]))
    # Stretch both bursts to 32 ms of work while keeping the 600 ms frame cadence.
    def stretch(match):
        stamp = float(match[1])
        base = 1.6 if stamp > 1.5 else 1
        return f'{base+4*(stamp-base):.9f}:'
    path.write_text(re.sub(r'(\d+\.\d{9}):', stretch, ''.join(lines)), encoding='utf8')
    result, _, _ = execute(tmp_path, path, final=final)
    frame = selected(result['analysis'] if final else result)
    book = frame['frame_attribution']
    group = next(fn for fn in book['functions'] if 'TimerCallback' in fn['raw_name'])
    assert group['load_us'] >= book['impact_threshold_us']
    assert group['calls'] == len(group['execution_windows_us']) == 2
    track = next(t for t in frame['frame_trace_window']['tracks']
                 if t['kind'] == 'slice' and t['thread_id'] == group['thread_id'])
    assert len(track['events']) <= 80
    names = {e['source_call_index']: e['name'] for e in track['events']}
    assert [names[i].split(':')[-1] for i in group['execution_call_indices']] == ['0x11', '0x22']
