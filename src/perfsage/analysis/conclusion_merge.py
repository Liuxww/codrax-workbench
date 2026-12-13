"""Encode evidence identities, invoke native grouping, preserve original labels."""
import ctypes
import json
import numpy as np
from .decision_kernel import _bound

_IP=ctypes.POINTER(ctypes.c_int64)
_DETAILS=('network_detail','gc_detail','wait_detail','investigation_detail','state_hypothesis')
_RECORD_DETAILS=_DETAILS+('phase_work_detail','sparse_function_clue','function_detail','io_detail','priority_detail','running_clue',
    'lock_wait_event_count','wait_intervals_ns','markers_truncated','investigation_parent',
    'code_guidance','code_provenance','transaction_batches','investigation_path','blocking_chain','blocking_status','waiting_thread_id')
_CAUSAL=('network_detail','gc_detail','wait_detail','state_hypothesis','explanation_of_primary','lock_group')
_SCOPES=('unresolved','frame_thread','blocking_dependency')


def canonical_identity(identity,lock_kind='',*,participant=False,dependency=False,scope='unresolved'):
    """Bind the shared native root registry; never derive identity from a title."""
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_conclusion_identity') or _bound(library,'perfsage_conclusion_merge_abi',())()!=5:
        raise RuntimeError('Conclusion identity ABI mismatch; rebuild the C++ analysis library')
    call=_bound(library,'perfsage_conclusion_identity',(ctypes.c_char_p,ctypes.c_char_p,
        ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_int)))
    output=ctypes.create_string_buffer(256);role=ctypes.c_int()
    args=(str(identity or '').encode(),str(lock_kind or '').encode(),int(participant),int(dependency),_SCOPES.index(scope))
    status=call(*args,output,len(output),ctypes.byref(role))
    if status>0:
        output=ctypes.create_string_buffer(status);status=call(*args,output,len(output),ctypes.byref(role))
    if status:raise ValueError('Invalid conclusion identity')
    return output.value.decode('utf-8'),_SCOPES[role.value]


def _participants(context):
    context=context or {};result=context.get('result') or context
    tids={str(context['thread_id'])} if context.get('thread_id') is not None else set()
    for key in ('android_frame_scope','joint_frame_scope'):
        scope=result.get(key) or {}
        tids.update(str(scope[key]) for key in ('main_thread_id','render_thread_id') if scope.get(key) is not None)
        tids.update(str(row['thread_id']) for row in scope.get('thread_states') or [] if row.get('thread_id') is not None)
    for key in ('frame_thread_facts','frame_composition_scopes'):
        tids.update(str(row['thread_id']) for row in result.get(key) or [] if row.get('thread_id') is not None)
    tids.update(str(row['thread_id']) for row in result.get('associated_render_functions') or [] if row.get('thread_id') is not None)
    return tids


def identify_conclusions(causes,context=None,*,normalize=True):
    """Encode actual participant and dependency provenance for native decisions."""
    from .lock_owners import classify_java_lock_cause
    participants=_participants(context);context=context or {};result=context.get('result') or context
    sleep=result.get('sleep_investigation') or {}
    dependency_rows=list(sleep.get('blocker_ranking') or [])
    if sleep.get('top_blocker'):dependency_rows.append(sleep['top_blocker'])
    dependency_rows.extend(result.get('causal_dependency_functions') or [])
    dependencies={str(row['thread_id']) for row in dependency_rows if row.get('thread_id') is not None}
    output=[]
    for cause in causes:
        cause=classify_java_lock_cause(cause)
        hypothesis=cause.get('state_hypothesis') or cause
        identity=cause.get('root_cause_id') or hypothesis.get('mechanism') or ('function_load' if cause.get('primary_function') else '')
        # State wrappers carry the actual mechanism in their hypothesis. Once
        # canonicalized, the public ID stays authoritative across repeated merges.
        if identity.startswith(('scheduler_state_','paired_','fence_stage:','pre_frame:')):
            identity=hypothesis.get('mechanism') or identity
        if not cause.get('state_hypothesis') and not hypothesis.get('mechanism'):
            candidate=(context.get('hypotheses') or [{}])[0]
            if candidate.get('mechanism')==identity:hypothesis=candidate
        tid=cause.get('root_cause_thread_id',cause.get('thread_id'));dependency=False
        while identity=='sleep_dependency' and hypothesis.get('mechanism')=='sleep_dependency':
            detail=hypothesis.get('sleep_detail') or {};nested=detail.get('root_cause') or {}
            if not nested:break
            tid=detail.get('blocker_thread_id',tid);dependency=True;hypothesis=nested
            identity=hypothesis.get('mechanism') or identity
        parent=cause.get('investigation_parent') or {}
        if parent.get('worker_tid') is not None:
            tid=parent['worker_tid'];dependency=True
        evidence=cause.get('primary_function_markers') or cause.get('trace_markers') or hypothesis.get('trace_markers') or []
        if tid is None and not evidence and identity==((context.get('hypotheses') or [{}])[0].get('mechanism')):
            tid=context.get('thread_id')
        tids={str(tid)} if tid is not None else {str(row['thread_id']) for row in evidence if row.get('thread_id') is not None}
        participant=bool(tids) and tids.issubset(participants)
        dependency=dependency or (bool(tids) and tids.issubset(dependencies))
        if cause.get('analysis_context')=='pre_frame':participant=dependency=False
        canonical,scope=canonical_identity(identity,cause.get('lock_kind') or (hypothesis.get('wait_detail') or {}).get('lock_kind',''),participant=participant,dependency=dependency,
            scope=cause.get('root_cause_scope','unresolved'))
        copy=dict(cause)
        if tid is not None and context:copy['root_cause_thread_id']=tid
        if context or scope!='unresolved' or 'root_cause_scope' in cause:copy['root_cause_scope']=scope
        if normalize and canonical!=cause.get('root_cause_id'):
            copy.setdefault('original_root_cause_id',cause.get('root_cause_id'));copy['root_cause_id']=canonical
        if normalize and copy.get('original_root_cause_id') is not None:
            originals=list(copy.get('original_root_cause_ids') or [])
            if copy['original_root_cause_id'] not in originals:originals.insert(0,copy['original_root_cause_id'])
            copy['original_root_cause_ids']=originals
        output.append(cause if copy==cause else copy)
    return output


def _identity(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,default=str,separators=(',',':'))


def _plan(causes):
    from perfsage.interval_ops import native_library
    from .model_candidates import is_llm_candidate
    library=native_library()
    if not hasattr(library,'perfsage_conclusion_merge_abi') or _bound(library,'perfsage_conclusion_merge_abi',())()!=5:
        raise RuntimeError('Conclusion merge ABI mismatch; rebuild the C++ analysis library')
    codes={}
    def code(value):
        key=('text',value) if isinstance(value,str) else ('value',_identity(value))
        return codes.setdefault(key,len(codes))
    names=[];rows=[];markers=[];identities=[]
    for position,cause in enumerate(causes):
        hypothesis=cause.get('state_hypothesis') or cause
        mechanism=cause.get('root_cause_id') or hypothesis.get('mechanism') or (
            'function_load' if cause.get('primary_function') else '')
        names.append(str(mechanism).encode('utf-8'))
        qualifier={};identity_valid=True
        def qualify(key,value):
            nonlocal identity_valid
            if key in ('thread_id','owner_tid'):value=str(value)
            if key in qualifier and qualifier[key]!=value:identity_valid=False
            else:qualifier[key]=value
        for key in ('thread_id','request_id','transaction','file','owner_tid','lock_group'):
            if cause.get(key) is not None:qualify(key,cause[key])
        for field in _DETAILS:
            detail=hypothesis.get(field) or cause.get(field) or {}
            for key in ('request_id','transaction','file','owner_tid','gc_id'):
                if detail.get(key) is not None:qualify(key,detail[key])
        evidence=cause.get('primary_function_markers') or cause.get('trace_markers') or hypothesis.get('trace_markers') or []
        prepared=[];valid=True
        for marker in evidence:
            tid,name,a,b=(marker.get(key) for key in ('thread_id','name','start_ns','end_ns'))
            if (tid is None or not name or any(not isinstance(v,int) or isinstance(v,bool) or abs(v)>2**63-1 for v in (a,b)) or b<=a):
                valid=False;break
            ref=marker.get('source_function_ref') or {}
            source=marker.get('source_id',ref.get('source_id'))
            call_id=marker.get('source_call_id',ref.get('id'))
            if source is not None and ref.get('source_id') is not None and source!=ref['source_id']:
                valid=False;break
            original_name=marker.get('original_name') or name
            marker_name=[source,original_name,call_id] if source is not None or call_id is not None else original_name
            prepared.append((position,code(str(tid)),code(marker_name),a,b))
        status=cause.get('status') or cause.get('evidence_status') or hypothesis.get('status')
        # Grouping public labels does not assert that different requests, threads
        # or incomplete markers describe the same event. Their facts stay separate
        # in merged_explanations; only complete evidence permits coarse suppression.
        eligible=(not is_llm_candidate(cause) and bool(mechanism) and
            status!='candidate' and mechanism not in ('candidate','excluded_by_constraint'))
        coarse=cause.get('source') in ('trace_mechanism','deterministic_explanation','deterministic_public_mechanism','trace_interval_work') and not any(
            cause.get(key) for key in _CAUSAL)
        if cause.get('measurement_basis') not in (None,'exclusive_running'):coarse=False
        legacy_stage_cpu=(cause.get('source')=='deterministic_oh_frame_stage' and
            cause.get('measurement_basis') is None and cause.get('scheduler_state')=='running' and
            (cause.get('investigation_detail') or {}).get('accounting')=='innermost_observed_stage_partition')
        exact_stage=(cause.get('source') in ('deterministic_oh_frame_stage','trace_mechanism',
            'deterministic_explanation','deterministic_public_mechanism','trace_interval_work') and
            (cause.get('measurement_basis')=='exclusive_running' or legacy_stage_cpu) and status=='supported' and
            not cause.get('markers_truncated') and not any(cause.get(key) for key in _CAUSAL))
        amount=cause.get('impact_duration_ns')
        detail=hypothesis.get('function_detail') or {}
        if (mechanism=='function_load' and 'equivalent_exclusive_running_ns' in detail
                and 'equivalent_exclusive_running_delta_ns' not in detail):
            amount=detail['exclusive_running_ns']
        if amount is None:
            import math
            milliseconds=cause.get('impact_duration_ms')
            if isinstance(milliseconds,(float,int)) and not isinstance(milliseconds,bool) and math.isfinite(milliseconds):
                amount=round(milliseconds*1e6)
        if ((cause.get('primary_function') or exact_stage) and isinstance(amount,int) and
                not isinstance(amount,bool) and 0<amount<2**63-1):
            identities.append((position,2**63-1,amount))
        rows.append((code(qualifier) if qualifier else -1,code(cause.get('root_cause') or ''),
                     int(bool(cause.get('primary_function'))),2 if exact_stage else int(coarse),int(eligible),int(bool(evidence) and valid and identity_valid and not cause.get('markers_truncated')),
                     _SCOPES.index(cause.get('root_cause_scope','unresolved'))))
        if valid:markers.extend(prepared)
        identities.extend((position,code(key),code(value)) for key,value in qualifier.items())
    packed=np.asarray(rows,dtype=np.int64).reshape(-1,7);spans=np.asarray(markers,dtype=np.int64).reshape(-1,5)
    owners=np.empty(len(causes),dtype=np.int64);actions=np.empty(len(causes),dtype=np.int64)
    sources=np.empty(len(causes),dtype=np.int64)
    references=np.asarray(identities,dtype=np.int64).reshape(-1,3)
    strings=(ctypes.c_char_p*len(names))(*names)
    titles=(ctypes.c_char_p*len(causes))(*(str(c.get('root_cause') or '').encode('utf8') for c in causes))
    call=_bound(library,'perfsage_merge_conclusions',(ctypes.POINTER(ctypes.c_char_p),ctypes.POINTER(ctypes.c_char_p),_IP,ctypes.c_size_t,
        _IP,ctypes.c_size_t,_IP,ctypes.c_size_t,_IP,_IP,_IP))
    if call(strings,titles,packed.ctypes.data_as(_IP),len(causes),spans.ctypes.data_as(_IP),len(spans),
            references.ctypes.data_as(_IP),len(references),
            owners.ctypes.data_as(_IP),actions.ctypes.data_as(_IP),sources.ctypes.data_as(_IP)):
        raise ValueError('Invalid conclusion evidence batch')
    return list(zip(map(int,owners),map(int,actions))),list(map(int,sources))


def plan(causes):
    return _plan(identify_conclusions(causes))[0]


def _merge_details(first,extra):
    merged=dict(first)
    for key in ('trace_markers','baseline_trace_markers','semantic_tracks','evidence_refs',
                'trace_event_refs','trace_relation_refs'):
        values=list(first.get(key) or [])
        for value in extra.get(key) or []:
            if value not in values:values.append(value)
        if values:merged[key]=values
    detail=extra.get('evidence') or ''
    if detail and detail not in (first.get('evidence') or ''):
        merged['evidence']=((first['evidence']+'；') if first.get('evidence') else '')+'补充证据：'+detail
    for key in _RECORD_DETAILS:
        if not first.get(key) and extra.get(key):merged[key]=extra[key]
    records=list(first.get('merged_explanations') or [])
    for record in extra.get('merged_explanations') or []:
        if record not in records:records.append(record)
    if extra.get('root_cause_id')!=first.get('root_cause_id') or any(
            extra.get(key) is not None and extra.get(key)!=first.get(key) for key in _RECORD_DETAILS+('impact_duration_ms','root_cause','thread_id','lock_group','request_id','root_cause_scope','root_cause_thread_id','analysis_context','source','status')):
        record={key:extra[key] for key in ('root_cause_id','root_cause_scope','root_cause','source','evidence','impact_duration_ms',
            'thread_id','lock_group','request_id','root_cause_thread_id','analysis_context','status','original_root_cause_id',
            'trace_markers','primary_function_markers')+_RECORD_DETAILS if key in extra}
        if record not in records:records.append(record)
    if records:merged['merged_explanations']=records
    for key in ('thread_id','lock_group','request_id','root_cause_scope','root_cause_thread_id','original_root_cause_id'):
        values=list(first.get(key+'s') or [])
        for item in (first,extra):
            for value in ([item[key]] if item.get(key) is not None else [])+list(item.get(key+'s') or []):
                if value not in values:values.append(value)
        if len(values)>1 or (values and key=='original_root_cause_id'):merged[key+'s']=values
    events=list(first.get('lock_events') or [])
    for event in extra.get('lock_events') or []:
        if event not in events:events.append(event)
    if events:merged['lock_events']=events
    return first if merged==first else merged


def merge_conclusions(causes,context=None):
    """Keep the earliest root and its measurements; attach duplicate evidence."""
    causes=identify_conclusions(causes,context)
    if len(causes)<2:return list(causes)
    grouped={};output=[]
    decisions,sources=_plan(causes)
    for position,(owner,action) in enumerate(decisions):
        if owner==position:
            item=causes[position]
            if sources[position]!=position:
                item=dict(item,root_cause_id=causes[sources[position]]['root_cause_id'],
                    original_root_cause_id=item.get('original_root_cause_id',item.get('root_cause_id')))
            grouped[position]=len(output);output.append(item)
        elif action==1:
            target=grouped[owner];output[target]=_merge_details(output[target],causes[position])
    return output
