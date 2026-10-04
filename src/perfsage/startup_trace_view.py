"""Adapt startup evidence to the existing frame Perfetto viewer, without reparsing.

Wakeup sources select context threads, not owners of the entire wait. Explicit
monitor owner names select threads only when the Trace name match is unique.
"""
import re
import mmap
from pathlib import Path
from collections import defaultdict
from .local_trace import build_trace_window
from .trace_pipeline_vnext import wakeup_graph
from .startup_dependencies import _union
from .startup_milestones import response_observed


def _layout_slices(events):
    """Keep recorded intervals, but never draw crossing events as children.

    Async markers can overlap synchronous stacks. Give them an independent
    lane instead of inventing a parent or changing their recorded duration.
    """
    threads=defaultdict(list)
    for event in events:
        if event['kind']=='slice':threads[event['thread_key']].append(event)
    for rows in threads.values():
        ordered=sorted(rows,key=lambda e:(e['ts_us'],-e['dur_us'],str(e['id'])))
        by_id={str(e['id']):e for e in rows}
        occupied=[]
        placed=set()
        for event in ordered:
            parent=by_id.get(str(event.get('parent_event_id')))
            valid=(parent is not None and str(parent['id']) in placed and
                   parent['ts_us']<=event['ts_us'] and
                   event['ts_us']+event['dur_us']<=parent['ts_us']+parent['dur_us'])
            if not valid:event['parent_event_id']=None
            lane=parent['depth']+1 if valid else 0
            while lane<len(occupied) and occupied[lane]>event['ts_us']:lane+=1
            while len(occupied)<=lane:occupied.append(float('-inf'))
            occupied[lane]=event['ts_us']+event['dur_us']
            event['depth']=lane
            placed.add(str(event['id']))
    return events


def _first_context_frames(row,slices,desktop_ids,rs_ids,start,end):
    """Bound context to first desktop drawing and explicitly owned RS work.

    PID/node ownership selects composition work, not a timestamp-inferred
    PresentFence. Unassigned fences are deliberately omitted.
    """
    desktop_frames=[]
    for tid in desktop_ids:
        roots=sorted((s for s in slices if s['thread_id']==tid and
                      start<=s['start_us']<end and
                      re.search(r'ReceiveVsync|Choreographer[#.]doFrame|\bdrawFrame\b',s['name'],re.I)),
                     key=lambda s:s['start_us'])
        if roots:desktop_frames.append(roots[0])
    rs_frames=[]
    selections=[]
    linked_roles=set()
    for role,link in (row.get('presentation_links') or {}).items():
        if not link:continue
        linked_roles.add(role)
        rs_frames.extend(link[key] for key in ('render','commit','wait'))
        selections.append(dict(role=role,event_id=str(link['render']['id']),
            owner_pid=link['process_id'],evidence_id=str(link['draw']['id']),
            presentation_confirmed=True,vsync_id=link['vsync_id'],
            fence_serial=link['fence_serial'],timestamp_source=link['timestamp_source']))
    main=row['thread_id']
    app_anchor=row.get('first_frame_us')
    # A WindowScene bearing an app's name can still be a desktop-owned splash
    # surface. Require the actual PID, never a name-only association.
    owners=[('desktop',tid,frame['end_us']) for frame in desktop_frames
            for tid in [frame['thread_id']]]
    if app_anchor is not None:owners.append(('application',main,app_anchor))
    for role,pid,anchor in owners:
        if role in linked_roles:continue
        markers=sorted((s for s in slices if s['thread_id'] in rs_ids and
                        anchor<=s['start_us']<end and
                        re.search(r'\bpid\s*[\[=:]\s*'+str(pid)+r'\b',s['name'])),
                       key=lambda s:s['start_us'])
        if not markers:continue
        marker=markers[0]
        roots=[s for s in slices if s['thread_id']==marker['thread_id'] and
               s['start_us']<=marker['start_us'] and s['end_us']>=marker['end_us'] and
               re.search(r'ReceiveVsync|DoComposition|RenderFrame',s['name'],re.I)]
        root=max(roots,key=lambda s:s['end_us']-s['start_us']) if roots else marker
        rs_frames.append(root)
        selections.append(dict(role=role,event_id=str(root['id']),owner_pid=pid,
                               evidence_id=str(marker['id']),presentation_confirmed=False))
        node=re.search(r'nodeId\[(\d+)\]',marker['name'])
        if node:
            draws=sorted((s for s in slices if s['thread_id'] in rs_ids and
                          marker['start_us']<=s['start_us']<end and
                          node[1] in s['name'] and 'OnDraw' in s['name']),key=lambda s:s['start_us'])
            if draws:
                draw=draws[0]
                roots=[s for s in slices if s['thread_id']==draw['thread_id'] and
                       s['start_us']<=draw['start_us'] and s['end_us']>=draw['end_us'] and
                       re.search(r'RenderFrame|DoComposition',s['name'],re.I)]
                rs_frames.append(max(roots,key=lambda s:s['end_us']-s['start_us']) if roots else draw)
    return desktop_frames,rs_frames,selections


def _context_threads(row,facts,start,end):
    """Display observed launcher/RS context without inferring buffer ownership."""
    names=facts.get('thread_names') or {}
    pids=facts.get('thread_process_ids') or {}
    app=row.get('application_name','')
    active=[s for s in facts['slices'] if s['start_us']<end and s['end_us']>start]
    icons=[s for s in active if 'startSceneFromIcon' in s['name'] and
           'bundleName:'+app in s['name']]
    launcher_pids={pids.get(s['thread_id'],s['thread_id']) for s in icons}
    desktop=set()
    rs=set()
    for s in active:
        tid=s['thread_id'];name=str(names.get(tid,names.get(str(tid),s.get('thread_name',''))))
        if (pids.get(tid,tid) in launcher_pids or re.search(r'SceneBoard|launcher',name,re.I)) and re.search(
                r'DispatchTouchEvent|ACTION_UP|publishMotionEvent|startSceneFromIcon|StartUIAbility|doFrame|ReceiveVsync|SwapBuffers|MarshRSTransactionData',s['name'],re.I):
            desktop.add(tid)
        if re.search(r'render_service|RenderService|RSMainThread|RSUniRender|PresentFence|SurfaceFlinger',name,re.I):
            rs.add(tid)
    return sorted(desktop)[:4],sorted(rs)[:6]


def _thread_names(path,tids,names):
    """Recover sched comm names when ftrace emitter headers contain <...>."""
    result={tid:names.get(tid,names.get(str(tid),str(tid))) for tid in tids}
    if Path(path).suffix.lower()=='.sys':return result
    try:
        with open(path,'rb') as stream:
            with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as data:
                for match in re.finditer(rb'(prev|next)_comm=(.*?) \1_pid=(\d+)',data):
                    tid=int(match[3])
                    if tid in tids:
                        name=match[2].decode('utf-8','replace')
                        if name and name!='<...>':result[tid]=name
    except (OSError,ValueError):pass
    return result


def startup_trace_view(row,facts):
    start=row['start_us']
    # A submission ends app work, not RS presentation. Retain recorded
    # post-submission context so the downstream RS work remains visible.
    end=row.get('complete_us') or min(row['evidence_end_us'],
        (row.get('first_frame_us') or row['evidence_end_us'])+200_000)
    if end<=start:return None
    main=row['thread_id'];names=facts.get('thread_names',{})
    waits=[interval for part in row['flow_analysis']['stages'] if part['group']!='首帧后观察'
           for cost in part['causes'] if cost['state'] in ('Sleep','Uninterruptible','IO') and cost['duration_ms']>=2
           for interval in cost['intervals_us']]
    source=facts.get('wakeup_source',{})
    edges={}
    for wake in source.get('wakes',{}).get(str(main),[]):
        lo,hi=wake.get('wait_start_ns'),wake.get('timestamp_ns')
        if lo is None or hi is None or hi-lo<2_000_000:continue
        if not any(min(hi/1000,b)>max(lo/1000,a) for a,b in waits):continue
        branch=wakeup_graph(source,main,max(int(start*1000),lo),min(int(end*1000),hi),
                            max_depth=8,max_nodes=128,latest_root_only=True)
        for edge in branch['edges']:
            edges[(edge['wakee_tid'],edge['waker_tid'],edge['end_ns'])]=edge
    graph=dict(edges=list(edges.values()))
    spans=defaultdict(list)
    for edge in graph['edges']:
        if edge.get('wait_state') not in ('sleep','d','io'):continue
        spans[int(edge['waker_tid'])].append((edge['start_ns']/1000,edge['end_ns']/1000))
    scores={}
    for tid,intervals in spans.items():
        own=[]
        for state in facts.get('states',[]):
            if state['thread_id']!=tid or state['state'] in ('Sleep','Unknown'):continue
            own.extend((max(a,state['start_us']),min(b,state['end_us'])) for a,b in intervals
                       if min(b,state['end_us'])>max(a,state['start_us']))
        scores[tid]=sum(b-a for a,b in _union(own))
    minimum=max(5000,sum(b-a for a,b in _union(waits))*.1)
    significant=set(sorted((tid for tid in scores if scores[tid]>=minimum),key=lambda tid:-scores[tid])[:3])
    # Retain only the observed paths connecting the significant threads to main.
    keep={main,*significant}
    selected_edges=[]
    for _ in range(8):
        changed=False
        for edge in graph['edges']:
            if edge['waker_tid'] in keep and edge['waker_tid']!=main:
                if edge not in selected_edges:selected_edges.append(edge)
                if edge['wakee_tid'] not in keep:keep.add(edge['wakee_tid']);changed=True
        if not changed:break
    graph['edges']=selected_edges
    owners=set()
    for item in row['slices']:
        if item['thread_id']!=main or item['start_us']>=end:continue
        if not any(min(item['end_us'],b)>max(item['start_us'],a) for a,b in waits):continue
        if not re.search(r'monitor contention|lock contention',item['name'],re.I):continue
        explicit=re.search(r'owner tid:\s*(\d+)',item['name'])
        if explicit:owners.add(int(explicit[1]));continue
        owner=re.search(r'owner (.*?) \(',item['name'])
        if not owner:continue
        matches=[int(tid) for tid,name in names.items() if str(name)==owner[1] or
                 (len(str(name))>=15 and owner[1].startswith(str(name)))]
        if len(matches)==1:owners.add(matches[0])
    owners={tid for tid in owners if scores.get(tid,0)>=minimum}
    chosen=list(dict.fromkeys([d['thread_id'] for d in row.get('critical_dependencies',[]) if d['blocking_ms']*1000>=minimum]+
        sorted(owners)+sorted(keep-{main},key=lambda tid:-scores.get(tid,0))))
    dependency_ids=[tid for tid in chosen if tid!=main and tid>0][:8]
    desktop_ids,rs_ids=_context_threads(row,facts,start,end)
    for link in (row.get('presentation_links') or {}).values():
        if link:
            for key in ('render','commit','wait'):
                tid=link[key]['thread_id']
                if tid not in rs_ids:rs_ids.append(tid)
    click_tid=row.get('desktop_click_thread_id')
    if click_tid is not None and click_tid not in desktop_ids:desktop_ids.append(click_tid)
    tids={main,*dependency_ids,*desktop_ids,*rs_ids,*[t['thread_id'] for t in row['execution_tracks'] if t['thread_role']=='render']}
    display_names=_thread_names(row.get('trace_path',''),tids,names)
    app=str(row.get('application_name') or '')
    if '.' in app and app.endswith(display_names.get(main,'')):
        display_names[main]=app
    # Java monitor markers can carry the full name beyond Linux comm's limit.
    for item in row['slices']:
        owner=re.search(r'owner (.*?) \(',item['name'])
        if owner:
            matches=[tid for tid,name in display_names.items() if len(name)>=15 and owner[1].startswith(name)]
            if len(matches)==1:display_names[matches[0]]=owner[1]
    events=[]
    render_ids=[t['thread_id'] for t in row['execution_tracks'] if t['thread_role']=='render']
    # Context is not attribution: keep only recognizable launch/presentation
    # work on desktop/RS, and the actual blocking intervals on dependencies.
    desktop_marker=re.compile(r'DispatchTouchEvent|ACTION_UP|publishMotionEvent|startSceneFromIcon|StartUIAbility|SwapBuffers|PresentFence',re.I)
    render_marker=re.compile(r'drawFrame|doFrame|swapBuffers|QueuedBuffer|queueBuffer|dequeueBuffer|fence|Flush|Render|shader|upload|decode',re.I)
    context_intervals=defaultdict(list)
    for tid,intervals in spans.items():context_intervals[tid].extend(intervals)
    for dep in row.get('critical_dependencies',[]):
        for rel in dep.get('relations',[]):
            if rel.get('service_start_us') is not None and rel.get('service_end_us') is not None:
                context_intervals[dep['thread_id']].append((rel['service_start_us'],rel['service_end_us']))
    selected=[]
    desktop_frames,rs_frames,rs_selections=_first_context_frames(row,facts['slices'],desktop_ids,rs_ids,start,end)
    def within_frame(item,frames):
        return any(item['thread_id']==frame['thread_id'] and
                   frame['start_us']<=item['start_us'] and item['end_us']<=frame['end_us']
                   for frame in frames)
    for item in facts['slices']:
        tid=item['thread_id']
        if tid not in tids or item['start_us']>=end or item['end_us']<=start:continue
        if tid==main:keep_item=True
        elif tid in desktop_ids:
            keep_item=(bool(desktop_marker.search(item['name'])) and
                'SwapBuffers' not in item['name'] and 'PresentFence' not in item['name'] and (
                'startSceneFromIcon' not in item['name'] or 'bundleName:'+app in item['name'])) or within_frame(item,desktop_frames)
        elif tid in rs_ids:
            # Unassigned RS work must not flood the application's chart.
            keep_item=within_frame(item,rs_frames)
        elif tid in render_ids:keep_item=bool(render_marker.search(item['name']))
        else:keep_item=any(min(item['end_us'],b)>max(item['start_us'],a)
                          for a,b in context_intervals[tid])
        if keep_item:selected.append(item)
    visible_intervals=defaultdict(list)
    for item in selected:visible_intervals[item['thread_id']].append((item['start_us'],item['end_us']))
    for item in facts.get('states',[]):
        if item['thread_id'] not in tids:continue
        tid=item['thread_id']
        if tid!=main and not any(min(item['end_us'],b)>max(item['start_us'],a)
                                 for a,b in visible_intervals[tid]):continue
        events.append(dict(id='state:%s:%s'%(tid,item['start_us']),thread_key=str(tid),
            thread_name=names.get(tid,names.get(str(tid),str(tid))),ts_us=item['start_us'],
            dur_us=item['end_us']-item['start_us'],kind='state',name=item['state']))
    for item in selected:
        # C markers are counter samples, never synchronous function spans.
        # Non-causal counters are hidden in the startup view by default.
        if re.match(r'^(?:print:\s*C\b|C\s*\|)',item['name']) or item.get('marker_type')=='C':continue
        independent='drawnCompleted' in item['name']
        events.append(dict(id=item['id'],thread_key=('async:'+str(item['thread_id'])+':drawnCompleted') if independent else str(item['thread_id']),thread_name=item['thread_name'],
            ts_us=item['start_us'],dur_us=item['end_us']-item['start_us'],kind='slice',name=item['name'],
            depth=0 if independent else item['depth'],parent_event_id=None if independent else item.get('parent_id'),open_end=item.get('incomplete',False)))
    view=build_trace_window(_layout_slices(events),start_us=start,end_us=end,title='启动关键线程时序',
                            source_kind='startup_trace_facts',max_events=12000)
    view['main_thread_key']=str(main)
    render_ids=[t['thread_id'] for t in row['execution_tracks'] if t['thread_role']=='render']
    view['thread_order']=list(dict.fromkeys(str(tid) for tid in [main,*render_ids,*desktop_ids,*rs_ids,*dependency_ids]))
    independent_keys=list(dict.fromkeys(e['thread_key'] for e in events if e['thread_key'].startswith('async:')))
    view['thread_order'][1:1]=independent_keys
    view['context_thread_ids']=dict(desktop=desktop_ids,rs=rs_ids)
    view['presentation_attribution']='correlated_present_fence' if any(
        (row.get('presentation_links') or {}).values()) else 'unassigned_RS_context'
    view['rs_frame_selection']=rs_selections
    for track in view['tracks']:
        if track['thread_key'].startswith('async:'):
            tid=int(track['thread_key'].split(':')[1])
            track['thread_name']='drawnCompleted · '+display_names.get(tid,str(tid))+' · 独立轨道'
            continue
        tid=int(track['thread_key'])
        track['thread_name']=display_names.get(tid,track['thread_name'])+' · TID '+track['thread_key']
    view['blocking_display_policy']=dict(min_own_contribution_ms=minimum/1000,max_significant_threads=3)
    view['milestones']=[dict(time_ms=(ts-start)/1000,label=label) for label,ts in
        [('点击抬手',start)] if (row.get('milestone_evidence') or {}).get('start') in
        ('launcher_DispatchTouchEvent_UP_bundle_link','harmony_desktop_UP_to_AOSP_launch','launcher_publishMotionEvent_ACTION_UP')]
    view['milestones'] += [dict(time_ms=(ts-start)/1000,label=label) for label,ts in
        [('应用启动工作开始' if (row.get('milestone_evidence') or {}).get('start')=='application_lifecycle_start_not_input_up' else '响应',row.get('response_us')),
         ('首帧送显' if (row.get('milestone_evidence') or {}).get('first_frame')=='application_correlated_present_fence_wait_end' else '首帧提交',row.get('first_frame_us')),
         ('观察结束' if (row.get('milestone_evidence') or {}).get('complete') in ('external_Excel_interval_end','startup_observation_end') else '完成',row.get('complete_us'))]
        if ts is not None and start<=ts<=end and not (label=='响应' and not response_observed(row))]
    view['relations']=[]
    for index,edge in enumerate(graph['edges']):
        if edge['waker_tid'] not in tids or edge['wakee_tid'] not in tids:continue
        ts=edge['end_ns']/1000
        view['relations'].append(dict(id='wake:%s'%index,kind='wakeup',
            source_thread=str(edge['waker_tid']),target_thread=str(edge['wakee_tid']),
            source_ms=(ts-start)/1000,target_ms=(ts-start)/1000,
            label='%s → %s'%(edge['waker_tid'],edge['wakee_tid']),evidence_id=str(edge['source_lines'])))
    for dep in row.get('critical_dependencies',[]):
        for index,rel in enumerate(dep['relations']):
            view['relations'].append(dict(id='binder:%s:%s'%(dep['thread_id'],index),kind='flow',
                source_thread=str(dep['thread_id']),target_thread=str(main),
                source_ms=(rel['service_end_us']-start)/1000,target_ms=(rel['end_us']-start)/1000,
                label='同步 Binder 返回',evidence_id=str(rel['reply_id'])))
    view['evidence_events']=[]
    for role,link in (row.get('presentation_links') or {}).items():
        if link:
            for key in ('draw','commit','fence','wait'):
                view['evidence_events'].append(dict(id=str(link[key]['id']),rank=1,
                    label=('桌面响应' if role=='desktop' else '应用首帧')+'送显关联'))
    for part in row['flow_analysis']['stages']:
        if part['group']=='首帧后观察':continue
        for cost in part['causes'][:2]:
            for item in facts['slices']:
                if item['thread_id'] not in tids or item['name']!=cost['function_name'] or item['path']!=cost['path']:continue
                if any(min(item['end_us'],b)>max(item['start_us'],a) for a,b in cost['intervals_us']):
                    view['evidence_events'].append(dict(id=str(item['id']),rank=1,label=cost['title']))
    view['evidence_kind']='wakeup_chain'
    view['evidence_relations']=[r['id'] for r in view['relations']]
    view['overview_stages']=[dict(label=part['stage'],start_ms=(max(start,part['start_us'])-start)/1000,
                                  end_ms=(min(end,part['end_us'])-start)/1000)
                             for part in row['flow_analysis']['stages']
                             if part.get('start_us') is not None and part['end_us']>start and part['start_us']<end]
    regions=[]
    for part in row['flow_analysis']['stages']:
        for cost in part['causes']:
            intervals=[(max(start,a),min(end,b)) for a,b in cost['intervals_us'] if min(end,b)>max(start,a)]
            if not intervals:continue
            a,b=max(intervals,key=lambda ab:ab[1]-ab[0])
            regions.append(dict(label=cost['title'],start_ms=(a-start)/1000,end_ms=(b-start)/1000,
                                duration_ms=(b-a)/1000))
    unique={}
    for region in sorted(regions,key=lambda r:-r['duration_ms']):
        unique.setdefault((region['label'],region['start_ms'],region['end_ms']),region)
    view['focus_regions']=list(unique.values())[:6]
    evidence=row.get('milestone_evidence') or {}
    response=row.get('response_us') if response_observed(row) else None
    first=row.get('first_frame_us') if evidence.get('first_frame') not in (
        'application_QueuedBuffer_not_present_fence','application_RS_transaction_not_present_fence','not_observed') else None
    complete=row.get('complete_us') if evidence.get('complete') not in ('not_observed','startup_observation_end') else None
    phases=[('响应',start,response,'点击抬手至桌面首帧送显'),
            ('首帧',response,first,'桌面首帧送显至应用首帧送显'),
            ('完成',first,complete,'应用首帧送显至分析结束')]
    view['phase_status']=[dict(label=label,duration_ms=(b-a)/1000 if a is not None and b is not None else None,
                              definition=definition,status='observed' if a is not None and b is not None else 'not_observed')
                          for label,a,b,definition in phases]
    view['overview_phases']=[dict(label=label,start_ms=(a-start)/1000,end_ms=(min(b,end)-start)/1000)
                             for label,a,b,_ in phases if a is not None and b is not None and min(b,end)>a]
    row['observed_dependency_thread_ids']=dependency_ids
    return view
