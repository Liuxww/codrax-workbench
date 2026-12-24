from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import operation_evidence, operation_ledger, operation_radar


def test_operation_sleep_root_requires_exact_native_direct_dependency():
    from perfsage.vnext.operation_sleep import _project

    wake = dict(start_ns=10, end_ns=40, waker_tid=9)
    segment = dict(start_ns=10, end_ns=40, contribution_ns=30)
    blocker = dict(direct=True, thread_id=9, thread_name='worker', segment_contributions=[segment])
    detail = dict(blocker_thread_id=9, observed_dependency_contribution_ns=30,
                  root_cause=dict(status='supported', mechanism='cpu_supply'))
    result = dict(sleep_investigation=dict(blocker_ranking=[blocker]),
                  primary_conclusion=dict(sleep_detail=detail))
    measured = _project(result, wake)
    assert measured['status'] == 'root_verified' and measured['mechanism'] == 'cpu_supply'
    assert _project(result, dict(wake, end_ns=41))['status'] == 'dependency_unresolved'
    detail['observed_dependency_contribution_ns'] = 45
    assert _project(result, wake)['status'] == 'blocker_verified'


def test_saved_operation_evidence_uses_independent_executions_without_trace(tmp_path):
    operation = dict(operation_id='operation', test_scene_name='case', atom_scene_operation='op')
    sources = {}
    scopes = []
    rows = {}
    for side, values in (('target', (31, 39, 90)), ('baseline', (10, 20, 25))):
        for i, duration in enumerate(values):
            identity = f'{side}{i}'
            sources[identity] = dict(source_id=identity, side=side, platform='aosp',
                test_case_execution_id=str(i), path=str(Path('absent') / identity))
            scopes.append(dict(source_id=identity, side=side, test_case_execution_id=str(i),
                test_case_name='case', operation_name='op', time_domain='trace',
                start_us=0, end_us=100_000))
            rows[identity] = dict(observation_id=identity, source_id=identity, side=side,
                metric_kind='jank', start_ns=0, end_ns=duration * 1_000_000, thread_id=1,
                frame_metrics=dict(scheduler_accounting='main_thread_time',
                    scheduler_threads=[dict(role='main', thread_id=1, available=True, metrics=[
                        dict(name=state, value=duration if state == 'running' else 0, unit='ms')
                        for state in ('running', 'runnable', 'sleep', 'd')])]))
    plan = SimpleNamespace(sources=sources, operation_scopes=scopes, rows=rows)
    context = SimpleNamespace(manifest=dict(config={}), run=tmp_path)
    result = operation_evidence.compare(context, plan, operation, lambda: None)
    cohort = result['cohorts'][0]
    assert cohort['execution_counts'] == {'target': 3, 'baseline': 3}
    assert result['trace_queries'] == 0
    assert {v['metric']: v['delta_ns'] for v in cohort['conclusions']} == {
        'frame_ns': 19_000_000, 'running_ns': 19_000_000}
    assert [v['source_id'] for v in cohort['evidence']] == ['target1', 'baseline1']
    html = operation_evidence.render(result, operation)
    lead, details = html.split('<details>', 1)
    assert ('<ol><li><strong>在线程上实际执行的时间比基线更长，'
            '已核实 1 个丢帧样本出现该差异，额外耗时 19.00 ms。') in lead
    assert '筛查指标为异常帧耗时' in details
    assert 'TID' not in lead and 'TID 1' in details
    report = operation_evidence.render(result, dict(operation, target_count=7,
        baseline_count=4, count_comparison_available=True))
    assert report.index('丢帧比基线多 3 帧') < report.index('实际执行的时间')


def test_operation_window_does_not_turn_missing_baseline_frames_into_zero(tmp_path):
    operation = dict(operation_id='operation', test_scene_name='case', atom_scene_operation='op')
    sources = {side: dict(source_id=side, side=side, platform='harmony',
                          test_case_execution_id='run') for side in ('target', 'baseline')}
    scopes = [dict(source_id=side, side=side, test_case_execution_id='run', test_case_name='case',
        operation_name='op', time_domain='trace', start_us=1, end_us=end)
        for side, end in (('target', 200_001), ('baseline', 100_001))]
    rows = {'t': dict(observation_id='t', source_id='target', side='target', metric_kind='jank',
                      start_ns=1_000, end_ns=101_000, thread_id=1)}
    plan = SimpleNamespace(sources=sources, operation_scopes=scopes, rows=rows)
    context = SimpleNamespace(manifest=dict(config={}), run=tmp_path)
    result = operation_evidence.compare(context, plan, operation, lambda: None)
    cohort = result['cohorts'][0]
    assert result['trace_queries'] == 0
    assert cohort['status'] == 'insufficient_evidence'
    assert [v['metric'] for v in cohort['conclusions']] == ['operation_ns']


def test_native_bounded_evidence_counts_nested_running_once(tmp_path):
    from test_native_parallel_1_sources_scopes import _config

    source = tmp_path / 'nested.ftrace'
    source.write_text(
        'app-100 (100) [000] .... 0.999: sched_switch: prev_comm=idle prev_pid=0 '
        'prev_prio=120 prev_state=R ==> next_comm=app next_pid=100 next_prio=120\n'
        'app-100 (100) [000] .... 1.000: tracing_mark_write: B|100|Choreographer#doFrame 1\n'
        'app-100 (100) [000] .... 1.002: tracing_mark_write: B|100|measure\n'
        'app-100 (100) [000] .... 1.006: tracing_mark_write: E|100\n'
        'app-100 (100) [000] .... 1.010: tracing_mark_write: E|100\n'
        'app-100 (100) [000] .... 1.011: sched_switch: prev_comm=app prev_pid=100 '
        'prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
        encoding='utf-8')
    result = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s', path=str(source), platform='aosp', format='text_ftrace', side='target'),
        configuration=_config(), thread_id=100, start_ns=1_000_000_000, end_ns=1_010_000_000,
        operation_context_only=True, operation_evidence=True))
    assert result['operation_scheduler']['running_ns'] == 10_000_000
    assert {row['name']: row['running_ns'] for row in result['operation_state_slices']} == {
        'Choreographer#doFrame 1': 6_000_000, 'measure': 4_000_000}
    window = dict(id='reference',frame_platform=1,thread_id=100,start_ns=1_002_000_000,end_ns=1_006_000_000)
    batch = native_unit.execute(dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='s',path=str(source),platform='aosp',format='text_ftrace',side='target'),
        configuration=_config(),thread_id=0,catalogue_application='app',
        start_ns=1_000_000_000,end_ns=1_010_000_000,exhaustive_operation=True,
        operation_frame_requests=[],operation_reference_windows=[window]))
    measured = operation_radar.window_measurement(window,batch['reference_windows'][0])
    assert measured['running_ns']==4_000_000
    assert {row['name'] for row in measured['slices']}=={'measure'}

    from perfsage.vnext.operation_resources import observe_target_frame
    from perfsage.vnext.summary_sources import SummarySourceInputs

    inputs=SummarySourceInputs(tmp_path,dict(config=_config(),sources=[
        dict(source_id='s',path=str(source),platform='aosp',format='text_ftrace',side='target',status='observed')]))
    observed=observe_target_frame(inputs,'app',dict(observation_id='f1',source_id='s',
        thread_id=100,start_ns=1_000_000_000,end_ns=1_010_000_000),lambda:None)
    assert observed['observation_id']=='f1'
    assert observed['scheduler']['running_ns']==observed['scheduler']['covered_ns']==10_000_000


def test_radar_candidate_distinguishes_observed_zero_from_missing_baseline():
    missing = dict(source_id='missing', side='baseline', observed=0, jank=0)
    normal = dict(source_id='baseline', side='baseline', observed=80, jank=0)
    target = dict(source_id='target', side='target', observed=70, jank=3)
    assert operation_radar.candidates([missing, target]) == []
    assert operation_radar.candidates([missing, normal, target]) == [
        dict(source_id='target', observed=70, jank=3, baseline_median_rate=0.0,
             baseline_observations=1)]


def test_operation_detector_preserves_native_threshold_and_queries_frame_stages(tmp_path):
    from test_native_parallel_1_sources_scopes import _config

    trace = tmp_path / 'radar.ftrace'
    trace.write_text(''.join(f'{task} [000] .... {time:.6f}: {event}\n' for task, time, event in [
        ('app-100 (100)', 1.000, 'tracing_mark_write: B|100|Choreographer#doFrame 39'),
        ('app-100 (100)', 1.001, 'tracing_mark_write: E|100'),
        ('app-100 (100)', 1.010, 'tracing_mark_write: B|100|Choreographer#doFrame 40'),
        ('app-100 (100)', 1.011, 'tracing_mark_write: B|100|jank_event_sync: jank_frames=6'),
        ('app-100 (100)', 1.012, 'tracing_mark_write: E|100'),
        ('app-100 (100)', 1.013, 'tracing_mark_write: E|100'),
        ('app-100 (100)', 1.015, 'tracing_mark_write: B|100|Choreographer#onVsync 41'),
        ('app-100 (100)', 1.016, 'tracing_mark_write: E|100'),
        ('app-100 (100)', 1.020, 'tracing_mark_write: B|100|Choreographer#doFrame 41'),
        ('app-100 (100)', 1.021, 'tracing_mark_write: B|100|jank_event_sync: jank_frames=7'),
        ('app-100 (100)', 1.022, 'tracing_mark_write: E|100'),
        ('RenderThread-110 (100)', 1.023, 'tracing_mark_write: B|100|DrawFrame 41'),
        ('app-100 (100)', 1.024, 'tracing_mark_write: E|100'),
        ('RenderThread-110 (100)', 1.027, 'tracing_mark_write: E|100'),
    ]).replace('app-100', 'com.app-100'), encoding='utf-8')
    request = dict(schema='native-summary-frame-scan-request/1', catalogue_application='com.app',
        source=dict(source_id='one', path=str(trace), platform='aosp', format='text_ftrace', side='target'),
        configuration=_config('jank_event_sync'), thread_id=0, start_ns=1_000_000_000, end_ns=1_030_000_000)
    ordinary = native_unit.execute(request)['sequences'][0]
    assert 'detector_rows' not in ordinary and 'investigations' not in ordinary
    summary = native_unit.execute(dict(request, exhaustive_operation=True))['sequences'][0]
    assert ordinary['frames'] == summary['frames']
    normal, anomaly = summary['detector_rows']
    assert (normal['frame_id'], normal['value'], normal['threshold'], normal['anomalous']) == (40, 6, 6, False)
    assert (anomaly['frame_id'], anomaly['value'], anomaly['anomalous']) == (41, 7, True)
    observation = summary['investigations'][0]
    checks = operation_ledger.trace_record(observation)['checks']
    assert checks['per_connection_vsync_delivery'] == 'partial'
    assert observation['investigation_checks']['render_submission_and_presentation']['render_tasks'][0]['thread_name'] == 'RenderThread'
    assert checks['upstream_wait_cause'] == 'missing'
    pair = dict(observation_id='matched', target=anomaly, baseline=normal)
    result = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        threshold_pairs=[pair, dict(pair, baseline=dict(normal, threshold=8))]))
    assert result['crossings'] == [dict(pair, adjacent_count_crossing=True)]


@pytest.mark.parametrize('instant', [False, True])
def test_harmony_summary_links_vsync_by_connection_and_payload(tmp_path, instant):
    from test_native_parallel_1_sources_scopes import _config

    trace = tmp_path / 'harmony.ftrace'
    trace.write_text(
        'rs-90 (90) [000] .... 1.009: tracing_mark_write: B|90|H:SendVsyncTo conn: WM_other, now:10101, refreshRate:60\n'
        'rs-90 (90) [000] .... 1.010: tracing_mark_write: E|90\n'
        f'rs-90 (90) [000] .... 1.011: tracing_mark_write: {"C" if instant else "B"}|90|H:SendVsyncTo conn: WM_app, now:10101, refreshRate:60\n'
        + ('' if instant else 'rs-90 (90) [000] .... 1.012: tracing_mark_write: E|90\n') +
        'app-100 (100) [000] .... 1.015: tracing_mark_write: B|100|H:ReceiveVsync name:WM_app dataCount: 24bytes now:10101 vsyncId:4, fd:17\n'
        'app-100 (100) [000] .... 1.016: tracing_mark_write: B|100|H:JANK_FRAME_UNFILTERED: filterType=0,skipppedFrameTime=130(ms)\n'
        'app-100 (100) [000] .... 1.017: tracing_mark_write: E|100\n'
        'app-100 (100) [000] .... 1.020: tracing_mark_write: E|100\n',
        encoding='utf-8')
    request = dict(schema='native-summary-frame-scan-request/1', catalogue_application='app',
        source=dict(source_id='one', path=str(trace), platform='openharmony', format='text_ftrace', side='target',
                    _summary_shared_store=1),
        configuration=_config('jank_event_sync'), thread_id=0, start_ns=1_000_000_000,
        end_ns=1_030_000_000, exhaustive_operation=True)
    with native_unit.summary_fact_cache(tmp_path) as query:
        result = query(request, cancelled=lambda:False)
        assert query(request, cancelled=lambda:False) == result
    observation = result['sequences'][0]['investigations'][0]
    check = observation['investigation_checks']['per_connection_vsync_delivery']
    assert check['status'] == 'observed'
    assert check['connection_name'] == 'WM_app'
    assert check['dispatch_call_to_receive_ns'] == 4_000_000


def test_native_selects_same_offset_references_without_promoting_them_to_pairs():
    def capture(identity, side, start, samples, platform=1):
        return dict(source_id=identity,side=side,execution_id=identity,thread_id=1,
                    frame_platform=platform,start_ns=start,end_ns=start+1000,
                    frames=[[index,start+at,start+at+10,state,start+previous,-1,platform]
                            for index,(at,state,previous) in enumerate(samples)])
    target = capture('target','target',100,[(0,0,-1),(350,1,0)])
    quiet = capture('quiet','baseline',1000,[(0,0,-1),(100,0,0),(200,0,100)])
    typical = capture('typical','baseline',2000,[(0,0,-1),(150,0,0),(300,0,150)])
    jank = capture('jank','baseline',3000,[(0,1,-1),(150,0,0),(300,0,150)])
    other_platform = capture('oh','baseline',4000,[(0,0,-1),(50,0,0)],platform=0)
    result = operation_radar.phase_references([target,quiet,typical,jank,other_platform])
    assert len(result)==1
    reference = result[0]
    assert reference['reference_count']==2 and reference['drawing_gap_ns']==350
    assert reference['baseline_gap_ns']==150 and reference['baseline']['source_id']=='typical'
    assert reference['target']['start_ns']==100 and reference['target']['end_ns']==460
    assert reference['baseline']['start_ns']==2000 and reference['baseline']['end_ns']==2360


def test_operation_summary_keeps_phase_investigation_when_agent_appends_conclusions():
    marker = 'Lexample/SharedRecordClass;'
    records = [
        dict(observation_id=f'class-{i}', target_class_ns=value, baseline_class_ns=100_000,
             baseline_unmeasured_ns=2_000_000, pre_frame_classes=[dict(name=marker, running_ns=300_000)],
             callback_to_frame_ns=100_000, drawing_gap_ns=140_000_000, baseline_gap_ns=20_000_000,
             has_state_increase=1,has_named_increase=0)
        for i, value in enumerate((22_000_000, 23_000_000))
    ]
    records.append(dict(records[0],observation_id='unresolved',target_class_ns=100_000,
                        drawing_gap_ns=170_000_000))
    records.append(dict(records[-1],observation_id='known',has_named_increase=1))
    records.append(dict(records[-1],observation_id='overlapping-state',has_named_increase=0,
                        has_state_increase=0))
    phase = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                     phase_observations=records))
    assert [item['lower_increase_ns'] for item in phase['class_work_increase']]==[19_900_000,20_900_000]
    assert [item['observation_id'] for item in phase['unresolved_before_callback']]==['unresolved']
    points = [dict(name=f'point-{i}',running_ns=10_000) for i in range(4)]
    points.append(dict(name='transact[6/1]',running_ns=1_000))
    rows = [dict(observation_id=record['observation_id'], execution_id='execution', frame_id=i,
                 status='investigation_incomplete', side='target', count=1,
                 trace=dict(before_frame=dict(operation_state_slices=points))) for i,record in enumerate(records)]
    packet = dict(frames=rows,trace_reads=1,reconciliation=operation_ledger.reconciliation(rows),
                  test=dict(status='insufficient_comparable_executions'),phase_investigation=phase)
    summary, details = operation_ledger.render_sections(packet,operation=dict(target_count=4,baseline_count=0))
    assert '绘帧前 ART 类相关 CPU 时间增加' in summary and '19.90–20.90 ms' in summary
    assert 'Trace 信息不足以核实回调前的原因' in summary
    assert '>差异统计</h3>' in details and 'class="root-cause-table"' in details
    assert '<th scope="col">基线参照</th>' in details
    assert '每帧至少多 19.90–20.90 ms' in details
    assert '绘帧间隔与 VSync 回调' in details and '<summary>查看证据</summary>' in details
    assert '查看 Trace 原始证据' not in details and 'transact[6/1]' not in details
    revised = operation_ledger.revise_summary(summary,[dict(status='succeeded',answer_markdown='## 结论\n追加核实的事实')])
    assert revised.replace('<li>追加核实的事实</li>', '<!-- operation-agent-conclusions -->')==summary


def test_operation_ledger_reuses_verified_saved_causes_without_source_access(tmp_path, monkeypatch):
    source = dict(source_id='saved', side='target', test_case_execution_id='execution')
    row = dict(observation_id='frame', source_id='saved', side='target', metric_kind='jank',
               thread_id=123, start_ns=100, end_ns=300, comparison=dict(matched=True),
               conclusions=[dict(causal_claim=True, impact_admission='admitted', root_cause_id='lock',
                                 evidence=['recorded lock'], impact_duration_ns=200,
                                 measurement_scope=dict(source_id='saved', thread_id=123,
                                                        start_ns=100, end_ns=300, unknown_ns=0))])
    context = SimpleNamespace(run=tmp_path, manifest=dict(sources=[source], config={}))
    plan = SimpleNamespace(sources={'saved': source}, rows={'frame': row}, operation_scopes=[])
    operation = dict(test_scene_name='case', atom_scene_operation='operation', target_count=1, baseline_count=0)
    monkeypatch.setattr(operation_ledger, 'investigate_capture',
                        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError('unexpected Trace read')))
    result = operation_ledger.build(context, plan, operation, lambda: None)
    assert result['trace_reads'] == 0
    assert result['frames'][0]['status'] == 'reused_verified'
    assert result['reconciliation']['balances']


def test_operation_ledger_distinguishes_lock_measurement_from_remaining_delay():
    result = operation_ledger.trace_record(dict(frame_platform=1, has_predecessor=True,
        on_vsync_ns=10, on_vsync_to_frame_ns=90, after_on_vsync=dict(operation_state_slices=[
            dict(name='monitor contention with owner worker (99)', sleep_ns=12, start_ns=11, end_ns=30)])))
    assert result['status'] == 'partially_explained'
    assert result['verified_lock_waits'][0]['exclusive_sleep_ns'] == 12
    assert result['unattributed_post_callback_ns'] == 78
    assert result['checks']['upstream_wait_cause'] == 'not_queried'


def test_operation_ledger_projects_art_locks_from_older_trace_receipts():
    marker = dict(name='Lock contention on InternTable lock (owner tid: 2419)',
                  sleep_ns=5_000_000, start_ns=100, end_ns=5_100_000)
    rows = [dict(observation_id=side, side=side, status='investigation_incomplete',
                 execution_id=side, frame_id=123, count=1, trace=dict(frame_platform=1,
                     after_on_vsync=dict(operation_state_slices=[dict(marker, sleep_ns=duration)])))
            for side, duration in (('target', 5_000_000), ('baseline', 2_000_000))]
    rows[0]['trace']['in_frame']=dict(operation_state_slices=[
        dict(marker,start_ns=7_000_000,end_ns=10_000_000,sleep_ns=3_000_000),
        dict(marker,name='Lock contention on ClassLinker dex lock (owner tid: 7)',
             start_ns=10_000_000,end_ns=10_010_000,sleep_ns=10_000)])
    packet = dict(frames=rows, trace_reads=2, reconciliation=operation_ledger.reconciliation(rows),
                  test=dict(status='insufficient_comparable_executions'))
    header = dict(test_scene_name='场景名称', atom_scene_operation='重复操作名')
    summary, details = operation_ledger.render_sections(packet, operation=header)
    assert summary.count('ART InternTable锁竞争')==1
    assert '目标 1 帧，独占等待 8.00 ms，基线 1 帧，独占等待 2.00 ms' in summary
    assert '8.00 ms 的锁等待' in summary and '持锁方名称和源码位置待确认' in summary
    assert 'VSync 123' not in summary and '2419' not in summary
    assert 'ClassLinker dex' not in summary
    assert '重复操作名' not in summary
    assert '比基线多' not in summary
    assert 'ART InternTable锁竞争' in details
    record = operation_ledger.trace_record(rows[0]['trace'])
    assert record['status'] == 'partially_explained'
    assert 'ClassLinker dex' in record['in_frame']['operation_state_slices'][1]['name']


def test_operation_summary_picks_two_longest_target_lock_frames():
    rows = [dict(observation_id=str(vsync), side=side, status='partially_explained',
                 execution_id='run', frame_id=vsync, count=1, trace=dict(supplemental_lock_waits=[
                     dict(phase='in_frame', title='ART InternTable锁竞争', call='InternTable',
                          owner_name=f'worker-{vsync}', owner_tid=1000+vsync,
                          owner_location='void example.Owner.run()(Owner.java:42)',
                          exclusive_sleep_ns=ms*1_000_000)]))
            for side, vsync, ms in (('target', 4, 4), ('target', 5, 7), ('target', 6, 6), ('baseline', 9, 9))]
    packet = dict(frames=rows, trace_reads=4, reconciliation=operation_ledger.reconciliation(rows),
                  test=dict(status='insufficient_comparable_executions'))
    summary, _ = operation_ledger.render_sections(packet)
    assert '等待持锁线程 worker-5 7.00 ms（持锁位置 <code>Owner.java:42</code>）' in summary
    assert '等待持锁线程 worker-6 6.00 ms（持锁位置 <code>Owner.java:42</code>）' in summary
    assert all(label not in summary for label in ('VSync','worker-4','worker-9','1005','1006'))


def test_operation_ledger_preserves_verified_dual_side_evidence():
    row = dict(side='target', comparison=dict(matched=True),
               baseline=dict(source_id='baseline', observation_id='normal'),
               difference_results=[dict(causal_claim=True, impact_admission='admitted',
                   root_cause='类锁竞争', evidence=['target-call', 'baseline-call'],
                   target_contribution_ns=120, baseline_contribution_ns=20, contribution_delta_ns=100)])
    sources = {'baseline': dict(side='baseline')}
    causes = operation_ledger.verified_saved_differences(row, sources)
    assert causes[0]['baseline_observation_id'] == 'normal'
    assert causes[0]['contribution_delta_ns'] == 100
    row['comparison'] = dict(matched=False, reference_only=True)
    assert operation_ledger.verified_saved_differences(row, sources) == causes
    row['comparison'] = dict(matched=False)
    assert operation_ledger.verified_saved_differences(row, sources) == []


def test_operation_ledger_reports_different_functions_in_separate_conclusions():
    frames = [dict(observation_id=f'frame-{i}', side='target', status='reused_verified',
                   execution_id='execution', frame_id=i, count=1,
                   paired_causes=[dict(root_cause_id='function_load', root_cause='主线程高负载',
                                       function=name, contribution_delta_ns=delta)])
              for i, (name, delta) in enumerate((('traversal', 8_000_000),
                                                ('traversal', 6_000_000), ('classLoad', 4_000_000)))]
    packet = dict(frames=frames, trace_reads=0, reconciliation=operation_ledger.reconciliation(frames),
                  test=dict(status='insufficient_comparable_executions'))
    lead = operation_ledger.render(packet).split('<details>',1)[0]
    assert '主线程高负载（traversal）</strong>，比基线多 6.00–8.00 ms，涉及 2 个' in lead
    assert '主线程高负载（classLoad）</strong>，比基线多 4.00 ms，涉及 1 个' in lead


def test_operation_ledger_retains_original_marker_names():
    points = [dict(name='Lcom/example/RecordSticker;', running_ns=1200000, art_class_descriptor=True),
              dict(name='unknown<marker>', running_ns=3000000)]
    record = operation_ledger.trace_record(dict(before_frame=dict(operation_state_slices=points)))
    assert record['before_frame']['operation_state_slices'] == points


def test_operation_ledger_is_gated_to_investigating_summary(tmp_path, monkeypatch):
    from perfsage.vnext import operation_agent_summary as summary, operation_execution_flow, operation_resources, summary_framewise
    from perfsage.vnext.contracts import stable_id

    operation = dict(app_name='app', test_scene_name='case', atom_scene_operation='operation',
                     target_count=1, baseline_count=0, frame_count_delta=1,
                     operation_id=stable_id('operation', ('app', 'case', 'operation')))
    paths = {operation['operation_id']: (tmp_path/'input.jsonl', 1)}
    result = dict(overview=dict(operation_comparison=dict(rows=[operation])))
    inputs = []
    def plan(*args):
        inputs.append(args[3])
        return SimpleNamespace(use_native_matching=lambda **kwargs: None, rows={}, targets=[], operation=operation)
    monkeypatch.setattr(summary_framewise, 'FramewisePlan', plan)
    monkeypatch.setattr(summary_framewise, 'render_operation_statistics',
                        lambda *args: dict(html='<table></table>', comparison_coverage={}, retained_statistics=[]))
    monkeypatch.setattr(operation_evidence, 'compare', lambda *args, **kwargs: dict(status='available'))
    calls = []
    def build(*args):
        calls.append(True)
        return dict(schema=operation_ledger.SCHEMA, frames=[], trace_reads=0,
                    reconciliation=operation_ledger.reconciliation([]),
                    test=dict(status='insufficient_comparable_executions'))
    monkeypatch.setattr(operation_ledger, 'build', build)
    flow = dict(executions=[], windows={'trace': (1, 2)}, stages=[{'index':0}])
    resource_calls = []
    def collect(inputs, plan, saved_flow, check, *, include_frame_evidence):
        assert not include_frame_evidence
        resource_calls.append(saved_flow['stages'])
        return dict(stages=[dict(execution_id='r',index=0,
            families={name:dict(target=None, baseline=None, shared_metrics=[])
                      for name in ('system_cpu','application_cpu')})])
    monkeypatch.setattr(operation_resources, 'collect', collect)
    monkeypatch.setattr(operation_execution_flow, 'review_execution_flow', lambda *args, **kwargs: flow)
    monkeypatch.setattr(operation_execution_flow, 'limit_to_comparable_flow', lambda plan, flow: plan)
    context = SimpleNamespace(run=tmp_path, manifest=dict(sources=[],config={}))
    summary._attach_statistics(context, result, [operation], paths, lambda: None)
    assert calls == [] and resource_calls == []
    enriched = summary._attach_statistics(context, result, [operation], paths, lambda: None,
                                          investigate=True, allow_trace=False)
    evidence = enriched['overview']['operation_comparison']['rows'][0]['operation_evidence']
    assert calls == [True]
    assert resource_calls == [flow['stages']] and '系统资源与运行背景' in evidence['details_html']
    assert evidence['resources'] and 'resource_ledger' not in evidence
    assert not list(tmp_path.rglob('operation-resource-evidence.json'))
    assert evidence['status']=='available' and 'html' not in evidence
    assert '查看双侧对照' not in evidence['details_html']
    assert inputs[-1] == paths[operation['operation_id']][0]
    assert (tmp_path/evidence['ledger']['path']).is_file()
    flow['windows'] = {}
    flow['executions'] = [dict(execution_id='r1', status='unknown', reason='operation_trace_coverage',
                              counts=dict(target=1, baseline=0), source_ids=dict(target=[], baseline=[]))]
    groups = [dict(title='I/O 阻塞', statistics=dict(target_frames=1,
                   baseline_comparison=dict(target_frames=None)))]
    monkeypatch.setattr(summary_framewise, 'render_operation_statistics',
                        lambda *args: dict(html='<table></table>', comparison_coverage={}, retained_statistics=groups))
    stopped = summary._attach_statistics(context, result, [operation], paths, lambda: None,
                                         investigate=True, allow_trace=False)
    evidence = stopped['overview']['operation_comparison']['rows'][0]['operation_evidence']
    assert calls == [True] and resource_calls == [flow['stages']]
    html = evidence['summary_html']
    assert 'ledger' not in evidence and '缺少对应的阶段耗时' in html
    assert '操作窗口或 Trace 覆盖未核实' in html
    assert '已保存的丢帧记录中，目标 1 帧' in html
    assert '目标侧观测到I/O 阻塞（1 帧）' in html
    assert '基线 0 帧' not in html and '基线侧观测到' not in html


def test_no_comparable_window_keeps_capture_reason_and_moves_routine_checks_to_detail():
    from perfsage.vnext.operation_ledger import render_sections

    execution = dict(execution_id='test-1', status='unverified', reason='operation_trace_coverage',
        counts=dict(target=2, baseline=0), source_ids=dict(target=['t'], baseline=['b']),
        coverage_gaps=dict(baseline={'b':'operation_outside_trace'}),
        duration_comparison=dict(target_ns=100, baseline_ns=100, delta_ns=0, suspected=False),
        behavior=dict(captures=[dict(side=side, applications=[]) for side in ('target','baseline')],
                      application_difference=False, order_difference=False, event_differences=[]))
    group = dict(title='CPU 供给不足', statistics=dict(target_frames=1))
    summary, details = render_sections(operation=dict(target_count=2), preanalysis_statistics=[group],
                                      execution_flow=dict(executions=[execution], windows={}))
    assert '目标侧观测到CPU 供给不足（1 帧）' in summary
    assert '基线侧操作窗口在 Trace 覆盖范围之外' in summary
    assert '缺少对应的阶段耗时' in summary
    assert '无法判断哪些丢帧由版本变化引起' not in summary
    assert '缺少已核实可比阶段' not in summary
    assert 'test-1' in details
    for text in ('实际运行的应用待核实', '未发现明显操作时长差异'):
        assert text not in summary and text in details


def test_one_frame_summary_groups_root_records_and_repeated_execution_caveats():
    windows = {'t': (10,20), 'b': (110,120)}
    complete = dict(execution_id='shared', status='comparable', complete=True,
                    counts=dict(target=1,baseline=0), comparable_counts=dict(target=1,baseline=0),
                    source_ids=dict(target=['t'],baseline=['b']), operation_windows=windows,
                    observed_windows=windows)
    rows = [complete]
    for identity in ('run-1', 'run-2'):
        source = identity+'-target'
        rows.append(dict(execution_id=identity, counts=dict(target=0,baseline=0),
                         status='unverified', reason='operation_trace_coverage',
                         source_ids=dict(target=[source],baseline=[]),
                         coverage_gaps=dict(target={source:'operation_outside_trace'}),
                         duration_comparison=dict(target_ns=100,baseline_ns=100,delta_ns=0,suspected=False)))
    groups = [dict(title=name, statistics=dict(target_frames=1, target_ns=ns,
                   baseline_comparison=dict(target_frames=0,frame_delta=1,root_facts_complete=True)))
              for name, ns in [('优先级反转',3_000_000),('高负载',2_000_000)]]
    summary, details = operation_ledger.render_sections(operation=dict(target_count=1, baseline_count=0,
        count_comparison_available=True), preanalysis_statistics=groups, coverage=dict(common_executions=1),
        execution_flow=dict(executions=rows, windows=windows))
    assert '优先级反转（3.00 ms）' in summary and '高负载（2.00 ms）' in summary
    coverage_note = '2 组执行对照的计时或采集覆盖不完整'
    assert summary.count(coverage_note) == 1
    assert summary.index('同时记录到') < summary.index(coverage_note)
    assert '两侧实际运行的应用不同' not in summary + details
    assert '暂无补查回执' not in summary and '暂无能单独列出' not in summary
    for text in ('run-1','run-2','未发现明显操作时长差异','操作窗口在 Trace 覆盖范围之外'):
        assert text not in summary and text in details


def test_operation_summary_distinguishes_counts_mechanism_and_missing_evidence():
    operation = dict(target_count=7, baseline_count=3, count_comparison_available=True)
    groups = [dict(title='IO 阻塞', root_cause_id='io_blocking', statistics=dict(target_frames=2, target_ns=12_000_000,
                  baseline_comparison=dict(target_frames=1, target_ns=4_000_000, frame_delta=1,
                                           root_facts_complete=True)))]
    paired = dict(root_cause='锁等待', root_cause_id='lock_contention', baseline_source_id='baseline-trace',
                  baseline_observation_id='baseline-frame', target_contribution_ns=4_000_000,
                  baseline_contribution_ns=2_000_000, contribution_delta_ns=2_000_000)
    frames = [dict(side='target', observation_id='target-frame', normal_to_jank_ms=2.5, paired_causes=[paired])]
    coverage = dict(excluded_test_execution_frames=3, target_only_frames=2,
                    baseline_only_frames=1, comparable_frame_count_delta=3, common_executions=1)
    summary, details = operation_ledger.render_sections(operation=operation, preanalysis_statistics=groups,
                                                       saved_frames=frames, coverage=coverage)
    assert 'IO 阻塞</strong>，记录到该原因的丢帧比基线多 1 帧' in summary
    assert '锁等待</strong>，比基线多 2.00 ms' in summary
    assert '帧时长变化 +2.50 ms。距判定阈值尚未核实' in summary
    assert '共有执行丢帧差 +3 帧' in summary
    assert '丢帧比基线多 4 帧（7 比 3）' in summary
    assert '多出 4 帧的净差' not in summary
    assert '临界帧跨线' not in summary
    assert '锁等待</th>' in details


def test_operation_summary_orders_findings_by_frame_delta_baseline_frames_and_impact_delta():
    groups = [dict(title=label, statistics=dict(target_frames=target, target_ns=target_ns,
                  baseline_comparison=dict(target_frames=baseline, target_ns=baseline_ns,
                                           frame_delta=target-baseline if baseline is not None else None)))
              for label,target,baseline,target_ns,baseline_ns in (
                  ('差异时长较小',3,1,30_000_000,28_000_000),
                  ('基线同类帧更多',3,2,50_000_000,1_000_000),
                  ('基线未核实',3,None,60_000_000,None),
                  ('同差值基线较少',2,0,1_000_000,0),
                  ('差异时长较大',3,1,20_000_000,10_000_000),
                  ('影响帧最多',4,3,10_000_000,9_000_000))]
    coverage = dict(excluded_test_execution_frames=27, target_only_frames=17,
                    baseline_only_frames=10, common_executions=0)
    summary,_ = operation_ledger.render_sections(preanalysis_statistics=groups,coverage=coverage)
    positions = [summary.index(label) for label in (
        '<li data-conclusion-kind="execution-variation"><strong>测试条件存在差异</strong>',
        '同差值基线较少','差异时长较大','差异时长较小','基线同类帧更多','影响帧最多','基线未核实')]
    assert positions == sorted(positions)
    assert '仅目标执行涉及 17 帧丢帧，仅基线执行涉及 10 帧。没有同执行对照。' in summary


def test_operation_summary_reports_coverage_without_crossing_or_variation_for_disjoint_executions():
    frames = [dict(observation_id='observation',side='target',status='investigation_incomplete',
                   execution_id='run',frame_id=5,count=1,trace=dict(checks=dict(upstream_wait_cause='not_queried')))]
    packet = dict(frames=frames,trace_reads=1,reconciliation=operation_ledger.reconciliation(frames),
                  test=dict(status='measured',method='independent_permutation',effect_frames_per_execution=1.4,
                            p_value=0.04,holm_p_value=0.119),strict_normal_pair_count=1)
    summary,coverage_detail = operation_ledger.render_sections(packet,operation=dict(target_count=1,baseline_count=0),
                                                 coverage=dict(common_executions=0))
    assert summary.count('data-conclusion-kind="root-increase"') == 1
    assert 'Trace 证据覆盖' in coverage_detail
    assert '临界帧跨线' not in summary and 'Holm' not in summary
    assert '尚未核查系统 VSync 投递、渲染提交与呈现、上游等待来源' in coverage_detail
    packet['samples'] = [dict(side=side, jank=count)
                         for side, counts in (('target', [5, 3, 3, 3, 3]), ('baseline', [2, 3, 1, 2, 2]))
                         for count in counts]
    executions = [dict(category=category, execution_label=label) for category,label in (
        ('target_only','missing<a>'), ('target_only','missing-b'), ('baseline_only','baseline-c'))]
    summary, detail = operation_ledger.render_sections(packet, operation=dict(target_count=17, baseline_count=10),
        coverage=dict(common_executions=0, target_only_frames=17, baseline_only_frames=10, executions=executions))
    assert summary.count('data-conclusion-kind="execution-variation"') == 1
    assert '基线缺少可对比的 2 次用例执行（<code>missing&lt;a&gt;</code>、<code>missing-b</code>）' in summary
    assert '涉及目标 17 帧丢帧。仅基线执行涉及 10 帧丢帧。' in summary
    assert 'baseline-c' not in summary
    assert 'Trace 证据覆盖' in detail and '临界帧跨线' not in summary
    assert '没有同执行对照' in summary


def test_operation_variation_pairs_only_shared_execution_ids(monkeypatch):
    import sys

    samples = [dict(side=side, execution_id=identity, jank=jank)
               for side, values in (('target', [('a', 5), ('b', 4), ('target-only', 99)]),
                                    ('baseline', [('b', 3), ('a', 2), ('baseline-only', 88)]))
               for identity, jank in values]

    def permutation_test(data, statistic, **options):
        assert data == ([5, 4], [2, 3])
        assert options['permutation_type'] == 'samples'
        return SimpleNamespace(statistic=statistic(*data), pvalue=0.5,
                               null_distribution=SimpleNamespace(size=4))

    monkeypatch.setitem(sys.modules, 'scipy.stats', SimpleNamespace(permutation_test=permutation_test))
    assert operation_ledger.test_executions(samples[2:3]+samples[-1:])['status']=='no_shared_executions'
    test = operation_ledger.test_executions(samples)
    assert test['effect_frames_per_execution']==2 and test['execution_counts']==dict(target=2,baseline=2)
    packet = dict(frames=[],trace_reads=0,reconciliation=operation_ledger.reconciliation([]),
                  samples=samples,test=test,strict_normal_pair_count=1)
    summary, detail = operation_ledger.render_sections(packet, operation=dict(target_count=108, baseline_count=93),
        coverage=dict(common_executions=2,target_only_frames=99,baseline_only_frames=88,comparable_frame_count_delta=4))
    assert '共有执行丢帧差 +4 帧' in summary and '2 对共有执行的等长窗口' in summary
    assert '1 对正常帧与丢帧已匹配' in detail and '双侧同口径的判定值未能核实' in detail


def test_saved_normal_to_jank_transition_requires_same_execution():
    row = dict(side='target', metric_kind='jank', source_id='target', observation_id='target-frame',
               comparison=dict(matched=True), frame_metrics=dict(frame_duration_ms=22.0),
               baseline=dict(source_id='baseline', frame_status='normal', frame_duration_ms=16.0))
    sources = dict(target=dict(side='target', test_case_execution_id='a'),
                   baseline=dict(side='baseline', test_case_execution_id='b'))
    plan = SimpleNamespace(rows={'target-frame': row}, sources=sources)
    assert not operation_ledger.saved_summary_frames(plan)
    sources['baseline']['test_case_execution_id'] = 'a'
    assert operation_ledger.saved_summary_frames(plan)[0]['normal_to_jank_ms'] == 6.0


def test_operation_summary_explains_renderthread_work_during_main_thread_wait():
    scheduler = dict(running_ns=72_993_000, runnable_ns=392_000, sleep_ns=2_270_000, blocked_ns=859_000)
    points = [dict(name='CircleOp', running_ns=11_525_000),
              dict(name='cache_hit', running_ns=9_760_000)]
    wake = dict(waiting_marker=dict(name='postAndWait'), waker_name='RenderThread',
                start_ns=1_000, end_ns=76_515_000, waker_scheduler=scheduler, waker_state_slices=points)
    trace = operation_ledger.trace_record(dict(investigation_checks=dict(
        upstream_wait_cause=dict(status='partial', edges=[wake]))))
    rows = [dict(observation_id='a', side='target', count=1, execution_id='target-run', frame_id=123,
                 status=trace['status'], trace=trace)]
    packet = dict(frames=rows, trace_reads=1, reconciliation=operation_ledger.reconciliation(rows),
                  test=dict(status='insufficient_comparable_executions'))
    summary, details = operation_ledger.render_sections(packet, operation=dict(target_count=1, baseline_count=0))
    assert '等待 76.51 ms，期间 RenderThread 占用 CPU 72.99 ms' in summary
    assert '<code>CircleOp</code> 11.53 ms' in summary and '<code>cache_hit</code> 9.76 ms' in summary
    assert '基线对应帧待核实' in summary and 'Trace 信息不足' in details
    assert '最长等待 76.51 ms' in details and '<code>CircleOp</code> 11.53 ms' in details
    alternate = dict(wake, end_ns=5_541_000, waker_scheduler=dict(scheduler, running_ns=5_490_000),
                     waker_state_slices=[dict(name='prepareTree', running_ns=3_190_000)])
    rows.append(dict(rows[0], observation_id='b', trace=operation_ledger.trace_record(dict(
        investigation_checks=dict(upstream_wait_cause=dict(status='partial', edges=[alternate]))))))
    packet['reconciliation'] = operation_ledger.reconciliation(rows)
    summary, _ = operation_ledger.render_sections(packet, operation=dict(target_count=2, baseline_count=0))
    assert summary.count('<strong>主线程等待 RenderThread（<code>postAndWait</code>）</strong>') == 1
    assert '涉及 2 个目标丢帧样本' in summary
    assert summary.index('76.51 ms') < summary.index('5.54 ms')
    assert '<code>CircleOp</code>' in summary and '<code>prepareTree</code>' in summary
    packet['phase_references'] = [dict(observation_id='reference-frame', target=dict(start_ns=1,end_ns=2),
        baseline=dict(start_ns=1,end_ns=2), target_execution='target',baseline_execution='baseline',
        drawing_gap_ns=1,baseline_gap_ns=1,evidence=dict(state=dict(metric='running_ns'),
            increases=[dict(name='postAndWait',min_delta_ns=1_500_000,target=dict(running_ns=2_000_000),
                            baseline=dict(running_ns=500_000))]))]
    summary, _ = operation_ledger.render_sections(packet, operation=dict(target_count=2, baseline_count=0))
    assert '<strong>主线程独占 CPU 时间增加（<code>postAndWait</code>）</strong>' in summary
    assert '与主线程 CPU 时间增加的样本是两组不同的帧' in summary


def test_operation_summary_selects_by_scope_and_keeps_suppressed_evidence():
    from perfsage.vnext.operation_conclusion_policy import Candidate, select_conclusions

    scenario = 'scenario-difference'
    parent = Candidate(scenario, 2, None, 100, '<li>outer</li>', role='slice',
                       frames=frozenset({'a', 'b'}), metric='running_ns',
                       windows={'a':(0, 100, 50), 'b':(0, 100, 50)}, impact_by_frame={'a':50, 'b':50})
    child = Candidate(scenario, 1, None, 10, '<li>inner</li>', role='slice', label='inner',
                      frames=frozenset({'a'}), metric='running_ns', windows={'a':(15, 25, 10)})
    separate = Candidate(scenario, 1, None, 12, '<li>separate</li>', role='slice', label='separate',
                         frames=frozenset({'a'}), metric='running_ns', windows={'a':(95, 120, 12)})
    gap = Candidate('unresolved', 1, None, None, '<li>gap</li>', role='callback_gap',
                    frames=frozenset({'c'}), impact_by_frame={'c':100})
    weak_wait = Candidate(scenario, 2, None, None, '<li>weak wait</li>', role='render_wait',
                          frames=frozenset({'a', 'c'}), impact_by_frame={'a':10, 'c':10})
    disjoint_wait = Candidate(scenario, 1, None, None, '<li>disjoint wait</li>', role='render_wait',
                              frames=frozenset({'d'}), impact_by_frame={'d':10})
    long_wait = Candidate(scenario, 1, None, None, '<li>long wait</li>', role='render_wait',
                          frames=frozenset({'a'}), impact_by_frame={'a':70})
    status = Candidate('unresolved', 0, None, None, '<li>trace limits</li>', role='status')
    top, details = select_conclusions([child, separate, weak_wait, disjoint_wait, parent, gap, long_wait, status])
    assert '<code>inner</code>' in top[0].html
    assert top[1:]==[separate, disjoint_wait, gap, long_wait]
    assert details==[child, weak_wait, status]


def test_operation_summary_uses_saved_io_file_counts_and_scope():
    from perfsage.vnext.summary_statistics import SavedStatistics
    from perfsage.vnext.version_summary import _summary_causes

    stats=SavedStatistics()
    for side in ('target','baseline'):
        cause=dict(root_cause_id='io_blocking',root_cause='I/O 阻塞',impact_duration_ns=24_000_000)
        if side=='target':
            cause['io_detail']=dict(file='/data/cache.bin',count=3,impact_duration_ns=21_000_000,estimated=True)
        row=dict(observation_id=side,source_id=side,side=side,metric_kind='jank',
                 thread_id=1,start_ns=1,end_ns=50_000_000,conclusions=_summary_causes([cause]))
        stats.add(row)
        if side=='target':
            stats.add(dict(row,observation_id='target-second',start_ns=51_000_000,end_ns=100_000_000))
    groups=stats.display_groups(list(stats.roots))
    summary,_=operation_ledger.render_sections(preanalysis_statistics=groups)
    assert 'I/O 阻塞</strong>，目标 2 帧，基线 1 帧' in summary
    assert '目标侧记录影响时长 48.00 ms，基线 24.00 ms' in summary
    assert '主要文件 <code>/data/cache.bin</code>（代表帧关联 I/O 3 次，估算文件影响时长 21.00 ms）' in summary
    assert '基线主要文件及 I/O 次数未记录' in summary
    assert '预分析' not in summary
