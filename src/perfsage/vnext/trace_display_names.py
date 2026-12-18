"""Resolve chart labels without changing root names or statistical grouping."""
from collections import defaultdict
import re

from ..trace_thread_names import display_thread_name, recover_thread_names
from .lock_owner_trace import mark_lock_owner_relations
from .platform_scope import inferred_application


def recover_application_labels(findings,sources,*,allow_recovery=True):
    """Recover missing display scopes without mutating analysis or copying Trace facts."""
    paths={row['source_id']:row.get('path') for row in sources}
    pending=defaultdict(set);resolved={}
    def valid(value):return str(value or '').strip() not in ('','<...>')
    for row in findings:
        scope=row.get('scope') or {}
        if scope.get('frame_application') or any(valid(scope.get(key)) for key in ('application','app','app_name')):continue
        facts=row.get('result') or {};tid=row.get('thread_id');source=row.get('source_id')
        name=next((str(value) for value in (scope.get('application_name'),scope.get('process_name'),
                                          facts.get('process_name'),facts.get('thread_name')) if valid(value)),None)
        if not name:
            window=facts.get('frame_trace_window') or {}
            name=next((track.get('thread_name') for track in window.get('tracks') or []
                       if str(track.get('thread_key'))==str(tid) and valid(track.get('thread_name'))),None)
        if name:resolved[(source,tid)]=name
        elif tid is not None:pending[source].add(tid)
    if allow_recovery:
        for source,tids in pending.items():
            for tid,name in recover_thread_names(paths.get(source),tids,{}).items():
                if name!='线程 %s'%tid:resolved[(source,tid)]=name
    output=[]
    for row in findings:
        scope=row.get('scope') or {}
        if any(valid(scope.get(key)) for key in ('application','app','app_name')):
            output.append(row);continue
        name=inferred_application(scope) if scope.get('frame_application') else resolved.get((row.get('source_id'),row.get('thread_id')))
        if not name:name='应用未识别（线程 TID %s）'%row.get('thread_id','未知')
        scope=dict(scope)
        for key in ('application','app','app_name'):
            if not valid(scope.get(key)):scope.pop(key,None)
        scope['application']=name
        output.append(dict(row,scope=scope))
    return output


def pending_name_refs(frames,findings,sources):
    paths = {row['source_id']: row.get('path') for row in sources}
    pending = defaultdict(list)
    for frame in frames:
        evidence = frame.get('trace_evidence') or {}
        for side in ('target', 'baseline'):
            window = evidence.get(side) or {}
            finding = findings.get(frame.get('frame_key')) or {}
            if side == 'baseline':
                from .paired_frame_report import frame_comparison
                finding = findings.get(frame_comparison(finding.get('comparison')).get('baseline_observation_id')) or {}
            path = paths.get(finding.get('source_id'))
            for cause in (frame.get(side) or {}).get('analysis_results') or []:
                for owner in cause.get('lock_owners') or []:
                    if str(owner.get('thread_name') or '').strip() in ('','<...>'):
                        pending[path].append((owner['thread_id'],owner))
            for track in window.get('tracks') or []:
                name = str(track.get('thread_name') or '').strip()
                if (name in ('', '<...>', str(track.get('thread_key'))) or
                        re.fullmatch(r'线程\s*\d+', name)):
                    try:
                        tid = int(track['thread_key'])
                    except (ValueError, TypeError, KeyError):
                        track['thread_name'] = display_thread_name(None, track.get('thread_key', '?'))
                    else:
                        pending[path].append((tid, track))
    return pending


def resolve_frame_trace_names(frames, findings, sources, name_cache=None,*,allow_recovery=True,pending=None):
    if pending is None:pending=pending_name_refs(frames,findings,sources)
    # One source scan for all missing labels, including repeated frame tracks.
    for path, tracks in pending.items():
        requested={tid for tid,_ in tracks}
        cached=dict((name_cache or {}).get(path,{}))
        missing=requested-cached.keys()
        if missing:
            if not allow_recovery:raise ValueError('prepared thread names are incomplete')
            cached.update(recover_thread_names(path,missing,{}))
        if name_cache is not None:name_cache[path]=cached
        names={tid:cached[tid] for tid in requested}
        for tid, track in tracks:
            track['thread_name'] = names[tid]
    for frame in frames:
        finding = findings.get(frame.get('frame_key')) or {}
        for side in ('target', 'baseline'):
            window = (frame.get('trace_evidence') or {}).get(side) or {}
            names = {str(track.get('thread_key')): track.get('thread_name')
                     for track in window.get('tracks') or []}
            for cause in (frame.get(side) or {}).get('analysis_results') or []:
                for owner in cause.get('lock_owners') or []:
                    names.setdefault(str(owner['thread_id']),owner.get('thread_name') or display_thread_name(None,owner['thread_id']))
            for cause in (frame.get(side) or {}).get('analysis_results') or []:
                detailed_owners={row.get('thread_id') for row in cause.get('owner_analysis') or []}
                for event in cause.get('lock_events') or []:
                    if event.get('owner_tid') is not None:
                        tid=event['owner_tid']
                        event['owner_thread_name']=names.get(str(tid)) or display_thread_name(None,tid)
                for owner in cause.get('lock_owners') or []:
                    tid=owner['thread_id']
                    if tid is None:continue
                    owner['thread_name']=names.get(str(tid)) or display_thread_name(None,tid)
                    if cause.get('lock_dependency_analysis') or tid in detailed_owners:continue
                    states=owner.get('states_ns') or {}
                    role='关联阻塞线程' if owner.get('owner_source')=='wakeup_edge' else '持锁线程'
                    detail='%s %s（TID %s）' % (role,owner['thread_name'],tid)
                    if owner.get('activity_status')=='observed':
                        detail+='，锁等待期间 Runnable %.3f ms、Running %.3f ms' % (
                            states.get('runnable',0)/1e6,states.get('running',0)/1e6)
                    else:
                        reason={'owner_process_or_lifetime_unconfirmed':'持锁者进程或线程生命周期未确认，需要核对线程ID映射',
                                'linux_owner_tid_unconfirmed':'未确认Linux线程ID',
                                'owner_query_budget':'本轮持锁者查询预算已用完',
                                'no_observed_blocking_interval':'该点位内没有已观测阻塞区间'}.get(owner.get('activity_reason'),'锁等待期间的调度证据未取得')
                        detail+='，'+reason
                    if (not str(cause.get('root_cause_id') or '').startswith('scheduler_repeated_') and
                            detail not in (cause.get('evidence') or '')):
                        cause['evidence']=(cause.get('evidence') or '')+'；'+detail
            for relation in window.get('relations') or []:
                if relation.get('kind') == 'wakeup' and '<...>' in str(relation.get('label')):
                    relation['label'] = '%s 唤醒 %s' % (
                        names.get(str(relation.get('source_thread')), relation.get('source_thread')),
                        names.get(str(relation.get('target_thread')), relation.get('target_thread')))
            from .paired_frame_report import frame_comparison
            own_finding = finding if side == 'target' else findings.get(
                frame_comparison(finding.get('comparison')).get('baseline_observation_id')) or {}
            mark_lock_owner_relations(window,own_finding.get('start_ns',0),
                                      (frame.get(side) or {}).get('analysis_results') or [])
            for hypothesis in own_finding.get('hypotheses') or []:
                detail = hypothesis.get('sleep_detail') or {}
                if detail.get('blocker_thread_name') != '<...>':
                    continue
                name = names.get(str(detail.get('blocker_thread_id')))
                if name:
                    # Chart captions are display labels; statistical roots stay intact.
                    window['evidence_cause'] = str(window.get('evidence_cause') or '').replace('<...>', name)
                    for cause in window.get('evidence_causes') or []:
                        cause['title'] = str(cause.get('title') or '').replace('<...>', name)
