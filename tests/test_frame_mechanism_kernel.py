import random
from copy import deepcopy
import pickle
import pytest
from perfsage.analysis import gc,network,mechanism_kernel
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_kernel():
    if not supports('perfsage_analyze_frame_mechanisms'):pytest.skip('mechanism kernel unavailable')


def test_gc_complete_outputs_match_oracle_randomly():
    rng=random.Random(465)
    for _ in range(150):
        functions=[]
        for i in range(12):
            a=rng.randrange(1000);b=rng.randrange(a+1,1101)
            function=dict(name=rng.choice(('GC: Wait For Completion Alloc','Alloc young concurrent copying GC',
                'Concurrent other work','ProcessMarkStack')),start_ns=a,end_ns=b,complete=rng.choice((True,True,False)))
            if rng.randrange(2):function['state_intervals_ns']={'sleep':[(a,b)],'running':[(a,b)]}
            functions.append(function)
        worker=dict(thread_id=20,contribution_ns=rng.randrange(1000),functions=[
            dict(name='Alloc young concurrent copying GC',start_ns=0,end_ns=1100),
            *[dict(name='ProcessMarkStack',start_ns=i*100,end_ns=i*100+90,states_ns={'running':rng.randrange(200)}) for i in range(5)]])
        finding=dict(thread_id=10,start_ns=0,end_ns=1000,result=dict(functions=functions,
            causal_dependency_functions=[worker],resource_context={'target_running_intervals':[dict(start_ns=0,end_ns=800)]},
            sleep_investigation={'segments':[dict(start_ns=0,end_ns=900,blocked_function='GC: Wait For Completion Alloc')]}))
        before=deepcopy(finding)
        prepared=mechanism_kernel.prepare(finding,finding['result'],with_network=False)
        actual=mechanism_kernel.execute(prepared)
        assert actual is not None and actual[0]==gc._gc_explanations_oracle(finding)
        assert finding==before


def test_network_complete_outputs_match_oracle_randomly():
    rng=random.Random(481);ms=1_000_000
    for _ in range(150):
        functions=[]
        for i in range(12):
            a=rng.randrange(90)*ms;b=a+rng.randrange(1,30)*ms
            function=dict(id=i,name=rng.choice(('getaddrinfo','SSL_connect','tcp_recvmsg','HttpExec::RequestCallback','work')),
                start_ns=a,end_ns=b,complete=rng.choice((True,True,False)),marker_complete=rng.choice((True,True,False)),
                states_ns={'sleep':rng.randrange(30)*ms,'running':rng.randrange(30)*ms},thread_id=rng.choice((10,10,20)))
            if rng.randrange(2):function['network_state_intervals']=[dict(start_ns=a,end_ns=b)]
            functions.append(function)
        requests=[]
        for i in range(4):
            a=rng.randrange(30)*ms;b=rng.randrange(31,100)*ms
            requests.append(dict(request_id=i,thread_id=rng.choice((10,20)),start_ns=0,end_ns=100*ms,
                timing_kind='phase_intervals_ns',phases=[dict(mechanism=rng.choice(mechanism_kernel.NETWORK_NAMES),start_ns=a,end_ns=b)],
                relationship=dict(kind=rng.choice(('synchronous_call','await_result','unlinked')),
                    waiting_thread_id=rng.choice((10,20)),intervals=[dict(start_ns=0,end_ns=90*ms)])))
        finding=dict(thread_id=10,start_ns=0,end_ns=100*ms)
        result=dict(functions=functions,network_requests=requests)
        prepared=mechanism_kernel.prepare(finding,result,with_gc=False)
        actual=mechanism_kernel.execute(prepared)
        assert actual is not None and actual[1]==network._network_analysis_oracle(finding,result)


def test_gc_and_network_share_one_call_within_invocation(monkeypatch):
    calls=[];original=mechanism_kernel.execute
    def counted(packet):calls.append(True);return original(packet)
    monkeypatch.setattr(mechanism_kernel,'execute',counted)
    finding=dict(thread_id=10,start_ns=0,end_ns=100_000_000)
    result=mechanism_kernel.MechanismFacts(dict(functions=[dict(name='GC: Wait For Completion Alloc',
        start_ns=0,end_ns=90_000_000,state_intervals_ns={'sleep':[(0,80_000_000)]})]))
    left=network.network_analysis(finding,result)
    right=gc.gc_explanations(dict(finding,result=result))
    assert len(calls)==1 and right[0][0]['impact_duration_ms']==80
    restored=pickle.loads(pickle.dumps(result))
    assert type(restored) is dict and restored==result
    assert left==([],[])


def test_large_integer_scope_retains_original_path():
    start=10**18;finding=dict(thread_id=10,start_ns=start,end_ns=start+100_000_000,
        result=dict(functions=[dict(name='GC: Wait For Completion Alloc',start_ns=start,end_ns=start+90_000_000,
                                  state_intervals_ns={'sleep':[(start,start+80_000_000)]})]))
    assert mechanism_kernel.prepare(finding,finding['result']) is None
    assert gc.gc_explanations(finding)==gc._gc_explanations_oracle(finding)
