"""Decode resource units; C++ selects raw frequency summary positions."""
import ctypes
from dataclasses import dataclass
from functools import lru_cache
import numpy as np
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
_DP=ctypes.POINTER(ctypes.c_double)
LIMIT=2**53-1

class _Scope(ctypes.Structure):
    _fields_=[('values',_DP),('weights',_IP),('value_count',ctypes.c_size_t),
              ('axes',_IP),('axis_count',ctypes.c_size_t),('indices',_IP)]

@dataclass
class Prepared:
    scope:object
    columns:list
    values:list
    positions:list
    output:list


@lru_cache(maxsize=8)
def _available(library):
    return hasattr(library,'perfsage_frequency_summary_abi') and _bound(library,'perfsage_frequency_summary_abi',())()==1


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
    if not positions:return empty()
    numeric=np.concatenate(numeric_parts)
    durations=np.concatenate(duration_parts)
    ranges=np.ascontiguousarray(axes,dtype=np.int64).reshape(-1,3)
    indices=np.empty((len(axes),2),dtype=np.int64)
    for column in (numeric,durations,ranges):column.flags.writeable=False
    scope=_Scope(numeric.ctypes.data_as(_DP),durations.ctypes.data_as(_IP),len(values),
                 ranges.ctypes.data_as(_IP),len(axes),indices.ctypes.data_as(_IP))
    return Prepared(scope,[numeric,durations,ranges,indices],values,positions,output)


def project(packet):
    for pair,position in enumerate(packet.positions):
        medians=[]
        for a,b in packet.columns[-1][pair*2:pair*2+2]:
            medians.append(None if a<0 else packet.values[int(a)] if a==b else (packet.values[int(a)]+packet.values[int(b)])/2)
        packet.output[position]=tuple(medians)
    return packet.output


def frequency_medians(results):
    from .core import measure_analysis_scopes
    return measure_analysis_scopes(results,include_functions=False)[1]
