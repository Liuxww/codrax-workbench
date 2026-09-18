"""Database aggregate access, deliberately separate from raw Trace tree queries."""
from copy import deepcopy
import logging
import math
from typing import Protocol
from .analysis_state import fingerprint

LOGGER=logging.getLogger('perfsage.pipeline')
STATUSES={'available','empty','not_extracted','unsupported','error'}


class FunctionStatisticsProvider(Protocol):
    def load_frame_function_stats(self, *, side, frame_keys): ...


def validate_statistics_result(result, key):
    if not isinstance(result,dict) or result.get('frame_key')!=key:
        raise ValueError('statistics result.frame_key must equal requested frame identity')
    status=result.get('status')
    if status not in STATUSES: raise ValueError('statistics result.status is invalid')
    rows=result.get('frame_func_info')
    if not isinstance(rows,list): raise ValueError('statistics frame_func_info must be a list')
    if (status=='available') != bool(rows):
        raise ValueError('only available statistics may contain nonempty frame_func_info')
    for index,row in enumerate(rows):
        prefix='frame_func_info[%d]' % index
        if not isinstance(row,dict) or not isinstance(row.get('function_name'),str) or not row['function_name'].strip():
            raise ValueError(prefix+'.function_name is required')
        if any(field in row for field in ('children','roots','nodes','parent_id')):
            raise ValueError(prefix+' contains tree structure; use Trace query_batch for trees')
        for field in ('running_time','total_time','runnable_time','sleep_time','interrupt_sleep_time','io_cost','cnt'):
            if field not in row or row[field] is None: continue
            value=row[field]
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
                raise ValueError(prefix+'.'+field+' must be finite and nonnegative')
            if field=='cnt' and value!=int(value): raise ValueError(prefix+'.cnt must be an integer count')
    return deepcopy(result)


class FunctionStatisticsReader:
    method_name='load_frame_function_stats'
    payload_field='frame_func_info'
    stage='function_statistics'
    validator=staticmethod(validate_statistics_result)

    def __init__(self, provider, state, version='1'):
        self.provider,self.state,self.version=provider,state,version
        self.results={}

    def read(self,side,key,input_identity):
        cache_key=fingerprint(['database_'+self.stage+'_v1',self.version,side,key,input_identity])
        result=self.state.get(cache_key)
        if result is None:
            try:
                returned=getattr(self.provider,self.method_name)(side=side,frame_keys=[dict(key)])
                if hasattr(returned,'columns') and hasattr(returned,'to_dict'):
                    # This reader requests exactly one frame. Ownership comes
                    # from the request, not from guessed DataFrame column names.
                    rows=returned.astype(object).where(returned.notna(),None).to_dict('records')
                    returned=[dict(frame_key=dict(key),status='available' if rows else 'empty',
                                   **{self.payload_field:rows})]
                if not isinstance(returned,list) or len(returned)!=1:
                    raise ValueError(self.method_name+' must return one result for every requested frame')
                result=self.validator(returned[0],key)
                if result['status'] in ('available','empty'): self.state.put(cache_key,result)
                LOGGER.info('stage=%s source=database side=%s frame=%s status=%s rows=%d',self.stage,side,key,result['status'],len(result[self.payload_field]))
            except Exception as exc:
                LOGGER.exception('stage=%s source=database side=%s frame=%s status=error',self.stage,side,key)
                result=dict(frame_key=dict(key),status='error',error_code=type(exc).__name__,message=str(exc))
                result[self.payload_field]=[]
        else:
            result=self.validator(result,key)
            LOGGER.info('stage=%s source=cache side=%s frame=%s status=%s',self.stage,side,key,result['status'])
        self.results[(side,key['trace_path_id']+'::'+key['function_name'])]=result
        return result
