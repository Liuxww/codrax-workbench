"""Behavior at the Running selection and bounded interval-chart boundaries."""
import ast
from copy import deepcopy
from pathlib import Path
import re

from perfsage.analysis import core
from perfsage.vnext import window_analysis as windows, window_projection as projection


def test_function_candidates_preserve_delta_order_and_input_facts():
    functions=[dict(name=name, complete=True, start_ns=left, end_ns=right,
                    states_ns={'running':right-left})
               for name,left,right in [('large',0,10_000_000),('small',10_000_000,12_000_000)]]
    comparison=dict(status='paired', function_deltas=[
        dict(function='large', exclusive_running_delta_ns=1_000_000),
        dict(function='small', exclusive_running_delta_ns=2_000_000)])
    original=deepcopy((functions,comparison))
    loads=core.analyze_function_scope(functions,[],comparison,12_000_000,{})
    assert loads.leaves[int(loads.native_selection[0])]['name']=='small'
    assert (functions,comparison)==original


def test_interval_plan_preserves_thread_preference_query_rounding_and_bounds():
    frames=[dict(thread_id=20,relation='prior',start_ns=0),
            dict(thread_id=10,relation='overlap',start_ns=20_000)]
    plan=windows._plan_interval_chart(1101,frames,
        dict(thread_ids=[30],markers=[dict(thread_id=30)]),
        [dict(thread_id=40)],10_001,30_001,20_000)
    assert plan.tids==[10,30,40] and plan.beginning==1101
    assert plan.queries[0]==dict(thread_id=10,start_time_us=1,end_time_us=31,
        analysis_depth='shallow',investigation_profile='none',include_frame_trace=True,
        frame_start_ns=1101,frame_end_ns=30_001)


def test_tracks_are_queried_once_and_borrowed_without_other_thread_tracks():
    raw={'first_ns':0}
    plan=windows._plan_interval_chart(raw['first_ns'],[dict(thread_id=10,relation='overlap')],{},[],0,30_000,0)
    expected=dict(thread_key='10',kind='slice',events=[])
    calls=[]

    class Query:
        def __bool__(self):
            return False

        def __call__(self, source,queries,backend):
            calls.append((source,queries,backend))
            return [dict(frame_trace_window=dict(tracks=[expected,dict(thread_key='20')],truncated=True))]

    tracks,truncated=windows._collect_interval_tracks(raw,plan,'numpy',Query())
    assert tracks==[expected] and tracks[0] is expected and truncated
    assert len(calls)==1 and calls[0][0] is raw and calls[0][1] is plan.queries


def test_empty_tracks_short_circuit_before_fence_catalog_collection(monkeypatch):
    def forbidden(*args):
        raise AssertionError('no tracks must not collect fence facts')
    monkeypatch.setattr(windows,'_collect_interval_fence_gaps',forbidden)
    query=lambda *args:[{}]
    assert windows._interval_trace_chart({},[dict(thread_id=10)],{},[],0,10_000,0,
                                         'numpy',facts_query=query) is None


def test_projector_marks_only_supplied_long_fences_and_does_not_mutate_tracks():
    plan=windows._plan_interval_chart(None,[],{},[dict(thread_id=40)],1_000_000,8_000_000,1_000_000)
    events=[dict(id='normal',name='present 1',start_ms=2,end_ms=3),
            dict(id='long',name='present 2',start_ms=4,end_ms=5)]
    tracks=[dict(thread_key='40',kind='slice',events=events)]
    original=deepcopy(tracks)
    chart=projection.project_interval_chart(plan,tracks,False,
        {('present 2',4_000_000,5_000_000):40_000_000},
        [(40,re.compile('present'),'PresentFence 等待')])
    assert [row['id'] for row in chart['evidence_events']]==['long']
    assert chart['tracks'] is tracks and tracks==original


def test_chart_planning_and_projection_do_not_query_or_decide_roots():
    forbidden={'query_snapshot','analyze_observation','_fence_markers','_parse_source'}
    for module,name in ((windows,'_plan_interval_chart'),(projection,'project_interval_chart')):
        tree=ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name==name)
        calls={node.func.id for node in ast.walk(function)
               if isinstance(node,ast.Call) and isinstance(node.func,ast.Name)}
        assert not calls.intersection(forbidden)
