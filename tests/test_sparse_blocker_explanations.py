from copy import deepcopy

import pytest

from perfsage.analysis.explanations import investigate, append_explanations, mark_explanations


MS=1_000_000


def finding(functions=None):
    facts=dict(states_ns={'running':80*MS},functions=functions or [],
               resource_context={},unknown_ns=0)
    return dict(observation_id='frame',metric_kind='jank',side='target',count=1,thread_id=10,
        start_ns=0,end_ns=80*MS,scope={'platform':'aosp'},
        result=dict(states_ns={'sleep':80*MS},functions=[],sleep_investigation=dict(
            segments=[dict(start_ns=0,end_ns=80*MS)],top_blocker=dict(thread_id=20,
                thread_name='worker',contribution_ns=80*MS,intervals=[(0,80*MS)],
                representative_segment={'blocked_function':'draw'},result=facts))))


def function(name='specialWork',duration=40_000,**fields):
    return dict(id=1,thread_id=20,name=name,start_ns=0,end_ns=duration,
                complete=True,states_ns={'running':duration},**fields)


















