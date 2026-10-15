"""Compact whole-frame computation boundary and nonrecursive label projection.

No Trace, report or service object crosses the ABI. Fact dictionaries stay
owned by their caller. All transient views expire after this invocation.
"""
import ctypes
import numpy as np
from functools import lru_cache
from . import core,mechanism_kernel,supplementary_kernel,scenario_kernel
from .decision_kernel import _bound,supports

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p
_DP=ctypes.POINTER(ctypes.c_double)
STATES=('running','runnable','sleep','d','io')


@lru_cache(maxsize=8)
def _engine_available(library):
    return hasattr(library,'perfsage_frame_engine_abi') and _bound(library,'perfsage_frame_engine_abi',())()==11


def _scope_key(observation,constraints,policy):
    comparison=observation.get('comparison') or {}
    return (observation.get('thread_id'),observation.get('start_ns'),observation.get('end_ns'),
        observation.get('supply_judgment_scope'),observation.get('_pair_candidate_threshold'),comparison.get('status'),
        tuple((comparison.get('state_delta_ns') or {}).items()),
        id(comparison.get('function_deltas')),id(comparison.get('resource_delta')),
        repr(constraints),repr(policy))


class _Aux(ctypes.Structure):
    _fields_=[item for name in ('java','segments','d_rows','d_lexical','io')
        for item in ((name,_IP),(name+'_count',ctypes.c_size_t))]+[
        ('runnable',_DP),('blocker_states',_IP),
        ('waiting_priority',ctypes.c_double),('blocker_priority',ctypes.c_double),('priority_flags',_IP),
        ('target_priorities',_DP),('target_priority_count',ctypes.c_size_t),
        ('blocker_priorities',_DP),('blocker_priority_count',ctypes.c_size_t),
        ('low_minimum_ms',ctypes.c_double),('low_minimum_ratio',ctypes.c_double),('runnable_duration',ctypes.c_int64),
        ('diagnostic_functions',_IP),('diagnostic_function_count',ctypes.c_size_t)]


def prepare_aux(result,comparison,policy):
    from . import rules,kernel_wait_scope
    from .priority import low_priority_threshold
    from ..trace_markers import is_non_stack_marker
    from .rules import normalize_caller_symbol
    java=[];metadata=[];sleep=result.get('sleep_investigation') or {}
    active_states=result.get('states_ns') or {}
    for row in (result.get('functions') or []) if active_states.get('sleep',0)>0 else []:
        if is_non_stack_marker(row):continue
        name=str(row.get('name') or '')
        if not rules._JAVA_LOCK_RE.search(name):continue
        a=int(row.get('start_ns') or 0);b=int(row.get('end_ns') or 0)
        if b<=a:continue
        matches=list(rules._JAVA_LOCATION_RE.finditer(name));location=matches[-1] if matches else None
        caller='%s:%s'%(location.group(1),location.group(2)) if location else 'Java'
        metadata.append(dict(caller=caller,marker=name,lock_kind='java_monitor',
            source_file=location.group(1) if location else None,source_line=int(location.group(2)) if location else None))
        java.append((len(metadata)-1,caller,a,b))
    lexical={name:i for i,name in enumerate(sorted({row[1] for row in java}))}
    java=[(index,lexical[name],a,b) for index,name,a,b in java]
    segments=[(int(row.get('start_ns') or 0),int(row.get('end_ns') or 0)) for row in sleep.get('segments') or []]
    waits=result.get('kernel_wait_context') or {}
    d=kernel_wait_scope.prepare_d_wait((waits.get('blocked_reasons') or []) if active_states.get('d',0)>0 else [],normalize_caller_symbol)
    if d is None:return None
    allocation=rules._prepare_io_allocation((waits.get('io_requests') or []) if active_states.get('io',0)>0 else [])
    names=tuple(sorted(allocation.by_file));codes={name:i for i,name in enumerate(names)};io=[]
    for group,((a,b),members) in enumerate(allocation.interval_members.items()):
        for member in members:
            name=member['file'];meta=allocation.by_file.get(name) or {}
            io.append((group,member['index'],member['weight'],b-a,codes.get(name,-1),a,b,int(meta.get('has_page_weight',False))))
    context=result.get('resource_context') or {};priorities=context.get('target_runnable_priority_durations') or []
    threshold=low_priority_threshold(policy,context.get('priority_semantics'))
    runnable=int((result.get('states_ns') or {}).get('runnable') or 0)
    delta=comparison.get('resource_delta') or {};limit=delta.get('median_cpu_max_limit_delta');frequency=delta.get('median_cpu_frequency_delta')
    floats=[int(threshold is not None),0,threshold or 0,
            int(limit is not None),limit or 0,int(frequency is not None),frequency or 0]
    columns=[np.asarray(java,dtype=np.int64).reshape(-1,4),np.asarray(segments,dtype=np.int64).reshape(-1,2),
             d[0],d[1],np.asarray(io,dtype=np.int64).reshape(-1,8),np.asarray(floats,dtype=np.float64)]
    top=sleep.get('top_blocker') or {};blocker=top.get('result') or {};blocker_context=blocker.get('resource_context') or {}
    waiting_context=context
    for component in result.get('frame_thread_facts') or []:
        if component.get('thread_id')==top.get('waiting_thread_id'):
            waiting_context=component.get('resource_context') or {};break
    semantics=waiting_context.get('priority_semantics');waiting=waiting_context.get('target_scheduler_priority')
    priority_rows=blocker_context.get('target_runnable_priority_durations') or []
    blocker_priority=blocker_context.get('target_scheduler_priority')
    amounts=np.asarray([int((blocker.get('states_ns') or {}).get(state) or 0) for state in STATES],dtype=np.int64)
    def priority_columns(rows):
        return np.asarray([(row.get('duration_ns',0),int(row.get('scheduler_priority') is not None),
            row.get('scheduler_priority') or 0) for row in rows],dtype=np.float64).reshape(-1,3)
    target_rows=priority_columns(priorities);blocker_rows=priority_columns(priority_rows)
    direction=1 if semantics in ('linux_sched_lower_number_is_higher','aosp_sched_lower_number_is_higher',
        'harmony_sched_lower_number_is_higher') else 2 if semantics=='higher_number_is_higher' else 0
    flags=np.asarray([waiting is not None,blocker_priority is not None,
        semantics is not None and semantics==blocker_context.get('priority_semantics'),direction,0],dtype=np.int64)
    if any(column.size and np.max(np.abs(column))>2**53-1 for column in columns+[target_rows,blocker_rows]) or any(
        not np.isfinite(column).all() for column in (columns[-1],target_rows,blocker_rows)):return None
    ptr=lambda value:value.ctypes.data_as(_IP)
    diagnostic_functions=np.asarray([(int(not is_non_stack_marker(row)),
        int(bool(row.get('complete') and row.get('scheduler_coverage_complete',row.get('complete')))))
        for row in result.get('functions') or []],dtype=np.int64).reshape(-1,2)
    scope=_Aux(*[v for column in columns[:5] for v in (ptr(column),len(column))],
               columns[-1].ctypes.data_as(_DP),ptr(amounts),waiting or 0,blocker_priority or 0,ptr(flags),
               target_rows.ctypes.data_as(_DP),len(target_rows),blocker_rows.ctypes.data_as(_DP),len(blocker_rows),
               float(policy.get('low_priority_min_duration_ms',1)),float(policy.get('low_priority_min_runnable_ratio',.5)),runnable,
               ptr(diagnostic_functions),len(diagnostic_functions))
    return dict(scope=scope,columns=columns+[amounts,flags,target_rows,blocker_rows,diagnostic_functions],java=metadata,d_names=d[2],io_names=names,io_metadata=allocation.by_file)


def project_aux(packet,out):
    from .kernel_wait_scope import project_d_wait
    columns=[(np.ctypeslib.as_array(out.auxiliary_columns[i],shape=(out.auxiliary_sizes[i],)).copy()
              if out.auxiliary_sizes[i] else np.empty(0,dtype=np.int64)).reshape(-1,width)
             for i,width in enumerate((2,2,3,4,3))]
    java=None
    if out.java_index>=0:
        java=dict(packet['java'][out.java_index],duration_ns=int(out.java_impact),impact_duration_ns=int(out.java_impact),
                  intervals=[dict(start_ns=int(a),end_ns=int(b)) for a,b in columns[0]])
    files=[]
    for code,count,impact,pages in columns[3]:
        name=packet['io_names'][int(code)];meta=packet['io_metadata'][name]
        files.append(dict(file=name,file_identity_kind=meta['file_identity_kind'],count=int(count),
            impact_duration_ns=int(impact),average_event_impact_ns=int(impact)/int(count) if count else 0,
            estimated=True,estimation_method=('io_interval_weighted_by_folio_pages' if pages else
                'io_interval_equal_share_by_official_event' if meta['file_identity_kind']=='official_path' else
                'io_interval_equal_share_by_filemap_event'),intervals=[]))
    for index,a,b in columns[4]:files[int(index)]['intervals'].append(dict(start_ns=int(a),end_ns=int(b)))
    return java,project_d_wait(packet['d_names'],columns[1:3]),files,int(out.runnable_branch)


class _Node(ctypes.Structure):
    _fields_=[('abi_version',ctypes.c_uint64),('states',_IP),
        ('state_count',ctypes.c_size_t),('delta_count',ctypes.c_size_t)]+[
        (name,ctypes.c_int64) for name in ('paired','tid','waiting_tid','child','maximum','guard')]+[
        ('wait_facts',_IP),('running',ctypes.POINTER(core._RunningScope)),
        ('running_output',ctypes.POINTER(core._RunningResult)),
        ('mechanisms',ctypes.POINTER(mechanism_kernel._Scope)),('auxiliary',ctypes.POINTER(_Aux)),('independent',ctypes.c_int64),
        ('names',ctypes.POINTER(ctypes.c_char_p)),('name_sizes',ctypes.POINTER(ctypes.c_size_t)),
        ('supplementary',ctypes.POINTER(supplementary_kernel._Scope)),('scenarios',ctypes.POINTER(scenario_kernel._Scope)),
        ('pair_functions',_IP),('pair_function_count',ctypes.c_size_t),('pair_minimum',ctypes.c_int64),('excluded_mechanisms',_IP)]


class _Output(ctypes.Structure):
    _fields_=[('plans',_IP),('wait_plan',_IP),('active',ctypes.c_int64),
        ('running_complete',ctypes.c_int64),('mechanism_columns',_IP*9),
        ('mechanism_sizes',ctypes.c_size_t*9),('java_index',ctypes.c_int64),('java_impact',ctypes.c_int64),
        ('runnable_branch',ctypes.c_int64),('auxiliary_columns',_IP*5),('auxiliary_sizes',ctypes.c_size_t*5),('blocker_priority',ctypes.c_int64*4),
        ('component_choices',ctypes.c_int64*3),('running_clue',ctypes.c_int64*3),
        ('supplementary_columns',_IP*4),('supplementary_sizes',ctypes.c_size_t*4),
        ('scenario_columns',_IP*4),('scenario_sizes',ctypes.c_size_t*4),('pair_functions',_IP),('pair_function_size',ctypes.c_size_t),
        ('priority_choices',ctypes.c_int64*4),('function_counts',ctypes.c_int64*2),('known_state_total',ctypes.c_int64),
        ('verdicts',ctypes.c_int64*20)]


def analyze(observation,facts,constraints,policy,selected_state,projector):
    return analyze_many([(observation,facts,constraints,policy,selected_state)],projector)[0]


def _prepare(observation,facts,constraints,policy,selected_state):
    if not supports('perfsage_frame_engine_abi'):return None
    from perfsage.interval_ops import native_library
    if not _engine_available(native_library()):
        raise RuntimeError('investigation kernel ABI mismatch; rebuild the native kernel')
    result=facts.get('result') or facts
    invocation=_scope_key(observation,constraints,policy)
    if getattr(result,'_frame_computed',False) and getattr(result,'_frame_scope_key',None)==invocation:
        return dict(cached=True,observation=observation,facts=facts,constraints=constraints,
                    policy=policy,selected_state=selected_state)
    nodes=[];seen={};current=observation;source=result;source_identity=result
    initial=tuple(observation.get('_sleep_dependency_path',()))
    try:
        while True:
            identity=(id(source_identity),current.get('thread_id'))
            if identity in seen:
                nodes[-1]['child']=seen[identity];break
            seen[identity]=len(nodes)
            prepared=mechanism_kernel.MechanismFacts(source)
            states=prepared.get('states_ns') or {}
            if set(states)-set(STATES):return None
            comparison=current.get('comparison') or {}
            deltas=comparison.get('state_delta_ns') or {} if comparison.get('status') in ('paired','cohort') else {}
            if set(deltas)-set(STATES):return None
            values=[v for mapping in (states,deltas) for name,amount in mapping.items()
                    for v in (STATES.index(name),amount)]
            tid=current.get('thread_id');sleep=prepared.get('sleep_investigation') or {};top=sleep.get('top_blocker') or {}
            waiting=top.get('waiting_thread_id',tid)
            wait=[0,int(bool(top.get('result'))),int(bool(sleep.get('segments'))),
                0,int(top.get('contribution_ns') or 0),
                int(bool(prepared.get('android_frame_scope') or prepared.get('joint_frame_scope'))),top.get('thread_id',-1)]
            maximum=policy.get('max_wakeup_depth',8)
            if any(not isinstance(v,int) or abs(v)>2**53-1 for v in values+wait+[tid,waiting,maximum]+list(initial)):return None
            allowed=constraints.get('allowed_thread_ids') if not nodes else None
            guard=(allowed is not None and tid not in set(int(v) for v in allowed)) or (
                prepared.get('thread_identity') or {}).get('status')=='multiple_incarnations' or (
                    not sum(states.values()) and not top.get('result'))
            running=core.prepare_running_scope(current,prepared,comparison,0,policy) if states.get('running',0)>0 and not guard else None
            # Unsupported native encodings must delegate the complete old path.
            if states.get('running',0)>0 and not guard and running is None:return None
            mechanisms=mechanism_kernel.prepare(current,prepared,policy)
            if mechanisms is None and current.get('end_ns',0)>current.get('start_ns',0):return None
            auxiliary=prepare_aux(prepared,comparison,policy)
            if auxiliary is None:return None
            supplementary=supplementary_kernel.prepare(current,prepared,policy)
            if supplementary is None and current.get('end_ns',0)>current.get('start_ns',0):return None
            scenarios=scenario_kernel.prepare(current,prepared,policy) if (prepared.get('scenario_evidence') or {}).get('records') else None
            if scenarios is None and (prepared.get('scenario_evidence') or {}).get('records') and current.get('end_ns',0)>current.get('start_ns',0):return None
            record=dict(observation=current,result=prepared,states=np.asarray(values,dtype=np.int64),
                counts=(len(states),len(deltas)),wait=np.asarray(wait,dtype=np.int64),auxiliary=auxiliary,
                running=running,mechanisms=mechanisms,supplementary=supplementary,scenarios=scenarios,child=-1,guard=int(bool(guard)),tid=tid,waiting=waiting,maximum=maximum,
                plans=np.empty((6,4),dtype=np.int64),wait_plan=np.empty(2,dtype=np.int64),independent=0)
            if nodes:nodes[-1]['child']=len(nodes)
            nodes.append(record)
            if not top.get('result'):break
            # Encoding is bounded even for hostile cyclic payloads. The native
            # engine decides whether a next scope is causally reachable.
            if len(nodes)>maximum+2:break
            from perfsage.vnext.contracts import stable_id
            current=dict(observation_id=stable_id('sleep-blocker',[current.get('observation_id'),top.get('thread_id')]),
                thread_id=top.get('thread_id'),start_ns=0,end_ns=int(top.get('contribution_ns') or 0),
                supply_judgment_scope='sleep_blocker',comparison={'status':'single_dataset'})
            source_identity=top['result']
            child_states=dict(source_identity.get('states_ns') or {})
            child_states['sleep']=0
            # The blocker’s own Sleep belongs to the parent dependency edge;
            # exclude it from the child's root-cause analysis while retaining
            # the original object identity for cycle detection.
            source=dict(source_identity,states_ns=child_states)
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError):return None
    for owner_index,owner in enumerate(list(nodes)):
        components=[]
        for component in owner['result'].get('frame_thread_facts') or []:
            prepared=mechanism_kernel.MechanismFacts(component);states=prepared.get('states_ns') or {}
            if set(states)-set(STATES):return None
            if not any(states.get(state,0)>0 for state in ('runnable','d','io')):
                components.append(component);continue
            tid=next((row.get('thread_id') for row in component.get('functions') or []),component.get('thread_id'))
            if not isinstance(tid,int):return None
            auxiliary=prepare_aux(prepared,owner['observation'].get('comparison') or {},policy)
            if auxiliary is None:return None
            values=[v for name,amount in states.items() for v in (STATES.index(name),amount)]
            if any(not isinstance(value,int) or abs(value)>2**53-1 for value in values):return None
            nodes.append(dict(result=prepared,states=np.asarray(values,dtype=np.int64),counts=(len(states),0),
                wait=np.zeros(7,dtype=np.int64),auxiliary=auxiliary,child=-1,guard=0,tid=tid,waiting=tid,
                maximum=policy.get('max_wakeup_depth',8),plans=np.empty((6,4),dtype=np.int64),
                wait_plan=np.empty(2,dtype=np.int64),independent=owner_index+1,running=None,mechanisms=None,supplementary=None,scenarios=None,
                observation=dict(owner['observation'],thread_id=tid)))
            components.append(prepared)
        if components:owner['result']['frame_thread_facts']=components
    inputs=(_Node*len(nodes))();outputs=(_Output*len(nodes))()
    ptr=lambda value:value.ctypes.data_as(_IP)
    from .mechanism_kernel import NETWORK_NAMES
    mechanisms=('function_load','cpu_supply','lock_contention','sleep_dependency','io_blocking',
        'priority_insufficiency','gc_completion_wait','cpu_scheduling_delay','interrupt_pressure','priority_inversion')+NETWORK_NAMES
    excluded=set(constraints.get('exclude_mechanisms') or [])
    exclusions=np.asarray([int(name in excluded) for name in mechanisms],dtype=np.int64)
    for i,row in enumerate(nodes):
        row['excluded_mechanisms']=exclusions
        running=row['running'];mechanisms=row['mechanisms']
        names=[name.encode('utf8') for name in running[2].names] if running else []
        row['names']=names;row['name_pointers']=(ctypes.c_char_p*len(names))(*names)
        row['name_sizes']=(ctypes.c_size_t*len(names))(*(len(name) for name in names))
        pair_rows=[];minimum=row['observation'].get('_pair_candidate_threshold',0)
        if minimum and running:
            name_codes={name:position for position,name in enumerate(running[2].names)}
            incomplete={f.get('name') for f in row['result'].get('functions') or [] if f.get('marker_complete') is False}
            for detail in (row['observation'].get('comparison') or {}).get('function_deltas') or []:
                name=detail['function'];delta=detail.get('exclusive_running_delta_ns',0)
                if not isinstance(delta,int) or not -2**63<=delta<=2**63-1:return None
                pair_rows.append((name_codes.get(name,-1),delta,int(name in incomplete)))
        if not isinstance(minimum,int) or not 0<=minimum<=2**53-1:return None
        row['pair_functions']=np.asarray(pair_rows,dtype=np.int64).reshape(-1,3)
        inputs[i]=_Node(1,ptr(row['states']),*row['counts'],
            int(not row['independent'] and (row['observation'].get('comparison') or {}).get('status') in ('paired','cohort')),
            row['tid'],row['waiting'],row['child'],row['maximum'],row['guard'],ptr(row['wait']),
            ctypes.pointer(running[0]) if running else None,ctypes.pointer(running[1]) if running else None,
            ctypes.pointer(mechanisms.scope) if mechanisms else None,ctypes.pointer(row['auxiliary']['scope']),row['independent'],
            row['name_pointers'],row['name_sizes'],ctypes.pointer(row['supplementary'].scope) if row['supplementary'] else None,
            ctypes.pointer(row['scenarios'].scope) if row['scenarios'] else None,
            ptr(row['pair_functions']),len(row['pair_functions']),minimum,ptr(exclusions))
        outputs[i]=_Output(ptr(row['plans']),ptr(row['wait_plan']))
    ancestry=np.asarray(initial,dtype=np.int64);order=np.empty(len(nodes),dtype=np.int64);count=ctypes.c_size_t()
    return dict(cached=False,nodes=nodes,inputs=inputs,outputs=outputs,ancestry=ancestry,
                order=order,count=count,facts=facts,constraints=constraints,
                policy=policy,selected_state=selected_state)


class _Request(ctypes.Structure):
    _fields_=[('nodes',ctypes.POINTER(_Node)),('count',ctypes.c_size_t),
        ('initial',_IP),('initial_count',ctypes.c_size_t),('output',ctypes.POINTER(_Output)),
        ('postorder',_IP),('postorder_count',ctypes.POINTER(ctypes.c_size_t))]


def prepare_frames(requests):
    """Prepare borrowed inputs for a frame-only or combined measurement batch."""
    requests=list(requests)
    packets=[_prepare(*request) for request in requests]
    active=[packet for packet in packets if packet is not None and not packet['cached']]
    ptr=lambda value:value.ctypes.data_as(_IP)
    batch=(_Request*len(active))(*[_Request(packet['inputs'],len(packet['nodes']),
        ptr(packet['ancestry']),len(packet['ancestry']),packet['outputs'],ptr(packet['order']),
        ctypes.pointer(packet['count'])) for packet in active])
    return packets,active,batch


def project_frames(prepared,projector):
    """Project while the native batch owns all result views."""
    return [_project(packet,projector) if packet else None for packet in prepared[0]]


def analyze_many(requests,projector):
    """Prepare bounded views, execute once, project in original request order."""
    prepared=prepare_frames(requests)
    packets,active,batch=prepared
    if not active:return project_frames(prepared,projector)
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_analyze_frames'):
        return [None]*len(packets)
    function=_bound(library,'perfsage_analyze_frames',
                    (ctypes.POINTER(_Request),ctypes.c_size_t,ctypes.POINTER(_VP)))
    handle=_VP()
    code=function(batch,len(batch),ctypes.byref(handle))
    if code:return [None]*len(packets)
    free=_bound(library,'perfsage_frames_result_free',(_VP,))
    free.restype=None
    try:
        return project_frames(prepared,projector)
    finally:free(handle)


def _project(packet,projector):
    facts=packet['facts'];constraints=packet['constraints'];policy=packet['policy']
    selected_state=packet['selected_state']
    if packet['cached']:
        return projector(packet['observation'],facts,constraints,policy,selected_state)
    nodes=packet['nodes'];outputs=packet['outputs'];order=packet['order'];count=packet['count']
    for index in order[:count.value]:
        i=int(index);row=nodes[i];result=row['result'];out=outputs[i]
        result._frame_computed=True;result._frame_plans=row['plans'];result._frame_wait=row['wait_plan']
        result._frame_function_counts=tuple(map(int,out.function_counts))
        result._frame_known_state_total=int(out.known_state_total)
        result._frame_verdicts=np.asarray(list(out.verdicts),dtype=np.int64).reshape(5,4)
        result._frame_scope_key=_scope_key(row['observation'],constraints if not i else {
            k:v for k,v in constraints.items() if k!='allowed_thread_ids'},policy)
        result._frame_blocker_priority=list(out.blocker_priority)
        result._frame_priority_choices=list(out.priority_choices)
        result._frame_running_clue=list(out.running_clue)
        result._frame_components={state:nodes[int(index)]['result'] for state,index in
            zip(('runnable','d','io'),out.component_choices) if index>=0}
        if not row['guard']:
            result._frame_java,result._frame_d,result._frame_io,result._frame_runnable=project_aux(row['auxiliary'],out)
        else:result._frame_java=None
        if row['independent']:continue
        result._frame_running=core.project_running_scope(row['running']) if out.running_complete else None
        if row['observation'].get('_pair_candidate_threshold') and row['running'] is not None:
            choices=_project_function_candidates(out)
            if row.get('pair_names') is not None:
                by_name=dict(zip(row['pair_names'],choices))
                choices=[by_name[detail['function']] for detail in
                         row['observation']['comparison'].get('function_deltas') or []]
            result._frame_function_candidates=choices
        if row['supplementary'] is not None:
            columns=[(np.ctypeslib.as_array(out.supplementary_columns[k],shape=(out.supplementary_sizes[k],)).copy()
                if out.supplementary_sizes[k] else np.empty(0,dtype=np.int64)).reshape(-1,width)
                for k,width in enumerate((3,3,2,2))]
            key=(row['tid'],row['observation'].get('start_ns'),row['observation'].get('end_ns'),policy.get('explanation_min_duration_ms',1))
            result._supplementary_batch=(key,supplementary_kernel.project(row['supplementary'],columns))
        scenario_output={}
        if row['scenarios'] is not None:
            columns=[(np.ctypeslib.as_array(out.scenario_columns[k],shape=(out.scenario_sizes[k],)).copy()
                if out.scenario_sizes[k] else np.empty(0,dtype=np.int64)).reshape(-1,width)
                for k,width in enumerate((7,3,2,1))]
            scenario_output=scenario_kernel.project(row['scenarios'],columns)
        result._scenario_batch=((row['tid'],row['observation'].get('start_ns'),row['observation'].get('end_ns'),
            policy.get('explanation_min_duration_ms',1)),scenario_output)
        child=row['child'];result._frame_nested=nodes[child].get('projection') if child>=0 else None
        result._frame_nested_counts=getattr(nodes[child]['result'],'_frame_function_counts',None) if child>=0 else None
        if row['mechanisms'] is not None:
            columns=[(np.ctypeslib.as_array(out.mechanism_columns[k],shape=(out.mechanism_sizes[k],)).copy()
                if out.mechanism_sizes[k] else np.empty(0,dtype=np.int64)).reshape(-1,width)
                for k,width in enumerate((3,3,3,1,1,5,3,2,3))]
            packet=row['mechanisms']
            key=(row['tid'],packet.finding.get('start_ns'),packet.finding.get('end_ns'),
                packet.finding.get('supply_judgment_scope'),policy.get('network_min_duration_ms',1))
            result._mechanism_batches[key]=(mechanism_kernel.project_gc(packet,columns),mechanism_kernel.project_network(packet,columns))
            result._gc_batches[key[:4]]=result._mechanism_batches[key][0]
        child_constraints={k:v for k,v in constraints.items() if k!='allowed_thread_ids'} if i else constraints
        current=row['observation']
        row['projection']=projector(current,dict(result=result),child_constraints,policy,selected_state if i==0 else None)
    root=nodes[0]
    # Keep the transient scope available for state-mix projections only.
    if isinstance(facts.get('result'),mechanism_kernel.MechanismFacts):
        facts['result'].__dict__.update(root['result'].__dict__)
        if root['result'].get('frame_thread_facts'):
            facts['result']['frame_thread_facts']=root['result']['frame_thread_facts']
    return root['projection']


def _project_function_candidates(out):
    # Only independent Python scalars survive the batch result owner.
    from .columns import borrowed_i64
    return [(int(status),int(amount)) for status,amount in borrowed_i64(out.pair_functions,out.pair_function_size,2)]
