"""Result projection borrows native storage only within its owner lifetime."""
import ctypes
import numpy as np
import pytest
from perfsage.analysis.columns import borrowed_i64


def test_view_is_zero_copy_readonly_and_restores_shape():
    source=(ctypes.c_int64*6)(1,2,3,4,5,6)
    pointer=ctypes.cast(source,ctypes.POINTER(ctypes.c_int64))
    actual=borrowed_i64(pointer,6,3)
    assert actual.tolist()==[[1,2,3],[4,5,6]]
    assert np.shares_memory(actual,np.ctypeslib.as_array(pointer,shape=(6,)))
    with pytest.raises(ValueError):actual[0,0]=99
    source[0]=7
    assert actual[0,0]==7


@pytest.mark.parametrize('width',[1,2,3,5,7])
def test_empty_native_column_needs_no_pointer(width):
    actual=borrowed_i64(ctypes.POINTER(ctypes.c_int64)(),0,width)
    assert actual.shape==(0,width) and not actual.flags.writeable


def test_malformed_width_keeps_validation():
    source=(ctypes.c_int64*2)(1,2)
    with pytest.raises(ValueError):borrowed_i64(source,2,3)
