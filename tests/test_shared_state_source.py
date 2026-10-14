"""Shared numerical sources keep independent consumer and generation lifetimes."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import gc
import random
import pytest
from perfsage.interval_ops import StateDurationOperator,LIMIT
from perfsage.fact_query_index import FactQueryIndex
from perfsage.analysis import state_source,trace_context
from perfsage.analysis.decision_kernel import supports
from perfsage.trace_pipeline_vnext import wakeup_graph


@pytest.fixture(autouse=True)
def capability():
    if not supports('perfsage_state_source_update'):pytest.skip('shared state source unavailable')


def test_shared_registration_once_and_consumers_outlive_source(monkeypatch):
    raw=dict(states={str(t):[(0,30,'running'),(30,100,'sleep')] for t in range(1,1001)},
        wakes={'1':[dict(wait_start_ns=30,timestamp_ns=100,waker_tid=2,source_line=3)]},thread_names={})
    index=FactQueryIndex()
    operator=lambda t:index.state_operator(t,raw['states'][t],state_source.STATES,StateDurationOperator)
    original=state_source.register;calls=[]
    def tracked(*args,**kwargs):calls.append(1);return original(*args,**kwargs)
    monkeypatch.setattr(state_source,'register',tracked)
    running=index.running_source(raw['states'],operator,'numpy')
    graph=index.wait_graph(raw)
    source=index._state_source[2]
    functions=[dict(id=0,parent_id=None,name='work',start_ns=0,end_ns=100)]
    thread=index.native_thread('1',functions,operator('1'))
    expected_graph=wakeup_graph(raw,1,0,100,backend='python')
    plan=SimpleNamespace(locals=[0],windows=[(0,100)],runnable_owners=[],runnable_windows=[])
    expected=running.query('1',plan).tolist()
    assert calls==[1] and source.position(operator('1'))==0
    # Consumers have C++ shared ownership; no pointer may depend on Python
    # buffers or on the source wrapper staying alive.
    for value in source.operators:value._packed[1]=1
    index._state_source=None;index._operators.clear();del source;gc.collect()
    def check(_):
        assert running.query('1',plan).tolist()==expected
        assert graph.query(1,0,100,8,256,None,False)==expected_graph
        assert thread.query([(0,100)]).totals.tolist()==[[30,0,70,0,0,0]]
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(check,range(16)))


def test_random_shared_scopes_match_standalone_and_reference():
    rng=random.Random(959)
    for offset in (0,LIMIT-100000):
        rows={};operators={}
        for tid in range(40):
            cursor=offset;values=[]
            for _ in range(80):
                a=cursor+rng.randrange(10);cursor=a+rng.randrange(1,20)
                values.append((a,cursor,rng.choice(state_source.STATES+('exited',))))
            rows[str(tid)]=values;operators[str(tid)]=StateDurationOperator(values,state_source.STATES)
        index=FactQueryIndex();source=index.state_source(rows,operators.__getitem__)
        running=index.running_source(rows,operators.__getitem__,'numpy')
        windows=[(offset+i*17,offset+i*17+43) for i in range(100)]+[(offset,offset)]
        plan=SimpleNamespace(locals=list(range(len(windows))),windows=windows,
            runnable_owners=[1,1,2],runnable_windows=windows[:3])
        from perfsage.analysis.state_batch_kernel import register
        expected=register(rows,operators.__getitem__,'numpy').query('3',plan)
        assert running.query('3',plan).tolist()==expected.tolist()
        assert source.narrow==(offset==0)
        if offset==0:
            functions=[dict(id=0,parent_id=None,name='work',start_ns=0,end_ns=1000)]
            shared=trace_context.register(functions,operators['3'],source=(source,3))
            standalone=trace_context.register(functions,operators['3'])
            actual=shared.query(windows);reference=standalone.query(windows)
            for field in ('totals','keys','calls','states','running','names','competitors'):
                assert getattr(actual,field).tolist()==getattr(reference,field).tolist()


def test_source_generation_replacement_does_not_change_previous_consumers():
    rows={'1':[(0,10,'running')]};index=FactQueryIndex()
    operator=lambda t:index.state_operator(t,rows[t],state_source.STATES,StateDurationOperator)
    old=index.running_source(rows,operator,'numpy')
    rows['1']=[(0,10,'sleep')]
    new=index.running_source(rows,operator,'numpy')
    plan=SimpleNamespace(locals=[0],windows=[(0,10)],runnable_owners=[],runnable_windows=[])
    assert old.query('missing',plan).tolist()==[[0,0,0,10]]
    assert new.query('missing',plan).tolist()==[]


def test_uncanonical_states_keep_standalone_semantics():
    rows={'1':[(0,10,'running')]};operator=lambda t:StateDurationOperator(rows[t],('sleep','running'))
    index=FactQueryIndex();assert index.state_source(rows,operator) is None
    plan=SimpleNamespace(locals=[0],windows=[(0,10)],runnable_owners=[],runnable_windows=[])
    assert index.running_source(rows,operator,'numpy').query('missing',plan).tolist()==[[0,0,0,10]]


def test_wait_generation_rebuilds_replaced_axes_and_wakes_only():
    raw=dict(states={'1':[(0,10,'sleep')],'2':[(0,10,'running')]},
        wakes={'1':[dict(wait_start_ns=0,timestamp_ns=10,waker_tid=2,source_line=3)]},thread_names={})
    index=FactQueryIndex();old=index.wait_graph(raw)
    original=old.query(1,0,10,8,256,None,False)
    raw['states']['2']=[(0,10,'sleep')]
    second=index.wait_graph(raw);assert second is not old
    assert second.query(1,0,10,8,256,None,False)==wakeup_graph(raw,1,0,10,backend='python')
    assert old.query(1,0,10,8,256,None,False)==original
    source=index._state_source[2];raw['wakes']['1']=[]
    third=index.wait_graph(raw);assert third is not second and index._state_source[2] is source
    assert third.query(1,0,10,8,256,None,False)==wakeup_graph(raw,1,0,10,backend='python')
