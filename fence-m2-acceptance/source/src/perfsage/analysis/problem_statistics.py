"""Borrow compact report measurements; C++ owns unions, bounds and ranking."""
import ctypes
import numpy as np
from .decision_kernel import _bound
from ..interval_ops import native_library

_P=ctypes.POINTER(ctypes.c_int64)


def _library(name):
    library=native_library()
    if not hasattr(library,name):raise RuntimeError('Problem statistics kernel unavailable; rebuild the C++ library')
    return library


def impacts(rows,problem_count,budget_ns):
    data=np.asarray(rows,dtype=np.int64).reshape((-1,6));out=np.empty(3*problem_count+1,dtype=np.int64)
    call=_bound(_library('perfsage_problem_impacts'),'perfsage_problem_impacts',
        (_P,ctypes.c_size_t,ctypes.c_size_t,ctypes.c_int64,_P))
    if call(data.ctypes.data_as(_P),len(data),problem_count,budget_ns,out.ctypes.data_as(_P)):
        raise ValueError('Invalid problem contribution facts')
    return out[:-1].reshape((-1,3)),int(out[-1])


def totals(rows,problem_count,exclusive=False):
    data=np.asarray(rows,dtype=np.int64).reshape((-1,4));out=np.empty((problem_count,4),dtype=np.int64)
    order=np.empty(problem_count,dtype=np.int64)
    call=_bound(_library('perfsage_problem_totals'),'perfsage_problem_totals',
        (_P,ctypes.c_size_t,ctypes.c_size_t,ctypes.c_int,_P,_P))
    if call(data.ctypes.data_as(_P),len(data),problem_count,int(exclusive),out.ctypes.data_as(_P),order.ctypes.data_as(_P)):
        raise ValueError('Invalid problem population measurements')
    return out,order
