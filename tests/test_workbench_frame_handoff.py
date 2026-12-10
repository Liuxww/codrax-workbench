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
    def invoke(endpoint, directory, packet, timeout, cancelled, *, argument_builder, **options):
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
