"""Suppress coarse restatements of a primary's exact observed calls."""


def primary_function_evidence(finding, hypothesis):
    """Expose provenance only; do not change the primary's accounting."""
    tid = finding.get('thread_id')
    joint = bool((finding.get('result') or {}).get('android_frame_scope')) and hypothesis.get('mechanism') != 'sleep_dependency'
    if hypothesis.get('mechanism') == 'sleep_dependency':
        detail = hypothesis.get('sleep_detail') or {}
        tid = detail.get('blocker_thread_id')
        hypothesis = detail.get('root_cause') or {}
    if hypothesis.get('mechanism') != 'function_load':
        return {}
    name = (hypothesis.get('function_detail') or {}).get('name') or hypothesis.get('function')
    markers = []
    if not name or finding.get('start_ns') is None or finding.get('end_ns') is None:
        return dict(primary_function=name, primary_function_markers=markers)
    for function in (finding.get('result') or {}).get('functions') or []:
        if function.get('name') != name or (not joint and str(function.get('thread_id', tid)) != str(tid)):
            continue
        if function.get('start_ns') is None or function.get('end_ns') is None:
            continue
        a = max(finding['start_ns'], function['start_ns'])
        b = min(finding['end_ns'], function['end_ns'])
        if b > a:
            markers.append(dict(name=name, thread_id=function.get('thread_id',tid), start_ns=a, end_ns=b))
    return dict(primary_function=name, primary_function_markers=markers)


def _keys(markers):
    keys = set()
    for marker in markers:
        if any(marker.get(key) is None for key in ('name', 'thread_id', 'start_ns', 'end_ns')):
            return set()
        keys.add((str(marker['thread_id']), marker['name'], marker['start_ns'], marker['end_ns']))
    return keys


def repeats_primary_evidence(primary, cause):
    """Same duration under a different category is not an additional cause.

    Never deduplicate on names alone, parent containment, or temporal proximity.
    Specific causal investigations remain separate even at the same callsite.
    """
    if cause.get('source') != 'trace_mechanism':
        return False
    if any(cause.get(key) for key in ('network_detail', 'state_hypothesis', 'gc_detail',
                                    'wait_detail', 'explanation_of_primary')):
        return False
    original = _keys(primary.get('primary_function_markers') or [])
    supplemental = _keys(cause.get('trace_markers') or [])
    return bool(original and supplemental and supplemental <= original)
