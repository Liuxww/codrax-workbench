"""Bounded native frame batches preserve complete analytical outputs."""
from copy import deepcopy
import pytest
from perfsage.analysis import rules
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_batch():
    if not supports('perfsage_analyze_frames'):pytest.skip('native frame batch unavailable')


def inputs(count=5):
    rows=[]
    for i in range(count):
        states={'running':20_000_000,'runnable':3_000_000,'sleep':1_000_000}
        result=dict(states_ns=states,functions=[dict(id=1,parent_id=None,name='decode',
            start_ns=0,end_ns=20_000_000,complete=True,scheduler_coverage_complete=True,
            states_ns={'running':20_000_000})])
        observation=dict(observation_id='frame-'+str(i),thread_id=10+i,start_ns=0,end_ns=24_000_000,
            result=result,comparison={'status':'paired','state_delta_ns':{'running':10_000_000}} if i%2 else {})
        rows.append((observation,{},{}))
    return rows








