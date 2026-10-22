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


def _operation_values(rows):
    if any(len(row)!=10 for row in rows):raise ValueError('operation statistics require ten fields per row')
    if any(type(value) is not int or not -(2**63)<=value<2**63 for row in rows for value in row):
        raise ValueError('operation statistics require int64 inputs')
    return (ctypes.c_int64*(len(rows)*10))(*(value for row in rows for value in row))


def target_fault_groups(rows,group_count):
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_operation_target_fault_mask'):
        raise RuntimeError('原生库缺少目标丢帧操作筛选接口，请更新原生库')
    function=library.perfsage_operation_target_fault_mask
    function.argtypes=(ctypes.POINTER(ctypes.c_int64),ctypes.c_size_t,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint8))
    function.restype=ctypes.c_int
    values=_operation_values(rows);output=(ctypes.c_uint8*group_count)()
    if function(values,len(rows),group_count,output):raise ValueError('invalid target fault operation groups')
    return [bool(value) for value in output]


def operation_statistics(rows,group_count):
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_saved_operation_statistics'):
        raise RuntimeError('原生库缺少按应用投影操作统计的接口，请更新原生库')
    function=library.perfsage_saved_operation_statistics
    function.argtypes=(ctypes.POINTER(ctypes.c_int64),ctypes.c_size_t,ctypes.c_size_t,ctypes.POINTER(ctypes.c_double))
    function.restype=ctypes.c_int
    values=_operation_values(rows)
    output=(ctypes.c_double*(group_count*16))()
    if function(values,len(rows),group_count,output):raise ValueError('invalid saved operation statistics')
    return [tuple(output[index*16:index*16+16]) for index in range(group_count)]
