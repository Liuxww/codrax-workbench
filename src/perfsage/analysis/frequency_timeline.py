"""Immutable source timeline registration and original-label projection."""
import ctypes
import weakref
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p
LIMIT=2**53-1


def _rows(column):
    # Convert a bounded block in NumPy's C loop, not six Python scalar casts
    # per event. Never expand the complete source/window into a second list.
    for start in range(0,len(column),256):yield from column[start:start+256].tolist()


class RegisteredTimeline:
    def __init__(self,library,handle,axes):
        self.library=library;self.handle=handle;self.axes=axes
        free=_bound(library,'perfsage_frequency_timeline_free',(_VP,));free.restype=None
        self._release=weakref.finalize(self,free,handle)

    def query(self,windows):
        windows=list(windows)
        if any(not isinstance(a,int) or not isinstance(b,int) or
               not -LIMIT<=a<=b<=LIMIT for a,b in windows):return None
        packed=np.ascontiguousarray(windows,dtype=np.int64).reshape(-1,2);handle=_VP()
        free=_bound(self.library,'perfsage_frequency_timeline_result_free',(_VP,));free.restype=None
        view=_bound(self.library,'perfsage_frequency_timeline_view',(_VP,ctypes.c_int64,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
        query=_bound(self.library,'perfsage_frequency_timeline_query',(_VP,_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
        if query(self.handle,packed.ctypes.data_as(_IP),len(windows),ctypes.byref(handle)):
            raise RuntimeError('registered frequency timeline query failed')
        try:
            output=[dict(cpu_frequency_points=[],cpu_frequency_intervals=[],cpu_frequency_limit_intervals=[]) for _ in windows]
            for kind,width in ((0,3),(1,6)):
                pointer,count=_IP(),ctypes.c_size_t()
                if view(handle,kind,ctypes.byref(pointer),ctypes.byref(count)):raise RuntimeError('invalid frequency timeline output')
                rows=np.ctypeslib.as_array(pointer,shape=(count.value,)).reshape(-1,width) if count.value else ()
                for values in _rows(rows):
                    local,axis,position=values[:3];family,cpu,source=self.axes[axis];row=source[position]
                    if not kind:
                        output[local]['cpu_frequency_points'].append(dict(cpu=int(cpu),timestamp_ns=row[0],frequency=row[1],source_line=row[2]))
                        continue
                    left,right,carried=values[3:];a,b=windows[local]
                    left=a if left==a else row[0]
                    right=b if right==b else source[position+1][0]
                    common=dict(cpu=int(cpu),start_ns=left,end_ns=right)
                    if not family:output[local]['cpu_frequency_intervals'].append(dict(common,frequency=row[1],source_line=row[2],carried_from_before_window=bool(carried)))
                    else:output[local]['cpu_frequency_limit_intervals'].append(dict(common,min_frequency=row[1],max_frequency=row[2],source_line=row[3],carried_from_before_window=bool(carried)))
            return output
        finally:free(handle)


def register(frequencies,limits):
    if not all(supports('perfsage_frequency_timeline_'+name) for name in
               ('abi','create','query','view','free','result_free')):return None
    from perfsage.interval_ops import native_library
    library=native_library()
    if _bound(library,'perfsage_frequency_timeline_abi',())()!=1:return None
    axes=[];ranges=[];times=[]
    for family,mapping in enumerate((frequencies,limits)):
        for cpu,rows in mapping.items():
            previous=None
            for row in rows:
                stamp=row[0]
                if not isinstance(stamp,int) or not -LIMIT<=stamp<=LIMIT or previous is not None and stamp<previous:return None
                previous=stamp
            ranges.append((len(times),len(rows),family));times.extend(row[0] for row in rows);axes.append((family,cpu,rows))
    numeric=np.ascontiguousarray(times,dtype=np.int64)
    packed=np.ascontiguousarray(ranges,dtype=np.int64).reshape(-1,3);handle=_VP()
    create=_bound(library,'perfsage_frequency_timeline_create',(_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    if create(numeric.ctypes.data_as(_IP),len(numeric),packed.ctypes.data_as(_IP),len(ranges),ctypes.byref(handle)):
        raise RuntimeError('registered frequency timelines rejected')
    try:return RegisteredTimeline(library,handle,axes)
    except BaseException:
        free=_bound(library,'perfsage_frequency_timeline_free',(_VP,));free.restype=None;free(handle)
        raise
