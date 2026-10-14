"""Registered-source queries preserve sparse contributions and ordered scopes."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import random
import pytest
from perfsage.interval_ops import StateDurationOperator,LIMIT
from perfsage.analysis.state_batch_kernel import register
from perfsage.fact_query_index import FactQueryIndex


def test_cross_thread_source_preserves_half_open_duplicates_and_order():
    rng=random.Random(521);operators={}
    for offset in (0,LIMIT-100000):
        for _ in range(100):
            rows=[];cursor=offset
            for _ in range(100):
                a=cursor+rng.randrange(10);cursor=a+rng.randrange(1,30)
                rows.append((a,cursor,rng.choice(['running','sleep','runnable','exited'])))
            operators[str(len(operators))]=StateDurationOperator(rows,('running','sleep','runnable'))
    windows=[]
    for offset in (0,LIMIT-100000):
        for _ in range(400):
            a=offset+rng.randrange(4000);windows.append((a,a+rng.randrange(40)))
    windows.extend(windows[:30]);windows.extend([(0,0),(LIMIT,LIMIT)])
    plan=SimpleNamespace(locals=list(range(len(windows))),windows=windows,
                         runnable_owners=[2,1,2,1],runnable_windows=[(0,5),(8,20),(0,5),(0,3)])
    source=register(operators,operators.__getitem__,'numpy')
    if source is None:pytest.skip('registered source kernel not installed')
    expected=[]
    for index,(tid,operator) in enumerate(operators.items()):
        if tid=='3':continue
        values=operator.query_state(windows,'running','python')
        expected.extend([index,0,local,int(value)] for local,value in enumerate(values) if value>0)
        values=operator.query_state(plan.runnable_windows,'running','python');totals={}
        for owner,value in zip(plan.runnable_owners,values):totals[owner]=totals.get(owner,0)+value
        expected.extend([index,1,owner,int(value)] for owner,value in totals.items() if value>0)
    assert source.query('3',plan).tolist()==expected
    assert all(operator._arrays is None for operator in operators.values())
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(value==expected for value in pool.map(lambda _:source.query('3',plan).tolist(),range(2)))


def test_reference_backend_and_custom_operator_are_not_bypassed():
    operators={'1':StateDurationOperator([],['running'])}
    assert register(operators,operators.__getitem__,'python') is None
    assert register({'1':object()},lambda tid:object(),'numpy') is None


def test_generation_registration_is_reused_and_numeric_buffers_remain_owned():
    states={'1':[(0,10,'running')],'2':[(0,10,'sleep')]}
    operators={tid:StateDurationOperator(rows,['running','sleep']) for tid,rows in states.items()}
    index=FactQueryIndex();calls=[]
    def operator(tid):calls.append(tid);return operators[tid]
    source=index.running_source(states,operator,'numpy')
    if source is None:pytest.skip('registered source kernel not installed')
    assert index.running_source(states,operator,'numpy') is source
    assert calls==['1','2']
    operators.clear()
    plan=SimpleNamespace(locals=[0],windows=[(0,10)],runnable_owners=[],runnable_windows=[])
    assert source.query('2',plan).tolist()==[[0,0,0,10]]


def test_source_registration_does_not_build_individual_selected_columns(monkeypatch):
    from perfsage.interval_ops import native_library
    library=native_library()
    if not hasattr(library,'perfsage_running_source_packed'):pytest.skip('packed source kernel unavailable')
    assert not hasattr(library,'perfsage_running_source_create')
    operators={str(tid):StateDurationOperator([(0,10,'sleep'),(10,20,'running')],['sleep','running'])
               for tid in range(1000)}
    def forbidden(*args):raise AssertionError('repeated selected-state preparation')
    monkeypatch.setattr(StateDurationOperator,'selected_buffers',forbidden)
    source=register(operators,operators.__getitem__,'numpy')
    assert source is not None and not source.buffers
    assert all(not operator._selected_arrays for operator in operators.values())
    plan=SimpleNamespace(locals=[0],windows=[(0,20)],runnable_owners=[],runnable_windows=[])
    assert len(source.query('0',plan))==999


def test_invalid_late_packed_axis_is_atomic():
    import ctypes
    from perfsage.interval_ops import native_library
    from perfsage.analysis.state_batch_kernel import _bound,_IP,_VP
    library=native_library()
    if not hasattr(library,'perfsage_running_source_packed'):pytest.skip('packed source kernel unavailable')
    function=_bound(library,'perfsage_running_source_packed',(ctypes.POINTER(_IP),
        ctypes.POINTER(ctypes.c_size_t),_IP,ctypes.c_size_t,ctypes.POINTER(_VP)))
    good=(ctypes.c_int64*3)(0,10,0);bad=(ctypes.c_int64*3)(10,9,0)
    axes=(_IP*2)(good,bad);lengths=(ctypes.c_size_t*2)(1,1);codes=(ctypes.c_int64*2)(0,0)
    handle=_VP(123)
    assert function(axes,lengths,codes,2,ctypes.byref(handle))==2 and handle.value is None


def test_replaced_thread_rows_rebuild_source_without_using_stale_axes():
    from perfsage import trace_pipeline_vnext as pipeline
    states={'1':[(0,10,'sleep')],'2':[(0,10,'running')]}
    index=FactQueryIndex()
    def operator(tid):
        return index.state_operator(tid,states[tid],pipeline.STATES,StateDurationOperator)
    first=index.running_source(states,operator,'numpy')
    if first is None:pytest.skip('registered source kernel not installed')
    plan=SimpleNamespace(locals=[0],windows=[(0,10)],runnable_owners=[],runnable_windows=[])
    assert first.query('1',plan).tolist()==[[1,0,0,10]]
    states['2']=[(0,10,'sleep')]
    second=index.running_source(states,operator,'numpy')
    assert second is not first and second.query('1',plan).tolist()==[]
    assert first.query('1',plan).tolist()==[[1,0,0,10]]


def test_invalid_native_query_is_rejected_without_releasing_source():
    operators={'1':StateDurationOperator([(0,10,'running')],['running'])}
    source=register(operators,operators.__getitem__,'numpy')
    if source is None:pytest.skip('registered source kernel not installed')
    plan=SimpleNamespace(locals=[0],windows=[(-1,10)],runnable_owners=[],runnable_windows=[])
    with pytest.raises(ValueError,match='nonnegative'):source.query('other',plan)
    plan.windows=[(0,10)]
    assert source.query('other',plan).tolist()==[[0,0,0,10]]


def test_unsafe_aggregate_is_delegated_without_integer_wraparound():
    operators={'1':StateDurationOperator([(0,LIMIT,'running')],['running'])}
    source=register(operators,operators.__getitem__,'numpy')
    if source is None:pytest.skip('registered source kernel not installed')
    plan=SimpleNamespace(locals=[0],windows=[(0,10)],runnable_owners=[0,0],
                         runnable_windows=[(0,LIMIT),(0,LIMIT)])
    assert source.query('other',plan) is None


def test_public_competitor_projection_matches_reference_and_reuses_source():
    from perfsage import trace_pipeline_vnext as pipeline
    raw=dict(states={'1':[(0,100,'runnable')],
                     '2':[(0,20,'running'),(20,50,'sleep'),(50,100,'running')],
                     '3':[(0,100,'running')]},
             thread_names={'2':'worker','3':'other'},
             priorities={'2':[(90,1),(20,2),(70,3),(20,4)],'3':[(0,130)]})
    operators={tid:StateDurationOperator(rows,pipeline.STATES) for tid,rows in raw['states'].items()}
    windows=[(0,100),(20,50),(10,30),(70,100)]
    plan=SimpleNamespace(locals=[2,0,3],windows=[windows[i] for i in (2,0,3)],
        runnable_owners=[2,0,2,3,0],runnable_windows=[(10,20),(0,10),(10,20),(80,90),(50,60)])
    expected=pipeline._measure_competitors(raw,'1',plan,windows,'python',operators.__getitem__,FactQueryIndex())
    index=FactQueryIndex()
    actual=pipeline._measure_competitors(raw,'1',plan,windows,'numpy',operators.__getitem__,index)
    assert actual==expected
    source=index._running_source
    assert pipeline._measure_competitors(raw,'1',plan,windows,'numpy',operators.__getitem__,index)==expected
    assert index._running_source is source


def test_overflow_projection_preserves_unbounded_reference_sum():
    from perfsage import trace_pipeline_vnext as pipeline
    raw={'states':{'1':[(0,LIMIT,'sleep')],'2':[(0,LIMIT,'running')]}}
    operators={tid:StateDurationOperator(rows,pipeline.STATES) for tid,rows in raw['states'].items()}
    plan=SimpleNamespace(locals=[0],windows=[(0,10)],runnable_owners=[0,0],
                         runnable_windows=[(0,LIMIT),(0,LIMIT)])
    result=pipeline._measure_competitors(raw,'1',plan,[(0,10)],'numpy',operators.__getitem__,FactQueryIndex())
    assert result[1][0][2]['running_ns']==2*LIMIT


def test_repeated_windows_keep_distinct_scope_rows_and_every_owner_contribution():
    operators={'empty':StateDurationOperator([],['running']),
               'work':StateDurationOperator([(0,10,'running'),(10,20,'sleep'),(20,30,'running')],['running','sleep'])}
    source=register(operators,operators.__getitem__,'numpy')
    if source is None:pytest.skip('registered source kernel not installed')
    plan=SimpleNamespace(locals=[3,8,3,0],windows=[(0,30),(0,30),(0,30),(10,20)],
        runnable_owners=[9,2,9,2,7],runnable_windows=[(0,30),(0,30),(0,30),(0,30),(10,20)])
    assert source.query('other',plan).tolist()==[
        [1,0,3,20],[1,0,8,20],[1,0,3,20],[1,1,9,40],[1,1,2,40]]
    plan=SimpleNamespace(locals=[],windows=[],runnable_owners=[],runnable_windows=[])
    assert source.query('other',plan).tolist()==[]
