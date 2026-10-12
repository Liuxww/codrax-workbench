"""Batch interval/state intersections. All inputs and outputs are integer ns.

Missing coverage is returned explicitly; parent/child intervals are independent.
No query-by-state Cartesian matrix is constructed.
"""
import ctypes
import os
from numbers import Integral
from pathlib import Path
from .native_library import discover_native_library

LIMIT = (1 << 63) - 1
_NATIVE_LIBRARY = None


def native_library():
    global _NATIVE_LIBRARY
    if _NATIVE_LIBRARY is not None:return _NATIVE_LIBRARY
    path=discover_native_library()
    if not path:raise RuntimeError('build the native library with scripts/build_vnext_native.py to use the C++ backend')
    lib=ctypes.CDLL(str(Path(path).resolve()));lib.perfsage_interval_abi.restype=ctypes.c_int
    if lib.perfsage_interval_abi()!=1:raise RuntimeError('unsupported interval library ABI')
    ptr=ctypes.POINTER(ctypes.c_int64);size=ctypes.POINTER(ctypes.c_size_t)
    lib.perfsage_state_totals.argtypes=[ptr,ptr,ptr,ptr,ctypes.c_size_t,ctypes.c_size_t,ptr,ctypes.c_size_t,ptr]
    lib.perfsage_state_totals.restype=ctypes.c_int
    lib.perfsage_interval_pairs.argtypes=[ptr,ctypes.c_size_t,ptr,ctypes.c_size_t,ptr,ctypes.c_size_t,size]
    lib.perfsage_interval_pairs.restype=ctypes.c_int
    if hasattr(lib,'perfsage_interval_pairs_alloc'):
        lib.perfsage_interval_pairs_alloc.argtypes=[ptr,ctypes.c_size_t,ptr,ctypes.c_size_t,
            ctypes.POINTER(ptr),size]
        lib.perfsage_interval_pairs_alloc.restype=ctypes.c_int
        lib.perfsage_free.argtypes=[ctypes.c_void_p];lib.perfsage_free.restype=None
    _NATIVE_LIBRARY=lib;return lib


def interval_pairs(function_intervals,query_intervals,backend='numpy',max_cells=2_000_000):
    """Return deterministic ``(query_index,function_index)`` half-open overlaps."""
    functions=[(integer(a),integer(b)) for a,b in function_intervals]
    queries=[(integer(a),integer(b)) for a,b in query_intervals]
    for label,rows in (('function',functions),('query',queries)):
        for index,(a,b) in enumerate(rows):
            if b<a:
                raise ValueError('%s interval end precedes start at index %d: start=%d end=%d' % (label,index,a,b))
    if backend not in ('python','numpy','cpp'):raise ValueError('unknown interval backend: '+backend)
    # A point or a clipped span [t,t) has no half-open overlap. The native ABI
    # remains positive-only; compact empty rows here and restore source indices.
    # Never turn reversed spans into empty evidence or invent a positive length.
    if any(b==a for a,b in functions) or any(b==a for a,b in queries):
        function_ids=[index for index,(a,b) in enumerate(functions) if b>a]
        query_ids=[index for index,(a,b) in enumerate(queries) if b>a]
        if not function_ids or not query_ids:return []
        pairs=interval_pairs([functions[index] for index in function_ids],
                             [queries[index] for index in query_ids],backend,max_cells)
        return [(query_ids[q],function_ids[f]) for q,f in pairs]
    if backend=='python':
        return [(q,f) for q,(a,b) in enumerate(queries) for f,(x,y) in enumerate(functions) if a<y and x<b]
    import numpy as np
    f=np.ascontiguousarray(functions,dtype=np.int64).reshape(-1,2)
    q=np.ascontiguousarray(queries,dtype=np.int64).reshape(-1,2)
    if backend=='cpp':
        lib=native_library();required=ctypes.c_size_t(0);ptr=ctypes.POINTER(ctypes.c_int64)
        def pointer(array):return array.ctypes.data_as(ptr)
        if hasattr(lib,'perfsage_interval_pairs_alloc'):
            output=ptr()
            code=lib.perfsage_interval_pairs_alloc(pointer(f),len(f),pointer(q),len(q),
                ctypes.byref(output),ctypes.byref(required))
            if code:raise RuntimeError('native interval pair query rejected inputs: '+str(code))
            try:
                if not required.value:return []
                out=np.ctypeslib.as_array(output,shape=(required.value*2,)).reshape(-1,2).copy()
            finally:
                if output:lib.perfsage_free(output)
            return sorted(tuple(map(int,row)) for row in out)
        code=lib.perfsage_interval_pairs(pointer(f),len(f),pointer(q),len(q),None,0,ctypes.byref(required))
        if code not in (0,3):raise RuntimeError('native interval pair count rejected inputs: '+str(code))
        out=np.empty((required.value,2),dtype=np.int64)
        code=lib.perfsage_interval_pairs(pointer(f),len(f),pointer(q),len(q),pointer(out),len(out),ctypes.byref(required))
        if code:raise RuntimeError('native interval pair query rejected inputs: '+str(code))
        return sorted(tuple(map(int,row)) for row in out)
    if not len(f) or not len(q):return []
    def broadcast_pairs():
        chunk=max(1,int(max_cells)//max(1,len(f)));result=[]
        for offset in range(0,len(q),chunk):
            block=q[offset:offset+chunk]
            qi,fi=np.nonzero((block[:,None,0]<f[None,:,1]) & (f[None,:,0]<block[:,None,1]))
            result.extend((offset+int(a),int(b)) for a,b in zip(qi,fi))
        return result

    # Index preparation is not worthwhile for a handful of windows or small
    # batches. Preserve the compact vector path for those shapes.
    if len(q)<=4 or len(f)*len(q)<=65536:
        return broadcast_pairs()
    # A prefix maximum retains long enclosing spans even when their start is
    # far before the query. Bounds only exclude provably disjoint intervals.
    order=np.argsort(f[:,0],kind='mergesort')
    ordered=f[order]
    maximum_ends=np.maximum.accumulate(ordered[:,1])
    lefts=np.searchsorted(maximum_ends,q[:,0],side='right')
    rights=np.searchsorted(ordered[:,0],q[:,1],side='left')
    # Enclosing spans can keep almost every interval in the candidate range.
    # Such dense batches benefit from broadcasting, without per-window sorts.
    candidates=sum(max(0,int(right)-int(left)) for left,right in zip(lefts,rights))
    if candidates*4>=len(f)*len(q):
        return broadcast_pairs()
    chunk=max(1,int(max_cells));result=[]
    for query_index,(left,right) in enumerate(zip(lefts,rights)):
        matches=[]
        for offset in range(int(left),int(right),chunk):
            stop=min(int(right),offset+chunk)
            selected=ordered[offset:stop,1]>q[query_index,0]
            matches.extend(int(index) for index in order[offset:stop][selected])
        result.extend((query_index,index) for index in sorted(matches))
    return result


def integer(value):
    if isinstance(value, bool) or not isinstance(value, Integral) or not 0 <= value <= LIMIT:
        raise ValueError('expected nonnegative signed-int64 nanoseconds')
    return int(value)


class StateDurationOperator:
    def __init__(self, rows, states):
        self.states = tuple(states)
        if not self.states or len(set(self.states))!=len(self.states):
            raise ValueError('states must be nonempty and unique')
        # Exited is a lifecycle fact, not scheduled or blocked CPU time. Keep
        # it in validation, but omit it from the selected-state accumulation.
        # Other undeclared states still raise instead of silently hiding them.
        self.rows = [(integer(a), integer(b),
                      -1 if s=='exited' and s not in self.states else self.states.index(s))
                     for a,b,s,*_ in rows]
        if any(b <= a for a,b,_ in self.rows):
            raise ValueError('state intervals must have positive duration')
        if any(r[0] < l[1] for l,r in zip(self.rows,self.rows[1:])):
            raise ValueError('state intervals must be sorted and nonoverlapping')
        if any(row[2]<0 for row in self.rows):
            self.rows = [row for row in self.rows if row[2]>=0]
        self._arrays = None
        self._library = None

    def _numpy_arrays(self):
        import numpy as np
        if self._arrays is None:
            raw = np.asarray(self.rows, dtype=np.int64).reshape(-1,3)
            starts = np.ascontiguousarray(raw[:,0])
            ends = np.ascontiguousarray(raw[:,1])
            codes = np.ascontiguousarray(raw[:,2])
            prefix = np.zeros((len(self.states),len(raw)+1),dtype=np.int64)
            for code in range(len(self.states)):
                prefix[code,1:] = np.cumsum(np.where(codes==code,ends-starts,0),dtype=np.int64)
            self._arrays = starts,ends,codes,prefix
        return self._arrays

    def query(self, windows, backend='numpy'):
        windows = [(integer(a),integer(b)) for a,b in windows]
        reversed_windows=[(index,a,b) for index,(a,b) in enumerate(windows) if b<a]
        if reversed_windows:
            index,a,b=reversed_windows[0]
            raise ValueError(
                'query interval end precedes start at index %d: start=%d end=%d' %
                (index,a,b))
        if backend not in ('python','numpy','cpp'):
            raise ValueError('unknown interval backend: '+backend)
        # Clipping a real Trace fact to an analysis boundary, or converting a
        # sub-microsecond provider window to integer nanoseconds, can produce
        # an empty half-open interval [t,t).  It contains no evidence and is
        # therefore a valid query with zero duration in every state.  Native
        # kernels intentionally accept only positive spans, so keep their ABI
        # strict and remove empty rows at this Python/C++ boundary before the
        # batch call, restoring the original row cardinality afterwards.
        empty_positions=[index for index,(a,b) in enumerate(windows) if b==a]
        if empty_positions:
            positive_positions=[index for index,(a,b) in enumerate(windows) if b>a]
            positive=[windows[index] for index in positive_positions]
            if backend=='python':
                measured=self.query(positive,backend) if positive else []
                output=[[0]*(len(self.states)+1) for _ in windows]
                for index,row in zip(positive_positions,measured):output[index]=row
                return output
            import numpy as np
            output=np.zeros((len(windows),len(self.states)+1),dtype=np.int64)
            if positive:
                output[positive_positions]=self.query(positive,backend)
            return output
        if backend == 'python':
            # Deliberately simple independent oracle, not the production fast path.
            values=[]
            for a,b in windows:
                row=[0]*len(self.states)
                for x,y,s in self.rows:
                    row[s]+=max(0,min(b,y)-max(a,x))
                values.append(row+[b-a-sum(row)])
            return values
        import numpy as np
        queries=np.asarray(windows,dtype=np.int64).reshape(-1,2)
        starts,ends,codes,prefix=self._numpy_arrays()
        if backend == 'cpp':
            return self._cpp(queries,starts,ends,codes,prefix)
        out=np.zeros((len(queries),len(self.states)+1),dtype=np.int64)
        if len(queries) and len(starts):
            lo=np.searchsorted(ends,queries[:,0],side='right')
            hi=np.searchsorted(starts,queries[:,1],side='left')
            valid=np.flatnonzero(hi>lo)
            if len(valid):
                left,right=lo[valid],hi[valid]
                out[valid,:-1]=(prefix[:,right]-prefix[:,left]).T
                out[valid,codes[left]]-=np.maximum(0,queries[valid,0]-starts[left])
                out[valid,codes[right-1]]-=np.maximum(0,ends[right-1]-queries[valid,1])
        out[:,-1]=queries[:,1]-queries[:,0]-out[:,:-1].sum(axis=1)
        return out

    def _cpp(self,queries,starts,ends,codes,prefix):
        import numpy as np
        if self._library is None:
            self._library=native_library()
        out=np.zeros((len(queries),len(self.states)+1),dtype=np.int64)
        def pointer(a):
            return a.ctypes.data_as(ctypes.POINTER(ctypes.c_int64))
        code=self._library.perfsage_state_totals(pointer(starts),pointer(ends),pointer(codes),
            pointer(prefix),len(starts),len(self.states),pointer(queries),len(queries),pointer(out))
        if code:
            raise RuntimeError('native interval query rejected inputs: '+str(code))
        return out
