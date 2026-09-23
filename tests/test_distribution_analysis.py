import pytest

from perfsage import distribution_analysis as module
from test_operation_first import dataset, prepared


def require_backend():
    if module.backend_identity()['status']!='available':
        pytest.skip('requires working optional SciPy backend')


def test_missing_and_budget_do_not_load_backend(monkeypatch):
    monkeypatch.setattr(module,'_backend',lambda: (_ for _ in ()).throw(AssertionError('not needed')))
    assert module.compare_distributions([1],[])['status']=='insufficient_data'
    monkeypatch.setattr(module,'MAX_VALUES_PER_SIDE',2)
    assert module.compare_distributions([1,2,3],[1])['status']=='budget_exceeded'


def test_dependency_failure_retains_analysis(monkeypatch):
    monkeypatch.setattr(module,'_backend',lambda:dict(status='unavailable',reason='ImportError'))
    result=module.compare_distributions([1],[2])
    assert result['status']=='unavailable' and result['p_value'] is None
    assert result['extra_trace_queries']==0


def test_failed_scan_is_not_reusable():
    from perfsage.case_scope_scan import scan_reusable
    assert not scan_reusable(None)
    assert not scan_reusable({'scopes':[{'distribution_comparison':{'status':'error'}}]})
    assert scan_reusable({'scopes':[{'distribution_comparison':{'status':'unavailable'}}]})
    assert scan_reusable({'scopes':[{'distribution_comparison':{'status':'available'}}]})


def test_failed_distribution_is_retried_with_same_state(tmp_path,monkeypatch):
    from test_operation_first import Recording
    from perfsage.analysis_state import AnalysisState
    from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
    attempts=[]
    def compute(*args):
        attempts.append(1)
        return {'status':'error' if len(attempts)==1 else 'available'},None
    monkeypatch.setattr(module,'duration_finding',compute)
    monkeypatch.setattr(module,'backend_identity',lambda:{'status':'available','test':'retry'})
    data=dataset(count=40,janks=3)
    analyzer=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'retry.db','test'),Recording(data))
    first=analyzer.run(data)
    second=analyzer.run(data)
    third=analyzer.run(data)
    assert first['macro_scopes'][0]['distribution_comparison']['status']=='error'
    assert second['macro_scopes'][0]['distribution_comparison']['status']=='available'
    assert third['macro_scopes'][0]['distribution_comparison']['status']=='available'
    assert len(attempts)==2


def test_compute_failure_is_not_zero_difference(monkeypatch):
    require_backend()
    backend=dict(module._backend())
    backend['distance']=lambda *args: (_ for _ in ()).throw(RuntimeError('failed'))
    monkeypatch.setattr(module,'_backend',lambda:backend)
    result=module.compare_distributions([1],[2])
    assert result['status']=='error' and 'wasserstein_distance' not in result


def test_same_distribution_different_counts_is_not_regression():
    require_backend()
    result=module.compare_distributions([8]*100,[8]*200)
    assert result['wasserstein_distance']==0 and result['quantile_deltas']['p99_9']==0
    assert result['inference']=='descriptive_only' and result['p_value'] is None


def test_distance_known_shift_and_invalid_values():
    require_backend()
    result=module.compare_distributions([12,12,None,True,float('nan'),-1,'80'],[8])
    assert result['wasserstein_distance']==4
    assert result['target']['count']==2 and result['target']['excluded']==5
    assert result['mean_delta']==4


def test_rare_tail_not_erased_by_equal_median_and_p95():
    require_backend()
    result=module.compare_distributions([8]*9980+[208]*20,[8]*10000)
    assert result['quantile_deltas']['p50']==0 and result['quantile_deltas']['p95']==0
    assert result['quantile_deltas']['p99_9']==200
    assert result['wasserstein_distance']==pytest.approx(.4)


def test_population_shift_not_promoted_to_root_cause_or_extrapolated_impact():
    require_backend()
    data=dataset(count=10000,janks=20)
    p=prepared(data)
    comparison,finding=module.duration_finding(p,dict(test_scene_trial_id='1'))
    assert finding and comparison['status']=='available'
    assert finding['impact']['affected_frames']==20
    assert finding['result_type']=='phenomenon' and not finding['root_causes']
    assert finding['impact']['expected_benefit_frames'] is None
    assert finding['distribution_evidence']['selected_quantile']=='p99_9'


def test_optimized_population_does_not_produce_deterioration():
    require_backend()
    data=dataset(count=40,janks=3)
    for row in data['baseline']['frames']: row['function_cost']=300
    assert module.duration_finding(prepared(data),{})[1] is None


def test_single_execution_stays_descriptive_and_report_has_comparison():
    require_backend()
    from perfsage.scope_evidence import evidence_metrics
    from perfsage.scoped_preview import evidence_tables
    from perfsage.finding_links import organize_findings
    _, finding=module.duration_finding(prepared(dataset(count=1000,janks=8)),{})
    assert organize_findings([finding])['problems']
    assert evidence_metrics(finding)[0]['baseline']==8
    assert 'P99.9' in evidence_tables(finding,'difference')


def test_normal_frames_do_not_gain_provider_requests(tmp_path):
    require_backend()
    from test_operation_first import Recording
    from perfsage.analysis_state import AnalysisState
    from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
    data=dataset(count=1000,janks=8)
    trace=Recording(data)
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'test.db','test'),trace).run(data)
    assert any(p.get('distribution_evidence') for p in result['problems'])
    assert result['macro_scopes'][0]['distribution_comparison']['extra_trace_queries']==0
    assert len({k for s,k,_ in trace.calls if s=='target'})==8
    assert len({k for s,k,_ in trace.calls if s=='baseline'})<=3
