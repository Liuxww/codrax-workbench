import random
import pytest
from perfsage.analysis import rules















def test_batch_global_validation_does_not_write_partial_results():
    import ctypes
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_competitor_supplies'):pytest.skip('batch supply unavailable')
    ip=ctypes.POINTER(ctypes.c_int64);dp=ctypes.POINTER(ctypes.c_double)
    function=library.perfsage_competitor_supplies
    function.argtypes=[ip,ip,ctypes.c_size_t,ip,ctypes.c_size_t,ip,ctypes.c_size_t,ip,ip,dp,
        ctypes.c_size_t,ctypes.c_double,dp,ip,ctypes.POINTER(ctypes.c_int)]
    function.restype=ctypes.c_int
    runs=(ctypes.c_int64*2)(0,100);cpus=(ctypes.c_int64*1)(0)
    axes=(ctypes.c_int64*4)(0,1,1,1);values=(ctypes.c_double*1)(900)
    amounts=(ctypes.c_double*2)(99,99);covered=(ctypes.c_int64*2)(99,99)
    statuses=(ctypes.c_int*2)(99,99)
    assert function(runs,cpus,1,axes,2,runs,1,runs,cpus,values,1,1800,amounts,covered,statuses)==2
    assert list(amounts)==list(covered)==list(statuses)==[99,99]


