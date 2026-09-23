from copy import deepcopy
from dataclasses import replace

import pytest

from perfsage.analysis_focus import (FocusPolicy, select_branches, deferred_branch_findings,
                                    partition_small_features, load_focus_policy)
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
from examples.progressive_trace_provider import DemoProgressiveTraceProvider


def population(branches):
    """Raw lightweight rows; branches contain durations, not prebuilt diagnoses."""
    rows = {}
    for op, durations in enumerate(branches, 1):
        for index, duration in enumerate(durations):
            key = 'trace::%d-%d' % (op, index)
            rows[key] = dict(app_name='app', test_scene_name='case', test_scene_trial_id='1',
                operation_ordinal=op, atom_scene_operation='operation-%d' % op,
                operation_type='click', function_cost=duration, trace_path_id='trace',
                function_name='%d-%d' % (op, index), kernel_time=(op*1000+index)*200000,
                running_time=(duration or 0)*0.7, thread_id=101, process_name='main')
    return dict(target_by_key=rows, target_jank_keys=set(rows))


def test_prune_tail_after_both_coverages_and_keep_auditable_members():
    data = population([[120]*91]+[[120] for _ in range(9)])
    selection = select_branches(data, FocusPolicy())
    assert len(selection['selected_frame_keys']) == 91
    assert len(selection['deferred_frame_keys']) == 9
    assert set(selection['selected_frame_keys']) | set(selection['deferred_frame_keys']) == data['target_jank_keys']
    deferred = deferred_branch_findings(selection, 'difference')
    assert len(deferred) == 9
    assert all(p['analysis_deferred'] and p['impact']['expected_benefit_frames'] is None for p in deferred)
    assert not any(p['root_causes'] for p in deferred)
    assert select_branches(data, replace(FocusPolicy(), enabled=False))['deferred_frame_keys'] == []


def test_repeated_small_branch_is_aggregated_across_trials_before_pruning():
    data = population([[120]*90, [120]*10])
    for index, row in enumerate(r for r in data['target_by_key'].values() if r['operation_ordinal']==2):
        row['test_scene_trial_id'] = str(index)
    selection = select_branches(data, FocusPolicy())
    assert len(selection['branches']) == 2
    assert not selection['deferred_frame_keys']


@pytest.mark.parametrize('duration', [1000, None])
def test_rare_long_or_unknown_duration_is_not_pruned(duration):
    data = population([[120]*99, [duration]])
    assert not select_branches(data, FocusPolicy())['deferred_frame_keys']


def test_count_coverage_does_not_replace_time_coverage():
    data = population([[10]*90]+[[900] for _ in range(10)])
    assert not select_branches(data, FocusPolicy())['deferred_frame_keys']
    assert not select_branches(population([[120], [120]]), FocusPolicy())['deferred_frame_keys']


def test_config_validates_and_thresholds_are_reproducible():
    assert load_focus_policy({'enabled':False}).enabled is False
    for config in ({'enabled':'false'}, {'coverage_ratio':1.2}, {'minor_branch_share':0},
                   {'protect_frame_ms':float('nan')}, {'tiny_feature_share':True}):
        with pytest.raises(ValueError): load_focus_policy(config)
    data = population([[120]*91]+[[120] for _ in range(9)])
    one = select_branches(data, FocusPolicy())
    data['target_by_key'] = dict(reversed(list(data['target_by_key'].items())))
    assert select_branches(data, FocusPolicy()) == one
    assert not select_branches(data, replace(FocusPolicy(), coverage_ratio=1))['deferred_frame_keys']


def test_historical_reference_protects_a_small_branch():
    from perfsage.feature_verification import operation_identity
    data=population([[120]*99,[120]])
    history_operation=operation_identity(data['target_by_key']['trace::2-0'])
    selection=select_branches(data,FocusPolicy(),[history_operation])
    assert not selection['deferred_frame_keys']
    assert selection['branches'][1]['reason']=='historical_reference'


def tiny_feature_fixture(duration=120):
    data = population([[duration]*3])
    signature = ('call','main',('root','small_work'))
    measurements = {(k,'frame_call_tree'):({signature:200},True) for k in data['target_jank_keys']}
    evidence = [dict(frame_key=k,signature=list(signature),value_us=200) for k in sorted(data['target_jank_keys'])]
    problem = dict(problem_id='small',title='small work',result_type='phenomenon',evidence=evidence,
                   impact={'affected_frame_keys':sorted(data['target_jank_keys']),'affected_frames':3})
    return problem, data, measurements


def test_tiny_feature_requires_complete_population_and_preserves_original_evidence():
    problem, data, measurements = tiny_feature_fixture()
    retained, deferred = partition_small_features([problem], data, measurements, FocusPolicy())
    assert not retained and len(deferred)==1
    assert deferred[0]['evidence'] == problem['evidence']
    assert deferred[0]['pruning_evidence']['candidate_frames']==3
    assert not problem.get('analysis_deferred')
    partial = dict(measurements)
    partial.pop(next(iter(partial)))
    assert partition_small_features([problem],data,partial,FocusPolicy()) == ([problem],[])
    first = next(iter(measurements))
    incomplete = dict(measurements)
    incomplete[first] = ({},False)
    assert partition_small_features([problem],data,incomplete,FocusPolicy()) == ([problem],[])


@pytest.mark.parametrize('kind', ['recovery','large','confirmed','disabled'])
def test_important_feature_is_protected(kind):
    problem, data, measurements = tiny_feature_fixture(100.1 if kind=='recovery' else 120)
    policy = FocusPolicy()
    if kind=='large':
        first = next(iter(measurements))
        measurements[first] = ({('call','main',('root','small_work')):1200}, True)
    elif kind=='confirmed': problem['result_type']='root_cause'
    elif kind=='disabled': policy=replace(policy,enabled=False)
    assert partition_small_features([problem],data,measurements,policy) == ([problem],[])


def test_subthreshold_unreported_value_cannot_rule_out_a_boundary_recovery():
    problem,data,measurements=tiny_feature_fixture()
    key=next(iter(data['target_jank_keys']))
    data['target_by_key'][key]['function_cost']=100.05
    measurements[(key,'frame_call_tree')]=({},True)  # Projection suppresses <100us changes.
    assert partition_small_features([problem],data,measurements,FocusPolicy()) == ([problem],[])


def context_from_population(data):
    rows = list(data['target_by_key'].values())
    return {'target':{'frames':rows,'jank_frames':deepcopy(rows)},'baseline':{}}


class RecordingProvider(DemoProgressiveTraceProvider):
    def __init__(self, data):
        super().__init__(data)
        self.requests=[]

    def query_batch(self, queries):
        self.requests.extend((q.side, q.frame_key['trace_path_id']+'::'+q.frame_key['function_name'],q.fact_type) for q in queries)
        return super().query_batch(queries)


@pytest.mark.parametrize('mode', ['difference','optimization'])
def test_pipeline_prunes_before_provider_but_keeps_all_stage_two_frames(tmp_path, mode):
    data = context_from_population(population([[120]*91]+[[120] for _ in range(9)]))
    provider = RecordingProvider(data)
    state = AnalysisState(tmp_path/'focus.db','focus')
    focused = UnifiedCaseAnalyzer(state,provider,mode=mode).run(deepcopy(data))
    pruned = set(focused['analysis_focus']['deferred_frame_keys'])
    assert len(pruned)==9 and provider.requests
    assert not {key for side,key,_ in provider.requests if side=='target'} & pruned
    assert len(focused['frame_plan'])==100
    assert sum(p.get('analysis_deferred',False) for p in focused['problems'])>=9
    # A changed policy recomputes derived results but reuses successful raw facts.
    provider.requests.clear()
    complete = UnifiedCaseAnalyzer(state,provider,mode=mode,focus_policy={'enabled':False}).run(deepcopy(data))
    assert not complete['analysis_focus']['deferred_frame_keys']
    assert pruned <= {key for side,key,_ in provider.requests if side=='target'}
    assert len(complete['frame_plan'])==100


def test_small_feature_stops_before_expensive_resolution(tmp_path, monkeypatch):
    import perfsage.unified_case_analysis as module
    data = context_from_population(population([[120]*3]))
    baseline = deepcopy(data['target']['frames'])
    for row in baseline:
        row.update(trace_path_id='baseline',function_cost=110,running_time=10)
    data['baseline']={'frames':baseline,'jank_frames':[]}
    analyzer=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'tiny.db','tiny'),RecordingProvider(data))
    prepare=analyzer.reader._prepare
    def paired(context, **kwargs):
        result=prepare(context, **kwargs)
        result['matches']={key:{'baseline_frame_key':'baseline::'+row['function_name'],'quality':'high'}
                           for key,row in result['target_by_key'].items()}
        return result
    # Isolate the pruning seam from the separate alignment quality gate.
    monkeypatch.setattr(analyzer.reader,'_prepare',paired)
    signature=('call','main',('root','small_work'))
    def measure(keys, kind, prepared): return {k:({signature:200},True) for k in keys}
    monkeypatch.setattr(analyzer.reader,'_measure_many',measure)
    seen=[]
    def verify(problems,*args):
        seen.extend(problems)
        return problems
    monkeypatch.setattr(module,'verify_features',verify)
    result=analyzer.run(data)
    assert result['analysis_focus']['deferred_feature_count']>0
    assert not any(p.get('evidence') for p in seen)
