"""Explicit two-source frame scope, independent of business cohort statistics."""


BUSINESS_KEYS = ('test_case', 'test_case_name', 'test_scene_name', 'operation',
                 'operation_name', 'atom_scene_operation', 'execution_id',
                 'test_case_execution_id', 'test_scene_trial_id')


def explicit_source_pairs(sources, scopes):
    """Only an unambiguous target/baseline pair permits unscoped comparison.

    Never invent execution or operation identities or zip unrelated batches.
    Business-scoped inputs continue through their existing cohort contract.
    """
    if any(scope.get(key) not in (None, '') for scope in scopes for key in BUSINESS_KEYS):
        return []
    sides = {side: [s['source_id'] for s in sources if s.get('side') == side]
             for side in ('target', 'baseline')}
    if not all(len(ids) == 1 for ids in sides.values()):
        return []
    return [dict(target_source_id=sides['target'][0], baseline_source_id=sides['baseline'][0],
                 basis='explicit_target_baseline_sources', scope='frame_only')]


def application_frame_threads(raw, application):
    """Find the recorded package thread, not every thread emitting doFrame."""
    from ..aosp_frame_identity import DO_FRAME
    from ..trace_markers import is_non_stack_marker
    names = raw.get('thread_names') or {}
    threads = []
    for tid, spans in (raw.get('functions') or {}).items():
        name = str(names.get(str(tid), names.get(int(tid), '')) or '').strip()
        # Kernel comm may preserve only the package suffix. Only a uniquely
        # recorded thread is accepted; no similar-name or nearest-time guess.
        if name != application and not (len(name) == 15 and application.endswith(name)):
            continue
        if any(not is_non_stack_marker(s) and (DO_FRAME.match(str(s.get('name') or ''))
               or 'ReceiveVsync name:WM_' in str(s.get('name') or '')) for s in spans):
            threads.append(int(tid))
    return threads if len(threads) == 1 else []
