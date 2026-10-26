"""Fence overview consumes final visible ranks, without another investigation."""
from copy import deepcopy
import pytest

from perfsage.vnext.window_report import build_fence_window_payload
from perfsage.vnext.problem_overview import aggregate,displayed_problem
from perfsage.vnext.external_report import _frame_summary


def test_legacy_separate_prefix_is_not_merged_into_a_saved_frame_verdict():
    row=saved_window(1)
    row['pre_frame_analysis']=dict(status='analyzed',start_ns=900_000_000,end_ns=1_000_000_000,
        scope_coverage=dict(complete=False),hypotheses=[dict(id='pre-supply',mechanism='cpu_supply',
            status='supported',impact_duration_ns=37_000_000,reason='已保存的帧前供给估算')],
        explanations=[dict(id='pre_frame_observation',context='pre_frame',status='observed',causal_claim=False)])
    report=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',windows=[row],trace_count=1))
    target=report['frame']['items'][0]['target']
    assert 'pre_frame_analysis' not in target
    assert not any(cause.get('impact_duration_ns')==37_000_000 for cause in target['analysis_results'])
    assert all(cause.get('root_cause') for cause in target['analysis_results'])


def saved_window(number,*,unknown=False):
    primary=dict(status='insufficient' if unknown else 'supported',mechanism='unknown' if unknown else 'function_load',
        function='SmallWork',impact_duration_ns=10_000_000,evidence={})
    later=dict(status='supported',mechanism='io_blocking',supplementary=True,
        impact_duration_ns=40_000_000,io_detail=dict(file='dev 8:0 ino 0xffffffffffffffff',count=3,
        impact_duration_ns=40_000_000,thread_name='Reader'),evidence={})
    frame=dict(thread_id=100,start_ns=1_000_000_000,end_ns=1_100_000_000,
        frame_identity=42,name='Choreographer#doFrame 42',platform='guest')
    detail=dict(frame,primary_conclusion=primary,hypotheses=[primary] if unknown else [primary,later],
        result=dict(states_ns=dict(running=20_000_000,io=40_000_000)),native_frame_explanations=[])
    return dict(window=dict(row=number,application_name='app',start_ms=1090,end_ms=1110,local_trace='same.ftrace'),
        status='analyzed',frame_count=1,frame_decision=dict(kind='long_frame',representative=frame,candidate_frames=[frame]),
        details=[detail])


def test_fence_overview_counts_final_head_added_after_old_candidate_snapshot(monkeypatch):
    from perfsage import native_unit
    def forbidden(*a,**kw):raise AssertionError('saved report must not reanalyse')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    windows=[saved_window(1),saved_window(2)];before=deepcopy(windows)
    report=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',windows=windows,trace_count=1))
    heads=[item['target']['analysis_results'][0] for item in report['frame']['items']]
    assert all(head['root_cause_id']=='io_blocking' for head in heads)
    overview=report['overview'];core=overview['core_issues']
    assert len(core)==1 and core[0]['root_cause']==heads[0]['root_cause']
    assert core[0]['affected_frames']==2 and core[0]['measured_impact_ms']==80
    assert overview['root_cause_distribution'][0]['affected_frames']==2
    assert overview['problem_aggregation_basis']=='displayed_first_conclusion'
    assert windows==before


def test_displayed_head_keeps_native_pipeline_amount_and_compact_summary():
    finding=dict(observation_id='one',start_ns=0,end_ns=4_000_000,scope={})
    target=dict(analysis_results=[dict(root_cause='pipeline work',root_cause_id='function_load',
        impact_duration_ns=40_000_000,rank=1),dict(root_cause='stale larger candidate',impact_duration_ns=90_000_000)],
        problem_causes=[dict(key='stale',label='stale candidate',impact_ns=90_000_000)])
    target['displayed_primary_problem']=displayed_problem(target)
    item=dict(frame_key='one',target=target)
    expected=aggregate([item],{'one':finding},1,displayed_first=True)
    assert expected[0][0]['root_cause']=='pipeline work'
    assert expected[0][0]['measured_impact_ms']==40
    assert aggregate([_frame_summary(item)],{'one':finding},1,displayed_first=True)==expected


def test_unknown_visible_head_is_counted_without_inventing_zero_impact():
    finding=dict(observation_id='one',scope={})
    target=dict(analysis_results=[dict(root_cause='原因未明确',root_cause_id='unknown',rank=1,
        impact_duration_ms=10)])
    core,distribution=aggregate([dict(frame_key='one',target=target)],{'one':finding},1,displayed_first=True)
    assert core[0]['affected_frames']==1 and core[0]['measured_impact_ms'] is None
    assert distribution[0]['root_cause']=='原因未明确' and distribution[0]['affected_frames']==1


@pytest.mark.parametrize('platform,label',[('aosp','doFrame 76795'),
    ('harmony','ReceiveVsync 76795')])
def test_short_window_frame_label_uses_saved_platform_without_selecting_long_frame(platform,label):
    row=saved_window(3)
    row['frame_decision']=dict(kind='short_frames',frame_platform=platform,candidate_frames=[dict(
        frame_identity=76795,name='Choreographer#doFrame 76795',platform=platform,
        thread_id=100,start_ns=1_090_000_000,end_ns=1_094_473_000)])
    row['native_window_conclusion']=dict(status='supported',mechanism='window_presentation',
        summary='应用未送显',reason='已保存的窗口提交观测',causal_claim=False,
        root_cause_display=dict(schema='native-root-cause-display/1',title='应用未送显'))
    before=deepcopy(row)
    legacy=deepcopy(row)
    legacy['frame_decision'].pop('frame_platform')
    legacy_target=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',
        windows=[legacy],trace_count=1))['frame']['items'][0]['target']
    report=build_fence_window_payload(dict(schema='native-analysis-unit-analysis/1',windows=[row],trace_count=1))
    target=report['frame']['items'][0]['target']
    assert target['frame_display_name']==label
    assert target['vsync_id']=='76795'
    assert target['duration_label']=='观测区间'
    assert target['frame_duration_ms']==20
    assert target['analysis_results']==legacy_target['analysis_results']
    assert row==before
