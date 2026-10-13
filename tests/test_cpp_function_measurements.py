from copy import deepcopy
import random
import pytest
from perfsage.analysis import core,paired_facts
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_measurements():
    if not supports('perfsage_function_measurement_abi'):pytest.skip('raw measurement batch ABI unavailable')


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
        if name!='perfsage_measure_function_scopes':return function
        def execute(*args):calls.append(int(args[1]));return function(*args)
        return execute
    monkeypatch.setattr(decision_kernel,'_bound',record)
    monkeypatch.setattr(paired_facts,'_reference_function_summary',lambda *a:pytest.fail('supported measurement used oracle'))
    assert paired_facts.function_summaries(values)==expected
    assert calls==[2]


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
