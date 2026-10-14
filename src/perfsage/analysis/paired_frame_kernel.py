"""Borrow paired measurements and frame inputs in one synchronous native batch.

This adapter restores labels only. The existing C++ measurement and frame
engines own arithmetic, eligible work, state selection and dependency traversal.
"""
import ctypes
from dataclasses import replace
import numpy as np
from . import core,frame_kernel
from .decision_kernel import _bound,supports
from .paired_kernel import _Request as _DecisionRequest

_IP=ctypes.POINTER(ctypes.c_int64)
_DP=ctypes.POINTER(ctypes.c_double)
_VP=ctypes.c_void_p


class _Binding(ctypes.Structure):
    _fields_=[('frame',ctypes.c_size_t),('target_groups',_IP),('target_loads',_IP),
        ('target_names',ctypes.c_size_t),('baseline_groups',_IP),('baseline_names',ctypes.c_size_t),
        ('links',_IP),('link_count',ctypes.c_size_t),('deltas',_DP),('delta_count',ctypes.c_size_t),('resource_axes',_IP),
        ('comparison_rows',_IP),('comparison_deltas',_IP),('comparison_order',_IP),
        ('resource_links',_IP),('resource_count',ctypes.c_size_t),('resource_differences',_IP)]


class _Pair(ctypes.Structure):
    _fields_=[('frame',ctypes.c_size_t),('binding',ctypes.c_size_t),
        ('decision',ctypes.POINTER(_DecisionRequest)),('excluded',_IP),
        ('baseline_supply',ctypes.POINTER(core._RunningScope)),('baseline_output',ctypes.POINTER(core._RunningResult)),
        ('baseline_loads',_IP),('available',_IP),('candidate_rows',_IP),
        ('candidate_capacity',ctypes.c_size_t),('candidate_count',ctypes.POINTER(ctypes.c_size_t)),('baseline_ready',_IP),
        ('primary_mechanisms',_IP)]


def available():
    if not all(supports(name) for name in ('perfsage_analyze_paired_frames','perfsage_paired_frames_abi','perfsage_measured_frames_abi')):return False
    from perfsage.interval_ops import native_library
    library=native_library()
    return (frame_kernel._engine_available(library) and core._measurement_available(library) and
            _bound(library,'perfsage_measured_frames_abi',())()==5 and
            _bound(library,'perfsage_paired_frames_abi',())()==6)


def execute(raw_pairs,packets,*,constraints,policy,check,projector):
    """Return None before execution for unsupported input; never partial projection."""
    if not available():return None
    eligible=[position for position,packet in enumerate(packets) if not isinstance(packet,dict)]
    measurement_positions={position:i for i,position in enumerate(eligible)}
    results=[finding['result'] for position in eligible for finding in raw_pairs[position]]
    measured=core.prepare_analysis_scopes(results)
    columns=core.measurement_columns(measured,results)
    if columns is None:return None
    # Decode resource identities once; C++ reads the already measured totals.
    summary_metadata=measured.resource.summary_metadata if measured.resource else None
    if summary_metadata is None or any(labels is None for labels in summary_metadata):return None
    summary_slots=[];offset=0
    for labels in summary_metadata:
        summary_slots.append({label:offset+i for i,label in enumerate(labels)})
        offset+=len(labels)
    resource_positions={position:i*2 for i,position in enumerate(measured.resource.positions)} if measured.resource else {}
    if measured.resource and any(value is None and position not in resource_positions
                                for position,value in enumerate(measured.resource.output)):return None
    positions=[];requests=[]
    for position,packet in enumerate(packets):
        if isinstance(packet,dict) or not packet[5]['investigation_plan']:continue
        view=packet[2]
        positions.append(position)
        requests.append((view,view,constraints or {},policy or {},packet[5]['investigation_plan'][0]))
    frames=frame_kernel.prepare_frames(requests)
    if any(packet is None or packet['cached'] for packet in frames[0]):return None
    ptr=lambda value:value.ctypes.data_as(_IP)
    bindings=[];retained=[];pair_requests=[];pair_outputs=[];comparison_columns={};resource_columns={}
    for frame_position,(position,frame) in enumerate(zip(positions,frames[0])):
        row=frame['nodes'][0];running=row['running']
        measurement_position=measurement_positions[position]
        tn,tg,tl=columns[measurement_position*2];bn,bg,_=columns[measurement_position*2+1]
        target_codes={name:i for i,name in enumerate(tn)}
        baseline_codes={name:i for i,name in enumerate(bn)}
        root_codes={name:i for i,name in enumerate(running[2].names)} if running else {}
        names=sorted(set(tn)|set(bn))
        incomplete={f.get('name') for f in raw_pairs[position][0]['result'].get('functions') or []
                    if f.get('marker_complete') is False}
        links=np.asarray([(root_codes.get(name,-1),target_codes.get(name,-1),
            baseline_codes.get(name,-1),int(name in incomplete)) for name in names],dtype=np.int64).reshape(-1,4)
        deltas=np.empty((len(root_codes),2),dtype=np.float64)
        ta=resource_positions.get(measurement_position*2,-1);ba=resource_positions.get(measurement_position*2+1,-1)
        axes=np.asarray([ta,ba,ta+1 if ta>=0 else -1,ba+1 if ba>=0 else -1],dtype=np.int64)
        comparison_rows=np.empty((len(names),8),dtype=np.int64)
        comparison_deltas=np.empty((len(names),4),dtype=np.int64)
        comparison_order=np.empty(len(names),dtype=np.int64)
        comparison_columns[position]=(names,comparison_rows,comparison_deltas,comparison_order)
        target_slots,base_slots=summary_slots[measurement_position*2:measurement_position*2+2]
        layout=[];resource_rows=[]
        for kind,field in (('competing_running_ns','competing_running_delta_ns'),('interrupt_ns','interrupt_delta_ns'),
                           ('cpu_idle_ns','cpu_idle_delta_ns'),('blocked_callers','blocked_caller_delta')):
            labels=sorted({name for group in (target_slots,base_slots) for category,name in group if category==kind})
            for name in labels:
                layout.append((field,name));resource_rows.append((target_slots.get((kind,name),-1),base_slots.get((kind,name),-1),int(kind=='interrupt_ns')))
        for kind,field in (('io_duration_ns','io_duration_delta_ns'),('binder_pair_count','binder_pair_count_delta')):
            layout.append((field,None));resource_rows.append((target_slots.get((kind,None),-1),base_slots.get((kind,None),-1),0))
        resource_links=np.asarray(resource_rows,dtype=np.int64).reshape(-1,3)
        resource_differences=np.empty((len(layout),1),dtype=np.int64)
        resource_columns[position]=(layout,resource_differences,resource_links)
        bindings.append(_Binding(frame_position,ptr(tg),ptr(tl),len(tn),ptr(bg),len(bn),
            ptr(links),len(links),deltas.ctypes.data_as(_DP),len(root_codes),ptr(axes),
            ptr(comparison_rows),ptr(comparison_deltas),ptr(comparison_order),
            ptr(resource_links),len(layout),ptr(resource_differences)))
        retained.append((row,names,links,deltas,axes))
        from .paired_kernel import STATES
        target,base=raw_pairs[position];packet=packets[position]
        states=np.asarray([f['result'].get('states_ns',{}).get(state,0)
                           for f in (target,base) for state in STATES],dtype=np.int64)
        flags=np.asarray([0,0,1,1],dtype=np.int64)
        excluded=set((constraints or {}).get('exclude_mechanisms') or [])
        from .mechanism_kernel import NETWORK_NAMES
        mask=np.asarray([name in excluded for name in ('function_load','cpu_supply','lock_contention',
            'sleep_dependency','io_blocking','priority_insufficiency','gc_completion_wait',
            'cpu_scheduling_delay','interrupt_pressure','priority_inversion')+NETWORK_NAMES],dtype=np.int64)
        rows=np.empty((len(links)+6,4),dtype=np.int64)
        amounts=np.empty(len(rows),dtype=np.int64)
        plan=np.empty(12,dtype=np.int64);witnesses=np.empty((5,3),dtype=np.int64);final=np.empty(9,dtype=np.int64)
        active=np.zeros(1,dtype=np.int64);baseline_ready=np.zeros(1,dtype=np.int64);count=ctypes.c_size_t()
        primary=np.full(5,-2,dtype=np.int64)
        durations=packet[2].get('_pair_durations')
        if durations is None:durations=(target['end_ns']-target['start_ns'],base['end_ns']-base['start_ns'])
        decision=_DecisionRequest(ptr(states),*durations,packet[4],ptr(flags),ptr(rows),0,ptr(plan),
            ptr(witnesses),ptr(final),ptr(amounts))
        supply_facts=target['result'].get('resource_context') or {}
        # Without a frequency reference and intervals there is no supply
        # counterfactual to bind. Do not encode a second baseline scope for
        # function/lock/GC-only facts; native selection remains authoritative.
        possible_supply=(supply_facts.get('max_observed_cpu_frequency') and
                         supply_facts.get('cpu_frequency_intervals'))
        baseline=(core.prepare_running_scope(base,base['result'],{},
            base['result'].get('states_ns',{}).get('running',0),policy or {}) if possible_supply else None)
        baseline_loads=columns[measurement_position*2+1][2]
        pair_requests.append(_Pair(frame_position,len(bindings)-1,ctypes.pointer(decision),ptr(mask),
            ctypes.pointer(baseline[0]) if baseline else None,ctypes.pointer(baseline[1]) if baseline else None,
            ptr(baseline_loads),ptr(active),ptr(rows),len(rows),ctypes.pointer(count),ptr(baseline_ready),ptr(primary)))
        pair_outputs.append((position,decision,states,flags,mask,rows,amounts,plan,witnesses,final,
            active,count,baseline,baseline_loads,baseline_ready,primary))
    request=measured.request or core._AnalysisMeasurement(None,0,None)
    batch=(_Binding*len(bindings))(*bindings)
    from perfsage.interval_ops import native_library
    library=native_library()
    signature=(
        ctypes.POINTER(core._AnalysisMeasurement),ctypes.POINTER(frame_kernel._Request),ctypes.c_size_t,
        ctypes.POINTER(_Binding),ctypes.c_size_t)
    check();handle=_VP()
    pair_batch=(_Pair*len(pair_requests))(*pair_requests)
    invoke=_bound(library,'perfsage_analyze_paired_frames',signature+(
        ctypes.POINTER(_Pair),ctypes.c_size_t,ctypes.POINTER(_VP)))
    code=invoke(ctypes.byref(request),frames[2],len(frames[1]),batch,len(batch),pair_batch,len(pair_batch),ctypes.byref(handle))
    if code:raise RuntimeError('native measured frame batch rejected')
    free=_bound(library,'perfsage_frames_result_free',(_VP,));free.restype=None
    try:
        check()
        functions,resources=core.project_analysis_scopes(measured,include_function_projection=False,
            include_resource_summaries=False)
        from .paired_facts import _project_pair_measurements,_project_precomputed_pair_measurements
        complete=[position for position in eligible if position in comparison_columns]
        indices={position:i for i,position in enumerate(eligible)}
        comparisons=dict(zip(complete,_project_precomputed_pair_measurements(
            [raw_pairs[position] for position in complete],
            [comparison_columns[position] for position in complete],
            [resources[indices[position]*2+side] for position in complete for side in (0,1)],
            resource_columns=[resource_columns[position][:2] for position in complete],
            metadata=[packets[position][3] for position in complete])))
        remaining=[position for position in eligible if position not in comparison_columns]
        if remaining:
            comparisons.update(zip(remaining,_project_pair_measurements([raw_pairs[position] for position in remaining],
                [functions[indices[position]*2+side] for position in remaining for side in (0,1)],
                [resources[indices[position]*2+side] for position in remaining for side in (0,1)],
                measured_columns=[columns[indices[position]*2+side] for position in remaining for side in (0,1)],
                metadata=[packets[position][3] for position in remaining])))
        for position,packet in enumerate(packets):
            if not isinstance(packet,dict):
                # Keep the same descriptor object used by the prepared scopes.
                packet[3].clear();packet[3].update(comparisons[position])
        for row,names,_,deltas,_ in retained:
            if row['running'] is None:continue
            deltas.flags.writeable=False
            running=list(row['running'])
            running[2]=replace(running[2],deltas=deltas,call_deltas=tuple(int(v) for v in deltas[:,1]))
            row['running']=tuple(running);row['pair_names']=names
        frame_kernel.project_frames(frames,projector)
        for position,_,_,_,_,rows,amounts,plan,witnesses,final,active,count,baseline,_,ready,primary in pair_outputs:
            if not active[0]:continue
            view=packets[position][2];values=rows[:count.value].copy()
            values.flags.writeable=False
            by_state={state:[] for state in packets[position][5]['investigation_plan']}
            for row,amount in zip(values,amounts[:count.value]):by_state[STATES[int(row[0])]].append(int(amount))
            view['_pair_native_decision']=dict(rows=values,plan=plan.copy(),witnesses=witnesses.copy(),
                final=final.copy(),candidate_amounts=by_state,primary_mechanisms=tuple(map(int,primary)),
                rows_by_state={state:values[values[:,0]==STATES.index(state)] for state in by_state})
            if ready[0]:view['_pair_baseline_supply']=core.project_running_scope(baseline).supply
            elif not raw_pairs[position][1]['result'].get('states_ns',{}).get('running',0):
                view['_pair_baseline_supply']=dict(coverage_ratio=0,impact_duration_ns=0)
        check()
        return packets
    finally:free(handle)
