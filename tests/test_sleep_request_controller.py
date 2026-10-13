import random
from copy import deepcopy
import pytest
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis import sleep_requests
from perfsage.trace_pipeline_vnext import query_snapshot,_aggregate_sleep_segments


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_sleep_requests'):pytest.skip('native request controller unavailable')


def test_segment_aggregation_preserves_intervals_representatives_and_order():
    rng=random.Random(766)
    for _ in range(100):
        segments=[]
        for i in range(10):
            a=rng.randrange(30);b=rng.randrange(31,60);ranking=[]
            for tid in rng.sample(range(1,9),rng.randrange(1,6)):
                left=rng.randrange(30);right=rng.randrange(31,61)
                ranking.append(dict(thread_id=tid,thread_name='worker'+str(tid),depth=rng.randrange(1,5),
                    direct=bool(rng.randrange(2)),responsibility_ns=right-left,delegated_ns=rng.randrange(20),
                    contribution_ns=right-left,intervals=[dict(start_ns=left,end_ns=right)]))
            segments.append(dict(start_ns=a,end_ns=b,duration_ns=b-a,blocked_function='work'+str(i),
                                 blocked_function_id=i,blocker_ranking=ranking))
        actual=sleep_requests.aggregate(segments)
        assert actual is not None and actual==_aggregate_sleep_segments(segments)


@pytest.mark.parametrize('depth,nodes',[(0,20),(1,20),(2,20),(8,0),(8,1),(8,2),(8,20)])
def test_complete_native_request_tree_matches_reference(depth,nodes):
    from test_upstream_sleep_investigation import raw_chain
    raw=raw_chain();query=dict(thread_id=10,start_time_us=0,end_time_us=50000,
        investigation_profile='sleep',max_wakeup_depth=depth,max_wakeup_nodes=nodes)
    before=deepcopy(raw)
    if nodes==0:
        for backend in ('python','numpy'):
            with pytest.raises(ValueError,match='node budget positive'):query_snapshot(raw,[query],backend)
        return
    expected=query_snapshot(raw,[query],'python')[0]
    actual=query_snapshot(raw,[query],'numpy')[0]
    assert actual==expected and raw==before


def test_native_controller_propagates_delivery_failure_without_swallowing_cancel():
    error=RuntimeError('cancelled')
    def deliver(*args):raise error
    with pytest.raises(RuntimeError,match='cancelled'):
        sleep_requests.drive({},1,0,10,[],'numpy',{}, {},deliver)


def test_controller_owns_shared_budget_and_cycle_guard():
    calls=[];budget={'remaining':5}
    def deliver(raw,tid,a,b,functions,backend,operators,query):
        calls.append(tid)
        return dict(top_blocker=dict(thread_id=2 if tid==1 else 1,intervals=[dict(start_ns=a,end_ns=b)],
            result=dict(states_ns={'sleep':b-a},functions=[])),status='ready')
    result=sleep_requests.drive({},1,0,10,[],'numpy',{}, {'_sleep_investigation_budget':budget},deliver)
    assert calls==[1,2] and budget['remaining']==3
    assert result['top_blocker']['result']['sleep_investigation']['top_blocker']['result']['sleep_investigation']['status']=='dependency_cycle'
