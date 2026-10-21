"""Bounded chart/text projection of already-investigated chain stages."""
from copy import deepcopy
from .native_preview_projection import (merge_preview_selections,selection_source_matches,
    enforce_preview_selection)


def chart(chain,details):
    start=min([chain['start_ns']]+[detail['frame']['start_ns'] for detail in details]);end=max([chain['end_ns']]+[detail['frame']['end_ns'] for detail in details]);tracks={};marked=[];relations=[];truncated=False
    source_views=[(detail.get('trace_evidence') or {}).get('target') or detail['result'].get('frame_trace_window') for detail in details]
    selection=merge_preview_selections(*source_views)
    overview=set()
    for detail in details:
        if detail.get('chart_only'):
            view=(detail.get('trace_evidence') or {}).get('target') or detail['result'].get('frame_trace_window') or {}
            if selection_source_matches(view,selection):
                overview.update((track['thread_key'],track['kind']) for track in view.get('tracks') or [])
    for index,detail in enumerate(details):
        view=(detail.get('trace_evidence') or {}).get('target') or detail['result'].get('frame_trace_window')
        if not view or not selection_source_matches(view,selection):continue
        offset=(detail['frame']['start_ns']-start)/1e6
        truncated|=bool(view.get('truncated'))
        for track in view.get('tracks') or []:
            key=(track['thread_key'],track['kind'])
            if key in overview and not detail.get('chart_only'):continue
            target=tracks.setdefault(key,dict(track,events=[],view_scope='window_overview' if detail.get('chart_only') else 'stage'))
            for original in track.get('events') or []:
                event=dict(original,start_ms=original['start_ms']+offset,end_ms=original['end_ms']+offset)
                target['events'].append(event)
        for original in view.get('relations') or []:
            relations.append(dict(original,source_ms=original['source_ms']+offset,target_ms=original['target_ms']+offset))
        if index<3 and not overview:
            for marker in deepcopy(view.get('evidence_events') or []):
                for span in marker.get('ranges') or []:
                    span['start_ms']+=offset;span['end_ms']+=offset
                marked.append(marker)
    if not tracks:return None
    for track in tracks.values():
        unique={(event['id'],event['start_ms'],event['end_ms']):event for event in track['events']}
        track['events']=sorted(unique.values(),key=lambda event:(event['start_ms'],event.get('depth',0)))
    hops=chain['hops']+([chain['fence']] if chain['fence']['thread_id']!=chain['composition']['thread_id'] else [])
    visible={str(key[0]) for key in tracks}
    for index,(source,target) in enumerate(zip(hops,hops[1:])):
        a=str(source['thread_id']);b=str(target['thread_id'])
        if a not in visible or b not in visible:continue
        stamp=max(start,int(target['start_ns']))
        label=('相同Fence标识（等待返回上界）' if target is chain['fence'] else
               '相同应用帧号' if index==0 and chain['association']!='transaction_flags' else
               '相同 transactionFlag' if index==0 else
               '时间顺序关联，非Buffer身份' if chain['association']!='transaction_flags' and index in (1,2) else
               '相同 RS vsyncId')
        relations.append(dict(kind='flow',source_thread=a,target_thread=b,source_ms=(stamp-start)/1e6,
            target_ms=(stamp-start)/1e6,label=label,evidence_id='fence-chain:%s:%s'%(chain['composition'].get('id'),index)))
    ordered=_ordered_tracks(tracks.values(),chain)
    result=dict(title='应用至Fence完整链路',schema_version='1.0',source_kind='fence_chain_facts',
        start_ns=start,end_ns=end,duration_ms=(end-start)/1e6,
        tracks=ordered,thread_order=list(dict.fromkeys(str(track['thread_key']) for track in ordered)),
        main_thread_key=str(chain['application']['thread_id']),
        relations=relations[:64],relations_truncated=len(relations)>64,evidence_events=marked,
        event_count=sum(len(track['events']) for track in tracks.values()),truncated=truncated,missing_tracks=[])
    if selection is not None:result['preview_selection']=selection
    return enforce_preview_selection(result)


def causes(details):
    from .legacy_report_adapter import _hypothesis_detail
    output=[];seen=set()
    primary=next((detail['conclusion'] for detail in details if detail['evidence_status']=='supported'),None)
    if primary:seen.add(primary)
    for detail in details:
        if detail['evidence_status']!='supported' or detail['impact_ms']<1 or detail['conclusion'] in seen:continue
        seen.add(detail['conclusion']);frame=detail['frame']
        output.append(dict(root_cause=detail['conclusion'],root_cause_id='fence_stage:'+frame['role'],
            state_hypothesis=detail['hypothesis'],
            source='fence_chain',supplementary=True,impact_duration_ms=detail['impact_ms'],
            thread_id=frame['thread_id'],start_ns=frame['start_ns'],end_ns=frame['end_ns'],
            evidence='%s；整链影响 %.2f ms（%.1f%%）；%s'%(frame.get('thread_name') or '',detail['impact_ms'],
                detail['chain_impact_ratio']*100,_hypothesis_detail(detail['hypothesis']))))
    return output


def _ordered_tracks(tracks,chain):
    # Presentation order is independent of root ranking and dictionary order.
    order={}
    for value in chain if isinstance(chain,list) else [chain]:
        roles=([0,3,4,5] if value['association']=='transaction_flags' else
            [0,1,2,5] if value['association']=='comp_aosp_presentation_order_exact_frame_id' else [0,1,2,3,4,5])
        order.update((str(row['thread_id']),role) for row,role in zip(value['hops'],roles))
        if value['fence']['thread_id']!=value['composition']['thread_id']:order[str(value['fence']['thread_id'])]=6
    return sorted(tracks,key=lambda row:(order.get(str(row['thread_key']),99),str(row['thread_key']),row['kind']))


def window_chart(chains,details):
    grouped={}
    for item in details:grouped.setdefault(item['frame']['chain_index'],[]).append(item)
    if not chains:
        role_rank={'application':0,'render_thread':1,'aosp_composition':2,'rs_main':3,'rs_render':4,'rs_composition':5,'present':6}
        views=[]
        ranks={}
        for item in details:
            view=(item.get('trace_evidence') or {}).get('target') or item['result'].get('frame_trace_window')
            if not view:continue
            views.append(dict(view,start_ns=item['frame']['start_ns'],end_ns=item['frame']['end_ns'],relations=view.get('relations') or []))
            ranks[str(item['frame']['thread_id'])]=role_rank.get(item['frame'].get('role'),99)
    else:
        views=[chart(chain,grouped.get(chain['application']['chain_index'],[])) for chain in chains]
    views=[view for view in views if view]
    if not views:return None
    selection=merge_preview_selections(*views)
    views=[view for view in views if selection_source_matches(view,selection)]
    if not views:return None
    start=min(view['start_ns'] for view in views);end=max(view['end_ns'] for view in views);tracks={};relations=[]
    for view in views:
        offset=(view['start_ns']-start)/1e6
        for track in view['tracks']:
            key=(track['thread_key'],track['kind'])
            if key in tracks and tracks[key].get('view_scope')=='window_overview' and track.get('view_scope')!='window_overview':continue
            if track.get('view_scope')=='window_overview' and (key not in tracks or tracks[key].get('view_scope')!='window_overview'):
                tracks[key]=dict(track,events=[])
            target=tracks.setdefault(key,dict(track,events=[]))
            target['events'].extend(dict(event,start_ms=event['start_ms']+offset,end_ms=event['end_ms']+offset) for event in track['events'])
        relations.extend(dict(rel,source_ms=rel['source_ms']+offset,target_ms=rel['target_ms']+offset) for rel in view['relations'])
    for track in tracks.values():
        track['events']=sorted({(e['id'],e['start_ms'],e['end_ms']):e for e in track['events']}.values(),key=lambda e:e['start_ms'])
    result=dict(views[0],start_ns=start,end_ns=end,duration_ms=(end-start)/1e6,
        tracks=_ordered_tracks(tracks.values(),chains),relations=relations[:64],
        relations_truncated=len(relations)>64,event_count=sum(len(t['events']) for t in tracks.values()),
        truncated=any(view.get('truncated') for view in views))
    if not chains:
        result.update(main_thread_key='',source_kind='fence_chain_facts',schema_version='1.0',title='未完整关联的呈现链路')
        result['tracks'].sort(key=lambda track:ranks.get(str(track['thread_key']),99))
    result['thread_order']=list(dict.fromkeys(str(track['thread_key']) for track in result['tracks']))
    if selection is not None:result['preview_selection']=selection
    return enforce_preview_selection(result)
