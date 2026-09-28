from copy import deepcopy
from test_active_diagnosis import context
from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer


def workload_context():
    """Explicit synthetic workload increase, unlike the legacy equal-state fixture."""
    data = context()
    for side in ('target', 'baseline'):
        for row in data[side]['frames']:
            row['running_time'] = row['function_cost'] * (0.7 if side=='target' else 0.2)
    return data


def test_baseline_empty_keeps_target_plan_and_explicit_finding(tmp_path):
    data=workload_context()
    data['baseline']={name:[] for name in ('frames','jank_frames','events','operations')}
    analyzer=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'empty.db','empty'),DemoProgressiveTraceProvider(data),interaction_matching=True)
    result=analyzer.run(data)
    assert len(result['frame_plan'])==len(data['target']['jank_frames'])
    finding=next(p for p in result['problems'] if p.get('observation_kind')=='baseline_no_frames')
    assert finding['result_type']=='phenomenon'
    assert finding['impact']['expected_benefit_frames'] is None


def test_scoped_verification_and_resume(tmp_path):
    data = workload_context()
    for side in ('target','baseline'):
        for row in data[side]['frames']:
            row['process_name']='main'
    state = AnalysisState(tmp_path/'state.db','test')
    analyzer = UnifiedCaseAnalyzer(state,DemoProgressiveTraceProvider(data),interaction_matching=True)
    result = analyzer.run(data)
    assert 0 < result['trace_query_count'] <= 4 * len(data['target']['jank_frames'])
    assert result['macro_scopes']
    assert all(p['route'] != 'codrax' for p in result['frame_plan'])
    expected = {str(r['trace_path_id'])+'::'+str(r['function_name']) for r in data['target']['jank_frames']}
    assert {r['frame_key'] for r in result['frame_plan']} == expected
    assert len(result['frame_plan']) == len(expected)
    assert result['problems']
    assert all(p['result_type']=='phenomenon' for p in result['problems'])
    estimated=[p for p in result['problems'] if p['impact']['expected_benefit_frames'] is not None]
    assert not estimated  # no causal contribution means no invented benefit
    assert all(p['impact']['expected_benefit_frames'] is None for p in result['problems'])
    # New object and provider, simulating a restarted process.
    second = UnifiedCaseAnalyzer(state,DemoProgressiveTraceProvider(data),interaction_matching=True).run(data)
    assert second['trace_query_count'] == 0
    assert second['problems'] == result['problems']
    assert second['frame_plan'] == result['frame_plan']
    assert any(e['status']=='cache_hit' for e in second['analysis_trace'])


def test_failed_facts_not_permanently_cached_as_success(tmp_path):
    from perfsage.trace_context import TraceQueryResult
    class Failed(DemoProgressiveTraceProvider):
        def query_batch(self, queries):
            return [TraceQueryResult(q.query_id,'error',error_code='intentional_failure') for q in queries]
    data=workload_context()
    for side in ('target','baseline'):
        for row in data[side]['frames']: row['process_name']='main'
    state=AnalysisState(tmp_path/'state.db','test')
    first=UnifiedCaseAnalyzer(state,Failed(data),interaction_matching=True).run(data)
    assert not any(p.get('evidence') for p in first['problems'])
    second=UnifiedCaseAnalyzer(state,DemoProgressiveTraceProvider(data),interaction_matching=True).run(data)
    assert second['trace_query_count'] > 0
    assert second['problems'] and all(p['result_type']=='phenomenon' for p in second['problems'])


def test_equal_states_still_investigate_target_janks_without_claiming_regression(tmp_path):
    data = context()
    result = UnifiedCaseAnalyzer(AnalysisState(tmp_path/'s.db','equal'),
        DemoProgressiveTraceProvider(data)).run(data)
    assert result['trace_query_count'] == 0
    assert result['problems']
    assert not any(p.get('change_evidence') for p in result['problems'])
    assert all(p.get('evidence_basis')=='target_feature' for p in result['problems'] if p.get('evidence'))
    assert len(result['frame_plan']) == len(data['target']['jank_frames'])
    assert result['frame_matching']['requested_frames']==len(data['target']['jank_frames'])


def test_mixed_raw_states_route_to_both_trees(tmp_path):
    from examples.direction_scan_fixture import with_state_scenario
    data = with_state_scenario(context(), 'mixed')
    class Recording(DemoProgressiveTraceProvider):
        def __init__(self, data):
            super().__init__(data)
            self.requested = set()
        def query_batch(self, queries):
            self.requested.update(q.fact_type for q in queries)
            return super().query_batch(queries)
    provider = Recording(data)
    result = UnifiedCaseAnalyzer(AnalysisState(tmp_path/'s.db','mixed'), provider).run(data)
    assert provider.requested == {'frame_call_tree', 'frame_wakeup_tree'}
    assert all(p['result_type'] == 'phenomenon' for p in result['problems'])
