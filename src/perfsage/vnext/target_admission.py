"""Conservative target-driven work admission, not detection or root policy."""
from .local_tools import apply_scopes
from ..trace_clock import source_clock_alignment
from .jank_detection import frame_markers, DO_FRAME, excluded_jank_thread

VERSION = 'target-demand/2'


def enabled(config, metrics):
    return ((config.get('jank_detection') or {}).get('mode', 'external') != 'external'
            and all(row.get('metric_kind') == 'jank' for row in metrics))


def operation_key(scope):
    fields = ('test_case_name', 'test_case_execution_id', 'operation_index', 'operation_name')
    if any(scope.get(key) in (None, '') for key in fields):
        return None
    return tuple(str(scope[key]) for key in fields)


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
    """Skip healthy target root work, never baseline population detection.

    Baseline measurements must cover every selected source/operation, including
    improvements with no corresponding target jank. Matching and deep root
    investigation remain separate from this input admission contract.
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
    keys.discard(None)
    needed=[source for source in sources if source.get('side')=='baseline']
    return dict(empty_targets=empty, needed_baselines=needed, skipped_baselines=[],
                problem_operations=sorted(keys), uncertain_targets=uncertain,
                complete_targets=complete)
