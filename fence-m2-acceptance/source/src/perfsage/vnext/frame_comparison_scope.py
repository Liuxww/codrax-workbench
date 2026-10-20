"""Explicit two-source frame scope, independent of business cohort statistics."""


BUSINESS_KEYS = ('test_case', 'test_case_name', 'test_scene_name', 'operation',
                 'operation_name', 'atom_scene_operation', 'execution_id',
                 'test_case_execution_id', 'test_scene_trial_id')


def operation_origins(records,sources):
    """One operation origin per side, retaining offsets between source fragments."""
    bounds={row['source_id']:float((row.get('scope') or {}).get('operation_start_us',0)) for row in records}
    alignments={sid:(sources.get(sid,{}).get('clock_alignment') or {}) for sid in bounds}
    aligned=all(a.get('status')=='aligned' and not a.get('uncertainty_ns',0) for a in alignments.values())
    offsets={sid:a.get('offset_ns',0)/1000 if aligned else 0. for sid,a in alignments.items()}
    origin=min((left+offsets[sid] for sid,left in bounds.items()),default=0.)
    return {sid:origin-offsets[sid] for sid in bounds}


def merge_frame_contracts(contracts):
    """Publish case decisions intact, without recomputing frame correspondence."""
    from collections import Counter
    matching=[c['frame_matching'] for c in contracts if c.get('frame_matching')]
    if not matching:return {}
    rows={};pairs={}
    for contract in contracts:
        for collection,target in (((contract.get('frame_matching') or {}).get('rows',[]),rows),
                                  (contract.get('frame_matches',[]),pairs)):
            for row in collection:
                key=row['target_observation_id']
                if key in target and target[key]!=row:raise ValueError('conflicting frame correspondence across case receipts')
                target[key]=row
    counts=Counter(row['status'] for row in rows.values())
    return dict(frame_matches=list(pairs.values()),frame_matching=dict(
        schema='perfsage-vnext-frame-matching/1',algorithm='case-operation-frame-correspondence/3',
        rows=list(rows.values()),counts={name:counts[name] for name in ('baseline_jank','baseline_normal','unmatched')},
        target_jank_frames=len(rows),all_target_janks_attempted=all(c.get('all_target_janks_attempted') for c in matching),
        aligned_groups=sum(c.get('aligned_groups',0) for c in matching),
        limitations=list(dict.fromkeys(item for c in matching for item in c.get('limitations',[])))))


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


def operation_populations(sources,scopes):
    """Resolve source-local bounds once; no Trace IO or frame decisions."""
    from .target_admission import operation_key
    from .local_tools import _index_scope_records
    from ..trace_clock import UNIX_MIN_US
    by_id={s['source_id']:s for s in sources if s.get('status')=='observed'}
    records,_=_index_scope_records(by_id,scopes)
    output=[];seen=set()
    for sid,entries in records.items():
        source=by_id[sid]
        for record in entries:
            key=operation_key(record)
            if key is None:continue
            left,right=float(record['start_us']),float(record['end_us'])
            domain=record.get('time_domain','unix' if left>=UNIX_MIN_US else 'trace')
            if domain=='unix':
                alignment=source.get('clock_alignment') or {}
                if alignment.get('status')!='aligned' or alignment.get('uncertainty_ns',0):continue
                left-=alignment['offset_ns']/1000;right-=alignment['offset_ns']/1000
            elif domain!='trace':continue
            identity=(sid,key,left,right)
            if identity in seen:continue
            seen.add(identity)
            scope={field:record[field] for field in ('test_case_name','test_case_execution_id','operation_index','operation_name')}
            scope.update(operation_start_us=left,operation_end_us=right)
            if record.get('application_name'):scope['application']=record['application_name']
            output.append(dict(source_id=sid,side=source['side'],operation_identity=key,scope=scope))
    return output


def operation_source_pairs(sources, scopes, observations, *, populations=None):
    """Exact operation identity can reference every normal baseline fragment."""
    from .target_admission import operation_key
    baseline={}
    for row in operation_populations(sources,scopes) if populations is None else populations:
        if row['side']=='baseline':baseline.setdefault(tuple(row['operation_identity']),[]).append(row)
    targets={(row['source_id'],operation_key(row.get('scope') or {})) for row in observations
             if row.get('side')=='target' and row.get('metric_kind')=='jank'}
    return [dict(target_source_id=target,baseline_source_id=row['source_id'],
                 basis='exact_case_execution_operation',operation_identity=key,baseline_scope=row['scope'])
            for target,key in sorted(targets,key=repr) if key is not None for row in baseline.get(key,[])]


def operation_members(observations, source_pairs, raw_by_source, populations=()):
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
    by_operation={}
    for key,members in groups.items():
        if members['targets']:by_operation.setdefault(key[2],[]).append((key,members))
    for source in populations:
        for key,members in by_operation.get(tuple(source['operation_identity']),[]):
            app=source['scope'].get('application')
            if app and app!=key[1]:continue
            side='targets' if source['side']=='target' else 'baselines'
            if any(r['source_id']==source['source_id'] for r in members[side]):continue
            for tid in application_frame_threads(raw_by_source.get(source['source_id']) or {},key[1]):
                members[side].append(dict(observation_id=stable_id('frame-population',[source['source_id'],tid,key]),
                    source_id=source['source_id'],side=source['side'],thread_id=tid,metric_kind='frame_population',
                    scope=dict(source['scope'],application=key[1])))
    return {key:members for key,members in groups.items() if members['targets'] and members['baselines']}
