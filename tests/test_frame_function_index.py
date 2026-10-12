"""Runtime accelerators preserve clipping and do not cache analysis decisions."""
from copy import deepcopy
import pytest
from perfsage.frame_function_index import FrameFunctionIndex
from perfsage.frame_behavior_context import enrich_frames
from perfsage.frame_render_context import attach_render_context
from perfsage import trace_pipeline_vnext as pipeline


def fixture():
    functions={'10':[dict(id=1,parent_id=None,name='Choreographer#doFrame 7',start_ns=0,end_ns=10000000),
        dict(id=2,parent_id=1,name='RV OnLayout',start_ns=1000000,end_ns=8000000)],
        '20':[dict(id=3,parent_id=None,name='DrawFrames 7',start_ns=5000000,end_ns=11000000),
        dict(id=4,parent_id=3,name='Texture upload(7)',start_ns=6000000,end_ns=9000000)]}
    frame=dict(thread_id=10,kernel_time=0,_vnext_start_ns=0,_vnext_end_ns=10000000,
        _vnext_row_id=1,_vnext_vsync_id=7,_frame_platform='aosp')
    return functions,frame


def test_shared_index_keeps_profiles_and_render_association_without_repreparing(monkeypatch):
    from perfsage import frame_behavior_context as behavior
    functions,frame=fixture();before=deepcopy(functions)
    raw=dict(functions=functions,thread_process_ids={'10':10,'20':10})
    expected=enrich_frames([deepcopy(frame)],functions)
    attach_render_context(expected,raw)
    calls=[];original=behavior.anchor_name
    def count(name):calls.append(name);return original(name)
    monkeypatch.setattr(behavior,'anchor_name',count)
    index=FrameFunctionIndex(functions)
    for _ in range(3):
        actual=enrich_frames([deepcopy(frame)],functions,function_index=index)
        attach_render_context(actual,raw,function_index=index)
        assert actual==expected
    assert len(calls)==4
    assert functions==before
    assert index.draws()[7][0][1] is functions['20'][0]


def test_different_fact_batches_do_not_reuse_mutated_templates():
    functions,frame=fixture()
    first=enrich_frames([deepcopy(frame)],functions)
    functions['10'][1]['name']='changed'
    second=enrich_frames([deepcopy(frame)],functions)
    assert first!=second
    assert 'changed' in second[0]['_behavior_profile']


@pytest.mark.parametrize('backend',['python','numpy'])
def test_duplicate_function_windows_intersect_once_preserving_independent_owners(monkeypatch,backend):
    functions,_=fixture();windows=[(0,6000000),(6000000,10000000),(0,6000000)]
    seen=[];original=pipeline.interval_pairs
    def count(functions,queries,backend):
        seen.append(list(queries));return original(functions,queries,backend)
    monkeypatch.setattr(pipeline,'interval_pairs',count)
    actual=pipeline._plan_function_windows(functions['10'],windows,backend)
    assert seen==[windows[:2]]
    assert actual.selected[0]==actual.selected[2]
    assert actual.selected[0] is not actual.selected[2]
    assert actual.keys==[(0,0),(0,1),(1,0),(1,1),(2,0),(2,1)]
    assert actual.windows==[(0,6000000),(1000000,6000000),(6000000,10000000),
        (6000000,8000000),(0,6000000),(1000000,6000000)]
