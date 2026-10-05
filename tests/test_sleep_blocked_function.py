from copy import deepcopy
from perfsage.trace_pipeline_vnext import _blocked_leaf,query_snapshot
from perfsage.analysis.rules import analyze_observation
from perfsage.analysis.results import _hypothesis_title
from test_fact_query_contracts import facts


def test_parent_with_children_outside_sleep_is_current_leaf():
    functions=[dict(id=1,parent_id=None,name='doFrame',start_ns=0,end_ns=1000),
               dict(id=2,parent_id=1,name='postAndWait',start_ns=100,end_ns=900),
               dict(id=3,parent_id=2,name='prepare',start_ns=100,end_ns=200),
               dict(id=4,parent_id=2,name='cleanup',start_ns=800,end_ns=900)]
    assert _blocked_leaf(functions,200,800)['name']=='postAndWait'
    assert _blocked_leaf(functions,150,190)['name']=='prepare'


def test_blocked_function_uses_exclusive_sleep_overlap_not_parent_lifetime():
    functions=[dict(id=1,parent_id=None,name='doFrame',start_ns=0,end_ns=1000),
               dict(id=2,parent_id=1,name='waitForService',start_ns=100,end_ns=900)]
    assert _blocked_leaf(functions,0,1000)['name']=='waitForService'
    assert _blocked_leaf(functions,1000,1100) is None


def test_async_marker_is_not_a_blocked_call_or_a_child_call():
    functions=[dict(id=1,parent_id=None,name='postAndWait',start_ns=0,end_ns=1000),
               dict(id=2,parent_id=1,name='frame counter',marker_type='C',start_ns=0,end_ns=1000)]
    assert _blocked_leaf(functions,0,1000)['name']=='postAndWait'


def test_sleep_function_survives_query_aggregation_and_shared_conclusion():
    raw=deepcopy(facts())
    raw.update(states={'10':[[0,1000000,'running',1,2,0],[1000000,60000000,'sleep',2,3,0]],
                       '20':[[0,60000000,'running',3,4,0]]},
        functions={'10':[
            dict(id=0,parent_id=None,name='Choreographer#doFrame',start_ns=0,end_ns=60000000),
            dict(id=1,parent_id=0,name='postAndWait',start_ns=0,end_ns=60000000),
            dict(id=2,parent_id=1,name='prepare',start_ns=0,end_ns=1000000)],
            '20':[]},
        wakes={'10':[dict(wait_start_ns=1000000,timestamp_ns=60000000,waker_tid=20,exited_state='sleep')]},
        last_ns=60000000)
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=60000,
        investigation_profile='sleep')],'python')[0]
    segment=result['sleep_investigation']['top_blocker']['representative_segment']
    assert segment['blocked_function']=='postAndWait'
    assert segment['blocked_function_id']==1
    observation=dict(observation_id='sleep',thread_id=10,start_ns=0,end_ns=60000000,
        comparison=dict(status='single_dataset'),result=result)
    hypotheses,_,_=analyze_observation(observation,observation)
    detail=hypotheses[0]['sleep_detail']
    assert detail['blocked_function']=='postAndWait' and detail['blocked_function_id']==1
    assert _hypothesis_title(hypotheses[0]).startswith('postAndWait被')
