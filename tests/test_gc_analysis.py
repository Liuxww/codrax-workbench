from copy import deepcopy

from perfsage.analysis.explanations import investigate, needs_state_intervals

MS=1_000_000


def _finding(name='GC: Wait For Completion Alloc', intervals=True):
    function=dict(id=1,name=name,start_ns=0,end_ns=100*MS,complete=True,marker_complete=True)
    if intervals:function['state_intervals_ns']={'sleep':[(0,90*MS)],'running':[(90*MS,100*MS)]}
    return dict(thread_id=10,start_ns=0,end_ns=100*MS,result=dict(functions=[function]))


def test_actual_art_completion_marker_is_shared_and_keeps_wait_distinct_from_global_pause():
    finding=_finding();before=deepcopy(finding)
    result=investigate(finding,include_existing=False)
    gc=next(c for c in result['causes'] if c['root_cause_id']=='gc_completion_wait')
    assert gc['root_cause']=='等待GC完成' and gc['impact_duration_ms']==90
    assert gc['trace_markers'][0]['thread_id']==10
    assert finding==before
    assert needs_state_intervals('GC: Wait For Completion Alloc')
    assert needs_state_intervals('Alloc young concurrent copying GC')


def test_existing_sleep_segments_support_warm_report_without_new_query():
    finding=_finding(intervals=False)
    finding['result']['sleep_investigation']={'segments':[dict(start_ns=0,end_ns=80*MS,
        blocked_function='GC: Wait For Completion Alloc')]}
    gc=investigate(finding,include_existing=False)['causes'][0]
    assert gc['impact_duration_ms']==80


def test_nearby_unlinked_gc_thread_is_not_a_gc_blocker():
    finding=_finding()
    finding['result']['causal_dependency_functions']=[dict(thread_id=20,contribution_ns=0,
        functions=[dict(name='Alloc young concurrent copying GC',start_ns=0,end_ns=90*MS)])]
    cause=investigate(finding,include_existing=False)['causes'][0]
    assert cause['investigation_detail']['gc_workers']==[]
    assert {marker['thread_id'] for marker in cause['trace_markers']}=={10}


def test_explicit_gc_wait_marks_collection_and_phases_on_linked_worker():
    finding=_finding()
    finding['result']['causal_dependency_functions']=[dict(thread_id=20,contribution_ns=90*MS,functions=[
        dict(name='Alloc young concurrent copying GC',start_ns=0,end_ns=90*MS),
        dict(name='ProcessMarkStack',start_ns=0,end_ns=50*MS,states_ns={'running':45*MS})])]
    cause=investigate(finding,include_existing=False)['causes'][0]
    assert cause['investigation_detail']['gc_workers'][0]['phases'][0]['name']=='ProcessMarkStack'
    assert {marker['thread_id'] for marker in cause['trace_markers']}=={10,20}


def test_counter_incomplete_and_no_scheduler_markers_do_not_become_gc_causes():
    for extra in (dict(marker_type='C'),dict(complete=False),dict(marker_complete=False)):
        finding=_finding();finding['result']['functions'][0].update(extra)
        assert investigate(finding,include_existing=False)['causes']==[]
    finding=_finding(intervals=False)
    result=investigate(finding,include_existing=False)
    assert result['causes']==[]
    assert any(d['reason']=='gc_wait_scheduler_evidence_missing' for d in result['diagnostics'])


def test_gc_execution_counts_running_not_full_collection_wall_time():
    finding=_finding('Alloc young concurrent copying GC')
    cause=investigate(finding,include_existing=False)['causes'][0]
    assert cause['root_cause_id']=='gc_execution' and cause['impact_duration_ms']==10


def test_gc_impact_gate_and_constraints_apply_like_other_explanations():
    finding=_finding();finding['result']['functions'][0]['state_intervals_ns']['sleep']=[(0,MS)]
    assert investigate(finding,include_existing=False)['causes']==[]
    finding=_finding();finding['constraints']={'exclude_mechanisms':['gc_completion_wait']}
    assert investigate(finding,include_existing=False)['causes']==[]


def test_same_wait_does_not_also_create_generic_pause_roots():
    finding=_finding('WaitForGcToComplete')
    finding['result']['functions'][0]['states_ns']={'sleep':90*MS}
    causes=investigate(finding)['causes']
    assert [cause['root_cause_id'] for cause in causes]==['runtime_pause']


def test_foreign_thread_wait_and_phase_only_do_not_prove_gc_on_main():
    finding=_finding();finding['result']['functions'][0]['thread_id']=20
    assert investigate(finding,include_existing=False)['causes']==[]
    finding=_finding('ProcessMarkStack')
    assert investigate(finding,include_existing=False)['causes']==[]


def test_cached_running_context_supports_gc_collection_without_requery():
    finding=_finding('Alloc young concurrent copying GC',intervals=False)
    finding['result']['resource_context']={'target_running_intervals':[dict(start_ns=0,end_ns=50*MS)]}
    assert investigate(finding,include_existing=False)['causes'][0]['impact_duration_ms']==50


def test_missing_linked_worker_stack_is_explicit_instead_of_inventing_a_gc_cause():
    finding=_finding('normal')
    finding['result']['causal_dependency_functions']=[dict(thread_id=20,contribution_ns=80*MS,functions=[])]
    result=investigate(finding,include_existing=False)
    assert result['causes']==[]
    assert result['diagnostics'][0]['reason']=='blocking_function_evidence_missing'


def test_fact_query_collects_gc_scheduler_intervals_at_shared_entry():
    from perfsage.trace_pipeline_vnext import query_snapshot
    raw=dict(states={'10':[[0,100*MS,'sleep',1,2,0]]},functions={'10':[
        dict(id=1,parent_id=None,name='GC: Wait For Completion Alloc',start_ns=0,end_ns=100*MS,
             source_lines=[1,2])]},thread_names={'10':'main'},wakes={},priorities={},
             cpu_frequencies={},blocked_reasons={},binder_events=[],io_intervals=[],quality=[])
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=100000)],'python')[0]
    finding=dict(thread_id=10,start_ns=0,end_ns=100*MS,result=result)
    assert investigate(finding,include_existing=False)['causes'][0]['impact_duration_ms']==100


def test_startup_uses_same_gc_rule_without_rewriting_original_stages():
    import runpy
    from pathlib import Path
    from perfsage.analysis.startup_explanations import explain_startup
    row,facts=runpy.run_path(str(Path(__file__).with_name('test_startup_wait_analysis.py')))['fixture']()
    before=deepcopy(row['flow_analysis'])
    raw=facts['_trace_snapshot']
    raw['functions']['10'][0]['name']='GC: Wait For Completion Alloc'
    raw['functions']['20'][0]['name']='Alloc young concurrent copying GC'
    explain_startup(row,facts)
    assert row['flow_analysis']==before
    assert any(c['root_cause_id']=='gc_pause' and c.get('original_root_cause_id')=='gc_completion_wait'
               for c in row['supplementary_explanations'])
