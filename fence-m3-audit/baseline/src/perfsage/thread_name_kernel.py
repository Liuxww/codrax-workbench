"""Optional borrowed-bytes scheduler-name query adapter."""
import ctypes


def recorded_names(block,tokens):
    from .interval_ops import native_library
    try:library=native_library()
    except (RuntimeError,OSError):return None
    if not hasattr(library,'perfsage_thread_names'):return None
    keys=list(tokens);count=len(keys)
    if any(not key.lstrip(b'-').isdigit() for key in keys):return None
    inputs=(ctypes.c_char_p*count)(*keys)
    output=(ctypes.c_int64*(count*2))()
    function=library.perfsage_thread_names
    function.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_char_p),ctypes.c_size_t,ctypes.POINTER(ctypes.c_int64)]
    function.restype=ctypes.c_int
    if function(block,len(block),inputs,count,output):return None
    return {token:block[output[i*2]:output[i*2+1]].decode('utf8','replace')
            for i,token in enumerate(keys) if output[i*2]>=0}
