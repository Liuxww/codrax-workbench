"""Public investigation-module checks, not retired Python-solver oracles."""
from copy import deepcopy
import pytest
from perfsage.analysis import rules
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def kernel():
    assert supports('perfsage_analyze_frames'),'build the investigation module'


def frame(identity,amount,name='work',tid=10):
    return dict(observation_id=identity,thread_id=tid,start_ns=0,end_ns=amount,
        result=dict(states_ns={'running':amount},unknown_ns=0,functions=[dict(id=1,parent_id=None,
            name=name,start_ns=0,end_ns=amount,complete=True,scheduler_coverage_complete=True,
            marker_complete=True,states_ns={'running':amount})],resource_context=dict(
                target_running_intervals=[dict(start_ns=0,end_ns=amount)])))


def test_native_decision_keeps_main_function_without_python_state_solver():
    observation=frame('target',50_000_000);before=deepcopy(observation)
    result=rules.analyze_observation(observation,observation)
    assert result[0][0]['status']=='supported'
    assert result[0][0]['function']=='work'
    assert result[0][0]['function_detail']['exclusive_running_ns']==50_000_000
    assert observation==before
    assert not any(hasattr(rules,name) for name in ('_analyze_state','_analyze_running','_analyze_sleep',
        '_analyze_runnable','_analyze_d','_analyze_io','_rank_running_functions','_select_running_function'))






@pytest.mark.parametrize('state',['runnable','d','io'])
def test_nonrunning_branches_have_native_verdicts(state):
    result=dict(states_ns={state:50_000_000},functions=[],resource_context={},kernel_wait_context={})
    if state=='d':result['kernel_wait_context']['blocked_reasons']=[dict(caller='mutex_lock',duration_ns=50_000_000)]
    if state=='io':result['kernel_wait_context']['io_requests']=[dict(dev='8:0',ino=1,
        io_state_intervals=[dict(start_ns=0,end_ns=50_000_000)])]
    observation=dict(observation_id=state,thread_id=10,start_ns=0,end_ns=50_000_000)
    hypothesis=rules.analyze_observation(observation,dict(result=result))[0][0]
    assert hypothesis['status']=='supported'
    assert hypothesis['mechanism']=={'runnable':'cpu_scheduling_delay','d':'lock_contention','io':'io_blocking'}[state]


def test_unencodable_scope_returns_gap_not_python_root():
    observation=frame('wide',2**53+1)
    hypothesis=rules.analyze_observation(observation,observation)[0][0]
    assert hypothesis['native_investigation_status']=='unsupported_scope'
    assert hypothesis['status']=='insufficient'
