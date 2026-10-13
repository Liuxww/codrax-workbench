"""Bounded cross-thread state batches, borrowing each immutable state index."""
import ctypes


def available(operator,backend):
    if backend=='python':return False
    from perfsage.interval_ops import StateDurationOperator,native_library
    if type(operator) is not StateDurationOperator:return False
    try:return hasattr(native_library(),'perfsage_selected_state_totals_many')
    except (RuntimeError,OSError):return False


def batches(operators,windows,backend):
    if backend=='python' or len(operators)<2:return None
    from perfsage.interval_ops import StateDurationOperator,native_library,integer
    if not all(type(operator) is StateDurationOperator for operator in operators):return None
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_selected_state_totals_many'):return None
    # The caller preflights the first ordinary query, preserving its validation
    # precedence before constructing other thread indexes. Do not rely on it
    # to make this narrow numeric adapter accept unsafe buffers.
    unique=[];positions={};inverse=[]
    for a,b in windows:
        a,b=integer(a),integer(b)
        if b<a:raise ValueError('query interval end precedes start')
        key=(a,b)
        if key not in positions:positions[key]=len(unique);unique.append(key)
        inverse.append(positions[key])
    import numpy as np
    queries=np.asarray(unique,dtype=np.int64).reshape(-1,2)
    ids=np.asarray(inverse,dtype=np.intp)
    # Not a new analysis limit: tile only temporary output storage. Every
    # thread/window is evaluated, including duplicates restored below.
    chunk=max(1,65536//max(1,len(unique)))
    ptr=ctypes.POINTER(ctypes.c_int64)
    pointer=lambda value:value.ctypes.data_as(ptr)
    def generate():
        for offset in range(0,len(operators),chunk):
            buffers=[operator.selected_buffers('running') for operator in operators[offset:offset+chunk]]
            starts=(ptr*len(buffers))(*(pointer(row[0]) for row in buffers))
            ends=(ptr*len(buffers))(*(pointer(row[1]) for row in buffers))
            prefixes=(ptr*len(buffers))(*(pointer(row[2]) for row in buffers))
            lengths=(ctypes.c_size_t*len(buffers))(*(len(row[0]) for row in buffers))
            output=np.empty((len(buffers),len(unique)),dtype=np.int64)
            code=library.perfsage_selected_state_totals_many(starts,ends,prefixes,lengths,len(buffers),
                pointer(queries),len(queries),pointer(output))
            if code:raise RuntimeError('native cross-thread query rejected inputs: '+str(code))
            for local,row in enumerate(output):yield offset+local,row[ids]
    return generate()
