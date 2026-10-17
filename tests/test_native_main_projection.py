"""Main-agent business adaptation must not become another analysis engine."""
import copy
import pytest
from perfsage.native_unit import NativeUnitRejected
from perfsage.vnext.native_result_projection import trace_result,mode_result


def manifest(rows=()):
    return dict(run_id='run',config={},window_rows=list(rows))


def calculation():
    return dict(status='succeeded',sources=[],metrics=[],findings=[dict(
        observation_id='obs',hypotheses=[dict(mechanism='unknown',status='insufficient')])],
        groups=[],formal_groups=[],scope_views=[],coverage=dict(unexplained_target_frames=1),
        comparison_contract={},ledgers={},hypothesis_validation={},impact_attribution={},
        grouping_coverage={},decisions=[],optimizations=[])


def test_versions_and_task_graph_are_python_presentation(monkeypatch):
    from perfsage.vnext import task_graph
    calls=[]
    monkeypatch.setattr(task_graph,'build',lambda *args,**kwargs:(calls.append((args,kwargs)) or {'audit':True}))
    native=calculation();before=copy.deepcopy(native)
    result=trace_result(native,manifest())
    assert native==before
    assert result['task_graph']=={'audit':True}
    # Published DTO wrappers may differ; the receipt and business values must not.
    assert result['findings']==native['findings']
    assert result['coverage']=={'unexplained_target_frames':1}
    assert result['findings'][0]['hypotheses'][0]['status']=='insufficient'
    assert calls[0][0][1]==result['findings']
    assert result['report_contract']=='vnext-report/1'


def test_missing_computation_cannot_be_filled_by_report_adapter():
    native=calculation();del native['ledgers']
    with pytest.raises(NativeUnitRejected,match='ledgers'):trace_result(native,manifest())


def test_hypothesis_rows_are_not_task_decision_records():
    native=calculation();native['decisions']=[{'mechanism':'function_load','status':'supported'}]
    with pytest.raises(NativeUnitRejected,match='decision record'):trace_result(native,manifest())


def test_window_order_and_failure_are_preserved_without_inferred_counts():
    first=dict(row=2,trace='a.sys',application_name='app',start_ms=1,end_ms=2)
    second=dict(first,row=3)
    native=dict(execution_status='partial',status='complete',window_calculations=[
        dict(row=3,status='failed',conclusion='未取得有效数据'),
        dict(row=2,status='analyzed',conclusion='原因未明确',frame_count=1,explanation_coverage={'status':'insufficient'})])
    result=mode_result(native,manifest([first,second]),'fence-gap')
    assert result['status']=='partial'
    assert [row['window']['row'] for row in result['windows']]==[2,3]
    assert result['windows'][0]['explanation_coverage']=={'status':'insufficient'}
    assert 'frame_count' not in result['windows'][1]
    assert 'window_calculations' in native


@pytest.mark.parametrize('rows',[
    [dict(row=2,status='analyzed',conclusion='unknown')],
    [dict(row=1,status='analyzed',conclusion='unknown')]*2,
    []])
def test_missing_or_duplicated_window_is_not_silently_omitted(rows):
    with pytest.raises(NativeUnitRejected,match='identity|every frozen'):
        mode_result(dict(status='partial',windows=rows),manifest([{'row':1}]),'fence-gap')


def test_startup_statistics_come_from_native_not_list_lengths():
    summary=dict(startup_count=9,finding_count=2,cache_hits=3)
    result=mode_result(dict(execution_status='succeeded',status='complete',startup_calculations=dict(
        status='PARTIAL',startups=[],applications=[],findings=[],errors=[],execution_summary=summary)),manifest(),'startup')
    assert result['execution_summary'] is summary
    assert result['status']=='PARTIAL' and result['schema_version']=='startup-preview-1'


def test_startup_inner_protocol_does_not_conflict_with_outer_analysis_schema():
    native=dict(schema='native-analysis-unit-analysis/1',execution_status='succeeded',status='complete',
        startup_calculations=dict(schema='native-startup-calculations/1',status='PASS',startups=[],
            applications=[],findings=[],errors=[],execution_summary=dict(startup_count=0,finding_count=0,cache_hits=0)))
    result=mode_result(native,manifest(),'startup')
    assert result['schema']=='native-analysis-unit-analysis/1'
    assert result['status']=='PASS'
    native['startup_calculations']['schema']='unexpected/1'
    with pytest.raises(NativeUnitRejected,match='schema'):mode_result(native,manifest(),'startup')


def test_startup_window_matching_does_not_require_fence_conclusion():
    row={'row':1}
    native=dict(status='PASS',startups=[],applications=[],findings=[],errors=[],
        execution_summary=dict(startup_count=1,finding_count=0,cache_hits=0),
        windows=[dict(row=1,status='matched',startup_id='launch')])
    result=mode_result(native,manifest([row]),'startup')
    assert result['windows'][0]['startup_id']=='launch'
    assert 'conclusion' not in result['windows'][0]


def test_unscoped_native_observations_are_retained_without_inventing_an_operation():
    from perfsage.vnext.operation_report import previews
    result={'sources':[], 'findings':[{'scope':None}],
        'operation_frame_observations':{'rows':[{'source_id':'s','scope':None}], 'coverage':[], 'unscoped':1}}
    assert previews(result) is None
    assert result['operation_frame_observations']['unscoped']==1
    assert result['operation_frame_observations']['rows'][0]['scope'] is None
