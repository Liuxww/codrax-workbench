import copy
import json

import pytest

from perfsage.vnext.workbench_frame_handoff import (
    _check_selection, bind_final_output, index_business_steps, prepare_handoff, saved_baseline_candidates,
)


def native_flow():
    def event(stamp, tid, line):
        return dict(category='page', phase='request', kind='loadContent', name='pages/Checkout',
                    application='shop', layer='guest', timestamp_ns=stamp,
                    evidence=[dict(thread_id=tid, timestamp_ns=stamp, end_ns=stamp + 2, line=line)])
    captures = [dict(source_id=side, side=side, events=[event(ts, tid, line)])
                for side, ts, tid, line in [('target', 22, 17, 100), ('baseline', 62, 27, 320)]]
    scope = dict(status='confirmed', **{
        cap['side']: dict(application='shop', layer='guest',
                          main_thread=dict(thread_id=cap['events'][0]['evidence'][0]['thread_id']))
        for cap in captures})
    return dict(executions=[dict(execution_id='case-01', event_scope_complete=True,
        behavior=dict(application_scope=scope, captures=captures))])


def request(flow, *, candidate=True):
    clips = [dict(source_id=role, side=role, path=role+'.trace', start_ns=0, end_ns=100,
                  export_start_ns=0, export_end_ns=100, export_receipt=dict(start_ns=0,end_ns=100,complete=True))
             for role in ('target', 'baseline')]
    sources = {clip['side']: dict(sha256=clip['side']+'-sha', frame_platform='auto', platform='harmony')
               for clip in clips}
    def row(side, tid, vsync, start):
        return dict(source_id=side, observation_id=side, thread_id=tid, vsync_id=vsync, start_ns=start,
                    end_ns=start+10, scope=dict(platform='aosp', application_environment='guest', do_frame_start_ns=start, do_frame_end_ns=start+10))
    clue = row('baseline', 27, 42 if candidate else 81, 10 if candidate else 60)
    ref = dict(source_id='baseline', thread_id=27, frame_id=81, start_ns=60, end_ns=70)
    alternatives = saved_baseline_candidates([ref], {}) if candidate else ()
    return prepare_handoff('job', clips, sources, [row('target', 17, 99, 20), clue],
                           alternatives=alternatives, business_steps=index_business_steps(flow))


def test_unique_business_step_follows_final_candidate_without_saved_measurements():
    packet = request(native_flow())
    target, clue = packet['target'], packet['baseline']
    alternative, = packet['baseline_alternatives']
    assert target['platform'] == clue['platform'] == alternative['platform'] == 'guest'
    assert 'business_step' not in clue
    left, right = target['business_step'], alternative['business_step']
    assert left['key'] == right['key'] and left['matches'] == right['matches'] == 1
    assert (left['evidence_ref'], right['evidence_ref']) == ('target#line=100', 'baseline#line=320')
    def selected(side):
        return dict({k: side[k] for k in ('source_id', 'source_version', 'search', 'frame')}, verified=True)
    receipt = dict(schema=packet['schema'], investigation_id='job', receipt_id='r', reason='unique',
                   selection_grade='matched', baseline_clue=clue['frame'], target=selected(target),
                   baseline=selected(alternative), business_step_evidence=[left['evidence_ref'], right['evidence_ref']])
    _check_selection(packet, receipt)
    receipt['baseline'] = selected(clue)
    with pytest.raises(ValueError, match='unique business steps'):
        _check_selection(packet, receipt)


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_reference_frame_uses_its_own_catalogue_callback(platform):
    clips = [dict(side=role, source_id=role, path=role, start_ns=0, end_ns=100,
                  export_start_ns=0, export_end_ns=100, export_receipt=dict(complete=True, start_ns=0, end_ns=100))
             for role in ('target', 'baseline')]
    sources = {clip['side']: dict(sha256=clip['side'], platform=platform) for clip in clips}
    callback = 'receive_vsync' if platform == 'harmony' else 'do_frame'
    scope = dict(platform=platform, **{callback+'_start_ns': 10, callback+'_end_ns': 20})
    target = dict(source_id='target', observation_id='t', thread_id=1, vsync_id=148288,
                  start_ns=10, end_ns=20, scope=scope)
    reference = dict(source_id='baseline', observation_id='b', thread_id=2, vsync_id=72982,
                     start_ns=30, end_ns=60)
    candidate = dict(source_id='baseline', frame_id=72982, thread_id=2, start_ns=40, end_ns=50)
    packet = prepare_handoff('job', clips, sources, [target, reference], alternatives=[
        dict(candidate, thread_id=3), candidate, dict(candidate, start_ns=70, end_ns=80)])
    assert packet['baseline']['frame'] == dict(frame_id=72982, tid=2, start_ns=40, end_ns=50)
    assert 'selection' not in packet


def test_duplicate_named_action_counts_entire_capture_before_callback_filter():
    flow = native_flow()
    cap = flow['executions'][0]['behavior']['captures'][1]
    second = copy.deepcopy(cap['events'][0])
    second.update(timestamp_ns=80)
    second['evidence'][0].update(timestamp_ns=80, end_ns=82, line=350)
    cap['events'].append(second)
    packet = request(flow, candidate=False)
    assert packet['target']['business_step']['matches'] == 1
    assert packet['baseline']['business_step']['matches'] == 2


@pytest.mark.parametrize('case', ['incomplete', 'loss', 'missing_object', 'other_thread', 'open_edge', 'two_actions'])
def test_inadequate_or_ambiguous_native_business_evidence(case):
    flow = native_flow()
    execution = flow['executions'][0]
    cap = execution['behavior']['captures'][0]
    event = cap['events'][0]
    if case == 'incomplete':
        execution['event_scope_complete'] = False
    elif case == 'loss':
        cap['trace_integrity'] = dict(status='loss_observed')
    elif case == 'missing_object':
        event['name'] = ''
    elif case == 'other_thread':
        event['evidence'][0]['thread_id'] = 999
    elif case == 'open_edge':
        event['evidence'][0]['end_ns'] = -1
    else:
        cap['events'].append(dict(event, name='pages/Search'))
    assert 'business_step' not in request(flow)['target']


@pytest.mark.parametrize('repeat,complete,expected', [(False, True, 1), (True, True, 2), (False, False, None)])
def test_fragment_counts_cover_all_sources_and_deduplicate_reused_queries(repeat, complete, expected):
    original = native_flow()['executions'][0]
    a = copy.deepcopy(original)
    b = copy.deepcopy(original)
    a['behavior']['captures'][0].update(start_ns=0, end_ns=50)
    b['behavior']['captures'][0].update(source_id='next-target', start_ns=50, end_ns=100)
    b['behavior']['captures'][0]['events'][0].update(timestamp_ns=72)
    b['behavior']['captures'][0]['events'][0]['evidence'][0].update(timestamp_ns=72, end_ns=74, line=800)
    if not repeat:
        b['behavior']['captures'][0]['events'].clear()
    # Both native queries read the very same baseline. Its source line counts once.
    for part in (a, b):
        part['behavior']['captures'][1].update(start_ns=0, end_ns=100)
    flow = dict(executions=[dict(execution_id='case-01', fragment_comparisons=[a, b],
        fragment_coverage={'target': dict(complete=complete)},
        observed_windows={'target': [0, 50], 'next-target': [50, 100], 'baseline': [0, 100]})])
    packet = request(flow, candidate=False)
    assert (packet['target'].get('business_step') or {}).get('matches') == expected
    if complete:
        assert packet['baseline']['business_step']['matches'] == 1


def test_readback_rejects_changed_or_omitted_frame_platform(tmp_path):
    packet = request(native_flow(), candidate=False)
    def selected(side):
        return dict({k: side[k] for k in ('source_id', 'source_version', 'search', 'frame')}, verified=True)
    receipt = dict(schema=packet['schema'], investigation_id='job', receipt_id='r', reason='reference',
                   selection_grade='reference_only', baseline_clue=packet['baseline']['frame'],
                   target=selected(packet['target']), baseline=selected(packet['baseline']))
    artifact = tmp_path/'root-causes.json'
    for role in ('target', 'baseline', 'paired_target'):
        for value in (None, 'openharmony'):
            final = dict(selection=receipt, target=dict(packet['target']), baseline=dict(packet['baseline']),
                         paired_target=dict(packet['target']))
            if value is None:
                del final[role]['platform']
            else:
                final[role]['platform'] = value
            artifact.write_text(json.dumps(dict(workbench_frame=final)), encoding='utf8')
            with pytest.raises(ValueError, match='frame identity'):
                bind_final_output(dict(investigation_json_path=str(artifact), investigation_json={}), packet, 'target')


def test_unknown_mixed_baseline_search_uses_target_callback_family():
    clips = [dict(source_id=side, side=side, path=side, start_ns=0, end_ns=100,
                  export_start_ns=0, export_end_ns=100, export_receipt=dict(start_ns=0,end_ns=100,complete=True))
             for side in ('target','baseline')]
    row = dict(source_id='target', observation_id='a', thread_id=7, vsync_id=3, start_ns=10, end_ns=30,
               scope=dict(platform='aosp', application_environment='guest',do_frame_start_ns=10,do_frame_end_ns=30))
    sources = {c['source_id']: dict(sha256=c['source_id'], frame_platform='all') for c in clips}
    packet = prepare_handoff('m', clips, sources, [row])
    assert packet['baseline']['platform'] == packet['target']['platform'] == 'guest'
    assert 'frame' not in packet['baseline'] and 'business_step' not in packet['baseline']


@pytest.mark.parametrize('mode,partial,expected', [('frame_duration', False, True),
                        ('frame_duration', True, False), ('frame_interval', False, False)])
def test_legacy_duration_observations_use_native_detector_identity(tmp_path, mode, partial, expected):
    from perfsage.vnext.summary_framewise import FramewisePlan
    scope = dict(platform='aosp', application_environment='guest')
    if partial:
        scope['do_frame_end_ns'] = 50
    row = dict(observation_id='old', source_id='t',side='target', record_kind='frame', metric_kind='jank', start_ns=20, end_ns=50,
               thread_id=9, frame_metrics=dict(vsync_id=10), scope=scope)
    path = tmp_path / 'frozen.jsonl'
    path.write_text(json.dumps(row)+'\n',encoding='utf8')
    source = dict(source_id='t',side='target',sha256='sha')
    manifest = dict(sources=[source],config=dict(jank_detection=dict(mode=mode)))
    plan = FramewisePlan(tmp_path,manifest,dict(operation_id='operation',has_baseline=False),path,[])
    clip = dict(source_id='t',side='target',path='trace',start_ns=0,end_ns=100,export_start_ns=0,export_end_ns=100,
                export_receipt=dict(start_ns=0,end_ns=100,complete=True))
    request = prepare_handoff('old',[clip],plan.sources,[plan.rows['old']])
    assert bool(request) is expected
    if expected:
        assert request['target']['frame'] == dict(frame_id=10,tid=9,start_ns=20,end_ns=50)
        assert 'window' not in request['target']


def test_harmony_frame_in_guest_config_uses_receive_vsync():
    clip = dict(source_id='s', side='target', path='s.trace', start_ns=0, end_ns=100,
                export_start_ns=0, export_end_ns=100, export_receipt=dict(start_ns=0, end_ns=100, complete=True))
    row = dict(source_id='s', observation_id='h', thread_id=80, start_ns=0, end_ns=60,
               scope=dict(platform='openharmony', vsync_id=611, receive_vsync_start_ns=40, receive_vsync_end_ns=60))
    packet = prepare_handoff('h', [clip], {'s': dict(sha256='s1', frame_platform='guest')}, [row])
    assert packet['target']['platform'] == 'openharmony'
    assert packet['target']['frame'] == dict(frame_id=611, tid=80, start_ns=40, end_ns=60)


@pytest.mark.parametrize('source,environment,expected', [
    ({'platform': 'guest'}, None, 'guest'),
    ({'frame_platform': 'guest'}, None, 'guest'),
    ({'platform': 'guest', 'frame_platform': 'all'}, None, 'aosp'),
    ({'platform': 'aosp'}, None, 'aosp'),
    ({'platform': 'guest'}, 'aosp', 'aosp'),
    ({'platform': 'guest'}, 'unknown', 'aosp'),
])
def test_legacy_android_callback_domain_on_both_sides_and_candidates(source, environment, expected):
    clips = [dict(source_id=role, side=role, path=role, start_ns=0, end_ns=100,
                  export_start_ns=0, export_end_ns=100, export_receipt=dict(start_ns=0, end_ns=100, complete=True))
             for role in ('target', 'baseline')]
    sources = {c['side']: dict(source, sha256=c['side']) for c in clips}
    scope = dict(platform='aosp', do_frame_start_ns=10, do_frame_end_ns=20)
    if environment:
        scope['application_environment'] = environment
    rows = [dict(source_id=c['side'], observation_id=c['side'], thread_id=10, vsync_id=1, scope=scope) for c in clips]
    alternative = dict(rows[1], observation_id='alternate', vsync_id=2,
                       scope=dict(scope, do_frame_start_ns=40, do_frame_end_ns=50))
    steps = {('baseline', 10): [(41, 42, 'action', 1, 123)]}
    packet = prepare_handoff('legacy', clips, sources, rows, alternatives=[alternative], business_steps=steps)
    assert packet['target']['platform'] == packet['baseline']['platform'] == expected
    assert [(v['frame']['frame_id'], v['platform']) for v in packet['baseline_alternatives']] == [(2, expected)]


@pytest.mark.parametrize('paired', [False, True])
def test_analyzed_guest_domain_survives_frozen_inputs_and_resume(tmp_path, paired):
    from test_operation_agent_summary import setup
    from perfsage.vnext import operation_agent_summary as ops
    from perfsage.vnext.summary_framewise import FramewisePlan

    context, result = setup(tmp_path, [1], executables=0)
    roles = ['target','baseline'] if paired else ['target']
    imported = [dict(source_id='source-'+side, side=side, sha256=side) for side in roles]
    context.manifest['sources'] = imported
    operation, = ops.select(result['overview'])
    operation['has_baseline'] = paired
    rows = result['findings'].rows
    rows[:] = rows[:1]
    target = rows[0]
    target['scope'].update(platform='aosp', do_frame_start_ns=10, do_frame_end_ns=50)
    target['frame_card']['target']['vsync_id'] = 123
    if paired:
        target['frame_card']['baseline'] = dict(source_id='source-baseline', observation_id='b', vsync_id=9,
            start_ns=0, end_ns=500, thread_id=3, scope=dict(target['scope']))
    clips = [dict(s, path=s['side'], start_ns=0, end_ns=500, export_start_ns=0, export_end_ns=500,
                  export_receipt=dict(start_ns=0, end_ns=500, complete=True)) for s in imported]

    def prepare(platform):
        result['sources'] = [dict(s, frame_platform=platform) for s in imported]
        paths = ops._prepare(context, result, [operation], lambda:None, root=tmp_path/'inputs')
        plan = FramewisePlan(tmp_path, context.manifest, operation, paths[operation['operation_id']][0], [])
        packet = prepare_handoff('mock', clips, plan.sources, list(plan.rows.values()))
        return plan, [packet[role]['platform'] for role in roles]

    legacy, before = prepare('all')
    assert before == ['aosp']*len(roles)
    plan, after = prepare('guest')
    assert after == ['guest']*len(roles)
    assert legacy.input_sha256 != plan.input_sha256
    assert 'application_environment' not in target['scope']
    if paired:
        assert 'application_environment' not in target['frame_card']['baseline']['scope']
    identity, = plan.targets
    plan.investigation_scope='all'
    group = dict(id='sample', target_ids=[identity], basis='frame', windows=[])
    saved = dict(target_observation_id=identity, investigation_json=dict(roots=[dict(detail='saved')]))
    plan.restore_frame_reports({identity:legacy._interval_record(group,'succeeded',**saved)},cancelled=lambda:False)
    assert not plan.completed_frames
    plan.restore_frame_reports({identity:plan._interval_record(group,'succeeded',**saved)},cancelled=lambda:False)
    assert identity in plan.completed_frames
    target['scope']['application_environment'] = 'unknown'
    assert prepare('guest')[1][0] == 'aosp'
