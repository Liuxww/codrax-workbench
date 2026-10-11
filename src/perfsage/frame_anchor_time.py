"""Target-anchored time with Gaussian confidence decay away from the event."""
from math import exp
from statistics import median


def decay_scale(frames):
    intervals=[]
    groups={}
    for f in frames:
        groups.setdefault((f.get('trace_path_id'),f.get('thread_id')),[]).append(f['kernel_time'])
    for values in groups.values():
        values.sort()
        intervals.extend(b-a for a,b in zip(values,values[1:]) if 0<b-a<=100000)
    # Eight observed frame intervals, not a fixed frame count restriction.
    return max(16667.,min(200000.,8*median(intervals))) if intervals else 133336.


def paired_event_catalog(target,baseline):
    catalogs=[]
    for frames in (target,baseline):
        events={}
        for f in frames:
            for name,distance in f.get('_event_anchors',()):
                events.setdefault(name,set()).add(round(f.get('_operation_offset_us',0)-distance))
        catalogs.append({n:next(iter(v)) for n,v in events.items() if len(v)==1})
    return {n:(catalogs[0][n],catalogs[1][n]) for n in catalogs[0].keys() & catalogs[1].keys()}


def anchor_time(a,b,sigma,tau,paired_events=None):
    pairs=[]
    ia,ib=a.get('_interaction_v2'),b.get('_interaction_v2')
    if ia and ib and ia['anchor']==ib['anchor']:
        pairs.append(('interaction:'+str(ia['anchor']),ia['offset_us'],ib['offset_us']))
    if a.get('_lifecycle_anchor') and a.get('_lifecycle_anchor')==b.get('_lifecycle_anchor') and '_lifecycle_offset_us' in a and '_lifecycle_offset_us' in b:
        pairs.append(('lifecycle:'+str(a['_lifecycle_anchor']),a['_lifecycle_offset_us'],b['_lifecycle_offset_us']))
    if paired_events is not None:
        pairs.extend((name,a.get('_operation_offset_us',0)-times[0],b.get('_operation_offset_us',0)-times[1]) for name,times in paired_events.items())
    else:
        aa,ba=dict(a.get('_event_anchors',())),dict(b.get('_event_anchors',()))
        pairs.extend((name,aa[name],ba[name]) for name in aa.keys() & ba.keys())
    pairs=[p for p in pairs if p[1]>=0]
    if not pairs:return dict(confidence=0.,similarity=0.,anchor=None)
    # This is target-jank matching: choose the target's reference once. A late
    # baseline must not evade time constraints by falling back to an older event.
    name,da,db=min(pairs,key=lambda p:(p[1],p[0]))
    return dict(confidence=exp(-da*da/(2*tau*tau)),similarity=exp(-(da-db)**2/(2*sigma*sigma)) if db>=0 else 0.,
                anchor=name,target_distance_us=da,baseline_distance_us=db)


def combine(identity,timing):
    # Explicit bounded prior; no unlabelled masking learns this coefficient.
    weight=.2*timing['confidence']
    return (1-weight)*identity+weight*timing['similarity']
