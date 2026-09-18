"""Cumulative blockers are database statistics, never directed wakeup edges."""
from copy import deepcopy
import math
from typing import Protocol
from .function_statistics import FunctionStatisticsReader,STATUSES


class BlockingStatisticsProvider(Protocol):
    def load_frame_blocking_stats(self, *, side, frame_keys): ...


def validate_blocking_statistics(result,key):
    if not isinstance(result,dict) or result.get('frame_key')!=key:
        raise ValueError('blocking statistics frame_key must match requested frame')
    status=result.get('status'); rows=result.get('blocking_threads')
    if status not in STATUSES or not isinstance(rows,list):
        raise ValueError('blocking statistics require valid status and blocking_threads list')
    if (status=='available')!=bool(rows):
        raise ValueError('only available blocking statistics may contain nonempty rows')
    for index,row in enumerate(rows):
        prefix='blocking_threads[%d]' % index
        if not isinstance(row,dict) or not isinstance(row.get('thread_name'),str) or not row['thread_name'].strip():
            raise ValueError(prefix+'.thread_name is required')
        if any(k in row for k in ('children','roots','nodes','parent_id','waker','wakee','edges')):
            raise ValueError(prefix+' contains relationship fields; use frame_wakeup_tree for directed relations')
        if row.get('cost') is None: raise ValueError(prefix+'.cost is required (ms)')
        for field in ('cost','running_time','runnable_time','sleep_time','d_time','io_time','mean_supply','priority','cnt'):
            if field not in row or row[field] is None: continue
            value=row[field]
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                raise ValueError(prefix+'.'+field+' must be finite numeric data')
            if field!='priority' and value<0: raise ValueError(prefix+'.'+field+' must be nonnegative')
            if field=='cnt' and value!=int(value): raise ValueError(prefix+'.cnt must be integer')
    return deepcopy(result)


class BlockingStatisticsReader(FunctionStatisticsReader):
    method_name='load_frame_blocking_stats'
    payload_field='blocking_threads'
    stage='blocking_statistics'
    validator=staticmethod(validate_blocking_statistics)
