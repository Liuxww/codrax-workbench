"""Bounded direct synchronous Binder dependency evidence.

Wakeups alone do NOT prove ownership of an entire sleep interval. Require a
unique request receive, server reply and caller reply receive, plus measured
caller Sleep/D intervals. Missing/ambiguous links remain unassigned.
"""
from collections import defaultdict
from bisect import bisect_left,bisect_right


def _union(intervals):
    result=[]
    for a,b in sorted(intervals,key=lambda span:(span[0],span[1])):
        if result and a<=result[-1][1]:result[-1][1]=max(b,result[-1][1])
        else:result.append([a,b])
    return result


def critical_dependencies(row,facts,max_threads=3,min_wait_ms=2,minimum_share=.1):
    by_id=defaultdict(list)
    for event in facts.get('binder_events',[]):
        by_id[event['transaction']].append(event)
    transactions=[]
    for entries in by_id.values():
        sent=[e for e in entries if e['event']=='binder_transaction']
        received=[e for e in entries if e['event']=='binder_transaction_received']
        if len(sent)==len(received)==1 and sent[0]['time_us']<=received[0]['time_us']:
            transactions.append((sent[0],received[0]))
    groups=defaultdict(list)
    caller=row.get('thread_id',row.get('process_id'))
    if caller is None:
        raise ValueError('thread_id: required for startup dependency analysis')
    origin,end=row['start_us'],row.get('complete_us') or row['first_frame_us']
    sleeping=[s for s in facts['states'] if s['thread_id']==caller and s['state'] in ('Sleep','Uninterruptible')]
    claimed=set()
    caller_requests=sorted((pair for pair in transactions if pair[0]['thread_id']==caller
                            and pair[0].get('reply')==0),key=lambda p:p[0]['time_us'])
    request_times=[pair[0]['time_us'] for pair in caller_requests]
    server_replies=defaultdict(list)
    for reply,done in transactions:
        if reply.get('reply')==1 and reply.get('dest_thread')==caller and done['thread_id']==caller:
            server_replies[reply['thread_id']].append((reply,done))
    reply_times={}
    for tid,pairs in server_replies.items():
        pairs.sort(key=lambda p:p[0]['time_us'])
        reply_times[tid]=[p[0]['time_us'] for p in pairs]
    for request,receive in caller_requests[bisect_left(request_times,origin):bisect_left(request_times,end)]:
        if request['thread_id']!=caller or request.get('reply')!=0 or request.get('flags',1)&1:
            continue
        if not origin<=request['time_us']<end or receive['thread_id']==caller:
            continue
        server=receive['thread_id']
        if request.get('dest_thread',0) not in (0,server):
            continue
        following=bisect_right(request_times,request['time_us'])
        next_request=min(request_times[following],end+1) if following<len(request_times) else end+1
        times=reply_times.get(server,[])
        replies=server_replies.get(server,[])[bisect_left(times,receive['time_us']):bisect_right(times,end)]
        candidates=[(reply,done) for reply,done in replies if reply.get('reply')==1
                    and reply['thread_id']==server and reply.get('dest_thread')==caller
                    and done['thread_id']==caller and receive['time_us']<=reply['time_us']<=done['time_us']<=end
                    and done['time_us']<next_request]
        if len(candidates)!=1:
            continue
        reply,done=candidates[0]
        if reply['transaction'] in claimed:
            continue
        # Overlapping caller requests would make reply attribution ambiguous.
        if next_request<done['time_us']:
            continue
        intervals=_union([(max(s['start_us'],request['time_us']),min(s['end_us'],done['time_us']))
                          for s in sleeping if min(s['end_us'],done['time_us'])>max(s['start_us'],request['time_us'])])
        if not intervals:
            continue
        claimed.add(reply['transaction'])
        groups[server].append(dict(request_id=request['transaction'],reply_id=reply['transaction'],
            start_us=request['time_us'],end_us=done['time_us'],service_start_us=receive['time_us'],
            service_end_us=reply['time_us'],blocking_intervals_us=intervals))
    names=facts.get('thread_names',{})
    results=[]
    for tid,relations in groups.items():
        intervals=_union([v for r in relations for v in r['blocking_intervals_us']])
        results.append(dict(thread_id=tid,thread_name=names.get(tid,names.get(str(tid),str(tid))),
            blocked_thread_id=caller,blocking_ms=sum(b-a for a,b in intervals)/1000,
            blocking_intervals_us=intervals,relations=relations,evidence_kind='synchronous_binder'))
    total_wait=sum(b-a for a,b in _union([(max(origin,s['start_us']),min(end,s['end_us']))
                   for s in sleeping if min(end,s['end_us'])>max(origin,s['start_us'])]))/1000
    threshold=max(min_wait_ms,total_wait*minimum_share)
    results.sort(key=lambda r:(-r['blocking_ms'],r['thread_id']))
    selected=[r for r in results if r['blocking_ms']>=threshold][:max_threads]
    return selected,dict(total_main_wait_ms=total_wait,identified_threads=len(results),
                        displayed_threads=len(selected),min_wait_ms=threshold,max_threads=max_threads)
