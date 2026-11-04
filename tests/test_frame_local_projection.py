"""Native explicit authorization is presentation-only, never validation promotion."""
from copy import deepcopy
import pytest
from perfsage.vnext.frame_local_projection import frame_local_observation


def finding():
    row=dict(source_id='source-A',observation_id='obs-A',thread_id=42,
        start_ns=100_000_000,end_ns=140_000_000,metric_kind='jank',side='target',count=1,
        scope=dict(application='app'),result=dict(states_ns=dict(running=40_000_000)),
        hypotheses=[dict(mechanism='unknown',status='insufficient')],
        validation_hypotheses=[dict(mechanism='function_load',status='supported',function='measure')],
        comparison=dict(state_delta_ns=dict(running=0),causal_claim=False))
    row['frame_local_conclusion']=dict(schema='native-frame-local-conclusion/1',
        domain='frame_local_absolute',eligible=True,status='supported',
        source_id=row['source_id'],observation_id=row['observation_id'],thread_id=row['thread_id'],
        start_ns=row['start_ns'],end_ns=row['end_ns'],closed_scope=True,constraints_applied=True,
        causal_claim=False,regression_impact_ns=None,
        conclusion=dict(status='supported',root_cause_id='function_load',function='measure',
            title='measure高负载',observed_work_ns=38_000_000,evidence_kind='measured_function_running'))
    return row


def test_native_authorized_work_is_separate_from_relative_verdict_and_input():
    row=finding();before=deepcopy(row)
    display=frame_local_observation(row)
    assert display['root_cause']=='measure高负载' and display['observed_work_ns']==38_000_000
    assert display['impact_duration_ns'] is None and display['causal_claim'] is False
    assert '不表示相对基线新增' in display['evidence'] and row==before
    from perfsage.analysis.results import _display_hypothesis
    assert _display_hypothesis(row) is row['hypotheses'][0]


@pytest.mark.parametrize('field,value',[
    ('schema','unknown/1'),('domain','relative_regression'),('eligible',False),
    ('status','candidate'),('closed_scope',False),('constraints_applied',False),
    ('causal_claim',True),('source_id','B'),('thread_id',43),('observation_id','other'),
    ('start_ns',99_000_000),('end_ns',141_000_000)])
def test_unpublished_or_wrong_scope_authorization_is_not_consumed(field,value):
    row=finding();row['frame_local_conclusion'][field]=value
    assert frame_local_observation(row) is None


def test_old_validation_audit_alone_never_becomes_local_display():
    row=finding();row.pop('frame_local_conclusion')
    assert frame_local_observation(row) is None


def test_thread_only_observation_has_no_function_or_regression_measurement():
    row=finding();row['frame_local_conclusion']['conclusion'].update(
        root_cause_id='thread_high_load',function=None,title='app.main高负载',
        observed_work_ns=40_000_000,evidence_kind='observed_thread_running_without_work_calls')
    local=frame_local_observation(row)
    assert local['function'] is None and local['root_cause']=='app.main高负载'
    assert local['impact_duration_ns'] is None


@pytest.mark.parametrize('mismatch',[None,'source_id','thread_id','start_ns','observation_id'])
def test_native_selected_external_frame_without_function_markers_is_displayed_only_for_exact_scope(mismatch):
    from perfsage.vnext.legacy_report_adapter import _frame_members
    row=finding();row['analysis_purpose']='frame_root_cause'
    row['selection']={key:row[key] for key in
        ('observation_id','source_id','side','metric_kind','thread_id','start_ns','end_ns')}
    row['selection'].update(selected=True,purpose='jank')
    if mismatch:
        value=row['selection'][mismatch]
        row['selection'][mismatch]=value+1 if isinstance(value,int) else value+'-other'
    _,display=_frame_members([row],[])
    assert (row['observation_id'] in display) is (mismatch is None)


def test_sparse_running_coverage_is_projected_without_rejudging_native_authorization():
    row=finding();row['frame_local_conclusion']['conclusion'].update(
        root_cause_id='unknown_cpu_execution',function=None,
        title='未知CPU执行耗时(函数覆盖不足)',observed_work_ns=40_000_000,
        evidence_kind='observed_running_with_insufficient_function_coverage',
        covered_running_ns=1_000_000,unexplained_running_ns=39_000_000,coverage_ratio=.025)
    before=deepcopy(row)
    local=frame_local_observation(row)
    assert local['covered_running_ns']==1_000_000
    assert local['unexplained_running_ns']==39_000_000
    assert local['coverage_ratio']==.025
    assert '函数覆盖 2.50%' in local['evidence'] and '未解释 39.00 ms' in local['evidence']
    assert local['impact_duration_ns'] is None and local['causal_claim'] is False
    assert row==before


def test_report_preserves_original_roots_and_total_frame_count():
    from test_vnext_single_dataset_report import _result
    from perfsage.vnext.legacy_report_adapter import adapt
    data=_result()
    data['groups']=[dict(id='frame',status='supported',mechanism='function_load',
        members=['observation-0','observation-1'],affected_metric_count=2)]
    target=data['findings'][1];authorization=finding()['frame_local_conclusion']
    target.update(source_id='source-A',thread_id=42)
    before=adapt(data)
    for key in ('source_id','observation_id','thread_id','start_ns','end_ns'):
        authorization[key]=target[key]
    target['frame_local_conclusion']=authorization
    report=adapt(data)
    # Current overview counts the visible frame-local observation. Raw causal
    # roots remain unchanged; moving a visible head must conserve the count.
    for key in ('root_cause_distribution','core_issues'):
        assert sum(r['affected_frames'] for r in report['overview'][key])==sum(
            r['affected_frames'] for r in before['overview'][key])
    assert report['overview']['root_cause_distribution'][0]['root_cause']=='measure高负载'
    assert report['overview']['root_cause_distribution'][0]['affected_frames']==2
    assert [f['target']['analysis_results'] for f in report['frame']['items']]==[
        f['target']['analysis_results'] for f in before['frame']['items']]
    local=next(f for f in report['frame']['items'] if f['frame_key']==target['observation_id'])['target']['frame_local_observation']
    assert local['root_cause']=='measure高负载'
    assert report['frame']['items'][0]['target']['root_cause']=='measure高负载'
