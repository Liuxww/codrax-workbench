"""Borrow source facts; native code owns Binder/FFRT identities and chains."""
import ctypes
import weakref
from bisect import bisect_right
import numpy as np
from .decision_kernel import _bound
from .columns import borrowed_i64

_IP=ctypes.POINTER(ctypes.c_int64)
_VP=ctypes.c_void_p


class _Binder(ctypes.Structure):
    _fields_=[(key,ctypes.c_int64) for key in ('time','tid','pid','incarnation','reply','flags','dest_tid','dest_pid')]+[
        ('transaction',ctypes.c_uint64),('receive',ctypes.c_int64),('ordinal',ctypes.c_int64)]


class _Function(ctypes.Structure):
    _fields_=[(key,ctypes.c_int64) for key in ('start','end','tid','pid','process_incarnation','complete')]+[('name',ctypes.c_char_p)]


class _Async(ctypes.Structure):
    _fields_=[(key,ctypes.c_int64) for key in ('start','end','tid','pid','incarnation','kind')]+[
        ('name',ctypes.c_char_p),('cookie',ctypes.c_char_p)]


def _integer(value,default=-1):
    if value is None:return default
    if isinstance(value,bool) or not isinstance(value,(int,np.integer)):raise ValueError('invalid lifecycle integer')
    value=int(value)
    if not -(2**53-1)<=value<=2**53-1:raise ValueError('lifecycle integer out of range')
    return value


class Source:
    def __init__(self,raw,*,capability_binding=None):
        from ..interval_ops import native_library
        from ..trace_markers import is_non_stack_marker
        self.library=native_library();self.functions=[];self.function_tids=[];self.events=[];self._keep=[];self.handle=_VP()
        from ..evolution.runtime import permits_lock
        self.capability_binding=capability_binding
        lock_enabled=permits_lock(self.capability_binding,self.library)
        pthread_enabled=permits_lock(self.capability_binding,self.library,'bionic_pi_owner_wait_chain_v1')
        self.task_lock_context_enabled=permits_lock(self.capability_binding,self.library,'oh_ffrt_lock_context_v1')
        self.lock_enabled=lock_enabled or pthread_enabled
        self.async_clock=raw.get('timestamp_clock_id') or 'unverified_source_clock'
        if not hasattr(self.library,'perfsage_public_lifecycle_abi') or _bound(self.library,'perfsage_public_lifecycle_abi',())()!=1:
            raise RuntimeError('Public lifecycle kernel ABI 1 required; rebuild the C++ library')
        if not hasattr(self.library,'perfsage_public_lifecycle_task_context_abi') or _bound(self.library,'perfsage_public_lifecycle_task_context_abi',())()!=1:
            raise RuntimeError('Public lifecycle task context ABI 1 required; rebuild the C++ library')
        if not hasattr(self.library,'perfsage_public_lifecycle_block_sites_abi') or _bound(self.library,'perfsage_public_lifecycle_block_sites_abi',())()!=1:
            raise RuntimeError('Public lifecycle block sites ABI 1 required; rebuild the C++ library')
        if not hasattr(self.library,'perfsage_public_lifecycle_async_abi') or _bound(self.library,'perfsage_public_lifecycle_async_abi',())()!=1:
            raise RuntimeError('Public lifecycle async observation ABI 1 required; rebuild the C++ library')
        from .public_mechanisms import _verified_baseline
        self.baseline=_verified_baseline(self.library)
        lives=raw.get('thread_lifecycles') or {};owners=raw.get('thread_process_ids') or {}
        starts={str(tid):[row['start_ns'] for row in rows] for tid,rows in lives.items()}
        def incarnation(tid,stamp):
            rows=lives.get(str(tid),lives.get(tid)) or [];times=starts.get(str(tid),[])
            pos=bisect_right(times,stamp)-1
            if pos<0:return -1
            row=rows[pos];end=row.get('end_ns')
            return _integer(row.get('incarnation')) if end is None or stamp<end else -1
        def pid(tid):return _integer(owners.get(str(tid),owners.get(tid)))
        events=[]
        for event in raw.get('binder_events') or []:
            kind=event.get('event')
            if kind not in ('binder_transaction','binder_transaction_received'):continue
            identity=event.get('transaction')
            if isinstance(identity,bool) or not isinstance(identity,int) or not 0<=identity<2**64:continue
            stamp=_integer(event.get('timestamp_ns'));tid=_integer(event.get('emitter_tid'))
            ordinal=len(self.events);self.events.append(event)
            events.append(_Binder(stamp,tid,pid(tid),incarnation(tid,stamp),_integer(event.get('reply')),
                _integer(event.get('flags')),_integer(event.get('dest_thread')),_integer(event.get('dest_proc')),
                identity,int(kind=='binder_transaction_received'),ordinal))
        functions=[];asynchronous=[];self.async_inputs=[];lock_functions=[];self.lock_inputs=[];self.lock_wakes=[]
        def encode_input(value):
            text=str(value).encode('utf8')
            if b'\0' in text:raise ValueError('NUL in async observation input')
            self._keep.append(text);return text
        for event in raw.get('async_marker_endpoints') or []:
            stamp=_integer(event.get('timestamp_ns'));tid=_integer(event.get('emitter_tid'))
            self.async_inputs.append(event)
            asynchronous.append(_Async(stamp,stamp,tid,-1,-1,0,encode_input(event.get('body','')),None))
        # The explicit compatibility path transports only native-selected names.
        # Unique strings keep the transport mask compact; no Python grammar.
        names=list(dict.fromkeys(str(row.get('name') or '')
            for rows in (raw.get('functions') or {}).values() for row in rows))
        encoded_names=[name.encode('utf8') for name in names]
        if any(b'\0' in name for name in encoded_names):raise ValueError('NUL in lifecycle function name')
        if not hasattr(self.library,'perfsage_public_lifecycle_function_mask'):
            raise RuntimeError('Native lifecycle name selection unavailable; rebuild the C++ library')
        name_inputs=(ctypes.c_char_p*len(encoded_names))(*encoded_names)
        mask=np.empty(len(names),dtype=np.uint8)
        select=_bound(self.library,'perfsage_public_lifecycle_function_mask',
            (ctypes.POINTER(ctypes.c_char_p),ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint8)))
        if select(name_inputs,len(names),mask.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))):
            raise ValueError('Invalid native lifecycle name selection input')
        selected_names={name for name,selected in zip(names,mask) if selected}
        for tid,rows in (raw.get('functions') or {}).items():
            tid=int(tid);owner=pid(tid)
            for row in rows:
                name=str(row.get('name') or '')
                if (lock_enabled and 'contention' in name.casefold()) or (pthread_enabled and 'Contending for pthread mutex' in name):
                    begin=_integer(row.get('start_ns'));finish=_integer(row.get('end_ns'))
                    if finish>begin:
                        encoded=name.encode();self._keep.append(encoded)
                        epoch=incarnation(owner,begin)
                        complete=(not is_non_stack_marker(row) and row.get('marker_complete',True) and row.get('complete',True)
                            and epoch>0 and epoch==incarnation(owner,finish-1))
                        self.lock_inputs.append(dict(row,thread_id=tid))
                        lock_functions.append(_Function(begin,finish,tid,owner,epoch,int(complete),encoded))
                if row.get('async_source_kind')=='official_callstack_materialized_span':
                    begin=_integer(row.get('start_ns'));finish=_integer(row.get('end_ns'))
                    self.async_inputs.append(row)
                    epoch=incarnation(owner,begin)
                    if epoch!=incarnation(owner,max(begin,finish-1)):epoch=-1
                    asynchronous.append(_Async(begin,finish,tid,owner,epoch,1,
                        encode_input(row.get('async_exact_name') or name),encode_input(row.get('cookie',''))))
                if name not in selected_names:continue
                begin=_integer(row.get('start_ns'));finish=_integer(row.get('end_ns'))
                encoded=name.encode();self._keep.append(encoded);self.functions.append(row);self.function_tids.append(tid)
                epoch=incarnation(owner,begin);last=max(begin,finish-1)
                complete=(not is_non_stack_marker(row) and row.get('marker_complete',True) and row.get('complete',True)
                    and epoch>0 and epoch==incarnation(owner,last) and incarnation(tid,begin)>0
                    and incarnation(tid,begin)==incarnation(tid,last))
                functions.append(_Function(begin,finish,tid,owner,epoch,int(complete),encoded))
        states=[];participants={row.tid for row in events}|{row.tid for row in lock_functions}
        for tid,rows in (raw.get('states') or {}).items():
            tid=int(tid)
            if tid<=0 or tid not in participants:continue
            for row in rows:
                state={'running':0,'runnable':1,'sleep':2,'d':3,'io':4}.get(row[2])
                if state is None:continue
                begin,finish=_integer(row[0]),_integer(row[1]);epoch=incarnation(tid,begin)
                if epoch>0:states.append((tid,epoch,state,begin,finish))
        packed=np.ascontiguousarray(states,dtype=np.int64).reshape(-1,5)
        from .explanations import _link_intervals,_timestamp
        explicit=[]
        for row in raw.get('scenario_records') or []:
            if not isinstance(row,dict) or row.get('family')!='ipc':continue
            try:
                caller=_integer((row.get('relationship') or {}).get('waiting_thread_id'))
                _link_intervals(row,caller)
                times=[_integer(_timestamp(row[key])) for key in ('sent_ns','received_ns','start_ns','end_ns','reply_received_ns')]
                explicit.append((caller,_integer(row.get('worker_tid')),*times,_integer(row.get('flags')),
                    int(row.get('reply_to')==row.get('id'))))
            except (KeyError,ValueError,TypeError,AttributeError):continue
        supplied=np.ascontiguousarray(explicit,dtype=np.int64).reshape(-1,9)
        events=(_Binder*len(events))(*events);functions=(_Function*len(functions))(*functions)
        async_rows=(_Async*len(asynchronous))(*asynchronous)
        call=_bound(self.library,'perfsage_public_lifecycle_create_observed',(ctypes.POINTER(_Binder),ctypes.c_size_t,
            ctypes.POINTER(_Function),ctypes.c_size_t,_IP,ctypes.c_size_t,_IP,ctypes.c_size_t,
            ctypes.POINTER(_Async),ctypes.c_size_t,ctypes.c_int64,ctypes.POINTER(_VP)))
        retention=2 if (raw.get('fact_capabilities') or {}).get('async_raw_endpoints')=='unavailable_from_callstack' else 0
        status=call(events,len(events),functions,len(functions),packed.ctypes.data_as(_IP),len(packed),
            supplied.ctypes.data_as(_IP),len(supplied),async_rows,len(async_rows),retention,ctypes.byref(self.handle))
        if status:raise ValueError('Invalid public lifecycle source: '+str(status))
        free=_bound(self.library,'perfsage_public_lifecycle_free',(_VP,));free.restype=None
        self._finalizer=weakref.finalize(self,free,self.handle)
        if not hasattr(self.library,'perfsage_public_lifecycle_locks_abi') or _bound(self.library,'perfsage_public_lifecycle_locks_abi',())()!=1:
            raise RuntimeError('Lock wait-chain ABI 1 required; rebuild the C++ library')
        actors=[];wake_rows=[]
        for tid,rows in (lives.items() if lock_functions else ()):
            owner=pid(tid)
            if owner<=0:continue
            for row in rows:
                epoch=_integer(row.get('incarnation'))
                if row.get('end_ns')==row['start_ns']:continue
                if epoch>0:actors.append((int(tid),owner,epoch,_integer(row['start_ns']),
                    2**53-1 if row.get('end_ns') is None else _integer(row['end_ns'])))
        lock_participants={row.tid for row in lock_functions}
        for tid,rows in ((raw.get('wakes') or {}).items() if lock_functions else ()):
            if int(tid) not in lock_participants:continue
            for row in rows:
                a=row.get('wait_start_ns');b=row.get('timestamp_ns');worker=row.get('waker_tid')
                if a is None or b is None or worker is None or b<=a or worker<=0:continue
                wake_rows.append((int(tid),_integer(worker),_integer(a),_integer(b),len(self.lock_wakes)))
                self.lock_wakes.append(row)
        actor_columns=np.ascontiguousarray(actors,dtype=np.int64).reshape(-1,5)
        wake_columns=np.ascontiguousarray(wake_rows,dtype=np.int64).reshape(-1,5)
        lock_rows=(_Function*len(lock_functions))(*lock_functions)
        symbol='perfsage_public_lifecycle_add_locks'
        if pthread_enabled:
            symbol='perfsage_public_lifecycle_add_pthread_locks'
            if not hasattr(self.library,'perfsage_public_lifecycle_pthread_locks_abi') or _bound(self.library,'perfsage_public_lifecycle_pthread_locks_abi',())()!=1:
                raise RuntimeError('Bionic PI wait-chain ABI 1 required; rebuild the C++ library')
        register=_bound(self.library,symbol,(_VP,ctypes.POINTER(_Function),ctypes.c_size_t,
            _IP,ctypes.c_size_t,_IP,ctypes.c_size_t,_IP,ctypes.c_size_t))
        status=register(self.handle,lock_rows,len(lock_rows),actor_columns.ctypes.data_as(_IP),len(actor_columns),
            wake_columns.ctypes.data_as(_IP),len(wake_columns),packed.ctypes.data_as(_IP),len(packed))
        if status:raise ValueError('Invalid lock wait-chain source: '+str(status))
        if self.task_lock_context_enabled:
            if not hasattr(self.library,'perfsage_public_lifecycle_task_lock_context_abi') or _bound(self.library,'perfsage_public_lifecycle_task_lock_context_abi',())()!=1:
                raise RuntimeError('FFRT task lock context ABI 1 required; rebuild the C++ library')
            if _bound(self.library,'perfsage_public_lifecycle_enable_task_lock_context',(_VP,))(self.handle):
                raise ValueError('Invalid FFRT task lock context source')

    def query(self,tid,start,end,excluded=(),limit=256):
        omit=np.asarray(excluded,dtype=np.int64);handle=_VP()
        call=_bound(self.library,'perfsage_public_lifecycle_query',(_VP,*([ctypes.c_int64]*3),_IP,
            ctypes.c_size_t,ctypes.c_size_t,ctypes.POINTER(_VP)))
        status=call(self.handle,tid,start,end,omit.ctypes.data_as(_IP),len(omit),limit,ctypes.byref(handle))
        if status:raise ValueError('Invalid public lifecycle query: '+str(status))
        free=_bound(self.library,'perfsage_public_lifecycle_result_free',(_VP,));free.restype=None
        try:
            pointers=(_IP*4)();sizes=(ctypes.c_size_t*4)()
            view=_bound(self.library,'perfsage_public_lifecycle_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
            if view(handle,pointers,sizes):raise RuntimeError('invalid public lifecycle output')
            columns=[borrowed_i64(pointers[i],sizes[i],width) for i,width in enumerate((12,3,6,1))]
            context_pointer=_IP();context_size=ctypes.c_size_t()
            context_view=_bound(self.library,'perfsage_public_lifecycle_task_context_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
            if context_view(handle,ctypes.byref(context_pointer),ctypes.byref(context_size)):
                raise RuntimeError('invalid public task context output')
            contexts={int(row[0]):tuple(map(int,row[1:])) for row in borrowed_i64(context_pointer,context_size.value,6)}
            block_pointer=_IP();block_size=ctypes.c_size_t()
            block_view=_bound(self.library,'perfsage_public_lifecycle_block_site_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
            if block_view(handle,ctypes.byref(block_pointer),ctypes.byref(block_size)):
                raise RuntimeError('invalid public block site output')
            blocks=[]
            for identity,position,code,pid,epoch in borrowed_i64(block_pointer,block_size.value,5):
                marker=self.functions[int(position)];site=self.baseline['lifecycle']['ffrt_block_sites'][int(code)-1]
                blocks.append(dict(identity='public-ffrt:'+str(int(identity)),process_id=int(pid),process_incarnation=int(epoch),
                    emitter_tid=tid,tag=site['tag'],label=site['label'],marker=marker['name'],timestamp_ns=marker['start_ns'],
                    observed_marker_end_ns=marker['end_ns'],evidence=marker.get('source_lines') or [],
                    source_function_index=int(position),semantics='block_site_observation_not_wait_or_dependency',
                    causal_claim=False,source_reference=dict(self.baseline['lifecycle']['ffrt_block_source'],
                        path=site['path'],blob=site['blob'],line=site['line'],end_line=site['end_line']),
                    required_evidence=['actual_suspend_resume','wait_object_or_target_identity','owner_or_wake_dependency']))
            async_pointer=_IP();async_size=ctypes.c_size_t()
            async_view=_bound(self.library,'perfsage_public_lifecycle_async_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
            if async_view(handle,ctypes.byref(async_pointer),ctypes.byref(async_size)):raise RuntimeError('invalid public async output')
            text_view=_bound(self.library,'perfsage_public_lifecycle_async_text',(_VP,ctypes.c_size_t,ctypes.c_int))
            text_view.restype=ctypes.c_char_p
            observations=[]
            for index,values in enumerate(borrowed_i64(async_pointer,async_size.value,9)):
                ordinal,kind,phase,pid,epoch,valid,cookie,a,b=map(int,values);source=self.async_inputs[ordinal]
                observations.append(dict(kind='raw_endpoint' if kind==0 else 'materialized_span',
                    source_observation_index=ordinal,
                    phase={0:None,1:'S',2:'F'}[phase],name=text_view(handle,index,0).decode('utf8'),
                    raw_cookie=text_view(handle,index,1).decode('utf8'),cookie=cookie if valid else None,
                    cookie_parse_status='exact_signed_int64' if valid else 'invalid_or_out_of_range',
                    cookie_protocol='observed_signed_storage_not_full_ffrt_gid',
                    parse_status_scope='observed_field_only_not_original_wire_validation',
                    source_protocol='text_print_sf' if kind==0 else 'official_callstack_materialized_span',
                    timestamp_unit='ns',timestamp_clock_id=self.async_clock,
                    timestamp_ns=a,observed_end_ns=b,emitter_tid=tid if kind==0 else None,
                    start_thread_id=tid if kind==1 else None,finish_thread_id=None,
                    process_id=pid if pid>0 else None,process_incarnation=epoch if epoch>0 else None,
                    source_ref=(dict(kind=source.get('source_ref_kind') or 'physical_text_line',value=source.get('source_line')) if kind==0 else
                        dict(kind='sqlite_callstack_row_id',value=(source.get('source_lines') or [None])[0])),
                    endpoint_retention='observed_endpoint_only_not_complete_capture' if kind==0 else 'raw_endpoints_unavailable_from_callstack',
                    causal_claim=False,ffrt_gid_association='not_proven',
                    semantics='marker_observation_not_ready_terminal_or_wait'))
            retention=_bound(self.library,'perfsage_public_lifecycle_async_retention',(_VP,))(handle)
            intervals={}
            for identity,a,b in columns[1]:intervals.setdefault(int(identity),[]).append(dict(start_ns=int(a),end_ns=int(b)))
            records=[]
            lock_pointer=_IP();lock_size=ctypes.c_size_t()
            lock_view=_bound(self.library,'perfsage_public_lifecycle_lock_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
            if lock_view(handle,ctypes.byref(lock_pointer),ctypes.byref(lock_size)):raise RuntimeError('invalid lock wait-chain output')
            for identity,caller,worker,a,b,position,wake,epoch in borrowed_i64(lock_pointer,lock_size.value,8):
                identity,caller,worker,a,b,position,wake,epoch=map(int,(identity,caller,worker,a,b,position,wake,epoch))
                marker=self.lock_inputs[position];event=self.lock_wakes[wake];key='public-lock:'+str(identity)
                records.append(dict(family='lock',id=key,public_lifecycle_id=identity,worker_tid=worker,
                    start_ns=a,end_ns=b,evidence_refs=['lock-marker:'+str(position),'lock-wake:'+str(wake)],
                    relationship=dict(kind='lock_owner_wakeup',waiting_thread_id=caller,identity=key,
                        intervals=[dict(start_ns=a,end_ns=b)]),lifecycle_contract='public-lock/1',
                    owner_incarnation=epoch,marker=dict(marker),wake_evidence=dict(event),
                    ownership_boundary='sampled_owner_and_observed_wake_not_interval_long_lock_ownership'))
                if self.capability_binding is not None:
                    records[-1]['capability_provenance']=dict(package_id=self.capability_binding.package_id,
                        snapshot_id=self.capability_binding.snapshot_id,handler=self.capability_binding.handler,
                        kernel_digest=self.capability_binding.artifact_digest)
            for values in columns[0]:
                identity,caller,worker,sent,received,reply,done,flags,*events=map(int,values)
                key='public-ipc:'+str(identity)
                records.append(dict(family='ipc',id=key,public_lifecycle_id=identity,flags=flags,worker_tid=worker,
                    sent_ns=sent,received_ns=received,start_ns=received,end_ns=reply,reply_received_ns=done,reply_to=key,
                    evidence_refs=['trace-event:'+str(index) for index in events],
                    source_positions=[dict(event_index=index,source_line=self.events[index].get('source_line')) for index in events],
                    relationship=dict(kind='await_result',waiting_thread_id=caller,identity=key,intervals=intervals[identity]),
                    lifecycle_contract='public-lifecycle/1',service_boundary='request_received_to_reply_sent_not_business_only'))
            task_lock_contexts={}
            if self.task_lock_context_enabled:
                pointer=_IP();size=ctypes.c_size_t()
                view=_bound(self.library,'perfsage_public_lifecycle_task_lock_context_columns',(_VP,ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t)))
                if view(handle,ctypes.byref(pointer),ctypes.byref(size)):raise RuntimeError('Invalid FFRT task lock context output')
                task_lock_contexts={int(row[0]):tuple(map(int,row[1:])) for row in borrowed_i64(pointer,size.value,10)}
            tasks=[]
            for identity,submit,run,submitted,begin,finish in columns[2]:
                run_index=int(run)
                previous,wake,wake_count,pid,epoch=contexts[int(run)]
                submit=self.functions[int(submit)];run=self.functions[int(run)]
                tasks.append(dict(identity='public-ffrt:'+str(int(identity)),submitted_ns=int(submitted),
                    execution_start_ns=int(begin),execution_end_ns=int(finish),worker_tid=tid,
                    submission_marker=submit.get('name'),execution_marker=run.get('name'),
                    submission_evidence=submit.get('source_lines') or [],execution_evidence=run.get('source_lines') or [],
                    process_id=pid,process_incarnation=epoch,
                    previous_execution=(dict(start_ns=self.functions[previous]['start_ns'],end_ns=self.functions[previous]['end_ns'],
                        evidence=self.functions[previous].get('source_lines') or []) if previous>=0 else None),
                    wake_observation=(dict(timestamp_ns=self.functions[wake]['start_ns'],marker=self.functions[wake]['name'],
                        evidence=self.functions[wake].get('source_lines') or [],semantics='wake_path_marker_not_ready_or_dependency') if wake>=0 else None),
                    wake_observation_count=wake_count,
                    wake_source_reference=(self.baseline['lifecycle']['ffrt_wake_source'] if wake_count else None),
                    readiness='unobserved',completion='unobserved',
                    interval_semantics='submission_to_execution_not_proven_queue_delay'))
                if run_index in task_lock_contexts:
                    block_id,wake_id,tag,left,right,gap,before,after,previous_id=task_lock_contexts[run_index]
                    block=self.functions[block_id];wake_function=self.functions[wake_id]
                    tasks[-1]['lock_resumption_context']=dict(tag=self.baseline['lifecycle']['ffrt_block_sites'][tag-1]['tag'],
                        block_marker=block['name'],block_timestamp_ns=block['start_ns'],block_evidence=block.get('source_lines') or [],
                        previous_worker_tid=self.function_tids[previous_id],resume_worker_tid=tid,
                        wake_emitter_tid=self.function_tids[wake_id],wake_timestamp_ns=wake_function['start_ns'],
                        observed_gap_start_ns=left,observed_gap_end_ns=right,observed_gap_ns=gap,
                        before_wake_path_ns=before,after_wake_path_ns=after,
                        semantics='observed_execution_gap_not_lock_hold_wait_or_queue_time',
                        capture_completeness='not_proven',scope_impact='context_only_not_attributed',
                        owner_status='unobserved',readiness='unobserved',
                        capability_provenance=dict(package_id=self.capability_binding.package_id,
                            handler=self.capability_binding.handler,snapshot_id=self.capability_binding.snapshot_id,
                            kernel_digest=self.capability_binding.artifact_digest))
            reasons={1:'public_ipc_record_budget',2:'public_ffrt_record_budget',3:'public_ipc_actor_lifetime_missing',
                4:'public_ipc_request_flags_missing',5:'public_ipc_chain_incomplete_or_ambiguous',6:'public_ffrt_lifecycle_incomplete_or_ambiguous',
                7:'public_ffrt_block_site_budget',8:'public_async_payload_or_cookie_invalid',9:'public_async_observation_budget',
                10:'lock_owner_chain_not_proven',11:'lock_owner_record_budget'}
            binding_audit=([dict(reason='lock_capability_scope_not_eligible',
                scope_reason=self.capability_binding.reason if not self.capability_binding.eligible else 'deployment_artifact_not_evaluated')]
                if self.capability_binding is not None and not (self.lock_enabled or self.task_lock_context_enabled) else [])
            return dict(records=records,task_lifecycles=tasks,task_block_observations=blocks,async_observations=observations,
                async_endpoint_retention={0:'unknown',1:'observed_endpoints_only',2:'unavailable_from_callstack'}[retention],
                audit=binding_audit+[dict(reason=reasons[int(code)],limit=limit)
                for code in columns[3][:,0]])
        finally:free(handle)


def context(raw):
    from ..evolution.runtime import for_source
    binding=for_source(raw)
    index=raw.get('_fact_query_index')
    if index is None:return Source(raw,capability_binding=binding)
    return index.public_lifecycle_source(raw,lambda:Source(raw,capability_binding=binding),binding)
