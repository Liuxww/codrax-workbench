from copy import deepcopy

import pytest

from perfsage.analysis.pipeline import analyze_observation, frame_mechanism_results
from perfsage.analysis.explanations import investigate, append_explanations, mark_explanations
from perfsage.analysis.sparse_blocker import sparse_blocker_explanations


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


def with_primary(row):
    row=deepcopy(row)
    row['hypotheses']=analyze_observation(row,row['result'])[0]
    return row


def test_sparse_blocker_appends_measured_thread_load_and_specific_point_without_rewriting_primary():
    row=with_primary(finding([function()]));original=deepcopy(row)
    assert row['hypotheses'][0]['status']=='insufficient'
    causes=investigate(row)['causes']
    added=next(cause for cause in causes if cause['root_cause_id'].startswith('sparse_blocker_running_'))
    assert added['root_cause']=='worker高负载' and added['impact_duration_ms']==80
    assert added['sparse_function_clue']['function']=='specialWork'
    assert added['sparse_function_clue']['running_ns']==40_000
    assert added['sparse_function_clue']['unmarked_running_attributed'] is False
    assert added['investigation_detail']['function_coverage_ratio']==.0005
    assert '未打点区间的具体函数仍待确认' in added['evidence']
    assert row==original
    first=dict(root_cause='draw被worker阻塞，阻塞线程根因待确认',root_cause_id='synchronous_wait',rank=1)
    output=append_explanations([first],causes)
    assert output[0]==first and len(output)==2
    assert append_explanations(output,causes)==output


def test_recognized_special_point_is_preferred_over_larger_generic_point():
    special=function('ZSTD_decompress',100_000)
    ordinary=function('businessHelper',300_000);ordinary.update(id=2,start_ns=MS,end_ns=MS+300_000)
    added=sparse_blocker_explanations(finding([ordinary,special]))[0]
    assert added['sparse_function_clue']['function']=='ZSTD_decompress'
    assert added['sparse_function_clue']['running_ns']==100_000


@pytest.mark.parametrize('ratio,expected',[(.09,True),(.10,False),(.11,False)])
def test_ten_percent_gate_measures_all_exclusive_point_running(ratio,expected):
    row=finding([function(duration=int(80*MS*ratio))])
    assert bool(sparse_blocker_explanations(row)) is expected


def test_no_function_evidence_still_explains_thread_and_marks_only_real_running_blocks():
    added=sparse_blocker_explanations(finding())[0]
    assert added['sparse_function_clue'] is None
    assert all(marker['marker_type']=='state' for marker in added['trace_markers'])
    chart=dict(tracks=[dict(kind='state',thread_key='20',events=[
        dict(id='running',name='Running',start_ms=0,end_ms=80),
        dict(id='sleep',name='Sleep',start_ms=0,end_ms=80)])])
    marked=mark_explanations(chart,0,80*MS,[added])
    assert [row['id'] for row in marked['evidence_events']]==['running']


def test_missing_scheduler_runnable_supply_or_small_contribution_does_not_become_thread_load():
    row=finding();facts=row['result']['sleep_investigation']['top_blocker']['result']
    facts['states_ns']={'runnable':80*MS}
    assert sparse_blocker_explanations(row)==[]
    facts['states_ns']={'running':10*MS};facts['unknown_ns']=70*MS
    assert sparse_blocker_explanations(row)==[]
    row=finding();row['result']['sleep_investigation']['top_blocker']['contribution_ns']=100_000
    assert sparse_blocker_explanations(row)==[]
    row=with_primary(finding([function(duration=20*MS)]))
    assert sparse_blocker_explanations(row)==[]
    row=finding()
    row['result']['sleep_investigation']['top_blocker']['result']['resource_context']={
        'interrupt_totals_ns':{'IRQ':60*MS}}
    assert sparse_blocker_explanations(row)==[]


def test_incomplete_and_counter_points_are_not_specific_function_evidence():
    incomplete=function();incomplete['complete']=False
    counter=function('C|20|specialWork|1');counter['id']=2
    added=sparse_blocker_explanations(finding([incomplete,counter]))[0]
    assert added['sparse_function_clue'] is None


def test_constraints_and_cycle_budget_are_respected():
    row=finding();row['constraints']={'exclude_mechanisms':['function_load']}
    assert sparse_blocker_explanations(row)==[]
    row['constraints']={'allowed_thread_ids':[99]}
    assert sparse_blocker_explanations(row)==[]
    row=finding()
    assert sparse_blocker_explanations(row,{'explanation_max_depth':0})==[]
    top=row['result']['sleep_investigation']['top_blocker']
    top['result']['sleep_investigation']={'top_blocker':top}
    assert len(sparse_blocker_explanations(row))==1


def test_frame_pipeline_and_hypothesis_free_shared_investigation_both_use_fallback():
    row=finding([function()])
    direct=investigate(row)['causes']
    row=with_primary(row)
    reported=frame_mechanism_results([row])['frame']
    assert any(cause['root_cause']=='worker高负载' for cause in direct)
    assert any(cause['root_cause']=='worker高负载' for cause in reported)
