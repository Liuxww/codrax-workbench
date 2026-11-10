"""Suppress coarse restatements of a primary's exact observed calls."""


def primary_function_evidence(finding, hypothesis):
    """Expose provenance only; do not change the primary's accounting."""
    tid = finding.get('thread_id')
    result=finding.get('result') or {}
    joint = bool(result.get('android_frame_scope') or result.get('joint_frame_scope')) and hypothesis.get('mechanism') != 'sleep_dependency'
    if hypothesis.get('mechanism') == 'sleep_dependency':
        detail = hypothesis.get('sleep_detail') or {}
        tid = detail.get('blocker_thread_id')
        hypothesis = detail.get('root_cause') or {}
    if hypothesis.get('mechanism') != 'function_load':
        return {}
    name = (hypothesis.get('function_detail') or {}).get('name') or hypothesis.get('function')
    markers = []
    recorded=(hypothesis.get('function_detail') or {}).get('source_call_refs')
    if recorded is not None:
        # Native refs already carry the exact participant scope, including RT
        # work after main doFrame. Never select another thread by name alone.
        for ref in recorded:
            if ref.get('end_ns',0)>ref.get('start_ns',0):
                markers.append(dict(name=ref.get('name') or name,**{key:ref[key] for key in
                    ('source_id','thread_id','source_call_id','start_ns','end_ns') if key in ref}))
        return dict(primary_function=name,primary_function_markers=markers)
    if not name or finding.get('start_ns') is None or finding.get('end_ns') is None:
        return dict(primary_function=name, primary_function_markers=markers)
    # Native report functions are grouped measurements, not call provenance.
    # Prefer the saved bounded facts; an explicitly empty call list is final.
    native_facts = finding.get('native_frame_work_facts')
    functions = (native_facts.get('functions') if isinstance(native_facts, dict)
                 and isinstance(native_facts.get('functions'), list)
                 else result.get('functions'))
    for function in functions or []:
        if function.get('name') != name or (not joint and str(function.get('thread_id', tid)) != str(tid)):
            continue
        if function.get('start_ns') is None or function.get('end_ns') is None:
            continue
        left,right=result.get('frame_analysis_interval_ns') or (finding['start_ns'],finding['end_ns'])
        a = max(left, function['start_ns'])
        b = min(right, function['end_ns'])
        if b > a:
            markers.append(dict(name=name, thread_id=function.get('thread_id',tid), start_ns=a, end_ns=b))
    return dict(primary_function=name, primary_function_markers=markers)


def repeats_primary_evidence(primary, cause):
    """Same duration under a different category is not an additional cause.

    Never deduplicate on names alone, parent containment, or temporal proximity.
    Specific causal investigations remain separate even at the same callsite.
    """
    from .conclusion_merge import plan
    return plan([primary,cause])[1]==(0,2)


def filter_primary_restatements(primary,causes):
    """Transport one frame's candidates in the same native decision batch."""
    if not causes or not primary.get('primary_function_markers'):return list(causes)
    from .conclusion_merge import plan
    decisions=plan([primary]+list(causes))[1:]
    return [cause for cause,(owner,action) in zip(causes,decisions) if (owner,action)!=(0,2)]
