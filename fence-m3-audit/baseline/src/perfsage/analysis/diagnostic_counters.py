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


def delegation_quota(population,ratio,admitted=0):
    """Exact ceil(double product) minus arbitrary-width admitted count."""
    library=native_library()
    if not hasattr(library,'perfsage_delegation_budget_abi') or library.perfsage_delegation_budget_abi()!=1:
        raise RuntimeError('Delegation budget kernel unavailable; rebuild the C++ library')
    output=ctypes.create_string_buffer(512);length=ctypes.c_size_t()
    call=library.perfsage_delegation_ceiling
    call.argtypes=[ctypes.c_double,ctypes.c_double,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)]
    call.restype=ctypes.c_int
    code=call(float(population),float(ratio),output,len(output),ctypes.byref(length))
    if code==5:raise ValueError('cannot convert float NaN to integer')
    if code==6:raise OverflowError('cannot convert float infinity to integer')
    if code:raise ValueError('Invalid delegation budget')
    return positive_difference(int(output.raw[:length.value]),int(admitted))


def delegation_order(rows):
    if not rows:return []
    library=native_library()
    if not hasattr(library,'perfsage_delegation_order_abi') or library.perfsage_delegation_order_abi()!=1:
        raise RuntimeError('Delegation ordering kernel unavailable; rebuild the C++ library')
    n=len(rows);integer=ctypes.c_int64;size=ctypes.c_size_t;pointer=ctypes.c_char_p
    starts=[row.get('start_ns',0) for row in rows];ends=[row.get('end_ns',0) for row in rows]
    stamps=starts+ends;integral=all(isinstance(value,int) for value in stamps)
    if hasattr(library,'perfsage_delegation_order_i64') and integral and min(stamps)>=-(1<<63) and max(stamps)<(1<<63):
        import numpy as np
        counts=np.fromiter((row.get('count') or 0 for row in rows),dtype=np.float64,count=n)
        left=np.asarray(starts,dtype=np.int64);right=np.asarray(ends,dtype=np.int64)
        names=[row['observation_id'].encode('utf8') for row in rows];text=b''.join(names)
        lengths=np.fromiter(map(len,names),dtype=np.uintp,count=n);offsets=np.empty(n,dtype=np.uintp);offsets[0]=0
        np.cumsum(lengths[:-1],out=offsets[1:]);output=np.empty(n,dtype=np.int64)
        call=library.perfsage_delegation_order_i64
        call.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_char_p,size,
            ctypes.c_void_p,ctypes.c_void_p,size,ctypes.c_void_p];call.restype=ctypes.c_int
        code=call(counts.ctypes.data,left.ctypes.data,right.ctypes.data,text,len(text),offsets.ctypes.data,lengths.ctypes.data,n,output.ctypes.data)
        if code:raise ValueError('invalid candidate ordering input')
        return [rows[index] for index in output.tolist()]
    if not integral and any(not isinstance(value,(int,float)) for value in stamps):raise TypeError('candidate timestamps must be numeric')
    counts=(ctypes.c_double*n)(*(float(row.get('count') or 0) for row in rows))
    floating=(integer*n)(*(isinstance(a,float) or isinstance(b,float) for a,b in zip(starts,ends)))
    starts=[(repr(value) if isinstance(value,float) else str(int(value))).encode('ascii') for value in starts]
    ends=[(repr(value) if isinstance(value,float) else str(int(value))).encode('ascii') for value in ends]
    names=[row['observation_id'].encode('utf8') for row in rows]
    buffers=[(pointer*n)(*values) for values in (starts,ends,names)]
    sizes=[(size*n)(*(len(value) for value in values)) for values in (starts,ends,names)]
    result=(integer*n)();call=library.perfsage_delegation_order
    call.argtypes=[ctypes.POINTER(ctypes.c_double),ctypes.POINTER(integer),ctypes.POINTER(pointer),ctypes.POINTER(size),
        ctypes.POINTER(pointer),ctypes.POINTER(size),ctypes.POINTER(pointer),ctypes.POINTER(size),size,ctypes.POINTER(integer)]
    call.restype=ctypes.c_int
    code=call(counts,floating,buffers[0],sizes[0],buffers[1],sizes[1],buffers[2],sizes[2],n,result)
    if code==6:raise OverflowError('candidate timestamp cannot be represented as a finite float')
    if code:raise ValueError('invalid candidate ordering input')
    return [rows[index] for index in result]
