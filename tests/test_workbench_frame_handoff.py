import copy
import json
from pathlib import Path

import pytest

from perfsage.vnext.workbench_frame_handoff import bind_final_output, prepare_handoff


TARGET = dict(frame_id=4179, tid=56888, start_ns=2500620287000, end_ns=2500623095000)
CLUE = dict(frame_id=3503, tid=64884, start_ns=2673401530000, end_ns=2673402524000)
BASELINE = dict(frame_id=4201, tid=64884, start_ns=2675009888000, end_ns=2675011428000)
ORIGINAL = dict(start_ns=2500495095000, end_ns=2500623095000)


def test_native_wait_evidence_reaches_handoff_with_endpoints():
    from perfsage.vnext.version_summary import _frame
    timing = dict(start_ns=10, end_ns=80)
    proof = dict(mechanism='bufferqueue_wait', impact_ns=70, impact_kind='measured',
        evidence_level='same_queue_release_wakeup', mechanism_proven=True, resource_id='queue:200:7',
        start_evidence_ref='trace:L15', end_evidence_ref='trace:L52', contribution_id='same-wait',
        producer_wait_ranges=[timing])
    observation = dict(root_cause_id='bufferqueue_wait', investigation_detail=dict(
        thread_id=10, wait_ns=85, wait_intervals_ns=[[5, 90]], linked_producer_waits=[proof]))
    causes = [dict(root_cause='queue wait', root_cause_id='bufferqueue_wait',
        native_investigation_evidence=[dict(merged_explanations=[observation])])]
    row = dict(source_id='s', observation_id='ob1', thread_id=10, vsync_id=1, start_ns=0,
        end_ns=100, scope=dict(platform='guest', do_frame_start_ns=20, do_frame_end_ns=80,
        analysis_window_basis='test', analysis_start_ns=0, analysis_end_ns=100),
        frame_card=dict(target=dict(vsync_id=1, analysis_results=causes, frame_analysis=dict(candidate_audit=[
            dict(proof, mechanism='lock_contention', impact_duration_ns=70,
                 impact_admission='frame_work_threshold', critical_path=True)]))))
    row = _frame(row)
    clip = dict(side='target', source_id='s', path='trace', start_ns=0, end_ns=100,
        export_start_ns=0, export_end_ns=100, export_receipt=dict(complete=True, start_ns=0, end_ns=100))
    request = prepare_handoff('case', [clip], {'s': dict(sha256='version', platform='guest')}, [row])
    lock, wait = request['target']['candidates']
    assert lock['critical_path'] and lock['producer_wait_ranges'] == [timing]
    assert {k: wait[k] for k in proof} == proof
    assert wait['evidence_ref'].endswith('/merged_explanations/0/investigation_detail/linked_producer_waits/0')
    assert request['target']['facts']['buffer_wait_observations'][0]['wait_intervals_ns'] == [[5, 90]]


@pytest.fixture
def selection():
    def clip(role, first, last):
        return dict(side=role, source_id=role, path=role + '.ftrace', start_ns=first,
            end_ns=last, export_start_ns=first, export_end_ns=last,
            export_receipt=dict(start_ns=first, end_ns=last, complete=True))

    def row(role, frame, wide, rule):
        return dict(source_id=role, observation_id=role, thread_id=frame['tid'], vsync_id=frame['frame_id'],
            **wide, scope=dict(platform='aosp', analysis_window_basis=rule,
                analysis_start_ns=wide['start_ns'], analysis_end_ns=wide['end_ns'],
                do_frame_start_ns=frame['start_ns'], do_frame_end_ns=frame['end_ns']))

    clips = [clip('target', 2500000000000, 2501000000000), clip('baseline', 2673000000000, 2676000000000)]
    sources = {role: dict(sha256='fixture-v1', platform='aosp') for role in ('target', 'baseline')}
    target = row('target', TARGET, ORIGINAL, 'fixture_measured_window')
    target['frame_metrics'] = dict(scheduler_states=[
        dict(name=name, duration_ms=duration) for name, duration in
        [('running', 102.456), ('runnable', 2.314), ('d', 1.586), ('io', 20.566), ('sleep', 1.078)]])
    target['frame_metrics'].update(main_unknown_ns=0, main_states_ns={
        'running':102_456_000, 'runnable':2_314_000, 'd':1_586_000, 'io':20_566_000, 'sleep':1_078_000})
    target['conclusions'] = [dict(root_cause_id='io', root_cause='io wait', evidence=['read witness'],
                                  root_cause_ref='root-4179', impact_duration_ns=20_566_000)]
    previous = row('baseline', CLUE, dict(start_ns=CLUE['start_ns'] - 50000, end_ns=CLUE['end_ns']), 'other')
    request = prepare_handoff('4179-switch', clips, sources, [target, previous])
    receipt = dict(schema=request['schema'], investigation_id=request['investigation_id'],
        receipt_id='fixture-receipt', baseline_clue=CLUE, selection_grade='reference_only', reason='changed_candidate')
    for role, frame in (('target', TARGET), ('baseline', BASELINE)):
        receipt[role] = dict({key: request[role][key] for key in ('source_id', 'source_version', 'search')},
            frame=frame, verified=True)
    return request, receipt


def test_binds_final_selection_to_request(selection, tmp_path):
    request, receipt = selection
    assert request['jank_frame_period_ms'] == 16.6
    assert 'selection' not in request
    assert request['target']['metrics']['main.io']['value_ns'] == 20_566_000
    primary = request['target']['facts']['conclusions'][0]
    assert primary['evidence_ref'] == 'root-4179' and primary['evidence'] == ['read witness']
    path = tmp_path / 'root-causes.json'
    output = dict(investigation_json_path=str(path), investigation_json={})
    baseline = {key: value for key, value in request['baseline'].items()
                if key not in ('facts', 'metrics', 'window', 'frame')}
    final = dict(selection=receipt, target=request['target'], baseline=dict(baseline, frame=BASELINE),
                 comparison_status='incomparable')
    path.write_text(json.dumps(dict(workbench_frame=final)), encoding='utf8')
    bind_final_output(output, request, 'target')
    assert output['frame_selections']['target']['baseline']['vsync_id'] == 4201
    assert output['frame_selections']['target']['baseline_clue']['frame_id'] == 3503
    assert output['investigation_json']['workbench_frame']['windows']['baseline'] is None
    evaluation = output['investigation_json']['contract_evaluation']
    assert evaluation['receipt_id'] == receipt['receipt_id']
    assert evaluation['assistance'] == 'workbench_handoff'
    assert evaluation['measured_paired_deltas'] == {}
    stale = copy.deepcopy(final)
    stale['baseline']['frame'] = CLUE
    path.write_text(json.dumps(dict(workbench_frame=stale)), encoding='utf8')
    with pytest.raises(ValueError, match='changed frame identity'):
        bind_final_output(output, request, 'target')
    partial = dict(investigation_json_path=str(path), investigation_json={})
    bind_final_output(partial, request, 'target', allow_partial=True)
    receipt_projection = partial['investigation_json']
    assert receipt_projection['frame_evidence_gaps']['comparison']
    assert receipt_projection['workbench_frame']['metrics']['target']['main.io']['value_ns'] == 20_566_000
    assert receipt_projection['workbench_frame']['deltas'] == {}
    assert 'frame_selections' not in partial
    conflict = copy.deepcopy(final)
    conflict['target']['metrics']['main.io']['value_ns'] += 1000
    path.write_text(json.dumps(dict(workbench_frame=conflict)), encoding='utf8')
    bind_final_output(partial, request, 'target', allow_partial=True)
    assert receipt_projection['frame_evidence_gaps']['target.main.io']['reason'] == 'measurement_disagrees'
    assert receipt_projection['workbench_frame']['metrics']['target']['main.io']['value_ns'] == 20_566_000
    receipt['baseline']['search'] = dict(start_ns=0, end_ns=10**13)
    path.write_text(json.dumps(dict(workbench_frame=final)), encoding='utf8')
    with pytest.raises(ValueError, match='authorized search'):
        bind_final_output(output, request, 'target')


def test_partial_original_window_is_supplemented_and_metric_sources_remain_visible(selection, tmp_path):
    request, receipt = selection
    request.pop('baseline')
    request['target']['window']['coverage'] = 'partial'
    receipt.pop('baseline')
    receipt.pop('baseline_clue')
    receipt['selection_grade'] = 'unverified'
    target = copy.deepcopy(request['target'])
    target['window']['coverage'] = 'complete'
    target['metrics']['main.runnable'] = dict(value_ns=600, producer='codrax_trace', evidence_ref='trace-ref')
    path = tmp_path/'root-causes.json'
    path.write_text(json.dumps(dict(workbench_frame=dict(selection=receipt, target=target))), encoding='utf8')
    out = dict(investigation_json_path=str(path), investigation_json={})
    bind_final_output(out, request, 'frame')
    metrics = out['investigation_json']['workbench_frame']['metrics']['target']
    assert metrics['main.runnable']['producer'] == 'codrax_trace'
    assert metrics['main.io']['producer'] == 'workbench_frame'


@pytest.mark.parametrize('raw', [{}, {'main_unknown_ns':1,
    'main_states_ns':{'running':1000,'runnable':0,'sleep':0,'io':0,'d':0}}])
def test_display_milliseconds_do_not_satisfy_scheduler_measurements(raw):
    row = dict(source_id='s', observation_id='f', thread_id=7, vsync_id=99, start_ns=0,end_ns=1000,
        scope=dict(platform='aosp',analysis_window_basis='fixture',analysis_start_ns=0,analysis_end_ns=1000,
                   do_frame_start_ns=500,do_frame_end_ns=1000),
        frame_metrics=dict(scheduler_states=[dict(name='running',duration_ms=0.001)], **raw))
    clip = dict(side='target',source_id='s',path='a.ftrace',start_ns=0,end_ns=1000,
        export_start_ns=0,export_end_ns=1000,export_receipt=dict(start_ns=0,end_ns=1000,complete=True))
    handoff = prepare_handoff('frame', [clip], {'s':dict(sha256='source',platform='aosp')}, [row])
    assert handoff['target']['metrics'] == {}


@pytest.mark.parametrize('paired,legacy,report', [(False, False, True), (True, False, True), (True, True, True), (True, False, False)])
def test_framewise_dispatches_one_structured_input(tmp_path, monkeypatch, paired, legacy, report):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from perfsage import native_unit
    from test_summary_trace_intervals import groups, owner, stub_codrax

    plan = owner(tmp_path, paired=paired, count=1)
    plan.operation.update(test_scene_name='进入推荐页', atom_scene_operation='点击推荐入口')
    plan.jank_frame_period_ms = 8.333
    for source in plan.sources.values():
        source.update(platform='aosp', sha256='fixture-v1')
    for row in plan.rows.values():
        row['scope'].update(platform='aosp', do_frame_start_ns=row['start_ns'] + 1000,
                            do_frame_end_ns=row['end_ns'], analysis_start_ns=row['start_ns'],
                            analysis_end_ns=row['end_ns'], analysis_window_basis='fixture_common')
        row['frame_metrics'].update(scheduler_states=[dict(name='running', duration_ms=20)],
            main_states_ns={'running':20_000_000,'runnable':0,'d':0,'io':0,'sleep':0},main_unknown_ns=0)
    if paired:
        alternative = copy.deepcopy(plan.rows['b0'])
        alternative.update(observation_id='b-alternative')
        alternative['frame_metrics']['vsync_id'] = 908
        from perfsage.vnext.workbench_frame_handoff import index_saved_frames
        plan.workbench_saved_frames = index_saved_frames([alternative])
        ref = dict(source_id='b', frame_id=908, thread_id=alternative['thread_id'],
                   start_ns=alternative['scope']['do_frame_start_ns'], end_ns=alternative['end_ns'])
        plan.saved_operation_references['f0'] = [ref, alternative, plan.rows['f0']]
    stub_codrax(monkeypatch)
    monkeypatch.setattr('perfsage.native_unit.execute', lambda query, **kw: dict(
        clip_frequency_caps=dict(at_ns=query['workbench_clip_start_ns'], policies=[])))
    calls = []
    borrows=[]
    held=[]
    @contextmanager
    def borrow(ids,check):
        assert not held
        borrows.append(tuple(ids))
        held.extend(ids)
        try:yield plan.sources
        finally:held.clear()
    plan.source_inputs=SimpleNamespace(borrow=borrow,execute=native_unit.execute)
    def invoke(endpoint, directory, packet, timeout, cancelled, *, argument_builder, **options):
        assert not held
        args = argument_builder(endpoint, packet, directory/'report.html', directory/'report.md', directory/'request.json')
        calls.append(args)
        if legacy and len(calls) == 1:
            raise RuntimeError('unknown flag: --workbench-frame')
        if not legacy:
            assert args.count('--workbench-frame') == 1 and '--request' not in args and '--htrace' not in args
            request = json.loads(Path(args[args.index('--workbench-frame') + 1]).read_text('utf8'))
            assert request['jank_frame_period_ms'] == 8.333
            assert 'request' in request and 'selection' not in request
            assert 'frame_catalog' not in request['request']
            assert '测试场景「进入推荐页」' in request['request']
            assert '操作「点击推荐入口」' in request['request']
            assert request['target']['metrics']['main.running']['value_ns'] == 20_000_000
            if paired:
                assert request['baseline']['frame']['frame_id'] == 700
                assert [c['frame']['frame_id'] for c in request['baseline_alternatives']] == [908]
            selection = dict(schema=request['schema'], investigation_id=request['investigation_id'],
                             receipt_id='final-receipt', reason='fixture frame selection',
                             selection_grade='reference_only' if paired else 'unverified')
            final = dict(selection=selection)
            for role in ('target','baseline') if paired else ('target',):
                final[role] = request[role]
                selection[role] = {key: request[role][key] for key in ('source_id','source_version','search','frame')}
                selection[role]['verified'] = True
            if paired:
                selection['baseline_clue'] = request['baseline']['frame']
            (directory/'root-causes.json').write_text(json.dumps(dict(artifact_schema_version=1,
                status='unavailable', workbench_frame=final)), encoding='utf8')
        else:
            assert '--request' in args and '--workbench-frame' not in args
            assert '基线参考帧（仅供定位） doFrame 700' in args[args.index('--request') + 1]
        if not report:
            raise RuntimeError('no report.html produced')
        md = directory/'report.md'
        md.write_text('frame analysis', encoding='utf8')
        return dict(markdown_path=str(md))
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report', invoke)
    selected, _ = groups(plan)
    if paired and report:
        # A stage can retain both Trace windows and omit the baseline observation.
        plan.rows['f0']['comparison'].update(matched=False, reference_only=True)
        selected[0].update(frame_ids=['f0'], confirmed_pair=False)
    result = plan.investigate_group(selected[0], None, lambda: False)
    assert borrows==[('s','b') if paired else ('s',)] and not held
    assert result['preparation_seconds']>=0
    assert all(a['endpoint_wait_seconds']>=0 for a in result['attempts'])
    if not report:
        assert result['status'] == 'failed' and len(calls) == 2
        assert result['investigation_json']['status'] == 'unavailable'
        assert result['frame_selections']['f0']['receipt_id'] == 'final-receipt'
        assert all(attempt['failure'] and not attempt['structured_output_available'] for attempt in result['attempts'])
        plan.restore_frame_reports({},cancelled=lambda:False)
        assert not plan.completed_frames
        return
    assert result['status'] == 'succeeded', result
    assert len(calls) == (2 if legacy else 1)
    if not legacy:
        assert result['investigation_json']['workbench_frame']['selection']['target']['verified']


@pytest.mark.parametrize('analysis,rule,accepted', [
    ((180, 240), 'jank_marker_lookback_to_render_end', True),
    ((80, 360), 'jank_marker_lookback_to_render_end', True),
    ((180, 300), 'jank_marker_lookback_to_do_frame_end', True),
    ((80, 360), 'jank_marker_lookback_to_do_frame_end', False),
    ((180, 240), 'on_vsync_to_do_frame_end', False),
    ((80, 300), 'severity_fixed_periods_ending_at_do_frame_end', False),
    ((80, 300), 'jank_counter_or_actual_start_to_frame_end', False),
    ((80, 300), 'unavailable', False),
])
def test_counter_window_and_frame_have_independent_bounds(tmp_path, analysis, rule, accepted):
    lo, hi = analysis
    window = dict(start_ns=lo, end_ns=hi)
    row = dict(side='target', observation_id='f', source_id='s', thread_id=7, vsync_id=42, **window,
        scope=dict(platform='aosp', do_frame_start_ns=100, do_frame_end_ns=300, analysis_window_basis=rule,
                   analysis_start_ns=lo, analysis_end_ns=hi),
        frame_metrics=dict(main_states_ns=dict(running=hi-lo, runnable=0, sleep=0, d=0, io=0), main_unknown_ns=0))
    clip = dict(side='target', source_id='s', path='trace', start_ns=0, end_ns=400, export_start_ns=0, export_end_ns=400,
                export_receipt=dict(complete=True, start_ns=0, end_ns=400))
    req = prepare_handoff('group', [clip], {'s':dict(sha256='source',platform='aosp')}, [row])
    side = req['target']
    assert side['frame']['start_ns'] == 100 and side['frame']['end_ns'] == 300
    if accepted:
        assert side['window'] == dict(window, rule=rule, coverage='complete')
        assert side['metrics']['main.running']['value_ns'] == hi-lo
    else:
        assert 'window' not in side and side['metrics'] == {} and side['facts'] == {}
    receipt = dict(schema=req['schema'], investigation_id='group', receipt_id='r', reason='target_point_verified',
                   selection_grade='unverified', target=dict(verified=True, **{k:side[k] for k in ('source_id','source_version','search','frame')}))
    forged = dict(side, window=dict(window, rule=rule, coverage='complete'))
    path = tmp_path/'root-causes.json'
    path.write_text(json.dumps(dict(workbench_frame=dict(selection=receipt,target=forged))), encoding='utf8')
    output = dict(investigation_json_path=str(path),investigation_json={})
    if accepted:
        bind_final_output(output,req,'f')
        assert output['investigation_json']['workbench_frame']['windows']['target']==side['window']
    else:
        with pytest.raises(ValueError, match='unauthorized measurement range'):
            bind_final_output(output,req,'f')
        if rule in ('severity_fixed_periods_ending_at_do_frame_end', 'jank_counter_or_actual_start_to_frame_end'):
            forged['window']['rule'] = 'on_vsync_to_do_frame_end'
            path.write_text(json.dumps(dict(workbench_frame=dict(selection=receipt,target=forged))), encoding='utf8')
            with pytest.raises(ValueError, match='original counter window'):
                bind_final_output(output,req,'f')


def test_old_explicit_window_reports_do_not_restore(tmp_path):
    from test_summary_trace_intervals import owner
    from perfsage.vnext.summary_framewise import FRAME_PROMPT_VERSION
    plan = owner(tmp_path, paired=False, count=1)
    plan.rows['f0']['scope']['analysis_window_basis'] = 'jank_marker_lookback_to_render_end'
    old = dict(plan.record('f0','succeeded'), answer_markdown='saved finding', investigation_json=dict(workbench_frame=dict(
        windows={'target':dict(rule='severity_fixed_periods_ending_at_do_frame_end')})))
    for frame in (old,dict(old,prompt_version='trace-interval-standard-request/17'),dict(old,prompt_version=FRAME_PROMPT_VERSION)):
        plan.restore_frame_reports({'f0':frame},cancelled=lambda:False)
        assert not plan.completed_frames
    current = dict(old, prompt_version=FRAME_PROMPT_VERSION, investigation_json=dict(workbench_frame=dict(
        windows={'target':dict(rule='jank_marker_lookback_to_render_end')})))
    plan.restore_frame_reports({'f0':current},cancelled=lambda:False)
    assert 'f0' in plan.completed_frames


def test_jank_period_default_and_separate_reference_override():
    from perfsage.vnext.jank_detection import validate_config
    assert validate_config(dict(mode='jank_event_sync'))['jank_frame_period_ms'] == 16.6
    assert validate_config(dict(mode='jank_event_sync',jank_frame_period_ms=16))['jank_frame_period_ms'] == 16



def test_native_ns_stays_attached_to_side_in_summary_facts():
    from perfsage.vnext.version_summary import _frame
    target = dict(main_states_ns={'io':17}, main_unknown_ns=3)
    baseline = dict(main_states_ns={'io':1}, main_unknown_ns=0)
    row = dict(frame_card=dict(target={'vsync_id':4179},baseline={'vsync_id':4201}),
               workbench_main_states=dict(target=target, baseline=baseline))
    result = _frame(row)
    assert result['frame_metrics']['main_states_ns'] == {'io':17}
    assert result['frame_metrics']['main_unknown_ns'] == 3
    assert result['baseline']['main_states_ns'] == {'io':1}
    assert result['baseline']['main_unknown_ns'] == 0


def test_report_uses_handoff_wide_window_and_missing_base_reason(selection):
    from perfsage.vnext.summary_investigation_json import rank_investigations

    _, receipt = selection
    workbench = dict(selection=receipt, comparison_status='descriptive',
        windows=dict(target=ORIGINAL, baseline=dict(start_ns=2674883428000, end_ns=BASELINE['end_ns'])),
        deltas={'main.io': dict(target_ns=20_566_000, baseline_ns=0, delta_ns=20_566_000,
            baseline_status='assumed_zero', baseline_reason='capture_event_unavailable',
            caliber='workbench_main_scheduler')})
    frame = dict(status='succeeded', investigation_id='4179-switch', investigation_json=dict(workbench_frame=workbench))
    example = rank_investigations([frame], compare=True)[0]['example']
    assert example['current']['start_ns'] == ORIGINAL['start_ns']
    assert example['baseline']['coverage'] == 'assumed_zero'
    assert example['baseline_reason'] == 'capture_event_unavailable'
    workbench['comparison_status'] = 'incomparable'
    assert rank_investigations([frame], compare=True) == []

def test_supply_context_uses_clip_boundary_and_keeps_original_participant_scope():
    from perfsage.vnext.workbench_frame_handoff import attach_supply_context
    source = dict(source_id='capture')
    side = dict(source_id='capture', coverage=dict(start_ns=10, end_ns=90),
        search=dict(start_ns=20, end_ns=80), facts={},
        frame=dict(frame_id=2, tid=3, start_ns=40, end_ns=50))
    request = dict(target=side)
    window = dict(start_ns=30, end_ns=50, rule='closed_frame')
    caps = dict(at_ns=10, policies=[dict(policy_cpu=4, frequency_cap=1800000, effective_from_ns=5)])
    placement = dict(root_cause_id='cpu_higher_capacity_occupied', causal_claim=False,
        investigation_detail=dict(placements=[dict(occupied_cpus=[dict(cpu=7, thread_id=42)])]))
    frequency = dict(schema='cpu-frequency-supply/1', limit_saved_ns=9,
        limit_intervals=[dict(limit_origin='ipa')], ramp_saved_ns=0)
    def query(payload, *, cancelled):
        assert payload['source'] is source and payload['workbench_clip_start_ns'] == 10
        assert payload['workbench_frame'] == side['frame']
        return dict(original=window, clip_frequency_caps=caps, supply_observations=[placement],
            frame_analysis=dict(participants=[dict(thread_id=3, frequency_supply=frequency)]))
    attach_supply_context(request, {'capture':source}, {}, query, lambda:False)
    assert side['facts']['clip_frequency_caps'] == caps
    scoped = side['facts']['original_frame_supply']
    assert scoped['window'] == window and scoped['observations'] == [placement]
    assert scoped['participants'][0]['frequency']['limit_intervals'] == [dict(limit_origin='ipa')]
    assert scoped['participants'][0]['frequency']['ramp_saved_ns'] == 0

def test_saved_local_cause_retains_its_older_measurement_window():
    from perfsage.vnext.workbench_frame_handoff import _attach_frame
    saved = dict(start_ns=20, end_ns=70)
    cause = dict(root_cause_id='function_load', function='measure', impact_duration_ns=18)
    row = dict(source_id='s', observation_id='saved', thread_id=3, vsync_id=2, **saved,
        scope=dict(do_frame_start_ns=40, do_frame_end_ns=70), conclusions=[cause])
    side = dict(source_id='s', coverage=dict(start_ns=10, end_ns=100),
        search=dict(start_ns=10, end_ns=90), facts={}, metrics={})
    _attach_frame(side, row, {})
    evidence = side['facts']['local_causes_by_window']
    assert evidence['window'] == saved and evidence['frame'] == side['frame']
    assert evidence['conclusions'] == [cause] and not side['metrics']


@pytest.fixture
def paired_receipt(selection, tmp_path):
    request, receipt = selection
    receipt.update(selection_grade='matched', business_step_evidence=['target', 'baseline'])
    receipt['baseline']['frame'] = CLUE
    request['baseline']['window'].update(rule='fixture_measured_window', start_ns=CLUE['start_ns'] - 8_000_000)
    for role in ('target', 'baseline'):
        request[role]['business_step'] = dict(key='same', matches=1, evidence_ref=role)
        request[role]['metrics'] = {}
    priority = dict(mechanism='priority_insufficiency', impact_duration_ns=6_000_000)
    function = dict(mechanism='function_load', scheduler_state='running', baseline_status='measured',
                    impact_kind='measured_delta', state_delta_ns=3_000_000,
                    contribution_delta_ns=4_000_000, impact_duration_ns=3_000_000)
    final = dict(selection=receipt, comparison_status='attribution_allowed', deltas={},
                 paired_priority=priority, paired_differences=[function])
    for state, left, right in (('main.runnable', 9_000_000, 3_000_000), ('main.running', 5_000_000, 2_000_000)):
        final['deltas'][state] = dict(target_ns=left, baseline_ns=right, delta_ns=left-right,
                                       caliber='workbench_main_scheduler', baseline_status='measured')
    for role, value in (('target', 120), ('baseline', 110)):
        side = final[role] = copy.deepcopy(request[role])
        for name, delta in final['deltas'].items():
            side['metrics'][name] = dict(coverage='complete', value_ns=delta[role + '_ns'], caliber=delta['caliber'])
        bounds = {key:side['window'][key] for key in ('start_ns','end_ns')}
        priority[role] = dict(tid=side['frame']['tid'], window=bounds, source_path=side['path'], evidence_lines=[7],
            semantics='linux_sched_lower_number_is_higher', selected_priority=value,
            selected_priority_runnable_ns=1_000_000, runnable_ns=final['deltas']['main.runnable'][role + '_ns'])
        function[role] = dict(tid=side['frame']['tid'], identity='layout', window=bounds, source=side['path'],
                              lines=[14], amount_ns=5_000_000 if role=='target' else 1_000_000)

    def bind(partial=True):
        path = tmp_path / 'paired.json'
        path.write_text(json.dumps(dict(workbench_frame=final)), encoding='utf8')
        output = dict(investigation_json_path=str(path), investigation_json={})
        bind_final_output(output, request, 'target', allow_partial=partial)
        return output['investigation_json']
    return request, final, bind


@pytest.mark.parametrize('platform', ['aosp', 'openharmony', 'guest'])
def test_paired_witnesses_annotate_one_measured_state_each(paired_receipt, platform):
    from perfsage.vnext.operation_summary import _investigation_facts
    from perfsage.vnext.summary_investigation_json import rank_investigations, workbench_comparisons
    from perfsage.vnext.summary_framewise import _workbench_conclusion_available
    request, final, bind = paired_receipt
    for role in ('target', 'baseline'):
        request[role]['platform'] = final[role]['platform'] = platform
        if platform != 'aosp':
            final['paired_priority'][role]['semantics'] = 'higher_number_is_higher'
    data = bind(False)
    frame = data['workbench_frame']
    assert _workbench_conclusion_available(dict(investigation_json=data))
    assert 'frame_evidence_gaps' not in data
    assert '.ftrace' not in json.dumps(frame)
    assert frame['paired_priority']['target']['source_version'] == 'fixture-v1'
    assert frame['paired_differences'][0]['baseline']['lines'] == [14]
    data['comparisons'] = [dict(list(workbench_comparisons(frame))[0], paired_evidence=None)]
    record = dict(status='succeeded', investigation_id='i', target_observation_id='o',
                  context_basis='paired_frame', investigation_json=data)
    rows = rank_investigations([record], compare=True)
    assert [item['example']['paired_evidence']['mechanism'] for item in rows] == ['priority_insufficiency','function_load']
    facts, _ = _investigation_facts(dict(frame_comparisons=[record]), lambda:None, lock_groups=[])
    assert len(facts) == 2 and all(not item['frame_cause_confirmed'] for item in facts)
    assert {item['metric']:item['paired_evidence']['impact_duration_ns'] for item in facts} == {
        'main.runnable':6_000_000, 'main.running':3_000_000}


@pytest.mark.parametrize('change', [
    lambda row: row['target'].update(tid=999),
    lambda row: row['target'].update(window=ORIGINAL | dict(start_ns=1)),
    lambda row: row['target'].update(semantics='higher_number_is_higher'),
    lambda row: row['baseline'].update(source_path='other.ftrace'),
    lambda row: row['baseline'].update(runnable_ns=30),
    lambda row: row['baseline'].update(evidence_lines=[]),
    lambda row: row.update(impact_duration_ns=1),
])
def test_partial_invalid_priority_keeps_independent_measured_witness(paired_receipt, change):
    _, final, bind = paired_receipt
    change(final['paired_priority'])
    with pytest.raises(ValueError, match='paired_priority'):
        bind(False)
    data = bind()
    assert 'paired_priority' in data['frame_evidence_gaps']
    assert 'paired_priority' not in data['workbench_frame'] and len(data['workbench_frame']['paired_differences']) == 1


@pytest.mark.parametrize('change', [
    lambda row: row.update(state_delta_ns=123),
    lambda row: row.update(impact_duration_ns=4_000_000),
    lambda row: row['baseline'].update(identity='wrong'),
    lambda row: row['target'].update(amount_ns=-1),
    lambda row: row['target'].update(source='other.ftrace'),
    lambda row: row.update(baseline_status='no_matching_witness'),
])
def test_unbound_mechanism_cannot_override_measured_state(paired_receipt, change):
    _, final, bind = paired_receipt
    change(final['paired_differences'][0])
    data = bind()
    assert 'paired_differences.0' in data['frame_evidence_gaps']
    assert 'paired_differences' not in data['workbench_frame']
    assert data['contract_evaluation']['measured_paired_deltas']['main.running']['delta_ns'] == 3_000_000


def test_reference_only_does_not_promote_paired_witness(paired_receipt):
    from perfsage.vnext.operation_summary import _investigation_facts
    from perfsage.vnext.summary_investigation_json import rank_investigations
    _, final, bind = paired_receipt
    final['selection']['selection_grade'] = 'reference_only'
    data = bind()
    assert not data['contract_evaluation']['measured_paired_deltas']
    assert set(data['frame_evidence_gaps']) == {'paired_priority', 'paired_differences.0'}
    rows = rank_investigations([dict(status='partial', investigation_id='i', investigation_json=data)], compare=True)
    assert all(row['context_basis']=='operation_reference' and 'paired_evidence' not in row['example'] for row in rows)
    data['comparisons'] = [dict(rows[0]['example'], paired_evidence=final['paired_priority'])]
    record = dict(status='partial', investigation_id='i', context_basis='paired_frame', investigation_json=data)
    facts, _ = _investigation_facts(dict(frame_comparisons=[record]), lambda:None, lock_groups=[])
    assert facts[0]['scope'] == 'reference' and 'paired_evidence' not in facts[0]


def test_independent_comparison_window_does_not_inherit_paired_witness(paired_receipt):
    from perfsage.vnext.operation_summary import _investigation_facts
    from perfsage.vnext.summary_investigation_json import workbench_comparisons
    _, _, bind = paired_receipt
    data = bind(False)
    independent = next(workbench_comparisons(data['workbench_frame']))
    independent['current']['start_ns'] += 1_000
    data['comparisons'] = [independent]
    record = dict(status='succeeded', investigation_id='i', context_basis='paired_frame', investigation_json=data)
    facts, _ = _investigation_facts(dict(frame_comparisons=[record]), lambda:None, lock_groups=[])
    assert len(facts) == 3 and 'paired_evidence' not in facts[0]
    assert sum('paired_evidence' in item for item in facts) == 2


@pytest.mark.parametrize('mismatch', [None, 'observation_id', 'investigation_id', 'receipt_id'])
def test_final_pair_lifts_only_its_own_measured_observation(paired_receipt, mismatch):
    from perfsage.vnext.operation_summary import _investigation_facts
    from perfsage.vnext.operation_summary_evidence import investigation_scope
    request, _, bind = paired_receipt
    data = bind(False)
    if mismatch:
        data['contract_evaluation'][mismatch] = 'unrelated'
    record = dict(status='succeeded', investigation_id=request['investigation_id'],
                  target_observation_id='target', matching_review=dict(decision='reference_only'),
                  context_basis='operation_reference', investigation_json=data, answer_markdown='参考帧调查')
    sibling = dict(record, target_observation_id='other')
    facts, _ = _investigation_facts(dict(frame_comparisons=[record,sibling]), lambda:None,
                                     include_report_text=True, lock_groups=[])
    assert investigation_scope(record) == 'reference'
    assert facts[-1]['kind'] == 'investigation_excerpt' and facts[-1]['scope'] == 'reference'
    measurements = [f for f in facts if f.get('paired_evidence')]
    if mismatch:
        assert not measurements
    else:
        assert len(measurements) == 2
        for fact in measurements:
            assert fact['scope'] == 'paired_frame' and fact['context_basis'] == 'operation_reference'
            assert list(fact['frames']) == ['target'] and not fact['frame_cause_confirmed']
            assert (fact['target_vsync'], fact['baseline_vsync']) == (TARGET['frame_id'], CLUE['frame_id'])


@pytest.mark.parametrize('kind,status', [('measured_delta','no_matching_witness'),('counterfactual_estimate','not_applicable')])
def test_unmeasured_mechanism_is_labeled_and_never_additive(paired_receipt, kind, status):
    from perfsage.vnext.summary_investigation_json import workbench_comparisons
    _, final, bind = paired_receipt
    row = final['paired_differences'][0]
    row.update(impact_kind=kind, baseline_status=status, contribution_delta_ns=5_000_000)
    if status=='not_applicable':
        row.update(mechanism='cpu_supply')
    row['baseline'].update(tid=0, amount_ns=0, lines=[])
    final['paired_differences'].append(row)
    data = bind()
    assert data['frame_evidence_gaps'] == {'paired_differences.1':'duplicate paired state'}
    witness, = data['workbench_frame']['paired_differences']
    assert witness['baseline_status']==status and witness['impact_kind']==kind
    projection = next(row['paired_evidence'] for row in workbench_comparisons(data['workbench_frame'])
                      if row['metric'] == 'main.running')
    assert projection['baseline_status'] == status
    assert not {'baseline', 'contribution_delta_ns', 'impact_duration_ns'} & projection.keys()


def test_shared_window_and_scheduler_competitor_are_bound_independently(paired_receipt):
    from perfsage.vnext.summary_investigation_json import workbench_comparisons
    _, final, bind = paired_receipt
    selected = final['paired_target'] = copy.deepcopy(final['target'])
    selected['window'].update(start_ns=ORIGINAL['start_ns'] + 1_000_000)
    priority = final.pop('paired_priority')
    priority['target']['window']['start_ns'] = selected['window']['start_ns']
    # On both sides this witness is a competitor, never the thread being scheduled.
    def competitor(role, tid, amount):
        return dict(identity='worker', source=priority[role]['source_path'], window=priority[role]['window'],
                    tid=tid, amount_ns=amount, lines=[21])
    final['paired_differences'] = [dict(mechanism='cpu_scheduling_delay', scheduler_state='runnable',
        baseline_status='measured', impact_kind='measured_delta', state_delta_ns=6_000_000,
        contribution_delta_ns=5_000_000, impact_duration_ns=5_000_000,
        target=competitor('target', 12, 6_000_000), baseline=competitor('baseline', 15, 1_000_000))]
    frame = bind(False)['workbench_frame']
    item = next(row for row in workbench_comparisons(frame) if row['metric'] == 'main.runnable')
    assert item['current']['start_ns'] == selected['window']['start_ns']
    assert item['current']['thread_id'] == TARGET['tid'] and item['paired_evidence']['target']['tid'] == 12
    final['paired_differences'][0]['target']['tid'] = TARGET['tid']
    assert 'paired_differences.0' in bind()['frame_evidence_gaps']


@pytest.mark.parametrize('target,baseline,ranks',[
    (('aosp',130),('guest',20),(130,120)),
    (('guest',10),('aosp',120),(130,120)),
    (('aosp',120),('guest',20),None),
    (('aosp',110),('guest',20),(110,120)),
    (('guest',20),('aosp',20),(120,20)),
    (('harmony',10),('aosp',120),None),
])
def test_priority_changes_use_common_ranks_only_between_android_runtime_frames(paired_receipt,target,baseline,ranks):
    request,final,bind=paired_receipt
    for role,(platform,value) in (('target',target),('baseline',baseline)):
        request[role]['platform']=final[role]['platform']=platform
        final['paired_priority'][role].update(selected_priority=value,
            semantics='linux_sched_lower_number_is_higher' if platform=='aosp' else 'higher_number_is_higher')
    data=bind()
    assert 'paired_differences.0' in data['frame_evidence_gaps']
    if ranks is None:
        assert 'paired_priority' in data['frame_evidence_gaps']
    else:
        witness=data['workbench_frame']['paired_priority']
        assert tuple(witness[side]['priority_rank'] for side in ('target','baseline'))==ranks
        from perfsage.vnext.paired_frame_evidence import priority_change_text
        assert witness['target_lower']==(ranks[0]>ranks[1])
        assert ('目标优先级较低' if witness['target_lower'] else '目标优先级较高') in priority_change_text(witness)


def test_guest_priority_cannot_use_host_even_with_same_encoding(paired_receipt):
    request, final, bind = paired_receipt
    for role, platform in (('target', 'guest'), ('baseline', 'harmony')):
        request[role]['platform'] = final[role]['platform'] = platform
        final['paired_priority'][role]['semantics'] = 'higher_number_is_higher'
    data = bind()
    assert set(data['frame_evidence_gaps']) == {'paired_priority', 'paired_differences.0'}


def test_assumed_zero_does_not_admit_paired_witness(paired_receipt):
    _, final, bind = paired_receipt
    final['deltas']['main.runnable'].update(baseline_status='assumed_zero', baseline_ns=0, delta_ns=9_000_000)
    data = bind()
    assert 'paired_priority' in data['frame_evidence_gaps']
    assert 'main.runnable' not in data['contract_evaluation']['measured_paired_deltas']


def test_operation_graph_reads_same_paired_evidence_after_replay(paired_receipt):
    import asyncio
    from types import SimpleNamespace
    from langchain_core.messages import AIMessage
    from perfsage.vnext.operation_summary import inspect_operation_summary
    from perfsage.vnext.operation_graph import investigate

    _, final, bind = paired_receipt
    # Go admits an associated priority change in either direction.
    final['paired_priority']['target']['selected_priority'] = 100
    record = dict(status='succeeded', investigation_id='i', target_observation_id='o',
                  target_frame=dict(observation_id='o', vsync_id=TARGET['frame_id'], source_id='target', **ORIGINAL),
                  context_basis='paired_frame', investigation_json=bind(False))
    investigation = dict(frame_comparisons=[record])
    row = dict(app_name='fixture', test_scene_name='case', atom_scene_operation='launch',
               target_count=2, baseline_count=1)
    settings = dict(operation_harness='langgraph', endpoints=[dict(id='fixture', model='fixture',url='https://offline.invalid')])
    received = []
    async def invoke(bound, turns):
        received.append(json.loads(turns[1].content))
        return AIMessage(content='{"items":[]}')
    model = SimpleNamespace(bind=lambda **kwargs:'writer')
    for source in (investigation, json.loads(json.dumps(investigation))):
        prepared = inspect_operation_summary(row, settings, lambda:None, has_baseline=True, investigation=source)
        requests = len(received)
        asyncio.run(investigate(model, [], {}, prepared['payload'], invoke, None, lambda:None))
        evidence = {item['metric']:item['paired_evidence'] for item in received[requests]['facts'].values()
                    if item.get('paired_evidence')}
        assert evidence['main.runnable']['target']['selected_priority'] == 100
        assert evidence['main.running']['target']['identity'] == 'layout'
        assert '.ftrace' not in json.dumps(evidence)
        assert received[requests] == received[0]
