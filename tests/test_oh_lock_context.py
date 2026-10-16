"""Version-bound task interval evidence, not a fabricated OH lock owner."""
from copy import deepcopy
import pytest
from perfsage.analysis.public_lifecycle import Source
from perfsage.evolution.applicability import CapabilityBinding
from perfsage.interval_ops import native_library
from test_public_lifecycle import block_source,add_wake
from test_public_mechanisms import MS


def raw_context(tag='mtx'):
    raw=block_source('FFBK'+tag+'|18446744073709551615')
    add_wake(raw)
    raw['_evolution_binding']=CapabilityBinding('oh-fixture','oh_ffrt_lock_context_v1',
        native_library()._codrax_artifact_digest,True,'fixture_only_exact_component',1)
    return raw


def source(raw):return Source(raw,capability_binding=raw['_evolution_binding'])


@pytest.mark.parametrize('tag',['mtx','smx','cnd','cnt'])
def test_positive_lock_context_measures_real_segments_without_owner_or_wait_claim(tag):
    raw=raw_context(tag);before=deepcopy(raw['functions'])
    result=source(raw).query(20,10*MS,15*MS)
    ctx=result['task_lifecycles'][0]['lock_resumption_context']
    assert ctx['tag']==tag
    assert ctx['observed_gap_ns']==5*MS
    assert ctx['before_wake_path_ns']==3*MS and ctx['after_wake_path_ns']==2*MS
    assert ctx['wake_emitter_tid']==10 and ctx['resume_worker_tid']==20
    assert ctx['owner_status']==ctx['readiness']=='unobserved'
    assert ctx['scope_impact']=='context_only_not_attributed' and ctx['capture_completeness']=='not_proven'
    assert not {'lock_hold_ns','lock_wait_ns','queue_delay_ns','owner_tid'} & ctx.keys()
    assert result['records']==[] and raw['functions']==before


def test_positive_resumption_context_reaches_shared_analysis_without_changing_root_impact():
    from perfsage.trace_pipeline_vnext import query_snapshot
    from perfsage.analysis.public_mechanisms import explain
    raw=raw_context();raw['states']['20']=[[2*MS,15*MS,'running',1,2,1]]
    result=query_snapshot(raw,[dict(thread_id=20,start_time_us=10000,end_time_us=15000,analysis_depth='deep')],'cpp')[0]
    causes=explain(dict(thread_id=20,start_ns=10*MS,end_ns=15*MS,result=result))
    cause=next(c for c in causes if c['root_cause_id']=='oh_ffrt_executor_cpu')
    assert cause['impact_duration_ms']==5
    assert cause['investigation_detail']['task_lifecycles'][0]['lock_resumption_context']['observed_gap_ns']==5*MS
    assert '不等于锁持有' in cause['evidence']
    from perfsage.analysis.explanations import investigate
    conclusions=investigate(dict(observation_id='oh-lock-context',thread_id=20,start_ns=10*MS,end_ns=15*MS,result=result))['causes']
    assert any(c['root_cause_id']=='oh_ffrt_executor_cpu' and c['impact_duration_ms']==5 for c in conclusions)
    base=deepcopy(raw);base.pop('_evolution_binding')
    base_result=query_snapshot(base,[dict(thread_id=20,start_time_us=10000,end_time_us=15000,analysis_depth='deep')],'cpp')[0]
    base_causes=explain(dict(thread_id=20,start_ns=10*MS,end_ns=15*MS,result=base_result))
    assert [(c['root_cause_id'],c['impact_duration_ms']) for c in causes]==[(c['root_cause_id'],c['impact_duration_ms']) for c in base_causes]


@pytest.mark.parametrize('invalid',['wrong_gid','foreign_process','missing_wake','multiple_wakes','missing_block',
    'multiple_blocks','non_lock_block','wake_inside_previous','wake_crosses_resume','block_crosses_previous',
    'different_worker_block','duplicate_submission','overlapping_runs','no_gap','incomplete','async','missing_lifetime'])
def test_counterexample_does_not_select_a_lock_context(invalid):
    raw=raw_context();block=raw['functions']['20'][-1];wake=raw['functions']['10'][-1]
    if invalid=='wrong_gid':block['name']='FFBKmtx|123'
    elif invalid=='foreign_process':raw['thread_process_ids']['20']=20
    elif invalid=='missing_wake':raw['functions']['10'].pop()
    elif invalid=='multiple_wakes':add_wake(raw,9*MS)
    elif invalid=='missing_block':raw['functions']['20'].pop()
    elif invalid=='multiple_blocks':raw['functions']['20'].append(dict(block))
    elif invalid=='non_lock_block':block['name']='FFBKslp|18446744073709551615'
    elif invalid=='wake_inside_previous':wake.update(start_ns=3*MS,end_ns=3*MS+1)
    elif invalid=='wake_crosses_resume':wake.update(start_ns=9*MS,end_ns=11*MS)
    elif invalid=='block_crosses_previous':block['end_ns']=6*MS
    elif invalid=='different_worker_block':raw['functions']['10'].append(raw['functions']['20'].pop())
    elif invalid=='duplicate_submission':raw['functions']['10'].append(dict(raw['functions']['10'][0]))
    elif invalid=='overlapping_runs':raw['functions']['20'][1]['start_ns']=4*MS
    elif invalid=='no_gap':raw['functions']['20'][1]['start_ns']=5*MS
    elif invalid=='incomplete':block['complete']=False
    elif invalid=='async':block['async_marker']=True
    else:raw['thread_lifecycles'].pop('20')
    result=source(raw).query(20,0,20*MS)
    assert all('lock_resumption_context' not in task for task in result['task_lifecycles'])
    assert not result['records']


def test_gate_default_legacy_and_other_component_cannot_enable_new_context():
    raw=raw_context()
    assert all('lock_resumption_context' not in t for t in Source(raw).query(20,0,20*MS)['task_lifecycles'])
    binding=CapabilityBinding('wrong','oh_ffrt_lock_context_v1','0'*64,True,'wrong kernel',1)
    assert all('lock_resumption_context' not in t for t in Source(raw,capability_binding=binding).query(20,0,20*MS)['task_lifecycles'])


def test_context_selection_is_half_open_bounded_and_allows_task_migration():
    raw=raw_context();raw['thread_process_ids']['30']=10
    raw['functions']['30']=[raw['functions']['20'].pop(1)]
    s=source(raw)
    assert s.query(30,0,10*MS)['task_lifecycles']==[]
    ctx=s.query(30,10*MS,15*MS)['task_lifecycles'][0]['lock_resumption_context']
    assert ctx['previous_worker_tid']==20 and ctx['resume_worker_tid']==30
    assert s.query(30,10*MS,15*MS,limit=0)['task_lifecycles']==[]


def test_gap_register_never_marks_unobserved_holder_or_scope_complete():
    import json
    from importlib import resources
    with resources.open_text('perfsage.knowledge','oh_lock_baseline_gaps.json',encoding='utf8') as stream:ledger=json.load(stream)
    assert ledger['release_approved'] is False and len(ledger['gaps'])==6
    assert len({row['id'] for row in ledger['gaps']})==6
    assert all(row['required_evidence'] and row['forbidden_inference'] and row['state'].endswith('gap') for row in ledger['gaps'])
    assert all(len(row['commit'])==40 for row in ledger['components'])
