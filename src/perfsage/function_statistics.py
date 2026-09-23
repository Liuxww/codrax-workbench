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
    cache_version='1'
    method_name='load_frame_function_stats'
    payload_field='frame_func_info'
    stage='function_statistics'
    validator=staticmethod(validate_statistics_result)

    def __init__(self, provider, state, version='1'):
        self.provider,self.state,self.version=provider,state,version
        self.results={}

    def read(self,side,key,input_identity):
        return self.read_many(side,[(key,input_identity)])[0]

    def read_many(self,side,items):
        items=list(items)
        if not items: return []
        cache_keys=[fingerprint(['database_'+self.stage+'_v'+self.cache_version,self.version,side,key,identity])
                    for key,identity in items]
        cached=self.state.get_many(cache_keys)
        output=[None]*len(items); missing=[]
        for index,((key,_),cache_key) in enumerate(zip(items,cache_keys)):
            if cache_key in cached:
                output[index]=self.validator(cached[cache_key],key)
            else: missing.append(index)
        writes={}
        if missing:
            try:
                keys=[dict(items[index][0]) for index in missing]
                returned=getattr(self.provider,self.method_name)(side=side,frame_keys=keys)
                if hasattr(returned,'columns') and hasattr(returned,'to_dict'):
                    if len(keys)!=1:
                        raise ValueError(self.method_name+' DataFrame response is ambiguous for a multi-frame request')
                    rows=returned.astype(object).where(returned.notna(),None).to_dict('records')
                    returned=[dict(frame_key=keys[0],status='available' if rows else 'empty',
                                   **{self.payload_field:rows})]
                if not isinstance(returned,list) or len(returned)!=len(missing):
                    raise ValueError(self.method_name+' must return one result for every requested frame')
                for index,raw in zip(missing,returned):
                    key=items[index][0]
                    try:
                        result=self.validator(raw,key)
                    except Exception as exc:
                        LOGGER.warning('stage=%s source=database side=%s frame=%s status=error '
                                       'action=continue_other_frames error=%s',self.stage,side,key,exc)
                        output[index]=dict(frame_key=dict(key),status='error',
                                           error_code=getattr(exc,'code',None) or type(exc).__name__,
                                           message=str(exc),**{self.payload_field:[]})
                        continue
                    output[index]=result
                    if result['status'] in ('available','empty') and result.get('cacheable',True): writes[cache_keys[index]]=result
            except Exception as exc:
                LOGGER.exception('stage=%s source=database side=%s frames=%d status=error',self.stage,side,len(missing))
                for index in missing:
                    output[index]=dict(frame_key=dict(items[index][0]),status='error',error_code=type(exc).__name__,message=str(exc),
                                       **{self.payload_field:[]})
        self.state.put_many(writes)
        for (key,_),result in zip(items,output):
            self.results[(side,key['trace_path_id']+'::'+key['function_name'])]=result
        LOGGER.info('stage=%s side=%s requested=%d cache_hits=%d loaded=%d status=completed',
                    self.stage,side,len(items),len(items)-len(missing),len(missing))
        return output
