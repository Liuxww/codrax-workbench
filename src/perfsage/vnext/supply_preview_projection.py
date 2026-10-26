"""Compact display of saved supply intervals; no Trace queries or root decisions."""
import math


def _finite(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def _project_thread_supply_band(chart,finding,causes,*,supply=None,label=None,dependency=False):
    if not isinstance(chart,dict):return chart
    def same_thread(row):
        native=row.get('state_hypothesis') or row
        scope=native.get('scope_identity') or {}
        if native.get('source_id',row.get('source_id',finding.get('source_id')))!=finding.get('source_id'):return False
        return native.get('thread_id',scope.get('thread_id',row.get('thread_id',finding.get('thread_id'))))==finding.get('thread_id')
    cause=next((row for row in causes if row.get('root_cause_id')=='cpu_supply' and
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
    hi=min(start+round(duration*1e6),finding.get('end_ns',start+round(duration*1e6)))
    quantum=max(1_000_000,math.ceil(duration*1e6/920))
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
            estimated_impact_ms=(span-row['ratio_sum'])/1e6))
    unknown=[];index=0
    for track in chart.get('tracks') or []:
        if track.get('kind')!='state' or str(track.get('thread_key'))!=str(tid):continue
        for event in track.get('events') or []:
            if str(event.get('name','')).lower()!='running':continue
            left=max(lo,start+round(event['start_ms']*1e6));right=min(hi,start+round(event['end_ms']*1e6))
            if right<=left:continue
            while index<len(intervals) and intervals[index]['end']<=left:index+=1
            cursor=left;position=index
            while position<len(intervals) and intervals[position]['start']<right:
                item=intervals[position]
                if item['start']>cursor:unknown.append((cursor,min(right,item['start'])))
                cursor=max(cursor,item['end']);position+=1
            if cursor<right:unknown.append((cursor,right))
    impact=cause.get('impact_duration_ns')
    if not _finite(impact):impact=(cause.get('impact_duration_ms') or 0)*1e6
    band=dict(schema='saved-supply-band/1',source_id=source,thread_id=tid,rank=cause.get('rank',1),
        total_impact_ms=impact/1e6,aggregation_ms=quantum/1e6,original_segments=len(intervals),
        segments=segments,unknown=[dict(start_ms=(a-start)/1e6,end_ms=(b-start)/1e6) for a,b in unknown])
    if label:band['label']=label
    if label=='限频':band['unknown']=[]
    if dependency:band['impact_scope']='dependency'
    previous_bands=[row for row in chart.get('supply_bands') or []
        if (row.get('source_id'),row.get('thread_id'),row.get('label'))!=(source,tid,label)]
    return dict(chart,supply_bands=previous_bands+[band])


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
    for explanation in finding.get('native_frame_explanations') or []:
        if (explanation.get('root_cause_id')!='resource_frequency_cap' or
                explanation.get('status')!='supported' or
                explanation.get('thread_id')!=finding.get('thread_id')):continue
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
        cause=dict(root_cause_id='cpu_supply',thread_id=finding['thread_id'],
            impact_duration_ns=amount,rank=explanation.get('rank',1))
        result=_project_thread_supply_band(result,finding,[cause],
            supply=dict(schema='cpu-frequency-supply/1',intervals=intervals),label='限频')
    for blocker in (finding.get('sleep_investigation') or {}).get('blocker_ranking') or []:
        saved=blocker.get('result') or {}
        root=next((h for h in [saved.get('primary_conclusion') or {}]+list(saved.get('hypotheses') or [])
            if h.get('mechanism')=='cpu_supply' and h.get('status')=='supported'),{})
        tid=blocker.get('thread_id')
        selection=chart.get('preview_selection') or {}
        if selection.get('authoritative') is True and tid not in (
                (selection.get('fixed_thread_ids') or [])+(selection.get('causal_thread_ids') or [])):continue
        if (root.get('mechanism')!='cpu_supply' or root.get('status')!='supported' or
                not blocker.get('contribution_ns',0)>0 or type(tid) is not int or
                saved.get('thread_id',tid)!=tid or saved.get('source_id',source)!=source):continue
        scoped=dict(saved,source_id=source,thread_id=tid,
            native_frame_work_facts=dict(resource_context=saved.get('resource_context') or {}))
        cause=dict(root,root_cause_id='cpu_supply',thread_id=tid)
        result=_project_thread_supply_band(result,scoped,[cause],label='阻塞链供给不足',dependency=True)
    return result
