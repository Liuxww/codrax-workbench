"""Exclusive accounting and causal/frame-linked fact boundaries."""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage.analysis import function_load, rules
from perfsage import trace_pipeline_vnext as pipeline


def load_cases():
    parent=dict(id=['root',1],parent_id=None,name='root',start_ns=0,end_ns=20,
                complete=True,states_ns={'running':20})
    children=[dict(id=['child',index],parent_id=['root',1],name='child',start_ns=left,
                   end_ns=right,complete=complete,states_ns={'running':right-left})
              for index,left,right,complete in [(1,2,10,True),(2,8,15,False)]]
    cases={'overlap':([parent]+children,None),
           'scheduler_intersections':([parent]+children,[dict(start_ns=0,end_ns=5),dict(start_ns=4,end_ns=20)]),
           'identity_counts':([dict(parent,call_identity={'a':[1,2]}),
                              dict(parent,call_identity={'a':[1,2]})],None),
           'unknown_identity':([dict(parent,id=None,name=None),dict(parent,id=None,name=None)],None),
           'coverage':([dict(parent,scheduler_coverage_complete=False)]+children,None),
           'child_clipping':([parent,dict(children[0],start_ns=-10,end_ns=30)],None),
           'empty':([],[])}
    return cases


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':')).encode('utf-8')).hexdigest()


def test_complete_exclusive_loads_match_pre_refactor_baseline():
    expected=json.loads(Path(__file__).with_name('fixtures').joinpath(
        'function_load_refactor_golden.json').read_text(encoding='utf-8'))
    cases=load_cases()
    assert cases.keys()==expected.keys()
    for name,args in cases.items():
        original=deepcopy(args)
        assert digest(rules._exclusive_function_load(*args))==expected[name],name
        assert args==original,name


def test_incomplete_children_are_removed_from_complete_parent():
    rows=rules._exclusive_function_load(*load_cases()['overlap'])
    parent=next(row for row in rows if row['name']=='root')
    # Fallback sums direct-child Running, while wall time uses the overlap union.
    assert parent['running_ns']==5 and parent['wall_ns']==7
    assert parent['calls']==1 and parent['leaf_calls']==0


def test_causal_functions_reuse_precomputed_facts_and_obey_rank_cutoff():
    functions=[dict(name='work')]
    blockers=[dict(thread_id=index,contribution_ns=contribution,result={'functions':functions})
              for index,contribution in [(20,2_000_000),(21,1_999_999),(22,3_000_000),
                                         (23,3_000_000),(24,100_000_000)]]
    def forbidden(*args):
        pytest.fail('precomputed blocker functions must not be queried again')
    rows=pipeline._collect_causal_frame_functions({},dict(blocker_ranking=blockers),'numpy',forbidden)
    assert [row['thread_id'] for row in rows]==[20,22,23]
    assert rows[0]['functions'] is functions


def test_causal_fallback_queries_only_attributed_function_intersections():
    source=dict(id=1,name='work',start_ns=0,end_ns=100,marker_complete=False)
    raw={'functions':{'20':[source]}}
    sleep=dict(blocker_ranking=[dict(thread_id=20,contribution_ns=2_000_000,
                                    intervals=[dict(start_ns=20,end_ns=40)])])
    seen=[]
    class Operator:
        def query(self,windows,backend):
            seen.append((windows,backend))
            return [[20,0,0,0,0,0]]
    rows=pipeline._collect_causal_frame_functions(raw,sleep,'numpy',lambda tid:Operator())
    assert seen==[([(20,40)],'numpy')]
    item=rows[0]['functions'][0]
    assert item['start_ns']==20 and item['end_ns']==40
    assert item['complete'] and not item['marker_complete']
    assert source['start_ns']==0 and source['end_ns']==100


def test_render_evidence_requires_one_same_process_frame_match():
    frame=dict(id=1,name='DrawFrames 7',start_ns=0,end_ns=100)
    raw=dict(thread_process_ids={'10':1,'20':1,'30':2},
             thread_names={'10':'main','20':'RenderThread','30':'RenderThread'},
             functions={'20':[frame],'30':[frame]})
    calls=[]
    class Operator:
        def query(self,windows,backend):
            calls.append(windows)
            return [[100,0,0,0,0,0]]
    factory=lambda tid:Operator()
    rows=pipeline._collect_linked_render_functions(raw,'10',7,0,100,'numpy',factory)
    assert [row['thread_id'] for row in rows]==[20] and len(calls)==1
    raw['functions']['20'].append(dict(frame,id=2))
    assert pipeline._collect_linked_render_functions(raw,'10',7,0,100,'numpy',factory)==[]
    assert len(calls)==1


def test_dependency_ids_keep_existing_order_and_duplicates():
    assert pipeline._frame_dependency_ids([dict(thread_id=20)], [dict(thread_id=30)],
        dict(top_blocker={'thread_id':30},segments=[dict(wakeup_source_graph=dict(nodes=[
            dict(thread_id=40),dict(thread_id=None),dict(thread_id=20)]))]))==[20,30,30,40,20]


def test_accounting_module_is_independent_of_queries_and_decisions():
    tree=ast.parse(Path(function_load.__file__).read_text(encoding='utf-8'))
    assert not any(isinstance(node,(ast.Import,ast.ImportFrom)) for node in tree.body)
    forbidden={'query_snapshot','analyze_observation','_parse_source','StateDurationOperator'}
    calls={node.func.id for node in ast.walk(tree)
           if isinstance(node,ast.Call) and isinstance(node.func,ast.Name)}
    assert not calls.intersection(forbidden)
