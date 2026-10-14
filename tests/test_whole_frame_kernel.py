"""Complete-output equivalence and computation-boundary behavior, not snapshots."""
from copy import deepcopy
import pickle
import random
import pytest
from perfsage.analysis import rules,frame_kernel,core,decision_kernel,kernel_wait_scope,sleep_kernel,mechanism_kernel,running_clues
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_frame():
    if not supports('perfsage_analyze_frames'):pytest.skip('whole-frame kernel unavailable')


def run(observation,result,**kwargs):
    return rules.analyze_observation(observation,dict(result=result),**kwargs)


def test_wait_diagnostic_counts_are_native_and_do_not_rescan_blocker_functions(monkeypatch):
    ms=1_000_000
    leaf=dict(states_ns={'running':50*ms},unknown_ns=0,functions=[
        dict(id=1,name='decode',start_ns=0,end_ns=50*ms,complete=True,
            scheduler_coverage_complete=True,states_ns={'running':50*ms}),
        dict(id=2,name='incomplete',start_ns=0,end_ns=ms,complete=False,states_ns={'running':0}),
        dict(id=3,name='trace_counter',marker_type='C',start_ns=0,end_ns=0,complete=True)],
        resource_context={'target_running_intervals':[dict(start_ns=0,end_ns=50*ms)]})
    root=dict(states_ns={'sleep':50*ms},functions=[],sleep_investigation={'top_blocker':dict(
        thread_id=20,thread_name='worker',contribution_ns=50*ms,result=leaf)})
    observation=dict(observation_id='counts',thread_id=10,start_ns=0,end_ns=50*ms)
    native=frame_kernel.analyze
    monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
    expected=run(observation,root)
    monkeypatch.setattr(frame_kernel,'analyze',native)
    original=rules._build_sleep_detail;seen=[]
    def project(top,blocker,classification,policy):
        assert blocker.function_counts is not None
        seen.append(blocker.function_counts)
        class Unreadable(list):
            def __iter__(self):raise AssertionError('blocker functions rescanned for diagnostic counts')
        blocked=rules.BlockerEvidence(dict(blocker.result,functions=Unreadable()),blocker.states,
            blocker.cause,blocker.function_counts)
        return original(top,blocked,classification,policy)
    monkeypatch.setattr(rules,'_build_sleep_detail',project)
    assert run(observation,root)==expected
    assert seen==[(2,1)]


def test_random_complete_outputs_equal_existing_path(monkeypatch):
    rng=random.Random(470);native=frame_kernel.analyze
    for _ in range(120):
        states=dict(zip(frame_kernel.STATES,[rng.randrange(20)*1_000_000 for _ in range(5)]))
        result=dict(states_ns=states,unknown_ns=0,functions=[dict(id=1,parent_id=None,name='work',start_ns=0,
            end_ns=100_000_000,complete=True,scheduler_coverage_complete=True,states_ns=states)],
            resource_context=dict(target_running_intervals=[dict(start_ns=0,end_ns=states['running'])]),
            kernel_wait_context=dict(blocked_reasons=[dict(caller='mutex_lock',duration_ns=states['d'])],
                io_requests=[dict(dev='8:0',ino=123,io_state_intervals=[dict(start_ns=0,end_ns=states['io'])])]))
        observation=dict(observation_id='frame',thread_id=10,start_ns=0,end_ns=100_000_000)
        if rng.randrange(2):observation['comparison']=dict(status='paired',state_delta_ns={
            name:rng.randrange(-10,20)*1_000_000 for name in states})
        before=deepcopy(result)
        actual=run(observation,result)
        monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
        expected=run(observation,result)
        monkeypatch.setattr(frame_kernel,'analyze',native)
        assert actual==expected
        assert result==before


@pytest.mark.parametrize('priorities',[
    [dict(scheduler_priority=130,duration_ns=60_000_000),dict(scheduler_priority=100,duration_ns=60_000_000)],
    [dict(scheduler_priority=None,duration_ns=80_000_000),dict(scheduler_priority=130,duration_ns=60_000_000)],
    [],
])
def test_native_priority_selection_preserves_raw_order_and_blocker_fallback(monkeypatch,priorities):
    context=dict(priority_semantics='aosp_sched_lower_number_is_higher',target_scheduler_priority=110,
        target_runnable_priority_durations=priorities)
    result=dict(states_ns={'runnable':100_000_000},functions=[],resource_context=context)
    observation=dict(observation_id='priority',thread_id=10,start_ns=0,end_ns=100_000_000)
    policy={'aosp_low_priority_threshold':120}
    old=frame_kernel.analyze
    monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
    expected=run(observation,result,policy=policy)
    waiting=dict(states_ns={'sleep':100_000_000},functions=[],resource_context=dict(
        priority_semantics='aosp_sched_lower_number_is_higher',target_scheduler_priority=100),
        sleep_investigation={'top_blocker':dict(thread_id=20,thread_name='worker',
            contribution_ns=100_000_000,result=result)})
    expected_wait=run(observation,waiting,policy=policy)
    monkeypatch.setattr(frame_kernel,'analyze',old)
    assert run(observation,result,policy=policy)==expected
    assert run(observation,waiting,policy=policy)==expected_wait


def test_complete_wait_chain_is_nonrecursive_projection(monkeypatch):
    ms=1_000_000
    leaf=dict(states_ns={'running':50*ms},functions=[dict(id=1,parent_id=None,name='decode',start_ns=0,
        end_ns=50*ms,complete=True,scheduler_coverage_complete=True,states_ns={'running':50*ms})],
        resource_context={'target_running_intervals':[dict(start_ns=0,end_ns=50*ms)]})
    middle=dict(states_ns={'sleep':50*ms},functions=[],sleep_investigation=dict(top_blocker=dict(
        thread_id=30,thread_name='worker',contribution_ns=50*ms,result=leaf)))
    root=dict(states_ns={'sleep':50*ms},functions=[],sleep_investigation=dict(top_blocker=dict(
        thread_id=20,thread_name='RenderThread',contribution_ns=50*ms,result=middle)))
    observation=dict(observation_id='frame',thread_id=10,start_ns=0,end_ns=50*ms)
    old=frame_kernel.analyze;monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
    expected=run(observation,root);monkeypatch.setattr(frame_kernel,'analyze',old)
    depth=[0];calls=[];projector=rules._project_observation
    def project(*args,**kwargs):
        depth[0]+=1;assert depth[0]==1
        try:calls.append(args[0]['thread_id']);return projector(*args,**kwargs)
        finally:depth[0]-=1
    monkeypatch.setattr(rules,'_project_observation',project)
    def unexpected(*args,**kwargs):raise AssertionError('independent numeric computation')
    for module,name in ((core,'analyze_running_scope'),(sleep_kernel,'plan'),(decision_kernel,'choose_state'),
                        (decision_kernel,'runnable_branch'),(kernel_wait_scope,'d_wait'),(rules,'_sleep_java_lock'),
                        (sleep_kernel,'priority'),(running_clues,'observe')):
        monkeypatch.setattr(module,name,unexpected)
    assert run(observation,root)==expected
    assert calls==[30,20,10]
    assert type(pickle.loads(pickle.dumps(mechanism_kernel.MechanismFacts(root)))) is dict


def test_forced_states_and_java_lock_preserve_outputs(monkeypatch):
    result=dict(states_ns={name:20_000_000 for name in frame_kernel.STATES},functions=[dict(
        name='Lock contention on monitor at X.java:20 blocking from Y.java:30',start_ns=0,end_ns=20_000_000)],
        sleep_investigation={'segments':[dict(start_ns=0,end_ns=20_000_000)]})
    observation=dict(thread_id=10,start_ns=0,end_ns=100_000_000,observation_id='frame')
    native=frame_kernel.analyze
    for state in frame_kernel.STATES:
        actual=run(observation,result,selected_state=state)
        monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
        expected=run(observation,result,selected_state=state)
        monkeypatch.setattr(frame_kernel,'analyze',native)
        assert actual==expected


def test_joint_frame_components_use_the_same_batch(monkeypatch):
    ms=1_000_000;observation=dict(thread_id=10,start_ns=0,end_ns=100*ms,observation_id='frame',
        comparison={'status':'paired','state_delta_ns':{'runnable':30*ms}})
    result=dict(states_ns={'runnable':60*ms,'d':20*ms,'io':20*ms},frame_thread_facts=[
        dict(thread_id=10,states_ns={'runnable':20*ms,'d':20*ms},resource_context={},
            kernel_wait_context={'blocked_reasons':[dict(caller='mutex_lock',duration_ns=20*ms)]}),
        dict(thread_id=20,states_ns={'runnable':40*ms,'io':20*ms},resource_context={},
            kernel_wait_context={'io_requests':[dict(dev='8:0',ino=123,io_state_intervals=[dict(start_ns=0,end_ns=20*ms)])]})])
    old=frame_kernel.analyze;monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
    expected={state:run(observation,result,selected_state=state) for state in ('runnable','d','io')}
    monkeypatch.setattr(frame_kernel,'analyze',old)
    def unexpected(*args,**kwargs):raise AssertionError('component performed an independent kernel call')
    for module,name in ((decision_kernel,'runnable_branch'),(kernel_wait_scope,'d_wait'),(decision_kernel,'allocate_io')):
        monkeypatch.setattr(module,name,unexpected)
    for state in expected:assert run(observation,result,selected_state=state)==expected[state]


def test_one_computation_call_returns_gc_network_and_primary(monkeypatch):
    calls=[];original=frame_kernel._bound
    def bound(library,name,signature):
        function=original(library,name,signature)
        if name!='perfsage_analyze_frames':return function
        def call(*args):calls.append(name);return function(*args)
        return call
    monkeypatch.setattr(frame_kernel,'_bound',bound)
    def unexpected(*args,**kwargs):raise AssertionError('separate mechanism investigation')
    monkeypatch.setattr(mechanism_kernel,'execute',unexpected)
    observation=dict(observation_id='frame',thread_id=10,start_ns=0,end_ns=100_000_000)
    result=dict(states_ns={'sleep':100_000_000},functions=[dict(id=1,name='getaddrinfo',complete=True,
        start_ns=0,end_ns=30_000_000,states_ns={'sleep':30_000_000},
        network_state_intervals=[dict(start_ns=0,end_ns=30_000_000)]),
        dict(name='GC: Wait For Completion Alloc',start_ns=30_000_000,end_ns=80_000_000,
             state_intervals_ns={'sleep':[(30_000_000,80_000_000)]})])
    prepared=mechanism_kernel.MechanismFacts(result)
    output=run(observation,prepared)
    from perfsage.analysis import gc,network
    assert network.network_analysis(observation,prepared)[0]
    assert gc.gc_explanations(dict(observation,result=prepared))[0]
    assert calls==['perfsage_analyze_frames'] and output[0][1]['mechanism']=='network_dns'


def test_supply_short_circuit_never_reads_unused_function_outputs(monkeypatch):
    observation=dict(thread_id=10,start_ns=0,end_ns=100_000_000,observation_id='frame')
    result=dict(states_ns={'running':100_000_000},functions=[],resource_context=dict(
        target_running_intervals=[dict(start_ns=0,end_ns=100_000_000,cpu=0)],
        cpu_frequency_intervals=[dict(start_ns=0,end_ns=100_000_000,cpu=0,frequency=100)],
        max_observed_cpu_frequency=1000))
    original=frame_kernel.analyze;monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
    expected=run(observation,result,policy={'supply_threshold_ms':20});monkeypatch.setattr(frame_kernel,'analyze',original)
    assert expected[0][0]['mechanism']=='cpu_supply'
    for _ in range(100):assert run(observation,result,policy={'supply_threshold_ms':20})==expected


def test_excluded_scope_keeps_diagnostics_without_a_second_computation(monkeypatch):
    observation=dict(thread_id=10,start_ns=0,end_ns=100_000_000,observation_id='frame')
    result=dict(states_ns={'sleep':100_000_000},functions=[dict(id=1,name='getaddrinfo',
        start_ns=0,end_ns=100_000_000,complete=False)])
    original=frame_kernel.analyze;monkeypatch.setattr(frame_kernel,'analyze',lambda *args:None)
    expected=run(observation,result,constraints={'allowed_thread_ids':[99]})
    monkeypatch.setattr(frame_kernel,'analyze',original)
    def unexpected(*args,**kwargs):raise AssertionError('guarded diagnostic left the frame computation')
    monkeypatch.setattr(mechanism_kernel,'execute',unexpected)
    actual=run(observation,result,constraints={'allowed_thread_ids':[99]})
    assert actual==expected and actual[0][0]['network_diagnostics']
