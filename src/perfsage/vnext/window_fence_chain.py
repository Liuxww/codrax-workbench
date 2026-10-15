"""Compose native composition-anchored scopes with the common fact/root engine."""
from ..analysis.fence_chain import resolve,impact_order,select_window
from .window_pipeline import WindowSelection


def select_application(request,trace,lookback_ns,fences,swaps_query,facts_query=None):
    """Locate application bounds; the established long/multi pipeline owns analysis."""
    from ..analysis.fence_chain import match_application_frames
    from .window_analysis import _relevant_frames,_window_frame_decision,_window_frame_ids
    raw=trace.raw;platform=raw.get('_analysis_platform',request.frame_platform)
    linked=resolve(raw,request.start_ns,request.end_ns,platform)
    applications=[c['application'] for c in linked['chains']]
    left=min([r['start_ns'] for r in applications],default=request.start_ns)
    right=max([r['end_ns'] for r in applications],default=request.end_ns)
    frames,truncated=_relevant_frames(raw,left,right,lookback_ns=max(lookback_ns,200_000_000),
        frame_platform='aosp' if request.frame_platform=='guest' else request.frame_platform)
    if not frames and applications:
        frames=[dict(r,relation='overlap',overlap_ns=r['end_ns']-r['start_ns']) for r in applications]
    decision=_window_frame_decision(frames,left,right,request.refresh_hz)
    if facts_query is not None:
        from .window_gap_scope import extend_busy_gap
        decision=extend_busy_gap(raw,frames,decision,facts_query,request.backend)
    selected=[decision['representative']] if decision['kind']=='long_frame' else frames
    matches=match_application_frames(selected,linked['chains'])
    chains=[linked['chains'][i] for i,_ in matches]
    decision.update(frame_search_status='found' if frames else 'not_found',
        frame_search_source='application_frames',frame_location_source='fence_reverse' if applications else 'application_markers',
        associated_chains=chains,chain_diagnostics=linked['diagnostics'],
        composition_inventory=linked['composition_inventory'],
        application_discovery_interval=dict(start_ns=left,end_ns=right))
    interval=decision.get('analysis_interval')
    candidates=selected if decision['kind']=='long_frame' else []
    bounds=[(interval['start_ns'],interval['end_ns'])] if candidates else []
    queries=[dict(thread_id=r['thread_id'],start_time_us=a//1000,end_time_us=max(a//1000+1,(b+999)//1000),
        frame_start_ns=a,frame_end_ns=b,frame_vsync_id=r.get('do_frame_vsync_id'),analysis_depth='deep',
        max_wakeup_depth=8,max_wakeup_nodes=256,include_scheduler_transitions=True,include_frame_trace=True)
        for r,(a,b) in zip(candidates,bounds)]
    related=[];seen=set()
    for index,chain in enumerate(chains):
        index=chain['application']['chain_index']
        for stage in chain['stages']:
            if stage['role'] in ('application','render_thread'):continue
            a=stage['marker_start_ns'];b=stage['marker_end_ns'];key=(stage['thread_id'],a,b)
            if key in seen or b<=a:continue
            seen.add(key);related.append(dict(stage,start_ns=a,end_ns=b,chain_index=index))
        fence=chain['fence'];key=(fence['thread_id'],fence['start_ns'],fence['end_ns'])
        if fence['thread_id']!=chain['composition']['thread_id'] and key not in seen:
            seen.add(key);related.append(dict(fence,role='present',chain_index=index,platform=chain['application']['platform']))
    decision['related_thread_scopes']=related
    swaps=swaps_query(raw,left,right,application_thread_ids=[r['thread_id'] for r in frames],application_frames=frames)
    return WindowSelection(interval,bounds,candidates,fences,decision,_window_frame_ids(frames,decision),
        frames,lookback_ns,frames,[],queries,None,swaps,truncated)

def select(request,trace,base_decision,lookback_ns,fences,swaps_query,facts_query=None):
    platform=trace.raw.get('_analysis_platform',request.frame_platform)
    result=resolve(trace.raw,request.start_ns,request.end_ns,platform)
    window_plan=select_window(result,base_decision['threshold_ns'],raw=trace.raw)
    selected=set(window_plan['selected_chains'])
    chains=[chain for i,chain in enumerate(result['chains']) if i in selected]
    frames=[chain['application'] for chain in chains]
    for chain in chains:
        for stage in chain['stages']:stage['fence_gap']=chain['fence_gap']
    # Reuse the established busy-gap admission, not a second root rule.
    # Only admitted work extends the scope; drawing identity remains unchanged.
    if facts_query is not None:
        from .window_gap_scope import extend_busy_gap
        for chain in chains:
            app=chain['application'];stage=chain['stages'][0]
            decision=dict(base_decision,kind='long_frame',representative=app,
                interval=dict(start_ns=app['start_ns'],end_ns=app['end_ns']),
                analysis_interval=dict(start_ns=app['start_ns'],end_ns=app['end_ns']))
            extended=extend_busy_gap(trace.raw,[app],decision,facts_query,request.backend)
            left=(extended.get('analysis_interval') or {}).get('start_ns',app['start_ns'])
            if left<stage['start_ns']:
                stage['start_ns']=left;stage['chain_start_ns']=left;chain['start_ns']=left
                for following in chain['stages'][1:]:following['chain_start_ns']=left
        # A retained old submission does not prove a new application frame.
        # Keep the established draw/submission inspection as separate evidence.
        from .window_analysis import _candidate_frames,_FRAME_DRAW_WORK
        for diagnostic in result['diagnostics']:
            previous=diagnostic.get('previous_application');rs=diagnostic.get('rs_main')
            if diagnostic['status']!='application_presentation_reused' or not previous or not rs:continue
            observed,_=_candidate_frames(trace.raw,previous['end_ns'],rs['end_ns'],frame_platform='aosp',limit=1000000)
            observed=[frame for frame in observed if frame['thread_id']==previous['thread_id']]
            if not observed:
                diagnostic['conclusion']='未观察到新的应用送显，RS沿用已有内容'
                continue
            current=max(observed,key=lambda frame:frame['start_ns'])
            submitted=swaps_query(trace.raw,current['start_ns'],rs['end_ns'],
                application_thread_ids=[current['thread_id']],application_frames=[current])
            diagnostic['candidate_application']=current
            diagnostic['submission_evidence']=submitted
            if any(row.get('status')=='submitted' for row in submitted.get('frame_submissions') or []):
                diagnostic['conclusion']='应用已提交Buffer，RS消费关联待确认'
                continue
            fact=facts_query(trace.raw,[dict(thread_id=current['thread_id'],
                start_time_us=current['start_ns']//1000,end_time_us=(current['end_ns']+999)//1000,
                frame_start_ns=current['start_ns'],frame_end_ns=current['end_ns'],
                analysis_depth='shallow',investigation_profile='none',_single_thread_scope=True)],request.backend)[0]
            diagnostic['drawing_evidence']=fact
            if (fact.get('thread_identity') or {}).get('status')=='multiple_incarnations' or fact.get('unknown_ns',0)>=current['end_ns']-current['start_ns']:
                diagnostic['conclusion']='应用绘制证据不足，送显状态待确认'
                continue
            diagnostic['conclusion']=('应用未送显（有绘制，未见对应Buffer提交）' if any(
                _FRAME_DRAW_WORK.search(str(row.get('name') or '')) for row in fact.get('functions') or []) else
                '应用未绘制（未观察到绘制任务及对应渲染帧）')
    candidates=[stage for chain in chains for stage in chain['stages']]
    bounds=[(stage['start_ns'],stage['end_ns']) for stage in candidates]
    decision=dict(base_decision,kind=('short_frames' if window_plan['selection_mode']=='multi_frame' else 'fence_frame') if chains else 'no_frame',
        representative=next((frame for frame in frames if frame['chain_index']==window_plan['representative_chain']),frames[0] if frames else None),candidate_frames=frames,
        reverse_chains=chains,chain_diagnostics=result['diagnostics'],
        composition_inventory=result['composition_inventory'],**window_plan,
        basis='composition_endpoint_reverse_chain',association_status='linked' if chains else 'unattributed')
    interval=None
    if chains:
        left=min(chain['start_ns'] for chain in chains);right=max(chain['end_ns'] for chain in chains)
        interval=dict(start_ns=left,end_ns=right,interval_ns=right-left)
        decision.update(analysis_interval=interval,interval=interval,
            present_fence_gap=dict(interval,duration_ns=window_plan['gap_duration_ns'],source='consecutive_fence_endpoints',
                presentation_status='observed',timestamp_semantics='wait_return_upper_bound_or_composition_proxy'))
    swaps=swaps_query(trace.raw,min([request.start_ns]+[frame['start_ns'] for frame in frames]),request.end_ns,
        application_thread_ids=[frame['thread_id'] for frame in frames],application_frames=frames)
    queries=[dict(thread_id=frame['thread_id'],start_time_us=a//1000,end_time_us=max(a//1000+1,(b+999)//1000),
        frame_start_ns=a,frame_end_ns=b,analysis_depth='deep',max_wakeup_depth=8,max_wakeup_nodes=256,
        include_scheduler_transitions=True,include_frame_trace=True,
        _single_thread_scope=not frame.get('joint_application_render',False),
        frame_vsync_id=frame.get('do_frame_vsync_id') if frame.get('joint_application_render') else None)
        for frame,(a,b) in zip(candidates,bounds)]
    identities=list(dict.fromkeys(str(frame['frame_id']) for frame in frames))
    return WindowSelection(interval,bounds,candidates,fences,decision,identities,frames,lookback_ns,frames,
        [],queries,None,swaps,False,None)


def analyze_related(request,trace,selection,query,analyzer,projector):
    """Append bounded related-thread evidence without replacing main-frame roots."""
    from .window_projection import project_frame_detail
    scopes=selection.frame_decision.get('related_thread_scopes') or []
    long_frame=selection.frame_decision['kind']=='long_frame'
    requests=[dict(thread_id=r['thread_id'],start_time_us=r['start_ns']//1000,
        end_time_us=max(r['start_ns']//1000+1,(r['end_ns']+999)//1000),
        frame_start_ns=r['start_ns'],frame_end_ns=r['end_ns'],include_frame_trace=True,
        analysis_depth='deep' if long_frame else 'shallow',_single_thread_scope=True,
        max_wakeup_depth=8,max_wakeup_nodes=256,
        **({} if long_frame else dict(investigation_profile='none'))) for r in scopes]
    facts=query(trace.raw,requests,request.backend) if requests else []
    details=[]
    for scope,fact in zip(scopes,facts):
        observation=dict(thread_id=scope['thread_id'],start_ns=scope['start_ns'],end_ns=scope['end_ns'],
            result=fact,scope=dict(platform=scope.get('platform')),
            observation_id='%s:related:%s:%s'%(request.window['row'],scope['thread_id'],scope['start_ns']))
        hypotheses=analyzer(observation,fact,policy=trace.policy)[0] if long_frame else []
        detail=project_frame_detail(scope,fact,hypotheses[0] if hypotheses else {},observation,projector)
        detail['supplementary']=True;details.append(detail)
    return details

def rank(details,decision=None):
    clipped,order=impact_order(details,restrict_gaps=decision is not None)
    for i,detail in enumerate(details):
        frame=detail['frame'];budget=max(0,frame['end_ns']-frame['start_ns'])/1e6
        detail['unclipped_impact_ms']=detail['impact_ms']
        detail['impact_ms']=int(clipped[i])/1e6
        detail['chain_contribution_ms']=budget
        total=(decision['gap_duration_ns'] if decision is not None else frame['chain_end_ns']-frame['chain_start_ns'])/1e6
        detail['chain_impact_ratio']=detail['impact_ms']/total if total else 0
    return [details[int(index)] for index in order]

def findings(details):
    grouped={};primary_chains=set()
    for detail in details:
        if detail['evidence_status']!='supported':continue
        chain=detail['frame']['chain_index'];primary=chain not in primary_chains;primary_chains.add(chain)
        if detail['impact_ms']<=0 or (detail['impact_ms']<1 and not primary):continue
        title=detail['conclusion'];entry=grouped.setdefault(title,dict(impact_ms=0,chains=set()))
        entry['chains'].add(detail['frame']['chain_index']);entry['impact_ms']+=detail['impact_ms']
    return sorted([dict(conclusion=title,affected_frames=len(entry['chains']),impact_ms=round(entry['impact_ms'],3))
        for title,entry in grouped.items()],key=lambda item:-item['impact_ms'])
