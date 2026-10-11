"""One priority ordering rule with explicit input semantics."""

LINUX_PRIORITY='linux_sched_lower_number_is_higher'
HIGHER_PRIORITY='higher_number_is_higher'
AOSP_PRIORITY='aosp_sched_lower_number_is_higher'
HARMONY_PRIORITY='harmony_sched_lower_number_is_higher'
_SAME_SEMANTICS=object()


def lower_priority(blocker, waiting, semantics, blocker_semantics=_SAME_SEMANTICS):
    if blocker_semantics is _SAME_SEMANTICS:blocker_semantics=semantics
    if semantics is None or semantics!=blocker_semantics:return False
    if blocker is None or waiting is None:return False
    if semantics in (LINUX_PRIORITY,AOSP_PRIORITY,HARMONY_PRIORITY):return blocker>waiting
    if semantics==HIGHER_PRIORITY:return blocker<waiting
    return False


def runnable_dependency_cause(blocker, waiting, semantics, *, runnable_dominant=True,
                              priority_duration=1, blocker_semantics=_SAME_SEMANTICS):
    """Classify an established dependency; callers supply measured dominance."""
    inversion=(runnable_dominant and priority_duration>0 and
        lower_priority(blocker,waiting,semantics,blocker_semantics))
    return 'priority_inversion' if inversion else 'cpu_scheduling_delay'


def legacy_priority_inputs(blocker, waiting):
    """Preserve the provider's existing 0..100, higher-is-higher contract.

    Raw sched_switch inputs must instead pass their explicit Linux semantics.
    This bound is an input compatibility constraint, not a second cause rule.
    """
    if not 0<=blocker<=100 or not 0<=waiting<=100:return None,None
    return blocker,waiting


def scheduler_semantics(raw):
    """Kernel prio is not QoS or next_info's scheduler group.

    Guest Android frames execute on the Harmony host. The kernels share the
    numeric ordering of sched_switch prio, not the surrounding policy domain.
    """
    platform=raw.get('_analysis_platform')
    if platform=='aosp':return AOSP_PRIORITY
    if platform in ('guest','harmony') or raw.get('next_info'):return HARMONY_PRIORITY
    return LINUX_PRIORITY


def low_priority_threshold(policy, semantics):
    # Do not apply an Android priority threshold to Harmony policy evidence.
    key=('harmony_low_priority_threshold' if semantics==HARMONY_PRIORITY else
         'aosp_low_priority_threshold' if semantics==AOSP_PRIORITY else 'low_priority_threshold')
    return policy.get(key,policy.get('low_priority_threshold') if semantics!=HARMONY_PRIORITY else None)
