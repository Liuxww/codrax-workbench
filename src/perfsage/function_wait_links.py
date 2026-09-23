"""Associate function Sleep with measured dependency intervals, using a sweep join.

Each frame tree is parsed once. Temporal joins cost O((N+Q) log(N+Q)+K),
where K is the number of actual overlaps. No frame-wide state prorating.
"""
from collections import defaultdict
import logging
from .progressive_facts import validate_call_tree, validate_wakeup_tree
from .wait_change import _node_state_profile, analyze_dependency_states
from .analysis_directions import valid


def overlap_pairs(left, right):
    """Half-open intervals (start,end,payload); emit only actual overlap pairs."""
    events=[]
    for side,rows in enumerate((left,right)):
        for i,(a,b,value) in enumerate(rows):
            if b>a:
                events.extend(((a,1,side,i,value),(b,0,side,i,value)))
    active=[{},{}]
    for _,start,side,i,value in sorted(events,key=lambda e:e[:4]):
        if not start:
            active[side].pop(i,None)
        else:
            for other in active[1-side].values():
                yield (value,other) if side==0 else (other,value)
            active[side][i]=value


def clipped_profile(node, low, high):
    """Keep exact totals only for fully included intervals; never prorate them."""
    a=max(low,node['dependency_start_time_us'])
    b=min(high,node['dependency_end_time_us'])
    if b<=a:
        return None
    children=[p for child in node['children'] for p in [clipped_profile(child,a,b)] if p]
    sliced=dict(node,children=[],dependency_start_time_us=a,dependency_end_time_us=b)
    if a!=node['dependency_start_time_us'] or b!=node['dependency_end_time_us']:
        sliced['scheduler_totals_us']={}
    profile=_node_state_profile(sliced)
    profile['children']=children
    profile['interval_clipped']=a!=node['dependency_start_time_us'] or b!=node['dependency_end_time_us']
    return profile


def resolve_function_waits(findings, reader, data):
    calls=defaultdict(list)
    requests=defaultdict(list)
    for fi,p in enumerate(findings):
        p.pop('function_wait_evidence',None)
        for e in p.get('evidence',[]):
            sig=e.get('signature') or []
            if not sig or sig[0]!='call':
                continue
            key=e['frame_key']
            calls[('target',key)].append((fi,sig))
            baseline=(data.get('matches',{}).get(key) or {}).get('baseline_frame_key')
            if baseline:
                calls[('baseline',baseline)].append((fi,sig))
            else:
                comparison=p.get('operation_comparison') or {}
                for part in comparison.get('parts',[comparison]):
                    for baseline in part.get('baseline_sample_keys',[]):
                        calls[('baseline',baseline)].append((fi,sig))
        # Interval extraction stores the actual function instances, not just means.
        for item in p.get('function_wait_intervals',[]):
            side=item['side']
            for key in item['frame_keys']:
                if key in data.get(side+'_by_key',{}):
                    requests[(side,key)].append(dict(item,finding_index=fi,frame_key=key))
    parsed_calls=0
    for (side,key),members in calls.items():
        record=reader._cache.get((side,key,'frame_call_tree')) or {}
        if record.get('status')!='available' or not record.get('complete') or len(record.get('raw_facts',[]))!=1:
            continue
        index=defaultdict(list)
        tree=validate_call_tree(record['raw_facts'][0]); parsed_calls+=1
        for thread in tree['threads']:
            stack=[(node,()) for node in thread['roots']]
            while stack:
                node,path=stack.pop()
                path=path+(node['canonical_name']['template'],)
                stack.extend((child,path) for child in node['children'])
                if valid(node.get('sleep_time_ms')) and node['sleep_time_ms']>0:
                    index[(thread['thread_role'],path)].append(dict(side=side,frame_key=key,
                        thread_id=thread['thread_id'],function_name=node['event_name'],
                        start_time_us=node['start_time_us'],end_time_us=node['start_time_us']+node['duration_us'],
                        sleep_time_ms=node['sleep_time_ms']))
        for fi,sig in members:
            requests[(side,key)].extend(dict(item,finding_index=fi) for item in index[(sig[1],tuple(sig[2]))])
    requests={key:items for key,items in requests.items() if items}
    identities=[(side,key,'frame_wakeup_tree') for side,key in requests]
    missing=[identity for identity in identities if identity not in reader._cache]
    if missing:
        if callable(getattr(reader,'_query_many',None)):
            reader._query_many(missing,data)
        else:
            for side,key,fact in missing:
                reader._query(side,key,fact,data)
    observations={(o.get('side'),o.get('frame_key')):o for o in data.get('system_observations',[])}
    audit=dict(candidate_frames=len(requests),requested_frames=len(missing),parsed_call_trees=parsed_calls,
               parsed_wakeup_trees=0,matched_intervals=0,unresolved_intervals=0)
    for (side,key),items in requests.items():
        record=reader._cache.get((side,key,'frame_wakeup_tree')) or {}
        unique={}
        for item in items:
            identity=(str(item.get('thread_id')),item['start_time_us'],item['end_time_us'],item['function_name'])
            if identity not in unique:
                unique[identity]=dict(item,owners=set())
            unique[identity]['owners'].add(item['finding_index'])
        nodes=defaultdict(list)
        ready=record.get('complete') and (record.get('status')=='empty' or
            record.get('status')=='available' and len(record.get('raw_facts',[]))==1)
        if ready and record.get('status')=='available' and len(record.get('raw_facts',[]))==1:
            tree=validate_wakeup_tree(record['raw_facts'][0]); audit['parsed_wakeup_trees']+=1
            stack=list(tree['roots'])
            while stack:
                parent=stack.pop()
                for node in parent['children']:
                    stack.append(node)
                    nodes[str(parent['thread_id'])].append((node['dependency_start_time_us'],node['dependency_end_time_us'],node))
        functions=defaultdict(list)
        for identity,item in unique.items():
            functions[identity[0]].append((item['start_time_us'],item['end_time_us'],identity))
        matches=defaultdict(list)
        for thread,intervals in functions.items():
            for identity,node in overlap_pairs(intervals,nodes[thread]):
                matches[identity].append(node)
        profile_cache={}
        for identity,item in sorted(unique.items(),key=lambda entry:(entry[0][1],entry[0][2],entry[0][0],entry[0][3])):
            profiles=[]
            for node in matches[identity]:
                cache_key=(node['node_id'],max(item['start_time_us'],node['dependency_start_time_us']),
                           min(item['end_time_us'],node['dependency_end_time_us']))
                if cache_key not in profile_cache:
                    profile_cache[cache_key]=clipped_profile(node,item['start_time_us'],item['end_time_us'])
                profiles.append(profile_cache[cache_key])
            analysis=analyze_dependency_states(profiles,observations.get((side,key),{'values':[]}),
                path=[item['function_name']]) if profiles else []
            # Keep each displayed state node shallow; descendants already have their own rows.
            analysis=[dict(entry,node={k:v for k,v in entry['node'].items() if k!='children'}) for entry in analysis]
            status='dependency_overlap' if profiles else 'no_overlapping_dependency' if ready else 'wakeup_unavailable'
            audit['matched_intervals' if profiles else 'unresolved_intervals']+=1
            result=dict(side=side,frame_key=key,function_name=item['function_name'],thread_id=item.get('thread_id'),
                start_time_us=item['start_time_us'],end_time_us=item['end_time_us'],sleep_time_ms=item['sleep_time_ms'],
                status=status,causal_claim=False,basis='same_thread_function_dependency_interval_overlap',
                dependency_threads=sorted({p['thread_name'] for p in profiles}),
                wait_explanation=dict(code='function_sleep_dependencies',state_analysis=analysis))
            for fi in item['owners']:
                findings[fi].setdefault('function_wait_evidence',[]).append(result)
    for finding in findings:
        target=[r for r in finding.get('function_wait_evidence',[]) if r['side']=='target']
        if not target:
            continue
        names=sorted({name for r in target for name in r['dependency_threads']})
        if names:
            finding['action']=(finding.get('action') or '')+' 函数调用区间已关联依赖线程：'+ '、'.join(names)+'；按下方逐层状态证据继续定位，区间重叠不等于已解释全部新增Sleep。'
        else:
            finding['action']=(finding.get('action') or '')+' 当前唤醒树未提供可关联的阻塞方，保留待定位，不能据此判定没有阻塞。'
    logging.getLogger('perfsage.pipeline').info('stage=function_wait_resolution status=completed audit=%s',audit)
    return findings,audit
