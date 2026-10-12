"""Conservative target-driven work admission, not detection or root policy."""
from .local_tools import apply_scopes, _source_matches
from ..trace_clock import source_clock_alignment, filename_capture_time, UNIX_MIN_US
from .jank_detection import frame_markers, DO_FRAME, excluded_jank_thread

VERSION = 'target-demand/1'


def enabled(config, metrics):
    return ((config.get('jank_detection') or {}).get('mode', 'external') != 'external'
            and all(row.get('metric_kind') == 'jank' for row in metrics))


def operation_key(scope):
    fields = ('test_case_name', 'test_case_execution_id', 'operation_index', 'operation_name')
    if any(scope.get(key) in (None, '') for key in fields):
        return None
    return tuple(str(scope[key]) for key in fields)


def metric_operations(metrics, sources, scopes):
    probes=[]
    for metric in metrics:
        for location in metric.get('locations', []):
            if location.get('unit') == 'ns':
                probes.append(dict(metric_id=metric['metric_id'],source_id=metric['source_id'],
                    start_ns=location['start'],end_ns=location['end'],scope=dict(metric.get('scope') or {})))
    apply_scopes(probes,sources,scopes)
    return {row['metric_id']:operation_key(row['scope']) for row in probes}


def summary(sources):
    return dict(version=VERSION,
        target_traces_without_jank=sum(s.get('side')=='target' and s.get('analysis_skipped')=='target_no_jank' for s in sources),
        baseline_traces_not_analyzed=sum(s.get('side')=='baseline' and bool(s.get('analysis_skipped')) for s in sources),
        targets_detection_unconfirmed=sum(s.get('target_detection_status')=='unconfirmed' for s in sources),
        baseline_statistics_scope='admitted_target_problem_scopes' if any(s.get('side')=='baseline' and
            (s.get('analysis_skipped') or s.get('baseline_statistics_partial')) for s in sources) else 'complete')


def detection_complete(source, raw, mode):
    if source.get('status') != 'observed' or raw is None or source.get('skipped_invalid'):
        return False
    details = source.get('jank_detection') or {}
    if any(details.get(key, 0) for key in ('invalid_fields', 'incomplete_markers',
            'unassociated_markers', 'harmony_invalid_fields', 'harmony_unassociated_markers')):
        return False
    if mode == 'present_fence':
        return details.get('detected_frames', 0) > 0 or details.get('continuous_pairs', 0) > 0
    platform=source.get('analysis_platform','all')
    if platform=='guest':platform='aosp'
    for spans in (raw.get('functions') or {}).values():
        for row in spans:
            name=str(row.get('name') or '')
            if row.get('marker_complete') is False and (DO_FRAME.match(name) or 'ReceiveVsync name:WM_' in name):
                return False
    if details.get('detected_frames', 0)>0:
        return True
    for tid,frame in frame_markers(raw):
        name=(raw.get('thread_names') or {}).get(str(tid),'')
        actual='aosp' if DO_FRAME.match(frame.get('name','')) else 'harmony'
        if not excluded_jank_thread(name) and platform in ('all',actual,'openharmony' if actual=='harmony' else 'aosp'):
            return True
    return False


def plan(parsed, metrics, sources, scopes, mode):
    """Only proven-empty targets and proven-unrelated baselines can be pruned.

    Per-file operation identities are authoritative. Directory-wide operation
    lists are not file coverage; unknown coverage conservatively stays admitted.
    """
    by_source = {}
    for metric in metrics:
        if metric.get('side') != 'target' or metric.get('metric_kind') != 'jank':continue
        by_source.setdefault(metric['source_id'], []).append(metric)
    problems=[];empty=set();complete=set();uncertain=False
    for source, raw, _ in parsed:
        if raw is not None:
            source['clock_alignment'] = source_clock_alignment(source.get('capture_name') or source['path'], raw)
        local=by_source.get(source['source_id'], [])
        source.setdefault('jank_detection',{}).update(mode=mode,detected_frames=len(local))
        if detection_complete(source, raw, mode):complete.add(source['source_id'])
        else:uncertain=True
        if not local and source['source_id'] in complete:
            empty.add(source['source_id'])
        elif not local:
            uncertain=True
        for metric in local:
            for location in metric.get('locations', []):
                if location.get('unit') != 'ns':continue
                problems.append(dict(source_id=source['source_id'], start_ns=location['start'],
                    end_ns=location['end'], scope=dict(metric.get('scope') or {})))
    apply_scopes(problems, [row[0] for row in parsed], scopes)
    keys={operation_key(row['scope']) for row in problems}
    unknown_scope=None in keys
    keys.discard(None)
    needed=[];skipped=[]
    for source in sources:
        if source.get('side') != 'baseline':continue
        reason=None
        if not problems and not uncertain:
            reason='target_no_jank'
        elif not uncertain and not unknown_scope and keys:
            rows=[row for row in scopes if not row.get('_unresolved_source') and _source_matches(row, source)]
            # Only explicit per-file scope provenance permits disjoint pruning.
            explicit=[row for row in rows if row.get('source_id') == source['source_id']]
            if explicit and all(operation_key(row) is not None for row in explicit):
                if not any(operation_key(row) in keys for row in explicit):reason='operation_without_target_jank'
            elif rows:
                required=[row for row in rows if operation_key(row) in keys]
                capture=filename_capture_time(source.get('capture_name') or source['path'])
                if (required and capture and all(row.get('time_domain', 'unix' if float(row['start_us']) >= UNIX_MIN_US else 'trace') == 'unix'
                        for row in required) and capture['capture_start_unix_us'] >= max(float(row['end_us']) for row in required)):
                    reason='capture_after_required_operations'
        if reason:skipped.append((source, reason))
        else:needed.append(source)
    return dict(empty_targets=empty, needed_baselines=needed, skipped_baselines=skipped,
                problem_operations=sorted(keys), uncertain_targets=uncertain,
                operation_pruning_proven=not uncertain and not unknown_scope,complete_targets=complete)
