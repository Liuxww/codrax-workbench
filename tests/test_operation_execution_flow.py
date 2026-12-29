import json
from types import SimpleNamespace
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from perfsage import native_unit
from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow, review_execution_flow
from perfsage.vnext.operation_evidence import _relative_rows
from perfsage.vnext.operation_ledger import render_sections
from perfsage.vnext.operation_radar import align_operation_events, investigate_capture
from perfsage.vnext.summary_trace_intervals import IntervalInputs, plan_interval_groups


def test_business_steps_use_paired_sources_and_indices_even_when_chronology_differs():
    plan = make_plan()
    del plan.rows['target-only-target']
    a, b = 'shared-target', 'shared-baseline'
    plan.sources['duplicate'] = dict(plan.sources[a], source_id='duplicate')
    for scope in list(plan.operation_scopes):
        scope.update(operation_index=1, operation_name='启动操作 ')
        scope['end_us'] = scope['start_us'] + 5
        offset = 10 if scope['side']=='target' else -10
        if offset < 0:
            scope['start_us'] += 10
            scope['end_us'] += 10
        plan.operation_scopes.extend([
            dict(scope, operation_index=2, start_us=scope['start_us']+offset, end_us=scope['end_us']+offset),
            dict(scope, operation_index=3, start_us=scope['start_us']+20, end_us=scope['end_us']+20)])
    plan.operation_scopes.append(dict(plan.operation_scopes[0],source_id='duplicate'))
    steps={'shared':[dict(source_id=a,peer_source_id=b,operation_index=str(index)) for index in (1,2)]}
    captures=[]
    review_execution_flow(plan, business_steps=steps, plan_capture=captures.append)
    assert captures==[{a:(1000,6000),b:(111000,116000)}, {a:(11000,16000),b:(101000,106000)}]
    flow=review_execution_flow(plan, business_steps=steps)
    assert [item['operation_windows'] for item in flow['executions']]==captures
    assert [item['source_ids'] for item in flow['executions']]==[dict(target=[a],baseline=[b])]*2
    assert review_execution_flow(plan, business_steps={})['windows']=={}


def make_plan():
    case, name = '启动用例', '启动操作'
    operation = dict(test_scene_name=case, atom_scene_operation=name, operation_id='op',
                     target_count=2, baseline_count=1, count_comparison_available=True)
    sources = {}
    rows = {}
    scopes = []
    candidates = {}
    for execution, sides in [('shared', ('target','baseline')), ('target-only', ('target',))]:
        for side in sides:
            identity = f'{execution}-{side}'
            first = 1 if side == 'target' else 101
            sources[identity] = dict(source_id=identity, side=side, test_case_name=case,
                                     test_case_execution_id=execution, trace_start_ns=first*1000,
                                     trace_end_ns=(first+30)*1000, data_directory=side)
            scopes.append(dict(sources[identity], operation_name=name, time_domain='trace',
                               start_us=first, end_us=first+30))
            rows[identity] = dict(observation_id=identity, source_id=identity, side=side,
                                  thread_id=1, metric_kind='jank', count=1,
                                  start_ns=(first+2)*1000, end_ns=(first+4)*1000)
    target, baseline = rows['shared-target'], rows['shared-baseline']
    candidates[target['observation_id']] = baseline['observation_id']
    context = dict(schema='aligned-trace-context/1', basis='paired_key_events',
                   execution_id='shared', operation_key='op')
    for row in (target, baseline):
        source = sources[row['source_id']]
        first = source['trace_start_ns']
        context[row['side']] = dict(source_id=row['source_id'], thread_id=1, start_ns=first,
                                    end_ns=first+10_000, trace_start_ns=first,
                                    trace_end_ns=source['trace_end_ns'])
    target['comparison'] = dict(matched=True,codrax_context=context)
    target_ids = [key for key,value in rows.items() if value['side']=='target']
    return SimpleNamespace(operation=operation, sources=sources, rows=rows, operation_scopes=scopes,
                           targets=target_ids, candidates=candidates, reviews={})


def test_case_catalog_preserves_missing_sides_and_independent_operation_coverage():
    from perfsage.vnext.operation_execution_flow import ExecutionCatalog
    plan = make_plan()
    status = dict(sources=[dict(side=side, data_directory=side, status='succeeded')
                           for side in ('target', 'baseline')])
    plan.sources['unknown'] = dict(source_id='unknown', side='baseline')
    plan.sources['other'] = dict(source_id='other', side='target', test_case_name='other')
    catalog = ExecutionCatalog(plan.sources, (), status).bind(plan.operation['test_scene_name'], plan.operation_scopes)
    expected = review_execution_flow(plan, catalog_status=status)
    assert not expected['catalog_coverage']['baseline']
    first = review_execution_flow(plan, catalog_status=status, case_catalog=catalog)
    assert first == expected
    first['catalog_coverage'].clear()
    assert review_execution_flow(plan, catalog_status=status, case_catalog=catalog) == expected


def test_missing_adapter_reports_why_scopes_are_unavailable():
    plan=make_plan()
    plan.operation_scopes=[]
    flow=review_execution_flow(plan,catalog_status=dict(status='not_installed',operation_files=3))
    assert flow['scope_catalog_status']=='not_installed' and not flow['windows']
    assert flow['executions'][0]['coverage_gaps']['target']['shared-target']=='operation_window_unavailable'
    absent=review_execution_flow(plan,catalog_status=dict(status='not_installed',operation_files=0))
    assert 'scope_catalog_status' not in absent


@pytest.mark.parametrize('confirmed', [False, True])
def test_startup_main_threads_fill_comparable_stages(confirmed):
    plan = make_plan()
    plan.rows.pop('shared-baseline')
    plan.operation['startup_state_comparison'] = dict(executions=[
        dict(side=side, source_id=f'shared-{side}', main_thread_id=thread,
             scope=dict(test_case_execution_id=execution))
        for side, thread, execution in [('target', 11, 'shared'), ('baseline', 22, 'shared'),
                                        ('baseline', 99, 'other')]])
    paired = dict(target='shared-target', baseline='shared-baseline')
    windows = {sid: (source['trace_start_ns'], source['trace_end_ns'])
               for sid, source in plan.sources.items() if sid in paired.values()}
    stage = dict(execution_id='shared', index=0, windows=windows)
    scope = dict(status='unverified')
    expected = dict(zip(paired.values(), (11, 22)))
    if confirmed:
        scope = dict(status='confirmed', target=dict(main_thread=dict(thread_id=31)),
                     baseline=dict(main_thread=dict(thread_id=32)))
        expected = dict(zip(paired.values(), (31, 32)))
    behavior = dict(application_scope=scope, captures=[dict(side=side, source_id=sid)
                                                        for side, sid in paired.items()])
    flow = dict(executions=[dict(execution_id='shared', paired_sources=paired,
                                stages=[stage], behavior=behavior)], stages=[stage],
                windows={sid: [span] for sid, span in windows.items()})

    scoped = limit_to_comparable_flow(plan, flow)

    assert scoped.application_review_threads == expected
    assert scoped.stage_application_review_threads == {('shared', 0, sid): tid
                                                       for sid, tid in expected.items()}


def aligned_events(target, baseline, bounds):
    anchors = [
        {side: dict(kind=kind, name='', timestamp_ns=bounds[sid][0]+offset)
         for side, sid in (('target', target), ('baseline', baseline))}
        for kind, offset in (('start', 0), ('resume', 10_000))
    ]
    return dict(anchors=anchors, matched_events=anchors, event_differences=[],
                application_observed={'target': True, 'baseline': True})


def test_application_mismatch_is_decided_before_comparable_frames_are_admitted(monkeypatch):
    import asyncio

    from perfsage.vnext.operation_behavior_report import application_mismatch_evidence, review_application_name
    from perfsage.vnext.operation_execution_flow import (
        apply_application_review, has_reference_windows, operation_trace_comparable,
    )
    from perfsage.vnext import summary_agent

    plan = make_plan()
    plan.operation['atom_scene_operation'] = 'WhatsApp 启动'
    for scope in plan.operation_scopes:
        scope['operation_name'] = plan.operation['atom_scene_operation']

    def align(target, baseline, windows, *, operation_boundaries):
        return dict(schema='native-operation-behavior-comparison/1', application_difference=True,
            captures=[dict(side=side, trace_integrity={}, applications=[dict(application=app,
                layer='android', role='foreground_candidate')])
                for side, app in [('target', 'com.xingin.xhs'), ('baseline', 'com.whatsapp')]],
            segments=[dict(target=windows[target], baseline=windows[baseline])],
            event_differences=[], matched_events=[])

    async def infer(*args):
        return dict(application='com.whatsapp', cue='WhatsApp')

    def review(executions):
        evidence = list(application_mismatch_evidence(executions))
        result = asyncio.run(review_application_name(plan.operation, evidence, {}, lambda: None))
        apply_application_review(evidence, result)

    monkeypatch.setattr(summary_agent, 'infer_operation_application', infer)
    flow = review_execution_flow(plan, align, high_level_behavior=True, review_applications=review)
    shared = next(item for item in flow['executions'] if item['execution_id'] == 'shared')
    assert shared['reason'] == 'application_mismatch'
    assert shared['counts'] == {'target': 1, 'baseline': 1}
    assert operation_trace_comparable(shared)
    assert not flow['stages'] and not flow['windows'] and not has_reference_windows(flow)
    scoped = limit_to_comparable_flow(plan, flow, allow_operation_search=True)
    assert not scoped.candidates
    assert scoped.operation_search['shared-target'] == {
        'shared-target': shared['observed_windows']['shared-target'],
    }
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert 'data-conclusion-kind="application-mismatch"' in summary
    assert '疑似跑错应用' in summary
    assert '应用与操作事件核对' in details


def test_execution_alignment_queries_two_shared_executions_concurrently():
    plan = make_plan()
    for side in ('target', 'baseline'):
        first, second = f'shared-{side}', f'other-{side}'
        plan.sources[second] = dict(plan.sources[first], source_id=second, test_case_execution_id='other')
        plan.rows[second] = dict(plan.rows[first], source_id=second, observation_id=second)
        scope = next(row for row in plan.operation_scopes if row['source_id'] == first)
        plan.operation_scopes.append(dict(scope, source_id=second, test_case_execution_id='other'))

    ready = Barrier(2, timeout=10)
    def align(target, baseline, bounds):
        ready.wait()
        return aligned_events(target, baseline, bounds)

    expected = review_execution_flow(plan, aligned_events)
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = review_execution_flow(plan, align, source_inputs=SimpleNamespace(query_pool=pool))
    assert result == expected
    assert {row['execution_id'] for row in result['executions'] if row['status']=='comparable'} == {'shared', 'other'}


@pytest.mark.parametrize(('format','catalogue_rejected'),[
    ('text_ftrace',False),('openharmony_sys',False),('text_ftrace',True),('trace_streamer_db',False)])
def test_landmark_only_alignment_defers_full_store(format,catalogue_rejected):
    sources={side:dict(source_id=side,side=side,format=format,path=f'{side}.trace')
             for side in ('target','baseline')}
    calls=[]

    def cached(request, **_):
        calls.append(('store',request['source']['side']))
        return dict(events=[])

    def uncached(request, **_):
        if 'operation_behavior' in request:
            captures=request['operation_behavior']
            assert [capture['source_id'] for capture in captures]==['target','baseline']
            return captures
        calls.append(('landmarks',request['source']['side']))
        if catalogue_rejected:
            raise native_unit.NativeUnitRejected('no catalogue')
        return dict(events=[])

    inputs=SimpleNamespace(shared_store=True,borrow=lambda *_:nullcontext(sources),configuration={},
                           execute=cached,execute_uncached=uncached)
    result=align_operation_events(inputs,'target','baseline',dict(target=(1,10),baseline=(11,20)),
                                  'app',lambda:None,behavior=True,landmarks_without_store=True)
    if catalogue_rejected or format=='trace_streamer_db':
        assert result['reason']=='operation_behavior_followup_pending'
        assert calls==([('landmarks','target')] if catalogue_rejected else [])
    else:
        assert calls==[('landmarks',side) for side in sources]


@pytest.mark.parametrize(('platform','format','resume','focus'),[
    ('aosp','text_ftrace','activityResume','MSG_WINDOW_FOCUS_CHANGED'),
    ('guest','text_ftrace','activityResume','MSG_WINDOW_FOCUS_CHANGED'),
    ('harmony','openharmony_sys','H:JsUIAbility::OnForeground()','H:onWindowFocusChanged'),
])
def test_first_report_landmarks_use_native_catalogue(tmp_path,capfd,platform,format,resume,focus):
    from perfsage.vnext.summary_sources import SummarySourceInputs
    from test_sys_native_facts import capture

    sources=[]
    for side in ('target','baseline'):
        path=tmp_path/(side+('.sys' if format=='openharmony_sys' else '.ftrace'))
        markers=(f'B|100|{resume}','E',f'B|100|{focus}','E')
        if format=='openharmony_sys':
            capture(path,[(i,'print',100,dict(buf=point)) for i,point in enumerate(markers,1)],
                    names={100:'app'},processes={100:100})
        else:
            path.write_text(''.join(f' app-100 (100) [000] .... 1.{i:06d}: tracing_mark_write: {point}\n'
                                    for i,point in enumerate(markers,1)),encoding='utf-8')
        sources.append(dict(source_id=side,side=side,status='observed',platform=platform,format=format,path=str(path)))
    inputs=SummarySourceInputs(tmp_path,dict(sources=sources,config={}))
    with inputs.cached():
        result=align_operation_events(inputs,'target','baseline',
            dict.fromkeys(('target','baseline'),(1_000_000_000,1_001_000_000)),
            'app',lambda:None,behavior=True,landmarks_without_store=True)
    assert [event['target']['trace_point'] for event in result['matched_events']]==[resume,focus]
    log=capfd.readouterr().err
    assert '[native_summary_shared_store_build]' not in log and 'status=saved' not in log


@pytest.mark.parametrize(('platform','format'), [('aosp','text_ftrace'),('guest','text_ftrace'),
                                               ('harmony','openharmony_sys')])
def test_missing_trace_events_are_evidence_gaps_in_operation_queries(tmp_path,platform,format,capfd):
    from perfsage.vnext import operation_resources
    from test_native_parallel_1_sources_scopes import _config
    from test_sys_native_facts import capture

    plan=make_plan()
    side='shared-target'
    trace=tmp_path/('target.sys' if format=='openharmony_sys' else 'target.ftrace')
    if format=='openharmony_sys':
        capture(trace,[(100,'print',1,{'buf':'B|1|unrelated'})])
    else:
        trace.write_text('main-1 [000] .... 1.000000100: tracing_mark_write: B|1|unrelated\n',encoding='utf8')
    source=dict(plan.sources[side],path=str(trace),format=format,platform=platform)
    inputs=SimpleNamespace(run=tmp_path,configuration=_config(),borrow=lambda *args:nullcontext({side:source}))
    flow=review_execution_flow(plan,lambda a,b,bounds,**markers:
        align_operation_events(inputs,a,b,bounds,'app',lambda:None,behavior=True,**markers),high_level_behavior=True)
    shared=next(row for row in flow['executions'] if row['execution_id']=='shared')
    assert shared['status']=='unverified'
    assert shared['coverage_gaps']['target'][side]=='operation_window_no_trace_events'
    assert shared['counts']=={'target':1,'baseline':1}

    receipt=investigate_capture(source,inputs.configuration,'app',1_000,31_000,tmp_path,bounded=True,frames=[])
    assert receipt==dict(status='investigation_incomplete',reason='operation_window_no_trace_events')
    sparse=investigate_capture(source,inputs.configuration,'different app',1_000_000_000,1_000_000_300,
                               tmp_path,bounded=True,frames=[],work_frames=[])
    assert sparse['status']=='measured' and sparse['frame_work']==[]
    empty=tmp_path/('empty.sys' if format=='openharmony_sys' else 'empty.ftrace')
    empty.write_bytes(b'')
    other='shared-baseline'
    peer=dict(source,source_id=other,side='baseline')
    source['path']=str(empty)
    inputs.borrow=lambda *args:nullcontext({side:source,other:peer})
    measured,coverage=operation_resources._measure_windows(inputs,'app',
        {sid:[dict(id=0,start_ns=1_000_000_000,end_ns=1_000_000_300,frames=[])] for sid in (side,other)},lambda:None)
    assert measured[side]=={}
    assert coverage[side]['reason']=='resource_trace_has_no_usable_events'
    assert 'error' not in coverage[side]
    assert measured[other][0]['families']['ipc']['status']=='unavailable'
    assert 'error' not in coverage[other]

    from perfsage.vnext.summary_sources import SummarySourceInputs

    capfd.readouterr()
    peer=dict(peer,status='observed')
    shared_inputs = SummarySourceInputs(tmp_path,dict(sources=[peer],config=inputs.configuration))
    start,end=1_000_000_000,1_000_000_300
    with shared_inputs.cached():
        summary = shared_inputs.execute(dict(schema='native-summary-frame-scan-request/1',source=peer,
            configuration=inputs.configuration,thread_id=0,start_ns=start,end_ns=end,operation_behavior_only=True),
            cancelled=lambda:False)
        assert 'trace_integrity' in summary
        work = investigate_capture(peer,inputs.configuration,'different app',start,end,tmp_path,
                                    frames=[],work_frames=[],source_inputs=shared_inputs)
        assert work['status']=='measured' and work['frame_work']==[]
        _,coverage = operation_resources._measure_windows(shared_inputs,'app',
            {other:[dict(id=0,start_ns=start,end_ns=end,frames=[])]},lambda:None)
        assert 'error' not in coverage[other]
    log=capfd.readouterr().err
    assert log.count('[native_summary_shared_store_build]')==1
    assert log.count('[native_summary_fact_cache] status=hit')==2


def test_execution_flow_keeps_alignment_and_trace_padding_separate():
    plan = make_plan()
    catalog = {'sources': [dict(side=side, data_directory=side, status='succeeded')
                           for side in ('target', 'baseline')]}
    flow = review_execution_flow(plan, aligned_events, catalog_status=catalog)
    assert [(item['execution_id'],item['status']) for item in flow['executions']] == [
        ('shared','comparable'), ('target-only','different')]
    scoped = limit_to_comparable_flow(plan,flow)
    assert set(scoped.rows) == {'shared-target','shared-baseline'}
    scoped.reviews['shared-target'] = dict(candidate_observation_id='shared-baseline')
    inputs = IntervalInputs(scoped.rows,scoped.sources,scoped.reviews,scoped.operation,
                            scoped.operation_scopes,admitted_ranges=scoped.admitted_ranges)
    groups, errors = plan_interval_groups(inputs, scoped.targets)
    assert not errors
    windows = groups[0]['windows']
    assert [(w['start_ns'], w['end_ns']) for w in windows] == [(1000,11000),(101000,111000)]
    assert [(w['export_start_ns'], w['export_end_ns']) for w in windows] == [(1000,31000),(101000,131000)]
    assert len(plan.rows)==3


def test_duration_hint_still_hands_off_to_events_and_preserves_original_counts():
    plan = make_plan()
    for sid, scope in zip(('shared-target', 'shared-baseline'), plan.operation_scopes):
        scope['end_us'] = scope['start_us'] + (12_000_000 if sid.endswith('target') else 9_000_000)
        plan.sources[sid].pop('trace_end_ns')
    summaries = [dict(source_id=scope['source_id'], trace_end_ns=scope['end_us'] * 1000)
                 for scope in plan.operation_scopes[:2]]
    flow = review_execution_flow(plan, aligned_events, source_summaries=summaries)
    shared, unverified = flow['executions']
    assert shared['duration_comparison'] == dict(target_ns=12_000_000_000, baseline_ns=9_000_000_000,
                                                delta_ns=3_000_000_000, suspected=True, basis='trace')
    assert shared['status'] == 'comparable'
    assert unverified['reason'] == 'execution_coverage_unverified'
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '操作耗时变化' in summary and '目标操作用时比基线长 3.000 秒' in summary
    assert '目标 1 帧、基线 1 帧（两侧相同）' in summary
    assert summary.index('（2 比 1）') < summary.index('操作耗时变化')
    assert '+3.000 秒' in details
    assert '（2 比 1）' in summary
    assert limit_to_comparable_flow(plan, flow).operation['target_count'] == 1


def test_repeated_name_keeps_one_execution_with_ambiguous_window():
    plan = make_plan()
    scope = plan.operation_scopes[0]
    plan.operation_scopes.append(dict(scope, operation_index=5, start_us=10, end_us=19))
    flow = review_execution_flow(plan, aligned_events)
    shared = flow['executions'][0]
    assert shared['status'] == 'unverified'
    assert shared['coverage_gaps']['target']['shared-target'] == 'ambiguous_operation_window'
    assert shared['counts'] == {'target': 1, 'baseline': 1}
    _, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '目标侧同名操作有多个窗口，归属待核实' in details
    assert '操作窗口或 Trace 覆盖未核实' not in details


@pytest.mark.parametrize(('target_domain', 'baseline_domain'), [('trace', 'trace'), ('unix', 'trace')])
def test_repeated_name_keeps_uncovered_occurrence_separate(target_domain, baseline_domain):
    plan = make_plan()
    for scope, domain in zip(plan.operation_scopes[:2], (target_domain, baseline_domain)):
        offset_us = 1_700_000_000_000_000 if domain == 'unix' else 0
        scope.update(operation_index=1, time_domain=domain,
                     start_us=scope['start_us'] + offset_us, end_us=scope['end_us'] + offset_us)
        if offset_us:
            plan.sources[scope['source_id']]['clock_alignment'] = dict(
                status='aligned', offset_ns=offset_us * 1000, uncertainty_ns=0)
        plan.operation_scopes.append(dict(scope, operation_index=2,
                                          start_us=scope['end_us'], end_us=scope['end_us']+30))

    flow = review_execution_flow(plan, aligned_events)
    shared, missing = flow['executions'][:2]
    assert shared['status'] == 'comparable'
    assert shared['occurrence'] == 1 and not shared['coverage_gaps']
    assert shared['operation_windows'] == {'shared-target': (1000, 31000), 'shared-baseline': (101000, 131000)}
    assert shared['counts'] == {'target': 1, 'baseline': 1}
    assert missing['occurrence'] == 2 and missing['status'] == 'unverified'
    assert missing['coverage_gaps'] == {side: {f'shared-{side}': 'operation_outside_trace'}
                                       for side in ('target', 'baseline')}
    _, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '第 1 次同名操作' in details and '第 2 次同名操作' in details
    assert '同名操作有多个窗口，归属待核实' not in details

    if target_domain == 'unix':
        source = plan.sources['shared-target']
        clock = source.pop('clock_alignment')
        shared = review_execution_flow(plan, aligned_events)['executions'][0]
        assert shared['status'] == 'unverified'
        source['clock_alignment'] = clock


def test_repeated_name_admits_each_occurrence_and_rejects_cross_occurrence_frames(tmp_path):
    from perfsage.vnext.version_comparison_scope import account

    plan = make_plan()
    for scope in plan.operation_scopes[:2]:
        sid = scope['source_id']
        offset = 50 if sid.endswith('target') else 80
        start, end = scope['start_us'] + offset, scope['end_us'] + offset
        plan.operation_scopes.insert(0, dict(scope, start_us=start, end_us=end))
        plan.sources[sid]['trace_end_ns'] = end * 1000
        row = plan.rows[sid]
        plan.rows[sid + '-second'] = dict(row, observation_id=sid + '-second',
                                         start_ns=(start+2)*1000, end_ns=(start+4)*1000)
    plan.targets.append('shared-target-second')
    plan.candidates['shared-target-second'] = 'shared-baseline'

    def align(a, b, bounds, **kwargs):
        result = aligned_events(a, b, bounds)
        thread = 1 if bounds[a][0] == 1000 else 2
        return dict(schema='native-operation-behavior-comparison/1', segments=[dict(
            target=(bounds[a][0], bounds[a][0]+10_000), baseline=(bounds[b][0], bounds[b][0]+10_000))],
            captures=[dict(source_id=sid, side=side, trace_integrity=None) for side, sid in
                      (('target', a), ('baseline', b))], application_difference=False, matched_events=result['anchors'],
            application_scope=dict(status='confirmed', target=dict(main_thread=dict(thread_id=thread)),
                                   baseline=dict(main_thread=dict(thread_id=thread+10))))

    flow = review_execution_flow(plan, align, high_level_behavior=True)
    first, second = flow['executions'][:2]
    assert [row['occurrence'] for row in (first, second)] == [1, 2]
    assert [row['counts'] for row in (first, second)] == [dict(target=1, baseline=1)]*2
    assert [stage['index'] for stage in flow['stages']] == [0, 1]
    assert flow['windows'] == {'shared-target': [(1000, 11000), (51000, 61000)],
                               'shared-baseline': [(101000, 111000), (181000, 191000)]}
    scoped = limit_to_comparable_flow(plan, flow)
    assert scoped.candidates == {'shared-target': 'shared-baseline'}
    assert scoped.operation['target_count'] == scoped.operation['baseline_count'] == 2
    assert scoped.stage_application_review_threads == {('shared', 0, 'shared-target'): 1,
        ('shared', 0, 'shared-baseline'): 11, ('shared', 1, 'shared-target'): 2, ('shared', 1, 'shared-baseline'): 12}

    frames = tmp_path/'frames.jsonl'
    frames.write_text('{}\n' + '\n'.join(json.dumps(dict(row, operation_id='op')) for row in plan.rows.values()), 'utf8')
    operation = dict(plan.operation, operation_evidence=dict(execution_flow=flow))
    receipt, _ = account(frames, dict(sources=list(plan.sources.values()), local_scopes=plan.operation_scopes),
                         {'op': operation}, dict(target_frame_count=3, baseline_frame_count=2,
                                                 frame_count_delta=1), lambda: None)
    assert receipt['comparable'] == dict(target=2, baseline=2, delta=0)


def test_duplicate_capture_counts_each_saved_jank_frame_once():
    plan = make_plan()
    original = plan.sources['shared-target']
    original['sha256'] = 'capture'
    plan.sources['alias'] = dict(original, source_id='alias')
    plan.operation_scopes.append(dict(plan.operation_scopes[0], source_id='alias'))
    plan.rows['alias'] = dict(plan.rows['shared-target'], observation_id='alias', source_id='alias')
    shared = review_execution_flow(plan, aligned_events)['executions'][0]
    assert shared['counts'] == {'target': 1, 'baseline': 1}
    assert shared['frame_refs']['target'] == ['shared-target']
    assert shared['status'] == 'comparable'


def test_matching_list_record_without_trace_is_a_collection_gap():
    plan = make_plan()
    del plan.sources['shared-baseline'], plan.rows['shared-baseline']
    shared = review_execution_flow(plan, aligned_events)['executions'][0]
    assert shared['status'] == 'unverified'
    assert shared['coverage_gaps']['baseline'] == {'operation': 'trace_missing'}
    plan.operation_scopes[1]['operation_name'] = '另一个操作'
    shared = review_execution_flow(plan, aligned_events)['executions'][0]
    assert shared['reason'] == 'operation_window_unavailable'


def test_unbound_stepinfo_is_catalogue_evidence_without_duration_or_trace_window():
    plan = make_plan()
    del plan.rows['shared-baseline']
    step = plan.operation_scopes[1]
    declaration = {k:v for k,v in step.items() if k not in ('start_us','end_us','time_domain')}
    plan.operation_scopes[1] = dict(declaration, operation_window_basis='stepinfo_unbound',
                                    marker_evidence=dict(step=step))
    shared = review_execution_flow(plan, aligned_events)['executions'][0]
    assert shared['operation_records']['baseline'] == [plan.operation_scopes[1]]
    assert shared['coverage_gaps']['baseline']['shared-baseline'] == 'operation_window_unavailable'
    assert 'shared-baseline' not in shared['operation_windows']
    assert 'duration_comparison' not in shared


def test_other_operation_in_same_execution_leaves_current_operation_unpaired():
    plan = make_plan()
    del plan.rows['shared-baseline']
    plan.operation_scopes[1]['operation_name'] = '另一个操作'
    catalog = {'sources': [dict(side=side, data_directory=side, status='succeeded')
                           for side in ('target', 'baseline')]}

    decision = review_execution_flow(plan, aligned_events, catalog_status=catalog)['executions'][0]

    assert decision['status'] == 'different' and decision['reason'] == 'missing_execution'
    assert decision['missing_side'] == 'baseline' and decision['counts']['target'] == 1


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_operation_summary_counts_case_runs_that_did_not_reach_the_step(platform):
    plan = make_plan()
    plan.sources.clear()
    plan.rows.clear()
    plan.candidates.clear()
    plan.operation_scopes.clear()
    for number in range(10):
        for side in ('target', 'baseline'):
            execution = f'exec<{number}>'
            sid = f'{side}-{number}'
            first = 1 if side == 'target' else 101
            source = dict(source_id=sid, side=side, platform=platform, data_directory=side,
                          test_case_name=plan.operation['test_scene_name'], test_case_execution_id=execution,
                          trace_start_ns=first*1000, trace_end_ns=(first+30)*1000)
            plan.sources[sid] = source
            name = '前一步' if side == 'target' and number < 4 else plan.operation['atom_scene_operation']
            plan.operation_scopes.append(dict(source, operation_name=name, start_us=first, end_us=first+30))
    plan.targets.clear()
    catalog = {'sources': [dict(side=side, data_directory=side, status='succeeded')
                           for side in ('target', 'baseline')]}

    flow = review_execution_flow(plan, aligned_events, catalog_status=catalog)
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)

    assert ('该用例共执行 10 次，目标 4 次（<code>exec&lt;0&gt;</code>、<code>exec&lt;1&gt;</code>、'
            '<code>exec&lt;2&gt;</code>、<code>exec&lt;3&gt;</code>）未执行到当前操作，'
            '其余 6 次覆盖该操作。基线 10 次均覆盖该操作。') in summary
    assert '目标未执行到当前操作' in details
    assert '目标缺少可对照的执行记录' not in details
    assert '计时或采集覆盖不完整' not in summary

    baseline_first = next(scope for scope in plan.operation_scopes if scope['source_id'] == 'baseline-0')
    baseline_first['operation_name'] = '前一步'
    flow = review_execution_flow(plan, aligned_events, catalog_status=catalog)
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '该用例共执行 10 次，目标 4 次' in summary
    assert '基线执行 10 次，其中 1 次（<code>exec&lt;0&gt;</code>）未执行到当前操作' in summary
    assert '<td>两侧均未执行到当前操作</td>' in details

    catalog['sources'][0]['status'] = 'partial'
    flow = review_execution_flow(plan, aligned_events, catalog_status=catalog)
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '未执行到当前操作' not in summary + details


def test_unix_window_needs_trace_clock_and_matching_duration_basis():
    plan = make_plan()
    scope = plan.operation_scopes[1]
    offset_us = 1_700_000_000_000_000
    scope.update(start_us=scope['start_us'] + offset_us, end_us=scope['end_us'] + offset_us,
                 time_domain='unix')
    flow = review_execution_flow(plan, aligned_events)
    assert flow['executions'][0]['coverage_gaps']['baseline']['shared-baseline'] == 'operation_clock_unbound'
    plan.sources['shared-baseline']['clock_alignment'] = dict(
        status='aligned', offset_ns=offset_us*1000, uncertainty_ns=0)
    execution = review_execution_flow(plan, aligned_events)['executions'][0]
    assert execution['status'] == 'comparable'
    assert execution['duration_comparison_gap'] == 'operation_timing_basis_mismatch'


@pytest.mark.parametrize(('trace_bounds', 'reason'), [
    ((100, 900), 'operation_clock_uncertain'),
    ((31000, 40000), 'operation_outside_trace'),
])
def test_trace_outside_operation_requires_disjoint_windows_for_every_clock_offset(trace_bounds, reason):
    plan = make_plan()
    scope = plan.operation_scopes[0]
    offset_us = 1_700_000_000_000_000
    scope.update(start_us=scope['start_us']+offset_us, end_us=scope['end_us']+offset_us, time_domain='unix')
    plan.sources['shared-target'].update(trace_start_ns=trace_bounds[0], trace_end_ns=trace_bounds[1],
        clock_alignment=dict(status='aligned', offset_ns=offset_us*1000, uncertainty_ns=20_000))
    flow = review_execution_flow(plan, lambda *args: pytest.fail('unverified overlap must not be queried'))
    execution = flow['executions'][0]
    assert execution['coverage_gaps']['target'] == {'shared-target': reason}
    assert execution['trace_windows']['shared-target'] == trace_bounds
    assert not flow['windows']
    _, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert f'目标侧操作 [1000, 31000) ns，Trace [{trace_bounds[0]}, {trace_bounds[1]}) ns' in details


@pytest.mark.parametrize(('gap_ns', 'platform', 'complete'), [(0, 'aosp', True), (1_000_000_000, 'aosp', False),
                                                            (0, 'guest', None)])
def test_fragmented_coverage_preserves_source_gaps_and_platform(gap_ns, platform, complete):
    plan = make_plan()
    clock = dict(status='aligned', offset_ns=1_700_000_000_000_000_000, uncertainty_ns=0)
    for scope in plan.operation_scopes[:2]:
        scope['end_us'] = scope['start_us'] + 3_000_000
        plan.sources[scope['source_id']]['trace_end_ns'] = scope['end_us']*1000
    split = 1_000_001_000
    plan.sources['shared-target'].update(trace_end_ns=split, clock_alignment=clock, platform='aosp')
    plan.sources['target-tail'] = dict(plan.sources['shared-target'], source_id='target-tail',
                                       trace_start_ns=split+gap_ns, trace_end_ns=3_000_001_000, platform=platform)
    plan.operation_scopes[0].pop('source_id')
    flow = review_execution_flow(plan, lambda *args: pytest.fail('fragment coverage does not prove event continuity'))
    execution = flow['executions'][0]
    assert not flow['windows']
    if complete is None:
        assert 'fragment_coverage' not in execution
        return
    coverage = execution['fragment_coverage']['target']
    assert coverage['complete'] is complete
    assert coverage['ranges_ns'] == ([(0, 3_000_000_000)] if complete else
                                    [(0, 1_000_000_000), (2_000_000_000, 3_000_000_000)])
    comparison = execution['duration_comparison']
    assert comparison['target_ns'] == comparison['baseline_ns'] == 3_000_000_000
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '操作时长目标 3.000 秒、基线 3.000 秒，相差 +0.000 秒。' in details
    assert '两侧操作的同阶段范围待核实' in details
    if not complete:
        assert coverage['recording_gaps_ns'] == [(1_000_000_000, 2_000_000_000)]
        assert comparison['trace_coverage_complete'] is False
        assert '包含分段录制间隙' in details
        assert '操作时长 3 秒，已录制 2 秒，分段间隙 1 秒' in details
    note = '多段 Trace 合计覆盖完整' if complete else 'Trace 分段之间有录制间隙'
    assert note not in summary and note in details


def test_saved_frame_card_sources_keep_platform_for_fragment_coverage():
    from perfsage.vnext.frame_card_records import SCHEMA, prepare

    source = dict(source_id='trace', side='target', platform='host', frame_platform='guest',
                  analysis_platform='guest', first_ns=1000, last_ns=3000)
    outcome = dict(schema='native-analysis-unit-result/1', unit_identity='unit', analysis_fingerprint='fingerprint',
                   analysis=dict(status='completed', frame_card_schema=SCHEMA, sources=[source], findings=[]),
                   receipt=dict(source_identities=[]))
    saved, = prepare(outcome, dict(run_id='run'))['analysis']['sources']
    assert saved == dict(source_id='trace', side='target', platform='host', frame_platform='guest',
                         analysis_platform='guest', trace_start_ns=1000, trace_end_ns=3001)


def test_observed_cold_hot_keeps_operation_and_queries_events():
    plan = make_plan()
    plan.operation['startup_state_comparison'] = dict(executions=[
        dict(source_id='shared-target', side='target', state='cold', bind_application_ns=1000,
             scope=dict(start_us=1,test_case_execution_id='shared')),
        dict(source_id='shared-baseline', side='baseline', state='hot',
             reason='complete_operation_without_bindApplication',
             scope=dict(start_us=101,test_case_execution_id='shared'))])
    calls=[]
    def align(a,b,windows):
        calls.append((a,b))
        return dict(anchors=[],matched_events=[],event_differences=[],
                    application_observed={'target':True,'baseline':True})
    flow = review_execution_flow(plan, align)
    assert calls==[('shared-target','shared-baseline')]
    assert flow['windows']=={}
    assert flow['executions'][0]['reason']=='aligned_stage_unavailable'
    summary, table = render_sections(operation=plan.operation, execution_flow=flow)
    assert all(value in summary for value in ('从启动前段分叉','目标冷启动','基线热启动','0.00 ms','bindApplication',
                                               '两侧均记录了 1 次相同操作','共同阶段和逐帧对应尚未核实','基线侧执行记录不完整'))
    assert 'target-only' in table and '1 / —' in table
    assert '<code>shared</code></td>' in table
    assert '操作时长目标 0.000 秒、基线 0.000 秒，相差 +0.000 秒。' in table


def test_same_id_and_saved_frame_match_cannot_confirm_common_stage():
    plan = make_plan()
    plan.operation_scopes[1]['end_us'] += 15
    plan.sources['shared-baseline']['trace_end_ns'] += 15000
    flow = review_execution_flow(plan, lambda *args: dict(anchors=[], matched_events=[], event_differences=[],
                                application_observed={'target': True, 'baseline': True}))
    assert flow['executions'][0]['status']=='unverified'
    assert flow['executions'][0]['reason']=='aligned_stage_unavailable'
    assert flow['windows']=={}


def test_truncated_operation_tail_keeps_aligned_observed_stage():
    plan=make_plan()
    plan.sources['shared-target']['trace_end_ns']-=999
    flow=review_execution_flow(plan, aligned_events)
    execution=flow['executions'][0]
    assert execution['status']=='comparable' and not execution['complete']
    assert execution['coverage_gaps']['target'] == {'shared-target': 'operation_trace_truncated'}
    assert 'duration_comparison' not in execution
    assert flow['windows']['shared-target']==(1000,11000)
    _, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '操作时长目标' not in details
    assert review_execution_flow(plan, lambda *args: None)['windows']=={}


@pytest.mark.parametrize('whole_operation', [False, True])
def test_alignment_with_no_anomalous_frames(whole_operation):
    plan = make_plan()
    plan.rows = {}
    if whole_operation:
        for scope in plan.operation_scopes[:2]:
            scope['end_us'] = scope['start_us'] + 10
    flow = review_execution_flow(plan, aligned_events)
    assert flow['executions'][0]['comparable_counts'] == {'target': 0, 'baseline': 0}
    assert flow['windows'] == {'shared-target': (1000,11000), 'shared-baseline': (101000,111000)}
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert '未发现明显操作时长差异' not in summary and '未发现明显操作时长差异' in details
    note = '两侧操作区间已核实为同一阶段' if whole_operation else '同阶段仅在表列区间内核实'
    assert '操作时长目标 0.000 秒、基线 0.000 秒，相差 +0.000 秒。' in details
    assert note in details


def test_reports_missing_event_and_relative_jank_without_admitting_attribution():
    plan = make_plan()
    plan.rows['shared-target'].update(start_ns=12_000, end_ns=14_000)
    def one_common_event(target, baseline, bounds):
        comparison = aligned_events(target, baseline, bounds)
        common = {side: dict(kind='navigation', name='MSG_WINDOW_FOCUS_CHANGED',
                             timestamp_ns=bounds[sid][0]+10_000)
                  for side, sid in (('target', target), ('baseline', baseline))}
        comparison.update(anchors=[], matched_events=[common], event_differences=[
            dict(kind='resume', name='', target=[], baseline=[
                dict(kind='resume', name='', trace_point='activityResume', timestamp_ns=104_000)])])
        return comparison
    flow = review_execution_flow(plan, one_common_event)
    assert flow['windows'] == {}
    assert flow['executions'][0]['event_relative_counts'][1]['counts'] == {'target': 1, 'baseline': 0}
    summary, _ = render_sections(operation=plan.operation, execution_flow=flow)
    assert '回到前台（<code>activityResume</code>），目标未观测到，基线观测到 1 次' in summary
    assert '比基线多 1 帧' in summary and '目标 1 帧、基线 0 帧' in summary


def test_operation_summary_groups_a_stage_difference_and_moves_runs_to_details():
    plan = make_plan()
    base = review_execution_flow(plan, aligned_events)['executions'][0]
    recipe = dict(position='after', anchor=base['aligned_events'][-1],
                  counts={'target': 2, 'baseline': 1})
    runs = [dict(base, execution_id=f'1.1.1.{i}', event_relative_counts=[recipe])
            for i in range(1, 6)]
    summary, details = render_sections(operation=plan.operation,
                                       execution_flow=dict(executions=runs, windows=base['windows']))
    assert summary.count('比基线多 5 帧') == 1
    assert '目标 10 帧、基线 5 帧' in summary
    assert '流程待核实' not in summary and '1.1.1.' not in summary
    assert '执行对照明细' in details and details.count('<td>执行 <code>1.1.1.') == 5


def test_scope_uses_confirmed_event_boundaries_under_submicrosecond_precision():
    plan = make_plan()
    for source in plan.sources.values():
        source['platform'] = 'guest'
    flow = review_execution_flow(plan, aligned_events)
    flow['windows']['shared-target'] = (1001,10999)
    scoped = limit_to_comparable_flow(plan,flow)
    summary = _relative_rows(scoped, scoped.operation, lambda: None)
    assert {row['side']: row['operation_ns'] for row in summary['guest']} == {
        'target': 9998, 'baseline': 10000}


@pytest.mark.parametrize('platform,markers,target_resume', [
    ('aosp', ('ActivityStart', 'ActivityResume'), True),
    ('guest', ('ActivityStart', 'ActivityResume'), True),
    ('harmony', ('H:JsUIAbility::OnStart', 'H:JsUIAbility::OnForeground'), True),
    ('harmony', ('H:virtual void OHOS::AbilityRuntime::JsUIAbility::OnStart(const OHOS::AbilityRuntime::Want &, sptr<AAFwk::SessionInfo>)|I3',
                 'H:virtual void OHOS::AbilityRuntime::JsUIAbility::OnForeground(const OHOS::AbilityRuntime::Want &)|I31'), True),
    ('harmony', ('H:JsUIAbility::OnStart', 'H:JsUIAbility::OnForeground'), False),
    ('guest', ('ActivityStart', 'activityResume'), False),
])
def test_operation_landmarks_read_both_traces_without_frames(tmp_path, platform, markers, target_resume):
    from test_native_parallel_1_sources_scopes import _config

    sources, scopes = {}, []
    for side, origin in (('target', 1), ('baseline', 2)):
        path = tmp_path / (side + '.ftrace')
        resume = markers[1] if side == 'baseline' or target_resume else 'unrelated app work'
        path.write_text(''.join(
            f'app-100 (100) [000] .... {origin}.{offset:03d}: tracing_mark_write: {event}\n'
            for offset, event in ((10, f'B|100|{markers[0]}'), (11, 'E|100'), (20, f'B|100|{resume}'), (21, 'E|100'),
                                  (40, f'B|100|{markers[0]}'), (41, 'E|100'), (50, f'B|100|{resume}'), (51, 'E|100'))),
            encoding='utf-8')
        start_us = origin * 10**6
        sources[side] = dict(source_id=side, side=side, platform=platform,
                             path=str(path), format='text_ftrace', test_case_name='case',
                             test_case_execution_id='shared', trace_start_ns=start_us*1000,
                             trace_end_ns=(start_us+60_000)*1000)
        scope = dict(source_id=side, side=side, test_case_name='case', test_case_execution_id='shared',
                     operation_name='launch', operation_index=1, start_us=start_us, end_us=start_us+30_000)
        scopes.extend((scope, dict(scope, operation_index=2, start_us=start_us+30_000, end_us=start_us+60_000)))
    inputs = SimpleNamespace(run=tmp_path, configuration=_config(),
                             borrow=lambda *args: nullcontext(sources))
    plan = SimpleNamespace(operation=dict(test_scene_name='case', atom_scene_operation='launch'),
                           sources=sources, rows={}, operation_scopes=scopes)
    flow = review_execution_flow(plan, lambda a, b, bounds:
                                 align_operation_events(inputs, a, b, bounds, 'app', lambda: None))
    result, second = flow['executions']
    assert second['occurrence'] == 2 and second['status'] == result['status']
    assert result['application_observed'] == {'target': True, 'baseline': True}
    if target_resume:
        assert result['status'] == 'comparable'
        assert [(p['target']['kind'], p['target']['timestamp_ns'], p['baseline']['timestamp_ns'])
                for p in result['aligned_events']] == [('start', 1_010_000_000, 2_010_000_000),
                                                       ('resume', 1_020_000_000, 2_020_000_000)]
        assert not result['event_differences']
        assert flow['windows']['target'] == [(1_010_000_000, 1_020_000_000), (1_040_000_000, 1_050_000_000)]
    else:
        assert result['reason'] == 'aligned_stage_unavailable'
        diff, = result['event_differences']
        assert diff['kind'] == 'resume' and diff['target'] == []
        assert diff['baseline'][0]['trace_point'] == markers[1].split('|I',1)[0]


def test_native_operation_alignment_does_not_cross_an_extra_event():
    sequences = [[dict(kind='navigation', name=event, timestamp_ns=origin+step*1000)
                  for step, event in enumerate(events)]
                 for origin, events in ((1_000, ('A', 'extra', 'B', 'C')),
                                        (9_000, ('A', 'B', 'C')))]
    alignment = native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
                                         operation_landmarks=sequences))
    assert [(pair['target']['name'], pair['baseline']['name'])
            for pair in alignment['anchors']] == [('B', 'B'), ('C', 'C')]
    assert [row['name'] for row in alignment['event_differences']] == ['extra']
    assert alignment['event_differences'][0]['target'][0]['timestamp_ns'] == 2000
