"""Frequency counterfactual numeric adapter, preserving original sum order."""
import ctypes
import math


def reference_maximum(frequencies,limits):
    """Prepare the source reference once, preserving ordered Python max ties."""
    values=[point[1] for points in frequencies.values() for point in points]
    values.extend(point[2] for points in limits.values() for point in points)
    values.append(0)
    if len(values)>=256 and all(type(value) is int for value in values):
        import numpy as np
        try:packed=np.asarray(values)
        except (TypeError,ValueError,OverflowError):packed=None
        if packed is not None and packed.dtype.kind in ('i','u'):
            # Return the original scalar rather than narrowing its type or
            # changing the first-wins behavior on equal maxima.
            return values[int(np.argmax(packed))]
    return max(values)


def _finite(value):
    if not isinstance(value,(int,float)):return False
    try:return math.isfinite(value)
    except OverflowError:return False


def _encode(rows,cpus):
    from perfsage.interval_ops import LIMIT
    bounds=[];owners=[]
    for row in rows:
        a,b=row.get('start_ns'),row.get('end_ns');cpu=row.get('cpu')
        if not (type(a) is int and type(b) is int and 0<=a<=LIMIT and 0<=b<=LIMIT):return None
        if b<=a or not (cpu is None or isinstance(cpu,(int,str))):return None
        if cpu not in cpus:cpus[cpu]=len(cpus)
        bounds.extend((a,b));owners.append(cpus[cpu])
    return bounds,owners


def running_supply(running,frequencies,reference):
    if not isinstance(running,(list,tuple)) or not isinstance(frequencies,(list,tuple)):return None
    if len(running)*len(frequencies)<16384:return None
    if not _finite(reference) or reference<=0:return None
    from perfsage.interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_running_supply'):return None
    cpus={}
    first,second=_encode(running,cpus),_encode(frequencies,cpus)
    if first is None or second is None:return None
    values=[r.get('frequency') for r in frequencies]
    if any(not _finite(v) for v in values):return None
    import numpy as np
    arrays=[np.asarray(v,dtype=np.int64) for v in first+second]
    values=np.asarray(values,dtype=np.float64);out=ctypes.c_double();covered=ctypes.c_int64()
    ip=ctypes.POINTER(ctypes.c_int64);dp=ctypes.POINTER(ctypes.c_double)
    function=library.perfsage_running_supply
    function.argtypes=[ip,ip,ctypes.c_size_t,ip,ip,dp,ctypes.c_size_t,ctypes.c_double,dp,ip]
    function.restype=ctypes.c_int
    ptr=lambda value:value.ctypes.data_as(ip)
    if function(ptr(arrays[0]),ptr(arrays[1]),len(running),ptr(arrays[2]),ptr(arrays[3]),
                values.ctypes.data_as(dp),len(frequencies),reference,ctypes.byref(out),ctypes.byref(covered)):return None
    return out.value,covered.value


def competitor_supply(states,windows,frequencies,reference):
    """Same ordered sum, with clipping and frequency investigation in C++."""
    if not all(isinstance(rows,(list,tuple)) for rows in (states,windows,frequencies)):return None
    if len(states)*len(windows)*len(frequencies)<16384:return None
    if not _finite(reference) or reference<=0:return None
    from perfsage.interval_ops import native_library,LIMIT
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_competitor_supply'):return None
    running=[dict(start_ns=row[0],end_ns=row[1],cpu=row[5]) for row in states
             if row[2]=='running' and len(row)>=6]
    cpus={};first,second=_encode(running,cpus),_encode(frequencies,cpus)
    if first is None or second is None:return None
    bounds=[]
    for window in windows:
        a,b=window['start_ns'],window['end_ns']
        if not (type(a) is int and type(b) is int and 0<=a<=b<=LIMIT):return None
        bounds.extend((a,b))
    values=[row.get('frequency') for row in frequencies]
    if any(not _finite(value) for value in values):return None
    import numpy as np
    arrays=[np.asarray(value,dtype=np.int64) for value in first+second]
    bounds=np.asarray(bounds,dtype=np.int64);values=np.asarray(values,dtype=np.float64)
    ip=ctypes.POINTER(ctypes.c_int64);dp=ctypes.POINTER(ctypes.c_double)
    function=library.perfsage_competitor_supply
    function.argtypes=[ip,ip,ctypes.c_size_t,ip,ctypes.c_size_t,ip,ip,dp,ctypes.c_size_t,ctypes.c_double,dp,ip]
    function.restype=ctypes.c_int
    pointer=lambda value:value.ctypes.data_as(ip)
    equivalent=ctypes.c_double();covered=ctypes.c_int64()
    code=function(pointer(arrays[0]),pointer(arrays[1]),len(running),pointer(bounds),len(windows),
        pointer(arrays[2]),pointer(arrays[3]),values.ctypes.data_as(dp),len(frequencies),reference,
        ctypes.byref(equivalent),ctypes.byref(covered))
    if code:return None
    return equivalent.value,covered.value
