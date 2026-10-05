from copy import deepcopy
from perfsage.vnext.behavior_patterns import extract,retrieve


def finding(identity,wrapper=False):
    nodes=[dict(thread_id=10,thread_name='UI',states_ns={'sleep':20}),
           dict(thread_id=20,thread_name='arbitrary-service',states_ns={'running':20})]
    edges=[dict(wakee_tid=10,waker_tid=20,start_ns=0,end_ns=20,depth=1,
        relation='observed_wakeup_source',wait_state='sleep',source_lines=[1,2])]
    if wrapper:
        nodes.append(dict(thread_id=30,thread_name='wrapper',states_ns={'sleep':20}))
        edges[0]['waker_tid']=30
        edges.append(dict(edges[0],wakee_tid=30,waker_tid=20,depth=2,source_lines=[3,4]))
    return dict(observation_id=identity,source_id=identity,thread_id=10,
        scope={'platform':'aosp','application':'app'},result={'wakeup_source_graph':dict(nodes=nodes,edges=edges)})


def test_rename_and_sleep_wrapper_retrieve_without_claiming_same_cause():
    a,b=finding('a'),finding('b',wrapper=True)
    b['result']['wakeup_source_graph']['nodes'][1]['thread_name']='renamed-handler'
    before=deepcopy(b)
    assert extract(a)[0]['structure_key']==extract(b)[0]['structure_key']
    result=retrieve([a,b])
    assert result['candidates'][0]['judgment']=='requires_mechanism_revalidation'
    assert result['candidates'][0]['confirmed_impact'] is None and b==before
    assert len(result['patterns'][1]['edges'])==2


def test_same_name_different_relation_and_missing_edges_do_not_match():
    a,b=finding('a'),finding('b')
    b['result']['wakeup_source_graph']['edges'][0]['relation']='nearby_thread'
    assert not retrieve([a,b])['candidates']
    b=finding('b');b['result']['wakeup_source_graph']['truncated']=True
    result=retrieve([a,b])
    assert len(result['patterns'])==2 and not result['candidates']
    assert result['patterns'][1]['coverage']=='partial_observed_graph'


def test_worker_state_change_and_candidate_budget_are_explicit():
    a,b=finding('a'),finding('b')
    b['result']['wakeup_source_graph']['nodes'][1]['states_ns']={'runnable':20}
    assert extract(a)[0]['structure_key']!=extract(b)[0]['structure_key']
    result=retrieve([finding(str(i)) for i in range(4)],max_candidates=2)
    assert len(result['candidates'])==2 and result['omitted_candidates']==4


def test_existing_query_port_supplies_all_sleep_segments():
    import runpy
    from pathlib import Path
    from perfsage.trace_pipeline_vnext import query_snapshot
    row,facts=runpy.run_path(str(Path(__file__).with_name('test_startup_wait_analysis.py')))['fixture']()
    raw=facts['_trace_snapshot']
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20000,
        investigation_profile='all',include_frame_trace=True,include_trace_window=False)],'python')[0]
    patterns=extract(dict(observation_id='real-port',source_id='synthetic',thread_id=10,
        scope={'platform':'aosp','application':'app'},result=result))
    assert patterns and patterns[0]['paths'][0]['thread_ids']==[10,20]
    assert patterns[0]['relationship']=='observed_wakeup_source' and not patterns[0]['causal_claim']
