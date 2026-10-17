"""Numerical reuse is local; policies, deltas and mutable callers stay independent."""
from copy import deepcopy
import pickle
import pytest
from perfsage.analysis.decision_kernel import supports


def fact():
    return dict(functions=[dict(id=0,parent_id=None,name='parent',thread_id=1,start_ns=0,end_ns=10000000,
        complete=True,states_ns={'running':10000000}),
        dict(id=1,parent_id=0,name='work',thread_id=1,start_ns=1000000,end_ns=9000000,
            complete=True,states_ns={'running':8000000})],
        resource_context={'target_running_intervals':[dict(thread_id=1,start_ns=0,end_ns=10000000)]})










