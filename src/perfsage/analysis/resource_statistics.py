"""Decode resource units; C++ selects raw frequency summary positions."""
import ctypes
from dataclasses import dataclass,field
from functools import lru_cache
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
_DP=ctypes.POINTER(ctypes.c_double)
LIMIT=2**53-1

class _Scope(ctypes.Structure):
    _fields_=[('values',_DP),('weights',_IP),('value_count',ctypes.c_size_t),
              ('axes',_IP),('axis_count',ctypes.c_size_t),('indices',_IP),
              ('aggregate_rows',_IP),('aggregate_count',ctypes.c_size_t),
              ('aggregate_totals',_IP),('aggregate_slots',ctypes.c_size_t)]

@dataclass
class Prepared:
    scope:object
    columns:list
    values:list
    positions:list
    output:list
    summary_metadata:list=field(default_factory=list)
    summary_totals:object=None


class ResourceSummary(tuple):
    """Frequency pair with invocation-owned native aggregate projection."""
    def __new__(cls,values,summary):
        instance=super().__new__(cls,values);instance.summary=summary;return instance
    def __reduce__(self):return ResourceSummary,(tuple(self),self.summary)


def _prepare_summaries(results):
    metadata=[];rows=[];offset=0
    for result in results:
        local=[];labels=[];groups={}
        def slot(kind,name=None):
            key=(kind,name)
            if key not in groups:groups[key]=len(labels);labels.append(key)
            return groups[key]
        try:
            context=result.get('resource_context',{});waits=result.get('kernel_wait_context',{})
            for row in context.get('top_running_threads',[]):
                name=(row.get('thread_name') or ('tid:'+str(row.get('thread_id')))).strip()
                local.append((slot('competing_running_ns',name),int(row.get('running_ns') or 0),0,0))
            for field_name,source in (('interrupt_ns','interrupt_totals_ns'),('cpu_idle_ns','cpu_idle_totals_ns')):
                for name,value in context.get(source,{}).items():
                    local.append((slot(field_name,str(name)),int(value),0,1))
            io=slot('io_duration_ns');slot('binder_pair_count')
            for row in waits.get('io_requests',[]):
                local.append((io,int(row.get('start_ns',0)),int(row.get('end_ns',0)),2))
            for row in waits.get('blocked_reasons',[]):
                name=str(row.get('caller') or '').strip()
                if name:local.append((slot('blocked_callers',name),1,0,0))
            local.append((slot('binder_pair_count'),len(result.get('binder_context',{}).get('pairs',[])),0,1))
            if any(not -2**63<=value<=2**63-1 for row in local for value in row):raise OverflowError()
            # Conservative representability admission avoids partial native
            # publication for unbounded Python integer summaries. The exact
            # existing reference retains those exceptional inputs.
            bound=max((max(abs(row[1]),abs(row[2])) for row in local),default=0)
            if bound*max(1,len(local))*2>2**63-1:raise OverflowError()
        except (TypeError,ValueError,KeyError,OverflowError,AttributeError):
            metadata.append(None);continue
        metadata.append(labels)
        rows.extend((index+offset,a,b,op) for index,a,b,op in local)
        offset+=len(labels)
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,4)
    totals=np.empty(offset,dtype=np.int64)
    packed.flags.writeable=False
    return metadata,packed,totals


@lru_cache(maxsize=8)
def _available(library):
    return (hasattr(library,'perfsage_frequency_summary_abi') and _bound(library,'perfsage_frequency_summary_abi',())()==1
            and hasattr(library,'perfsage_analysis_measurement_abi') and _bound(library,'perfsage_analysis_measurement_abi',())()==2)


def prepare(results):
    """Decode only; caller batches this scope with function measurements."""
    results=list(results);output=[None]*len(results)
    empty=lambda:Prepared(None,[],[],[],output)
    if not results or not supports('perfsage_frequency_summary_abi'):return empty()
    from perfsage.interval_ops import native_library
    library=native_library()
    if not _available(library):return empty()
    values=[];numeric_parts=[];duration_parts=[];axes=[];positions=[]
    for position,result in enumerate(results):
        context=result.get('resource_context',{});weighted=[];limited=[];representable=True
        for row in context.get('cpu_frequency_intervals',[]):
            value=row.get('frequency');duration=max(0,int(row.get('end_ns',0))-int(row.get('start_ns',0)))
            if isinstance(value,(int,float)) and duration:
                weighted.append((value,duration))
                if isinstance(value,int) and abs(value)>LIMIT:representable=False
        if weighted:first=weighted;mode=1
        else:
            first=[(row['frequency'],1) for row in context.get('cpu_frequency_points',[])
                   if isinstance(row.get('frequency'),(int,float))];mode=0
            if any(isinstance(value,int) and abs(value)>LIMIT for value,_ in first):representable=False
        for row in context.get('cpu_frequency_limit_intervals',[]):
            value=row.get('max_frequency');duration=max(0,int(row.get('end_ns',0))-int(row.get('start_ns',0)))
            if isinstance(value,(int,float)) and value>0 and duration:
                limited.append((value,duration))
                if isinstance(value,int) and abs(value)>LIMIT:representable=False
        if not representable:continue
        if not first and not limited:
            output[position]=(None,None)
            continue
        local_values=[value for rows in (first,limited) for value,_ in rows]
        try:
            numeric=np.ascontiguousarray(local_values,dtype=np.float64)
            durations=np.ascontiguousarray([duration for rows in (first,limited) for _,duration in rows],dtype=np.int64)
        except (ValueError,TypeError,OverflowError):continue
        if not np.isfinite(numeric).all() or (len(durations) and durations.max()>LIMIT):continue
        if (mode and durations[:len(first)].sum(dtype=np.float64)>LIMIT) or durations[len(first):].sum(dtype=np.float64)>LIMIT:continue
        start=len(values)
        axes.extend(((start,len(first),mode),(start+len(first),len(limited),1)))
        values.extend(local_values)
        numeric_parts.append(numeric);duration_parts.append(durations)
        positions.append(position)
    summary_metadata,aggregate_rows,aggregate_totals=_prepare_summaries(results)
    if not positions and not len(aggregate_totals):return empty()
    numeric=np.concatenate(numeric_parts) if numeric_parts else np.empty(0,dtype=np.float64)
    durations=np.concatenate(duration_parts) if duration_parts else np.empty(0,dtype=np.int64)
    ranges=np.ascontiguousarray(axes,dtype=np.int64).reshape(-1,3)
    indices=np.empty((len(axes),2),dtype=np.int64)
    for column in (numeric,durations,ranges):column.flags.writeable=False
    scope=_Scope(numeric.ctypes.data_as(_DP),durations.ctypes.data_as(_IP),len(values),
                 ranges.ctypes.data_as(_IP),len(axes),indices.ctypes.data_as(_IP),
                 aggregate_rows.ctypes.data_as(_IP),len(aggregate_rows),aggregate_totals.ctypes.data_as(_IP),len(aggregate_totals))
    # Keep frequency columns first; callers use axes to bind pair measurements.
    return Prepared(scope,[numeric,durations,ranges,indices,aggregate_rows,aggregate_totals],values,positions,output,
                    summary_metadata,aggregate_totals)


def project(packet,*,include_summaries=True):
    for pair,position in enumerate(packet.positions):
        medians=[]
        for a,b in packet.columns[3][pair*2:pair*2+2]:
            medians.append(None if a<0 else packet.values[int(a)] if a==b else (packet.values[int(a)]+packet.values[int(b)])/2)
        packet.output[position]=tuple(medians)
    offset=0
    if packet.summary_totals is not None:packet.summary_totals.flags.writeable=False
    if not include_summaries:return packet.output
    for position,labels in enumerate(packet.summary_metadata):
        if labels is None:continue
        summary=dict(competing_running_ns={},interrupt_ns={},cpu_idle_ns={},blocked_callers={},io_duration_ns=0,binder_pair_count=0)
        for (kind,name),value in zip(labels,packet.summary_totals[offset:offset+len(labels)]):
            if name is None:summary[kind]=int(value)
            else:summary[kind][name]=int(value)
        offset+=len(labels)
        if packet.output[position] is not None:packet.output[position]=ResourceSummary(packet.output[position],summary)
    return packet.output


def frequency_medians(results):
    from .core import measure_analysis_scopes
    return measure_analysis_scopes(results,include_functions=False)[1]
