"""Deterministic follow-up requests justified by measured function changes."""
from collections import defaultdict
from .progressive_facts import validate_call_tree
from .analysis_directions import valid


WAIT_FIELDS=('runnable_time','sleep_time','interrupt_sleep_time','io_cost')



def _call_summaries(record):
    """Index all call paths once instead of revalidating a tree for each finding."""
    if not record or record.get('status')!='available' or not record.get('complete') or len(record.get('raw_facts',[]))!=1:
        return {}
    fields=dict(zip(('running','runnable','sleep','d','io'),('running_time_ms','runnable_time_ms',
        'sleep_time_ms','uninterruptible_sleep_time_ms','io_wait_time_ms')))
    groups=defaultdict(list)
    for thread in validate_call_tree(record['raw_facts'][0])['threads']:
        stack=[(node,()) for node in thread['roots']]
        while stack:
            node,path=stack.pop()
            path=path+(node['canonical_name']['template'],)
            groups[(thread['thread_role'],path)].append((thread['thread_id'],node))
            stack.extend((child,path) for child in node['children'])
    output={}
    for identity,items in groups.items():
        previous={}; overlap=False
        for thread,node in sorted(items,key=lambda item:item[1]['start_time_us']):
            if node['start_time_us']<previous.get(thread,0):
                overlap=True; break
            previous[thread]=node['start_time_us']+node['duration_us']
        if overlap:
            continue
        duration=sum(n['duration_us'] for _,n in items)/1000
        states={state:sum(n[field] for _,n in items) for state,field in fields.items() if all(field in n for _,n in items)}
        exact=len(states)==len(fields) and abs(sum(states.values())-duration)<1e-6
        output[identity]=dict(mean_ms=duration/len(items),states_ms=states,
            wait_ms=sum(v for state,v in states.items() if state!='running') if exact else None)
    return output


def follow_up_functions(problems, reader, data, mode):
    decisions=[]
    requested=set()
    planned=[]
    profiles={}
    for problem in problems:
        for item in problem.get('evidence',[]):
            signature=item.get('signature',[])
            key=item['frame_key']
            if not signature or signature[0]!='call' or key not in data['target_jank_keys']:
                continue
            match=data['matches'].get(key)
            if mode=='difference' and not match: continue
            baseline_key=match['baseline_frame_key'] if match else None
            def measured(side, frame):
                identity=(side,frame)
                if identity not in profiles:
                    profiles[identity]=_call_summaries(reader._cache.get((side,frame,'frame_call_tree')))
                return profiles[identity].get((signature[1],tuple(signature[2])))
            t=measured('target',key)
            b=measured('baseline',baseline_key) if match else None
            if not t or (mode=='difference' and (not b or t['mean_ms']<=b['mean_ms'])): continue
            sleep=t.get('states_ms',{}).get('sleep')
            known_sleep=valid(sleep) and sleep>0 and (mode!='difference' or
                not valid((b or {}).get('states_ms',{}).get('sleep')) or sleep>b['states_ms']['sleep'])
            if t.get('wait_ms') is not None and not known_sleep:
                continue
            prefix='rt_' if signature[1]=='render_thread' else ''
            target=data['target_by_key'][key]
            baseline=data['baseline_by_key'].get(baseline_key,{})
            fields=[prefix+f for f in WAIT_FIELDS if valid(target.get(prefix+f)) and target[prefix+f]>0
                    and (mode!='difference' or (valid(baseline.get(prefix+f)) and target[prefix+f]>baseline[prefix+f]))]
            if known_sleep: fields=['function_sleep_time']
            if not fields or key in requested: continue
            requested.add(key)
            reader._trace(reader._events,'evidence_followup','核查函数增长是否包含等待',
                '已发现单次函数耗时增加，同时该帧等待状态增加；补取原始调度片段，与函数区间求交确认。',
                next_step='按真实时序分离函数区间内执行与等待',frame_key=key,measured_fields=fields)
            entries=[('target',key)]+([('baseline',baseline_key)] if mode=='difference' else [])
            planned.append((key,fields,entries))
    requests=list(dict.fromkeys(entry+("frame_wakeup_tree",) for _,_,entries in planned for entry in entries))
    missing=[request for request in requests if request not in reader._cache]
    if missing and callable(getattr(reader,'_query_many',None)):
        reader._query_many(missing,data)
    for key,fields,entries in planned:
        statuses={}
        for side,k in entries:
            result=reader._cache.get((side,k,'frame_wakeup_tree'))
            if result is None:
                result=reader._query(side,k,'frame_wakeup_tree',data)
            statuses[side]=dict(status=result.get('status'),complete=result.get('complete',False))
        decisions.append(dict(frame_key=key,step='function_wait_overlap',reason='measured_function_or_frame_wait',
                              fields=fields,results=statuses))
    return decisions
