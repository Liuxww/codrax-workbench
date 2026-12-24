"""Behavior receipts drive operation summaries and bounded downstream clips."""
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.native_trace_text import export_window
from perfsage.vnext.operation_behavior_report import actual_applications, render_behavior
from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow, review_execution_flow
from perfsage.vnext.operation_ledger import render_sections
from perfsage.vnext.summary_trace_intervals import IntervalInputs, plan_interval_groups

from test_operation_execution_flow import make_plan


def _native(request):
    if not native_unit.available_library():
        pytest.skip('native analysis library required')
    return native_unit.execute(request)


def _capture(side, start, markers, app='com.example.app'):
    events = []
    for offset, kind, name, category in markers:
        point = dict(trace_point=kind, timestamp_ns=start + offset*1000, line=offset, thread_id=1)
        events.append(dict(point, application=app, layer='android', kind=kind, name=name,
                           category=category, phase='callback', activation=kind=='resume', evidence=[point]))
    applications = [dict(application=app, layer='android', role='foreground_candidate',
                         evidence=events[0]['evidence'][0])] if events else []
    return dict(side=side, events=events, start_ns=start, end_ns=start+30_000,
                applications=applications, coverage=[], unattributed=[], trace_integrity={},
                host_guest_association='not_applicable')


def _compare(*captures, application=''):
    return _native(dict(schema='native-operation-evidence-comparison-request/1',
                        operation_behavior=captures, operation_application=application))


def _app_capture(side, start, layer, *participants):
    capture = _capture(side, start, [])
    for app, pid, markers in participants:
        observed = _capture(side, start, markers, app)
        for event in observed['events']:
            event.update(layer=layer, pid=pid, thread_id=pid)
            event['evidence'][0]['thread_id'] = pid
        if observed['applications']:
            identity = observed['applications'][0]
            identity.update(layer=layer, pid=pid, main_thread=dict(thread_id=pid, name=app))
            capture['applications'].append(identity)
        capture['events'].extend(observed['events'])
    capture['events'].sort(key=lambda event: event['timestamp_ns'])
    return capture


@pytest.mark.parametrize(('platform', 'layer'), [('aosp', 'android'), ('guest', 'guest'), ('harmony', 'harmony')])
@pytest.mark.parametrize('missing_tail',[False,True])
def test_recording_gap_collects_whole_operation_observations(platform, layer, missing_tail):
    plan = make_plan()
    app = 'com.example.app'
    plan.operation['app_name'] = app
    for scope in plan.operation_scopes[:2]:
        scope['end_us'] = scope['start_us'] + (3_080_000 if scope['side'] == 'baseline' else 3_000_000)
        first = plan.sources[scope.pop('source_id')]
        start = first['trace_start_ns']
        clock = dict(status='aligned', offset_ns=1_700_000_000_000_000_000, uncertainty_ns=0)
        first.update(trace_end_ns=start+1_000_000_000, clock_alignment=clock, platform=platform)
        tail = scope['side']+'-tail'
        trailing_gap=50_000_000 if missing_tail and scope['side']=='target' else 0
        plan.sources[tail] = dict(first, source_id=tail, trace_start_ns=start+1_101_000_000,
                                  trace_end_ns=scope['end_us']*1000-trailing_gap)
        outside = scope['side']+'-outside'
        plan.sources[outside] = dict(first,source_id=outside,trace_start_ns=start+4_000_000_000,
                                     trace_end_ns=start+5_000_000_000)
        unbound = scope['side']+'-unbound'
        plan.sources[unbound] = dict(first,source_id=unbound,clock_alignment={'status':'unavailable'})
        scope['time_domain']='unix'
        scope['start_us']+=clock['offset_ns']//1000
        scope['end_us']+=clock['offset_ns']//1000
    plan.sources['target-lost'] = dict(plan.sources['shared-target'],source_id='target-lost',
                                       trace_integrity={'status':'loss_observed'})
    plan.rows['target-tail'] = dict(plan.rows['shared-target'], observation_id='target-tail', source_id='target-tail',
                                   start_ns=1_101_003_000, end_ns=1_101_005_000)
    plan.targets.append('target-tail')
    plan.reviews['shared-target'] = dict(candidate_observation_id='shared-baseline')
    seen = []

    def collect(bounds, *, operation_boundaries):
        seen.append(bounds)
        captures = []
        for sid,(lo,hi) in bounds.items():
            side = plan.sources[sid]['side']
            offsets = (1,12) if side=='target' else (2,14)
            markers = [(offsets[0], 'resume', 'Main', 'lifecycle'),
                       (offsets[1], 'focus_change', '', 'window')]
            capture = _app_capture(side, lo, layer, (app, 1, markers))
            captures.append(dict(capture, source_id=sid, end_ns=hi, operation_boundaries=operation_boundaries[sid]))
        return captures

    flow = review_execution_flow(plan, lambda *a, **kw: pytest.fail('分段不应单独对齐'),
                                high_level_behavior=True, collect_captures=collect)
    execution = flow['executions'][0]
    assert execution['status'] == ('unverified' if missing_tail else 'timing_comparable')
    assert not execution['fragment_coverage']['target']['complete']
    assert execution['fragment_coverage']['target']['recording_gaps_ns'] == [(1_000_000_000,1_101_000_000)]
    assert execution['coverage_gaps']['target']['target-lost'] == 'trace_loss_observed'
    assert execution['coverage_gaps']['target']['target-outside'] == 'operation_outside_trace'
    assert execution['coverage_gaps']['target']['target-unbound'] == 'operation_clock_unbound'
    if missing_tail:
        assert 'duration_comparison' not in execution
    else:
        assert execution['duration_comparison']['delta_ns'] == -80_000_000
        assert execution['duration_comparison']['trace_coverage_complete'] is False
    assert flow['stages']==[] and flow['windows']=={} and 'fragment_comparisons' not in execution
    assert execution['counts']=={'target':2,'baseline':1}
    assert set(execution['frame_refs']['target']) == {'shared-target','target-tail'}
    [bounds] = seen
    assert set(bounds)=={'shared-target','target-tail','shared-baseline','baseline-tail'}
    assert bounds=={sid:(plan.sources[sid]['trace_start_ns'],plan.sources[sid]['trace_end_ns']) for sid in bounds}
    assert {row['source_id']:(row['start_ns'],row['end_ns']) for row in execution['operation_captures']}==bounds
    notes,details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '共同阶段和逐帧对应尚未核实' in notes and '当前没有可比区间' not in notes
    assert '同次操作两侧的已录观测可供对照' not in notes
    assert f'目标 {app}，基线 {app}' in details and all(sid in details for sid in bounds)


@pytest.mark.parametrize('layer', ['guest', 'android', 'harmony'])
def test_application_stage_excludes_background_stop_and_keeps_raw_evidence(layer):
    app = 'com.example.harmony' if layer=='harmony' else 'com.ss.android.ugc.aweme.lite'
    comm = app if layer=='harmony' else '.ugc.aweme.lite'
    resume = (1,'resume','Main','lifecycle')
    focus = (12,'focus_change','','window')
    desktop = [(0,'resume','Home','lifecycle'), (6,'stop','Home','lifecycle')]
    target = _app_capture('target',1000,layer,(app,10,[resume,focus]),('desktop',11,desktop))
    baseline = _app_capture('baseline',101000,layer,(comm,20,[resume,focus]),('desktop',21,desktop))
    if layer=='guest':
        host = _app_capture('target',1000,'host',(app,30,[(5,'resume','','lifecycle')]))
        target['applications'].extend(host['applications'])
        target['events'].insert(2,host['events'][0])
    result = _compare(target,baseline,application=comm)
    [stage] = result['segments']
    assert stage['target']==[2000,13000] and stage['baseline']==[102000,113000]
    assert stage['application']==app and result['application_scope']['status']=='confirmed'
    assert [e['target']['kind'] for e in result['matched_events']]==['resume','focus_change']
    assert result['captures']==[target,baseline]
    assert not result['application_difference'] and not result['event_differences']


def test_app_scope_rejects_ambiguous_process_and_keeps_actual_mismatch():
    app='com.example.abcdefghijklmn'
    comm='.abcdefghijklmn'
    markers=[(1,'resume','Main','lifecycle'),(8,'focus_gain','Main','window')]
    target=_app_capture('target',1000,'android',(app,10,markers))
    baseline=_app_capture('baseline',101000,'android',(comm,20,markers),(comm,21,markers))
    result=_compare(target,baseline,application=app)
    assert result['application_scope']['baseline']['status']=='ambiguous'
    assert not result['matched_events'] and not result['segments']
    baseline=_app_capture('baseline',101000,'android',('com.example.chat',20,markers))
    result=_compare(target,baseline,application=app)
    assert result['application_difference'] and not result['segments']
    assert result['application_scope']['status']=='different_identity'
    assert result['event_differences'][0]['actual_applications']==dict(target=app,baseline='com.example.chat')
    baseline=_app_capture('baseline',101000,'android',('org.example.abcdefghijklmn',20,markers))
    result=_compare(target,baseline,application=comm)
    assert result['application_scope']['status']=='different_identity'
    assert result['application_difference'] and not result['segments']


@pytest.mark.parametrize('layer', ['android', 'guest', 'harmony'])
def test_operation_app_identity_normalizes_proc_comm_without_rewriting_evidence(layer):
    app = 'com.example.activity.decoder'
    comm = app[-15:]
    assert not comm.startswith('.')
    markers = [(1, 'resume', 'Main', 'lifecycle'), (8, 'focus_gain', 'Main', 'window')]
    target = _app_capture('target', 1000, layer, (app, 10, markers))
    baseline = _app_capture('baseline', 101000, layer, (comm, 20, markers))
    result = _compare(target, baseline, application=app)
    assert result['application_scope']['status']=='confirmed'
    assert not result['application_difference'] and not result['event_differences']
    assert result['captures']==[target, baseline]
    unscoped = _compare(target, baseline)
    assert not unscoped['application_difference'] and not unscoped['event_differences']

    baseline = _app_capture('baseline', 101000, layer, ('com.example.other', 20, markers))
    target['events'][-1].update(application=comm, activation=True)
    result = _compare(target, baseline, application=app)
    assert result['application_scope']['status']=='different_identity'
    assert result['application_difference']
    assert result['event_differences'][0]['actual_applications']==dict(target=app, baseline='com.example.other')


def test_scoped_input_uses_explicit_recipient_without_admitting_other_apps():
    app='com.ss.android.ugc.aweme.lite'
    comm='.ugc.aweme.lite'
    markers=[(1,'resume','Main','lifecycle'),(12,'focus_gain','Main','window')]
    captures=[_app_capture('target',1000,'guest',(app,10,markers)),
              _app_capture('baseline',101000,'guest',(comm,20,markers))]
    for capture in captures:
        start=capture['start_ns']
        dispatcher=_app_capture(capture['side'],start,'guest',
                                (app,0,[(4,'touch','Main','input')]),
                                ('org.example.ugc.aweme.lite',0,[(8,'touch','Other','input')]))
        for event in dispatcher['events']:
            event.update(phase='dispatch',thread_id=99)
        capture['events'][1:1]=dispatcher['events']
    result=_compare(*captures,application=comm)
    [stage]=result['segments']
    assert stage['target']==[2000,13000]
    bound=[event['target'] for event in result['matched_events'] if event['target']['phase']=='dispatch']
    assert [event['application'] for event in bound]==[app]


def test_scoped_stage_keeps_app_divergence_and_confirmed_replacement():
    resume=(1,'resume','Main','lifecycle')
    focus=(3,'focus_gain','Main','window')
    touch=(16,'touch','Main','input')
    stop=(20,'stop','Main','lifecycle')
    app='com.example.app'
    common=[resume,focus,touch,stop]
    for replacement in (False,True):
        if replacement:
            target=_app_capture('target',1000,'guest',(app,10,common),
                                ('com.example.video',11,[(8,'resume','','lifecycle')]))
            baseline=_app_capture('baseline',101000,'guest',(app,20,common),
                                  ('com.example.chat',21,[(8,'resume','','lifecycle')]))
        else:
            target=_app_capture('target',1000,'guest',(app,10,[resume,focus,(8,'focus_loss','Main','window'),touch,stop]))
            baseline=_app_capture('baseline',101000,'guest',(app,20,common))
        result=_compare(target,baseline,application=app)
        assert [row['target'] for row in result['segments']]==(
            [[2000,4000],[17000,21000]] if replacement else [[2000,21000]])
        [gap]=result['event_differences']
        if replacement:
            assert gap['actual_applications']==dict(target='com.example.video',baseline='com.example.chat')
        else:
            assert gap['target'][0]['kind']=='focus_loss'


def test_split_opening_middle_and_closing_and_clip_without_crossing(tmp_path):
    plan = make_plan()
    common_start = [(1,'resume','Main','lifecycle'), (6,'focus_gain','Main','window')]
    common_end = [(16,'touch','Main','input'), (25,'focus_gain','Main','window')]
    targets = [(0,'start','','lifecycle'), *common_start, (9,'focus_loss','Main','window'), *common_end]
    baselines = [*common_start, *common_end, (28,'stop','','lifecycle')]
    plan.operation['startup_state_comparison'] = dict(executions=[
        dict(source_id=f'shared-{side}', side=side, state=state, scope=dict(test_case_execution_id='shared'))
        for side,state in (('target','cold'), ('baseline','hot'))])

    def align(a,b,bounds,*,operation_boundaries):
        assert bounds=={a:(1000,31000),b:(101000,131000)}
        return _compare(_capture('target',bounds[a][0],targets), _capture('baseline',bounds[b][0],baselines))

    flow = review_execution_flow(plan, align, high_level_behavior=True)
    execution = flow['executions'][0]
    assert execution['status']=='comparable'
    assert [x['position'] for x in execution['behavior']['event_differences']]==['opening','between','closing']
    assert flow['windows']=={'shared-target':[[2000,7000],[17000,26000]],
                            'shared-baseline':[[102000,107000],[117000,126000]]}
    for side, start in (('target',1000),('baseline',101000)):
        source = f'shared-{side}'
        for label, offset in (('late',18_000),('gap',8_000)):
            identity=f'{side}-{label}'
            plan.rows[identity]=dict(plan.rows[source],observation_id=identity,
                start_ns=start+offset,end_ns=start+offset+1000)
            if side=='target':
                plan.targets.append(identity)
    plan.candidates['target-late']='shared-baseline'
    scoped = limit_to_comparable_flow(plan,flow)
    assert 'target-gap' not in scoped.rows and 'target-late' not in scoped.candidates
    scoped.reviews['shared-target']=dict(candidate_observation_id='shared-baseline')
    inputs = IntervalInputs(scoped.rows,scoped.sources,scoped.reviews,scoped.operation,scoped.operation_scopes,
                            admitted_ranges=scoped.admitted_ranges,admitted_stages=scoped.admitted_stages)
    groups, errors = plan_interval_groups(inputs,scoped.targets)
    assert not errors
    assert [[(w['export_start_ns'],w['export_end_ns']) for w in group['windows']] for group in groups]==[
        [(2000,7000),(102000,107000)], [(17000,26000),(117000,126000)]]
    for side, offsets in (('target',(3,9,19)),('baseline',(103,109,119))):
        source = tmp_path/f'{side}.ftrace'
        source.write_text(''.join(f' app-1 ( 1) [000] .... 0.{offset:06d}: tracing_mark_write: I|1|{marker}\n'
            for offset,marker in zip(offsets,('opening_marker','excluded_marker','closing_marker'))), encoding='utf8')
        for group, marker in zip(groups,('opening_marker','closing_marker')):
            window = next(w for w in group['windows'] if w['side']==side)
            clip = tmp_path/f'{side}-{marker}.ftrace'
            export_window(dict(path=str(source),format='text_ftrace'),clip,
                          window['export_start_ns'],window['export_end_ns'])
            text = clip.read_text('utf8')
            assert marker in text and 'excluded_marker' not in text
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert all(text in summary+details for text in ('开头','中段','收尾','采集证据不足','执行对照明细'))


@pytest.mark.parametrize(('basis','truncated','divergence','has_tail'), [
    ('operation_list',False,False,True),
    ('capture_envelope',False,False,False),
    ('operation_list',True,False,False),
    ('operation_list',False,True,False),
])
def test_verified_operation_boundaries_handoff_tail_only_without_gap(basis,truncated,divergence,has_tail):
    plan = make_plan()
    app = 'com.example.app'
    plan.operation['app_name'] = app
    for scope in plan.operation_scopes:
        scope['application_name'] = app
        scope['operation_window_basis'] = basis
    if truncated:
        plan.sources['shared-target']['trace_end_ns'] = 24_000
    tail = dict(plan.rows['shared-target'],observation_id='tail',start_ns=20000,end_ns=22000)
    plan.rows['tail'] = tail
    plan.targets.append('tail')
    plan.rows['crossing'] = dict(tail,observation_id='crossing',start_ns=12000,end_ns=14000)
    common = [(1,'resume','Main','lifecycle'),(12,'focus_change','','window')]

    def align(a,b,bounds,*,operation_boundaries):
        captures = []
        for side, sid in (('target',a),('baseline',b)):
            start, end = bounds[sid]
            markers = [*common,(17,'pause','','lifecycle')] if side=='target' and divergence else common
            capture = _app_capture(side,start,'android',(app,1,markers))
            captures.append(dict(capture,source_id=sid,end_ns=end,operation_boundaries=operation_boundaries[sid]))
        return _compare(*captures,application=app)

    flow = review_execution_flow(plan,align,high_level_behavior=True)
    execution = flow['executions'][0]
    scoped = limit_to_comparable_flow(plan,flow)
    assert ('tail' in scoped.rows)==has_tail
    # The whole frame is covered exactly when the verified tail touches the focus boundary.
    assert ('crossing' in scoped.rows) == has_tail
    stages = [(row['start']['target']['kind'],row['end']['target']['kind']) for row in flow['stages']]
    assert (('focus_change','operation_end') in stages)==has_tail
    expected = [('operation_start','resume'),('resume','focus_change')] if basis=='operation_list' and not truncated else [
        ('resume','focus_change')]
    assert stages==expected+([('focus_change','operation_end')] if has_tail else [])
    if has_tail:
        assert flow['stages'][-1]['windows']['shared-target']==[13000,31000]
        assert execution['comparable_counts']==dict(target=3,baseline=1)
        assert flow['stages'][-1]['end']['target']['evidence'][0]['boundary']['basis']=='operation_list'
    if truncated:
        assert execution['operation_boundaries']['shared-target']['reason']=='operation_trace_truncated'
    if basis=='capture_envelope':
        assert execution['operation_boundaries']['shared-target']['reason']=='operation_list_boundary_unavailable'


def test_actual_app_mismatch_and_incomplete_capture():
    markers = [(1,'resume','Main','lifecycle'), (2,'focus_gain','Main','window')]
    target = _capture('target',1000,markers,'com.example.video')
    baseline = _capture('baseline',101000,markers,'com.example.chat')
    comparison = _compare(target,baseline)
    assert comparison['application_difference'] and not comparison['segments']
    notes = ''.join(render_behavior([dict(execution_id='test01',behavior=comparison)]))
    assert '两侧实际运行的应用不同' in notes
    assert 'com.example.video' in notes and 'com.example.chat' in notes
    assert '疑似跑错应用' not in notes
    comparison = _compare(target,_capture('baseline',101000,[]))
    assert not comparison['application_difference'] and not comparison['segments']


def test_reordered_events_and_single_anchor():
    resume=(1,'resume','Main','lifecycle')
    first = [(2,'focus_gain','Main','window'),(3,'touch','Main','input')]
    second = [(2,'touch','Main','input'),(3,'focus_gain','Main','window')]
    result = _compare(_capture('target',1000,[resume,*first]), _capture('baseline',101000,[resume,*second]))
    assert result['order_difference']
    result = _compare(_capture('target',1000,[resume,*first,(5,'pause','','lifecycle')]),
                      _capture('baseline',101000,[resume,*second]))
    assert result['order_difference'] and len(result['order_changes'])==1
    result = _compare(_capture('target',1000,[resume]), _capture('baseline',101000,[resume]))
    assert len(result['matched_events'])==1 and not result['segments']


def test_ambiguous_repeat_does_not_create_a_stage():
    resume = (1,'resume','Main','lifecycle')
    end = (12,'stop','Main','lifecycle')
    repeated = [(offset,'focus_gain','Main','window') for offset in (4,6)]
    target = _capture('target',1000,[resume,*repeated,end])
    baseline = _capture('baseline',101000,[resume,(5,'focus_gain','Main','window'),end])
    result = _compare(target,baseline)
    assert not result['segments']
    assert result['event_differences'][0]['status']=='ambiguous_alignment'


@pytest.mark.parametrize(('layer', 'focus'), [
    ('android', 'MSG_WINDOW_FOCUS_CHANGED'), ('guest', 'MSG_WINDOW_FOCUS_CHANGED'),
    ('harmony', 'H:onWindowFocusChanged'),
])
def test_summary_keeps_application_behavior_difference_without_comparable_frames(layer, focus):
    app = 'com.example.app'
    resume = (1, 'resume', 'Main', 'lifecycle')
    stop = (12, 'stop', 'Main', 'lifecycle')
    target = _app_capture('target', 1000, layer, (app, 1, [
        resume, (4, 'focus_change', 'Main', 'window'), (6, 'focus_change', 'Main', 'window'), stop]))
    baseline = _app_capture('baseline', 101000, layer, (app, 2, [resume]))
    for event in target['events'][1:3]:
        event['trace_point'] = focus
        event['evidence'][0]['trace_point'] = focus
    behavior = _compare(target, baseline, application=app)
    assert not behavior['segments']
    flow = dict(basis='operation_behavior/1', windows={}, executions=[
        dict(execution_id='1.2.3.4', counts=dict(target=3, baseline=1), behavior=behavior,
             status='unverified', reason='operation_trace_coverage', source_ids=dict(target=[], baseline=[]),
             duration_comparison=dict(target_ns=2_100_000_000, baseline_ns=2_000_000_000,
                                      delta_ns=100_000_000, suspected=False))])
    summary, details = render_sections(
        operation=dict(target_count=3, baseline_count=1, count_comparison_available=True), execution_flow=flow)
    assert '执行对照明细' in details
    assert '操作时长目标 2.100 秒、基线 2.000 秒，相差 +0.100 秒。' in details
    assert '两侧操作的同阶段范围待核实' in details
    assert '高层行为证据' not in summary + details
    observation = f'<code>{focus}</code>'
    assert observation in details and observation not in summary
    assert '目标观测到 2 次，基线侧采集证据不足' in details
    assert '缺少对应的阶段耗时' in summary


@pytest.mark.parametrize('layer',['android','guest','harmony'])
def test_local_window_difference_keeps_stage_between_verified_app_boundaries(layer):
    app='com.example.app'
    start=(1,'resume','Main','lifecycle')
    stop=(12,'stop','Main','lifecycle')
    target=_app_capture('target',1000,layer,(app,1,[
        start,(5,'focus_change','Main','window'),stop]))
    baseline=_app_capture('baseline',101000,layer,(app,2,[start,(20,*stop[1:])]))
    result=_compare(target,baseline,application=app)
    [stage]=result['segments']
    assert (stage['target_ns'],stage['baseline_ns'])==(11000,19000)
    assert result['event_differences'][0]['counts'][0]['target']==1

    target['events'][1].update(kind='pause',category='lifecycle')
    structural=_compare(target,baseline,application=app)
    assert structural['event_differences'] and not structural['segments']

def test_event_absence_requires_coverage_of_its_own_category():
    resume = (1,'resume','Main','lifecycle')
    target = _capture('target',1000,[resume,(2,'focus_gain','Main','window')])
    baseline = _capture('baseline',101000,[resume])
    baseline['coverage']=[dict(layer='android',category='lifecycle',status='complete',
                               start_ns=101000,end_ns=131000)]
    [difference] = _compare(target,baseline)['event_differences']
    [count] = difference['counts']
    assert count['target']==1 and count['baseline']==0 and not count['baseline_coverage_complete']
    baseline['coverage'].append(dict(baseline['coverage'][0],category='window'))
    [difference] = _compare(target,baseline)['event_differences']
    assert difference['counts'][0]['baseline_coverage_complete']


def test_coarse_and_named_resume_confirm_presence_without_mixing_time_boundaries():
    target = _capture('target',1000,[(1,'resume','Main','lifecycle'),(2,'stop','Main','lifecycle')])
    baseline = _capture('baseline',101000,[(1,'resume','','lifecycle'),(2,'stop','Main','lifecycle')])
    result = _compare(target,baseline)
    assert len(result['matched_events'])==2
    assert not result['event_differences'] and not result['segments'] and not result['milestones']
    baseline['events'][0].update(name='Main', trace_point='performResume:Main')
    target['events'][0]['trace_point']='activityResume'
    result = _compare(target,baseline)
    assert len(result['matched_events'])==2 and not result['segments']


def test_android_input_and_nested_resume_deduplicate(tmp_path: Path):
    trace = tmp_path/'input.ftrace'
    marks = ['B|100|activityStart','E|100','B|100|performStart:com.example.app.MainActivity','E|100',
             'B|100|activityResume','B|100|performResume:com.example.app.MainActivity','E|100','E|100',
             'B|100|receive ACTION_DOWN pointerId=0','E|100','B|100|receive ACTION_MOVE pointerId=0',
             'E|100','B|100|receive ACTION_CANCEL pointerId=0','E|100','B|100|MSG_WINDOW_FOCUS_CHANGED','E|100',
             'B|100|receive ACTION_DOWN pointerId=1','E|100','B|100|receive ACTION_UP pointerId=1','E|100']
    trace.write_text(''.join(f' com.example.app-100 (  100) [000] .... 1.{i:06d}: tracing_mark_write: {mark}\n'
                             for i,mark in enumerate(marks,1)), encoding='utf8')
    result = _native(dict(schema='native-summary-frame-scan-request/1',
        source=dict(path=str(trace), format='text_ftrace', source_id='source', platform='android'),
        configuration={}, start_ns=1_000_000_000, end_ns=1_001_000_000, thread_id=0, operation_behavior_only=True))
    start, resume, cancelled, focus, touch = result['events']
    assert start['name']=='com.example.app.MainActivity' and len(start['evidence'])==2
    assert resume['name']=='com.example.app.MainActivity' and len(resume['evidence'])==2
    assert cancelled['kind']=='touch_cancelled' and len(cancelled['evidence'])==3
    assert focus['kind']=='focus_change' and not focus['activation']
    assert touch['kind']=='touch' and len(touch['evidence'])==2
    assert all(row['status'] in ('partial','unknown') for row in result['coverage'])


@pytest.mark.parametrize(('platform','focus','resume'), [
    ('android','MSG_WINDOW_FOCUS_CHANGED','activityResume'),
    ('guest','MSG_WINDOW_FOCUS_CHANGED','activityResume'),
    ('harmony','H:onWindowFocusChanged','H:JsUIAbility::OnForeground()'),
])
def test_summary_reads_instant_application_events_from_shared_store(tmp_path, capfd, platform, focus, resume):
    from perfsage.vnext.summary_sources import SummarySourceInputs

    trace = tmp_path/'instant.ftrace'
    trace.write_text(
        f'app-100 (100) [000] .... 1.000001: tracing_mark_write: B|100|{resume}\n'
        'app-100 (100) [000] .... 1.000002: tracing_mark_write: E|100\n'
        f'worker-101 (100) [000] .... 1.000003: tracing_mark_write: C|100|{focus}:false\n'
        f'app-100 (100) [000] .... 1.000004: tracing_mark_write: C|200|{focus}:false\n'
        f'app-100 (100) [000] .... 1.000005: tracing_mark_write: C|100|{focus}:true\n',
        encoding='utf-8')
    source = dict(source_id='source', side='target', status='observed',
                  path=str(trace), format='text_ftrace', platform=platform)
    inputs = SummarySourceInputs(tmp_path, dict(sources=[source], config={}))
    request = dict(schema='native-summary-frame-scan-request/1', source=source, configuration={},
                   start_ns=1_000_000_000, end_ns=1_001_000_000, thread_id=0, operation_behavior_only=True)
    windows = [
        dict(id='outer', start_ns=request['start_ns'], end_ns=request['end_ns']),
        dict(id='inner', start_ns=1_000_002_000, end_ns=1_000_005_000,
             startup_frames=[dict(observation_id='frame', thread_id=100, start_ns=1_000_002_000)]),
    ]
    with inputs.cached():
        batch = inputs.operation_behavior_batch('source', windows, lambda:None)
        log = capfd.readouterr().err
        assert log.count('[native_summary_behavior_catalogue]') == 1
        assert '[native_summary_shared_store_build]' not in log
        for window in windows:
            query = dict(request, **{key: value for key,value in window.items() if key != 'id'})
            assert batch[window['id']] == inputs.execute(query, cancelled=lambda:False)
        results = [inputs.execute(dict(request, operation_scoped_facts=scoped), cancelled=lambda:False)
                   for scoped in (True, True, False)]
        assert results[0] == results[1] == results[2]
        for result in results:
            resume_event, focus_event = result['events']
            assert (resume_event['kind'],focus_event['kind']) == ('resume','focus_gain')
            point, = focus_event['evidence']
            assert point['timestamp_ns'] == point['end_ns'] == 1_000_005_000
        assert all(event['timestamp_ns'] < windows[1]['end_ns'] for event in batch['inner']['events'])
        measured = inputs.operation_behavior_batch('source', [dict(windows[0], measure='behavior_sequence')], lambda:None)
        before, after = measured['outer']['events']
        assert measured['outer']['behavior_sequence'] == [dict(layer=before['layer'],
            **{'from':before['category'], 'to':after['category']}, first_event=0, second_event=1,
            elapsed_ns=after['timestamp_ns']-before['timestamp_ns'])]


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
def test_startup_bind_prefix_matches_independent_frames(tmp_path, platform):
    from perfsage.vnext.summary_sources import SummarySourceInputs

    path = tmp_path/'binds.ftrace'
    path.write_text(
        'app-100 (100) [000] .... 1.000001: print: B|100|bindApplication\n'
        'app-100 (100) [000] .... 1.000002: print: E\n'
        'app-100 (100) [000] .... 1.000003: print: B|100|work\n'
        'app-100 (100) [000] .... 1.000004: print: E\n'
        'app-100 (100) [000] .... 1.000005: print: B|100|bindApplication\n'
        'app-100 (100) [000] .... 1.000006: print: E\n'
        'peer-200 (200) [001] .... 1.000007: print: B|200|work\n'
        'peer-200 (200) [001] .... 1.000008: print: E\n', encoding='utf-8')
    source = dict(source_id='trace', side='target', path=str(path), format='text_ftrace',
                  status='observed', platform=platform)
    inputs = SummarySourceInputs(tmp_path, dict(sources=[source], config={}))
    # A bind at exactly the frame start only applies to the next frame.
    frames = [dict(observation_id=str(i), start_ns=1_000_000_000 + us*1000, thread_id=tid, platform='aosp')
              for i, (tid, us) in enumerate([(100, 1), (100, 3), (100, 5), (100, 6),
                                             (100, 7), (100, 5), (200, 7), (100, 7)])]
    windows = [dict(id=name, start_ns=start, end_ns=1_000_009_000, startup_frames=frames)
               for name, start in [('operation', 1_000_000_000), ('repeat', 1_000_001_000)]]
    with inputs.cached():
        batch = inputs.operation_behavior_batch('trace', windows, lambda:None)
        expected = [inputs.operation_behavior_batch('trace', [dict(windows[0], startup_frames=[f])],
                                                     lambda:None)['operation']['startup_frame_evidence'][0]
                    for f in frames]
    assert [row.get('marker_source_line') for row in expected] == [None, 1, 1, 5, 5, 1, None, 5]
    for window in windows:
        assert batch[window['id']]['startup_frame_evidence'] == expected


def test_summary_behavior_catalogue_preserves_native_sys_sources(tmp_path,capfd):
    from perfsage.vnext.summary_sources import SummarySourceInputs
    from test_sys_native_facts import capture,sw

    path=capture(tmp_path/'behavior.sys',[
        (1,'sched_switch',100,sw(0,100)),
        (2,'print',100,dict(buf='B|100|H:JsUIAbility::OnForeground()')),
        (3,'print',100,dict(buf='C|100|H:onWindowFocusChanged:true')),
        (4,'print',100,dict(buf='E')),
        (5,'sched_switch',100,sw(100,0)),
        ],names={100:'com.example.app'},processes={100:100})
    source=dict(source_id='trace',side='target',path=str(path),format='openharmony_sys',
                status='observed',platform='harmony')
    inputs=SummarySourceInputs(tmp_path,dict(sources=[source],config={}))
    request=dict(schema='native-summary-frame-scan-request/1',source=source,configuration={},
        start_ns=1_000_000_000,end_ns=1_001_000_000,thread_id=0,operation_behavior_only=True)
    with inputs.cached():
        batch=inputs.operation_behavior_batch('trace',
            [dict(id='sys',start_ns=request['start_ns'],end_ns=request['end_ns'])],lambda:None)
        scoped=inputs.execute(dict(request,operation_scoped_facts=True),cancelled=lambda:False)
        assert scoped==inputs.execute(request,cancelled=lambda:False)==batch['sys']
    assert [row['kind'] for row in scoped['events']]==['resume','focus_gain']
    assert capfd.readouterr().err.count('[native_summary_behavior_catalogue]')==1


@pytest.mark.parametrize('platform', ['guest', 'aosp', 'harmony'])
def test_startup_prefix_batch_uses_whole_sys_catalogue_and_matches_full_store(tmp_path, capfd, platform):
    from perfsage.vnext.summary_sources import SummarySourceInputs
    from test_sys_native_facts import capture, sw

    marker = 'H:JsUIAbility::OnStart()' if platform == 'harmony' else 'bindApplication'
    path = capture(tmp_path/'prefix.sys', [
        (1000, 'sched_switch', 100, sw(0, 100)),
        (2000, 'print', 100, dict(buf=f'B|100|{marker}')),
        (3000, 'print', 100, dict(buf='E')),
        (9000, 'sched_switch', 100, sw(100, 0)),
    ], names={100:'com.example.app'}, processes={100:100})
    source = dict(source_id='trace', side='target', path=str(path), format='openharmony_sys',
                  status='observed', platform=platform)
    inputs = SummarySourceInputs(tmp_path, dict(sources=[source], config={}))
    window = dict(start_ns=1_000_004_000, end_ns=1_000_009_000, startup_frames=[
        dict(observation_id='frame', thread_id=100, start_ns=1_000_007_000, platform=platform)])
    request = dict(schema='native-summary-frame-scan-request/1', source=source, configuration={},
                   thread_id=0, operation_behavior_only=True, **window)
    with inputs.cached():
        batch = inputs.operation_behavior_batch('trace', [dict(window, id='prefix')], lambda:None)
        scoped = inputs.execute(dict(request, operation_scoped_facts=True), cancelled=lambda:False)
        log = capfd.readouterr().err
        assert log.count('[native_summary_behavior_catalogue]') == 1
        assert '[native_summary_shared_store_build]' not in log
        full = inputs.execute(request, cancelled=lambda:False)
        assert '[native_summary_shared_store_build]' in capfd.readouterr().err
        assert batch['prefix'] == scoped == full
        finding, = scoped['startup_frame_evidence']
        if platform == 'harmony':
            assert finding['activation_ns'] == 1_000_002_000
        else:
            assert finding['marker_ns'] == 1_000_002_000


@pytest.mark.parametrize('loss', [
    'sched_switch: prev_comm=init prev_pid=9 prev_prio=120 prev_state=bad ==> next_comm=app next_pid=100 next_prio=120',
    'cpu_frequency: state=invalid cpu_id=0',
])
def test_startup_catalogue_checks_payload_loss_even_after_an_ordinary_catalogue(tmp_path, capfd, loss):
    from perfsage.vnext.summary_sources import SummarySourceInputs

    path = tmp_path/'damaged.ftrace'
    path.write_text(
        'init-9 (9) [000] .... 0.010000: sched_process_fork: comm=init pid=9 child_comm=app child_pid=100\n'
        f'init-9 (9) [000] .... 0.050000: {loss}\n'
        'app-100 (100) [000] .... 0.300000: print: B|100|H:JsUIAbility::OnForeground\n'
        'app-100 (100) [000] .... 0.301000: print: E\n'
        'app-100 (100) [000] .... 0.600000: print: B|100|H:OnVsyncEvent now:600000000 vsyncId:45\n'
        'app-100 (100) [000] .... 0.601000: print: E\n', encoding='utf-8')
    source = dict(source_id='trace', side='target', path=str(path), format='text_ftrace',
                  status='observed', platform='harmony')
    inputs = SummarySourceInputs(tmp_path, dict(sources=[source], config={}))
    window = dict(id='a', start_ns=200_000_000, end_ns=700_000_000)
    frames = [dict(observation_id='f', thread_id=100, start_ns=600_000_000, platform='harmony')]
    request = dict(schema='native-summary-frame-scan-request/1', source=source, configuration={},
                   start_ns=window['start_ns'], end_ns=window['end_ns'], thread_id=0,
                   operation_behavior_only=True, startup_frames=frames)
    with inputs.cached():
        inputs.operation_behavior_batch('trace', [window], lambda:None)
        startup = inputs.operation_behavior_batch('trace', [dict(window, startup_frames=frames)], lambda:None)['a']
        log = capfd.readouterr().err
        assert log.count('[native_summary_behavior_catalogue]') == 2
        assert '[native_summary_shared_store_build]' not in log
        assert startup == inputs.execute(request, cancelled=lambda:False)
    assert startup['trace_integrity']['status'] == 'loss_observed'
    assert startup['startup_frame_evidence'][0]['state'] == 'unknown'


@pytest.mark.parametrize(('platform','focus','resume'), [
    ('android','MSG_WINDOW_FOCUS_CHANGED','activityResume'),
    ('guest','MSG_WINDOW_FOCUS_CHANGED','activityResume'),
    ('harmony','H:onWindowFocusChanged','H:JsUIAbility::OnForeground()'),
])
def test_directionless_focus_stays_observation_until_app_has_positive_evidence(tmp_path, platform, focus, resume):
    def capture(side, app, callbacks):
        trace = tmp_path/f'{side}.ftrace'
        marks = [mark for point in callbacks for mark in (f'B|100|{point}','E|100')]
        trace.write_text(''.join(f' {app}-100 ( 100) [000] .... 1.{i:06d}: tracing_mark_write: {mark}\n'
                                 for i,mark in enumerate(marks,1)), encoding='utf8')
        return dict(_native(dict(schema='native-summary-frame-scan-request/1',
            source=dict(path=str(trace),format='text_ftrace',source_id=side,platform=platform),
            configuration={},start_ns=1_000_000_000,end_ns=1_001_000_000,thread_id=0,
            operation_behavior_only=True)),side=side)

    target = capture('target','com.example.one',[focus,focus])
    baseline = capture('baseline','com.example.two',[focus,focus])
    for result in (target,baseline):
        assert [(event['kind'], event['activation']) for event in result['events']]==[('focus_change',False)]*2
        assert result['applications'][0]['role']=='observed_activity'
        assert not actual_applications(result)
    result = _compare(target,baseline,application='com.example.one')
    assert not result['application_difference']
    assert all('actual_applications' not in gap for gap in result['event_differences'])
    text = ''.join(render_behavior([dict(execution_id='E1',behavior=result)]))
    assert '实际运行的应用待核实' in text
    assert '两侧实际运行的应用不同' not in text

    baseline = capture('baseline','com.example.one',[focus,focus])
    for side in (target,baseline):
        side['operation_boundaries'] = dict(status='verified',start_ns=side['start_ns'],end_ns=side['end_ns'])
    result = _compare(target,baseline,application='com.example.one')
    assert result['application_scope']['status']=='unverified'
    assert not result['segments'] and not result['matched_events']

    target = capture('target','com.example.one',[resume,focus])
    result = _compare(target,baseline,application='com.example.one')
    assert not result['application_difference'] and not result['segments']
    assert actual_applications(result['captures'][0])==['com.example.one']
    assert not actual_applications(result['captures'][1])

    baseline = capture('baseline','com.example.one',[resume,focus])
    result = _compare(target,baseline,application='com.example.one')
    [stage] = result['segments']
    assert stage['start']['target']['activation']
    assert stage['end']['target']['kind']=='focus_change' and not stage['end']['target']['activation']

    baseline = capture('baseline','com.example.two',[resume,focus])
    assert _compare(target,baseline,application='com.example.one')['application_difference']


def test_focus_gain_and_loss_keep_their_direction(tmp_path):
    trace = tmp_path/'focus.ftrace'
    marks = ['B|100|onWindowFocusChanged: true','E|100',
             'B|100|onWindowFocusChanged: false','E|100']
    trace.write_text(''.join(f' com.example.app-100 ( 100) [000] .... 1.{i:06d}: tracing_mark_write: {mark}\n'
                             for i,mark in enumerate(marks,1)), encoding='utf8')
    capture = _native(dict(schema='native-summary-frame-scan-request/1',
        source=dict(path=str(trace),format='text_ftrace',source_id='target',platform='android'),
        configuration={},start_ns=1_000_000_000,end_ns=1_001_000_000,thread_id=0,operation_behavior_only=True))
    assert [(event['kind'],event['activation']) for event in capture['events']]==[('focus_gain',True),('focus_loss',False)]
    assert actual_applications(capture)==['com.example.app']


def test_saved_focus_activation_is_reinterpreted_without_losing_independent_app_evidence():
    focus = (12,'focus_change','','window')
    target = _app_capture('target',1000,'guest',('com.example.one',10,[focus]))
    baseline = _app_capture('baseline',101000,'guest',('com.example.two',20,[(1,'resume','','lifecycle'),focus]))
    for capture in (target,baseline):
        capture['events'][-1]['activation'] = True
    result = _compare(target,baseline,application='com.example.one')
    saved_target,saved_baseline = result['captures']
    assert not result['application_difference'] and not result['segments']
    assert not actual_applications(saved_target)
    assert actual_applications(saved_baseline)==['com.example.two']
    assert all(not capture['events'][-1]['activation'] for capture in result['captures'])


def test_harmony_nested_window_stage_alias(tmp_path):
    trace = tmp_path/'harmony.ftrace'
    marks = ['B|100|H:virtual void OHOS::AbilityRuntime::JsUIAbility::OnForeground()','E|100',
             'B|100|H:onWindowStageCreate','B|100|H:CallObjectMethod:onWindowStageCreate','E|100','E|100']
    trace.write_text(''.join(f' app-100 (  100) [000] .... 1.{i:06d}: tracing_mark_write: {mark}\n'
                             for i,mark in enumerate(marks,1)), encoding='utf8')
    result = _native(dict(schema='native-summary-frame-scan-request/1',
        source=dict(path=str(trace), format='text_ftrace', source_id='source', platform='harmony'),
        configuration={}, start_ns=1_000_000_000, end_ns=1_001_000_000, thread_id=0, operation_behavior_only=True))
    resume, stage = result['events']
    assert resume['kind']=='resume' and stage['kind']=='onWindowStageCreate'
    assert len(stage['evidence'])==2


@pytest.mark.parametrize(('platform', 'callback', 'conflicting_tgid'), [
    ('android', 'activityResume', 0),
    ('guest', 'activityResume', 0),
    ('harmony', 'H:virtual void OHOS::AbilityRuntime::JsUIAbility::OnForeground()', 0),
    ('guest', 'activityResume', 200),
])
def test_explicit_tgid_takes_precedence_over_fork_parent(tmp_path, platform, callback, conflicting_tgid):
    trace = tmp_path/'fork.ftrace'
    end_tgid = conflicting_tgid or 101
    trace.write_text(
        ' zygote-999 (999) [000] .... 1.000001: sched_process_fork: '
        'parent_comm=zygote parent_pid=999 child_comm=app child_pid=101\n'
        f' app-101 (101) [000] .... 1.000002: tracing_mark_write: B|101|{callback}\n'
        f' app-101 ({end_tgid}) [000] .... 1.000003: tracing_mark_write: E|101\n',
        encoding='utf8')
    result = _native(dict(schema='native-summary-frame-scan-request/1',
        source=dict(path=str(trace), format='text_ftrace', source_id='source', platform=platform),
        configuration={}, start_ns=1_000_000_000, end_ns=1_001_000_000, thread_id=0, operation_behavior_only=True))
    if conflicting_tgid:
        assert not result['applications'] and not result['events']
    else:
        assert [event['kind'] for event in result['events']]==['process_start','resume']
        assert result['applications'][0]['main_thread']['thread_id']==101
