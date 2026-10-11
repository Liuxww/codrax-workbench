"""Pair reliable event boundaries before attempting within-segment frame pairs."""
from bisect import bisect_right
from collections import defaultdict

from .frame_anchor_time import paired_event_catalog
from .frame_anchor_time import decay_scale


def _explicit(frames):
    result=defaultdict(set)
    for f in frames:
        for field,offset,kind in (('_interaction_v2',None,'input'),('_lifecycle_anchor','_lifecycle_offset_us','lifecycle')):
            value=f.get(field)
            if not value:continue
            if kind=='input':identity=value['anchor'];distance=value['offset_us']
            elif offset in f:identity=tuple(value);distance=f[offset]
            else:continue
            result[(kind,tuple(identity))].add(round(f.get('_operation_offset_us',0)-distance))
    return {k:next(iter(v)) for k,v in result.items() if len(v)==1}


def segment_operations(target,baseline):
    from .frame_semantic_events import paired_semantic_events
    boundaries=paired_semantic_events(target,baseline)
    explicit=[_explicit(rows) for rows in (target,baseline)]
    for key in explicit[0].keys() & explicit[1].keys():
        meanings=[]
        for frames in (target,baseline):
            meanings.append({str(f['_lifecycle_semantic_identity']) for f in frames
                             if f.get('_lifecycle_anchor') and tuple(f['_lifecycle_anchor'])==key[1] and f.get('_lifecycle_semantic_identity')})
        if key[0]=='lifecycle' and meanings[0] and meanings[1] and meanings[0]!=meanings[1]:continue
        confirmed=(key[0]=='input' and key[1][0]=='click') or (key[0]=='lifecycle' and len(meanings[0])==1 and meanings[0]==meanings[1])
        if key[0]=='input':
            # Kind/ordinal alone cannot establish the clicked business object.
            confirmed=False
        if any(b['event_kind']==key[0] and b['event_identity']==list(key[1]) for b in boundaries):
            continue
        if confirmed:
            boundaries.append(dict(name='%s:%s'%(key[0],key[1]),target_us=explicit[0][key],baseline_us=explicit[1][key],basis='paired_explicit_event',event_kind=key[0],event_identity=list(key[1]),semantic_confirmed=bool(confirmed),weight=100.))
    roots=sorted(paired_event_catalog(target,baseline).items(),key=lambda item:item[1])
    # Uniqueness alone cannot prove a boundary: independent work may move across
    # a drawing frame between versions. Require another paired root event with
    # matching order and spacing within one observed frame cadence on both sides.
    cadence=decay_scale(target+baseline)/8
    supported=[]
    for i,(name,times) in enumerate(roots):
        neighbours=[]
        for j in (i-1,i+1):
            if not 0<=j<len(roots):continue
            other,positions=roots[j]
            dt=positions[0]-times[0];db=positions[1]-times[1]
            if dt*db>0 and max(abs(dt),abs(db))<=cadence:
                neighbours.append(other)
        if neighbours:
            supported.append(dict(name=name,target_us=times[0],baseline_us=times[1],basis='paired_event_neighbourhood',weight=1.,support=neighbours))
    boundaries.extend(supported)
    # Coincident different points do not supply independent temporal boundaries.
    boundaries.sort(key=lambda b:(b['target_us'],b['baseline_us'],-b['weight'],b['name']))
    dedup={}
    for b in boundaries:
        key=(b['target_us'],b['baseline_us'])
        if key not in dedup or b['weight']>dedup[key]['weight']:dedup[key]=b
    rows=list(dedup.values())
    # Maximum-weight strictly monotone event chain. Explicit input/lifecycle
    # evidence outranks inferred unique roots; crossed boundaries are not forced.
    scores=[];previous=[]
    for i,b in enumerate(rows):
        eligible=[j for j in range(i) if rows[j]['target_us']<b['target_us'] and rows[j]['baseline_us']<b['baseline_us']]
        parent=max(eligible,key=lambda j:scores[j]) if eligible else None
        own=(int(b['basis']=='paired_explicit_event'),int(b['basis']!='paired_explicit_event'))
        prior=scores[parent] if parent is not None else (0,0)
        scores.append(tuple(a+c for a,c in zip(own,prior)));previous.append(parent)
    chain=[]
    index=max(range(len(rows)),key=lambda j:scores[j]) if rows else None
    while index is not None:chain.append(rows[index]);index=previous[index]
    chain.reverse()
    locations=[]
    for side,frames in zip(('target','baseline'),(target,baseline)):
        times=[b[side+'_us'] for b in chain]
        locations.append([bisect_right(times,f.get('_operation_offset_us',0)) for f in frames])
    return dict(boundaries=chain,target_segments=locations[0],baseline_segments=locations[1],
                rejected_boundary_count=len(rows)-len(chain),unconfirmed_root_count=len(roots)-len(supported),
                basis='monotone_paired_events' if chain else 'operation_only_no_confirmed_boundaries')
