"""Portable scope columns: numeric facts survive workers, native handles do not."""
from dataclasses import dataclass
import numpy as np


class InvocationFunctions(list):
    """Borrow records within one immutable invocation, not a source cache."""
    def __reduce_ex__(self,protocol):return list,(list(self),)

    def accepts_running(self,rows):
        previous=getattr(self,'_native_running',None)
        return previous is rows or (previous is not None and not previous and not rows)


def borrowed_i64(pointer, count, width):
    """Read-only result view; consume before the owning native handle is freed.

    Projectors must materialize public scalars/containers, not retain this view.
    No numeric result is copied merely to restore its Python labels.
    """
    column = (np.ctypeslib.as_array(pointer, shape=(count,)) if count else
              np.empty(0, dtype=np.int64)).reshape(-1, width)
    column.flags.writeable = False
    return column


@dataclass(frozen=True)
class ScopeColumns:
    owner: object
    calls: object
    scheduler: object
    names: tuple
    ranks: object
    sources: tuple
    call_threads: object = None
    scheduler_threads: object = None
    measurements: object = None
    function_loads: object = None

    def __iter__(self):
        return iter((self.owner,self.calls,self.scheduler,self.names,self.ranks,self.sources))

    def __reduce__(self):
        # ndarray's pickle transfers only this bounded view, not its backing
        # Trace generation, ctypes pointers or CDLL. Shared-memory routing can
        # replace transport without changing the domain contract.
        return _restore_columns, (np.asarray(self.calls),np.asarray(self.scheduler),
            self.names,np.asarray(self.ranks),self.sources,
            None if self.call_threads is None else np.asarray(self.call_threads),
            None if self.scheduler_threads is None else np.asarray(self.scheduler_threads),
            None if self.measurements is None else np.asarray(self.measurements),
            None if self.function_loads is None else np.asarray(self.function_loads))


def _restore_columns(calls,scheduler,names,ranks,sources,call_threads,scheduler_threads,measurements=None,function_loads=None):
    for column in (calls,scheduler,ranks,call_threads,scheduler_threads,measurements,function_loads):
        if column is not None: column.flags.writeable=False
    return ScopeColumns(None,calls,scheduler,names,ranks,sources,call_threads,scheduler_threads,measurements,function_loads)


def combine(parts, functions, thread_ids, source_id, *, identity_from_node=False):
    """Compose encoded scopes, preserving piece trees and thread call identities."""
    from .trace_context import FunctionRows
    scopes=[getattr(part.get('functions'),'_native_scope',None) for part in parts]
    if any(scope is None for scope in scopes): return functions
    names={}; sources=[]; calls=[]; schedulers=[]; call_threads=[]; scheduler_threads=[]
    tree_offset=0; call_offsets={}; next_call=0; threads={}
    owners=[]
    for index,(scope,tid) in enumerate(zip(scopes,thread_ids)):
        # A scope here is one original participant. Nested multi-axis packets
        # retain the generic path rather than collapsing those axes.
        if getattr(scope,'call_threads',None) is not None: return functions
        owner, rows, scheduler, local_names, _, local_sources=scope
        owners.append(owner)
        thread=threads.setdefault(tid,len(threads))
        mapped=[]
        for name in local_names:
            if name not in names: names[name]=len(names);sources.append([])
            mapped.append(names[name])
        encoded=np.array(rows,copy=True,subok=False)
        if len(encoded):
            if identity_from_node: encoded[:,5]=encoded[:,3]
            for column in (3,4):
                original=encoded[:,column]
                encoded[:,column]=np.where(original>0,original+tree_offset,0)
            tree_offset=max(tree_offset,int(encoded[:,3:5].max()))+1
            context=getattr(owner,'context',None)
            namespace=(tid,id(context) if context is not None else id(scope))
            if namespace not in call_offsets:
                call_offsets[namespace]=next_call
                next_call+=max(int(encoded[:,5].max())+1,
                    getattr(context,'node_capacity' if identity_from_node else 'call_capacity',0))
            encoded[:,5]+=call_offsets[namespace]
            encoded[:,6]=np.asarray(mapped,dtype=np.int64)[encoded[:,6]]
        calls.append(encoded);schedulers.append(scheduler)
        call_threads.append(np.full(len(encoded),thread,dtype=np.int64))
        scheduler_threads.append(np.full(len(scheduler),thread,dtype=np.int64))
        for group, ids in enumerate(local_sources):
            sources[mapped[group]].extend(source_id(index,tid,value) for value in ids)
    lexical={name:index for index,name in enumerate(sorted(names))}
    arrays=(np.concatenate(calls),np.ascontiguousarray(np.concatenate(schedulers)),
        np.asarray([lexical[name] for name in names],dtype=np.int64),
        np.concatenate(call_threads),np.concatenate(scheduler_threads))
    for array in arrays: array.flags.writeable=False
    output=FunctionRows(functions)
    output._native_scope=ScopeColumns(tuple(owners),arrays[0],arrays[1],tuple(names),arrays[2],
        tuple(sources),arrays[3],arrays[4])
    return output
