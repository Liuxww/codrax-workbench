from copy import deepcopy
import logging

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.analysis_state import AnalysisState
from perfsage.diagnosis_orchestrator import _frame_key
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
from perfsage.operation_reference import match_references
from perfsage.finding_links import organize_findings
from perfsage.scoped_preview import evidence_tables


def dataset(count=240, janks=12, baseline=True):
    data={}
    for side in ('target','baseline'):
        start=100000 if side=='target' else 9000000
        rows=[dict(app_name='Reader',process_name='reader',test_scene_name='Browse',test_scene_trial_id=1,
            operation_ordinal=1,atom_scene_operation='scroll',operation_type='swipe',thread_id=100,
            trace_path_id=side,function_name='frame-'+str(i),kernel_time=start+i*20000,
            function_cost=120+i if side=='target' and i<janks else 8,
            running_time=85 if side=='target' and i<janks else 4,is_display=True) for i in range(count)]
        data[side]=dict(frames=rows,jank_frames=deepcopy(rows[:janks]) if side=='target' else [],
            events=[dict(app_name='Reader',test_scene_name='Browse',test_scene_trial_id=1,operation_ordinal=1,
                timestamp=start-1000,status='input',type='swipe',thread_name='reader')],operations=[])
    if not baseline: data['baseline']={}
    return data


class Recording(DemoProgressiveTraceProvider):
    def __init__(self,data):
        super().__init__(data); self.calls=[]

    def query_batch(self,queries):
        self.calls.extend((q.side,q.frame_key['trace_path_id']+'::'+q.frame_key['function_name'],q.fact_type) for q in queries)
        return super().query_batch(queries)


def test_operation_first_no_full_alignment_and_exact_target_coverage(tmp_path,monkeypatch,caplog):
    data=dataset(count=2000)
    provider=Recording(data)
    analyzer=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'op.db','test'),provider,interaction_matching=True)
    monkeypatch.setattr(analyzer.reader,'_alignment',lambda *a: (_ for _ in ()).throw(AssertionError('full matching forbidden')))
    with caplog.at_level(logging.INFO,logger='perfsage.pipeline'):
        result=analyzer.run(data)
    assert result['analysis_strategy']=='operation_first'
    assert result['reference_comparison']['requested_frames']==0
    assert result['frame_matching']['requested_frames']==12
    assert result['frame_matching']['scored_pairs']<=12*34
    target_keys={_frame_key(r) for r in data['target']['jank_frames']}
    assert {k for s,k,_ in provider.calls if s=='target'}==target_keys
    assert len({k for s,k,_ in provider.calls if s=='baseline'})<=3
    concrete=[p for p in result['problems'] if p.get('single_dataset_evidence')]
    assert concrete and concrete[0]['impact']['affected_frames']==12
    assert concrete[0]['impact']['expected_benefit_frames']==12
    assert all('reference_comparison' not in p for p in concrete)
    assert all(p.get('operation_comparison') for p in concrete)
    assert concrete[0]['operation_comparison']['metrics'][0]['baseline'] is not None
    assert result['jank_delta']['counts'].get('not_requested',0)==0
    assert result['macro_scopes'][0]['comparison']['differences']['jank_count']==12
    assert not result['jank_delta']['supported_new_frame_keys']
    assert not any(p.get('observation_kind')=='unmatched_jank' for p in result['problems'])
    assert 'full_frame_matching=disabled' in caplog.text
    html=evidence_tables(concrete[0],'difference')
    assert '函数调用次数' in html and '基线参照样本' not in html
    provider.calls.clear()
    resumed=analyzer.run(data)
    assert not provider.calls
    assert resumed['problems']==result['problems']


def test_missing_baseline_does_not_suppress_concrete_target_facts(tmp_path):
    data=dataset(baseline=False)
    provider=Recording(data)
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'missing.db','test'),provider).run(data)
    assert organize_findings(result['problems'])['problems']
    assert all(side=='target' for side,_,_ in provider.calls)
    assert result['jank_delta']['counts']=={'unmatched_target':12}
    assert result['frame_matching']['counts']['unmatched']==12


def test_no_janks_no_deep_queries_or_matching(tmp_path):
    data=dataset(janks=0)
    provider=Recording(data)
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'normal.db','test'),provider).run(data)
    assert not provider.calls and not result['alignments']
    assert not result['problems']


def prepared(data):
    from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
    return ActiveDiagnosisOrchestrator()._prepare(data,align=False)


def test_reference_never_crosses_trial_process_or_click_ordinal():
    data=dataset(count=30)
    key=_frame_key(data['target']['frames'][2])
    for row in data['baseline']['frames']: row['test_scene_trial_id']=2
    assert match_references(prepared(data),[key])['matched_frames']==0
    for row in data['baseline']['frames']:
        row['test_scene_trial_id']=1; row['process_name']='different'
    assert match_references(prepared(data),[key])['matched_frames']==0
    for row in data['baseline']['frames']: row['process_name']='reader'
    event=deepcopy(data['baseline']['events'][0]); event['timestamp']-=1000
    data['baseline']['events'].insert(0,event)
    assert match_references(prepared(data),[key])['matched_frames']==0


def test_reference_ambiguity_and_expired_events_not_forced():
    data=dataset(count=100,janks=3)
    key=_frame_key(data['target']['frames'][2])
    copy=deepcopy(data['baseline']['frames'][2]); copy['function_name']='frame-duplicate'
    data['baseline']['frames'].append(copy)
    result=match_references(prepared(data),[key])
    # Equal semantic candidates must not be resolved by arbitrary key order.
    assert result['matched_frames']==0
    late=_frame_key(data['target']['frames'][99])
    assert match_references(prepared(data),[late])['matched_frames']==0


def test_unmatched_reference_is_not_a_manual_review_issue():
    problem=dict(problem_id='missing',observation_kind='unmatched_jank',scope={},title='no pair',
                 impact=dict(affected_frames=1,affected_frame_keys=['t']))
    assert organize_findings([problem])==dict(problems=[],pending=[])


def test_target_wait_rendering_does_not_reintroduce_regression_or_preemption():
    from perfsage.scoped_preview import display_problem
    problem=dict(title='Worker等待CPU较长',evidence_basis='target_feature',
        wait_cause_evidence={'code':'cpu_competition','threads':['Worker'],
            'competitors':[dict(thread='Busy',cpu_load=20)]})
    title=display_problem(problem)['title']
    assert '增加' not in title and '抢占' not in title and 'Busy' in title


def test_different_operation_durations_are_not_frame_pairing_prerequisites(tmp_path):
    data=dataset(count=60,janks=6)
    data['baseline']['frames']=data['baseline']['frames'][:30]
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'length.db','test'),Recording(data)).run(data)
    stats=result['macro_scopes'][0]
    assert stats['target']['frame_count']==60 and stats['baseline']['frame_count']==30
    assert stats['target']['jank_rate']==.1 and stats['baseline']['jank_rate']==0
    assert stats['comparison']['differences']['observed_span_ms']>0
    assert result['frame_matching']['requested_frames']==6
    assert result['reference_comparison']['requested_frames']==0
