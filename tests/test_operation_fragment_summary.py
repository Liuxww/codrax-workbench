from types import SimpleNamespace

import pytest

from perfsage.vnext.operation_execution_flow import review_execution_flow
from perfsage.vnext.operation_ledger import render_sections


SECOND = 1_000_000_000


def fragment_plan(instances):
    operation = dict(operation_id='op', test_scene_name='case', app_name='A',
                     atom_scene_operation='open', count_comparison_available=True)
    sources, scopes, rows, expected = {}, [], {}, []
    for occurrence, (target, baseline) in enumerate(instances, 1):
        windows = {}
        for side, intervals in (('target', target), ('baseline', baseline)):
            start = (20 * occurrence + (100 if side == 'baseline' else 0)) * SECOND
            scope = dict(test_case_name='case', test_case_execution_id='run', operation_name='open',
                         start_us=start//1000, end_us=(start+10*SECOND)//1000,
                         time_domain='trace', side=side, data_directory=side)
            scopes.append(scope)
            for index, (lo, hi) in enumerate(intervals):
                sid = f'{side}-{occurrence}-{index}'
                first,last = start+lo*SECOND,start+hi*SECOND
                sources[sid] = dict(scope, source_id=sid, platform='aosp', trace_start_ns=first,
                                    trace_end_ns=last, clock_alignment=dict(status='aligned',
                                    offset_ns=1_700_000_000_000_000_000, uncertainty_ns=0))
                windows[sid] = first,last
                rows[sid] = dict(source_id=sid, observation_id=sid, side=side, thread_id=1,
                                 start_ns=first+1000, end_ns=first+2000, metric_kind='jank', count=1)
        expected.append(windows)
    for side in ('target','baseline'):
        operation[side+'_count'] = sum(source['side']==side for source in sources.values())
    return SimpleNamespace(operation=operation, operation_scopes=scopes, sources=sources, rows=rows),expected


@pytest.mark.parametrize('baseline', [
    [(0,10)],                      # whole baseline, two target fragments
    [(0,3),(7,10)],               # both sides cover the beginning and the end
    [(3,4),(6,7)],                # no relative overlap with either target recording
])
@pytest.mark.parametrize('occurrences',[1,2])
def test_fragmented_operation_uses_actual_captures_once_per_occurrence(baseline,occurrences):
    target = [(0,2),(8,10)]
    plan,expected = fragment_plan([(target,baseline)]*occurrences)
    calls = []

    def collect(bounds, *, operation_boundaries):
        assert set(bounds)==set(operation_boundaries)
        calls.append(bounds)
        return [dict(side=plan.sources[sid]['side'],source_id=sid,start_ns=lo,end_ns=hi,events=[],
                     applications=[dict(application='A',layer='android',role='foreground_candidate')])
                for sid,(lo,hi) in bounds.items()]

    def pair(*args,**kwargs):
        pytest.fail('a recording gap must not trigger pairwise fragment behavior comparison')

    flow = review_execution_flow(plan,pair,high_level_behavior=True,collect_captures=collect)
    assert len(calls)==occurrences
    assert all(calls.count(windows)==1 for windows in expected)
    assert len(flow['executions'])==occurrences
    for index,execution in enumerate(flow['executions']):
        assert not execution.get('fragment_comparisons')
        assert execution['observed_windows']==expected[index]
        assert execution['fragment_coverage']['target']['recording_gaps_ns']==[(2*SECOND,8*SECOND)]
        assert execution['fragment_coverage']['target']['recorded_duration_ns']==4*SECOND
        if baseline==[(3,4),(6,7)]:
            assert not execution.get('fragment_reference_ranges')
        if occurrences==2:
            assert execution['occurrence']==index+1

    summary,details = render_sections(operation=plan.operation,execution_flow=flow)
    assert '目标 A，基线 A' not in summary
    assert details.count('目标 A，基线 A')==occurrences
    for misleading in ('实际运行的应用待核实','两侧实际运行的应用不同'):
        assert misleading not in summary+details


def test_fragment_capture_gap_keeps_observed_coverage_without_fabricating_applications():
    plan,expected = fragment_plan([([(0,2),(8,10)],[(0,10)])])
    calls = []
    def unavailable(bounds,*,operation_boundaries):
        calls.append(bounds)
        return [dict(source_id=sid,reason='operation_behavior_followup_pending') for sid in bounds]
    flow=review_execution_flow(plan,lambda *args,**kwargs:pytest.fail('unexpected fragment comparison'),
                               high_level_behavior=True,collect_captures=unavailable)
    assert calls==expected
    execution,=flow['executions']
    assert execution['reason']=='operation_behavior_followup_pending'
    assert execution['operation_captures']==[]
    assert set(execution['capture_gaps'])==set(expected[0])
    assert execution['fragment_coverage']['target']['recorded_duration_ns']==4*SECOND
    summary,details=render_sections(operation=plan.operation,execution_flow=flow)
    assert '目标 A，基线 A' not in summary+details and '两侧实际运行的应用不同' not in summary+details


def test_disjoint_ftrace_captures_keep_both_foreground_observations(tmp_path):
    from perfsage.vnext.operation_radar import collect_operation_captures
    from perfsage.vnext.summary_sources import SummarySourceInputs

    plan, (bounds,) = fragment_plan([([(0,2),(8,10)],[(3,4),(6,7)])])
    app='com.example.app'
    plan.operation['app_name']=app
    for sid,source in plan.sources.items():
        path=tmp_path/(sid+'.ftrace')
        second=source['trace_start_ns']//SECOND
        markers=('B|100|activityResume','B|100|performResume:com.example.app.MainActivity',
                 'E|100','E|100','B|100|MSG_WINDOW_FOCUS_CHANGED','E|100')
        path.write_text(''.join(
            f' {app}-100 (  100) [000] .... {second}.{i:06d}: tracing_mark_write: {marker}\n'
            for i,marker in enumerate(markers,1)),encoding='utf8')
        source.update(path=str(path),format='text_ftrace',status='observed')

    inputs=SummarySourceInputs(tmp_path,dict(sources=list(plan.sources.values()),config={}))
    def collect(windows,*,operation_boundaries):
        return collect_operation_captures(inputs,windows,app,lambda:False,landmarks_without_store=True,
                                          operation_boundaries=operation_boundaries)
    with inputs.cached():
        flow=review_execution_flow(plan,lambda *args,**kwargs:pytest.fail('unexpected paired scan'),
                                   high_level_behavior=True,collect_captures=collect)

    execution,=flow['executions']
    assert not execution.get('fragment_reference_ranges') and not flow['windows']
    captures=execution['operation_captures']
    assert len(captures)==4 and {capture['source_id'] for capture in captures}==set(bounds)
    for capture in captures:
        sid=capture['source_id']
        assert capture['side']==plan.sources[sid]['side']
        assert any(row['application']==app and row['role']=='foreground_candidate'
                   for row in capture['applications'])
        assert any(event['kind']=='resume' and bounds[sid][0]<=event['timestamp_ns']<bounds[sid][1]
                   for event in capture['events'])
    summary,details=render_sections(operation=plan.operation,execution_flow=flow)
    assert f'目标 {app}，基线 {app}' not in summary
    assert details.count(f'目标 {app}，基线 {app}')==1
    for sid in bounds:
        assert sid in details
    assert '两侧实际运行的应用不同' not in summary+details
