"""Saved-result labels and presentation only; analysis decisions belong to C++."""

from dataclasses import dataclass

import numpy as np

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
