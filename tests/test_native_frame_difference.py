"""Fresh raw ftrace through the production unit and saved report projection."""
import pytest

from test_native_frame_matching_parity import _native
from perfsage.vnext.legacy_report_adapter import adapt


def trace(path, *, duration, work=(), switches=(), priorities=(), frequency=(), points=(), running_start=.9,
          platform='aosp', lost=False):
    events = []
    def event(t, text, tid=100):
        events.append((t, '%s-%d (100) [000] .... %.9f: %s\n' % (
            'com.example.app' if tid == 100 else 'Worker', tid, t, text)))
    event(running_start, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> '
          'next_comm=com.example.app next_pid=100 next_prio=120')
    # Supply a real predecessor boundary so this suite isolates difference
    # rules; the analysis window is still exactly [1., 1.+duration).
    marker = ('H:ReceiveVsync name:WM_100 now:{} vsyncId:{}' if platform == 'harmony'
              else 'Choreographer#doFrame {1}')
    event(.999, 'print: B|100|' + marker.format(999000000, 40))
    event(1., 'print: E')
    event(1., 'print: B|100|' + marker.format(1000000000, 41))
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
    text = ''.join(line for _, line in sorted(events, key=lambda row: row[0]))
    path.write_text(('# LOST 2 EVENTS\n' if lost else '') + text, encoding='utf8')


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
    result = _native(tmp_path, t, b, config_overrides={
        'jank_detection': detection, 'frame_platform': target.get('platform', 'aosp')})
    finding = next(f for f in result['findings'] if f.get('side') == 'target'
                   and f.get('comparison', {}).get('frame_match', {}).get('status') in
                   ('baseline_jank', 'baseline_normal'))
    return result, finding


@pytest.mark.parametrize('threshold_ms,match_status,investigation_status', [
    (33.3, 'baseline_jank', 'baseline_jank_not_compared'),
    (50, 'baseline_normal', 'unexplained'),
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
    assert frame['target']['analysis_results'] and frame['baseline']['analysis_results']
    if match_status == 'baseline_jank':
        assert investigation['causes'] == []
        assert 'state_deltas_ns' not in investigation
        assert 'attribution' not in investigation
        assert frame['difference_results'] == []
        assert frame['conclusion_mode'] == 'target'
    else:
        assert investigation['causes'] == []
        cause, = investigation['local_observations']
        assert cause['baseline_contribution_ns'] == 10000000
        assert cause['contribution_delta_ns'] == 20000000
        assert frame['conclusion_mode'] == 'target'
        baseline_id = comparison['frame_match']['baseline_observation_id']
        baseline, = [row for row in result['findings'] if row['observation_id'] == baseline_id]
        assert baseline['analysis_depth'] == 'deep'
        assert baseline['metric_kind'] == 'jank_reference' and baseline['count'] == 0
        assert frame['baseline']['frame_status'] == 'normal'
        assert frame['baseline']['analysis_results'][0]['root_cause'] == '布局高负载'


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('frame_cards', [False, True])
def test_matched_normal_supplements_use_each_frames_own_measurement(tmp_path, platform, frame_cards):
    t, b = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    trace(t, duration=.08, work=[(1.005, 1.030, 'JSON.parse')], platform=platform)
    trace(b, duration=.032, work=[(1.005, 1.025, 'JSON.parse')], platform=platform)
    result = _native(tmp_path, t, b, frame_cards=frame_cards, config_overrides={'frame_platform': platform})
    rows = result['analysis']['findings'] if frame_cards else result['findings']
    target, = [r for r in rows if r['side'] == 'target' and r['metric_kind'] == 'jank']
    baseline, = [r for r in rows if r['metric_kind'] == 'jank_reference']
    assert baseline['count'] == 0 and baseline['analysis_depth'] == 'deep'
    if frame_cards:
        card = target['frame_card']
    else:
        for row, ms in ((target, 25), (baseline, 20)):
            cause, = [c for c in row.get('native_frame_explanations', []) if c['root_cause_id'] == 'json_parse']
            assert cause['impact_admission'] == 'admitted' and cause['impact_duration_ms'] == ms
        card, = adapt(result)['frame']['items']
    assert card['baseline']['frame_status'] == 'normal'
    # The primary can express a delta. Check the baseline's own supplement
    # after the report merges it with the corresponding function evidence.
    cause, = [c for c in card['baseline']['analysis_results'] if c['root_cause_id'] == 'json_parse']
    saved, = [c for c in cause['merged_explanations'] if c['root_cause_id'] == 'json_parse']
    assert saved['impact_duration_ms'] == 20
    assert cause['function_detail']['source_call_refs'][0]['source_id'] == 'baseline'


def test_target_only_small_point_remains_local_without_causal_claim(tmp_path):
    result, finding = pair(tmp_path,
        dict(duration=.06, work=[(1.01, 1.0102, 'AddedWork')]), dict(duration=.04))
    investigation = finding['comparison']['investigation']
    assert investigation['schema'] == 'native-frame-difference/1'
    assert investigation['status'] == 'unexplained'
    attr = investigation['attribution']
    assert attr['wall_delta_ns'] == 20000000
    assert attr['primary']['kind'] == 'unknown_cpu_execution'
    assert attr['primary']['unmarked_delta_ns'] == 19800000
    assert attr['primary']['causal_claim'] is False
    cause, = investigation['local_observations']
    assert cause['causal_claim'] is False and cause['impact_admission'] == 'not_admitted'
    assert cause['mechanism'] == 'function_load' and cause['function'] == 'AddedWork'
    assert cause['baseline_contribution_ns'] == 0
    assert cause['impact_duration_ns'] == 200000
    assert cause['impact_threshold_ns'] == 1000
    report = adapt(result)
    frame, = report['frame']['items']
    assert frame['conclusion_mode'] == 'target'
    assert not frame['difference_results']
    assert 'local_observations' not in frame['difference_investigation']
    from perfsage.vnext.problem_overview import displayed_frame_problem
    # Running is a measured state, not a concrete difference cause.
    assert displayed_frame_problem(frame) is None
    assert frame['difference_investigation']['attribution']['main_state_deltas_ns']['running'] == 20000000
    assert report['overview']['core_issues'][0]['root_cause'] == frame['ledger_heads']['single']['label']


def test_marker_window_main_increment_precedes_callback(tmp_path):
    from test_native_frame_matching_parity import _trace
    t, b = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    _trace(t, [(41, 1., .02, ['jank_event_sync: jank_frames=2','SharedBusiness'])], render=True)
    _trace(b, [(40, .993, .002, []), (41, 1., .01, ['SharedBusiness'])], render=True)
    detection = dict(mode='jank_event_sync', jank_frames_gt=0, refresh_hz=60, jank_frame_period_ms=16)
    result = _native(tmp_path, t, b, config_overrides={'jank_detection': detection})
    finding, = [r for r in result['findings'] if r['side'] == 'target']
    investigation = finding['comparison']['investigation']
    attr = investigation['attribution']
    assert investigation['status'] == 'unexplained'
    assert attr['wall_delta_ns'] == 38100000
    assert [p['delta_ns'] for p in attr['phases']] == [28100000, 10000000, 0]
    assert attr['primary']['phase'] == 'before_callback'
    assert attr['primary']['unmarked_delta_ns'] == 28100000


def test_raw_exclusive_delta_can_account_for_whole_window_without_confirmed_callback(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.06, work=[(1.005, 1.035, 'layout')]),
        dict(duration=.04, work=[(1.005, 1.015, 'layout')]))
    result = finding['comparison']['investigation']
    assert result['status'] == 'explained'
    assert result['attribution']['matched_rank'] == 1
    # Duration-only fixtures have an overlap candidate, not a confirmed callback.
    link, = finding['frame_timeline']['frame_links']
    assert link['role'] == 'observed_window_overlap_candidate'
    assert result['attribution']['primary']['phase'] == 'whole_frame'


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('name,increase_us,wall_us,admitted', [
    ('layout', 2999, 3000, False),
    ('layout', 3000, 3000, True),
    ('layout', 4000, 2999, False),
    ('[timestamp:abc]', 3000, 3000, False),
])
def test_native_difference_requires_concrete_cause_and_target_five_percent(
        tmp_path, platform, name, increase_us, wall_us, admitted):
    result, finding = pair(tmp_path,
        dict(platform=platform, duration=.060, work=[(1.005, 1.015 + increase_us / 1e6, name)]),
        dict(platform=platform, duration=.060 - wall_us / 1e6, work=[(1.005, 1.015, name)]))
    investigation = finding['comparison']['investigation']
    attribution = investigation['attribution']
    assert attribution['wall_delta_ns'] == wall_us * 1000
    frame, = adapt(result)['frame']['items']
    if not admitted:
        assert investigation['causes'] == []
        assert investigation['status'] == 'unexplained'
        assert 'matched_rank' not in attribution
        assert not frame['difference_results']
        observation, = investigation['local_observations']
        assert observation['causal_claim'] is False
        assert observation['impact_admission'] == 'not_admitted'
    else:
        cause, = investigation['causes']
        assert cause['impact_threshold_ns'] == cause['impact_duration_ns'] == 3_000_000
        assert cause['signature_key'] == ['function_load', 'layout']
        assert attribution['matched_rank'] == 1
        assert len(frame['difference_results']) == 1
    assert investigation['minimum_difference_ns'] == 3_000_000
    from perfsage.vnext.version_summary import _frame
    summary = _frame(dict(finding, frame_card=frame))
    assert bool(summary['difference_results']) == admitted
    assert summary['difference_investigation']['status'] == investigation['status']


def test_bilateral_dominant_but_partial_work_is_the_only_admitted_cause(tmp_path):
    result, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.045, 'layout')]),
        dict(duration=.04, work=[(1.005, 1.015, 'layout')]))
    investigation = finding['comparison']['investigation']
    assert investigation['status'] == 'partial'
    cause, = investigation['causes']
    assert cause['contribution_delta_ns'] == 30000000
    assert cause['measurement_basis'] == 'exclusive_running_ns'
    frame, = adapt(result)['frame']['items']
    detail, = frame['difference_results']
    assert detail['root_cause'] == '布局高负载'
    assert '同阶段双侧实测' in detail['evidence']
    from perfsage.vnext.problem_overview import displayed_frame_problem
    # Both sides use their measured Running spans when neither has frequency data.
    problem=displayed_frame_problem(frame)
    assert problem['impact_ns']==30000000 and '布局' in problem['label']
    assert '缺少 CPU 频点' in problem['evidence']


def test_unconfirmed_saved_local_cause_is_not_an_overview_or_summary_mechanism():
    from perfsage.vnext import operation_ledger, operation_summary, problem_overview, summary_framewise
    from perfsage.vnext.report_conclusions import project_saved_conclusions
    primary = dict(phase='before_callback',phase_delta_ns=20000000,state='sleep',
                   delta_ns=25000000,label='回调前主线程休眠等待增加')
    attr = dict(schema='frame-delta-attribution/1',primary=primary,wall_delta_ns=20000000,
                target_unknown_ns=0,baseline_unknown_ns=0,main_state_deltas_ns={'sleep':25000000,'running':-5000000})
    stale = dict(rank=1,root_cause='小额锁等待',causal_claim=True,impact_admission='admitted',evidence='local',
                 target_contribution_ns=1200000,baseline_contribution_ns=200000,contribution_delta_ns=1000000)
    frame = dict(conclusion_mode='difference',baseline_match=dict(matched=True),target={},
                 baseline=dict(frame_status='normal',source_id='b',observation_id='ref'),
                 difference_investigation=dict(status='partial',attribution=attr,state_deltas_ns={'running':999}),
                 difference_results=[stale])
    assert not project_saved_conclusions(frame)['difference_results']
    assert problem_overview.displayed_frame_problem(frame) is None
    row = dict(frame,comparison=frame['baseline_match'],frame_metrics={},side='target',observation_id='current')
    sources = {'b':dict(side='baseline')}
    assert not operation_ledger.verified_saved_differences(row,sources)
    pair, = operation_ledger.summary_pair_differences(row,sources)
    assert pair['state_deltas_ns']==attr['main_state_deltas_ns']
    assert '小额锁等待' not in '\n'.join(summary_framewise._frame_evidence_lines(row,{}))
    prepared = operation_summary.inspect_operation_summary(
        dict(target_count=1,baseline_count=0,operation_evidence=dict(preanalysis_pair_differences=[pair])),
        {},lambda:None,has_baseline=True,investigation=None)
    fact, = [f for f in prepared['payload']['facts'].values() if f.get('scope')=='paired_frame']
    assert fact['allowed_claims']==['measurement'] and fact['wall_delta']=='+20.000000 ms'
    assert fact['differences']['running']=='-5.000000 ms'


def test_wait_growth_retains_running_reduction_and_nested_marker_union(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.001, 1.015, 'Outer'), (1.002, 1.004, 'Inner')],
             switches=[(1.02, 100, 111, 'S', 120), (1.07, 111, 100, 'R', 120)]),
        dict(duration=.04))
    result = finding['comparison']['investigation']
    attr = result['attribution']
    assert attr['primary']['state'] == 'sleep'
    assert attr['primary']['delta_ns'] == 50000000
    assert attr['main_state_deltas_ns']['running'] == -10000000
    assert sum(attr['main_state_deltas_ns'].values()) == attr['wall_delta_ns'] == 40000000
    phase, = attr['phases']
    assert phase['target']['unmarked_running_ns'] == 15950000


def test_missing_schedule_does_not_become_unmarked_execution(tmp_path):
    _, finding = pair(tmp_path, dict(duration=.08, running_start=1.03), dict(duration=.04))
    result = finding['comparison']['investigation']
    attr = result['attribution']
    assert result['status'] == 'incomplete'
    assert attr['target_unknown_ns'] == 30000000
    assert attr['primary']['kind'] == 'scheduler_gap'
    assert 'unmarked_delta_ns' not in attr['primary']


@pytest.mark.parametrize('platform,scope_platform', [
    ('aosp', 'aosp'), ('guest', 'aosp'), ('harmony', 'harmony'),
])
def test_normal_baseline_root_survives_frame_card_checkpoint_projection(tmp_path, platform, scope_platform):
    t, b = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    trace(t, duration=.08, work=[(1.005, 1.035, 'layout')], platform=platform)
    trace(b, duration=.025, work=[(1.005, 1.015, 'layout')], platform=platform)
    outcome = _native(tmp_path, t, b, frame_cards=True, config_overrides={'frame_platform': platform})
    rows = outcome['analysis']['findings']
    reference, = [row for row in rows if row['metric_kind'] == 'jank_reference']
    assert reference['analysis_depth'] == 'deep' and reference['count'] == 0
    assert reference['scope']['platform'] == scope_platform
    target, = [row for row in rows if row['side'] == 'target' and row['metric_kind'] == 'jank']
    frame = target['frame_card']
    assert frame['conclusion_mode'] == 'target'
    assert frame['baseline']['frame_status'] == 'normal'
    attr = frame['difference_investigation']['attribution']
    assert attr['primary']['phase'] == 'whole_frame'
    assert attr['primary']['unmarked_delta_ns'] == 35000000
    assert attr['main_state_deltas_ns']['running'] == attr['wall_delta_ns'] == 55000000
    cause = frame['baseline']['analysis_results'][0]
    assert cause['root_cause_id'] == 'function_load'
    assert cause['function_detail']['source_call_refs'][0]['source_id'] == 'baseline'
    from perfsage.vnext import operation_ledger, version_summary
    paired = list(operation_ledger.summary_pair_differences(version_summary._frame(target),{'baseline':{'side':'baseline'}}))
    states, = [fact['state_deltas_ns'] for fact in paired if 'state_deltas_ns' in fact]
    assert set(states)=={'running','runnable','sleep','d','io'}
    assert len(paired)==1 and 'function' not in paired[0]
    assert paired[0]['primary']['kind']=='unknown_cpu_execution'
    assert paired[0]['wall_delta_ns']==55000000


def test_largest_exclusive_increase_wins_over_largest_target_function(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.025, 'CommonWork'), (1.03, 1.032, 'AddedWork')]),
        dict(duration=.04, work=[(1.005, 1.025, 'CommonWork')]))
    cause, = finding['comparison']['investigation']['local_observations']
    assert cause['function'] == 'AddedWork'
    assert cause['contribution_delta_ns'] == 2000000


def test_unchanged_points_do_not_become_difference_causes(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.005, 1.025, 'CommonWork')]),
        dict(duration=.04, work=[(1.005, 1.025, 'CommonWork')]))
    assert finding['comparison']['investigation']['causes'] == []
    assert finding['comparison']['investigation']['status'] == 'unexplained'
    assert finding['comparison']['investigation']['attribution']['primary']['unmarked_delta_ns'] == 40000000


def test_full_target_supply_counterfactual_does_not_require_baseline_frequency(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.06, work=[(1.001, 1.05, 'ExpensiveWork')],
             frequency=[(.9, 1000), (1.1, 4000)]),
        dict(duration=.02))
    cause, = finding['comparison']['investigation']['local_observations']
    assert cause['mechanism'] == 'cpu_supply'
    assert cause['supply_counterfactual']['counterfactual_estimate_ns'] < 33300000


@pytest.mark.parametrize('priority', [120, 130])
def test_runnable_uses_competitor_delta_and_prioritizes_priority_change(tmp_path, priority):
    _, finding = pair(tmp_path,
        dict(duration=.06, switches=[(1.005, 100, 200, 'R', priority),
                                     (1.035, 200, 100, 'S', priority)]),
        dict(duration=.04, switches=[(1.005, 100, 200, 'R', 120),
                                     (1.010, 200, 100, 'S', 120)]))
    cause, = finding['comparison']['investigation']['local_observations']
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
    cause, = finding['comparison']['investigation']['local_observations']
    assert cause['function'] == 'Child'
    assert cause['contribution_delta_ns'] == 5000000
    frame, = adapt(result)['frame']['items']
    assert not frame['difference_results']
    assert cause['function_detail']['exclusive_running_ns']==10000000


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
    io = finding['frame_attribution']['io_details'][0]
    assert io['waits'] and 'scope_files' not in io and 'overlapping_files' not in io
    assert 'file_accesses' not in finding.get('kernel_wait_context', {})
    causes = finding['comparison']['investigation']['local_observations']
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
    cause = next(c for c in finding['comparison']['investigation']['local_observations'] if c['state'] == 'd')
    assert cause['mechanism'] == 'lock_contention'
    assert cause['wait_detail']['caller'] == 'mutex_lock'
    assert cause['contribution_delta_ns'] == 20000000


def test_sleep_follows_wakeup_blocker_and_compares_its_contribution(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, switches=[(1.005, 100, 200, 'S', 120), (1.035, 200, 100, 'S', 120)],
             points=[(1.006, 'print: B|100|WorkerTask', 200), (1.034, 'print: E', 200)]),
        dict(duration=.04, switches=[(1.005, 100, 200, 'S', 120), (1.015, 200, 100, 'S', 120)],
             points=[(1.006, 'print: B|100|WorkerTask', 200), (1.014, 'print: E', 200)]))
    cause = next(c for c in finding['comparison']['investigation']['local_observations'] if c['state'] == 'sleep')
    assert cause['mechanism'] == 'sleep_dependency'
    assert cause['sleep_detail']['blocker_thread_name'] == 'Worker'
    assert cause['baseline_contribution_ns'] == 10000000
    assert cause['contribution_delta_ns'] == 20000000


def test_bilateral_work_is_not_hidden_by_target_only_point(tmp_path):
    result, finding = pair(tmp_path,
        dict(duration=.100, work=[(1.003, 1.018, 'layout'), (1.020, 1.040, 'layout'),
                                 (1.045, 1.080, 'OneSided')]),
        dict(duration=.060, work=[(1.003, 1.013, 'layout'), (1.015, 1.035, 'Offset')]))
    investigation = finding['comparison']['investigation']
    assert investigation['status'] == 'partial'
    cause, = investigation['causes']
    assert cause['function'] == 'layout'
    assert cause['function_detail']['baseline_calls'] == 1
    assert cause['function_detail']['calls'] == 2
    assert cause['contribution_delta_ns'] == 25000000
    assert cause['baseline_start_ns'] == 1003000000
    assert cause['baseline_end_ns'] == 1013000000
    frame, = adapt(result)['frame']['items']
    shown, = frame['difference_results']
    assert '目标 2 次，基线 1 次' in shown['evidence']
    assert 'OneSided' not in shown['evidence']


def test_equal_bilateral_deltas_with_counterexample_have_no_unique_winner(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.100, work=[(1.003, 1.033, 'layout'), (1.035, 1.065, 'draw')]),
        dict(duration=.060, work=[(1.003, 1.008, 'layout'), (1.010, 1.015, 'draw'),
                                 (1.020, 1.030, 'Offset')]))
    investigation = finding['comparison']['investigation']
    assert investigation['causes'] == []
    assert investigation['status'] == 'unexplained'


def test_confirmed_sleep_increment_needs_both_monitor_witnesses(tmp_path):
    lock = 'monitor contention with owner Worker (200) at void App.work()(App.java:4) waiters=0 blocking from App.read()'
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.004, 1.055, lock)],
             switches=[(1.005, 100, 200, 'S', 120), (1.055, 200, 100, 'S', 120)]),
        dict(duration=.04, work=[(1.004, 1.015, lock)],
             switches=[(1.005, 100, 200, 'S', 120), (1.015, 200, 100, 'S', 120)]))
    investigation = finding['comparison']['investigation']
    cause, = investigation['causes']
    assert cause['measurement_basis'] == 'impact_ns'
    assert cause['wait_detail']['lock_kind'] == 'java_monitor'
    assert cause['contribution_delta_ns'] == 40000000
    assert cause['baseline_absence_policy'] == 'bilateral_measurement_required'


def test_sleep_from_idle_wakeup_can_replay_for_frame_difference(tmp_path):
    _, finding = pair(tmp_path,
        dict(duration=.08, switches=[(1.005, 100, 0, 'S', 120), (1.035, 0, 100, 'R', 120)]),
        dict(duration=.04, switches=[(1.005, 100, 0, 'S', 120), (1.015, 0, 100, 'R', 120)]))
    comparison = finding['comparison']
    assert comparison['frame_match']['status'] == 'baseline_normal'
    assert comparison['investigation']['status'] in ('partial', 'unexplained')


def test_sleep_compares_java_lock_waits(tmp_path):
    lock = 'monitor contention with owner Worker (200) at void App.work()(App.java:4) waiters=0 blocking from App.read()'
    _, finding = pair(tmp_path,
        dict(duration=.08, work=[(1.004, 1.035, lock)],
             switches=[(1.005, 100, 200, 'S', 120), (1.035, 200, 100, 'S', 120)]),
        dict(duration=.04, work=[(1.004, 1.015, lock)],
             switches=[(1.005, 100, 200, 'S', 120), (1.015, 200, 100, 'S', 120)]))
    cause = next(c for c in finding['comparison']['investigation']['local_observations'] if c['state'] == 'sleep')
    assert cause['mechanism'] == 'lock_contention'
    assert cause['baseline_contribution_ns'] == 10000000
    assert cause['contribution_delta_ns'] == 20000000
