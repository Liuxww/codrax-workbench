"""Compact display of saved supply intervals; no Trace queries or root decisions."""
from ..trace_clock import measurement_ns
import math


def _finite(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def _sleep_investigation(finding):
    return (finding.get('sleep_investigation') or
            (finding.get('native_frame_work_facts') or {}).get('sleep_investigation') or
            (finding.get('result') or {}).get('sleep_investigation') or {})


def _saved_blockers(finding,depth=0):
    if depth>=8:return
    investigation=_sleep_investigation(finding)
    top=investigation.get('top_blocker') or {}
    for blocker in investigation.get('blocker_ranking') or []:
        saved=blocker.get('result') or (top.get('result') if top.get('thread_id')==blocker.get('thread_id') else {}) or {}
        yield blocker,saved
        yield from _saved_blockers(saved,depth+1)


def _published_contexts(finding,causes):
    """Follow only dependency roots exposed by the final conclusion details."""
    source=finding.get('source_id')
    native={row['id']:row for row in [finding.get('primary_conclusion') or {}]+list(finding.get('hypotheses') or [])
            if row.get('id')}
    seen=set()
    def walk(row,owner,tid,rank,dependency=False,depth=0):
        if not isinstance(row,dict) or depth>=8:return
        root=row.get('state_hypothesis') or native.get(row.get('native_decision_id')) or row
        if (row.get('source_id',source)!=source or root.get('source_id',source)!=source or
                owner.get('source_id',source)!=source or root.get('status','supported')!='supported'):return
        tid=root.get('thread_id',row.get('thread_id',tid))
        if not dependency and tid!=finding.get('thread_id'):return
        key=id(owner),root.get('id') or id(root),tid,rank,dependency
        if key in seen:return
        seen.add(key)
        yield root,owner,tid,rank,dependency
        detail=root.get('sleep_detail') or row.get('sleep_detail') or {}
        child=detail.get('root_cause');worker=detail.get('blocker_thread_id')
        if isinstance(child,dict) and type(worker) is int:
            investigation=_sleep_investigation(owner);top=investigation.get('top_blocker') or {}
            for blocker in investigation.get('blocker_ranking') or []:
                if blocker.get('thread_id')!=worker or blocker.get('contribution_ns',0)<=0:continue
                saved=blocker.get('result') or (top.get('result') if top.get('thread_id')==worker else {}) or {}
                if saved.get('thread_id',worker)==worker:
                    yield from walk(child,saved,worker,rank,True,depth+1)
                break
        for chain in row.get('blocking_chain') or root.get('blocking_chain') or []:
            saved=chain.get('result') or {};worker=chain.get('thread_id')
            if type(worker) is not int or saved.get('thread_id',worker)!=worker:continue
            for selected in [saved.get('primary_conclusion') or {}]+list(saved.get('hypotheses') or []):
                if selected.get('status')=='supported':
                    yield from walk(selected,saved,worker,rank,True,depth+1)
    for cause in causes:
        yield from walk(cause,finding,finding.get('thread_id'),cause.get('rank',1))


def _supply_owner(finding,owner,tid):
    """Resolve compact published lock details to their saved, exact scope facts."""
    if (owner.get('resource_context') or {}).get('frequency_supply'):return owner
    bounds=owner.get('start_ns'),owner.get('end_ns')
    if not all(type(stamp) is int for stamp in bounds):return owner
    for blocker,saved in _saved_blockers(finding):
        if (blocker.get('thread_id')==tid and saved.get('thread_id',tid)==tid and
                saved.get('source_id',finding.get('source_id'))==finding.get('source_id') and
                (saved.get('start_ns'),saved.get('end_ns'))==bounds):return saved
    return owner


def _project_thread_supply_band(chart,finding,causes,*,supply=None,label=None,dependency=False,observation=False):
    if not isinstance(chart,dict):return chart
    def same_thread(row):
        native=row.get('state_hypothesis') or row
        scope=native.get('scope_identity') or {}
        if native.get('source_id',row.get('source_id',finding.get('source_id')))!=finding.get('source_id'):return False
        return native.get('thread_id',scope.get('thread_id',row.get('thread_id',finding.get('thread_id'))))==finding.get('thread_id')
    cause=next((row for row in causes if row.get('root_cause_id')=='cpu_supply' and
        row.get('root_cause_scope') not in ('dependency','blocking_dependency') and
        row.get('status','supported')=='supported' and same_thread(row)),None)
    if cause is None:return chart
    source=finding.get('source_id');tid=finding.get('thread_id')
    if not source or chart.get('source_id')!=source or type(tid) is not int:return chart
    facts=finding.get('native_frame_work_facts') or {}
    supply=supply if supply is not None else (facts.get('resource_context') or {}).get('frequency_supply') or {}
    if supply.get('schema')!='cpu-frequency-supply/1':return chart
    start=chart.get('start_ns');duration=chart.get('duration_ms')
    if type(start) is not int or not _finite(duration) or duration<=0:return chart
    lo=max(start,finding.get('start_ns',start))
    end=start+measurement_ns(duration)
    hi=min(end,finding.get('end_ns',end))
    quantum=max(1000,math.ceil((end-start)/920000))*1000
    intervals=[];previous=-1
    for row in supply.get('intervals') or []:
        a=row.get('start_ns');b=row.get('end_ns');cpu=row.get('cpu')
        values=[row.get(key) for key in ('frequency','reference_frequency','compute_scale','compute_ratio')]
        if type(a) is not int or type(b) is not int or type(cpu) is not int or cpu<0 or b<=a:
            continue
        if a<previous:return chart  # Ambiguous saved overlaps cannot become a display fact.
        previous=b
        if not all(_finite(value) for value in values):continue
        frequency,reference,scale,ratio=values
        if frequency<=0 or reference<=0 or not 0<=scale<=1 or not 0<=ratio<=1:continue
        left=max(lo,a);right=min(hi,b)
        if right>left:intervals.append(dict(start=left,end=right,cpu=cpu,frequency=frequency,
            reference=reference,scale=scale,ratio=ratio))
    if not intervals:return chart
    groups=[]
    def compatible(a,b):
        return a['end']==b['start'] and all(a[key]==b[key] for key in ('cpu','reference','scale'))
    def append(row):
        if groups and compatible(groups[-1],row) and (
                groups[-1]['end']-groups[-1]['start']<quantum or row['end']-row['start']<quantum):
            # A completed millisecond group accepts only a short final tail,
            # not an unlimited chain of short changes.
            if groups[-1]['end']-groups[-1]['start']>=quantum and not row.get('tail'):
                groups.append(row);return
            old=groups[-1];old['end']=row['end'];old['frequency_sum']+=row['frequency_sum']
            old['ratio_sum']+=row['ratio_sum'];old['count']+=row['count']
            old['min_frequency']=min(old['min_frequency'],row['min_frequency'])
            old['max_frequency']=max(old['max_frequency'],row['max_frequency'])
        else:groups.append(row)
    for i,row in enumerate(intervals):
        span=row['end']-row['start']
        tail=i+1==len(intervals) or not compatible(row,intervals[i+1])
        append(dict(row,frequency_sum=span*row['frequency'],ratio_sum=span*row['ratio'],
            min_frequency=row['frequency'],max_frequency=row['frequency'],count=1,tail=tail))
    segments=[]
    for row in groups:
        span=row['end']-row['start'];ratio=row['ratio_sum']/span
        segments.append(dict(start_ms=(row['start']-start)/1e6,end_ms=(row['end']-start)/1e6,
            cpu=row['cpu'],frequency=row['frequency_sum']/span,reference_frequency=row['reference'],
            min_frequency=row['min_frequency'],max_frequency=row['max_frequency'],
            compute_scale=row['scale'],compute_ratio=ratio,samples=row['count'],
            estimated_impact_ms=int((span-row['ratio_sum'])/1000)/1000))
    unknown=[];index=0
    for track in chart.get('tracks') or []:
        if track.get('kind')!='state' or str(track.get('thread_key'))!=str(tid):continue
        for event in track.get('events') or []:
            if str(event.get('name','')).lower()!='running':continue
            left=max(lo,start+measurement_ns(event['start_ms']));right=min(hi,start+measurement_ns(event['end_ms']))
            if right<=left:continue
            while index<len(intervals) and intervals[index]['end']<=left:index+=1
            cursor=left;position=index
            while position<len(intervals) and intervals[position]['start']<right:
                item=intervals[position]
                if item['start']>cursor:unknown.append((cursor,min(right,item['start'])))
                cursor=max(cursor,item['end']);position+=1
            if cursor<right:unknown.append((cursor,right))
    impact=cause.get('impact_duration_ns')
    if not _finite(impact):impact=measurement_ns(cause.get('impact_duration_ms') or 0)
    band=dict(schema='saved-supply-band/1',source_id=source,thread_id=tid,rank=cause.get('rank',1),
        total_impact_ms=measurement_ns(impact,1)/1e6,aggregation_ms=quantum/1e6,original_segments=len(intervals),
        segments=segments,unknown=[dict(start_ms=(a-start)/1e6,end_ms=(b-start)/1e6) for a,b in unknown])
    if label:band['label']=label
    if label=='限频':band['unknown']=[]
    if dependency:band['impact_scope']='dependency'
    if observation:band['observation_only']=True
    previous_bands=[row for row in chart.get('supply_bands') or []
        if (row.get('source_id'),row.get('thread_id'),row.get('label'))!=(source,tid,label)]
    result=dict(chart,supply_bands=previous_bands+[band])
    # A newly projected witness locates its owning cause on an actual lane.
    # Stale saved bands and observation-only context cannot locate another root.
    if not observation and any(str(track.get('thread_id',track.get('thread_key')))==str(tid)
                               for track in chart.get('tracks') or []):
        entries=chart.get('evidence_causes') or []
        if any(entry.get('unlocated') and entry.get('rank')==band['rank'] for entry in entries):
            entries=[dict(entry) for entry in entries]
            for entry in entries:
                if entry.get('rank')==band['rank']:entry.pop('unlocated',None)
            result=dict(result,evidence_causes=entries)
    return result


def project_supply_bands(chart,finding,causes):
    """Keep saved main/render/blocker estimates on their own original tracks.

    This only adapts saved verdicts and frequency witnesses for display. It
    neither admits a new root nor adds estimates across dependency threads.
    """
    # Bind legacy unscoped causes before visiting component threads, so a
    # render track cannot inherit the main thread's saved impact estimate.
    if isinstance(chart,dict):
        causes=[dict(row,thread_id=row.get('thread_id',finding.get('thread_id'))) for row in causes]
    result=_project_thread_supply_band(chart,finding,causes)
    if not isinstance(chart,dict) or not finding.get('source_id'):return result
    source=finding['source_id']
    for component in finding.get('frame_components') or []:
        saved=component.get('finding') or {}
        if saved.get('source_id')==source:
            result=project_supply_bands(result,saved,causes)
    contexts=list(_published_contexts(finding,causes))
    explanations=[]
    for root,owner,tid,rank,dependency in contexts:
        explanations.append((root,owner,rank,dependency))
        explanations.extend((row,owner,rank,True) for row in root.get('dependency_supply_evidence') or [])
    for explanation,owner,rank,dependency in explanations:
        kind=explanation.get('root_cause_id')
        if (kind not in ('resource_frequency_cap','frequency_ramp_delay') or
                explanation.get('status')!='supported' or
                explanation.get('source_id',source)!=source):continue
        tid=explanation.get('thread_id')
        dependency=dependency or bool(explanation.get('investigation_parent'))
        if not dependency and tid!=finding.get('thread_id'):continue
        selection=chart.get('preview_selection') or {}
        if selection.get('authoritative') is True and tid not in (
                (selection.get('fixed_thread_ids') or [])+(selection.get('causal_thread_ids') or [])):continue
        detail=explanation.get('investigation_detail') or {}
        intervals=[]
        for row in detail.get('intervals') or []:
            a=row.get('start_ns');b=row.get('end_ns');saved=row.get('saved_ns')
            if type(a) is not int or type(b) is not int or b<=a or not _finite(saved) or not 0<=saved<=b-a:continue
            # A display ratio of the native saved contribution, not a new
            # counterfactual model or a re-evaluation of the frequency limit.
            intervals.append(dict(row,compute_ratio=1-saved/(b-a)))
        amount=detail.get('saved_ns')
        if not _finite(amount):continue
        cause=dict(root_cause_id='cpu_supply',thread_id=tid,
            impact_duration_ns=amount,rank=rank)
        scoped=dict(finding,thread_id=tid,start_ns=explanation.get('start_ns',finding.get('start_ns')),
            end_ns=explanation.get('end_ns',finding.get('end_ns')))
        if dependency:
            # The base bar uses saved worker facts even if its primary root is
            # work/IO rather than supply. Frequency evidence owns the outline.
            workers=([(dict(thread_id=tid),_supply_owner(finding,owner,tid))]
                if owner.get('thread_id')==tid else _saved_blockers(owner))
            for blocker,saved in workers:
                if blocker.get('thread_id')!=tid or saved.get('source_id',source)!=source:continue
                scoped=dict(scoped,native_frame_work_facts=dict(resource_context=saved.get('resource_context') or {}))
                result=_project_thread_supply_band(result,scoped,[dict(cause,impact_duration_ns=0)],
                    label='阻塞链算力供给',dependency=True,observation=True)
                break
        elif not any(b.get('thread_id')==tid and b.get('label') not in ('限频','提频慢')
                     for b in result.get('supply_bands') or []):
            result=_project_thread_supply_band(result,scoped,[dict(cause,impact_duration_ns=0)],
                label='算力供给',observation=True)
        result=_project_thread_supply_band(result,scoped,[cause],
            supply=dict(schema='cpu-frequency-supply/1',intervals=intervals),
            label='限频' if kind=='resource_frequency_cap' else '提频慢',dependency=dependency)
    for root,saved,tid,rank,dependency in contexts:
        if not dependency:continue
        selection=chart.get('preview_selection') or {}
        if selection.get('authoritative') is True and tid not in (
                (selection.get('fixed_thread_ids') or [])+(selection.get('causal_thread_ids') or [])):continue
        if (root.get('mechanism')!='cpu_supply' or root.get('status')!='supported' or
                type(tid) is not int or
                saved.get('thread_id',tid)!=tid or saved.get('source_id',source)!=source):continue
        saved=_supply_owner(finding,saved,tid)
        scoped=dict(saved,source_id=source,thread_id=tid,
            native_frame_work_facts=dict(resource_context=saved.get('resource_context') or {}))
        cause=dict(root,root_cause_id='cpu_supply',thread_id=tid,
            rank=rank)
        result=_project_thread_supply_band(result,scoped,[cause],label='阻塞链供给不足',dependency=True)
    if isinstance(result,dict) and result.get('supply_bands'):
        bands=result['supply_bands']
        actual={b['thread_id'] for b in bands if not b.get('observation_only') and
                b.get('label') not in ('限频','提频慢')}
        filtered=[b for b in bands if not b.get('observation_only') or b['thread_id'] not in actual]
        if len(filtered)!=len(bands):result=dict(result,supply_bands=filtered)
    return result
