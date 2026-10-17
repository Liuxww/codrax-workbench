"""A matched CompThread participates in the selected frame's shared analysis."""
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage.analysis.fence_chain import composition_scopes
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






