from pathlib import Path
from perfsage.vnext.window_analysis import _analyze_one_trace,_fence_frame_decision,_window_frame_decision
from perfsage.vnext.window_pipeline import WindowTrace,TraceBounds


def test_restored_window_never_calls_rs_reverse_analysis(monkeypatch):
    from perfsage.vnext import window_fence_chain
    from test_application_fence_enrichment import trace_raw,query
    raw=trace_raw();calls=[]
    def forbidden(*a,**kw):raise AssertionError('RS reverse analysis is disabled in the restored entry')
    monkeypatch.setattr(window_fence_chain,'resolve',forbidden)
    def facts(raw,requests,backend):calls.extend(requests);return query(raw,requests,backend)
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500_000_000))
    result,=_analyze_one_trace('synthetic',[dict(row=2,start_ms=60,end_ms=75,local_trace='synthetic',
        application_name='com.test.app')],'fence-gap',{'_scheduler_platform':'guest'},'numpy','aosp',
        trace_loader=lambda *a:trace,facts_query=facts,
        frame_analyzer=lambda *a,**kw:([dict(status='supported',mechanism='function_load',function='OriginalPaint')],[],None),
        chart_projector=lambda *a:None)
    assert result['frame_decision']['kind']=='long_frame'
    assert result['details'][0]['conclusion']=='OriginalPaint高负载'
    assert not {30,31,32}.intersection(q['thread_id'] for q in calls)
    assert 'associated_chains' not in result['frame_decision']
    # This fixture's only over-threshold gap is anchored at trace start, so it
    # has no preceding application frame and the established lookback stands.
    assert result['frame_decision']['frame_scope_source']=='fixed_lookback_fallback'
    assert result['frame_decision']['frame_scope']['status']==3


def test_restored_cpp_fence_admission_retains_wait_semantics_and_ambiguity():
    frames=[dict(thread_id=10,start_ns=35_000_000,end_ns=45_000_000,marker_complete=True)]
    raw=dict(thread_names={'33':'fence'},functions={'33':[
        dict(name='Waiting for PresentFence_0 1',start_ns=25_000_000,end_ns=30_000_000),
        dict(name='Waiting for PresentFence_0 2',start_ns=60_000_000,end_ns=100_000_000)]})
    decision=_window_frame_decision(frames,25_000_000,90_000_000,60)
    selected=_fence_frame_decision(raw,frames,25_000_000,90_000_000,50_000_000,decision)
    assert selected['kind']=='fence_frame'
    assert selected['present_fence_gap']['timestamp_semantics'] in ('wait_slice','wait_return_upper_bound')
    ambiguous=_fence_frame_decision(raw,frames+[dict(frames[0],thread_id=11)],25_000_000,90_000_000,50_000_000,decision)
    assert ambiguous['association_status']=='unattributed'
