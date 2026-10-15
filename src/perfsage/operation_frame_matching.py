"""Pack operation evidence for the native correspondence policy."""
import ctypes
from bisect import bisect_left, bisect_right


def marker_weights(weights,frames):
    """Pack observed frame-entry identities; native policy excludes locators."""
    from .interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_operation_marker_weights'):
        raise RuntimeError('native operation marker kernel unavailable; rebuild the current native library')
    entries={name for frame in frames for name in frame.get('_frame_entry_templates',())}
    keys=list(weights);count=len(keys)
    values=(ctypes.c_double*count)(*(weights[key] for key in keys))
    kinds=(ctypes.c_int64*count)(*(int(key[0]=='main' and key[1] in entries) for key in keys))
    out=(ctypes.c_double*count)()
    pointer=ctypes.POINTER(ctypes.c_double);function=library.perfsage_operation_marker_weights
    function.argtypes=[pointer,ctypes.POINTER(ctypes.c_int64),ctypes.c_size_t,pointer];function.restype=ctypes.c_int
    status=function(values,kinds,count,out)
    if status:raise RuntimeError('native operation marker weights failed: '+str(status))
    return {key:out[i] for i,key in enumerate(keys)}


def operation_anchors(target,baseline,boundaries,paired_events):
    anchors=dict(paired_events)
    for boundary in boundaries:
        anchors[boundary['name']]=(boundary['target_us'],boundary['baseline_us'])
    # Exact operation identity makes observed input ordinals useful context;
    # they remain supporting evidence rather than invented semantic identity.
    catalogs=[]
    for frames in (target,baseline):
        found={}
        for frame in frames:
            interaction=frame.get('_interaction_v2')
            if interaction:
                key=tuple(interaction['anchor'])
                found.setdefault(key,set()).add(round(frame['_operation_offset_us']-interaction['offset_us']))
        catalogs.append({key:next(iter(times)) for key,times in found.items() if len(times)==1})
    for key in catalogs[0].keys() & catalogs[1].keys():
        anchors['input:'+str(key)]=(catalogs[0][key],catalogs[1][key])
    return sorted(anchors.items(),key=lambda row:(row[1][0],row[0]))


def rank_candidates(target,baseline,values,admission,compatible,sigma,anchors):
    """Native decisions are mandatory for exact-operation matching."""
    from .interval_ops import native_library
    import numpy as np
    library=native_library()
    if not hasattr(library,'perfsage_operation_candidates'):
        raise RuntimeError('native operation matching kernel unavailable; rebuild the current native library')
    times=[pair[0] for _,pair in anchors];stamp=target['_operation_offset_us']
    before=bisect_right(times,stamp)-1;after=bisect_left(times,stamp)
    selected=[anchors[before] if before>=0 else None,anchors[after] if after<len(anchors) else None]
    rows=[]
    for j,frame in enumerate(baseline):
        value=values[j];distances=[]
        for direction,anchor in zip((1,-1),selected):
            distances.extend([direction*(stamp-anchor[1][0]),direction*(frame['_operation_offset_us']-anchor[1][1])]
                             if anchor else [float('nan'),float('nan')])
        rows.append([value[0] if value else 0.,value[2].get('identity_score',0.) if value else 0.,
            int(admission[j]),int(compatible[j]),target['function_cost'],frame['function_cost'],
            int(bool(frame.get('_observed_jank'))),*distances,sigma])
    matrix=np.asarray(rows,dtype=np.float64).reshape((-1,12));out=np.empty((len(rows),5),dtype=np.float64)
    pointer=ctypes.POINTER(ctypes.c_double);function=library.perfsage_operation_candidates
    function.argtypes=[pointer,ctypes.c_size_t,pointer];function.restype=ctypes.c_int
    status=function(matrix.ctypes.data_as(pointer),len(rows),out.ctypes.data_as(pointer))
    if status:raise RuntimeError('native operation matching failed: '+str(status))
    return out.tolist(),[anchor[0] for anchor in selected if anchor]
