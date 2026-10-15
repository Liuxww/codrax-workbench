"""Compose exact-ID Android frame facts; reuse the existing bounded queries.

Complete postAndWait hands responsibility to the exact frame's RenderThread.
Display facts remain unchanged. Scopes without this marker retain legacy behavior.
"""
from .function_load import canonical_node_key
from ..aosp_frame_identity import frame_id
from .call_attribution import is_binder_transaction,is_attributable_call


def blocked_call(functions, leaf):
    """Name synchronous Binder waits by the parent, retaining the transaction."""
    if not leaf or not is_binder_transaction(leaf.get('name')):
        return leaf
    index = {canonical_node_key(row.get('id')): row for row in functions if row.get('thread_id')==leaf.get('thread_id')}
    parent = canonical_node_key(leaf.get('parent_id')); seen = set()
    while parent is not None and parent in index and parent not in seen:
        seen.add(parent); row = index[parent]
        if is_attributable_call(row) and str(row.get('name') or '').strip():
            return row
        parent = canonical_node_key(row.get('parent_id'))
    return None


def linked_renderer(raw, query, main, a, b):
    """Require one main frame and one complete same-process render frame."""
    if not (query.get('include_frame_trace') or query.get('frame_vsync_id') is not None) or query.get('_single_thread_scope'):
        return None
    if raw.get('_analysis_platform') in ('harmony', 'openharmony'):
        return None
    tid = str(query['thread_id'])
    ids = {frame_id(row.get('name')) for row in main.get('functions') or []
           if row.get('marker_complete',True)}
    ids.discard(None)
    identity = query.get('frame_vsync_id')
    if identity is None:
        if len(ids) != 1: return None
        identity = next(iter(ids))
    if int(identity) not in ids: return None
    processes = raw.get('thread_process_ids') or {}
    process = processes.get(tid)
    if process is None: return None
    matches = []
    for other, functions in (raw.get('functions') or {}).items():
        if str(other) == tid or processes.get(str(other)) != process: continue
        for row in functions:
            if (frame_id(row.get('name'), render=True) == int(identity) and
                    row.get('marker_complete', True) and row['start_ns'] < b and row['end_ns'] > a):
                matches.append((int(other), max(a, int(row['start_ns'])), min(b, int(row['end_ns'])), int(identity)))
    return matches[0] if len(matches) == 1 else None


def _tag(result, tid):
    """Namespace only compact evidence, never copy a whole Trace."""
    result = {key:value for key,value in result.items() if key not in
              ('frame_trace_window','frame_timeline','associated_render_functions','causal_dependency_functions')}
    functions = []
    for position,row in enumerate(result.get('functions') or []):
        row = dict(row, thread_id=tid)
        row['source_function_id'] = row.get('id')
        identity = row.get('id')
        if identity is None: identity = ('anonymous',position,row.get('name'),row.get('start_ns'),row.get('end_ns'))
        row['id'] = _thread_node(tid,identity)
        if row.get('parent_id') is not None:
            row['parent_id'] = _thread_node(tid,row['parent_id'])
        row['call_identity'] = _thread_node(tid,row.get('call_identity',identity))
        functions.append(row)
    result['functions'] = functions
    context = dict(result.get('resource_context') or {})
    for key in ('target_running_intervals', 'target_runnable_intervals'):
        context[key] = [dict(row, thread_id=tid) for row in context.get(key) or []]
    result['resource_context'] = context
    return result


def _thread_node(tid, identity):
    # Scalar IDs stay hashable after a JSON/cache round trip. Do not introduce
    # tuple/list identities into consumers which historically receive scalars.
    return 'frame-thread:%s:%r' % (tid,canonical_node_key(identity))


def _part_node(index, identity):
    return 'frame-part:%s:%s' % (index,identity) if identity is not None else None


def _scope_binder(parts):
    binder = dict(events=[],pairs=[],ambiguous=[],pairing_claim=False,wait_owner_claim=False)
    for key in ('events','pairs','ambiguous'):
        seen=set()
        for part in parts:
            for row in (part.get('binder_context') or {}).get(key) or []:
                # Bounded queries borrow source records; do not recount one
                # transaction which intersects several responsibility slices.
                if id(row) not in seen:
                    seen.add(id(row));binder[key].append(row)
    binder['pairing_claim']=bool(binder['pairs'])
    return binder


def compose_frame_scope(raw, query, main, a, b, query_facts, merge_results, subtract):
    linked = linked_renderer(raw, query, main, a, b)
    compositions=[] if query.get('_single_thread_scope') else query.get('_frame_composition_scopes') or []
    if linked is None and not compositions: return main
    render_tid, left, right, identity = linked if linked else (None,a,b,None)
    main_tid = int(query['thread_id'])
    from .frame_handoff_kernel import handoff_plan
    plan = handoff_plan(main.get('functions') or [], a, b, identity) if linked else []
    excluded = []
    for segment in ([] if plan else (main.get('sleep_investigation') or {}).get('segments') or []):
        direct = [row for row in (segment.get('wakeup_source_graph') or {}).get('edges') or []
                  if row.get('waker_tid') == render_tid and row.get('wakee_tid') == main_tid]
        # Attribute only the explicitly observed dependency intervals, not the
        # entire Sleep episode or a transitive/upstream waker's interval.
        for interval in direct:
            x = max(a, left, int(segment['start_ns']), int(interval['start_ns']))
            y = min(b, right, int(segment['end_ns']), int(interval['end_ns']))
            if y > x: excluded.append((x, y))
    if plan:
        excluded = [(x,y) for owner,x,y in plan if owner==1]
    kept = subtract([(a, b)], excluded)
    def request(tid, x, y):
        item = dict(query, thread_id=tid, start_time_us=x//1000, end_time_us=(y+999)//1000,
                    _attributed_interval_ns=(x,y),
                    include_frame_trace=False, _single_thread_scope=True)
        if item.get('analysis_depth', 'deep') != 'shallow':
            item['investigation_profile'] = 'all'
            item.pop('investigation_profiles', None)
        return item
    render_ranges = excluded if plan else [(left,right)] if linked else []
    requests = [request(render_tid,x,y) for x,y in render_ranges]
    if excluded: requests.extend(request(main_tid, x, y) for x, y in kept)
    main_count=len(kept) if excluded else 0
    requests.extend(request(scope['thread_id'],scope['start_ns'],scope['end_ns']) for scope in compositions)
    if compositions:
        supply_request=request(main_tid,min([a]+[r['start_ns'] for r in compositions]),
                               max([b]+[r['end_ns'] for r in compositions]))
        supply_request.update(analysis_depth='deep',investigation_profile='running')
        supply_request.pop('investigation_profiles',None)
        requests.append(supply_request)
    facts = query_facts(raw, requests)
    if len(facts)!=len(requests):raise RuntimeError('joint frame fact count mismatch')
    render_parts = facts[:len(render_ranges)]
    main_parts = facts[len(render_ranges):len(render_ranges)+main_count] if excluded else [main]
    composition_parts=facts[len(render_ranges)+main_count:len(render_ranges)+main_count+len(compositions)]
    supply=facts[-1] if compositions else main
    # Split markers keep one call identity even when a removed wait divided
    # their measured interval. Their tree IDs remain piece-local.
    parts = []
    sources = [(main_tid, row) for row in main_parts]+[(render_tid,row) for row in render_parts]
    sources.extend((scope['thread_id'],part) for scope,part in zip(compositions,composition_parts))
    for tid, source in sources:
        parts.append(_tag(source, tid))
    merged = merge_results(parts)
    # Restore per-thread namespace after the generic disjoint-interval merger.
    # This retains render provenance in source IDs and avoids cross-thread
    # subtraction by the exclusive-call kernel.
    all_functions = merged['functions']
    for row in all_functions:
        row['id'] = _part_node(*row['id'])
        if row.get('parent_id') is not None: row['parent_id'] = _part_node(*row['parent_id'])
    from .columns import combine
    original_parts=[part for _,part in sources]
    all_functions=combine(original_parts,all_functions,[tid for tid,_ in sources],
        lambda index,tid,value:_part_node(index,_thread_node(tid,value)))
    sleep = dict(segments=[], blocker_ranking=[], top_blocker=None)
    for index, part in enumerate(parts):
        analysis = part.get('sleep_investigation') or {}
        tid = sources[index][0]
        def mapped(value):
            return _part_node(index,_thread_node(tid,value)) if value is not None else None
        for segment in analysis.get('segments') or []:
            sleep['segments'].append(dict(segment, waiting_thread_id=tid,
                blocked_function_id=mapped(segment.get('blocked_function_id'))))
        for blocker in analysis.get('blocker_ranking') or []:
            representative = dict(blocker.get('representative_segment') or {})
            representative['blocked_function_id'] = mapped(representative.get('blocked_function_id'))
            representative['waiting_thread_id'] = tid
            sleep['blocker_ranking'].append(dict(blocker, waiting_thread_id=tid,
                representative_segment=representative))
    sleep['segments'].sort(key=lambda row: (-row['duration_ns'], row['start_ns']))
    sleep['blocker_ranking'].sort(key=lambda row: (-int(row.get('contribution_ns') or 0),
                                                 row.get('depth', 1), row['thread_id']))
    sleep['top_blocker'] = next(iter(sleep['blocker_ranking']), None)
    output = dict(main, states_ns=merged['states_ns'], unknown_ns=merged['unknown_ns'],
                  functions=all_functions, resource_context=merged['resource_context'],
                  kernel_wait_context=merged['kernel_wait_context'], sleep_investigation=sleep)
    output['associated_render_functions'] = [dict(row,
        association='vsync_linked_render_thread',
        thread_name=(raw.get('thread_names') or {}).get(str(render_tid),''))
        for row in all_functions if row.get('thread_id')==render_tid]
    if plan or compositions:
        output['frame_display_states_ns'] = dict(main.get('states_ns') or {})
        output['frame_display_unknown_ns'] = main.get('unknown_ns',0)
        # Additional mechanisms must consume the owned slices as well, never
        # the main's discarded full-window scenario/network records.
        for key in ('scenario_evidence','network_requests','network_scope_ns'):
            output.pop(key,None)
            if key in merged: output[key]=merged[key]
        output['binder_context']=_scope_binder([part for _,part in sources])
    joint_scope = dict(version=2 if plan else 1, frame_vsync_id=identity,
        main_thread_id=main_tid, render_thread_id=render_tid, start_ns=a, end_ns=b,
        render_start_ns=left, render_end_ns=right,
        excluded_main_render_wait_ns=(b-a)-sum(y-x for x,y in kept),
        total_thread_duration_ns=sum(y-x for x,y in kept)+sum(y-x for x,y in render_ranges)+sum(
            scope['end_ns']-scope['start_ns'] for scope in compositions),
        excluded_intervals_ns=excluded, accounting='responsibility_path' if plan else 'cumulative_thread_time',
        thread_states=[dict(thread_id=tid, states_ns=part.get('states_ns') or {},
                           unknown_ns=part.get('unknown_ns', 0))
                       for tid,part in sources])
    output['android_frame_scope' if linked else 'joint_frame_scope']=joint_scope
    if compositions:
        output['frame_composition_scopes']=[dict(scope) for scope in compositions]
        output['frame_analysis_interval_ns']=[min([a]+[r['start_ns'] for r in compositions]),
                                              max([b]+[r['end_ns'] for r in compositions])]
    # State-specific decisions need per-thread priority and kernel facts, not
    # duplicate charts, call trees or recursively collected Sleep payloads.
    components = sources
    if plan:
        output['android_frame_scope']['ownership_intervals'] = [
            dict(thread_id=main_tid if owner==0 else render_tid,start_ns=x,end_ns=y) for owner,x,y in plan]
        components = []
        for tid in dict.fromkeys(tid for tid,_ in sources):
            local=[part for owner,part in sources if owner==tid]
            if local:
                components.append((tid,dict(merge_results(local),thread_id=tid,binder_context=_scope_binder(local))))
    output['frame_thread_facts'] = [
        {key:part[key] for key in ('thread_id','states_ns','unknown_ns','resource_context',
                                  'kernel_wait_context','binder_context','thread_business_context') if key in part}
        for _,part in components]
    # Shared device frequency facts must not be counted once per participant.
    for key in ('cpu_frequency_points', 'cpu_frequency_intervals', 'cpu_frequency_limit_intervals'):
        # The main query covers the full analysis window on all CPUs. Its
        # persistent frequency intervals already cover the narrower renderer;
        # merely deduplicating equal dictionaries misses clipped overlaps.
        output['resource_context'][key] = (supply.get('resource_context') or {}).get(key) or []
    return output
