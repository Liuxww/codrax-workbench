"""Narrow binding for native statistics over existing resource sample values."""
import ctypes


def medians(rows, group_count):
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_resource_sample_medians'):
        raise RuntimeError('当前原生库未提供操作资源多帧中位数接口，请更新原生库')
    function=library.perfsage_resource_sample_medians
    pointer=ctypes.POINTER(ctypes.c_double)
    function.argtypes=(pointer,ctypes.c_size_t,ctypes.c_size_t,pointer)
    function.restype=ctypes.c_int
    values=(ctypes.c_double*(len(rows)*3))(*(value for row in rows for value in row))
    output=(ctypes.c_double*(group_count*5))()
    if function(values,len(rows),group_count,output):
        raise ValueError('invalid native resource sample statistics')
    return [tuple(output[index*5:index*5+5]) for index in range(group_count)]
