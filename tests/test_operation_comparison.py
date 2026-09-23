from copy import deepcopy

from perfsage.operation_comparison import select_reference, comparison_metrics
from perfsage.scope_evidence import evidence_metrics
from perfsage.scoped_preview import evidence_tables, display_problem
from perfsage.finding_links import organize_findings, aggregate_scope_findings
from test_operation_first import dataset, Recording
from test_statistics_first import data_for_work, Statistics, run
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer


def test_offsets_use_independent_clocks_and_do_not_require_events():
    data=dataset(count=20)
    target,baseline=data['target']['frames'],data['baseline']['frames']
    ref=select_reference(target,baseline,location={'lifecycle':dict(kind='resume',ordinal=2,
        start_time_us=target[5]['kernel_time'],end_time_us=target[10]['kernel_time'])})
    assert ref['basis']=='operation_relative_interval'
    assert [r['function_name'] for r in ref['target']]==[r['function_name'] for r in ref['baseline']]
    assert len(ref['baseline'])==5


def test_short_baseline_falls_back_to_whole_operation_not_target_only():
    data=dataset(count=20)
    t,b=data['target']['frames'],data['baseline']['frames'][:3]
    ref=select_reference(t,b,location={'interaction':dict(kind='click',ordinal=3,
        start_time_us=t[15]['kernel_time'],end_time_us=t[-1]['kernel_time'])})
    assert ref['basis']=='whole_operation' and ref['fallback_reason']=='interval_unoccupied'
    assert len(ref['target'])==20 and len(ref['baseline'])==3
    assert select_reference(t,[])['basis']=='baseline_unavailable'


def test_corresponding_event_interval_survives_different_lifecycle_sequences():
    data=dataset(count=20)
    t,b=data['target']['frames'],data['baseline']['frames']
    def event(time,status): return dict(timestamp=time,status=status,thread_name='reader')
    te=[event(t[1]['kernel_time'],'resume'),event(t[10]['kernel_time'],'pause')]
    be=[event(b[0]['kernel_time'],'start'),event(b[3]['kernel_time'],'resume'),event(b[9]['kernel_time'],'pause')]
    ref=select_reference(t,b,te,be,dict(lifecycle=dict(kind='resume',ordinal=1)))
    assert ref['basis']=='event_interval'
    assert len(ref['target'])==9 and len(ref['baseline'])==6


def test_actual_operation_start_not_first_frame_sets_offset():
    data=dataset(count=20)
    t,b=data['target']['frames'],data['baseline']['frames']
    ref=select_reference(t,b,location={'interaction':dict(kind='click',ordinal=2,
        start_time_us=t[5]['kernel_time'],end_time_us=t[8]['kernel_time'])},
        origins={'target':t[0]['kernel_time']-20000,'baseline':b[0]['kernel_time']})
    assert ref['baseline'][0]['function_name']=='frame-6'


def test_statistics_baseline_compared_without_trace_or_frame_pairs(tmp_path,monkeypatch):
    class Different(Statistics):
        def load_frame_function_stats(self,*,side,frame_keys):
            values=[dict(function_name='bindRows',cnt=2,running_time=4,total_time=4)] if side=='baseline' else self.function
            return self.load(side,frame_keys,'frame_func_info',values)
    import perfsage.operation_reference as frame_matching
    monkeypatch.setattr(frame_matching,'match_target_janks',lambda data:dict(rows=[],requested_frames=0))
    _,trace,result=run(tmp_path,data_for_work(),Different())
    assert not trace.calls
    item=next(p for p in result['problems'] if p.get('statistics_evidence'))
    metric=evidence_metrics(item)[0]
    assert (metric['target'],metric['baseline'],metric['delta'])==(85,4,81)
    assert metric['pair_count']==0 and not item['operation_comparison']['paired_frames']
    assert '81.00' in display_problem(item)['title']
    assert '基线' in evidence_tables(item,'difference')
    assert item['result_type']=='phenomenon'


def test_statistical_missing_baseline_is_not_fabricated_zero(tmp_path):
    stats=Statistics()
    original=stats.load_frame_function_stats
    def missing(*,side,frame_keys):
        if side=='target': return original(side=side,frame_keys=frame_keys)
        return [dict(frame_key=k,status='not_extracted',frame_func_info=[]) for k in frame_keys]
    stats.load_frame_function_stats=missing
    _,trace,result=run(tmp_path,data_for_work(),stats)
    item=next(p for p in result['problems'] if p.get('statistics_evidence'))
    assert evidence_metrics(item)[0]['baseline'] is None
    assert evidence_metrics(item)[0]['delta'] is None
    assert result['macro_scopes'][0]['comparison']['differences']['jank_count']==6


def test_merged_trial_findings_still_compare_each_execution_separately(tmp_path):
    data=dataset(count=30,janks=3)
    second=deepcopy(data)
    for side in ('target','baseline'):
        for table,rows in second[side].items():
            for row in rows:
                row['test_scene_trial_id']=2
                if 'trace_path_id' in row: row['trace_path_id']+='-2'
            data[side][table].extend(rows)
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'two.db','test'),Recording(data)).run(data)
    parts=[part for p in result['problems'] if p.get('single_dataset_evidence')
        for part in p['operation_comparison'].get('parts',[p['operation_comparison']])]
    assert {p['scope']['test_scene_trial_id'] for p in parts}=={'1','2'}
    for part in parts:
        prefix='baseline::' if part['scope']['test_scene_trial_id']=='1' else 'baseline-2::'
        assert all(k.startswith(prefix) for k in part['baseline_sample_keys'])


def test_count_difference_retained_but_not_promoted_to_focus(tmp_path):
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'none.db','test'),None).run(dataset(count=20,janks=3))
    visible=organize_findings(result['problems'])['problems']
    assert not any(p.get('observation_kind')=='operation_population_difference' for p in visible)
    item=next(p for p in result['problems'] if p.get('observation_kind')=='operation_population_difference')
    assert evidence_metrics(item)[0]['target']==3
    assert evidence_metrics(item)[0]['baseline']==0
    assert item['result_type']=='phenomenon' and not item['root_causes']


def test_upper_scope_recomputes_population_metrics():
    comparison=dict(parts=[dict(metrics=[dict(label='函数耗时',unit='ms',target_values=[10,20],baseline_values=[2])]),
                           dict(metrics=[dict(label='函数耗时',unit='ms',target_values=[90],baseline_values=[8])])])
    m=comparison_metrics(comparison)[0]
    assert (m['target'],m['baseline'],m['delta'])==(20,5,15)


def test_same_operation_name_with_different_ordinals_keeps_baseline(tmp_path):
    data=dataset(count=20,janks=3)
    for table in data['baseline'].values():
        for row in table:
            row['operation_ordinal']=4
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'ordinal.db','test'),Recording(data)).run(data)
    assert result['macro_scopes'][0]['baseline']['frame_count']==20
    concrete=next(p for p in result['problems'] if p.get('single_dataset_evidence'))
    assert evidence_metrics(concrete)[0]['baseline'] is not None
    # Population association does not rewrite the stricter independent matcher.
    assert result['frame_matching']['counts']['unmatched']==3


def test_population_reference_never_borrows_another_execution(tmp_path):
    data=dataset(count=20,janks=3)
    for table in data['baseline'].values():
        for row in table: row['test_scene_trial_id']=2
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'isolation.db','test'),Recording(data)).run(data)
    assert result['macro_scopes'][0]['baseline']['frame_count']==0
    assert not any(p.get('operation_comparison') for p in result['problems'] if not p.get('frame_presence_evidence'))
    assert next(p for p in result['problems'] if p.get('frame_presence_evidence'))['frame_presence_evidence']['baseline']==0


def test_comparison_summary_visible_in_console():
    import logging
    from perfsage.diagnostics import ConsoleProgressFilter
    record=logging.LogRecord('perfsage.pipeline',logging.INFO,__file__,1,
        'stage=operation_comparison event=completed operations=2 baseline_available=2 comparable_findings=3',(),None)
    assert ConsoleProgressFilter().filter(record)
