"""Discover local jank increases hidden by operation-level cancellation."""
from collections import defaultdict
from .analysis_intervals import locate_frames
from .analysis_state import fingerprint
from .diagnosis_orchestrator import _frame_key
from .problem_impact import estimate_impact


def interval_findings(data, scope, mode):
    if mode!='difference': return []
    grouped={}; sequences={}
    for side in ('target','baseline'):
        locations,_=locate_frames(data[side+'_frames'],data[side+'_events'])
        grouped[side]=defaultdict(list)
        # Include empty intervals in sequence checking; frame occupancy alone
        # cannot establish that lifecycle/click ordinals are comparable.
        streams=defaultdict(list)
        for event in data[side+'_events']:
            kind=event.get('type') if event.get('status')=='input' else event.get('status')
            family='interaction' if kind in ('click','swipe') else 'lifecycle' if kind in ('start','resume','pause','stop') else None
            if family and event.get('thread_name') and isinstance(event.get('timestamp'),(int,float)):
                streams[(event['thread_name'],family)].append((event['timestamp'],kind))
        sequences[side]={key:tuple(kind for _,kind in sorted(values))
                         for key,values in streams.items() if len({t for t,_ in values})==len(values)}
        for row in data[side+'_frames']:
            for family,location in locations[_frame_key(row)].items():
                key=(row.get('process_name'),family,location['kind'],location['ordinal'])
                grouped[side][key].append(row)
    findings=[]
    for key,rows in grouped['target'].items():
        owner,family,kind,ordinal=key
        stream=(owner,family)
        if stream not in sequences['target'] or sequences['target'][stream]!=sequences['baseline'].get(stream): continue
        baseline=grouped['baseline'].get(key)
        if not baseline: continue  # Missing occupancy is not zero jank.
        target_keys=[_frame_key(r) for r in rows if _frame_key(r) in data['target_jank_keys']]
        base_count=sum(_frame_key(r) in data['baseline_jank_keys'] for r in baseline)
        if len(target_keys)<=base_count: continue
        evidence=dict(interval_type=family,event_kind=kind,event_ordinal=ordinal,
            target_frames=len(rows),baseline_frames=len(baseline),target_janks=len(target_keys),baseline_janks=base_count)
        findings.append(dict(problem_id=fingerprint(['interval_jank_v1',scope,key]),scope=scope,
            result_type='phenomenon',title='第%d次%s之后的区间丢帧增加' % (ordinal,kind),
            interval_evidence=evidence,evidence=[],
            impact=estimate_impact(target_keys,[],mode),root_causes=[],
            action=None,description='同事件顺序区间的丢帧数量差异；不证明区间业务量相同或具体根因。'))
    return findings


def aggregate_interval_findings(findings, mode='difference'):
    """Combine the same event interval across independent executions."""
    groups=defaultdict(list)
    for finding in findings:
        scope=finding.get('scope',{})
        evidence=finding.get('interval_evidence',{})
        key=(scope.get('app_name'),scope.get('test_scene_name'),scope.get('operation_ordinal'),
             evidence.get('interval_type'),evidence.get('event_kind'),evidence.get('event_ordinal'))
        groups[key].append(finding)
    output=[]
    for key,items in groups.items():
        first=dict(items[0])
        if len(items)==1:
            output.append(first); continue
        members=sorted({frame for item in items for frame in item['impact']['affected_frame_keys']})
        evidence=dict(first['interval_evidence'])
        fields=('target_frames','baseline_frames','target_janks','baseline_janks')
        for field in fields:
            evidence[field]=sum(item['interval_evidence'].get(field,0) for item in items)
        evidence['execution_count']=len(items)
        evidence['by_execution']=[dict(execution_id=item.get('scope',{}).get('test_scene_trial_id'),
            **{field:item['interval_evidence'].get(field,0) for field in fields}) for item in items]
        first.update(problem_id=fingerprint(['interval_jank_aggregate_v1',key]),
            scope={name:value for name,value in first.get('scope',{}).items()
                   if name!='test_scene_trial_id'}, interval_evidence=evidence,
            impact=estimate_impact(members,[],mode),
            discovery_locations=[dict(problem_id=item.get('problem_id'),scope=item.get('scope',{}),
                frame_keys=item['impact']['affected_frame_keys']) for item in items])
        output.append(first)
    return output
