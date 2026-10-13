"""Registered fact generations preserve the existing independent oracle."""
import gc
import random
import pickle
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from perfsage.analysis import core, trace_context
from perfsage.analysis.decision_kernel import supports
from perfsage.interval_ops import StateDurationOperator
from perfsage.fact_query_index import FactQueryIndex

STATES = ('running', 'runnable', 'sleep', 'd', 'io')


@pytest.fixture
def facts():
    if not supports('perfsage_trace_context_abi'):
        pytest.skip('registered Trace engine unavailable')
    rng = random.Random(831)
    states = [(i*1000, (i+1)*1000, rng.choice(STATES+('exited',))) for i in range(500)]
    functions = [dict(id=i, parent_id=None if i%9==0 else i-1, name='function'+str(i%17),
        start_ns=rng.randrange(400)*1000, end_ns=rng.randrange(400,600)*1000,
        marker_complete=i%13!=0) for i in range(250)]
    functions.append(dict(id='empty', name='empty', start_ns=10, end_ns=10))
    return functions, StateDurationOperator(states, STATES)


def test_registered_batch_equals_python_half_open_oracle(facts):
    functions, operator = facts
    context = trace_context.register(functions, operator)
    windows = [(0, 0), (0, 1), (1000, 40000), (490000, 650000), (1000, 40000)]
    batch = context.query(windows)
    assert batch.totals.tolist() == operator.query(windows, 'python')
    expected = [(q, f) for q, (a,b) in enumerate(windows) for f,row in enumerate(functions)
                if b>a and row['end_ns']>row['start_ns'] and a<row['end_ns'] and b>row['start_ns']]
    assert batch.keys.tolist() == [list(pair) for pair in expected]
    for index, (q, f) in enumerate(expected):
        a, b = windows[q]; row = functions[f]
        left, right = max(a,row['start_ns']),min(b,row['end_ns'])
        assert batch.states[index].tolist() == operator.query([(left,right)], 'python')[0]
        assert batch.calls[index, :3].tolist() == [left,right,int(batch.states[index,0])]
    assert all(not column.flags.writeable for column in (batch.calls,batch.states,batch.totals))


def test_context_registered_once_and_safe_for_concurrent_queries(facts):
    functions, operator = facts
    index = FactQueryIndex()
    first = index.native_thread('1', functions, operator)
    assert index.native_thread('1', functions, operator) is first
    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = list(pool.map(lambda _:first.query([(0,600000)]).totals.copy(),range(32)))
    assert all(np.array_equal(row,outputs[0]) for row in outputs)
    assert index.native_thread('1',list(functions),operator) is not first


def test_target_scope_and_competitors_cross_boundary_once_with_mixed_profiles(monkeypatch):
    from perfsage import trace_pipeline_vnext as pipeline
    from perfsage.fact_query import QueryRuntime
    raw=dict(states={'1':[(0,10,'running'),(10,30,'runnable'),(30,60,'sleep')],
                     '2':[(0,20,'running'),(20,40,'sleep'),(40,60,'running')],
                     '3':[(0,60,'running')]},
             functions={'1':[dict(id=1,parent_id=None,name='work',start_ns=0,end_ns=60),
                             dict(id=2,parent_id=1,name='decode',start_ns=10,end_ns=30)]},
             thread_names={'1':'main','2':'worker','3':'other'},priorities={'2':[(0,120),(50,130)]})
    queries=[{'investigation_profile':'running'},{'investigation_profile':'runnable'},
             {'analysis_depth':'shallow'},{'investigation_profile':'all'}]
    items=[(2,0,40),(0,5,20),(1,10,60),(3,5,20)]
    def runtime(backend):
        index=FactQueryIndex();operators={}
        def operator(tid):
            if tid not in operators:operators[tid]=index.state_operator(tid,raw['states'][tid],STATES,StateDurationOperator)
            return operators[tid]
        return QueryRuntime(raw,queries,backend,operators,operator,index)
    expected=pipeline._measure_thread_queries(runtime('python'),'1',items)
    bound=trace_context._bound;calls=[]
    def record(library,name,signature):
        function=bound(library,name,signature)
        if name!='perfsage_source_scope_query':return function
        def execute(*args):calls.append(int(args[4]));return function(*args)
        return execute
    monkeypatch.setattr(trace_context,'_bound',record)
    def unused(*args,**kwargs):raise AssertionError('Python rebuilt native Runnable plan')
    monkeypatch.setattr(pipeline,'_plan_competitor_windows',unused)
    actual=pipeline._measure_thread_queries(runtime('numpy'),'1',items)
    assert calls==[4]
    assert actual.totals.tolist()==expected.totals
    assert actual.selected==expected.selected
    assert {key:list(map(int,value)) for key,value in actual.values.items()}==expected.values
    assert actual.competing_by_local==expected.competing_by_local
    assert actual.runnable_competing_by_local==expected.runnable_competing_by_local


def test_borrowed_packet_survives_source_lifetime_and_matches_repacking(facts,monkeypatch):
    functions, operator = facts
    context = trace_context.register(functions,operator)
    batch = context.query([(0,600000)])
    rows = []
    for index, (_,f) in enumerate(batch.keys):
        states = dict(zip(STATES,map(int,batch.states[index,:5])))
        rows.append(dict(functions[int(f)],start_ns=int(batch.calls[index,0]),
            end_ns=int(batch.calls[index,1]),states_ns=states,complete=int(batch.states[index,5])==0))
    running = [dict(start_ns=int(a),end_ns=int(b)) for _,a,b in batch.running]
    borrowed = batch.attach(rows,0)
    comparison = dict(status='paired',function_deltas=[dict(function='function1',running_delta_ns=5000)])
    expected = core.analyze_function_scope(rows,running,comparison,600000,{})
    packet = core.prepare_function_scope(borrowed,running,comparison,600000,{})
    transported = pickle.loads(pickle.dumps(borrowed))
    assert transported == rows
    with monkeypatch.context() as guard:
        def no_reencoding(*args):
            raise AssertionError('worker receiver reencoded node identities')
        guard.setattr(core,'canonical_node_key',no_reencoding)
        transported_packet=core.prepare_function_scope(transported,running,comparison,600000,{})
    assert transported_packet.owner is None
    assert np.array_equal(transported_packet.calls,packet.calls)
    assert not transported_packet.calls.flags.writeable
    assert core.execute_function_scope(transported_packet).leaves==expected.leaves
    del batch, borrowed, context
    gc.collect()
    actual = core.execute_function_scope(packet)
    assert actual.leaves == expected.leaves
    assert actual.candidates == expected.candidates
    assert packet.owner is not None


def test_unsupported_registration_uses_existing_path(facts):
    _, operator = facts
    assert trace_context.register([dict(name='incomplete')],operator) is None
    assert trace_context.register([dict(name='huge',start_ns=0,end_ns=10**18)],operator) is None
    assert trace_context.register([],object()) is None


def test_multithread_complete_scope_uses_separate_axes(monkeypatch):
    if not supports('perfsage_multithread_function_abi'):
        pytest.skip('multi-thread scope ABI unavailable')
    from perfsage.analysis import rules
    rng=random.Random(941)
    entry=core.analyze_function_scope
    for _ in range(100):
        rows=[dict(thread_id=tid,id=i,parent_id=None if i%4==0 else i-1,
            call_identity=i,name='work'+str(i%4),start_ns=i*1000,end_ns=(i+10)*1000,
            states_ns={'running':rng.randrange(10)*1000},complete=True)
            for i in range(12) for tid in (1,2)]
        running=[dict(thread_id=tid,start_ns=i*1000,end_ns=(i+2)*1000)
                 for tid in (1,2) for i in range(tid,24,3)]
        comparison=dict(status='paired',function_deltas=[dict(function='work1',running_delta_ns=1000)])
        monkeypatch.setattr(core,'analyze_function_scope',lambda *args:None)
        expected=rules._rank_running_functions(rows,running,comparison,30000,{})
        monkeypatch.setattr(core,'analyze_function_scope',entry)
        executed=entry(rows,running,comparison,30000,{})
        assert executed is not None
        actual=rules._rank_running_functions(rows,running,comparison,30000,{})
        assert actual.native_selection is not None
        assert actual.leaves==expected.leaves
        assert actual.candidates==expected.candidates


def test_anonymous_identity_keeps_clipped_window_semantics(facts):
    _,operator=facts
    functions=[dict(name='anonymous',start_ns=0,end_ns=600000),
               dict(name='anonymous',start_ns=100,end_ns=500000)]
    context=trace_context.register(functions,operator)
    batch=context.query([(1000,2000)])
    rows=[dict(row,start_ns=1000,end_ns=2000,complete=True,
               states_ns=dict(zip(STATES,map(int,batch.states[index,:5]))))
          for index,row in enumerate(functions)]
    assert type(batch.attach(rows,0)) is list
