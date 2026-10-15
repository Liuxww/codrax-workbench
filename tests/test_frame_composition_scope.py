"""A matched CompThread participates in the selected frame's shared analysis."""
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage.analysis.fence_chain import composition_scopes
from perfsage.trace_pipeline_vnext import query_snapshot
from perfsage.vnext.window_analysis import _analyze_one_trace
from perfsage.vnext.window_pipeline import WindowTrace,TraceBounds
from perfsage.vnext.window_report import build_fence_window_payload
from test_application_fence_enrichment import trace_raw
from test_android_joint_frame import raw_fixture


def facts():
    raw=raw_fixture();raw.update(trace_raw())
    raw['states']={tid:[[0,500_000_000,'running',1,2,int(tid)%4]] for tid in raw['thread_names']}
    raw['wakes']={};raw['last_ns']=500_000_000
    return raw


def test_native_composition_requires_unique_exact_application_identity():
    raw=facts();app=dict(thread_id=10,start_ns=10_000_000,end_ns=80_000_000)
    matched=composition_scopes(raw,[app],'guest')
    assert matched[0][0]['thread_id']==32
    assert composition_scopes(raw,[dict(app,thread_id=99)],'guest')==[[]]
    assert composition_scopes(raw,[dict(app,start_ns=app['start_ns']+1)],'guest')==[[]]
    assert composition_scopes(raw,[app,app],'guest')==[[],[]]
    raw=facts();raw['functions']['11'][0]['name']='DrawFrames 777'
    assert composition_scopes(raw,[app],'guest')==[[]]
    with pytest.raises(ValueError):composition_scopes(facts(),[dict(app,end_ns=app['start_ns'])],'guest')


def test_source_index_is_shared_by_queries_and_not_transported(monkeypatch):
    import pickle
    from concurrent.futures import ThreadPoolExecutor
    from perfsage.analysis import fence_chain
    from perfsage.fact_query_index import FactQueryIndex
    raw=facts();raw['_fact_query_index']=FactQueryIndex();fence_chain.catalogue(raw)
    app=dict(thread_id=10,start_ns=10_000_000,end_ns=80_000_000)
    bound=fence_chain._bound;calls=[]
    def binding(library,name,args):
        function=bound(library,name,args)
        if name!='perfsage_frame_composition_create':return function
        def create(*values):
            calls.append(True);return function(*values)
        return create
    monkeypatch.setattr(fence_chain,'_bound',binding)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:composition_scopes(raw,[app],'guest'),range(16)))
    assert calls==[True] and all(row==results[0] for row in results)
    restored=pickle.loads(pickle.dumps(raw['_fact_query_index']))
    assert not restored._composition_indexes
    raw['_fact_query_index']=restored
    assert composition_scopes(raw,[app],'guest')==results[0] and calls==[True,True]


def test_invalid_batch_does_not_publish_partial_native_matches():
    import ctypes
    import numpy as np
    from perfsage.analysis.fence_chain import _CompositionIndex
    from perfsage.analysis.decision_kernel import _bound
    index=_CompositionIndex(facts(),'guest');pointer=ctypes.POINTER(ctypes.c_int64)
    rows=np.asarray([[10,10_000_000,80_000_000],[10,1,1]],dtype=np.int64)
    output=np.full((2,3),777,dtype=np.int64)
    call=_bound(index.library,'perfsage_frame_composition_query',(ctypes.c_void_p,pointer,ctypes.c_size_t,pointer))
    assert call(index.handle,rows.ctypes.data_as(pointer),len(rows),output.ctypes.data_as(pointer))==2
    assert np.all(output==777)


def test_composition_can_supply_the_same_frames_root_and_evidence():
    raw=facts();comp=raw['functions']['32'][0];comp['end_ns']=330_000_000
    raw['functions']['32'].append(dict(id=900,parent_id=comp['id'],name='CompositionBusiness',
        start_ns=211_000_000,end_ns=329_000_000))
    before=deepcopy(raw['functions'])
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500_000_000))
    result,=_analyze_one_trace('synthetic',[dict(row=2,start_ms=60,end_ms=75,local_trace='synthetic',
        application_name='com.test.app')],'fence-gap',{'_scheduler_platform':'guest'},'numpy','aosp',
        trace_loader=lambda *a:trace)
    assert len(result['details'])==1
    detail=result['details'][0]
    assert detail['evidence_status']=='supported' and detail['function']=='CompositionBusiness'
    assert {row['thread_id'] for row in detail['result']['frame_thread_facts']}=={10,11,32}
    assert detail['frame']['start_ns']==10_000_000 and detail['frame']['end_ns']==80_000_000
    assert not result.get('related_thread_analysis')
    payload=build_fence_window_payload(dict(windows=[result],trace_count=1))
    item,=payload['frame']['items']
    chart=item['trace_evidence']['target']
    tracks={row['thread_key'] for row in chart['tracks']}
    assert tracks=={'10','11','32'}
    ids={event['id'] for track in chart['tracks'] if track['thread_key']=='32'
        for event in track.get('events') or [] if event['name']=='CompositionBusiness'}
    assert ids.intersection(row['id'] for row in chart['evidence_events'])
    assert item['target']['frame_duration_ms']==70
    assert any(row['role']=='composition' and row['thread_id']==32 for row in item['target']['scheduler_threads'])
    assert raw['functions']==before


def test_composition_joins_without_renderer_and_preserves_device_timeline_once():
    raw=facts();raw['cpu_frequencies']={'0':[(0,1000,1),(200_000_000,2000,2)]}
    scopes=[dict(thread_id=32,start_ns=210_000_000,end_ns=230_000_000,role='composition')]
    main=dict(thread_id=10,start_time_us=10_000,end_time_us=80_000,analysis_depth='deep',
        _frame_composition_scopes=scopes)
    result,=query_snapshot(raw,[main],'numpy')
    assert 'joint_frame_scope' in result and 'android_frame_scope' not in result
    assert {row['thread_id'] for row in result['functions']}=={10,32}
    intervals=result['resource_context']['cpu_frequency_intervals']
    assert sum(row['end_ns']-row['start_ns'] for row in intervals)==220_000_000
    assert {row['frequency'] for row in intervals}=={1000,2000}
    plain,=query_snapshot(raw,[dict(main,_single_thread_scope=True)],'numpy')
    assert 'frame_composition_scopes' not in plain


def test_short_frames_keep_multiframe_analysis_and_include_composition_work():
    raw=facts();raw['functions']['10'][0]['end_ns']=20_000_000
    comp=raw['functions']['32'][0]
    raw['functions']['32'].append(dict(id=900,parent_id=comp['id'],name='decodeBitmap composition.jpg',
        start_ns=211_000_000,end_ns=229_000_000))
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500_000_000))
    def forbidden(*args,**kwargs):raise AssertionError('short frames must not enter single-frame roots')
    result,=_analyze_one_trace('synthetic',[dict(row=2,start_ms=60,end_ms=75,local_trace='synthetic',
        application_name='com.test.app')],'fence-gap',{'_scheduler_platform':'guest'},'numpy','aosp',
        trace_loader=lambda *a:trace,frame_analyzer=forbidden)
    assert result['frame_decision']['kind']=='short_frames'
    assert all(row['evidence_status']=='insufficient' for row in result['details'])
    assert any(row['root_cause_id']=='image_decode' and any(marker['thread_id']==32
        for marker in row['trace_markers']) for row in result['interval_work'])
    chart=result['interval_trace_evidence']['target']
    assert any(track['thread_key']=='32' and any(event['name']=='decodeBitmap composition.jpg'
        for event in track.get('events') or []) for track in chart['tracks'])
    assert chart['focus']['end_ms']==(75_000_000-chart['start_ns'])/1e6
