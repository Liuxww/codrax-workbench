"""Fact-generation-owned numeric contexts; no root policy or business state.

Source dictionaries remain the authoritative evidence/provenance projection.
Native handles own only compact numeric columns and can be read concurrently.
"""
import ctypes
import weakref
from collections import defaultdict
import numpy as np

from .decision_kernel import _bound, supports
from .function_load import canonical_node_key

_IP = ctypes.POINTER(ctypes.c_int64)
_VP = ctypes.c_void_p


class _BufferOwner:
    def __init__(self, library, handle):
        self._release = weakref.finalize(self, library.perfsage_trace_result_free, handle)


class _BorrowedColumn(np.ndarray):
    def __array_finalize__(self, source):
        self._owner = getattr(source, '_owner', None)


class FunctionRows(list):
    """Internal immutable-generation projection, borrowing an encoded scope."""
    def __reduce_ex__(self, protocol):
        columns=getattr(self,'_native_scope',None)
        if columns is None:return list,(list(self),)
        return _restore_rows,(list(self),columns)


def _restore_rows(rows, columns):
    output=FunctionRows(rows)
    if columns is not None: output._native_scope=columns
    return output


class QueryBatch:
    def __init__(self, library, handle, context):
        self.context = context
        self.handle = handle
        self._owner = _BufferOwner(library, handle)
        view = _bound(library, 'perfsage_trace_result_view',
            (_VP, ctypes.c_int64, ctypes.POINTER(_IP), ctypes.POINTER(ctypes.c_size_t)))
        import numpy as np
        columns = []
        for index, width in enumerate((6, 2, 9, 6, 3, 2, 4)):
            pointer, count = _IP(), ctypes.c_size_t()
            if view(handle, index, ctypes.byref(pointer), ctypes.byref(count)):
                raise RuntimeError('invalid registered scope output')
            column = (np.ctypeslib.as_array(pointer, shape=(count.value,)) if count.value
                      else np.empty(0, dtype=np.int64)).reshape(-1, width)
            column = column.view(_BorrowedColumn)
            column._owner = self._owner
            column.flags.writeable = False
            columns.append(column)
        self.totals, self.keys, self.calls, self.states, self.running, self.names, self.competitors = columns
        # Native query_thread emits each scope contiguously in input order.
        # Build boundaries once, not one full-column mask per attachment.
        self._running_offsets = _scope_offsets(self.running)
        self._name_offsets = _scope_offsets(self.names)
        self.selected, self.values = defaultdict(list), {}
        self.offsets = {}
        for index, (local, source) in enumerate(self.keys):
            local, source = int(local), int(source)
            self.selected[local].append(source)
            self.values[local, source] = self.states[index]
            self.offsets.setdefault(local, [index, index])[1] = index+1

    def attach(self, rows, local):
        """Keep columns borrowed until the final decision releases this scope."""
        # Anonymous legacy calls are identified by *clipped* endpoints. Their
        # identity can change with the window; do not substitute registered IDs.
        if any(row.get('call_identity',row.get('id')) is None for row in rows):
            return rows
        import numpy as np
        left, right = self.offsets.get(local, (0, 0))
        run_left, run_right = self._running_offsets.get(local, (0, 0))
        scheduler = np.ascontiguousarray(self.running[run_left:run_right, 1:])
        scheduler.flags.writeable = False
        name_left, name_right = self._name_offsets.get(local, (0, 0))
        global_names = self.names[name_left:name_right,1]
        names = tuple(self.context.names[int(group)] for group in global_names)
        ranks = np.ascontiguousarray(self.context.ranks[global_names])
        ranks.flags.writeable = False
        sources = [[] for _ in names]
        for row, encoded in zip(rows, self.calls[left:right]):
            if encoded[7] and encoded[8] and row.get('id') is not None:
                sources[int(encoded[6])].append(row['id'])
        result = FunctionRows(rows)
        from .columns import ScopeColumns
        result._native_scope = ScopeColumns(self,self.calls[left:right],scheduler,names,ranks,tuple(sources))
        return result


def _scope_offsets(column):
    """Boundaries of the native scope-ordered projection, including sparse scopes."""
    if not len(column): return {}
    starts = np.concatenate((np.zeros(1, dtype=np.intp),
                             np.flatnonzero(column[1:, 0] != column[:-1, 0])+1))
    ends = np.concatenate((starts[1:], np.asarray([len(column)], dtype=np.intp)))
    return {int(column[left, 0]): (int(left), int(right)) for left, right in zip(starts, ends)}


class RegisteredThread:
    def __init__(self, library, handle, names, ranks, call_capacity, node_capacity):
        self.library, self.handle, self.names, self.ranks = library, handle, names, ranks
        self.call_capacity=call_capacity
        self.node_capacity=node_capacity
        self._release = weakref.finalize(self, library.perfsage_trace_thread_free, handle)

    @staticmethod
    def accepts(windows):
        from perfsage.interval_ops import integer
        return all(0<=integer(a)<=integer(b)<=2**53-1 for a,b in windows)

    def query(self, windows, *, source=None, tid=None, competitors=None):
        from perfsage.interval_ops import integer
        import numpy as np
        windows = [(integer(a), integer(b)) for a, b in windows]
        if any(a < 0 or b < a or b > 2**53-1 for a, b in windows):
            return None
        flags=[0]*len(windows) if competitors is None else list(competitors)
        if len(flags)!=len(windows):raise ValueError('scope policy count mismatch')
        packed = np.asarray([(a,b,int(flag)) for (a,b),flag in zip(windows,flags)],dtype=np.int64).reshape(-1,3)
        handle = _VP()
        query = _bound(self.library, 'perfsage_source_scope_query',
            (_VP, _VP, ctypes.c_int64, _IP, ctypes.c_size_t, ctypes.POINTER(_VP)))
        code = query(self.handle,source.handle if source is not None else None,
                     source.positions.get(tid,-1) if source is not None else -1,
                     packed.ctypes.data_as(_IP),len(packed),ctypes.byref(handle))
        if code:
            raise RuntimeError('registered frame query failed: '+str(code))
        return QueryBatch(self.library, handle, self)


class SourceQuerySession:
    """One immutable source query module; Python transports labels, not plans."""
    def __init__(self,contexts,*,library=None):
        self.contexts=tuple(contexts)
        if not self.contexts and library is None:raise ValueError('source session requires thread contexts or an explicit library')
        self.library=self.contexts[0].library if self.contexts else library
        if any(context.library is not self.library for context in self.contexts):
            raise ValueError('source contexts must use the same native library')
        handles=(_VP*len(self.contexts))(*(context.handle for context in self.contexts))
        handle=_VP()
        function=_bound(self.library,'perfsage_query_session_open',
                        (ctypes.POINTER(_VP),ctypes.c_size_t,ctypes.POINTER(_VP)))
        if function(handles,len(handles),ctypes.byref(handle)):
            raise RuntimeError('source session registration failed')
        self.handle=handle
        self._release=weakref.finalize(self,self.library.perfsage_query_session_free,handle)

    def query(self,requests):
        """Requests are (context position, windows, source, tid, flags)."""
        requests=list(requests)
        columns=[];inputs=[]
        for position,windows,source,tid,flags in requests:
            if not 0<=position<len(self.contexts):raise ValueError('invalid source context position')
            windows=list(windows);flags=list(flags)
            if len(flags)!=len(windows):raise ValueError('scope policy count mismatch')
            if not self.contexts[position].accepts(windows):raise ValueError('invalid source query windows')
            packed=np.asarray([(a,b,int(flag)) for (a,b),flag in zip(windows,flags)],dtype=np.int64).reshape(-1,3)
            columns.append(packed)
            inputs.append(_SourceQuery(position,source.handle if source is not None else None,
                source.positions.get(tid,-1) if source is not None else -1,
                packed.ctypes.data_as(_IP),len(packed)))
        requests_array=(_SourceQuery*len(inputs))(*inputs);outputs=(_VP*len(inputs))()
        function=_bound(self.library,'perfsage_query_session_execute',
            (_VP,ctypes.POINTER(_SourceQuery),ctypes.c_size_t,ctypes.POINTER(_VP)))
        if function(self.handle,requests_array,len(inputs),outputs):
            raise RuntimeError('source session execution failed')
        results=[]
        try:
            for index,(position,*_) in enumerate(requests):
                handle=_VP(outputs[index]);outputs[index]=None
                results.append(QueryBatch(self.library,handle,self.contexts[position]))
            return results
        finally:
            for handle in outputs:
                if handle:self.library.perfsage_trace_result_free(_VP(handle))


class _SourceQuery(ctypes.Structure):
    _fields_=[('thread',ctypes.c_size_t),('running_source',_VP),('excluded',ctypes.c_int64),
              ('scopes',_IP),('count',ctypes.c_size_t)]


def register(functions, operator,*,source=None):
    """Encode a thread once; unsupported legacy identities use existing path."""
    if not supports('perfsage_trace_context_abi') or not hasattr(operator,'_packed') or tuple(getattr(operator,'states',())) != (
            'running', 'runnable', 'sleep', 'd', 'io'):
        return None
    from perfsage.interval_ops import native_library
    from perfsage.trace_markers import is_non_stack_marker
    import numpy as np
    library = native_library()
    if _bound(library,'perfsage_trace_context_abi',())()!=3:return None
    names, nodes, identities, rows = {}, {None: 0}, {}, []
    def node(value):
        return nodes.setdefault(canonical_node_key(value), len(nodes))
    for row in functions:
        a, b = row.get('start_ns'), row.get('end_ns')
        if not isinstance(a, int) or not isinstance(b, int) or not 0 <= a <= b <= 2**53-1:
            return None
        name = row.get('name') or '未知叶子函数'
        if not isinstance(name, str):
            return None
        group = names.setdefault(name, len(names))
        identity = row.get('call_identity', row.get('id'))
        if identity is None:
            identity = ('anonymous', name, a, b)
        identity = canonical_node_key(identity)
        call = identities.setdefault(identity, len(identities))
        rows.append((a, b, node(row.get('id')), node(row.get('parent_id')), call, group,
                     int(not is_non_stack_marker(row)), int(row.get('marker_complete', True))))
    calls = np.asarray(rows, dtype=np.int64).reshape(-1, 8)
    states = np.frombuffer(operator._packed, dtype=np.int64).reshape(-1, 3)
    if len(states) and (np.any(states[:, :2] < 0) or np.any(states[:, :2] > 2**53-1)):
        return None
    for name in ('perfsage_trace_thread_free', 'perfsage_trace_result_free'):
        function = getattr(library, name)
        function.argtypes, function.restype = (_VP,), None
    handle = _VP()
    if source is None:
        create=_bound(library,'perfsage_trace_thread_register',
            (_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
        status=create(calls.ctypes.data_as(_IP),len(calls),states.ctypes.data_as(_IP),len(states),ctypes.byref(handle))
    else:
        shared,position=source
        create=_bound(library,'perfsage_trace_thread_from_source',
            (_IP,ctypes.c_size_t,_VP,ctypes.c_size_t,ctypes.POINTER(_VP)))
        status=create(calls.ctypes.data_as(_IP),len(calls),shared.handle,position,ctypes.byref(handle))
    if status:
        raise RuntimeError('registered Trace facts rejected: '+str(status))
    lexical = {name: index for index, name in enumerate(sorted(names))}
    ranks = np.asarray([lexical[name] for name in names], dtype=np.int64)
    ranks.flags.writeable = False
    return RegisteredThread(library, handle, tuple(names), ranks,len(identities),len(nodes))
