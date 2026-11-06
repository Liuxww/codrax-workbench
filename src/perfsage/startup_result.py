"""Small, report-ready startup results; full facts live in the Trace cache."""
import hashlib
import json
from .startup_milestones import startup_display_end


def startup_report_view(row):
    """Trim previously saved chart tails without reparsing or mutating results."""
    view=row['trace_view']
    if view.get('process_phase_model'):return view
    duration=min(view['duration_ms'],(startup_display_end(row)-row['start_us'])/1000)
    if duration>=view['duration_ms']:return view
    result=dict(view,duration_ms=duration)
    def clip(items):
        return [dict(item,end_ms=min(duration,item['end_ms']),
                     **({'clipped':True} if item['end_ms']>duration and 'clipped' in item else {})) for item in items
                if item['start_ms']<duration and item['end_ms']>0]
    result['tracks']=[dict(track,events=clip(track['events'])) for track in view.get('tracks',[])]
    for key in ('overview_stages','overview_phases','focus_regions'):
        result[key]=clip(view.get(key,[]))
    result['milestones']=[m for m in view.get('milestones',[]) if m['time_ms']<=duration]
    result['relations']=[r for r in view.get('relations',[])
                         if r['source_ms']<=duration and r['target_ms']<=duration]
    return result


def startup_cost_evidence_targets(row,cost):
    """Use the shared decision's concrete function, including a sleep blocker."""
    tid=cost.get('thread_id')
    if tid is None:tid=row.get('thread_id') if cost['thread_name']=='主线程' else next(
        (t['thread_id'] for t in row.get('execution_tracks',[]) if t['thread_name']==cost['thread_name']),None)
    targets={(str(tid),cost['function_name'])}
    for hypothesis in cost.get('wait_root_causes',[]):
        root=hypothesis;root_tid=tid
        while root.get('sleep_detail'):
            sleep=root['sleep_detail']
            targets.add((str(root_tid),sleep.get('blocked_function')))
            root_tid=sleep.get('blocker_thread_id')
            root=sleep.get('root_cause') or {}
        name=(root.get('function_detail') or {}).get('name')
        if name and root_tid is not None:targets.add((str(root_tid),name))
    return targets


def startup_focus_evidence(row,view):
    """Bind each local cost to already-selected chart facts, never invent spans."""
    costs=row.get('startup_display_causes',[c for p in row.get('flow_analysis',{}).get('stages',[]) for c in p.get('causes',[])])
    origin_us=view.get('start_ns',row['start_us']*1000)/1000
    regions=[]
    for region in view.get('focus_regions',[]):
        if view.get('preview_profile')=='startup_support_evidence/1':
            regions.append(dict(region,evidence_events=[m for m in view.get('evidence_events',[])
                if m.get('label')==region['label'] and
                (m.get('rank') is None or region.get('rank') is None or m['rank']==region['rank'])]))
            continue
        matched=[c for c in costs if c['title']==region['label'] and any(
            b>origin_us+region['start_ms']*1000 and a<origin_us+region['end_ms']*1000
            for a,b in c.get('intervals_us',[]))]
        evidence=[]
        for track in view.get('tracks',[]):
            for cost in matched:
                if cost.get('evidence_binding')=='scope_only':continue
                main=cost['thread_name']=='主线程'
                own=(str(track['thread_key'])==str(cost['thread_id']) if cost.get('thread_id') is not None else
                     str(track['thread_key'])==str(view.get('main_thread_key')) if main else
                        track['thread_name'].split(' · TID ')[0]==cost['thread_name'])
                targets=startup_cost_evidence_targets(row,cost)
                for event in track.get('events',[]):
                    if event['end_ms']<=region['start_ms'] or event['start_ms']>=region['end_ms']:continue
                    if (str(track['thread_key']),event['name']) in targets or (own and
                        (event['name']==cost['function_name'] or (track['kind']=='state' and event['name']==cost['state']))):
                        evidence.append(dict(id=str(event['id']),rank=cost.get('rank',1),label=cost['title']))
        regions.append(dict(region,evidence_events=list({e['id']:e for e in evidence}.values())))
    return dict(view,focus_regions=regions)


def feature_path_keys(row):
    if 'feature_path_keys' in row:
        return set(row['feature_path_keys'])
    return {hashlib.sha256(json.dumps(f['path'],ensure_ascii=False,
                    separators=(',',':')).encode('utf-8')).hexdigest()
            for f in row.get('features', [])}


def startup_pair_evidence(row, view, causes, *, baseline=False):
    """Add comparison witnesses using each side's own clock and saved facts."""
    from .trace_marker_projection import marker_events
    field='baseline_trace_markers' if baseline else 'trace_markers'
    origin_ns=view.get('start_ns',row['start_us']*1000)
    regions=list(view.get('focus_regions') or [])
    for cause in causes:
        markers=cause.get(field) or []
        evidence=marker_events(view,markers,origin_ns=origin_ns,
                               label=cause['root_cause'],rank=cause['rank'])
        if not evidence:
            continue  # A missing baseline witness is not proof of absent work.
        lo=max(0,min(m['start_ns'] for m in markers)-origin_ns)/1e6
        hi=min(view['duration_ms'],(max(m['end_ns'] for m in markers)-origin_ns)/1e6)
        if hi<=lo:continue
        regions.append(dict(label=cause['root_cause'],start_ms=lo,end_ms=hi,
            impact_ms=cause['impact_duration_ms'],rank=cause['rank'],evidence_events=evidence))
    return dict(view,focus_regions=regions)


def compact_startup_result(result, trace_cache=None):
    """Do not mutate the analysis model or discard report-selected evidence.

    Keep the legacy SVG fallback when there is no selected Trace view. Results
    remain independently renderable; cache availability is only needed to
    rebuild charts or rerun analysis, not to read conclusions.
    """
    output=dict(result)
    output['result_storage']=dict(version=1,kind='report_ready',
        trace_cache=str(trace_cache) if trace_cache is not None else None,
        omitted_fields=['features','time_budget','slices','execution_tracks'])
    rows=[]
    for original in result.get('startups', []):
        row=dict(original)
        row['feature_path_keys']=sorted(feature_path_keys(row))
        row.pop('features',None)
        row.pop('time_budget',None)
        if row.get('trace_view'):
            row.pop('slices',None)
            row.pop('execution_tracks',None)
        rows.append(row)
    output['startups']=rows
    return output
