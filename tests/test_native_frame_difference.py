"""Fresh raw ftrace through the production unit and saved report projection."""
import pytest

from test_native_frame_matching_parity import _native
from perfsage.vnext.legacy_report_adapter import adapt


def trace(path, *, duration, work=(), switches=(), priorities=(), frequency=(), points=()):
    events = []
    def event(t, text, tid=100):
        events.append((t, '%s-%d (100) [000] .... %.9f: %s\n' % (
            'com.example.app' if tid == 100 else 'Worker', tid, t, text)))
    event(.9, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> '
          'next_comm=com.example.app next_pid=100 next_prio=120')
    # Supply a real predecessor boundary so this suite isolates difference
    # rules; the analysis window is still exactly [1., 1.+duration).
    event(.999, 'print: B|100|Choreographer#doFrame 40')
    event(1., 'print: E')
    event(1., 'print: B|100|Choreographer#doFrame 41')
    event(1.0001, 'print: B|100|SharedBusiness')
    event(1.00015, 'print: E')
    for start, end, name in work:
        event(start, 'print: B|100|' + name)
        event(end, 'print: E')
    blocked = False
    for t, prev, nxt, state, priority in switches:
        if nxt == 100 and blocked:
            event(t, 'sched_wakeup: comm=com.example.app pid=100 prio=%d success=1 target_cpu=0' % priority, prev)
            blocked = False
        event(t, 'sched_switch: prev_comm=%s prev_pid=%d prev_prio=%d prev_state=%s ==> '
              'next_comm=%s next_pid=%d next_prio=%d' % (
                  'com.example.app' if prev == 100 else 'Worker', prev, priority, state,
                  'com.example.app' if nxt == 100 else 'Worker', nxt, priority), prev)
        if prev == 100 and state in ('D', 'S'):
            blocked = True
    for t, priority in priorities:
        event(t, 'sched_wakeup: comm=com.example.app pid=100 prio=%d target_cpu=000' % priority)
    for t, value in frequency:
        event(t, 'cpu_frequency: state=%d cpu_id=0' % value)
    for point in points:
        event(*point)
    event(1. + duration, 'print: E')
    event(1. + duration + .01, 'sched_switch: prev_comm=com.example.app prev_pid=100 '
          'prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, line in sorted(events, key=lambda row: row[0])), encoding='utf8')


@pytest.fixture(autouse=True)
def marker_history(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))


def pair(tmp_path, target, baseline, *, threshold_ms=None):
    t, b = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    trace(t, **target);trace(b, **baseline)
    from test_native_parallel_1_sources_scopes import _config
    detection = _config()['jank_detection']
    # Difference-rule fixtures need a jank target and a normal baseline.
    detection['frame_duration_ms'] = ((target['duration'] + baseline['duration']) * 500
                                      if threshold_ms is None else threshold_ms)
    result = _native(tmp_path, t, b, config_overrides={'jank_detection': detection})
    finding = next(f for f in result['findings'] if f.get('side') == 'target'
                   and f.get('comparison', {}).get('frame_match', {}).get('status') in
                   ('baseline_jank', 'baseline_normal'))
    return result, finding


@pytest.mark.parametrize('threshold_ms,match_status,investigation_status', [
    (33.3, 'baseline_jank', 'baseline_jank_not_compared'),
    (50, 'baseline_normal', 'explained'),
])
def test_difference_admission_depends_on_baseline_detection(tmp_path,threshold_ms,match_status,investigation_status):
    result,finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.035, 'layout')]),
        dict(duration=.04, work=[(1.005, 1.015, 'layout')]), threshold_ms=threshold_ms)
    comparison = finding['comparison']
    assert comparison['frame_match']['status'] == match_status
    investigation = comparison['investigation']
    assert investigation['status'] == investigation_status
    frame, = adapt(result)['frame']['items']
    assert frame['baseline_match']['matched'] is True
    assert frame['trace_evidence']['baseline']['tracks']
    if match_status == 'baseline_jank':
        assert investigation['causes'] == []
        assert 'state_deltas_ns' not in investigation
        assert frame['difference_results'] == []
        assert frame['conclusion_mode'] == 'target'
        assert frame['target']['analysis_results']
        assert frame['baseline']['analysis_results']
    else:
        cause, = investigation['causes']
        assert cause['baseline_contribution_ns'] == 10000000
        assert cause['contribution_delta_ns'] == 20000000
        assert frame['conclusion_mode'] == 'difference'
        baseline_id = comparison['frame_match']['baseline_observation_id']
        baseline, = [row for row in result['findings'] if row['observation_id'] == baseline_id]
        assert baseline['analysis_depth'] == 'deep'
        assert baseline['metric_kind'] == 'jank_reference' and baseline['count'] == 0
        assert frame['baseline']['frame_status'] == 'normal'
        assert frame['baseline']['analysis_results'][0]['root_cause'] == '布局高负载'


def test_target_only_point_below_ten_percent_has_native_cause_and_report(tmp_path):
    result, finding = pair(tmp_path,
        dict(duration=.06, work=[(1.01, 1.0102, 'AddedWork')]), dict(duration=.04))
    investigation = finding['comparison']['investigation']
    assert investigation['schema'] == 'native-frame-difference/1'
    cause, = investigation['causes']
    assert cause['mechanism'] == 'function_load' and cause['function'] == 'AddedWork'
    assert cause['baseline_contribution_ns'] == 0
    assert cause['impact_duration_ns'] == 200000
    assert cause['impact_threshold_ns'] == 1
    report = adapt(result)
    frame, = report['frame']['items']
    assert frame['conclusion_mode'] == 'difference'
    row, = frame['difference_results']
    assert row['root_cause'] == 'AddedWork高负载'
    assert '基线贡献 0.000 ms' in row['evidence']


@pytest.mark.parametrize('platform,scope_platform', [
    ('aosp', 'aosp'), ('guest', 'aosp'), ('harmony', 'harmony'),
])
def test_normal_baseline_root_survives_frame_card_checkpoint_projection(tmp_path, platform, scope_platform):
    t, b = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    trace(t, duration=.08, work=[(1.005, 1.035, 'layout')])
    trace(b, duration=.025, work=[(1.005, 1.015, 'layout')])
    if platform == 'harmony':
        for path in (t, b):
            body = path.read_text(encoding='utf8')
            body = body.replace('Choreographer#doFrame 40', 'H:ReceiveVsync name:WM_100 now:999000000 vsyncId:40')
            body = body.replace('Choreographer#doFrame 41', 'H:ReceiveVsync name:WM_100 now:1000000000 vsyncId:41')
            path.write_text(body, encoding='utf8')
    outcome = _native(tmp_path, t, b, frame_cards=True, config_overrides={'frame_platform': platform})
    rows = outcome['analysis']['findings']
    reference, = [row for row in rows if row['metric_kind'] == 'jank_reference']
    assert reference['analysis_depth'] == 'deep' and reference['count'] == 0
    assert reference['scope']['platform'] == scope_platform
    target, = [row for row in rows if row['side'] == 'target' and row['metric_kind'] == 'jank']
    frame = target['frame_card']
    assert frame['conclusion_mode'] == 'difference'
    assert frame['baseline']['frame_status'] == 'normal'
    cause = frame['baseline']['analysis_results'][0]
    assert cause['root_cause_id'] == 'function_load'
    assert cause['function_detail']['source_call_refs'][0]['source_id'] == 'baseline'
    from perfsage.vnext import operation_ledger, version_summary
    paired = list(operation_ledger.summary_pair_differences(version_summary._frame(target),{'baseline':{'side':'baseline'}}))
    states, = [fact['state_deltas_ns'] for fact in paired if 'state_deltas_ns' in fact]
    assert set(states)=={'running','runnable','sleep','d','io'}
    work, = [fact for fact in paired if fact.get('function')]
    if platform=='harmony':
        assert 'ReceiveVsync' in work['function']
        expected=(49950000,14950000,35000000)
    else:
        assert work['function']=='layout'
        expected=(30000000,10000000,20000000)
    assert (work['target_ns'],work['baseline_ns'],work['delta_ns']) == expected


def test_largest_exclusive_increase_wins_over_largest_target_function(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.025, 'CommonWork'), (1.03, 1.032, 'AddedWork')]),
        dict(duration=.04, work=[(1.005, 1.025, 'CommonWork')]))
    cause, = finding['comparison']['investigation']['causes']
    assert cause['function'] == 'AddedWork'
    assert cause['contribution_delta_ns'] == 2000000


def test_unchanged_points_do_not_become_difference_causes(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.025, 'CommonWork')]),
        dict(duration=.04, work=[(1.005, 1.025, 'CommonWork')]))
    assert finding['comparison']['investigation']['causes'] == []


def test_full_target_supply_counterfactual_does_not_require_baseline_frequency(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.06, work=[(1.001, 1.05, 'ExpensiveWork')],
             frequency=[(.9, 1000), (1.1, 4000)]),
        dict(duration=.02))
    cause, = finding['comparison']['investigation']['causes']
    assert cause['mechanism'] == 'cpu_supply'
    assert cause['supply_counterfactual']['counterfactual_estimate_ns'] < 33300000


@pytest.mark.parametrize('priority', [120, 130])
def test_runnable_uses_competitor_delta_and_prioritizes_priority_change(tmp_path, priority):
    _, finding = pair(tmp_path,
        dict(duration=.06, switches=[(1.005, 100, 200, 'R', priority),
                                     (1.035, 200, 100, 'S', priority)]),
        dict(duration=.04, switches=[(1.005, 100, 200, 'R', 120),
                                     (1.010, 200, 100, 'S', 120)]))
    cause, = finding['comparison']['investigation']['causes']
    if priority == 130:
        assert cause['mechanism'] == 'priority_insufficiency'
        assert cause['priority_detail']['baseline_selected_priority'] == 120
    else:
        assert cause['mechanism'] == 'cpu_scheduling_delay'
        competitor, = cause['priority_detail']['competitors']
        assert competitor['thread_name'] == 'Worker'
        assert competitor['running_delta_ns'] == 25000000


def test_nested_work_uses_exclusive_running(tmp_path):
    result, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.03, 'Parent'), (1.01, 1.02, 'Child')]),
        dict(duration=.04, work=[(1.005, 1.025, 'Parent'), (1.01, 1.015, 'Child')]))
    cause, = finding['comparison']['investigation']['causes']
    assert cause['function'] == 'Child'
    assert cause['contribution_delta_ns'] == 5000000
    frame, = adapt(result)['frame']['items']
    detail, = frame['difference_results']
    assert 'Running 10.00 ms' in detail['evidence']
    assert '影响时长 5.00 ms' in detail['evidence']


def test_io_compares_files_and_missing_baseline_file_is_zero(tmp_path):
    common = 'mm_filemap_add_to_page_cache: dev 123:456 ino 0x1 page=abc pfn=1 ofs=0'
    added = 'mm_filemap_add_to_page_cache: dev 123:456 ino 0x2 page=def pfn=2 ofs=0'
    io_reason = 'sched_blocked_reason: pid=100 io_wait=1 caller=io_schedule'
    switches = [(1.005, 100, 200, 'D', 120), (1.025, 200, 100, 'S', 120)]
    points = [(1.006, io_reason), (1.01, common)]
    _, finding = pair(tmp_path,
        dict(duration=.08, switches=switches + [(1.03, 100, 200, 'D', 120),
                                               (1.04, 200, 100, 'S', 120)],
             points=points + [(1.031, io_reason), (1.035, added)]),
        dict(duration=.04, switches=switches, points=points))
    causes = finding['comparison']['investigation']['causes']
    cause = next(c for c in causes if c['state'] == 'io')
    assert cause['mechanism'] == 'io_blocking'
    assert cause['baseline_contribution_ns'] == 0
    # Preserve the shared filemap estimator (30ms / two observed files),
    # while causal impact is bounded by the 10ms positive IO-state delta.
    assert cause['contribution_delta_ns'] == 15000000
    assert cause['impact_duration_ns'] == 10000000
    assert cause['io_detail']['estimated'] is True


def test_d_compares_lock_callers(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, switches=[(1.005, 100, 200, 'D', 120), (1.035, 200, 100, 'S', 120)],
             points=[(1.006, 'sched_blocked_reason: pid=100 io_wait=0 caller=mutex_lock')]),
        dict(duration=.04, switches=[(1.005, 100, 200, 'D', 120), (1.015, 200, 100, 'S', 120)],
             points=[(1.006, 'sched_blocked_reason: pid=100 io_wait=0 caller=mutex_lock')]))
    cause = next(c for c in finding['comparison']['investigation']['causes'] if c['state'] == 'd')
    assert cause['mechanism'] == 'lock_contention'
    assert cause['wait_detail']['caller'] == 'mutex_lock'
    assert cause['contribution_delta_ns'] == 20000000


def test_sleep_follows_wakeup_blocker_and_compares_its_contribution(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, switches=[(1.005, 100, 200, 'S', 120), (1.035, 200, 100, 'S', 120)],
             points=[(1.006, 'print: B|100|WorkerTask', 200), (1.034, 'print: E', 200)]),
        dict(duration=.04, switches=[(1.005, 100, 200, 'S', 120), (1.015, 200, 100, 'S', 120)],
             points=[(1.006, 'print: B|100|WorkerTask', 200), (1.014, 'print: E', 200)]))
    cause = next(c for c in finding['comparison']['investigation']['causes'] if c['state'] == 'sleep')
    assert cause['mechanism'] == 'sleep_dependency'
    assert cause['sleep_detail']['blocker_thread_name'] == 'Worker'
    assert cause['baseline_contribution_ns'] == 10000000
    assert cause['contribution_delta_ns'] == 20000000


def test_sleep_from_idle_wakeup_can_replay_for_frame_difference(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, switches=[(1.005, 100, 0, 'S', 120), (1.035, 0, 100, 'R', 120)]),
        dict(duration=.04, switches=[(1.005, 100, 0, 'S', 120), (1.015, 0, 100, 'R', 120)]))
    comparison = finding['comparison']
    assert comparison['frame_match']['status'] == 'baseline_normal'
    assert comparison['investigation']['status'] in ('explained', 'unexplained')


def test_sleep_compares_java_lock_waits(tmp_path):
    lock = 'monitor contention with owner Worker (200) at void App.work()(App.java:4) waiters=0 blocking from App.read()'
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.004, 1.035, lock)],
             switches=[(1.005, 100, 200, 'S', 120), (1.035, 200, 100, 'S', 120)]),
        dict(duration=.04, work=[(1.004, 1.015, lock)],
             switches=[(1.005, 100, 200, 'S', 120), (1.015, 200, 100, 'S', 120)]))
    cause = next(c for c in finding['comparison']['investigation']['causes'] if c['state'] == 'sleep')
    assert cause['mechanism'] == 'lock_contention'
    assert cause['baseline_contribution_ns'] == 10000000
    assert cause['contribution_delta_ns'] == 20000000
