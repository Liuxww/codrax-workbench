"""Pair roots use the shared bounded kernel, preserving raw-difference decisions."""
from copy import deepcopy
import pytest
from perfsage.analysis import paired,frame_kernel
from perfsage.analysis.decision_kernel import supports
from perfsage.vnext.investigation_runtime import evaluate_source
from test_paired_raw_investigation import finding


def pairs(count):
    output=[]
    for i in range(count):
        target=finding('t',100_000_000,100_000_000 if i%2 else 30_000_000)
        baseline=finding('b',5_000_000,5_000_000)
        target.update(observation_id='t%d'%i,source_id='s',side='target')
        baseline.update(observation_id='b%d'%i,source_id='baseline',side='baseline')
        output.append((target,baseline))
    return output


def serial(values,constraints=None,policy=None):
    # Independent invocations verify batching, ordering and isolation. Native
    # decision correctness is covered by the paired semantic/ABI tests.
    return [paired.investigate_pair(t,b,constraints=constraints,policy=policy)
            for t,b in values]


def record(monkeypatch):
    if not supports('perfsage_analyze_frames'):pytest.skip('native frame batch unavailable')
    calls=[];original=frame_kernel._bound
    def bound(library,name,signature):
        function=original(library,name,signature)
        if name!='perfsage_analyze_frames':return function
        def execute(*args):calls.append(int(args[1]));return function(*args)
        return execute
    monkeypatch.setattr(frame_kernel,'_bound',bound)
    from perfsage.analysis import paired_frame_kernel
    if paired_frame_kernel.available():
        original_pair=paired_frame_kernel._bound
        def paired_bound(library,name,signature):
            function=original_pair(library,name,signature)
            if name!='perfsage_analyze_paired_frames':return function
            def execute(*args):calls.append(int(args[2]));return function(*args)
            return execute
        monkeypatch.setattr(paired_frame_kernel,'_bound',paired_bound)
    return calls


def test_bounded_pairs_execute_roots_once_per_batch_and_equal_serial(monkeypatch):
    values=pairs(19);before=deepcopy(values);expected=serial(values)
    calls=record(monkeypatch)
    assert paired.investigate_pairs(values)==expected
    assert calls==[8,8,3]
    assert values==before


@pytest.mark.parametrize('combined',[True,False])
def test_pair_consumes_original_root_projection_without_reentering_analysis(monkeypatch,combined):
    from perfsage.analysis import paired_frame_kernel
    if combined and not paired_frame_kernel.available():pytest.skip('combined native boundary unavailable')
    values=pairs(3)
    for target,_ in values:target['result']['states_ns']={'running':100_000_000};target['end_ns']=100_000_000
    before=deepcopy(values);expected=serial(values)
    calls=record(monkeypatch)
    if not combined:
        monkeypatch.setattr(paired_frame_kernel,'available',lambda:False)
        def forbidden(*args,**kwargs):raise AssertionError('unsupported native pair must not use Python roots')
        monkeypatch.setattr(paired,'analyze_observation',forbidden)
        result=paired.investigate_pairs(values)
        assert not calls
        assert all(not row['causes'] and row['status']=='unexplained' and
                   row['diagnostics']==[dict(reason='native_pair_scope_unsupported')] for row in result)
    else:
        assert paired.investigate_pairs(values)==expected
        assert calls==[3]  # Label projection must not submit a second root call.
    assert values==before


def test_pair_projection_keeps_other_delta_branches_and_invocations_independent(monkeypatch):
    values=pairs(1);expected=serial(values)
    calls=[];original=paired.analyze_observation
    def observe(*args,**kwargs):
        calls.append(kwargs['selected_state']);return original(*args,**kwargs)
    monkeypatch.setattr(paired,'analyze_observation',observe)
    assert paired.investigate_pairs(values)==expected
    assert calls==['sleep','running']  # Both native branch labels are projected.
    values[0][0]['result']['states_ns']={'running':100_000_000}
    calls.clear();expected=serial(values);calls.clear()
    assert paired.investigate_pairs(values)==expected and calls==['running']


def test_pair_root_projection_does_not_bypass_changed_constraints():
    values=pairs(1)
    values[0][0]['result']['states_ns']={'running':100_000_000}
    result=paired.investigate_pairs(values,constraints={'allowed_thread_ids':[99]})
    assert all(not row['causes'] and row['diagnostics']==[
        dict(reason='thread_excluded_by_constraint')] for row in result)


def test_early_gates_do_not_enter_root_batch_and_duplicates_remain_independent(monkeypatch):
    values=pairs(4)
    values[0][0]['end_ns']=1_000_000  # no regression
    values[1][0]['result']['unknown_ns']=100_000_000
    values[2][0]['result']['thread_identity']={'status':'multiple_incarnations'}
    values.append(values[3])
    expected=serial(values);calls=record(monkeypatch)
    actual=paired.investigate_pairs(values)
    assert actual==expected and calls==[2]
    actual[3]['diagnostics'].append({'changed':True})
    assert actual[4]==expected[4]


def test_early_gate_never_encodes_or_measures_work_facts(monkeypatch):
    from perfsage.analysis import core,paired_frame_kernel,paired_facts
    values=pairs(4)
    values[0][0]['end_ns']=values[0][1]['end_ns']
    values[1][0]['result']['unknown_ns']=100_000_000
    values[2][0]['result']['thread_identity']={'status':'multiple_incarnations'}
    values[3][0]['thread_id']=99
    constraints={'allowed_thread_ids':[7]}
    expected=serial(values,constraints)
    def forbidden(*args,**kwargs):raise AssertionError('ineligible facts were traversed')
    class UnreadableWork(list):
        def __iter__(self):return forbidden()
    for pair in values:
        for row in pair:
            row['result']['functions']=UnreadableWork(row['result']['functions'])
            row['result']['resource_context']['top_running_threads']=UnreadableWork([{'running_ns':1}])
    monkeypatch.setattr(core,'prepare_analysis_scopes',forbidden)
    monkeypatch.setattr(paired_facts,'_resource_summary',forbidden)
    monkeypatch.setattr(paired_frame_kernel,'execute',forbidden)
    assert paired.investigate_pairs(values,constraints=constraints)==expected


def test_mixed_batch_measures_only_eligible_sides_in_original_order(monkeypatch):
    from perfsage.analysis import core,paired_frame_kernel
    if not paired_frame_kernel.available():pytest.skip('combined native boundary unavailable')
    values=pairs(5)
    for position,pair in enumerate(values):
        for side,row in zip(('t','b'),pair):
            row['result']['functions'][0].update(id='%s%d'%(side,position),name='work%d'%position)
    values[0][0]['end_ns']=values[0][1]['end_ns']
    values[2][0]['result']['unknown_ns']=100_000_000
    values[4][0]['result']['thread_identity']={'status':'multiple_incarnations'}
    expected=serial(values)
    prepared=[];original=core.prepare_analysis_scopes
    def prepare(results):
        prepared.append([row['functions'][0]['id'] for row in results])
        return original(results)
    monkeypatch.setattr(core,'prepare_analysis_scopes',prepare)
    assert paired.investigate_pairs(values)==expected
    assert prepared==[['t1','b1','t3','b3']]


def test_combined_batch_projects_complete_resources_only_after_native_execution(monkeypatch):
    from perfsage.analysis import paired_frame_kernel,paired_facts
    if not paired_frame_kernel.available():pytest.skip('combined native boundary unavailable')
    values=pairs(3);expected=serial(values)
    summaries=[];original=paired_facts._resource_summary
    def summary(result,medians=None):
        summaries.append(result)
        return original(result,medians)
    monkeypatch.setattr(paired_facts,'_resource_summary',summary)
    assert paired.investigate_pairs(values)==expected
    assert len(summaries)==0  # Direct native resource differences need no side dictionaries.


def test_native_batch_admission_matches_serial_in_input_order(monkeypatch):
    from perfsage.analysis import paired_kernel
    from perfsage.analysis.paired_facts import pair_metadata
    if not supports('perfsage_pair_admission_abi'):pytest.skip('native admission unavailable')
    values=pairs(8)
    values[0][0]['end_ns']=values[0][1]['end_ns']
    values[1][0]['result']['unknown_ns']=100_000_000
    values[2][0]['result']['thread_identity']={'status':'multiple_incarnations'}
    values[3][0]['thread_id']=99
    values[4][0]['result']['android_frame_scope']={'total_thread_duration_ns':200_000_000}
    constraints={'allowed_thread_ids':[7]};policy={'mechanism_min_impact_ratio':.2}
    serial_admissions=[paired_kernel.plan_many([(t,b)],constraints,policy)[0] for t,b in values]
    expected=[paired._plan_pair(t,b,t,dict(pair_metadata(t,b),function_deltas=[],resource_delta={}),
        constraints=constraints,policy=policy,admission=plan) for (t,b),plan in zip(values,serial_admissions)]
    bound=paired_kernel._bound;calls=[]
    def binding(library,name,signature):
        function=bound(library,name,signature)
        if name!='perfsage_plan_pairs':return function
        def invoke(*args):calls.append(int(args[1]));return function(*args)
        return invoke
    monkeypatch.setattr(paired_kernel,'_bound',binding)
    admissions=paired_kernel.plan_many(values,constraints,policy)
    actual=[paired._plan_pair(t,b,t,dict(pair_metadata(t,b),function_deltas=[],resource_delta={}),
        constraints=constraints,policy=policy,admission=plan) for (t,b),plan in zip(values,admissions)]
    for (t,b),packet in zip(values,actual):
        if not isinstance(packet,dict):
            assert packet[2].pop('_pair_durations')==(t['end_ns']-t['start_ns'],b['end_ns']-b['start_ns'])
    for packet in expected:
        if not isinstance(packet,dict):packet[2].pop('_pair_durations')
    assert calls==[8] and actual==expected


def test_native_header_differences_are_projected_once_and_reused(monkeypatch):
    from perfsage.analysis import paired_facts,paired_frame_kernel
    if not paired_frame_kernel.available() or not supports('perfsage_pair_admission_abi'):
        pytest.skip('native header admission unavailable')
    values=pairs(4);expected=serial(values);calls=[];original=paired_facts.pair_metadata
    def metadata(target,baseline,**kwargs):
        admission=kwargs.get('admission')
        assert admission is not None and len(admission)==21
        value=original(target,baseline,**kwargs)
        assert value==original(target,baseline)
        calls.append(target['observation_id']);return value
    monkeypatch.setattr(paired_facts,'pair_metadata',metadata)
    assert paired.investigate_pairs(values)==expected
    assert calls==['t0','t1','t2','t3']


def test_native_header_validation_publishes_no_partial_siblings():
    import ctypes
    import numpy as np
    from perfsage.analysis.decision_kernel import _bound
    from perfsage.interval_ops import native_library
    if not supports('perfsage_pair_admission_abi'):pytest.skip('native header admission unavailable')
    ptr=ctypes.POINTER(ctypes.c_int64)
    invoke=_bound(native_library(),'perfsage_plan_pairs',(ptr,ctypes.c_size_t,ctypes.c_double,ctypes.c_double,ptr))
    raw=np.asarray([[0,100,0,25,-1,-1,0,0,0,0,100,0,0,0,0,25,0,0,0,0]]*2,dtype=np.int64)
    output=np.full((2,21),17,dtype=np.int64)
    def call():return invoke(raw.ctypes.data_as(ptr),2,0.,0.,output.ctypes.data_as(ptr))
    raw[1,1]=-1
    assert call()==2 and np.all(output==17)
    raw[1,1]=100
    assert call()==0
    assert output[:,13:21].tolist()==[[75,75,0,0,0,0,100,25]]*2


def test_header_unsupported_sibling_preserves_other_plans_and_exact_metadata():
    from perfsage.analysis import paired_kernel,paired_facts
    if not supports('perfsage_pair_admission_abi'):pytest.skip('native header admission unavailable')
    values=pairs(3)
    for row in values[0]:row['start_ns']-=200_000_000;row['end_ns']-=200_000_000
    for row in values[1]:row['start_ns']+=2**60;row['end_ns']+=2**60
    plans=paired_kernel.plan_many(values)
    assert plans[0] is not None and plans[1] is None and plans[2] is not None
    for (target,baseline),plan in zip(values,plans):
        assert paired_facts.pair_metadata(target,baseline,admission=plan)==paired_facts.pair_metadata(target,baseline)


def test_runtime_pair_payload_uses_same_batch_and_cancel_prevents_submission(monkeypatch):
    values=pairs(4);expected=serial(values);calls=record(monkeypatch)
    payloads=[('pair',t,b,{}, {}) for t,b in values]
    assert evaluate_source(payloads,None)==expected and calls==[4]
    calls.clear()
    def cancel():raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        paired.investigate_pairs(values,check=cancel)
    assert calls==[]


def test_runtime_distinct_policy_requests_retain_independent_configuration():
    values=pairs(2);policies=[{}, {'function_load_min_duration_ms':200}]
    payloads=[('pair',t,b,{},p) for (t,b),p in zip(values,policies)]
    expected=[serial([(t,b)],policy=p)[0] for (t,b),p in zip(values,policies)]
    assert evaluate_source(payloads,None)==expected


def test_measurement_root_and_final_decision_each_use_one_call_per_bounded_batch(monkeypatch):
    from perfsage.analysis import decision_kernel,paired_kernel
    from perfsage.interval_ops import native_library
    if decision_kernel._bound(native_library(),'perfsage_pair_decision_abi',())()!=2:
        pytest.skip('raw candidate ABI unavailable')
    values=pairs(19);expected=serial(values);calls=record(monkeypatch)
    measured=[];decided=[]
    def track(module,name,counts,count):
        original=module._bound
        def bound(library,symbol,signature):
            function=original(library,symbol,signature)
            if symbol!=name:return function
            def execute(*args):counts.append(count(args));return function(*args)
            return execute
        monkeypatch.setattr(module,'_bound',bound)
    track(decision_kernel,'perfsage_measure_analysis_scopes',measured,lambda args:int(args[0]._obj.function_count))
    track(paired_kernel,'perfsage_decide_pairs',decided,lambda args:int(args[1]))
    assert paired.investigate_pairs(values)==expected
    from perfsage.analysis import paired_frame_kernel
    assert measured==([] if paired_frame_kernel.available() else [16,16,6])
    assert calls==[8,8,3]
    assert decided==([] if paired_frame_kernel.available() else [8,8,3])


def test_combined_pair_reuses_function_differences_and_order_without_second_submission(monkeypatch):
    from perfsage.analysis import paired_frame_kernel,paired_kernel
    if not paired_frame_kernel.available():pytest.skip('combined projection ABI unavailable')
    values=pairs(4)
    for target,baseline in values:
        for side,finding in enumerate((target,baseline)):
            finding['result']['functions']=[dict(id=name,name=name,start_ns=0,end_ns=duration,
                complete=True,states_ns={'running':duration})
                for name,duration in (('z_work',45_000_000 if side==0 else 1_000_000),
                                      ('a_work',25_000_000 if side==0 else 1_000_000))]
    expected=serial(values);calls=[];original=paired_kernel.measurement_deltas
    def record(rows,ranges):
        calls.append((len(rows),list(ranges)));return original(rows,ranges)
    monkeypatch.setattr(paired_kernel,'measurement_deltas',record)
    assert paired.investigate_pairs(values)==expected
    assert calls==[]  # Function and resource differences are both in the original call.


def test_combined_resource_slot_links_match_independent_measurements_without_repacking(monkeypatch):
    from perfsage.analysis import paired_frame_kernel,paired_kernel
    from perfsage.analysis.paired_facts import measure_pairs
    if not paired_frame_kernel.available():pytest.skip('combined resource comparison ABI unavailable')
    values=pairs(4)
    for i,(target,baseline) in enumerate(values):
        for side,row in enumerate((target,baseline)):
            row['result']['resource_context'].update(
                top_running_threads=[{'thread_name':' worker%d '%side,'running_ns':100+i-side}],
                interrupt_totals_ns={7:4,'7':2,'irq':i+side},cpu_idle_totals_ns={'idle%d'%side:i+side})
            row['result']['kernel_wait_context']={
                'io_requests':[{'start_ns':5,'end_ns':10+i},{'start_ns':6,'end_ns':1}],
                'blocked_reasons':[{'caller':' ipc '},{'caller':'ipc'}]*side}
            row['result']['binder_context']={'pairs':[{}]*(i+side)}
    expected=measure_pairs(values)
    def forbidden(*args):raise AssertionError('second numeric projection submission')
    monkeypatch.setattr(paired_kernel,'measurement_deltas',forbidden)
    actual=paired._prepare_pairs(values,prepare_roots=True)
    assert [packet[3] for packet in actual]==expected


@pytest.mark.parametrize('excluded',[[],['network_dns']])
def test_network_wait_in_blocker_is_decided_inside_original_pair_call(monkeypatch,excluded):
    from perfsage.analysis import paired_frame_kernel,paired_kernel
    if not paired_frame_kernel.available():pytest.skip('native network witness unavailable')
    values=pairs(1);target,baseline=values[0]
    target['result']['states_ns']={'running':0,'sleep':100_000_000}
    target['result']['functions']=[]
    target['result']['resource_context']={'target_running_intervals':[]}
    child={'thread_name':'network-worker','start_time_us':0,'end_time_us':100000,
        'states_ns':{'running':30_000_000,'sleep':70_000_000},
        'unknown_ns':0,'resource_context':{},'functions':[dict(id='dns',thread_id=10,name='getaddrinfo',
            start_ns=0,end_ns=70_000_000,complete=True,scheduler_coverage_complete=True,
            states_ns={'sleep':60_000_000},state_intervals_ns={'sleep':[[0,60_000_000]]})]}
    target['result']['sleep_investigation']={'segments':[{'start_ns':0,'end_ns':100_000_000}],
        'top_blocker':{'thread_id':10,'thread_name':'network-worker','contribution_ns':100_000_000,
            'segment_contributions':[{'start_ns':0,'end_ns':100_000_000}],
            'representative_segment':{'blocked_function':'awaitNetwork'},'result':child}}
    constraints={'exclude_mechanisms':excluded};expected=serial(values,constraints)
    if not excluded:
        assert expected[0]['causes'] and 'DNS' in expected[0]['causes'][0]['evidence']
    def forbidden(*args):raise AssertionError('network witness must not require another native decision')
    monkeypatch.setattr(paired_kernel,'decide_many',forbidden)
    monkeypatch.setattr(paired,'wait_impact_ns',forbidden,raising=False)
    assert paired.investigate_pairs(values,constraints=constraints)==expected


def test_native_candidate_slots_do_not_require_numeric_repacking(monkeypatch):
    from perfsage.analysis import paired_frame_kernel,paired_kernel
    if not paired_frame_kernel.available():pytest.skip('native candidate provenance unavailable')
    values=pairs(3);expected=serial(values)
    def forbidden(*args,**kwargs):raise AssertionError('candidate contribution repacked or resubmitted')
    monkeypatch.setattr(paired,'_decision_request',forbidden,raising=False)
    monkeypatch.setattr(paired_kernel,'decide_many',forbidden)
    assert paired.investigate_pairs(values)==expected


def test_native_gc_candidate_uses_exact_slot_not_milliseconds_roundtrip(monkeypatch):
    from perfsage.analysis import paired_frame_kernel
    if not paired_frame_kernel.available():pytest.skip('native candidate provenance unavailable')
    target=finding('t',200_000_000,10_000_000,'GC: Wait For Completion Alloc')
    baseline=finding('b',5_000_000,3_000_000)
    target['result']['functions'][0]['state_intervals_ns']={'sleep':[(10_000_000,200_000_000)]}
    values=[(target,baseline)];expected=serial(values);gc=paired.gc_explanations
    class ProjectionOnly(float):
        def __mul__(self,value):raise AssertionError('GC candidate contribution recomputed')
    def project(*args,**kwargs):
        causes,diagnostics=gc(*args,**kwargs)
        return [dict(cause,impact_duration_ms=ProjectionOnly(cause['impact_duration_ms'])) for cause in causes],diagnostics
    monkeypatch.setattr(paired,'gc_explanations',project)
    assert paired.investigate_pairs(values)==expected


@pytest.mark.parametrize('zero_contribution',[True,False])
def test_direct_native_dependency_slots_keep_original_boundary_impacts(zero_contribution):
    from perfsage.analysis import paired_frame_kernel
    if not paired_frame_kernel.available():pytest.skip('native candidate provenance unavailable')
    target=finding('t',100_000_000,0);baseline=finding('b',5_000_000,5_000_000)
    target['result']['functions']=[];target['result']['resource_context']={'target_running_intervals':[]}
    child={'states_ns':({'running':100_000_000} if zero_contribution else
                       {'runnable':50_000_000,'running':50_000_000}),
        'unknown_ns':0,'functions':[dict(id='worker',thread_id=10,name='work',start_ns=0,end_ns=100_000_000,
            complete=True,scheduler_coverage_complete=True,states_ns={'running':100_000_000 if zero_contribution else 50_000_000})],
        'resource_context':{'target_running_intervals':[{'start_ns':0,'end_ns':100_000_000 if zero_contribution else 50_000_000}],
            'priority_semantics':'aosp_sched_lower_number_is_higher',
            'target_runnable_priority_durations':[{'scheduler_priority':130,'duration_ns':50_000_000}]}}
    target['result']['sleep_investigation']={'segments':[{'start_ns':0,'end_ns':100_000_000}],
        'top_blocker':{'thread_id':10,'thread_name':'worker','contribution_ns':0 if zero_contribution else 100_000_000,
            'representative_segment':{'blocked_function':'awaitWorker'},'result':child}}
    values=[(target,baseline)];policy={'low_priority_threshold':120}
    expected=serial(values,policy=policy)
    assert paired.investigate_pairs(values,policy=policy)==expected
    assert bool(expected[0]['causes'])==zero_contribution


def test_inconsistent_candidate_provenance_stays_unknown_without_python_recompute(monkeypatch):
    from perfsage.analysis import paired_frame_kernel
    if not paired_frame_kernel.available():pytest.skip('native candidate provenance unavailable')
    values=pairs(1);expected=serial(values);execute=paired_frame_kernel.execute
    def partial(*args,**kwargs):
        packets=execute(*args,**kwargs)
        for packet in packets:
            if not isinstance(packet,dict):
                native=packet[2].get('_pair_native_decision')
                if native is not None:native['rows_by_state']['running']=native['rows_by_state']['running'][:0]
        return packets
    monkeypatch.setattr(paired_frame_kernel,'execute',partial)
    result=paired.investigate_pairs(values)
    assert result[0]['status']=='unexplained' and not result[0]['causes']
    assert dict(reason='native_pair_evidence_projection_incomplete') in result[0]['diagnostics']
    assert result[0]['unexplained_ns']==expected[0]['duration_delta_ns']


def test_measurement_batch_preserves_pair_side_order_and_independent_outputs():
    from perfsage.analysis.paired_facts import measure_pair,measure_pairs
    values=pairs(19)
    for i,(target,baseline) in enumerate(values):
        for finding,frequency in ((target,100+i),(baseline,80+i)):
            finding['result']['resource_context']['cpu_frequency_points']=[{'frequency':frequency}]
    expected=[measure_pair(t,b) for t,b in values]
    assert measure_pairs(iter(values))==expected
    assert measure_pairs([])==[]
    duplicate=measure_pairs([values[0],values[0]])
    duplicate[0]['function_deltas'][0]['changed']=True
    assert duplicate[1]==expected[0]


def test_combined_runnable_scope_receives_measured_frequency_and_limit_delta():
    from perfsage.analysis import paired_frame_kernel
    if not paired_frame_kernel.available():pytest.skip('combined frame ABI unavailable')
    values=pairs(1)
    for finding,frequency,maximum in ((values[0][0],100,200),(values[0][1],200,400)):
        finding['result']['states_ns']={'runnable':finding['end_ns']-finding['start_ns']}
        context=finding['result']['resource_context']
        context['cpu_frequency_points']=[{'frequency':frequency}]
        context['cpu_frequency_limit_intervals']=[dict(start_ns=0,end_ns=1000000,max_frequency=maximum)]
    packet=paired._prepare_pairs(values,prepare_roots=True)[0]
    assert packet[3]['resource_delta']['median_cpu_max_limit_delta']==-200
    assert packet[2]['result']._frame_runnable==2
    assert paired.investigate_pairs(values)==serial(values)


@pytest.mark.parametrize('baseline_irq',[0,60_000_000,80_000_000])
def test_interrupt_delta_is_bound_from_measured_slots_without_python_precomputation(monkeypatch,baseline_irq):
    from perfsage.analysis import paired_frame_kernel,core,rules
    if not paired_frame_kernel.available():pytest.skip('interrupt slot binding unavailable')
    values=pairs(1);target,baseline=values[0]
    target['result']['states_ns']={'running':100_000_000}
    target['result']['functions'][0]['states_ns']={'running':100_000_000}
    target['result']['resource_context']['interrupt_totals_ns']={'irq':60_000_000}
    baseline['result']['resource_context']['interrupt_totals_ns']={'irq':baseline_irq}
    expected=serial(values)
    serial_packet=paired._prepare_pairs(values,prepare_roots=True)[0]
    reference=rules.analyze_observation(serial_packet[2],serial_packet[2],{}, {},'running')[0][0]
    original=core.prepare_running_scope;seen=[]
    def prepare(observation,result,comparison,*args,**kwargs):
        seen.append(dict(comparison.get('resource_delta') or {}))
        return original(observation,result,comparison,*args,**kwargs)
    monkeypatch.setattr(core,'prepare_running_scope',prepare)
    packet=paired._prepare_pairs(values,prepare_roots=True)[0]
    assert seen and all(not row for row in seen)
    assert packet[3]['resource_delta']['interrupt_delta_ns']=={'irq':60_000_000-baseline_irq}
    actual=rules.analyze_observation(packet[2],packet[2],{}, {},'running')[0][0]
    assert actual==reference
    assert paired.investigate_pairs(values)==expected


@pytest.mark.parametrize('stage',['measurement','candidates'])
def test_cancellation_between_stages_prevents_next_native_submission(monkeypatch,stage):
    values=pairs(2);before=deepcopy(values);cancelled=[False];calls=record(monkeypatch)
    from perfsage.analysis import paired_frame_kernel
    module=paired
    combined=paired_frame_kernel.available()
    if stage=='measurement' and combined:
        module=paired_frame_kernel;name='execute'
    else:name='measure_pairs' if stage=='measurement' else '_collect_pair_candidates'
    original=getattr(module,name)
    def execute(*args,**kwargs):
        result=original(*args,**kwargs);cancelled[0]=True;return result
    monkeypatch.setattr(module,name,execute)
    def check():
        if cancelled[0]:raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        paired.investigate_pairs(values,check=check)
    assert calls==([] if stage=='measurement' and not combined else [2])
    assert values==before


def test_native_function_candidate_plan_equals_oracle_without_extra_decision_call(monkeypatch):
    from perfsage.interval_ops import native_library
    from perfsage.analysis.decision_kernel import _bound
    if _bound(native_library(),'perfsage_frame_engine_abi',())()!=10:
        pytest.skip('function candidate frame ABI unavailable')
    values=pairs(8)
    names=('doFrame 12','Choreographer#doFrame 123','H:ReceiveVsync anything','H:OnVsyncEvent',
           'work','work','other','short')
    for i,((target,baseline),name) in enumerate(zip(values,names)):
        target['result']['functions'][0]['name']=name
        baseline['result']['functions'][0]['name']=name
        if i in (0,4):target['result']['functions'][0]['marker_complete']=False
        target['result']['functions'].append(dict(id='tiny',parent_id='t',name='tiny',
            start_ns=0,end_ns=1000,complete=True,scheduler_coverage_complete=True,states_ns={'running':1000}))
    oracle=paired._reference_function_candidate;captured=[];execute=paired._collect_pair_candidates
    def collect(packet,**kwargs):
        observation=packet[2];result=observation['result']
        incomplete={row.get('name') for row in result['functions'] if row.get('marker_complete') is False}
        expected=[oracle(row['function'],row,incomplete,observation['_pair_candidate_threshold'])
                  for row in observation['comparison']['function_deltas']]
        assert result._frame_function_candidates==expected
        captured.append(expected)
        return execute(packet,**kwargs)
    def unexpected(*args):raise AssertionError('native function plan must not re-run Python selection')
    monkeypatch.setattr(paired,'_collect_pair_candidates',collect)
    monkeypatch.setattr(paired,'_reference_function_candidate',unexpected)
    result=paired.investigate_pairs(values)
    assert len(result)==8 and len(captured)==8


def test_pair_candidate_threshold_participates_in_invocation_cache_identity(monkeypatch):
    from perfsage.interval_ops import native_library
    from perfsage.analysis.decision_kernel import _bound
    from perfsage.analysis.rules import _project_observation
    if _bound(native_library(),'perfsage_frame_engine_abi',())()!=10:
        pytest.skip('function candidate frame ABI unavailable')
    packet=paired._prepare_pairs(pairs(1))[0]
    view=packet[2];calls=record(monkeypatch)
    frame_kernel.analyze_many([(view,view,{}, {},'running')],_project_observation)
    assert any(status==2 for status,amount in view['result']._frame_function_candidates)
    changed=dict(view,_pair_candidate_threshold=200_000_000)
    frame_kernel.analyze_many([(changed,changed,{}, {},'running')],_project_observation)
    assert all(status==0 for status,amount in changed['result']._frame_function_candidates)
    assert calls==[1,1]
