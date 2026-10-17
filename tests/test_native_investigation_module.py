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
