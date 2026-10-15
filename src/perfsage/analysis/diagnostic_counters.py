"""Small counter columns; C++ owns ordered numeric reductions."""
import ctypes
from ..interval_ops import native_library


def reduce(groups):
    library=native_library()
    if not hasattr(library,'perfsage_diagnostic_counters_abi') or library.perfsage_diagnostic_counters_abi()!=1:
        raise RuntimeError('Diagnostic counters kernel unavailable; rebuild the C++ library')
    ids=[];kinds=[];values=[]
    for group,items in enumerate(groups):
        for value in items:
            if not isinstance(value,(int,float)):raise TypeError('counter must be a number')
            ids.append(group);kinds.append(int(isinstance(value,float)))
            values.append((repr(value) if isinstance(value,float) else str(int(value))).encode('ascii'))
    count=len(groups);n=len(values)
    integer=ctypes.c_int64;size=ctypes.c_size_t
    ids=(integer*n)(*ids);kinds=(integer*n)(*kinds)
    pointers=(ctypes.c_char_p*n)(*values);sizes=(size*n)(*(len(value) for value in values))
    capacity=sum(map(len,values))+24*count
    text=ctypes.create_string_buffer(max(1,capacity));offsets=(size*count)();lengths=(size*count)()
    numbers=(ctypes.c_double*count)();output=(integer*count)()
    call=library.perfsage_diagnostic_counters
    call.argtypes=[ctypes.POINTER(integer),ctypes.POINTER(integer),ctypes.POINTER(ctypes.c_char_p),ctypes.POINTER(size),
        size,size,ctypes.c_void_p,size,ctypes.POINTER(size),ctypes.POINTER(size),ctypes.POINTER(ctypes.c_double),ctypes.POINTER(integer)]
    call.restype=ctypes.c_int
    code=call(ids,kinds,pointers,sizes,n,count,text,capacity,offsets,lengths,numbers,output)
    if code:raise ValueError('Invalid counter reduction or unrepresentable floating result')
    raw=text.raw
    return [float(numbers[i]) if output[i] else int(raw[offsets[i]:offsets[i]+lengths[i]]) for i in range(count)]


def positive_difference(left,right):
    library=native_library()
    if not hasattr(library,'perfsage_counter_positive_difference'):raise RuntimeError('Rebuild diagnostic counter kernel')
    a=str(int(left)).encode();b=str(int(right)).encode()
    output=ctypes.create_string_buffer(len(a)+len(b)+24);length=ctypes.c_size_t()
    call=library.perfsage_counter_positive_difference
    call.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.c_char_p,ctypes.c_size_t,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)]
    call.restype=ctypes.c_int
    if call(a,len(a),b,len(b),output,len(output),ctypes.byref(length)):raise ValueError('Invalid inventory difference')
    return int(output.raw[:length.value])
