"""Native interval metadata reuses admitted events and actual source bounds."""
from test_native_frame_matching_m02 import actual_m02_candidate,isolated_marker_history,run_raw
from test_native_cleanup_matching_sync import execute,frame


def test_shared_paired_events_provide_the_same_interval_for_multiple_frames(tmp_path):
    gesture=('ACTION_DOWN','ACTION_MOVE','ACTION_UP')
    _,_,matching=run_raw(tmp_path,[
        ('target','target',[(1,1.,.001,gesture),(41,1.5,.08,('PaintWork',)),
                            (42,2.,.08,('PaintWork',)),(2,3.,.001,gesture)]),
        ('baseline','baseline',[(900,1.,.001,gesture),(901,1.5,.01,('PaintWork',)),
                                (902,2.,.01,('PaintWork',)),(903,3.,.001,gesture)])],operations=True)
    rows=matching['rows'];assert len(rows)==2 and matching['counts']['unmatched']==0
    contexts=[row['codrax_context'] for row in rows]
    assert all(c['schema']=='aligned-trace-context/1' and c['basis']=='paired_key_events' for c in contexts)
    for side in ('target','baseline'):
        first=contexts[0][side]
        assert first==contexts[1][side]
        assert first['source_id']==side
        assert 1_000_000_000<=first['start_ns']<=1_001_000_000
        assert 3_000_000_000<=first['end_ns']<=3_001_000_000
        assert first['trace_start_ns']<=first['start_ns']<first['end_ns']<=first['trace_end_ns']


def test_missing_frame_pair_retains_baseline_trace_context_without_reusing_a_frame(tmp_path):
    result=execute(tmp_path,[frame(41,1.2,.08),frame(42,1.5,.08)],
        [frame(901,1.2,.01,tid=300)])
    matching=result['analysis']['comparison_contract']['frame_matching']
    assert matching['counts']['unmatched']==1
    unmatched,=[row for row in matching['rows'] if row['status']=='unmatched']
    context=unmatched['codrax_context']
    assert context['basis']=='same_execution_operation' and context['baseline']
    assert context['baseline_frame_confirmed'] is False
    assert not unmatched.get('baseline_observation_id')
    assert len(matching['baseline_references'])==1


def test_single_version_uses_bound_operation_with_actual_trace_limits(tmp_path):
    _,_,matching=run_raw(tmp_path,[('target','target',[(41,1.5,.08,('PaintWork',))])],operations=True)
    row,=matching['rows'];context=row['codrax_context']
    assert context['basis']=='same_execution_operation' and context['baseline'] is None
    assert context['target']['start_ns']==900_000_000
    assert context['target']['end_ns']==3_000_000_000
    assert context['target']['trace_start_ns']<context['target']['trace_end_ns']


def test_different_operation_never_supplies_baseline_context(tmp_path):
    result=execute(tmp_path,[frame(41,1.2,.08)],[frame(901,1.2,.01)],baseline_operation='close')
    matching=result['analysis']['comparison_contract']['frame_matching']
    row,=matching['rows'];assert row['status']=='unmatched'
    context=row['codrax_context']
    assert context['baseline'] is None


def test_explicit_unscoped_trace_pair_has_original_source_ranges(tmp_path):
    _,_,matching=run_raw(tmp_path,[
        ('target','target',[(41,1.5,.08,('TargetWork',))]),
        ('baseline','baseline',[(901,1.5,.01,('BaselineWork',))])])
    row,=matching['rows'];context=row['codrax_context']
    assert context['basis']=='original_traces'
    assert context['source_pair_basis']=='explicit_source_pair'
    for side in ('target','baseline'):
        window=context[side]
        assert window['source_id']==side
        assert window['start_ns']==window['trace_start_ns']
        assert window['end_ns']==window['trace_end_ns']


def test_single_unscoped_trace_falls_back_to_its_original_bounds(tmp_path):
    _,_,matching=run_raw(tmp_path,[('target','target',[(41,1.5,.08,('TargetWork',))])])
    row,=matching['rows'];context=row['codrax_context']
    assert context['basis']=='original_traces' and context['baseline'] is None
    assert context['target']['start_ns']==context['target']['trace_start_ns']
    assert context['target']['end_ns']==context['target']['trace_end_ns']
