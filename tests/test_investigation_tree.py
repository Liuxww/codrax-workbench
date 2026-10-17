"""Native dependency traversal preserves the public investigation contract."""
from copy import deepcopy
import pytest
from perfsage.analysis import explanations
from perfsage.analysis.decision_kernel import supports

MS = 1_000_000


@pytest.fixture(autouse=True)
def native_required():
    if not supports('perfsage_analyze_investigations'):
        pytest.skip('investigation tree kernel not installed')


def finding():
    worker = dict(start_time_us=0, end_time_us=100_000,
                  states_ns={'running': 100*MS})
    row = dict(family='task', id='task', evidence_refs=['trace:1'],
               relationship=dict(kind='await_result', waiting_thread_id=10,
                                 identity='task', intervals=[dict(start_ns=0, end_ns=100*MS)]),
               submitted_ns=0, ready_ns=10*MS, start_ns=20*MS, end_ns=90*MS,
               worker_tid=20, worker_results=[worker], worker_states=[])
    return dict(thread_id=10, start_ns=0, end_ns=100*MS,
                result=dict(scenario_evidence={'records': [row]}))




















def shared_worker_finding():
    current=finding()
    worker=current['result']['scenario_evidence']['records'][0]['worker_results'][0]
    worker['functions']=[dict(name='sqlite3_step',start_ns=0,end_ns=100*MS,
        state_intervals_ns={'running':[(0,100*MS)]})]
    current['result']['sleep_investigation']=dict(blocker_ranking=[
        dict(thread_id=20,contribution_ns=50*MS,result=worker)])
    return current








