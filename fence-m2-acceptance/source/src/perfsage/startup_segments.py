"""Disjoint execution segments from observed calls, not provider milestones.

Each thread is independent. The deepest active, complete slice labels a segment;
uncovered time stays explicitly unlocated, never inferred to be CPU/IO waiting.
"""
import heapq


def execution_segments(row):
    origin, end = row['start_us'], row['evidence_end_us']
    tracks = {}
    for s in row['slices']:
        tracks.setdefault((s.get('thread_role','other'),s['thread_id'],s.get('thread_name','')),[]).append(s)
    if not tracks:
        tracks[('main',row['process_id'],row['application_name'])]=[]
    for dep in row.get('critical_dependencies',[]):
        tracks.setdefault(('dependency',dep['thread_id'],dep['thread_name']),[])
    result = []
    priorities={'main':0,'render':1,'dependency':2,'other':3}
    weights={d['thread_id']:d['blocking_ms'] for d in row.get('critical_dependencies',[])}
    for (role,tid,name), slices in sorted(tracks.items(),key=lambda pair:(priorities.get(pair[0][0],3),-weights.get(pair[0][1],0),pair[0][1])):
        events = {origin:[],end:[]}
        for i,s in enumerate(slices):
            lo,hi = max(origin,s['start_us']),min(end,s['end_us'])
            if s.get('incomplete') or hi<=lo:
                continue
            events.setdefault(lo,[]).append((True,i))
            events.setdefault(hi,[]).append((False,i))
        active, heap, segments = set(), [], []
        times=sorted(events)
        for index,left in enumerate(times[:-1]):
            for add,i in events[left]:
                if add:
                    active.add(i)
                    heapq.heappush(heap,(-slices[i].get('depth',0),-slices[i]['start_us'],i))
                else:
                    active.discard(i)
            while heap and heap[0][2] not in active:
                heapq.heappop(heap)
            source=slices[heap[0][2]] if heap else None
            key=tuple(source.get('path',[source['name']])) if source else ()
            right=times[index+1]
            if segments and tuple(segments[-1]['path'])==key:
                segments[-1]['end_us']=right
                if source and source['id'] not in segments[-1]['slice_ids']:
                    segments[-1]['slice_ids'].append(source['id'])
            else:
                segments.append(dict(start_us=left,end_us=right,name=source['name'] if source else '未定位片段',
                    path=list(key),slice_ids=[source['id']] if source else [],observed=source is not None))
        result.append(dict(thread_id=tid,thread_name=name,thread_role=role,segments=segments))
    return result
