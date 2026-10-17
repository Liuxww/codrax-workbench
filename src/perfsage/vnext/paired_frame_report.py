"""Present measured pair differences without changing root-cause decisions."""
from ..trace_marker_projection import marker_events


def frame_comparison(comparison):
    """Project a single native correspondence, never choose a cohort member."""
    view=dict(comparison or {})
    match=view.get('frame_match') or {}
    identity=match.get('baseline_observation_id')
    if identity and match.get('status') in ('baseline_jank','baseline_normal'):
        declared=view.get('baseline_observation_id')
        members=view.get('baseline_observation_ids')
        if (declared is not None and declared!=identity) or (members is not None and members!=[identity]):
            raise ValueError('conflicting native frame correspondence identity')
        view.update(baseline_observation_id=identity,frame_match_status=match['status'],
            frame_match_score=match.get('score'),frame_match_reasons=match.get('reasons') or [],
            frame_match_reason_summary=match.get('reason_summary'))
    return view


def conclusion_mode(differences):
    """Measured changes alone cannot explain a regression causally."""
    return ('difference' if any(row.get('status') == 'supported'
                               and row.get('causal_claim') is True
                               for row in differences) else 'target')


def project_causes(target, charts, causes=None):
    """Project the upstream joint investigation; never decide causes in HTML."""
    if causes is None:
        investigation = (target.get('comparison') or {}).get('investigation') or {}
        causes = investigation.get('causes') or []
    from ..analysis.conclusion_merge import merge_conclusions
    causes=[dict(cause,rank=index+1) for index,cause in enumerate(merge_conclusions(causes,target))]
    for cause in causes:
        for side, field in (('target', 'trace_markers'), ('baseline', 'baseline_trace_markers')):
            window = (charts or {}).get(side)
            if not window:
                continue
            origin = window.get('start_ns', target['start_ns'])
            for mark in marker_events(window, cause.get(field) or [], origin_ns=origin,
                                      label=cause['root_cause'], rank=cause['rank']):
                marks = window.setdefault('evidence_events', [])
                if mark not in marks:
                    marks.append(mark)
    return causes


def _mark(window, name, label, rank, finding):
    if not window:
        return
    marks = window.setdefault('evidence_events', [])
    origin = window.get('start_ns', finding['start_ns'])
    for track in window.get('tracks') or []:
        if track.get('kind') != 'slice':
            continue
        for event in track.get('events') or []:
            start = origin + float(event.get('start_ms') or 0) * 1e6
            end = origin + float(event.get('end_ms') or 0) * 1e6
            if (event.get('name') == name and event.get('id') is not None
                    and start < finding['end_ns'] and end > finding['start_ns']):
                marks.append(dict(id=event['id'], label=label, rank=rank))


def project_difference(target, baseline, charts):
    """Use pair measurements, not the target's conclusions as fake differences.

    Wall times are inclusive and must not be added together as causal impact.
    Absence in sampled facts is not proof that a function never ran.
    """
    comparison = target.get('comparison') or {}
    td = (target['end_ns'] - target['start_ns']) / 1e6
    bd = (baseline['end_ns'] - baseline['start_ns']) / 1e6
    rows = [dict(root_cause='目标帧与基线帧耗时差异', root_cause_id='paired_duration',
                 rank=1, evidence='目标 %.2f ms，基线 %.2f ms，差值 %+.2f ms。' % (td, bd, td-bd))]
    for side, finding in (('target', target), ('baseline', baseline)):
        window = (charts or {}).get(side)
        if not window:
            continue
        roots = [event for track in window.get('tracks') or []
                 if track.get('kind') == 'slice' and str(track.get('thread_key')) == str(finding.get('thread_id'))
                 for event in track.get('events') or []
                 if str(event.get('name') or '').startswith(
                     ('doFrame ', 'Choreographer#doFrame', 'H:ReceiveVsync', 'H:OnVsyncEvent'))]
        for event in roots:
            _mark(window, event['name'], '配对帧 · 耗时差异', 1, finding)
    states = []
    ts = (target.get('result') or {}).get('states_ns') or {}
    bs = (baseline.get('result') or {}).get('states_ns') or {}
    for name in sorted(set(ts) & set(bs), key=lambda name: -(ts[name]-bs[name])):
        if abs(ts[name]-bs[name]) >= 1e6:
            states.append('%s：目标 %.2f / 基线 %.2f ms，差值 %+.2f ms' %
                          (name, ts[name]/1e6, bs[name]/1e6, (ts[name]-bs[name])/1e6))
    if states:
        rows[0]['evidence'] += ' 调度状态：' + '；'.join(states)
    candidates = sorted(comparison.get('function_deltas') or [],
                        key=lambda row: -row.get('wall_delta_ns', 0))
    # Prefer leaf/inner work: frame-root wall time merely repeats the duration.
    candidates = [row for row in candidates if row.get('wall_delta_ns', 0) >= 1e6
                  and not str(row.get('function', '')).startswith(
                      ('doFrame ', 'Choreographer#doFrame', 'H:ReceiveVsync', 'H:OnVsyncEvent'))][:3]
    for item in candidates:
        name = item['function']
        rank = len(rows)+1
        evidence = ('%s：目标观测 %.2f ms / %d 次，基线观测 %.2f ms / %d 次，'
                    '区间耗时差值 %+.2f ms。函数区间可嵌套，不累加为根因影响；'
                    '基线未观测不等同于不存在。') % (
                        name, item['target_wall_ns']/1e6, item['target_calls'],
                        item['baseline_wall_ns']/1e6, item['baseline_calls'], item['wall_delta_ns']/1e6)
        rows.append(dict(root_cause=name+'耗时差异', root_cause_id='paired_function', rank=rank,
                         evidence=evidence))
        for side, finding in (('target', target), ('baseline', baseline)):
            _mark((charts or {}).get(side), name, name+' · 两帧差异', rank, finding)
    for row in rows:
        row['causal_claim'] = False
    return rows
