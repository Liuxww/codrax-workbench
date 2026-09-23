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
        if 'io_file_data' in row:
            raise ValueError(prefix+'.io_file_data must be converted before analysis')
        if 'io_files' in row:
            if not isinstance(row['io_files'],list): raise ValueError(prefix+'.io_files must be a list')
            for entry in row['io_files']:
                count=entry.get('access_count') if isinstance(entry,dict) else None
                if (not isinstance(entry,dict) or not isinstance(entry.get('file_name'),str)
                        or not entry['file_name'].strip() or isinstance(count,bool)
                        or not isinstance(count,(int,float)) or not math.isfinite(count)
                        or count<0 or count!=int(count)):
                    raise ValueError(prefix+'.io_files requires converted file_name and integer access_count')
        for field in ('cost','running_time','runnable_time','sleep_time','d_time','io_time','mean_supply','priority','cnt'):
            if field not in row or row[field] is None: continue
            value=row[field]
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                raise ValueError(prefix+'.'+field+' must be finite numeric data')
            if field!='priority' and value<0: raise ValueError(prefix+'.'+field+' must be nonnegative')
            if field=='cnt' and value!=int(value): raise ValueError(prefix+'.cnt must be integer')
    return deepcopy(result)


class BlockingStatisticsReader(FunctionStatisticsReader):
    cache_version='2_converted_io'
    method_name='load_frame_blocking_stats'
    payload_field='blocking_threads'
    stage='blocking_statistics'
    validator=staticmethod(validate_blocking_statistics)
