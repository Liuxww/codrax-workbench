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


def operation_source_pairs(sources, scopes, observations):
    """Exact operation identity can reference normal baseline frame populations."""
    from .target_admission import operation_key
    from .local_tools import _source_matches
    from ..trace_clock import UNIX_MIN_US
    targets={(row['source_id'],operation_key(row.get('scope') or {})) for row in observations
             if row.get('side')=='target' and row.get('metric_kind')=='jank'}
    pairs=[];seen=set()
    for target_id,key in sorted(targets,key=lambda row:repr(row)):
        if key is None:continue
        for source in sources:
            if source.get('side')!='baseline' or source.get('status')!='observed':continue
            for record in scopes:
                if record.get('_unresolved_source') or operation_key(record)!=key or not _source_matches(record,source):continue
                left,right=float(record['start_us']),float(record['end_us'])
                domain=record.get('time_domain','unix' if left>=UNIX_MIN_US else 'trace')
                if domain=='unix':
                    alignment=source.get('clock_alignment') or {}
                    if alignment.get('status')!='aligned' or alignment.get('uncertainty_ns',0):continue
                    left-=alignment['offset_ns']/1000;right-=alignment['offset_ns']/1000
                elif domain!='trace':continue
                identity=(target_id,source['source_id'],key,left,right)
                if identity in seen:continue
                seen.add(identity)
                baseline_scope={field:record[field] for field in ('test_case_name','test_case_execution_id',
                    'operation_index','operation_name')}
                baseline_scope.update(operation_start_us=left,operation_end_us=right)
                pairs.append(dict(target_source_id=target_id,baseline_source_id=source['source_id'],
                    basis='exact_case_execution_operation',operation_identity=key,baseline_scope=baseline_scope))
    return pairs


def operation_members(observations, source_pairs, raw_by_source):
    """One population per exact business identity, spanning all source fragments."""
    from .target_admission import operation_key
    from .contracts import stable_id
    groups={}
    for row in observations:
        scope=row.get('scope') or {};operation=operation_key(scope)
        app=scope.get('application') or scope.get('application_name') or scope.get('app_name')
        if operation is None or not app or row.get('metric_kind')!='jank':continue
        key=('operation',str(app),operation)
        members=groups.setdefault(key,dict(targets=[],baselines=[]))
        if row.get('side') in ('target','baseline'):
            members['targets' if row['side']=='target' else 'baselines'].append(row)
    for pair in source_pairs:
        operation=pair.get('operation_identity')
        if operation is None:continue
        for key,members in groups.items():
            if key[2]!=tuple(operation) or not any(r['source_id']==pair['target_source_id'] for r in members['targets']):continue
            sid=pair['baseline_source_id']
            if any(r['source_id']==sid for r in members['baselines']):continue
            threads=application_frame_threads(raw_by_source.get(sid) or {},key[1])
            for tid in threads:
                members['baselines'].append(dict(observation_id=stable_id('frame-population',[sid,tid,key]),
                    source_id=sid,side='baseline',thread_id=tid,metric_kind='frame_population',
                    scope=dict(pair.get('baseline_scope') or {},application=key[1])))
    return {key:members for key,members in groups.items() if members['targets'] and members['baselines']}
