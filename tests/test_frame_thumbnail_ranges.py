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
        for start, end in fn['execution_windows_us']:
            assert any(role == fn['role'] and tid == fn['thread_id'] and max(start, l) < min(end, r)
                       for _, role, tid, l, r in runs)
