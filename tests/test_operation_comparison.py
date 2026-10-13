from copy import deepcopy

from perfsage.operation_comparison import select_reference, comparison_metrics
from perfsage.scope_evidence import evidence_metrics
from perfsage.scoped_preview import evidence_tables, display_problem
from perfsage.finding_links import organize_findings, aggregate_scope_findings
from test_operation_first import dataset, Recording
from perfsage.analysis_state import AnalysisState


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


def test_upper_scope_recomputes_population_metrics():
    comparison=dict(parts=[dict(metrics=[dict(label='函数耗时',unit='ms',target_values=[10,20],baseline_values=[2])]),
                           dict(metrics=[dict(label='函数耗时',unit='ms',target_values=[90],baseline_values=[8])])])
    m=comparison_metrics(comparison)[0]
    assert (m['target'],m['baseline'],m['delta'])==(20,5,15)


def test_comparison_summary_visible_in_console():
    import logging
    from perfsage.diagnostics import ConsoleProgressFilter
    record=logging.LogRecord('perfsage.pipeline',logging.INFO,__file__,1,
        'stage=operation_comparison event=completed operations=2 baseline_available=2 comparable_findings=3',(),None)
    assert ConsoleProgressFilter().filter(record)
