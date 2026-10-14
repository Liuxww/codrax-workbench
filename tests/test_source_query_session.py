"""Whole source fact module: batching, ownership and atomic publication."""
import ctypes
import gc
import pytest
from perfsage.analysis import trace_context
from perfsage.analysis.decision_kernel import _bound,supports
from perfsage.interval_ops import StateDurationOperator


@pytest.fixture
def contexts():
    assert supports('perfsage_query_session_abi'), 'build the source-session kernel'
    return [trace_context.register([dict(id=1,parent_id=None,name='work',start_ns=0,end_ns=30)],
        StateDurationOperator([(0,10,'running'),(10,30,'sleep')],
                              ('running','runnable','sleep','d','io'))) for _ in range(2)]


def test_whole_batch_matches_numeric_context_and_owns_results(contexts):
    session=trace_context.SourceQuerySession(contexts)
    requests=[(1,[(5,20)],None,'2',[False]),(0,[(0,30),(0,0)],None,'1',[False,False])]
    expected=[contexts[position].query(windows) for position,windows,_,_,_ in requests]
    for context in contexts:context._release()
    actual=session.query(requests)
    session._release();del session;gc.collect()
    for left,right in zip(expected,actual):
        for column in ('totals','keys','calls','states','running','names','competitors'):
            assert getattr(left,column).tolist()==getattr(right,column).tolist()


def test_invalid_sibling_does_not_publish_partial_result(contexts):
    session=trace_context.SourceQuerySession(contexts)
    scope=trace_context.np.asarray([[0,30,0]],dtype=trace_context.np.int64)
    requests=(trace_context._SourceQuery*2)(
        trace_context._SourceQuery(0,None,-1,scope.ctypes.data_as(trace_context._IP),1),
        trace_context._SourceQuery(99,None,-1,scope.ctypes.data_as(trace_context._IP),1))
    outputs=(trace_context._VP*2)(1,1)
    execute=_bound(session.library,'perfsage_query_session_execute',
        (trace_context._VP,ctypes.POINTER(trace_context._SourceQuery),ctypes.c_size_t,
         ctypes.POINTER(trace_context._VP)))
    assert execute(session.handle,requests,2,outputs)==2
    assert list(outputs)==[None,None]
    assert session.query([])==[]


def test_pipeline_dispatches_source_module_without_scalar_queries(monkeypatch):
    from perfsage import trace_pipeline_vnext as pipeline
    from test_fact_query_contracts import facts,requests
    queries=[dict(row,analysis_depth='shallow') for row in requests()]
    raw=facts();expected=pipeline.query_snapshot(raw,queries,'numpy')
    def denied(*args,**kwargs):raise AssertionError('old per-thread query path used')
    monkeypatch.setattr(trace_context.RegisteredThread,'query',denied)
    actual=pipeline.query_snapshot(facts(),queries,'numpy')
    assert actual==expected
