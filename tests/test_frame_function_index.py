"""Runtime accelerators preserve clipping and do not cache analysis decisions."""
from copy import deepcopy
import pytest
from perfsage.frame_function_index import FrameFunctionIndex
from perfsage.frame_behavior_context import enrich_frames


def fixture():
    functions={'10':[dict(id=1,parent_id=None,name='Choreographer#doFrame 7',start_ns=0,end_ns=10000000),
        dict(id=2,parent_id=1,name='RV OnLayout',start_ns=1000000,end_ns=8000000)],
        '20':[dict(id=3,parent_id=None,name='DrawFrames 7',start_ns=5000000,end_ns=11000000),
        dict(id=4,parent_id=3,name='Texture upload(7)',start_ns=6000000,end_ns=9000000)]}
    frame=dict(thread_id=10,kernel_time=0,_vnext_start_ns=0,_vnext_end_ns=10000000,
        _vnext_row_id=1,_vnext_vsync_id=7,_frame_platform='aosp')
    return functions,frame




def test_different_fact_batches_do_not_reuse_mutated_templates():
    functions,frame=fixture()
    first=enrich_frames([deepcopy(frame)],functions)
    functions['10'][1]['name']='changed'
    second=enrich_frames([deepcopy(frame)],functions)
    assert first!=second
    assert 'changed' in second[0]['_behavior_profile']


