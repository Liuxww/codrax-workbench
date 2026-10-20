"""Display native window scope and content proofs; never infer a flow."""
from copy import deepcopy


def project_window_preview(row,current):
    decision=row.get('frame_decision') or {}
    paths=list(decision.get('observed_content_paths') or decision.get('content_paths') or [])
    for path in decision.get('request_vsync_paths') or []:
        selected=decision.get('representative') or {}
        if decision.get('kind')!='long_frame' or all((path.get('application_frame') or {}).get(k)==selected.get(k)
                for k in ('thread_id','start_ns','end_ns')):
            paths.append(path)
    proofs=[]
    # Native scope selection owns these two boundaries; display them even when
    # neither belongs to the selected application's root-cause query.
    for marker in decision.get('fence_markers') or []:
        if marker.get('boundary_role') and all(marker.get(k) is not None for k in ('thread_id','start_ns','end_ns')):
            proofs.append(({},'present_fence_wait' if marker.get('thread_role')=='present' else 'composition',marker))
    for path in paths:
        for role in ('task','producer','flush','acquire','acquire_queue','composition','commit','present_fence','render','request'):
            proof=path.get(role)
            if isinstance(proof,dict) and all(proof.get(k) is not None for k in ('thread_id','start_ns','end_ns')):
                proofs.append((path,role,proof))
        if path.get('association')=='renderthread_ipc_request_next_vsync':
            for edge in path.get('edges') or []:
                for role,tid,time in (('ipc_send',edge['sender_tid'],edge['send_ns']),
                                      ('ipc_receive',edge['receiver_tid'],edge['receive_ns'])):
                    proofs.append((path,role,dict(thread_id=tid,start_ns=time,end_ns=time,
                        name='调度唤醒' if edge['kind']=='observed_wakeup' else 'IPC 发送' if role=='ipc_send' else 'IPC 接收')))
    resolution=decision.get('pipeline_stage_resolution') or {}
    wait=resolution.get('present_fence_wait')
    if isinstance(wait,dict) and all(wait.get(k) is not None for k in ('thread_id','start_ns','end_ns')):
        proofs.append(({},'present_fence_wait',wait))
    if not current and not proofs:return None
    view=deepcopy(current) if current else dict(tracks=[],relations=[],evidence_events=[],schema_version='1.0',
        main_thread_key='',source_kind='native_content_observation',title='已观测的内容提交片段')
    window=row['window'];analysis=decision.get('analysis_frame_range') or {}
    starts=[int(round(window['start_ms']*1e6))];ends=[int(round(window['end_ms']*1e6))]
    if current:starts.append(current['start_ns']);ends.append(current['end_ns'])
    starts.extend(proof['start_ns'] for _,_,proof in proofs);ends.extend(proof['end_ns'] for _,_,proof in proofs)
    if analysis:starts.append(analysis['start_ns']);ends.append(analysis['end_ns'])
    start=min(starts);end=max(ends);old_start=view.get('start_ns',start);offset=(old_start-start)/1e6
    for track in view['tracks']:
        for event in track.get('events') or []:
            event['start_ms']+=offset;event['end_ms']+=offset
    for relation in view.get('relations') or []:
        relation['source_ms']+=offset;relation['target_ms']+=offset
    for mark in view.get('milestones') or []:mark['time_ms']+=offset
    for mark in view.get('evidence_events') or []:
        for span in mark.get('ranges') or []:
            span['start_ms']+=offset;span['end_ms']+=offset
    for mark in view.get('selection_events') or []:
        for span in mark.get('ranges') or []:
            span['start_ms']+=offset;span['end_ms']+=offset
    tracks={(str(t['thread_key']),t['kind']):t for t in view['tracks']}
    for path,role,proof in proofs:
        tid=str(proof['thread_id']);key=(tid,'slice')
        name=proof.get('thread_name') or (path.get('thread_name') if proof['thread_id']==path.get('producer_tid') else None)
        present_role=role in ('present_fence','present_fence_wait')
        track=tracks.setdefault(key,dict(thread_key=tid,thread_id=proof['thread_id'],kind='slice',
            thread_name=name or ('Present Fence · TID '+tid if present_role else 'TID '+tid),
            thread_role='present' if present_role else 'content_producer' if name else 'content_dependency',events=[]))
        if present_role:track['thread_role']='present'
        identity='content:%s:%s:%s:%s'%(tid,proof['start_ns'],proof.get('source_line',''),role)
        if not any(e['id']==identity for e in track['events']):
            boundary_label={'start':'起点边界 Fence','end':'终点边界 Fence','start_end':'起终点边界 Fence',
                'start_composition':'起点边界 CompThread 帧','end_composition':'终点边界 CompThread 帧','start_end_composition':'起终点边界 CompThread 帧'}.get(proof.get('boundary_role'))
            name=(boundary_label+' · ' if boundary_label else '')+(proof.get('name') or role)
            track['events'].append(dict(id=identity,name=name,
                start_ms=(proof['start_ns']-start)/1e6,end_ms=(proof['end_ns']-start)/1e6,
                duration_ms=(proof['end_ns']-proof['start_ns'])/1e6,depth=0,
                parent_event_id=None,clipped=False,open_end=False,content_role=role,
                presentation_claim=False,source_line=proof.get('source_line'),boundary_role=proof.get('boundary_role')))
    # Only the native association gate authorizes these arrows. Independent
    # observations have no edge to the UI thread merely by sharing a process.
    for path in paths:
        if path.get('association')=='renderthread_ipc_request_next_vsync':
            for edge in path.get('edges') or []:
                relation=dict(kind='flow',source_thread=str(edge['sender_tid']),target_thread=str(edge['receiver_tid']),
                    source_ms=(edge['send_ns']-start)/1e6,target_ms=(edge['receive_ns']-start)/1e6,
                    label='已观测唤醒' if edge['kind']=='observed_wakeup' else '已匹配 IPC 请求',
                    evidence_id='request-vsync:%s:%s:%s'%(edge['sender_tid'],edge['receiver_tid'],edge['send_ns']))
                if relation not in view['relations']:view['relations'].append(relation)
                selected_relations=view.setdefault('selection_relations',[])
                if relation['evidence_id'] not in selected_relations:selected_relations.append(relation['evidence_id'])
        if path.get('association')!='binder_queue_sequence_cycle_batch':continue
        chain=[path.get(role) for role in ('producer','flush','acquire','commit','present_fence')]
        chain=[p for p in chain if isinstance(p,dict) and all(p.get(k) is not None for k in ('thread_id','start_ns','end_ns'))]
        for source,target in zip(chain,chain[1:]):
            if source['thread_id']==target['thread_id']:continue
            relation=dict(kind='flow',source_thread=str(source['thread_id']),target_thread=str(target['thread_id']),
                source_ms=(source['end_ns']-start)/1e6,target_ms=(target['start_ns']-start)/1e6,
                label='原生 queue／sequence／周期与合成批次关联（非逐 Buffer 送显证明）',
                evidence_id='content-link:%s:%s:%s'%(source['thread_id'],source['start_ns'],target['start_ns']))
            if relation not in view['relations']:view['relations'].append(relation)
            selected_relations=view.setdefault('selection_relations',[])
            if relation['evidence_id'] not in selected_relations:
                selected_relations.append(relation['evidence_id'])
    view['tracks']=list(tracks.values())
    # These are display context already selected by the native frame/producer
    # contracts. Keep it distinct from conclusion evidence and causal arrows.
    selected=view.setdefault('selection_events',[])
    selected_ids={str(mark['id']) for mark in selected}
    pipeline_roles={'main','render','composition','aosp_composition','application',
                    'render_thread','rs_main','rs_render','rs_composition','present'}
    for track in view['tracks']:
        if track['kind']!='slice':continue
        for event in track.get('events') or []:
            role=event.get('content_role') or track.get('thread_role')
            contextual=bool(event.get('content_role')) or (role in pipeline_roles and
                event.get('depth',0)==0 and not event.get('parent_event_id'))
            if contextual and str(event['id']) not in selected_ids:
                selected.append(dict(id=event['id'],purpose='pipeline_context',role=role,
                    label='已观测流水线片段（非根因证明）'))
                selected_ids.add(str(event['id']))
    present=any(role in ('present_fence','present_fence_wait') for _,role,_ in proofs)
    composition=any(stage.get('role')=='composition' for stage in decision.get('pipeline_stages') or []) or any(
                    role in ('composition','commit') for _,role,_ in proofs) or any((detail.get('result') or {}).get('frame_composition_scopes') or
                    detail.get('frame_composition_scopes') for detail in row.get('details') or [])
    gaps=[]
    if not composition:gaps.append('CompThread：未保存可关联的线程片段，不据此认定未执行。')
    if not present and (decision.get('content_link_diagnostics') or {}).get('reason')=='present_fence_wait_not_observed_in_window':
        gaps.append('Present Fence：观测区间未记录等待点，不补画推测区间。')
    view['pipeline_gaps']=gaps
    for track in view['tracks']:track['events'].sort(key=lambda e:(e['start_ms'],e.get('depth',0)))
    regions=[dict(label='观测区间',start_ms=window['start_ms']-start/1e6,end_ms=window['end_ms']-start/1e6)]
    fence_boundary=decision.get('fence_boundary') or {}
    if fence_boundary.get('start_ns') is not None and fence_boundary.get('end_ns') is not None:
        regions.append(dict(label='Fence 对齐范围',start_ms=(fence_boundary['start_ns']-start)/1e6,
            end_ms=(fence_boundary['end_ns']-start)/1e6))
        view['selection_note']='边界 Fence / CompThread 仅供对照；调查范围限于阈值选中应用帧及其匹配线程帧。阈值 %.3f ms。'%((decision.get('threshold_ns') or 0)/1e6)
    if analysis:regions.append(dict(label='实际分析帧范围',start_ms=(analysis['start_ns']-start)/1e6,
        end_ms=(analysis['end_ns']-start)/1e6))
    # Reuse the original renderer's boundary markers; interval_regions alone
    # is descriptive metadata and must not be mistaken for a rendered range.
    milestones=view.setdefault('milestones',[])
    for region in regions:
        for boundary in ('start_ms','end_ms'):
            absolute=start/1e6+region[boundary]
            milestones.append(dict(time_ms=region[boundary],label='%s%s %.3f ms'%(
                region['label'],'起点' if boundary=='start_ms' else '终点',absolute)))
    view.update(start_ns=start,end_ns=end,duration_ms=(end-start)/1e6,interval_regions=regions,
        focus=dict(start_ms=regions[0]['start_ms'],end_ms=regions[0]['end_ms']),
        thread_order=list(dict.fromkeys(str(t['thread_key']) for t in view['tracks'])),
        event_count=sum(len(t['events']) for t in view['tracks']))
    return view
