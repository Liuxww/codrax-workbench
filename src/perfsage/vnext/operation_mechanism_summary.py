"""Project saved operation frame evidence into mechanism groups for composition."""
from collections import defaultdict

from ..analysis.explanations import is_unresolved_placeholder
from .contracts import stable_id
from .summary_statistics import _project, cause_ref, root_group_ref, saved_impact_ns


_ENVIRONMENTS = {
    'android': 'aosp', 'aosp': 'aosp', 'openharmony': 'harmony',
    'harmony': 'harmony', 'guest': 'guest', 'host': 'host',
}


def _mechanism_subject(kind, cause):
    function = cause.get('function') or cause.get('primary_function')
    if kind == 'function_load':
        return function
    if kind in ('lock_contention', 'android_monitor_wait', 'java_monitor', 'art_runtime_lock', 'mixed_java_locks'):
        lock = cause.get('lock_group')
        if lock:
            return tuple(lock)
        if resource := cause.get('resource_name'):
            return (cause.get('lock_kind'), resource)
        return None
    if kind == 'io_blocking':
        files = {(obj['file_identity_kind'], obj['file']) for obj in cause.get('io_objects', ())
                 if obj.get('file') and obj.get('file_identity_kind') and not obj.get('estimated')}
        return next(iter(files)) if len(files) == 1 else None
    if kind == 'sleep_dependency':
        dependency = cause.get('saved_sleep_dependency') or {}
        if dependency.get('mechanism') and dependency.get('function'):
            return (dependency['mechanism'], dependency['function'])
        return None
    if not kind or kind == 'unknown' or kind.startswith(('scheduler_state_', 'paired_')):
        return None
    return ()


def operation_mechanism_groups(saved_frames, preanalysis_statistics):
    """Use operation-scoped saved frame rows (e.g. FramewisePlan.rows.values()).

    Rows contain their saved conclusions and may include already verified
    paired_causes for their own comparison direction. Group counts cover only
    identified physical jank frames. An overlapping_frames row names the groups
    sharing one physical frame. Durations are saved per evidence in their
    measurement calibers and cannot be added across evidence. Aggregate
    preanalysis statistics remain separate from observed membership.
    """
    groups = {}
    members = defaultdict(dict)
    frame_indexes = {}
    cross_membership = defaultdict(dict)
    indexes = []
    for row in saved_frames:
        side = row['side']
        if side not in ('target', 'baseline') or row.get('count', 1) == 0:
            continue
        scope = row.get('scope') or {}
        source = row.get('source_id')
        identity = (side, source, row.get('thread_id'), row.get('start_ns'), row.get('end_ns'))
        saved_jank = row.get('metric_kind') in ('jank', 'jank_reference') or row.get('frame_status') == 'jank'
        is_physical = (saved_jank and row.get('count', 1) == 1
                       and all(field is not None for field in identity) and identity[-2] < identity[-1])
        frame = stable_id('operation-mechanism-frame', identity) if is_physical else None
        observation = row['observation_id']
        environment = _ENVIRONMENTS.get(scope.get('application_environment', scope.get('platform')))
        # Older Android rows without environment tags may be guest captures.
        if environment == 'aosp' and 'application_environment' not in scope:
            environment = None
        application = row.get('application') or scope.get('application')
        if not saved_jank:
            continue
        causes = [(side, cause) for cause in row.get('conclusions', row.get('analysis_results', ()))]
        paired_direction = side + '_increase'
        causes.extend((paired_direction, cause) for cause in row.get('paired_causes', ()))
        for direction, cause in causes:
            kind = cause.get('root_cause_id')
            subject = _mechanism_subject(kind, cause)
            attribution = cause.get('root_cause_scope') or 'unresolved'
            if cause.get('causal_claim') is False:
                level = 'observation'
            elif cause.get('causal_claim') is True and cause.get('impact_admission') == 'admitted':
                level = 'admitted_attribution'
            elif cause.get('status') == 'supported' or cause.get('impact_admission') == 'admitted':
                level = 'saved_supported'
            else:
                level = 'unconfirmed'
            if is_unresolved_placeholder(cause.get('root_cause')):
                level = 'unconfirmed'
                subject = None
            owner = cause.get('application')
            owner_environment = _ENVIRONMENTS.get(cause.get('application_environment'))
            if attribution == 'frame_thread':
                owner = owner or application
                owner_environment = owner_environment or environment
            reference = cause.get('root_cause_ref') or cause_ref(cause)
            group_ref = cause.get('root_group_ref') or root_group_ref(cause)
            locality = ()
            if subject is None or not owner or not application:
                locality = (frame or observation, reference)
            elif not owner_environment or (kind == 'io_blocking' and subject[0] == 'device_inode'):
                locality = (source,)
            key = (application, environment, owner, owner_environment, kind, subject, attribution, level, direction, locality)
            if key not in groups:
                groups[key] = dict(ref=stable_id('operation-mechanism', key), index=len(groups),
                                   application=application, environment=environment, owner_application=owner,
                                   owner_environment=owner_environment, mechanism=kind, subject=subject,
                                   attribution_scope=attribution, evidence_level=level, direction=direction,
                                   title=cause.get('root_cause'), frame_members=[], unlocated_evidence=[])
            group = groups[key]
            estimated = (cause.get('impact_kind') in ('estimated', 'upper_bound')
                         or cause.get('impact_admission') in ('not_quantified', 'frequency_source_model'))
            impact_ns = saved_impact_ns(cause) if not estimated and frame else None
            measurement = cause.get('measurement_scope') or {}
            entry = dict(observation_id=observation, source_id=source, root_cause_ref=reference,
                         root_group_ref=group_ref, title=cause.get('root_cause'), rank=cause.get('rank'),
                         status=cause.get('status'), causal_claim=cause.get('causal_claim'),
                         thread_id=cause.get('root_cause_thread_id', cause.get('thread_id', measurement.get('thread_id'))),
                         thread_name=cause.get('thread_name'), thread_role=cause.get('thread_role', measurement.get('thread_role')),
                         point=cause.get('function') or cause.get('primary_function'), impact_ns=impact_ns,
                         impact_caliber=cause.get('impact_caliber'), measurement_scope=cause.get('measurement_scope'),
                         saved_sleep_dependency=cause.get('saved_sleep_dependency'), io_objects=cause.get('io_objects'))
            if direction == paired_direction:
                entry.update({field: cause[field] for field in ('baseline_source_id', 'baseline_observation_id',
                    'target_contribution_ns', 'baseline_contribution_ns', 'contribution_delta_ns') if field in cause})
            if frame is None:
                group['unlocated_evidence'].append(entry)
                continue
            member = members[key].get(frame)
            if member is None:
                member = members[key][frame] = dict(frame_ref=frame, source_id=source, thread_id=row['thread_id'],
                                                   start_ns=row['start_ns'], end_ns=row['end_ns'], evidence=[])
                group['frame_members'].append(member)
                frame_index = frame_indexes.setdefault(frame, len(frame_indexes))
                indexes.append((group['index'], frame_index, int(side == 'target'), int(side == 'baseline'), 0))
                cross_membership[frame][group['ref']] = None
            member['evidence'].append(entry)

    counts = _project(indexes, len(groups))
    result = list(groups.values())
    for group in result:
        offset = group.pop('index') * 3
        group['target_frames'] = int(counts[offset])
        group['baseline_frames'] = int(counts[offset + 1])
    return dict(groups=result, overlapping_frames=[
        dict(frame_ref=frame, group_refs=list(refs)) for frame, refs in cross_membership.items() if len(refs) > 1
    ], preanalysis_statistics=list(preanalysis_statistics))
