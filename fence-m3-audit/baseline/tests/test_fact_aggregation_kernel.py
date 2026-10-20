"""Disjoint blocker facts retain identity, totals, first metadata and ordering."""
from copy import deepcopy
import ctypes
import random
import numpy as np
import pytest
from perfsage.analysis.decision_kernel import supports,_bound


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_merge_fact_numbers'):pytest.skip('fact number aggregation unavailable')












def test_native_overflow_and_inconsistent_identity_publish_nothing():
    from perfsage.interval_ops import native_library
    ptr=ctypes.POINTER(ctypes.c_int64)
    invoke=_bound(native_library(),'perfsage_merge_fact_numbers',(ptr,ctypes.c_size_t,ctypes.c_size_t,ptr,ptr))
    rows=np.asarray([[0,0,2**63-1,0,0,0,0],[0,0,1,0,0,0,0]],dtype=np.int64)
    output=np.full((1,3),17,dtype=np.int64);order=np.full(1,29,dtype=np.int64)
    def run():return invoke(rows.ctypes.data_as(ptr),2,1,output.ctypes.data_as(ptr),order.ctypes.data_as(ptr))
    assert run()==2 and np.all(output==17) and np.all(order==29)
    rows[:]=[[0,0,1,0,0,0,0],[0,1,1,0,0,0,0]]
    assert run()==2 and np.all(output==17) and np.all(order==29)
