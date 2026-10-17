"""Counters/async markers cannot supply function cost or blocking attribution."""
from copy import deepcopy
import pytest

from perfsage.trace_markers import is_non_stack_marker
from perfsage.analysis import rules


def call(identity,name,parent=None,**fields):
    return dict(id=identity,parent_id=parent,name=name,start_ns=0,end_ns=20_000_000,
                complete=True,marker_complete=True,states_ns={'running':20_000_000},**fields)








def test_cached_sleep_marker_name_and_identity_cannot_bind_a_root():
    marker=call(1,'asyncWork',async_marker=True)
    observation=dict(observation_id='sleep',thread_id=10,start_ns=0,end_ns=20_000_000)
    result=dict(states_ns={'sleep':20_000_000},sleep_investigation=dict(
        segments=[dict(start_ns=0,end_ns=20_000_000)],top_blocker=dict(
            thread_id=20,thread_name='worker',contribution_ns=20_000_000,
            representative_segment=dict(blocked_function='print S|10|fake|42',blocked_function_id=9),
            result=dict(states_ns={'running':20_000_000},functions=[marker]))))
    hypotheses,_,_=rules.analyze_observation(observation,result)
    root=hypotheses[0]
    assert root['status']=='insufficient'
    assert root['sleep_detail']['blocked_function']=='主线程函数'
    assert root['sleep_detail']['blocked_function_id'] is None
    assert root['sleep_detail']['analysis_diagnostic']['complete_function_count']==0






