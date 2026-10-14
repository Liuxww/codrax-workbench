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


def test_gc_result_reuse_is_independent_of_network_policy(monkeypatch):
    from test_gc_analysis import _finding
    finding=_finding();finding['result']=mechanism_kernel.MechanismFacts(finding['result'])
    execute=mechanism_kernel.execute;calls=[]
    def invoke(packet):calls.append(packet);return execute(packet)
    monkeypatch.setattr(mechanism_kernel,'execute',invoke)
    expected=gc._gc_explanations_oracle(finding)
    assert mechanism_kernel.analyze(finding,finding['result'],{'network_min_duration_ms':20},component='gc')==expected
    assert gc.gc_explanations(finding)==expected
    assert len(calls)==1
    network.network_analysis(finding,finding['result'],{'network_min_duration_ms':30})
    assert len(calls)==2  # Network policy remains an independent computation.
    assert gc.gc_explanations(finding)==expected and len(calls)==2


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


def test_sparse_network_packet_preserves_original_identities_and_facts(monkeypatch):
    finding=dict(thread_id=10,start_ns=0,end_ns=100_000_000)
    ordinary=[dict(id=i,name='measure',start_ns=0,end_ns=10) for i in range(100)]
    relevant=[dict(id=501,name='getaddrinfo',thread_id=10,start_ns=0,end_ns=20_000_000,
                   complete=True,states_ns={'sleep':20_000_000}),
              dict(id=777,cookie=88,name='HttpRequest_88',async_marker=True),
              dict(id=888,name='SSL_connect',thread_id=20,complete=True)]
    result=dict(functions=ordinary+relevant+deepcopy(ordinary))
    before=deepcopy(result);calls=[];classify=network.network_function_kind
    def counted(name):
        calls.append(name)
        return classify(name)
    monkeypatch.setattr(network,'network_function_kind',counted)
    packet=mechanism_kernel.prepare(finding,result,with_gc=False)
    assert packet is not None
    assert packet.functions==relevant
    assert packet.scope.network_functions_count==3
    assert calls==['measure','getaddrinfo','HttpRequest_88','SSL_connect']
    actual=mechanism_kernel.execute(packet)
    assert actual[1]==network._network_analysis_oracle(finding,result)
    assert result==before


def test_gc_classification_is_reused_across_main_and_worker(monkeypatch):
    calls=[]
    class CountedPattern:
        def __init__(self,pattern):self.pattern=pattern
        def search(self,name):
            calls.append(name)
            return self.pattern.search(name)
    for name in ('GC_COMPLETION_WAIT','GC_COLLECTION','GC_PHASE'):
        monkeypatch.setattr(gc,name,CountedPattern(getattr(gc,name)))
    row=dict(name='GC: Wait For Completion Alloc',start_ns=0,end_ns=80,
             state_intervals_ns={'sleep':[(0,80)]})
    result=dict(functions=[deepcopy(row) for _ in range(100)],
                causal_dependency_functions=[dict(thread_id=20,contribution_ns=50,
                    functions=[deepcopy(row) for _ in range(100)])])
    finding=dict(thread_id=10,start_ns=0,end_ns=100)
    packet=mechanism_kernel.prepare(finding,result,with_network=False)
    assert packet is not None and len(packet.gc_metadata)==200
    assert calls==['GC: Wait For Completion Alloc']
    actual=mechanism_kernel.execute(packet)
    assert actual[0]==gc._gc_explanations_oracle(dict(finding,result=result))
