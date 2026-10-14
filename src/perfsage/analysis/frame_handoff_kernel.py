"""Bind the native frame responsibility partition; no Python decision fallback."""
import ctypes
from .decision_kernel import _bound


def handoff_plan(functions, start, end, frame_identity):
    from ..aosp_frame_identity import frame_id
    from perfsage.interval_ops import native_library
    library = native_library()
    ptr = ctypes.POINTER(ctypes.c_int64)
    names_type = ctypes.POINTER(ctypes.c_char_p)
    sizes_type = ctypes.POINTER(ctypes.c_size_t)
    function = _bound(library, 'perfsage_frame_handoff', (
        ptr, names_type, sizes_type, ctypes.c_size_t, ctypes.c_int64,
        ctypes.c_int64, ptr, ctypes.c_size_t, sizes_type))
    n = len(functions)
    rows = (ctypes.c_int64*(4*n))(*[
        value for row in functions for value in (
            int(row['start_ns']), int(row['end_ns']), int(row.get('marker_complete', True)),
            int(frame_id(row.get('name'))==frame_identity))])
    encoded = [str(row.get('name') or '').encode('utf-8') for row in functions]
    names = (ctypes.c_char_p*n)(*encoded)
    sizes = (ctypes.c_size_t*n)(*[len(name) for name in encoded])
    capacity = 2*n+1
    output = (ctypes.c_int64*(capacity*3))()
    count = ctypes.c_size_t()
    status = function(rows, names, sizes, n, start, end, output, capacity, ctypes.byref(count))
    if status:
        raise ValueError('native frame handoff partition failed: %s' % status)
    return [tuple(output[i*3:i*3+3]) for i in range(count.value)]
