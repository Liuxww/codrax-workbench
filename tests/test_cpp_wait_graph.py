"""Native traversal replaces the existing bounded/resumable graph oracle."""
import random
from concurrent.futures import ThreadPoolExecutor
import pytest
from perfsage.analysis.decision_kernel import supports
from perfsage.fact_query_index import FactQueryIndex
from perfsage.trace_pipeline_vnext import wakeup_graph,_rank_wakeup_blockers


def test_random_graphs_keep_order_budget_resume_and_latest_semantics():
    if not supports('perfsage_wait_graph_register'):pytest.skip('wait graph kernel unavailable')
    rng=random.Random(927)
    for _ in range(20):
        raw=dict(states={str(t):[(i*1000,(i+1)*1000,rng.choice(('running','runnable','sleep','d','io')))
                                for i in range(20)] for t in range(1,7)},wakes={},thread_names={'1':'main'})
        for t in range(1,7):
            raw['wakes'][str(t)]=[]
            for i in range(12):
                low=rng.randrange(20000);high=rng.randrange(low,24001)
                raw['wakes'][str(t)].append(dict(wait_start_ns=low,timestamp_ns=high,
                    waker_tid=rng.choice((1,2,3,4,5,6,99)),source_line=rng.choice((None,i)),
                    wait_start_line=i,exited_state=rng.choice(('sleep','runnable'))))
        native=dict(raw,_fact_query_index=FactQueryIndex())
        for latest in (False,True):
            for depth,nodes in ((0,50),(3,0),(3,1),(3,8),(4,50)):
                expected=wakeup_graph(raw,1,500,19500,max_depth=depth,max_nodes=nodes,
                    latest_root_only=latest,backend='python')
                actual=wakeup_graph(native,1,500,19500,max_depth=depth,max_nodes=nodes,
                    latest_root_only=latest,backend='numpy')
                assert actual==expected
                if actual['truncated']:
                    expected=wakeup_graph(raw,1,500,19500,max_depth=depth,max_nodes=80,
                        prior=expected,latest_root_only=latest,backend='python')
                    assert wakeup_graph(native,1,500,19500,max_depth=depth,max_nodes=80,
                        prior=actual,latest_root_only=latest,backend='numpy')==expected


def test_registered_graph_is_concurrent_and_retains_shared_state_axes():
    if not supports('perfsage_wait_graph_register'):pytest.skip('wait graph kernel unavailable')
    raw=dict(states={'1':[(0,100,'sleep')],'2':[(0,100,'running')]},
        wakes={'1':[dict(wait_start_ns=0,timestamp_ns=100,waker_tid=2,source_line=3)]},thread_names={})
    index=FactQueryIndex();context=index.wait_graph(raw)
    expected=wakeup_graph(raw,1,0,100,backend='python')
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:context.query(1,0,100,8,256,None,False),range(32)))
    assert all(result==expected for result in results)


def test_late_window_keeps_old_long_wait_and_half_open_boundaries():
    if not supports('perfsage_wait_graph_register'):pytest.skip('wait graph kernel unavailable')
    wakes=[dict(wait_start_ns=i*100,timestamp_ns=i*100+50,waker_tid=2,source_line=i)
           for i in range(5000)]
    wakes += [dict(wait_start_ns=0,timestamp_ns=500000,waker_tid=3,source_line=5001),
              dict(wait_start_ns=499900,timestamp_ns=499950,waker_tid=4,source_line=5002),
              dict(wait_start_ns=499960,timestamp_ns=500000,waker_tid=5,source_line=5003)]
    raw=dict(states={},wakes={'1':wakes},thread_names={})
    native=dict(raw,_fact_query_index=FactQueryIndex())
    for latest in (False,True):
        assert wakeup_graph(native,1,499950,499960,latest_root_only=latest,backend='numpy')==\
               wakeup_graph(raw,1,499950,499960,latest_root_only=latest,backend='python')


def test_exclusive_wake_responsibility_matches_existing_rule(monkeypatch):
    if not supports('perfsage_wait_rank'):pytest.skip('wake attribution unavailable')
    from perfsage.analysis import wait_graph_kernel
    original=wait_graph_kernel.rank;rng=random.Random(648)
    for _ in range(100):
        edges=[]
        for i in range(40):
            left=rng.randrange(100);right=rng.randrange(left,151)
            edges.append(dict(waker_tid=rng.randrange(1,8),wakee_tid=rng.randrange(1,8),
                start_ns=left,end_ns=right,depth=rng.randrange(1,5),wait_state=rng.choice(('sleep','Sleep','runnable',None))))
        graph=dict(edges=edges)
        monkeypatch.setattr(wait_graph_kernel,'rank',lambda *args:None)
        expected=_rank_wakeup_blockers(graph,1,{'2':'worker'})
        monkeypatch.setattr(wait_graph_kernel,'rank',original)
        assert _rank_wakeup_blockers(graph,1,{'2':'worker'})==expected
