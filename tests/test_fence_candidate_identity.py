from copy import deepcopy

import pytest

from perfsage.vnext import window_analysis as windows
from perfsage.vnext.window_pipeline import WindowRequest
from test_window_pipeline import row, trace_for, window_cases


def raw_frames():
    raw=deepcopy(window_cases()['short'][0])
    raw['thread_names'].update({'10':'com.example.app','20':'RenderThread'})
    raw['thread_process_ids']={'10':100,'20':100}
    raw['states']['10']=[(0,100_000_000,'sleep',None,1,1)]
    return raw


@pytest.mark.parametrize('kind',['fence_frame','short_frames'])
def test_decision_candidates_have_priority_and_receive_deep_queries(kind):
    raw=raw_frames();trace=trace_for(raw)
    frames,_=windows._relevant_frames(raw,0,80_000_000,lookback_ns=50_000_000,frame_platform='aosp')
    preferred=frames[0]
    decision=dict(kind=kind,representative=preferred if kind=='fence_frame' else None,
        candidate_frames=[preferred],threshold_ns=33_333_334,refresh_period_ns=16_666_667,
        interval=dict(start_ns=preferred['start_ns'],end_ns=preferred['end_ns'],interval_ns=2_000_000))
    request=WindowRequest(row(0,80),'fence-gap','python','aosp',0,80_000_000,60,{})
    selected=windows._select_window_scope(request,trace,(frames,False,None),decision_override=decision)
    assert selected.candidates==[preferred]
    assert selected.ownership_frames==[preferred]
    assert selected.queries[0]['analysis_depth']=='deep'
    assert selected.queries[0]['frame_vsync_id']==1


def test_same_tid_recorded_process_alias_requires_exact_render_frame_id():
    raw=raw_frames()
    raw['thread_process_ids']={'10':200,'20':100}
    raw['_thread_process_aliases']={'10':[100,200]}
    raw['functions']['20']=[dict(name='DrawFrames 7',start_ns=1_000_000,end_ns=4_000_000,process_id=100),
        dict(name='eglSwapBuffers',start_ns=2_000_000,end_ns=3_000_000,process_id=100)]
    main=dict(thread_id=10,name='doFrame 7',process_id=200,start_ns=0,end_ns=2_000_000)
    result=windows._renderthread_swaps(raw,0,10_000_000,[10],[main])
    assert result['status']=='observed' and result['association']=='frame_vsync_id'
    assert result['frame_submissions'][0]['submission_count']==1
    assert result['process_resolution']=='frame_process_and_recorded_tid_aliases'
    main['name']='doFrame 8'
    mismatch=windows._renderthread_swaps(raw,0,10_000_000,[10],[main])
    assert mismatch['markers']==[]
    assert mismatch['frame_submissions'][0]['status']=='render_frame_not_observed'
    raw.pop('_thread_process_aliases');raw.pop('_renderthread_swap_catalog')
    unrelated=windows._renderthread_swaps(raw,0,10_000_000,[10],[dict(main,name='doFrame 7')])
    assert unrelated['status']=='no_matching_render_thread'


def test_same_tid_frame_specific_pid_not_last_thread_mapping():
    raw=raw_frames();raw['thread_process_ids']['10']=200
    main=dict(thread_id=10,name='doFrame 1',process_id=100,start_ns=0,end_ns=2_000_000)
    result=windows._renderthread_swaps(raw,0,5_000_000,[10],[main])
    assert result['attribution']=='same_process'
    assert result['application_pid']==100
    assert result['frame_submissions'][0]['render_frames'][0]['frame_id']=='1'


def test_harmony_vsync_id_is_not_an_aosp_render_frame_id():
    raw=raw_frames()
    frame=dict(thread_id=10,name='H:OnVsyncEvent now:123',platform='openharmony',
               frame_id='1',process_id=100,start_ns=0,end_ns=2_000_000)
    result=windows._renderthread_swaps(raw,0,5_000_000,[10],[frame])
    assert result['status']=='render_path_not_applicable'
    assert result['markers']==[] and result['thread_ids']==[]


def test_duplicate_frame_id_in_multiple_alias_processes_remains_ambiguous():
    raw=raw_frames();raw['_thread_process_aliases']={'10':[100,200]}
    raw['thread_names']['30']='RenderThread';raw['thread_process_ids']['30']=200
    raw['functions']['30']=[dict(name='DrawFrames 1',start_ns=0,end_ns=4_000_000,process_id=200)]
    frame=dict(thread_id=10,name='doFrame 1',process_id=100,start_ns=0,end_ns=2_000_000)
    result=windows._renderthread_swaps(raw,0,5_000_000,[10],[frame])
    assert result['markers']==[]
    assert result['frame_submissions'][0]['status']=='render_identity_ambiguous'


def test_full_window_repro_72_rows_have_candidates_and_details_without_generic_placeholder():
    raw=raw_frames()
    # Keep normal sleeps between callbacks, and a submission within each
    # exactly numbered render frame. No fabricated root is needed here.
    for index,render in enumerate(raw['functions']['20'][:]):
        raw['functions']['20'].append(dict(name='eglSwapBuffers',start_ns=render['start_ns']+1_000_000,
            end_ns=render['start_ns']+1_500_000,process_id=100))
    rows=[row(0,80,number=index) for index in range(1,73)]
    results=windows._analyze_one_trace('fence-repro.trace',rows,'fence-gap',{},'python',
        frame_platform='aosp',trace_loader=lambda *args:trace_for(raw),
        frame_analyzer=lambda *args,**kw:([dict(status='insufficient',mechanism='unknown')],[],None))
    assert len(results)==72
    assert all(result['candidate_thread_count']>0 and result['details'] for result in results)
    assert results[71]['renderthread_submission']['attribution']=='same_process'
    assert all(result['conclusion']=='应用已提交Buffer，送显状态待确认' for result in results)


def test_short_frame_specific_cause_overrides_submission_pending():
    results=windows._analyze_one_trace('fence-repro.trace',[row(0,80)],'fence-gap',{},'python',
        frame_platform='aosp',trace_loader=lambda *args:trace_for(raw_frames()),
        frame_analyzer=lambda *args,**kw:([dict(status='supported',mechanism='function_load',
            function='BusinessTask',candidate_impact_ns=2_000_000)],[],None))
    assert results[0]['details'] and results[0]['conclusion']=='BusinessTask高负载'
