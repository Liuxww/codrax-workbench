"""Bounded chart/text projection of already-investigated chain stages."""
from copy import deepcopy


def chart(chain,details):
    start=chain['start_ns'];tracks={};marked=[];relations=[];truncated=False
    for index,detail in enumerate(details):
        view=(detail.get('trace_evidence') or {}).get('target') or detail['result'].get('frame_trace_window')
        if not view:continue
        offset=(detail['frame']['start_ns']-start)/1e6
        truncated|=bool(view.get('truncated'))
        for track in view.get('tracks') or []:
            key=(track['thread_key'],track['kind']);target=tracks.setdefault(key,dict(track,events=[]))
            for original in track.get('events') or []:
                event=dict(original,start_ms=original['start_ms']+offset,end_ms=original['end_ms']+offset)
                target['events'].append(event)
        for original in view.get('relations') or []:
            relations.append(dict(original,source_ms=original['source_ms']+offset,target_ms=original['target_ms']+offset))
        if index<3:marked.extend(deepcopy(view.get('evidence_events') or []))
    if not tracks:return None
    for track in tracks.values():
        unique={(event['id'],event['start_ms'],event['end_ms']):event for event in track['events']}
        track['events']=sorted(unique.values(),key=lambda event:(event['start_ms'],event.get('depth',0)))
    hops=chain['hops'];visible={str(key[0]) for key in tracks}
    for index,(source,target) in enumerate(zip(hops,hops[1:])):
        a=str(source['thread_id']);b=str(target['thread_id'])
        if a not in visible or b not in visible:continue
        stamp=max(start,int(target['start_ns']))
        label=('相同应用帧号' if index==0 and chain['association']!='transaction_flags' else
               '相同 transactionFlag' if index==0 else
               '时间顺序关联，非Buffer身份' if chain['association']!='transaction_flags' and index in (1,2) else
               '相同 RS vsyncId')
        relations.append(dict(kind='flow',source_thread=a,target_thread=b,source_ms=(stamp-start)/1e6,
            target_ms=(stamp-start)/1e6,label=label,evidence_id='fence-chain:%s:%s'%(chain['composition'].get('id'),index)))
    return dict(title='应用至Fence完整链路',schema_version='1.0',source_kind='fence_chain_facts',
        start_ns=start,end_ns=chain['end_ns'],duration_ms=(chain['end_ns']-start)/1e6,
        tracks=list(tracks.values()),main_thread_key=str(chain['application']['thread_id']),
        relations=relations[:64],relations_truncated=len(relations)>64,evidence_events=marked,
        event_count=sum(len(track['events']) for track in tracks.values()),truncated=truncated,missing_tracks=[])


def causes(details):
    from .legacy_report_adapter import _hypothesis_detail
    output=[];seen=set()
    primary=next((detail['conclusion'] for detail in details if detail['evidence_status']=='supported'),None)
    if primary:seen.add(primary)
    for detail in details:
        if detail['evidence_status']!='supported' or detail['impact_ms']<1 or detail['conclusion'] in seen:continue
        seen.add(detail['conclusion']);frame=detail['frame']
        output.append(dict(root_cause=detail['conclusion'],root_cause_id='fence_stage:'+frame['role'],
            source='fence_chain',supplementary=True,impact_duration_ms=detail['impact_ms'],
            thread_id=frame['thread_id'],start_ns=frame['start_ns'],end_ns=frame['end_ns'],
            evidence='%s；整链影响 %.2f ms（%.1f%%）；%s'%(frame.get('thread_name') or '',detail['impact_ms'],
                detail['chain_impact_ratio']*100,_hypothesis_detail(detail['hypothesis']))))
    return output
