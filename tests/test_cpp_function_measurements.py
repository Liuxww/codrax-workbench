from copy import deepcopy
import random
import pytest
from perfsage.analysis import core,paired_facts
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_measurements():
    if not supports('perfsage_measure_analysis_scopes'):pytest.skip('unified raw measurement batch ABI unavailable')


def test_cohort_facts_measure_functions_and_resources_once_per_bounded_batch(monkeypatch):
    from perfsage.analysis import decision_kernel
    import ctypes
    values=[fact(i) for i in range(19)]
    for i,value in enumerate(values):value['resource_context']['cpu_frequency_points']=[{'frequency':i+1}]
    expected_functions=paired_facts.function_summaries(values)
    expected_resources=[paired_facts._resource_summary(value) for value in values]
    original=decision_kernel._bound;calls=[]
    def binding(library,name,signature):
        function=original(library,name,signature)
        if name!='perfsage_measure_analysis_scopes':return function
        def invoke(*args):
            request=ctypes.cast(args[0],ctypes.POINTER(core._AnalysisMeasurement)).contents
            calls.append((request.function_count,request.resources.contents.axis_count))
            return function(*args)
        return invoke
    monkeypatch.setattr(decision_kernel,'_bound',binding)
    functions,resources=paired_facts.fact_summaries(iter(values))
    assert functions==expected_functions and resources==expected_resources
    assert calls==[(8,16),(8,16),(3,6)]


def fact(seed=1):
    rng=random.Random(seed);rows=[];runs=[]
    for tid in (3,4):
        rows.append(dict(id='root',parent_id=None,name='doFrame 101',thread_id=tid,
            start_ns=0,end_ns=1000,states_ns={'running':700},complete=True))
        runs.append(dict(thread_id=tid,start_ns=0,end_ns=700))
        for i in range(12):
            a=rng.randrange(800);b=a+rng.randrange(1,150)
            rows.append(dict(id=i,call_identity=i//2,parent_id='root',thread_id=tid,
                name=('work','decode','markFrameSchedEnd')[i%3],start_ns=a,end_ns=b,
                states_ns={'running':min(b-a,25)},complete=i%4!=0))
    return dict(functions=rows,resource_context={'target_running_intervals':runs})


def test_random_raw_summary_matches_reference_with_threads_duplicates_and_markers():
    for seed in range(100):
        result=fact(seed);before=deepcopy(result)
        assert paired_facts.function_summaries([result])[0]==paired_facts._reference_function_summary(result)
        assert result==before


def test_both_sides_cross_native_boundary_once(monkeypatch):
    from perfsage.analysis import decision_kernel
    values=[fact(1),fact(2)];expected=[paired_facts._reference_function_summary(x) for x in values]
    bound=decision_kernel._bound;calls=[]
    def record(library,name,signature):
        function=bound(library,name,signature)
        if name!='perfsage_measure_analysis_scopes':return function
        def execute(*args):
            import ctypes
            calls.append(ctypes.cast(args[0],ctypes.POINTER(core._AnalysisMeasurement)).contents.function_count)
            return function(*args)
        return execute
    monkeypatch.setattr(decision_kernel,'_bound',record)
    monkeypatch.setattr(paired_facts,'_reference_function_summary',lambda *a:pytest.fail('supported measurement used oracle'))
    assert paired_facts.function_summaries(values)==expected
    assert calls==[2]


def test_pair_functions_and_resources_share_one_computation_boundary(monkeypatch):
    import ctypes
    from perfsage.analysis import decision_kernel
    left=fact(5);right=fact(6)
    for result,frequency in ((left,10),(right,4)):
        result['resource_context']['cpu_frequency_points']=[{'frequency':frequency}]
    a=dict(observation_id='target',start_ns=0,end_ns=1000,result=left)
    b=dict(observation_id='baseline',start_ns=0,end_ns=900,result=right)
    expected=paired_facts.measure_pair(a,b);calls=[];bound=decision_kernel._bound
    def tracked(library,name,args):
        function=bound(library,name,args)
        if name!='perfsage_measure_analysis_scopes':return function
        def execute(*values):
            request=ctypes.cast(values[0],ctypes.POINTER(core._AnalysisMeasurement)).contents
            calls.append((request.function_count,request.resources.contents.axis_count))
            return function(*values)
        return execute
    monkeypatch.setattr(decision_kernel,'_bound',tracked)
    def forbidden(*args):pytest.fail('combined pair measurement invoked a reference calculation')
    monkeypatch.setattr(paired_facts,'_reference_function_summary',forbidden)
    monkeypatch.setattr(paired_facts,'_reference_frequency_medians',forbidden)
    assert paired_facts.measure_pair(a,b)==expected
    assert calls==[(2,4)]


def test_retired_function_only_export_is_not_present():
    from perfsage.interval_ops import native_library
    library=native_library()
    assert library.perfsage_function_measurement_abi()==3
    assert not hasattr(library,'perfsage_measure_function_scopes')


@pytest.mark.parametrize('invalid',['functions','resources'])
def test_combined_invalid_component_keeps_all_outputs_untouched(invalid):
    import ctypes
    import numpy as np
    from perfsage.interval_ops import native_library
    from perfsage.analysis import resource_statistics
    from perfsage.analysis.decision_kernel import _bound
    result=fact();packet=core.prepare_function_scope(result['functions'],
        result['resource_context']['target_running_intervals'],{},0,{})
    buffers=core._function_buffers(packet)
    buffers[2].fill(99);loads=np.full((len(packet.names),6),99,dtype=np.int64)
    functions=(core._Measurement*1)(core._Measurement(ctypes.pointer(buffers[0]),
        buffers[2].ctypes.data_as(core._IP),loads.ctypes.data_as(core._IP)))
    resources=resource_statistics.prepare([{'resource_context':{'cpu_frequency_points':[{'frequency':7}]}}])
    resources.columns[-1].fill(99)
    if invalid=='resources':resources.scope.axes[1]=100
    else:functions[0].groups=None
    request=core._AnalysisMeasurement(functions,1,ctypes.pointer(resources.scope))
    function=_bound(native_library(),'perfsage_measure_analysis_scopes',(ctypes.POINTER(core._AnalysisMeasurement),))
    assert function(ctypes.byref(request))==2
    assert np.all(buffers[2]==99) and np.all(loads==99) and np.all(resources.columns[-1]==99)


def test_unsupported_names_and_fractions_do_not_change_arithmetic_or_siblings():
    supported=fact();fractional=fact();fractional['functions'][0]['states_ns']['running']=700.5
    empty=fact();empty['functions'][0]['name']=''
    values=[supported,fractional,empty,{'functions':[]}]
    assert paired_facts.function_summaries(values)==[paired_facts._reference_function_summary(x) for x in values]
    result=core.measure_function_scopes(values)
    assert result[0] is not None and result[1:3]==[None,None] and result[3]=={}


def test_inclusive_counts_all_rows_while_exclusive_counts_eligible_identity_once():
    rows=[dict(id=1,call_identity='same',parent_id=None,name='work',start_ns=0,end_ns=10,
        states_ns={'running':7},complete=True) for _ in range(2)]
    rows.append(dict(id=2,name='incomplete',start_ns=5,end_ns=9,states_ns={'running':1},complete=False))
    result=paired_facts.function_summaries([{'functions':rows}])[0]
    assert result['work']==dict(calls=2,wall_ns=20,running_ns=14,exclusive_running_ns=14,exclusive_wall_ns=20)
    assert result['incomplete']==dict(calls=1,wall_ns=4,running_ns=1)


def test_encoded_generation_columns_are_reused_without_rebuilding_call_identity(monkeypatch):
    from perfsage.analysis.columns import ScopeColumns
    from perfsage.analysis.trace_context import FunctionRows
    result=fact(3);expected=paired_facts._reference_function_summary(result)
    packet=core.prepare_function_scope(result['functions'],result['resource_context']['target_running_intervals'],{},0,{})
    rows=FunctionRows(result['functions'])
    rows._native_scope=ScopeColumns(None,packet.calls,packet.scheduler,packet.names,packet.ranks,
        packet.source_ids,packet.call_threads,packet.scheduler_threads)
    result['functions']=rows
    def forbidden(*args):raise AssertionError('immutable columns rebuilt')
    monkeypatch.setattr(core,'canonical_node_key',forbidden)
    assert paired_facts.function_summaries([result])[0]==expected


def test_cohort_preparation_is_bounded_and_ordered(monkeypatch):
    values=[fact(i) for i in range(19)]
    expected=[paired_facts._reference_function_summary(x) for x in values]
    original=core.measure_function_scopes;counts=[]
    def measure(rows):counts.append(len(rows));return original(rows)
    monkeypatch.setattr(core,'measure_function_scopes',measure)
    assert paired_facts.function_summaries(iter(values))==expected
    assert counts==[8,8,3]


def encoded_fact(seed=4):
    from perfsage.analysis.trace_context import FunctionRows
    from perfsage.analysis.columns import ScopeColumns
    result=fact(seed)
    packet=core.prepare_function_scope(result['functions'],result['resource_context']['target_running_intervals'],{},0,{})
    result['functions']=FunctionRows(result['functions'])
    result['functions']._native_scope=ScopeColumns(None,packet.calls,packet.scheduler,packet.names,packet.ranks,
        packet.source_ids,packet.call_threads,packet.scheduler_threads)
    return result


def test_immutable_measurement_reuse_survives_worker_transport_with_independent_projection(monkeypatch):
    import pickle
    from perfsage.analysis import decision_kernel
    result=encoded_fact();expected=paired_facts.function_summaries([result])[0]
    restored=pickle.loads(pickle.dumps(result))
    assert not restored['functions']._native_scope.measurements.flags.writeable
    assert not restored['functions']._native_scope.function_loads.flags.writeable
    def forbidden(*a):raise AssertionError('raw measurements recalculated')
    monkeypatch.setattr(decision_kernel,'_bound',forbidden)
    first=paired_facts.function_summaries([result,restored])
    assert first==[expected,expected]
    first[0]['work']['running_ns']=-1
    assert first[1]==expected
    assert paired_facts.function_summaries([result])[0]==expected


def test_mutable_plain_input_never_reuses_an_earlier_measurement():
    result=fact(1);first=paired_facts.function_summaries([result])[0]
    result['functions'][0]['states_ns']['running']+=100
    second=paired_facts.function_summaries([result])[0]
    assert second==paired_facts._reference_function_summary(result)
    assert first!=second


def test_composed_generation_does_not_inherit_participant_measurements():
    from perfsage.analysis.columns import ScopeColumns,combine
    from perfsage.analysis.trace_context import FunctionRows
    parts=[]
    for seed in (1,2):
        value=fact(seed);value['functions']=[row for row in value['functions'] if row['thread_id']==3]
        packet=core.prepare_function_scope(value['functions'],value['resource_context']['target_running_intervals'],{},0,{})
        value['functions']=FunctionRows(value['functions'])
        value['functions']._native_scope=ScopeColumns(None,packet.calls,packet.scheduler,packet.names,packet.ranks,packet.source_ids)
        paired_facts.function_summaries([value]);parts.append(value)
    rows=combine(parts,[row for value in parts for row in value['functions']],(3,4),lambda index,tid,node:(tid,node))
    assert rows._native_scope.measurements is None
    assert rows._native_scope.function_loads is None
    assert all(value['functions']._native_scope.measurements is not None for value in parts)


def test_root_decisions_use_measured_groups_but_reapply_thresholds_and_deltas(monkeypatch):
    import ctypes
    from perfsage.analysis import decision_kernel
    result=encoded_fact();functions=result['functions'];running=result['resource_context']['target_running_intervals']
    requests=[({}, {'function_load_min_duration_ms':0,'function_load_min_running_ratio':0}),
              ({}, {'function_load_min_duration_ms':10}),
              ({'status':'paired','function_deltas':[{'function':'decode','exclusive_running_delta_ns':20,'call_delta':1}]},
               {'function_load_min_duration_ms':0,'function_load_min_running_ratio':0})]
    expected=[core.analyze_function_scope(functions,running,comparison,1000,policy) for comparison,policy in requests]
    paired_facts.function_summaries([result])
    bound=decision_kernel._bound;abis=[]
    def record(library,name,signature):
        function=bound(library,name,signature)
        if name!='perfsage_analyze_function_scope':return function
        def execute(*args):
            scope=ctypes.cast(args[0],ctypes.POINTER(core._Scope)).contents
            abis.append(int(scope.abi_version));assert bool(scope.measured_loads)
            return function(*args)
        return execute
    monkeypatch.setattr(decision_kernel,'_bound',record)
    for (comparison,policy),old in zip(requests,expected):
        new=core.analyze_function_scope(functions,running,comparison,1000,policy)
        assert new.leaves==old.leaves and new.candidates==old.candidates
        assert new.native_selection.tolist()==old.native_selection.tolist()
    assert abis==[3,3,3]
