"""Production native append-only work explanations against retained rule oracles."""
from copy import deepcopy

import pytest

from test_native_frame_matching_parity import _native


def _work_trace(path, specs, *, child_complete=True):
    events = []
    raw = {}

    def event(stamp, body):
        events.append((stamp, 'com.example.app-100 (100) [000] .... %.9f: %s\n' % (stamp, body)))

    event(.9, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    for identity, start, duration, child_duration in specs:
        end = start + duration
        left, right = start + .001, start + .001 + child_duration
        event(start, 'print: B|100|Choreographer#doFrame %s' % identity)
        event(left, 'print: B|100|BusinessPaint')
        event(right, 'print: E')
        event(end, 'print: E')
        ns = lambda value: round(value * 1e9)
        raw[ns(start)] = [
            dict(id=identity * 2, parent_id=None, thread_id=100,
                 name='Choreographer#doFrame %s' % identity, start_ns=ns(start), end_ns=ns(end),
                 complete=True, marker_complete=True, scheduler_coverage_complete=True,
                 states_ns=dict(running=ns(duration))),
            dict(id=identity * 2 + 1, parent_id=identity * 2, thread_id=100,
                 name='BusinessPaint', start_ns=ns(left), end_ns=ns(right),
                 complete=child_complete, marker_complete=child_complete,
                 scheduler_coverage_complete=True, states_ns=dict(running=ns(child_duration)))]
    event(max(t for t, _ in events) + .01,
          'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf-8')
    return raw


def _oracle_finding(finding, raw):
    result = deepcopy(finding)
    calls = deepcopy(raw[finding['start_ns']])
    # Node IDs are parser-local. Durations, ancestry and identities within each
    # graph are preserved; IDs do not appear in either explanation's contract.
    result['result'] = dict(functions=calls, process_name='com.example.app',
        resource_context=dict(target_running_intervals=[dict(thread_id=100,
            start_ns=finding['start_ns'], end_ns=finding['end_ns'])]))
    return result


def _final_additions(finding, expected, prefix):
    """Include the retained merger's identity and final append-slot contract."""
    from perfsage.analysis.explanations import append_explanations
    expected = append_explanations([], expected, preserve_primary=False, context=finding)
    actual = []
    for index, row in enumerate(finding['native_frame_explanations']):
        assert row['rank'] == index + 2
        identity = row.get('original_root_cause_id') or row['root_cause_id']
        if identity.startswith(prefix):
            assert row['scheduler_state']=='running'
            assert row['impact_admission']=='admitted'
            assert row['impact_ratio']>=.1
            assert row['impact_threshold_ns']==(finding['end_ns']-finding['start_ns'])//10
            actual.append({key:value for key,value in row.items() if key not in (
                'scheduler_state','impact_admission','impact_ratio','impact_threshold_ns')})
    assert len(actual) == len(expected)
    # Other supplementary producers occupy preceding slots. The producer
    # oracle has no such slots, while the final contract requires global rank.
    for row, final in zip(expected, actual):
        row['rank'] = final['rank']
    return actual, expected


def _observed_history(tmp_path, counts, profiles):
    """Use actual old persistent batch semantics, including duplicate digests."""
    from perfsage.frame_marker_statistics import FrameMarkerStatistics
    statistics = FrameMarkerStatistics(tmp_path / 'old-append-history.sqlite')
    with statistics.connect() as db:
        db.executemany('INSERT INTO counts VALUES (?,?,?,?)', [
            ('com.example.app', 'main', name, count) for name, count in counts.items()])
    for profile in profiles:
        field = '_behavior_profile' if profile['role'] == 'main' else '_render_behavior_profile'
        statistics.observe([dict(frame, app_name=profile['app'], **{
            field: {name: 1 for name in frame['names']}}) for frame in profile['frames']])
    return statistics.snapshot_applications(['com.example.app'])[('com.example.app', 'main')]





