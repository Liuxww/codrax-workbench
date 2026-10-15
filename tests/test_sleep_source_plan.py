import random
from copy import deepcopy
import pytest
from perfsage.analysis.decision_kernel import supports
from perfsage.analysis import sleep_source
from perfsage.trace_pipeline_vnext import query_snapshot
from sleep_aggregation_reference import _aggregate_sleep_segments


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_sleep_source_plan'):pytest.skip('native source planner unavailable')


def test_retired_python_controller_module_is_not_importable():
    import importlib.util
    assert importlib.util.find_spec('perfsage.analysis.sleep_requests') is None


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
        actual=sleep_source.aggregate(segments)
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
    from test_upstream_sleep_investigation import raw_chain
    error=RuntimeError('cancelled')
    def deliver(*args):raise error
    with pytest.raises(RuntimeError,match='cancelled'):
        sleep_source.drive(raw_chain(),10,0,50_000_000,[],'numpy',{}, {},deliver,query_snapshot)


def test_controller_owns_shared_budget_and_cycle_guard():
    from test_upstream_sleep_investigation import raw_chain
    from perfsage.trace_pipeline_vnext import _project_sleep_facts
    calls=[];budget={'remaining':5}
    raw=raw_chain();raw['wakes']['20'][0]['waker_tid']=10
    def deliver(raw,tid,a,b,functions,backend,operators,query):
        calls.append(tid)
        return _project_sleep_facts(raw,tid,a,b,functions,backend,operators,query)
    result=sleep_source.drive(raw,10,0,50_000_000,raw['functions']['10'],'numpy',{}, {'_sleep_investigation_budget':budget},deliver,query_snapshot)
    assert calls==[10,20] and budget['remaining']==3
    assert result['top_blocker']['result']['sleep_investigation']['top_blocker']['result']['sleep_investigation']['status']=='dependency_cycle'


def test_source_chain_queries_all_upstream_intervals_once(monkeypatch):
    from test_upstream_sleep_investigation import raw_chain
    from perfsage import trace_pipeline_vnext as pipeline
    from perfsage.analysis import sleep_source
    raw=raw_chain();before=deepcopy(raw);queries=[];plans=[]
    original=pipeline.query_snapshot;bound=sleep_source._bound
    def query(raw,requests,backend,**kwargs):
        queries.append([(row['thread_id'],row['_attributed_interval_ns']) for row in requests])
        return original(raw,requests,backend,**kwargs)
    def binding(library,name,args):
        function=bound(library,name,args)
        if name!='perfsage_sleep_source_execute':return function
        def call(*values):
            plans.append(True);return function(*values)
        return call
    monkeypatch.setattr(pipeline,'query_snapshot',query)
    monkeypatch.setattr(sleep_source,'_bound',binding)
    actual=sleep_source.drive(raw,10,0,50_000_000,raw['functions']['10'],'numpy',{}, {},pipeline._project_sleep_facts,pipeline.query_snapshot)
    assert plans==[True]
    assert queries==[[(20,(0,50_000_000)),(30,(0,50_000_000))]]
    expected=pipeline._sleep_investigations(raw,10,0,50_000_000,raw['functions']['10'],'python',{}, {})
    assert actual==expected and raw==before


@pytest.mark.parametrize('states,profile,dominant',[
    ([(0,25_000_000,'running'),(25_000_000,50_000_000,'runnable')],'running','running'),
    ([(0,1_000_000,'sleep'),(1_000_000,50_000_000,'running')],'all','running'),
    ([(0,50_000_000,'io')],'io','io'),
])
def test_native_fact_plan_owns_profile_and_stable_dominant_state(states,profile,dominant):
    from test_upstream_sleep_investigation import raw_chain
    from perfsage import trace_pipeline_vnext as pipeline
    raw=raw_chain();raw['states']['20']=[[a,b,state,1,2,0] for a,b,state in states]
    raw['wakes'].pop('20')
    delivered=[]
    def query(raw,requests,backend,**kwargs):
        delivered.extend(requests)
        return pipeline.query_snapshot(raw,requests,backend,**kwargs)
    actual=sleep_source.drive(raw,10,0,50_000_000,raw['functions']['10'],'numpy',{}, {},pipeline._project_sleep_facts,query)
    expected=pipeline._sleep_investigations(raw,10,0,50_000_000,raw['functions']['10'],'python',{}, {})
    assert actual==expected
    assert delivered[0]['investigation_profile']==profile
    assert actual['top_blocker']['dominant_state']==dominant


@pytest.mark.parametrize('scopes',[[(0,50_000_000)],[(0,10_000_000),(30_000_000,50_000_000)],
                                 [(0,30_000_000),(20_000_000,50_000_000)]])
def test_source_plan_preserves_short_sleep_lines_and_disjoint_or_repeated_coverage(scopes):
    from test_upstream_sleep_investigation import raw_chain
    from perfsage.trace_pipeline_vnext import _sleep_investigations
    raw=raw_chain();raw['states']['10']=[[0,20_000_000,'sleep',1,2,0],
        [20_000_000,20_050_000,'sleep',2,3,0],[20_050_000,50_000_000,'sleep',3,4,0]]
    before=deepcopy(raw);query=dict(_sleep_scope_intervals=scopes)
    expected=_sleep_investigations(raw,10,0,50_000_000,raw['functions']['10'],'python',{},query)
    actual=_sleep_investigations(raw,10,0,50_000_000,raw['functions']['10'],'numpy',{},query)
    assert actual==expected and raw==before


@pytest.mark.parametrize('backend',['python','numpy'])
def test_zero_duration_state_keeps_original_validation(backend):
    from test_upstream_sleep_investigation import raw_chain
    from perfsage.trace_pipeline_vnext import _sleep_investigations
    raw=raw_chain();raw['states']['10'].insert(0,[0,0,'sleep',0,0,0])
    with pytest.raises(ValueError,match='positive duration'):
        _sleep_investigations(raw,10,0,50_000_000,raw['functions']['10'],backend,{}, {})


def test_fact_failure_releases_native_plan_before_delivery_and_preserves_budget(monkeypatch):
    from test_upstream_sleep_investigation import raw_chain
    from perfsage import trace_pipeline_vnext as pipeline
    from perfsage.analysis import sleep_source
    releases=[];bound=sleep_source._bound;budget={'remaining':8}
    def binding(library,name,args):
        function=bound(library,name,args)
        if name!='perfsage_sleep_source_plan_free':return function
        def free(handle):
            releases.append(True);return function(handle)
        return free
    def fail(*args,**kwargs):
        assert releases==[True]
        raise RuntimeError('cancelled while delivering facts')
    monkeypatch.setattr(sleep_source,'_bound',binding)
    monkeypatch.setattr(pipeline,'query_snapshot',fail)
    raw=raw_chain()
    with pytest.raises(RuntimeError,match='cancelled while delivering facts'):
        sleep_source.drive(raw,10,0,50_000_000,raw['functions']['10'],'numpy',{},
                             {'_sleep_investigation_budget':budget},pipeline._project_sleep_facts,pipeline.query_snapshot)
    assert releases==[True] and budget['remaining']==8


def test_wrong_fact_batch_length_cannot_publish_partial_chain():
    from test_upstream_sleep_investigation import raw_chain
    raw=raw_chain();budget={'remaining':8}
    def forbidden(*args):pytest.fail('partial facts must not reach projection')
    with pytest.raises(RuntimeError,match='wrong result count'):
        sleep_source.drive(raw,10,0,50_000_000,raw['functions']['10'],'numpy',{},
            {'_sleep_investigation_budget':budget},forbidden,lambda *args,**kwargs:[])
    assert budget['remaining']==8


def test_shared_graph_registers_sleep_source_once_under_concurrent_requests(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from test_upstream_sleep_investigation import raw_chain
    from perfsage.fact_query_index import FactQueryIndex
    from perfsage.analysis import sleep_source
    raw=raw_chain();graph=FactQueryIndex().wait_graph(raw);calls=[];bound=sleep_source._bound
    def binding(library,name,args):
        function=bound(library,name,args)
        if name!='perfsage_sleep_source_create':return function
        def create(*values):
            calls.append(True);return function(*values)
        return create
    monkeypatch.setattr(sleep_source,'_bound',binding)
    with ThreadPoolExecutor(max_workers=4) as pool:
        handles=list(pool.map(lambda _:sleep_source._registered(graph,raw),range(16)))
    assert calls==[True] and len({handle.value for handle in handles})==1


def test_cpp_delivered_facts_do_not_reenter_python_numeric_query(monkeypatch):
    from test_upstream_sleep_investigation import raw_chain
    from perfsage import trace_pipeline_vnext as pipeline
    def forbidden(*args,**kwargs):
        pytest.fail('delivered C++ facts must not be measured again')
    monkeypatch.setattr(pipeline,'_measure_source_queries',forbidden)
    raw=raw_chain()
    result=sleep_source.drive(raw,10,0,50_000_000,raw['functions']['10'],'numpy',{}, {},
        pipeline._project_sleep_facts,pipeline.query_snapshot)
    assert result['top_blocker']['thread_id']==20
    assert result['top_blocker']['result']['sleep_investigation']['top_blocker']['thread_id']==30
