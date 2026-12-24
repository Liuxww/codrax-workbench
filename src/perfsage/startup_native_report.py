"""Adapt saved native facts to the unchanged startup report template.

No queries, statistical aggregation, milestone inference or root decisions.
Whole-scope impacts stay whole when native sub-stage attribution is absent.
"""
from bisect import bisect_left,bisect_right
from .vnext.native_preview_projection import preview_window
from .analysis.results import _hypothesis_title
from .vnext.native_supplementary_projection import append_native_supplementary
import json
from .startup_process_projection import process_stages,process_view


def _scope_key(source, observation):
    return source,json.dumps(observation,sort_keys=True,separators=(',',':'))


def _boundary(name):
    return {'application_start':'应用启动','application_lifecycle':'应用生命周期',
        'application_frame_endpoint':'应用首帧边界',
        'launcher_DispatchTouchEvent_UP_bundle_link':'桌面点击抬手',
        'launcher_UP':'桌面点击抬手'}.get(name,name)


def _analysis_diagnostics(findings):
    """Expose saved admission outcomes; never promote an insufficient root."""
    from .vnext.report_conclusions import MAX_FRAME_CONCLUSIONS
    candidates=[];unresolved=[];seen=set();supported=False
    for finding in findings:
        for hypothesis in [finding.get('primary_conclusion') or {}]+(finding.get('hypotheses') or []):
            supported|=hypothesis.get('status')=='supported'
            if (hypothesis.get('status')=='supported' and _hypothesis_title(hypothesis)=='原因待确认'
                    and hypothesis.get('mechanism')=='sleep_dependency'):
                item=dict(title='Sleep 等待线索（原因待确认）',
                          impact_duration_ns=hypothesis.get('impact_duration_ns'),
                          reason='未记录具体依赖或阻塞根因，不能作为已确认根因')
                if item not in unresolved:unresolved.append(item)
            if hypothesis.get('status')!='insufficient':continue
            key=(finding.get('observation_id'),hypothesis.get('mechanism'),hypothesis.get('function'))
            if key in seen:continue
            seen.add(key)
            if len(candidates)>=MAX_FRAME_CONCLUSIONS:continue
            audit=hypothesis.get('decision_audit') or {}
            candidates.append(dict(title=_hypothesis_title(hypothesis),status='insufficient',
                reason=hypothesis.get('reason') or audit.get('reason'),
                impact_duration_ns=hypothesis.get('impact_duration_ns'),
                impact_threshold_ns=hypothesis.get('impact_threshold_ns'),gaps=audit.get('gaps') or []))
    return dict(status='supported' if supported else 'insufficient' if findings else 'unavailable',
        candidates=candidates,unresolved=unresolved)


def _cause_cost(finding,verdict,*,title=None,supplementary=False):
    """Format one already-admitted verdict; preserve its whole-scope measure."""
    detail=verdict.get('function_detail') or {}
    name=verdict.get('function') or detail.get('name') or title or _hypothesis_title(verdict)
    observation=(finding.get('scope_identity') or {}).get('observation') or {}
    tid=verdict.get('thread_id',finding.get('thread_id'))
    return dict(cause_id=verdict.get('id') or finding['observation_id']+(':'+str(verdict.get('mechanism')) if supplementary else ''),
        title=title or _hypothesis_title(verdict),function_name=name,path=[name],
        thread_id=tid,thread_name='主线程' if tid==observation.get('main_thread_id',observation.get('thread_id'))
                    else verdict.get('thread_name') or next((t.get('thread_name') for t in
                        (finding.get('frame_trace_window') or {}).get('tracks',[]) if
                        str(t.get('thread_id',t.get('thread_key')))==str(tid) and t.get('thread_name')),None)
                    or (finding.get('thread_name') if tid==finding.get('thread_id') else None) or str(tid),
        state=verdict.get('scheduler_state') or verdict.get('state') or '未确认',
        duration_ms=verdict['impact_duration_ns']/1e6,impact_ms=verdict['impact_duration_ns']/1e6,
        count=detail.get('calls','—'),intervals_us=[[finding['start_ns']/1000,finding['end_ns']/1000]],
        wait_root_causes=[verdict],function_load_projection='exclusive_running/1' if verdict.get('mechanism')=='function_load' else None,
        supplementary=supplementary,evidence_binding='scope_only' if verdict.get('mechanism')=='cpu_supply' else 'recorded_events')


def _response_preview(view,endpoint):
    """Render only saved native endpoint witnesses, without creating arrows."""
    if not view or not endpoint:return view
    from .vnext.native_preview_projection import native_preview_selection,enforce_preview_selection
    if native_preview_selection(view) is not None:
        # Native-selected original calls already carry endpoint provenance.
        # A saved response proof does not authorize synthetic preview tracks.
        return enforce_preview_selection(view)
    from copy import deepcopy
    view=deepcopy(view)
    proofs=[('desktop_swap',endpoint)] if endpoint.get('thread_id') is not None else [
        (role,endpoint.get(role)) for role in ('desktop_receive','desktop_transaction','rs_command',
            'rs_receive','draw','render','commit','present_fence','wait')]
    for role,proof in proofs:
        if not isinstance(proof,dict) or any(proof.get(k) is None for k in ('thread_id','start_ns','end_ns')):continue
        left=max(view['start_ns'],proof['start_ns']);right=min(view['end_ns'],proof['end_ns'])
        if right<=left:continue
        tid=str(proof['thread_id'])
        track=next((t for t in view['tracks'] if t['thread_key']==tid and t['kind']=='slice'),None)
        if track is None:
            track=dict(thread_key=tid,thread_id=proof['thread_id'],thread_name='桌面响应 · '+tid,kind='slice',events=[])
            view['tracks'].append(track)
        identity='response:%s:%s:%s'%(tid,proof.get('source_call'),role)
        track['events'].append(dict(id=identity,name=proof.get('name') or role,
            start_ms=(left-view['start_ns'])/1e6,end_ms=(right-view['start_ns'])/1e6,
            duration_ms=(proof['end_ns']-proof['start_ns'])/1e6,depth=0,
            source_line=proof.get('source_line'),clipped=left!=proof['start_ns'] or right!=proof['end_ns']))
        view.setdefault('selection_events',[]).append(dict(id=identity,purpose='response_endpoint_witness'))
    view['event_count']=sum(len(t['events']) for t in view['tracks'])
    return view


def _mark_startup_running(view,finding,cause):
    verdict=cause['state_hypothesis']
    if (verdict.get('mechanism')!='thread_high_load' or
            verdict.get('evidence_kind') not in ('observed_thread_running_without_work_calls',
                                                'observed_thread_running_without_specific_cause')):
        return
    source=finding.get('source_id')
    if not source or view.get('source_id')!=source or verdict.get('source_id',source)!=source:return
    tid=str(verdict.get('thread_id',finding.get('thread_id')))
    work=(finding.get('native_frame_work_facts') or {}).get('resource_context') or {}
    origin=view['start_ns']
    scope=verdict.get('scope_identity') or {}
    left=scope.get('start_ns',finding['start_ns']);right=scope.get('end_ns',finding['end_ns'])
    # Native scheduler intervals for one TID are ordered and disjoint.
    spans=[((max(span['start_ns'],left)-origin)/1e6,(min(span['end_ns'],right)-origin)/1e6)
           for span in work.get('target_running_intervals',[]) if str(span.get('thread_id'))==tid and
           span.get('source_id',source)==source and min(span['end_ns'],right)>max(span['start_ns'],left)]
    starts=[a for a,_ in spans];ends=[b for _,b in spans]
    rank=cause['rank'];label=cause['root_cause']
    marks=[]
    for track in view.get('tracks',[]):
        if (track['kind']!='state' or str(track.get('thread_id',track.get('thread_key')))!=tid or
                track.get('source_id',source)!=source):continue
        for event in track['events']:
            if (event['name'].lower()!='running' or event.get('id') is None or event['end_ms']<=event['start_ms'] or
                    event.get('source_id',source)!=source or str(event.get('thread_id',tid))!=tid):continue
            first=bisect_right(ends,event['start_ms']);last=bisect_left(starts,event['end_ms'])
            ranges=[dict(start_ms=max(starts[i],event['start_ms']),end_ms=min(ends[i],event['end_ms']))
                    for i in range(first,last)]
            if ranges:
                marks.append(dict(id=event['id'],source_id=source,thread_id=tid,refkind=event.get('refkind'),
                                  rank=rank,label=label,ranges=ranges))
    if marks:
        view.setdefault('evidence_events',[]).extend(marks)
    entry=dict(rank=rank,title=label)
    if not marks:entry['unlocated']=True
    entries=view.setdefault('evidence_causes',[])
    for index,existing in enumerate(entries):
        if (existing['rank'],existing['title'])==(rank,label):
            entries[index]=entry
            break
    else:
        entries.append(entry)


def _startup_blocking_marks(view,finding):
    from .analysis.impact import prioritize_conclusions
    from .vnext.native_preview_projection import _recorded_relation_matches,_saved_root_relations
    result=finding['result']
    investigation=result.get('sleep_investigation') or {}
    segments=investigation.get('segments',[])
    if not segments or not finding.get('native_frame_explanations'):return []
    marks=[]
    explanations=prioritize_conclusions(finding['native_frame_explanations'],preserve_primary=False)
    for explanation in explanations:
        if explanation.get('status','supported')!='supported':continue
        for chain in explanation.get('blocking_chain') or []:
            if chain.get('relation')!='scoped_wakeup_dependency_contribution':continue
            scoped=[s for s in segments if (s['start_ns'],s['end_ns'])==
                    (chain.get('wait_start_ns'),chain.get('wait_end_ns'))]
            if not scoped:continue
            context=dict(finding,result=dict(result,sleep_investigation=dict(investigation,segments=scoped)))
            nested=dict(chain.get('root_cause') or {})
            nested['mechanism']=nested.get('mechanism') or 'unknown'
            root=dict(status='supported',mechanism='sleep_dependency',
                      sleep_detail=dict(blocker_thread_id=chain['thread_id'],root_cause=nested))
            edges,_=_recorded_relation_matches(view,_saved_root_relations(view,context,root))
            for edge in edges:
                mark={key:edge[key] for key in ('id','source_id','kind','source_thread','target_thread')}
                mark.update(rank=None,label=explanation['root_cause'])
                if mark not in marks:marks.append(mark)
    return marks


def project(result):
    findings={}
    for finding in result['findings']:
        key=_scope_key(finding.get('source_id'),(finding.get('scope_identity') or {}).get('observation'))
        findings.setdefault(key,[]).append(finding)
    rows=[]
    for row in result['startups']:
        observation=row['observation']
        start=row['start_ns'];end=row['end_ns']
        owned=findings.get(_scope_key(row.get('source_id'),observation),[])
        costs=[];display_costs=[];supplements=[]
        for finding in owned:
            primary=finding.get('primary_conclusion') or {}
            if primary.get('status')=='supported' and primary.get('impact_duration_ns') is not None:
                cost=_cause_cost(finding,primary)
                costs.append(cost);display_costs.append(cost)
            supplements.extend(finding.get('native_frame_explanations') or [])
            seed=([dict(root_cause_id=primary.get('root_cause_id') or primary.get('mechanism'),
                root_cause=_hypothesis_title(primary),thread_id=finding.get('thread_id'))]
                if primary.get('status')=='supported' else [])
            secondary=append_native_supplementary(seed,finding)[len(seed):]
            supplements.extend(secondary)
            for item in secondary:
                verdict=next((h for h in finding.get('hypotheses',[]) if h.get('status')=='supported' and
                    (h.get('id')==item['native_decision_id'] if item.get('native_decision_id') else
                     h.get('mechanism')==item.get('root_cause_id'))),None)
                if verdict is not None and item.get('impact_duration_ns') is not None:
                    display_costs.append(_cause_cost(finding,verdict,title=item['root_cause'],supplementary=True))
        stages=[dict(group='启动过程',stage=_boundary(stage['start_boundary'])+' → '+_boundary(stage['end_boundary']),
            start_us=stage['start_ns']/1000,end_us=stage['end_ns']/1000,
            duration_ms=stage['duration_ns']/1e6,causes=[],render_work=[])
            for stage in row['stages'] if 'start_ns' in stage and 'end_ns' in stage]
        native_process_stages=process_stages(row)
        if native_process_stages is not None:stages=native_process_stages
        process=(row.get('startup_evidence') or {}).get('harmony_process') or {}
        ranges={p['id']:p['intervals'] for p in process.get('root_intervals',[])}
        for rank,cost in enumerate(display_costs,1):
            cost['rank']=rank
            recorded=ranges.get(cost.get('cause_id'))
            if recorded:cost['intervals_us']=[(a/1000,b/1000) for a,b in recorded]
        if costs:
            stages.append(dict(group='启动过程',stage='启动区间整体取证（未按阶段分摊）',
                start_us=start/1000,end_us=end/1000,duration_ms=(end-start)/1e6,
                causes=costs,render_work=[],evidence_only=True))
        endpoint=row.get('first_frame_endpoint') or {}
        first=endpoint.get('timestamp_ns') if endpoint.get('status')=='observed' else None
        durations={key:value/1e6 for key,value in (row.get('report_measurements') or {}).items()}
        # Older saved native results have an explicit endpoint but no report
        # measurements. Converting its coordinate does not discover a boundary.
        if first is not None:durations.setdefault('first_frame',(first-start)/1e6)
        complete=observation.get('complete_ns')
        if complete is None and row.get('complete_basis')=='external_Excel_interval_end':complete=end
        from .vnext.legacy_report_adapter import _bind_display_main_key, _marked_frame_trace_window
        from .vnext.native_preview_projection import _saved_root_relations, mark_raw_preview, native_preview_selection
        views=[]
        for finding in owned:
            if not finding.get('frame_trace_window'):continue
            raw=preview_window(finding['frame_trace_window'])
            context=dict(finding,result=dict(finding,frame_trace_window=raw))
            primary=finding.get('primary_conclusion') or {}
            # A primary-only pass would discard native edges owned solely by
            # supplementary explanations before their saved paths are read.
            if native_preview_selection(raw) is not None:
                marked=dict(raw)
                _bind_display_main_key(marked,context)
            else:
                marked=_marked_frame_trace_window(context,primary) or raw
            causes=[dict(root_cause=c['title'],state_hypothesis=c['wait_root_causes'][0],rank=c['rank'],
                         root_cause_id=c['wait_root_causes'][0].get('mechanism'),status='supported',
                         trace_relation_refs=c['wait_root_causes'][0].get('trace_relation_refs'),
                         impact_duration_ns=c['wait_root_causes'][0].get('impact_duration_ns'))
                    for c in display_costs if c['wait_root_causes'][0] in
                    [finding.get('primary_conclusion')]+list(finding.get('hypotheses') or [])]
            for cause in causes:
                verdict=cause['state_hypothesis']
                if verdict.get('mechanism')=='synchronous_wait' and not cause['trace_relation_refs']:
                    cause['trace_relation_refs']=_saved_root_relations(
                        raw,context,dict(verdict,mechanism='sleep_dependency'))
            support=_startup_blocking_marks(marked,context)
            # A reference without a title retains its exact edge without
            # creating a numbered cause, focus region or additional impact.
            owners=causes
            if support:
                owners=[*causes,dict(trace_relation_refs=support)]
                marked=dict(marked,evidence_relation_marks=[*marked.get('evidence_relation_marks',[]),*support])
            marked=mark_raw_preview(marked,context,primary,owners)
            shown={(c['rank'],c['root_cause']) for c in causes if c['root_cause']!='原因待确认'}
            marked['evidence_relation_marks']=[m for m in marked.get('evidence_relation_marks',[])
                                               if (m['rank'],m['label']) in shown or m in support]
            for cause in causes:
                _mark_startup_running(marked,finding,cause)
            from .vnext.supply_preview_projection import project_supply_bands
            marked=project_supply_bands(marked,finding,causes)
            if marked.get('supply_bands'):
                marked=dict(marked,supply_bands=[dict(b,impact_scope=b.get('impact_scope','whole_startup')) for b in marked['supply_bands']])
            views.append(marked or dict(raw,evidence_events=[],evidence_relations=[]))
        if len(views)>1:raise ValueError('startup report requires a composed native preview')
        view=_response_preview(views[0],observation.get('response_endpoint')) if views else None
        if view is not None:
            # Display profile only: keep native source provenance and select
            # saved conclusion witnesses rather than the whole wake graph.
            fixed=[str(observation.get('main_thread_id',observation.get('thread_id',owned[0].get('thread_id') if owned else '')))]
            fixed.extend(str(t.get('thread_id',t.get('thread_key'))) for t in view.get('tracks',[]) if
                t.get('thread_role') in ('render','render_thread') and str(t.get('thread_id',t.get('thread_key'))) not in fixed)
            view=dict(view,thread_order=list(dict.fromkeys(fixed)),preview_profile='startup_support_evidence/1',
                 startup_root_relations_only=True,overview_stages=[dict(label=p['stage'],start_ms=(p['start_us']-start/1000)/1000,
                end_ms=(p['end_us']-start/1000)/1000) for p in stages if not p['causes']],
                focus_regions=[dict(label=cost['title'],start_ms=(min(a for a,b in cost['intervals_us'])*1000-start)/1e6,
                    end_ms=(max(b for a,b in cost['intervals_us'])*1000-start)/1e6,
                    duration_ms=cost['duration_ms'],impact_ms=cost['impact_ms'],thread_name=cost['thread_name'],
                    rank=cost['rank'],evidence_binding=cost['evidence_binding'],
                    ranges=[dict(start_ms=(a*1000-start)/1e6,end_ms=(b*1000-start)/1e6) for a,b in cost['intervals_us']],
                     evidence_events=[m for m in view.get('evidence_events',[]) if m.get('label')==cost['title']
                                      and m.get('rank',cost['rank'])==cost['rank']],
                     evidence_relations=list(dict.fromkeys(m['id'] for m in view.get('evidence_relation_marks',[])
                         if (m['rank'],m['label'])==(cost['rank'],cost['title'])))) for cost in display_costs])
            view=process_view(row,view)
        converted=dict(row,trace_id=observation.get('trace_id') or row.get('source_id'),
            trace_path=observation.get('trace_path',''),platform=row.get('startup_platform') or 'aosp',
            process_id=observation.get('main_thread_id',observation.get('thread_id')),
            thread_id=observation.get('main_thread_id',observation.get('thread_id')),
            startup_type=observation.get('startup_type') or 'unknown',
            start_us=start/1000,evidence_end_us=end/1000,first_frame_us=None if first is None else first/1000,
            response_us=None if observation.get('response_ns') is None else observation['response_ns']/1000,
            complete_us=None if complete is None else complete/1000,durations_ms=durations,
            milestone_evidence=dict(start=row.get('start_evidence'),response=row.get('response_evidence','not_observed'),
                first_frame=endpoint.get('kind') if first is not None else 'not_observed',
                complete=row.get('completion_evidence','not_observed')),
            flow_analysis=dict(stages=stages,completion_observed='content' in durations),
            startup_causes=costs,startup_display_causes=display_costs,supplementary_explanations=supplements,trace_view=view,
            analysis_diagnostics=_analysis_diagnostics(owned),
            slices=[],execution_tracks=[],startup_comparison=dict(status=row.get('comparison_status','unpaired')))
        converted.pop('optimization_proposals',None)
        converted.pop('native_optimization_proposals',None)
        # Older native envelopes retain desktop facts only in observation.
        # Restore their display fields verbatim; absence is not a failed match.
        for field in ('desktop_association','desktop_platform','desktop_application_process_id',
                      'desktop_application_name','desktop_click_thread_id','desktop_click_process_id'):
            if field not in converted and field in observation:converted[field]=observation[field]
        rows.append(converted)
    applications=[]
    for app in result['applications']:
        applications.append(dict(application_name=(app.get('business_identity') or {}).get('application_name','未知应用'),
            target_count=app['target_startup_count'],baseline_count=app['baseline_startup_count'],
            types=app.get('report_types') or {side:dict(cold=0,warm=0,hot=0,unknown=app[side+'_startup_count']) for side in ('target','baseline')},
            metrics=app.get('report_metrics') or {metric:dict(target=None,baseline=None) for metric in ('response','present','content','first_frame','complete')}))
    return dict(result,startups=rows,applications=applications,findings=[],
        errors=[dict(item,error=item.get('error') or item.get('reason') or '分析证据未完整') for item in result.get('errors',[])])


def render(result):
    from .startup_report import render_startup_report
    return render_startup_report(dict(result,native_startup_schema='native-startup-calculations/1'))
