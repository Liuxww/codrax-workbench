"""Prepared typed facts retain the general constructor's validation semantics."""
import gc
import random
from concurrent.futures import ThreadPoolExecutor
import pytest
from perfsage.fact_query_index import FactQueryIndex
from perfsage.interval_ops import StateDurationOperator,LIMIT
from perfsage.prepared_states import StateColumnsBuilder,STATES


@pytest.fixture(autouse=True)
def available():
    if StateColumnsBuilder.create() is None:pytest.skip('prepared state kernel unavailable')


def prepare(rows):
    builder=StateColumnsBuilder.create()
    index=FactQueryIndex();builder.finish(rows,index)
    return index


def test_random_states_all_backends_and_retained_readonly_buffers():
    rng=random.Random(946)
    for offset in (0,LIMIT-10000):
        rows=[];cursor=offset
        for _ in range(200):
            a=cursor+rng.randrange(5);cursor=a+rng.randrange(1,15)
            rows.append([a,cursor,rng.choice(STATES+('exited',)),1,2,None])
        index=prepare({'1':rows});value=index.state_operator('1',rows,STATES,StateDurationOperator)
        reference=StateDurationOperator(rows,STATES)
        windows=[(offset+i*19,offset+i*19+63) for i in range(100)]+[(offset,offset)]
        assert value.rows==reference.rows and all(type(cell) is int for row in value.rows for cell in row)
        assert value._packed.readonly
        for backend in ('python','numpy','cpp'):
            actual=value.query(windows,backend);expected=reference.query(windows,backend)
            assert (actual.tolist() if hasattr(actual,'tolist') else actual)==(expected.tolist() if hasattr(expected,'tolist') else expected)
            for state in STATES:
                actual=value.query_state(windows,state,backend);expected=reference.query_state(windows,state,backend)
                assert list(actual)==list(expected)
        del index;gc.collect()
        assert value.query_state(windows,'running','python')==reference.query_state(windows,'running','python')


@pytest.mark.parametrize('rows',[
    [[0,0,'running'],[0,1,'unknown']],
    [[0,20,'running'],[10,30,'sleep'],[40,40,'running']],
    [[0,10,'exited'],[5,20,'running']],
    [[-1,10,'running'],[10,20,'unknown']],
    [[0,10,'running'],[10,20,'unknown']],
    [[True,10,'running']],[[0,10.5,'running']],[[0,LIMIT+1,'running']],
])
def test_bad_axis_is_reported_on_demand_with_identical_error_precedence(rows):
    try:StateDurationOperator(rows,STATES)
    except Exception as error:expected=(type(error),str(error))
    else:raise AssertionError('invalid fixture')
    values={'good':[[0,10,'running']],'bad':rows};index=prepare(values)
    assert index.state_operator('good',values['good'],STATES,StateDurationOperator).rows==[(0,10,0)]
    with pytest.raises(expected[0]) as error:index.state_operator('bad',rows,STATES,StateDurationOperator)
    assert str(error.value)==expected[1]


def test_empty_axes_and_custom_state_declarations_keep_exact_behavior():
    rows={'1':[],'2':[[0,10,'exited']]};index=prepare(rows)
    for tid in rows:
        operator=index.state_operator(tid,rows[tid],STATES,StateDurationOperator)
        assert operator.rows==[] and operator.query([(0,10)],'python')==[[0,0,0,0,0,10]]
        assert [value.tolist() for value in operator.selected_buffers('running')]==[[],[],[0]]
    custom=index.state_operator('2',rows['2'],('running','exited'),StateDurationOperator)
    assert custom.rows==[(0,10,1)]


def test_prepared_views_can_be_queried_concurrently_after_builder_disappears():
    rows={'1':[[0,10,'running'],[10,20,'sleep']]};index=prepare(rows)
    operator=index.state_operator('1',rows['1'],STATES,StateDurationOperator)
    operator._numpy_arrays();operator.selected_buffers('running')
    del index;gc.collect()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:operator.query([(5,15)],'cpp').tolist(),range(32)))
    assert results==[[[5,0,5,0,0,0]]]*32


def test_hydration_reuse_prepares_deep_states_once_without_reopening_source(monkeypatch):
    import perfsage.trace_pipeline_vnext as pipeline
    from perfsage.fact_generation import AdapterFacts
    from copy import deepcopy
    raw={'_compact_index_path':'unused'};reads=[]
    values=dict(states={'1':[[0,100000,'running',1,2,0],[100000,200000,'sleep',2,3,None]],
        '2':[[0,200000,'running',3,4,0]]},functions={},wakes={},
        thread_names={},quality=[])
    def reader(source,windows):reads.append(1);return AdapterFacts(deepcopy(values),('typed-source',1))
    monkeypatch.setattr(pipeline,'_read_compact_query_facts',reader)
    query=dict(thread_id=1,start_time_us=0,end_time_us=200,analysis_depth='shallow')
    pipeline.query_snapshot(raw,[query],'numpy');facts=raw['_query_hydration']['facts']
    index=facts['_fact_query_index'];assert not index._prepared_states
    deep=dict(query,analysis_depth='deep',investigation_profile='all')
    pipeline.query_snapshot(raw,[deep],'numpy')
    assert getattr(facts,'state_columns_prepared',False)
    assert index.state_operator('2',facts['states']['2'],STATES,StateDurationOperator)._packed.readonly
    assert reads==[1] and not raw.get('_prepare_state_columns')
    prior=index.state_operator('1',facts['states']['1'],STATES,StateDurationOperator)
    pipeline.query_snapshot(raw,[deep],'numpy')
    assert index.state_operator('1',facts['states']['1'],STATES,StateDurationOperator) is prior


def test_descriptor_error_is_atomic_and_published_axes_have_independent_owners():
    import ctypes
    from perfsage.prepared_states import _Descriptor,_IP,_bound,_VP,PreparedAxis
    from perfsage.interval_ops import native_library
    library=native_library();function=_bound(library,'perfsage_prepare_state_axes',
        (ctypes.POINTER(_IP),ctypes.POINTER(ctypes.c_size_t),ctypes.c_size_t,ctypes.POINTER(_Descriptor)))
    first=(ctypes.c_int64*3)(0,10,0);bad=(ctypes.c_int64*3)(0,10,9)
    pointers=(_IP*2)(first,bad);lengths=(ctypes.c_size_t*2)(1,1);output=(_Descriptor*2)()
    assert function(pointers,lengths,2,output)==2
    assert all(not row.owner and not row.data and row.count==0 for row in output)
    pointers[1]=first
    assert function(pointers,lengths,2,output)==0
    owners=[row.owner for row in output];assert owners[0]!=owners[1]
    first_axis=PreparedAxis(library,output[0]);second_axis=PreparedAxis(library,output[1])
    retained=first_axis.buffer;del first_axis,second_axis,output;gc.collect()
    assert list(retained)==[0,10,0]


def test_preparation_projection_failure_does_not_publish_partial_index(monkeypatch):
    import perfsage.prepared_states as module
    rows={'1':[[0,10,'running']],'2':[[0,10,'sleep']]};index=FactQueryIndex()
    original=module.PreparedAxis;calls=[]
    def fail_second(*args):
        calls.append(1)
        if len(calls)==2:raise RuntimeError('projection failed')
        return original(*args)
    monkeypatch.setattr(module,'PreparedAxis',fail_second)
    with pytest.raises(RuntimeError,match='projection failed'):StateColumnsBuilder.create().finish(rows,index)
    assert not index._prepared_states
    monkeypatch.setattr(module,'PreparedAxis',original)
    StateColumnsBuilder.create().finish(rows,index)
    assert index.state_operator('1',rows['1'],STATES,StateDurationOperator).rows==[(0,10,0)]
