"""Pair roots use the shared bounded kernel, preserving raw-difference decisions."""
from copy import deepcopy
import pytest
from perfsage.analysis.decision_kernel import supports
from test_paired_raw_investigation import finding


def pairs(count):
    output=[]
    for i in range(count):
        target=finding('t',100_000_000,100_000_000 if i%2 else 30_000_000)
        baseline=finding('b',5_000_000,5_000_000)
        target.update(observation_id='t%d'%i,source_id='s',side='target')
        baseline.update(observation_id='b%d'%i,source_id='baseline',side='baseline')
        output.append((target,baseline))
    return output


























def test_native_header_validation_publishes_no_partial_siblings():
    import ctypes
    import numpy as np
    from perfsage.analysis.decision_kernel import _bound
    from perfsage.interval_ops import native_library
    if not supports('perfsage_pair_admission_abi'):pytest.skip('native header admission unavailable')
    ptr=ctypes.POINTER(ctypes.c_int64)
    invoke=_bound(native_library(),'perfsage_plan_pairs',(ptr,ctypes.c_size_t,ctypes.c_double,ctypes.c_double,ptr))
    raw=np.asarray([[0,100,0,25,-1,-1,0,0,0,0,100,0,0,0,0,25,0,0,0,0]]*2,dtype=np.int64)
    output=np.full((2,21),17,dtype=np.int64)
    def call():return invoke(raw.ctypes.data_as(ptr),2,0.,0.,output.ctypes.data_as(ptr))
    raw[1,1]=-1
    assert call()==2 and np.all(output==17)
    raw[1,1]=100
    assert call()==0
    assert output[:,13:21].tolist()==[[75,75,0,0,0,0,100,25]]*2


































