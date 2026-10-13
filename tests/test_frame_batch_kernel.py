"""Bounded native frame batches preserve complete analytical outputs."""
from copy import deepcopy
import pytest
from perfsage.analysis import frame_kernel,rules,pipeline
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_batch():
    if not supports('perfsage_analyze_frames'):pytest.skip('native frame batch unavailable')


def inputs(count=5):
    rows=[]
    for i in range(count):
        states={'running':20_000_000,'runnable':3_000_000,'sleep':1_000_000}
        result=dict(states_ns=states,functions=[dict(id=1,parent_id=None,name='decode',
            start_ns=0,end_ns=20_000_000,complete=True,scheduler_coverage_complete=True,
            states_ns={'running':20_000_000})])
        observation=dict(observation_id='frame-'+str(i),thread_id=10+i,start_ns=0,end_ns=24_000_000,
            result=result,comparison={'status':'paired','state_delta_ns':{'running':10_000_000}} if i%2 else {})
        rows.append((observation,{},{}))
    return rows


def test_many_root_and_absolute_scopes_execute_once_without_changing_inputs(monkeypatch):
    rows=inputs();before=deepcopy(rows)
    expected=[pipeline.observation_hypotheses(*row) for row in rows]
    bound=frame_kernel._bound;calls=[]
    def record(library,name,signature):
        function=bound(library,name,signature)
        if name!='perfsage_analyze_frames':return function
        def execute(*args):
            calls.append(int(args[1]));return function(*args)
        return execute
    monkeypatch.setattr(frame_kernel,'_bound',record)
    assert pipeline.observation_hypotheses_many(rows)==expected
    assert calls==[7]  # five roots plus two distinct absolute validations
    assert rows==before


def test_native_rejection_does_not_discard_supported_siblings():
    rows=inputs(3)
    requests=[(row[0],row[0],row[1],row[2],None) for row in rows]
    unsupported=dict(thread_id=99,start_ns=0,end_ns=1,result={'states_ns':{'unknown':1}})
    requests.insert(1,(unsupported,unsupported,{}, {},None))
    actual=frame_kernel.analyze_many(requests,rules._project_observation)
    assert actual[1] is None
    assert [actual[i] for i in (0,2,3)]==[
        frame_kernel.analyze(*request,rules._project_observation) for request in requests if request[0] is not unsupported]


def test_projection_exception_releases_the_complete_native_batch(monkeypatch):
    bound=frame_kernel._bound;freed=[]
    def record(library,name,signature):
        function=bound(library,name,signature)
        if name!='perfsage_frames_result_free':return function
        def release(handle):freed.append(True);function(handle)
        return release
    monkeypatch.setattr(frame_kernel,'_bound',record)
    def fail(*args):raise RuntimeError('projection failed')
    with pytest.raises(RuntimeError,match='projection failed'):
        frame_kernel.analyze_many([(row[0],row[0],{}, {},None) for row in inputs()],fail)
    assert freed==[True]


def test_cancellation_is_checked_before_preparation():
    from perfsage.vnext.investigation_runtime import evaluate_source
    # Check an existing cancel marker without submitting a native request.
    with pytest.raises(RuntimeError,match='cancellation'):
        evaluate_source([('root',inputs(1)[0][0],None,{}, {})],__file__)
