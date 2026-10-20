"""Startup observation selection independent of presentation phase boundaries."""
from bisect import bisect_right
from collections import defaultdict
from .startup_milestones import startup_display_end


def startup_call_observations(row):
    """Accumulate disjoint attributed time into complete observed calls.

    Stage boundaries and scheduler switches never create query boundaries.
    Distinct calls remain distinct; missing complete call evidence stays unassigned.
    """
    if 'slices' not in row or 'start_us' not in row:return None
    end=startup_display_end(row)
    names={t['thread_name']:t['thread_id'] for t in row['execution_tracks']}
    by_path=defaultdict(list)
    for call in row['slices']:
        if not call.get('incomplete') and call['end_us']>row['start_us'] and call['start_us']<end:
            by_path[(call['thread_id'],tuple(call.get('path') or [call['name']]))].append(call)
    index={key:(sorted(calls,key=lambda c:c['start_us'])) for key,calls in by_path.items()}
    starts={key:[c['start_us'] for c in calls] for key,calls in index.items()}
    observations={}
    for span in row.get('time_budget',[]):
        if span['state']=='Unknown':continue
        tid=row['thread_id'] if span['thread_name']=='主线程' else names.get(span['thread_name'])
        path=(tid,tuple(span['path']));calls=index.get(path,[])
        i=bisect_right(starts.get(path,[]),span['start_us'])-1
        if i<0:continue
        call=calls[i]
        if call['end_us']<span['end_us']:continue
        key=(tid,call['id'],call['start_us'],call['end_us'])
        lo,hi=max(row['start_us'],call['start_us']),min(end,call['end_us'])
        amount=(min(hi,span['end_us'])-max(lo,span['start_us']))/1000
        if amount<=0:continue
        value=observations.setdefault(key,dict(thread_name=span['thread_name'],function_name=call['name'],
            path=list(span['path']),count=1,title=call['name'],intervals_us=[[lo,hi]],
            call_id=str(call['id']),states_ms=defaultdict(float),duration_ms=0.))
        value['states_ms'][span['state']]+=amount;value['duration_ms']+=amount
    for value in observations.values():
        value['state']=max(value['states_ms'],key=value['states_ms'].get)
        value['states_ms']=dict(value['states_ms'])
    return sorted(observations.values(),key=lambda c:(-c['duration_ms'],c['intervals_us'][0][0],c['function_name']))


def assign_startup_causes(stages,causes):
    """Attach whole causes to intersecting phases without cutting evidence."""
    for index,cause in enumerate(causes):
        cause['cause_id']='startup-cause-%d'%index
        cause['affected_stages']=[p['stage'] for p in stages if any(b>p['start_us'] and a<p['end_us'] for a,b in cause['intervals_us'])]
    for part in stages:
        part['causes']=[dict(c,stage_overlap_ms=sum(max(0,min(b,part['end_us'])-max(a,part['start_us'])) for a,b in c['intervals_us'])/1000)
                        for c in causes if any(b>part['start_us'] and a<part['end_us'] for a,b in c['intervals_us'])]


def deduplicate_startup_causes(causes):
    """Nested observations explaining the same interval are not additive."""
    result=[]
    for cause in sorted(causes,key=lambda c:c['intervals_us'][0][0]):
        if cause.get('wait_root_causes') and all(h.get('mechanism')=='function_load' for h in cause['wait_root_causes']):
            # Shared load projection already deduplicated and summed executions.
            result.append(dict(cause));continue
        lo,hi=cause['intervals_us'][0]
        match=next((p for p in result if p['title']==cause['title'] and p['thread_name']==cause['thread_name'] and
                    p['intervals_us'][0][0]<hi and lo<p['intervals_us'][0][1]),None)
        if match is None:result.append(dict(cause));continue
        old=match['intervals_us'][0]
        match['intervals_us']=[[min(old[0],lo),max(old[1],hi)]]
        match['duration_ms']=(match['intervals_us'][0][1]-match['intervals_us'][0][0])/1000
        if cause.get('impact_ms',0)>match.get('impact_ms',0):
            match['impact_ms']=cause['impact_ms'];match['wait_root_causes']=cause['wait_root_causes']
        match['count']=max(match['count'],cause['count'])
    return result
