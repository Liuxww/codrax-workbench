"""Shared native owner dependencies, recursively reused by all scope types."""
from copy import deepcopy
import pytest
from perfsage.analysis.explanations import investigate
from test_deterministic_explanations import fixture
from test_public_lifecycle import call

MS=1_000_000


def raw_lock():
    _,_,raw=fixture('Lock contention on InternTable lock (owner tid: 20)','sleep')
    raw.update(thread_process_ids={'10':100,'20':100,'30':100,'100':100},
        thread_lifecycles={str(t):[dict(start_ns=0,end_ns=None,incarnation=1)] for t in (10,20,30,100)},
        first_ns=0,last_ns=20*MS,binder_events=[])
    raw['functions']['20']=[dict(id=0,parent_id=None,name='sqlite3_step',start_ns=0,end_ns=20*MS,source_lines=[3,4])]
    raw['states']['20']=[[0,20*MS,'running',3,4,1]]
    raw['wakes']={'10':[dict(wait_start_ns=0,timestamp_ns=20*MS,waker_tid=20,exited_state='sleep',source_line=5)]}
    return raw






















