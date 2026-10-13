"""Batch clipping, coverage reuse and bounded frontier continuation contracts."""
from copy import deepcopy

import pytest

from perfsage import trace_pipeline_vnext as pipeline
from perfsage.fact_query import WakeupGraphRequest


def test_function_plan_preserves_original_indices_and_positive_intersections():
    functions=[dict(start_ns=0,end_ns=100),dict(start_ns=30,end_ns=30),
               dict(start_ns=20,end_ns=40),dict(start_ns=80,end_ns=90)]
    original=deepcopy(functions)
    batch=pipeline._plan_function_windows(functions,[(10,25),(40,80)],'numpy')
    assert batch.keys==[(0,0),(0,2),(1,0)]
    assert batch.windows==[(10,25),(20,25),(40,80)]
    assert set(batch.selected[0])=={0,2} and set(batch.selected[1])=={0}
    assert functions==original


def test_competitor_plan_preserves_profile_gates_and_runnable_owners():
    queries=[{},dict(analysis_depth='shallow'),dict(investigation_profile='running'),
             dict(investigation_profile='runnable')]
    windows=[(0,10),(10,20),(20,30),(30,40)]
    items=[(index,*window) for index,window in enumerate(windows)]
    plan=pipeline._plan_competitor_windows(queries,items,windows,
        [(5,35,'runnable'),(35,40,'sleep')])
    assert plan.locals==[0,3] and plan.windows==[(0,10),(30,40)]
    assert plan.runnable_windows==[(5,10),(30,35)] and plan.runnable_owners==[0,3]


def test_competitors_reuse_one_operator_and_preserve_priority_at_window_end():
    windows=[(0,10),(30,40)]
    plan=pipeline._plan_competitor_windows([{},{}],[(0,0,10),(1,30,40)],windows,
                                         [(5,35,'runnable')])
    raw=dict(states={'10':[],'20':[]},thread_names={'20':'worker'},
             priorities={'20':[(0,120),(10,125),(40,130)]})
    operators=[]
    calls=[]

    class Operator:
        def query(self,intervals,backend):
            calls.append((intervals,backend))
            return [[right-left,0,0,0,0,0] for left,right in intervals]

    def factory(tid):
        operators.append(tid)
        return Operator()

    competing,runnable=pipeline._measure_competitors(raw,'10',plan,windows,'numpy',factory)
    assert operators==['20'] and calls==[([(0,10),(30,40),(5,10),(30,35)],'numpy')]
    assert competing[0][0]['scheduler_priority']==125
    assert competing[1][0]['scheduler_priority']==130
    assert runnable[0][20]['running_ns']==5 and runnable[1][20]['running_ns']==5


def test_hydration_reuses_coverage_and_expands_exact_union_with_falsey_reader():
    network=[{'id':'net'}]
    scenarios=[{'id':'scenario'}]
    raw=dict(network_requests=network,scenario_records=scenarios)
    calls=[]

    class Reader:
        def __bool__(self):
            return False

        def __call__(self,source,coverage):
            calls.append((source,coverage))
            return {'batch':len(calls)}

    def query(left,right):
        return [dict(start_time_us=left,end_time_us=right)]

    reader=Reader()
    first=pipeline._hydrate_query_facts(raw,query(1,3),reader=reader)
    assert pipeline._hydrate_query_facts(raw,query(2,3),reader=reader) is first
    second=pipeline._hydrate_query_facts(raw,query(5,7),reader=reader)
    assert len(calls)==2 and calls[1][1]==[[1000,3000],[5000,7000]]
    assert second['network_requests'] is network and second['scenario_records'] is scenarios
    assert second['_compact_hydrated'] and raw['_query_hydration']['facts'] is second


def test_failed_hydration_does_not_replace_prior_cache_and_invalid_window_does_not_read():
    cached=dict(windows=[(1000,3000)],facts={'old':True})
    raw={'_query_hydration':cached}
    calls=[]
    def reader(*args):
        calls.append(args)
        raise OSError('failed materialization')
    with pytest.raises(ValueError,match='end must exceed start'):
        pipeline._hydrate_query_facts(raw,[dict(start_time_us=2,end_time_us=2)],reader=reader)
    assert not calls
    with pytest.raises(OSError):
        pipeline._hydrate_query_facts(raw,[dict(start_time_us=4,end_time_us=6)],reader=reader)
    assert raw['_query_hydration'] is cached and cached['facts']=={'old':True}


def test_resume_passes_prior_scope_budget_and_operator_cache_without_copying():
    prior=dict(nodes=[{'id':'root'}],frontier=[{'thread_id':20}],continuation_token='token')
    original=deepcopy(prior)
    raw={}
    operators={}
    returned={'status':'budget_exhausted'}
    seen=[]
    class GraphQuery:
        def __bool__(self):
            return False

        def __call__(self,source,tid,left,right,**kwargs):
            seen.append((source,tid,left,right,kwargs))
            return returned
    request=WakeupGraphRequest(10,1000,9000,8,4,prior)
    assert pipeline._resume_wakeup_graph(raw,request,'numpy',operators,GraphQuery()) is returned
    source,tid,left,right,kwargs=seen[0]
    assert source is raw and (tid,left,right)==(10,1000,9000)
    assert kwargs['prior'] is prior and kwargs['operators'] is operators
    assert kwargs['max_nodes']==4 and kwargs['max_depth']==8
    assert prior==original
