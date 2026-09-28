"""Cross-frame root-cause validation.

Scheduler states are clues used by per-frame investigation, never application-
level findings. Once a concrete frame cause is established, this module carries
that hypothesis across the remaining frames and reports its verified extent.
"""
from collections import defaultdict
from statistics import median

from .anomaly import normalize_name
from .contracts import stable_id
from .investigation import normalize_caller_symbol,normalize_thread_name


VERSION='cross-frame-root-cause/2'
_VOLATILE_SCOPE={'do_frame_vsync_id','vsync_id','frame_vsync_id','frame_number',
                 'declared_jank_frames','severity_window_ns','detector_window_start_ns',
                 'detector_window_end_ns','do_frame_start_ns','do_frame_end_ns','detector',
                 'threshold_ms','refresh_hz','missed_refresh_opportunities','equivalent_refresh_periods',
                 'analysis_window_basis','startup_phase'}


def _scope(row):
    return {str(key):value for key,value in (row.get('scope') or {}).items()
            if key not in _VOLATILE_SCOPE and value not in (None,'')}


def _scope_key(row):
    return tuple(sorted((key,str(value)) for key,value in _scope(row).items()))


def _nested(hypothesis):
    if hypothesis.get('mechanism')!='sleep_dependency':return hypothesis
    return (hypothesis.get('sleep_detail') or {}).get('root_cause') or {}


def _signature(hypothesis):
    """Return the identity of a concrete cause, or None for a shallow clue."""
    mechanism=hypothesis.get('mechanism')
    if hypothesis.get('status')!='supported':return None
    if mechanism=='sleep_dependency':
        detail=hypothesis.get('sleep_detail') or {};root=detail.get('root_cause') or {}
        nested=_signature(root)
        if not nested:return None
        return (mechanism,normalize_name(detail.get('blocked_function') or ''),
                normalize_thread_name(detail.get('blocker_thread_name')) or '',nested)
    if mechanism=='function_load':
        detail=hypothesis.get('function_detail') or {}
        name=normalize_name(hypothesis.get('function') or detail.get('name') or '')
        return (mechanism,name) if name else None
    if mechanism=='lock_contention':
        caller=normalize_caller_symbol((hypothesis.get('wait_detail') or {}).get('caller'))
        return (mechanism,caller) if caller else None
    if mechanism=='io_blocking':
        detail=hypothesis.get('io_detail') or {}
        thread=normalize_thread_name(detail.get('thread_name')) or str(detail.get('thread_id') or '')
        file_name=str(detail.get('file') or '')
        return (mechanism,thread,file_name) if thread or file_name else None
    if mechanism in ('cpu_supply','priority_insufficiency'):return (mechanism,)
    return None


def _title(hypothesis):
    mechanism=hypothesis.get('mechanism')
    if mechanism=='sleep_dependency':
        detail=hypothesis.get('sleep_detail') or {};root=detail.get('root_cause') or {}
        return '%s被%s阻塞，%s' % (
            normalize_name(detail.get('blocked_function') or '') or '主线程函数',
            normalize_thread_name(detail.get('blocker_thread_name')) or '未知线程',_title(root))
    if mechanism=='function_load':
        detail=hypothesis.get('function_detail') or {}
        return '%s高负载' % (normalize_name(hypothesis.get('function') or detail.get('name') or '') or '线程')
    if mechanism=='lock_contention':
        return '%s锁竞争' % (normalize_caller_symbol((hypothesis.get('wait_detail') or {}).get('caller')) or '线程')
    if mechanism=='io_blocking':
        detail=hypothesis.get('io_detail') or {}
        thread=normalize_thread_name(detail.get('thread_name')) or (
            '线程%s' % detail.get('thread_id') if detail.get('thread_id') is not None else '线程')
        return thread+('' if thread.startswith('线程') or thread.endswith('线程') else '线程')+'IO阻塞'
    if mechanism=='priority_insufficiency':return '优先级不足'
    if mechanism=='cpu_supply':return '供给不足'
    return '原因待确认'


def _impact_ns(hypothesis):
    root=_nested(hypothesis);mechanism=root.get('mechanism')
    if mechanism=='function_load':
        return int(((root.get('function_detail') or {}).get('exclusive_running_ns')) or root.get('observed_ns') or 0)
    if mechanism=='lock_contention':
        return int(((root.get('wait_detail') or {}).get('impact_duration_ns')) or root.get('observed_ns') or 0)
    if mechanism=='io_blocking':
        return int(((root.get('io_detail') or {}).get('impact_duration_ns')) or root.get('observed_ns') or 0)
    if mechanism=='cpu_supply':
        return int(((root.get('supply_counterfactual') or {}).get('impact_duration_ns')) or 0)
    return int(root.get('observed_ns') or 0)


def hypothesis_signature(hypothesis):return _signature(hypothesis)


def hypothesis_title(hypothesis):return _title(hypothesis)


def hypothesis_impact_ns(hypothesis):return _impact_ns(hypothesis)


def discover(findings,has_baseline=False):
    """Validate concrete causes over all target jank frames.

    At least two frames must independently support the same clusterable cause.
    Therefore ``Sleep increased`` and similar scheduler-state summaries can
    never become application-level findings.
    """
    targets=[row for row in findings if row.get('side')=='target' and row.get('metric_kind')=='jank']
    populations=defaultdict(list)
    for row in targets:populations[_scope_key(row)].append(row)
    patterns=[]
    for key,rows in sorted(populations.items()):
        rows=sorted(rows,key=lambda row:(row.get('source_id',''),int(row.get('start_ns') or 0),row['observation_id']))
        total=len(rows);scope=_scope(rows[0]) if rows else {};by_signature=defaultdict(list)
        for row in rows:
            seen=set()
            candidate_hypotheses=list(row.get('validation_hypotheses') or [])+list(row.get('hypotheses') or [])
            for hypothesis in candidate_hypotheses:
                signature=_signature(hypothesis)
                if not signature or signature in seen:continue
                seen.add(signature);by_signature[signature].append((row,hypothesis))
        for signature,matches in by_signature.items():
            if len(matches)<2:continue
            members=[row['observation_id'] for row,_ in matches]
            representative=matches[0][1];values=[_impact_ns(hypothesis) for _,hypothesis in matches]
            typical=int(median(values)) if values else 0
            patterns.append(dict(
                id=stable_id('cross-frame-root-cause',[VERSION,key,signature,members]),
                analysis_purpose='cross_frame_anomaly_discovery',
                kind='repeated_root_cause',title=_title(representative),status='confirmed',scope=scope,
                affected_observation_ids=members,affected_frames=len(members),population_frames=total,
                coverage_ratio=round(len(members)/max(1,total),4),
                target={'frames':len(members),'median_impact_ns':typical},baseline=None,delta=None,
                evidence={'mechanism':representative.get('mechanism'),
                          'validation':'same_cause_across_frames','median_impact_ns':typical,
                          'signature_key':repr(signature)},
                representative_observation_ids=members[:3],
                explanation={'mechanism':representative.get('mechanism'),'cause':representative.get('cause'),
                             'supported_frames':len(members),'observation_ids':members,
                             'hypothesis':representative}))
    patterns.sort(key=lambda row:(-row['affected_frames'],-row['coverage_ratio'],row['title']))
    by_id={row['observation_id']:row for row in findings}
    for pattern in patterns:
        for identity in pattern['affected_observation_ids']:
            if identity in by_id:by_id[identity].setdefault('cross_frame_pattern_ids',[]).append(pattern['id'])
        for identity in pattern['representative_observation_ids']:
            if identity in by_id:by_id[identity]['cross_frame_representative']=True
    return patterns


def attach_explanations(patterns,findings):
    """Compatibility shim for the former clue-driven pipeline."""
    patterns[:]=discover(findings)
    return patterns
