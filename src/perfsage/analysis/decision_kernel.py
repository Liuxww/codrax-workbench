"""Narrow native decision/projection ABI; borrowed compact inputs, no Trace copy."""
import ctypes
import math
from functools import lru_cache


@lru_cache(maxsize=64)
def _bound(library, name, signature):
    """Immutable ABI binding per library; cache never owns facts or Trace."""
    function = getattr(library,name)
    function.argtypes = signature
    function.restype = ctypes.c_int
    return function


def supports(name):
    from perfsage.interval_ops import native_library
    try:
        library = native_library()
    except (RuntimeError, OSError):
        return False
    return library is not None and hasattr(library, name)


def _call(name, values, shape, scalars, output_size):
    if any(not isinstance(v,int) or abs(v)>2**63-1 for v in scalars):
        return None
    from perfsage.interval_ops import native_library
    try:
        library = native_library()
    except (RuntimeError, OSError):
        return None
    if library is None or not hasattr(library, name):
        return None
    import numpy as np
    floating = name in ('perfsage_select_function', 'perfsage_prioritize_impacts')
    if isinstance(values,np.ndarray):
        if values.dtype != np.dtype(np.float64 if floating else np.int64) or not values.flags.c_contiguous:
            return None
        array = values
        if floating and (not np.isfinite(array).all() or np.any(np.abs(array)>2**53)):
            return None
    elif floating:
        if any(not math.isfinite(v) or abs(v) > 2**53 for v in values):
            return None
        array = np.asarray(values, dtype=np.float64 if floating else np.int64)
    else:
        if len(values)<1024 and any(not isinstance(v,int) or abs(v)>2**63-1 for v in values):
            return None
        # Let NumPy infer in C; object/float arrays require the Python oracle,
        # never silently truncate timestamps, counts or oversized integers.
        array = np.asarray(values)
        if array.dtype.kind not in ('i','u'):
            return None
        if array.dtype.kind=='u' and array.size and int(array.max())>2**63-1:
            return None
        array = array.astype(np.int64,copy=False)
    output = np.empty(output_size, dtype=np.int64)
    ptr = ctypes.POINTER(ctypes.c_int64)
    in_ptr = ctypes.POINTER(ctypes.c_double) if floating else ptr
    function = _bound(library,name,tuple([in_ptr]+[ctypes.c_size_t]*len(shape)+[ctypes.c_int64]*len(scalars)+[ptr]))
    status = function(array.ctypes.data_as(in_ptr), *shape, *scalars, output.ctypes.data_as(ptr))
    return None if status else output


def select_states(states, duration):
    # Use the separate count pointer ABI without retaining any NumPy objects.
    from perfsage.interval_ops import native_library
    if not isinstance(duration,int) or any(not isinstance(v,int) for v in states):
        return None
    if duration < 0 or duration > 90071992547409 or any(v < 0 or v > 90071992547409 for v in states):
        return None
    try:
        library = native_library()
    except (RuntimeError, OSError):
        return None
    if library is None or not hasattr(library, 'perfsage_select_states'):
        return None
    ptr = ctypes.POINTER(ctypes.c_int64)
    function = _bound(library,'perfsage_select_states',(ptr,ctypes.c_int64,ptr,ptr))
    array = (ctypes.c_int64*5)(*states)
    output = (ctypes.c_int64*5)()
    count = ctypes.c_int64()
    if function(array, duration, output, ctypes.byref(count)):
        return None
    return list(output[:count.value])


def running_fallback_states(states,duration):
    """Native admission of substantial states when Running cannot be attributed."""
    from perfsage.interval_ops import native_library
    ptr=ctypes.POINTER(ctypes.c_int64)
    library=native_library()
    if not hasattr(library,'perfsage_running_fallback_states'):
        raise RuntimeError('Running fallback state capability missing; rebuild the C++ analysis library')
    function=_bound(library,'perfsage_running_fallback_states',(ptr,ctypes.c_int64,ptr,ptr))
    packed=(ctypes.c_int64*5)(*states);output=(ctypes.c_int64*5)();count=ctypes.c_int64()
    if function(packed,duration,output,ctypes.byref(count)):
        raise ValueError('Invalid Running fallback state facts')
    return list(output[:count.value])


def running_branch(insufficient, paired, duration, interrupt, delta):
    # Uniform ABI helper expects an input array, but this scalar decision does not.
    from perfsage.interval_ops import native_library
    values = (int(insufficient), int(paired), duration, interrupt, delta)
    if any(not isinstance(v,int) or abs(v)>2**63-1 for v in values):
        return None
    try:
        library = native_library()
    except (RuntimeError, OSError):
        return None
    if library is None or not hasattr(library, 'perfsage_running_branch'):
        return None
    function = _bound(library,'perfsage_running_branch',tuple([ctypes.c_int64]*5+[ctypes.POINTER(ctypes.c_int64)]))
    output = ctypes.c_int64()
    return None if function(*values, ctypes.byref(output)) else output.value


def select_function(leaves, paired, minimum):
    if abs(minimum)>2**53:
        return None
    ranks = {name:i for i,name in enumerate(sorted(row['name'] for row in leaves))}
    values = [v for row in leaves for v in (row['running_ns'], row['running_delta_ns'],
              row['call_delta'], row['calls'], ranks[row['name']])]
    return _call('perfsage_select_function', values, (len(leaves),), (int(paired), minimum), 8)


def project_loads(rows, groups):
    import numpy as np
    try:
        packed=np.asarray(rows,dtype=np.int64)
    except (OverflowError,ValueError,TypeError):
        return None
    return _call('perfsage_project_loads', packed,
                 (len(rows), groups), (), groups*6)


def prioritize_impacts(values, preserve_primary):
    return _call('perfsage_prioritize_impacts', [v for row in values for v in row],
                 (len(values),), (int(preserve_primary),), len(values)+1)


def project_counts(rows, groups, dedup_scope):
    return _call('perfsage_project_counts', [v for row in rows for v in row],
                 (len(rows), groups), (dedup_scope,), groups*3+len(rows)+1)


def allocate_io(rows):
    import numpy as np
    try:
        packed=np.asarray(rows,dtype=np.int64)
    except (OverflowError,ValueError,TypeError):
        return None
    return _call('perfsage_allocate_io_ordered', packed, (len(rows),), (), len(rows)*2)


def rank_integer_rows(rows):
    if not rows:
        return []
    return _call('perfsage_rank_integer_rows', [v for row in rows for v in row],
                 (len(rows),len(rows[0])), (), len(rows))


def scheduler_patterns(rows, start, end):
    if not supports('perfsage_scheduler_patterns') or not isinstance(rows,(list,tuple)):
        return None
    if any(not isinstance(row[2],str) for row in rows) or not isinstance(start,int) or not isinstance(end,int):
        return None
    names = sorted({row[2] for row in rows})
    if len(names)>256:
        return None
    ranks = {s:i for i,s in enumerate(names)}
    import numpy as np
    try:
        packed = np.asarray([(int(row[0]),int(row[1]),ranks[row[2]]) for row in rows],dtype=np.int64)
    except (OverflowError,ValueError,TypeError):
        return None
    if start<0 or end<0 or max(abs(start),abs(end))>2**63-1:
        return None
    result = _call('perfsage_scheduler_patterns',packed,(len(rows),len(names)),(start,end),3+len(names)**2)
    if result is None:
        return None
    return names,result


def choose_state(states, deltas, paired, forced):
    names = list(dict.fromkeys(list(states)+list(deltas)))
    codes = {name:i for i,name in enumerate(names)}
    values = [v for mapping in (states,deltas) for name,value in mapping.items() for v in (codes[name],value)]
    output = _call('perfsage_choose_state',values,(len(states),len(deltas)),
                   (int(paired),codes[forced] if forced is not None else -1),4)
    if output is None:
        return None
    return names[int(output[0])],int(output[1]),bool(output[2]),bool(output[3])


def pair_state_plan(increases, threshold):
    return _call('perfsage_pair_state_plan',list(increases),(len(increases),),(threshold,),len(increases)*2+1)


def pair_witness(amounts, threshold, increase, remaining):
    if any(not isinstance(v,int) or abs(v)>2**63-1 for v in (threshold,increase,remaining)):
        return None
    return _call('perfsage_pair_witness',list(amounts),(len(amounts),),(threshold,increase,remaining),3)


def wait_branch(java, nested, segments):
    from perfsage.interval_ops import native_library
    try:
        library = native_library()
    except (RuntimeError,OSError):
        return None
    if library is None or not hasattr(library,'perfsage_wait_branch'):
        return None
    function = _bound(library,'perfsage_wait_branch',tuple([ctypes.c_int64]*3+[ctypes.POINTER(ctypes.c_int64)]))
    output = ctypes.c_int64()
    return None if function(int(bool(java)),int(bool(nested)),int(bool(segments)),ctypes.byref(output)) else output.value


def runnable_branch(low_duration, minimum, priority, threshold, limit_delta, frequency_delta):
    from perfsage.interval_ops import native_library
    values = (int(priority is not None and threshold is not None), priority or 0, threshold or 0,
              int(limit_delta is not None), limit_delta or 0, int(frequency_delta is not None), frequency_delta or 0)
    if any(not math.isfinite(v) or abs(v)>2**53 for v in values) or abs(low_duration)>2**63-1 or abs(minimum)>2**63-1:
        return None
    try:
        library = native_library()
    except (RuntimeError,OSError):
        return None
    if library is None or not hasattr(library,'perfsage_runnable_branch'):
        return None
    function = _bound(library,'perfsage_runnable_branch',tuple([ctypes.c_int64]*2+[ctypes.POINTER(ctypes.c_double),ctypes.POINTER(ctypes.c_int64)]))
    array = (ctypes.c_double*7)(*values)
    output = ctypes.c_int64()
    return None if function(low_duration,minimum,array,ctypes.byref(output)) else output.value
