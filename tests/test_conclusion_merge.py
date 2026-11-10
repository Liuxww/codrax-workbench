"""Duplicate mechanisms share evidence without changing the fixed primary."""
from copy import deepcopy
import ctypes
import pytest
import numpy as np
from perfsage.analysis.explanations import append_explanations
from perfsage.analysis.conclusion_merge import plan
from perfsage.analysis.decision_kernel import _bound


def marker(tid=7,start=0,name='WaitForGcToComplete'):
    return dict(thread_id=tid,name=name,start_ns=start,end_ns=start+4_000_000)


def cause(identity='gc_pause',**fields):
    return dict(root_cause_id=identity,root_cause=identity,source='deterministic_explanation',
        trace_markers=[marker()],impact_duration_ms=4,**fields)


@pytest.mark.parametrize('identity',['runtime_gc_pause','runtime_pause','gc_completion_wait'])
def test_aliases_merge_across_paths_without_changing_primary_or_double_charging(identity):
    first=cause();first.update(root_cause='原始GC结论',rank=1,evidence='原始证据')
    extra=cause(identity);extra.update(evidence='运行时暂停证据',impact_duration_ms=8)
    before=deepcopy([first,extra]);output=append_explanations([first],[extra])
    assert len(output)==1
    assert output[0]['root_cause']=='原始GC结论' and output[0]['root_cause_id']=='gc_pause'
    assert output[0]['impact_duration_ms']==4 and output[0]['rank']==1
    assert '运行时暂停证据' in output[0]['evidence']
    assert output[0]['merged_explanations'][0]['impact_duration_ms']==8
    assert append_explanations(output,[extra])==output
    assert [first,extra]==before


def test_existing_duplicate_list_is_also_cleaned_with_no_new_causes():
    first=cause(evidence='first');second=cause('runtime_gc_pause',evidence='second')
    output=append_explanations([first,second],[])
    assert len(output)==1 and output[0]['root_cause_id']=='gc_pause'
    assert output[0]['trace_markers']==[marker()]
    assert append_explanations(output,[])==output


@pytest.mark.parametrize('source', ['deterministic_oh_frame_stage','trace_mechanism','legacy_stage'])
@pytest.mark.parametrize('change,count', [
    ({}, 1), ({'impact_duration_ns': 3_000_000}, 2),
    ({'measurement_basis': 'observed_blocking_union'}, 2),
    ({'status': 'candidate'}, 2), ({'markers_truncated': True}, 2),
    ({'marker': {'source_id': 'another'}}, 2),
    ({'marker': {'source_call_id': 8}}, 2),
    ({'marker': {'thread_id': 8}}, 2),
    ({'marker': {'name': 'anotherWork'}}, 2),
])
def test_exact_oh_stage_alias_keeps_original_root_and_measured_work(change,count,source):
    original_marker=dict(marker(name='H:FlushAnimation'),source_id='target',source_call_id=7)
    first=dict(root_cause='UI动画处理高负载',root_cause_id='function_load',rank=1,
        primary_function='H:FlushAnimation',primary_function_markers=[original_marker],
        impact_duration_ns=4_000_000,status='supported')
    extra=dict(root_cause='UI动画CPU执行',root_cause_id='oh_ui_animation_execution',
        source='deterministic_oh_frame_stage' if source=='legacy_stage' else source,measurement_basis='exclusive_running',
        impact_duration_ns=4_000_000,status='supported',trace_markers=[dict(original_marker)])
    if source=='legacy_stage':
        extra.pop('measurement_basis');extra['scheduler_state']='running'
        extra['investigation_detail']=dict(accounting='innermost_observed_stage_partition')
    change=dict(change)
    extra['trace_markers'][0].update(change.pop('marker',{}));extra.update(change)
    if source=='trace_mechanism':
        extra['trace_markers'][0]['original_name']=extra['trace_markers'][0]['name']
        extra['trace_markers'][0]['name']='FlushAnimation'
    before=deepcopy([first,extra])
    result=append_explanations([first],[extra])
    assert len(result)==count
    assert result[0]['root_cause_id']=='function_load'
    assert result[0]['root_cause']==first['root_cause']
    assert result[0]['impact_duration_ns']==4_000_000
    if count==1:assert result[0]['merged_explanations']
    assert [first,extra]==before


def test_scheduler_state_wrapper_uses_the_actual_mechanism():
    first=cause()
    extra=cause('scheduler_state_sleep',state_hypothesis=dict(mechanism='gc_pause',state='sleep'),evidence='state proof')
    output=append_explanations([first],[extra])
    assert len(output)==1 and output[0]['state_hypothesis']==extra['state_hypothesis']


@pytest.mark.parametrize('wrapper',['paired_sleep','fence_stage:composition','pre_frame:gc_pause'])
def test_all_path_wrappers_share_the_underlying_conclusion_id(wrapper):
    extra=cause(wrapper,state_hypothesis=dict(mechanism='gc_pause'),thread_id=10)
    output=append_explanations([cause(thread_id=7)],[extra],context=frame_context())
    assert len(output)==1 and output[0]['root_cause_id']=='gc_pause'
    assert append_explanations(output,[extra],context=frame_context())==output


@pytest.mark.parametrize('source',['trace_mechanism','deterministic_explanation','deterministic_public_mechanism','trace_interval_work'])
def test_generic_function_is_not_repeated_by_another_explanation_path(source):
    first=dict(root_cause='JSON.parse高负载',root_cause_id='function_load',rank=1,
        primary_function='JSON.parse',primary_function_markers=[marker(name='JSON.parse')],impact_duration_ms=3)
    extra=cause('json_parse');extra.update(source=source,trace_markers=[marker(name='JSON.parse')])
    extra['investigation_detail']=dict(calls=1,intervals=[dict(start_ns=0,end_ns=4_000_000)])
    output=append_explanations([first],[extra])
    assert len(output)==1 and output[0]['root_cause_id']=='json_parse'
    assert output[0]['root_cause']==first['root_cause'] and output[0]['impact_duration_ms']==3
    assert output[0]['original_root_cause_id']=='function_load'


@pytest.mark.parametrize('change,count',[
    (dict(trace_markers=[marker(tid=8)]),1),
    (dict(trace_markers=[marker(start=10_000_000)]),1),
    (dict(root_cause_id='jit_compile'),2),
    (dict(source='llm',status='candidate'),2),
    (dict(trace_markers=[dict(name='WaitForGcToComplete',start_ns=0,end_ns=4_000_000)]),1),
    (dict(status='insufficient'),1),
])
def test_public_id_groups_evidence_but_keeps_other_mechanisms_and_candidates_separate(change,count):
    first=cause();extra=dict(cause(),**change)
    assert len(append_explanations([first],[extra]))==count


def test_different_request_identities_are_preserved_even_at_same_callsite():
    first=cause('network_wait',network_detail=dict(request_id='one'))
    extra=cause('network_wait',network_detail=dict(request_id='two'))
    output=append_explanations([first],[extra])
    assert len(output)==1
    assert output[0]['network_detail']==first['network_detail']
    assert output[0]['merged_explanations'][0]['network_detail']==extra['network_detail']
    extra=cause('network_wait',request_id='two')
    assert len(append_explanations([first],[extra]))==1


def test_additional_identity_information_does_not_hide_a_proven_duplicate():
    first=cause(thread_id=7)
    extra=cause('runtime_gc_pause',thread_id='7',gc_detail=dict(gc_id='collection-one'))
    output=append_explanations([first],[extra])
    assert len(output)==1 and output[0]['gc_detail']==extra['gc_detail']


def test_same_group_collects_new_evidence_without_charging_it_twice():
    first=cause();extra=cause();extra['trace_markers']=[marker(),marker(start=10_000_000)]
    output=append_explanations([first],[extra])
    assert len(output)==1 and len(output[0]['trace_markers'])==2
    assert output[0]['impact_duration_ms']==4


def test_native_rejects_invalid_sibling_before_writing_outputs():
    from perfsage.interval_ops import native_library
    library=native_library();pointer=ctypes.POINTER(ctypes.c_int64)
    names=(ctypes.c_char_p*2)(b'gc_pause',b'gc_pause')
    rows=np.asarray([[-1,0,0,0,1,0,1],[-1,0,0,0,2,0,1]],dtype=np.int64)
    output=np.full(2,99,dtype=np.int64);actions=output.copy()
    call=_bound(library,'perfsage_merge_conclusions',(ctypes.POINTER(ctypes.c_char_p),ctypes.POINTER(ctypes.c_char_p),pointer,ctypes.c_size_t,
        pointer,ctypes.c_size_t,pointer,ctypes.c_size_t,pointer,pointer,pointer))
    sources=output.copy()
    assert call(names,names,rows.ctypes.data_as(pointer),2,None,0,None,0,output.ctypes.data_as(pointer),actions.ctypes.data_as(pointer),sources.ctypes.data_as(pointer))==2
    assert list(output)==list(actions)==[99,99]
    assert list(sources)==[99,99]


@pytest.mark.parametrize('title',['原因未明确','原因未明','根因未明确','原因待确认',
    '长帧原因待确认','帧间隔原因待确认','Fence关联帧原因待确认'])
@pytest.mark.parametrize('reverse',[False,True])
def test_unresolved_placeholder_cannot_absorb_supported_same_mechanism(title,reverse):
    unresolved=dict(root_cause=title,root_cause_id='function_load',status='insufficient',
                    impact_duration_ms=8,thread_id=7,evidence='main not admitted')
    confirmed=dict(root_cause='shader_compile高负载',root_cause_id='function_load',status='supported',
                   impact_duration_ms=67,thread_id=8,evidence='native supported')
    first,extra=(confirmed,unresolved) if reverse else (unresolved,confirmed)
    output=append_explanations([first],[extra],context=frame_context())
    assert len(output)==1 and output[0]['root_cause']==confirmed['root_cause']
    assert output[0]['status']=='supported' and output[0]['impact_duration_ms']==67
    assert unresolved['impact_duration_ms']==8 and confirmed['evidence']=='native supported'


def frame_context():
    return dict(thread_id=7,result=dict(android_frame_scope=dict(main_thread_id=7,render_thread_id=8),
        frame_composition_scopes=[dict(thread_id=9)],
        sleep_investigation=dict(blocker_ranking=[dict(thread_id=10),dict(thread_id=11)])))


def test_same_root_id_groups_all_origins_and_preserves_scope_in_details():
    first=cause(thread_id=7);first['rank']=1
    extras=[]
    for tid in (8,9,10,11):
        item=cause('blocker_runtime_gc_pause' if tid==8 else 'runtime_gc_pause',thread_id=tid)
        item['trace_markers']=[marker(tid=tid,start=tid*10_000_000)];extras.append(item)
    output=append_explanations([first],extras,context=frame_context())
    assert len(output)==1 and output[0]['root_cause_id']=='gc_pause'
    assert output[0]['root_cause_scopes']==['frame_thread','blocking_dependency']
    assert set(output[0]['root_cause_thread_ids'])=={7,8,9,10,11}
    assert len(output[0]['trace_markers'])==5
    assert output[0]['root_cause']==first['root_cause'] and output[0]['impact_duration_ms']==4
    assert append_explanations(output,extras,context=frame_context())==output


def test_recursive_primary_and_supplement_share_upstream_id():
    context=frame_context()
    context['hypotheses']=[dict(mechanism='sleep_dependency',sleep_detail=dict(blocker_thread_id=10,
        root_cause=dict(mechanism='gc_pause')))]
    first=cause('sleep_dependency');first.pop('trace_markers')
    extra=cause('blocker_runtime_gc_pause',thread_id=10)
    output=append_explanations([first],[extra],context=context)
    assert len(output)==1
    assert output[0]['root_cause_id']=='gc_pause' and output[0]['root_cause_scope']=='blocking_dependency'
    assert output[0]['root_cause']=='sleep_dependency'


def test_render_thread_waking_main_is_still_a_frame_root():
    first=cause(thread_id=7)
    extra=cause('blocker_gc_pause',thread_id=8,investigation_parent=dict(family='wakeup_dependency',worker_tid=8))
    extra['trace_markers']=[marker(tid=8)]
    output=append_explanations([first],[extra],context=frame_context())
    assert len(output)==1 and output[0]['root_cause_scope']=='frame_thread'


def test_unrelated_thread_is_not_assumed_to_be_a_blocker():
    output=append_explanations([cause(thread_id=7)],[cause(thread_id=99)],context=frame_context())
    assert len(output)==1
    assert output[0]['root_cause_scopes']==['frame_thread','unresolved']
    assert output[0]['merged_explanations'][0]['root_cause_scope']=='unresolved'


def test_java_same_site_on_different_waiters_keeps_independent_accounting():
    name='monitor contention with owner Worker (12) at void foo() waiters=1 blocking from foo'
    first=cause('lock_contention',thread_id=7);first['trace_markers']=[marker(name=name)]
    extra=cause('android_monitor_wait',thread_id=10);extra['trace_markers']=[marker(tid=10,name=name)]
    output=append_explanations([first],[extra],context=frame_context())
    assert len(output)==2 and all(row['root_cause_id']=='java_monitor' for row in output)
    assert [row['root_cause_scope'] for row in output]==['frame_thread','blocking_dependency']
    assert all(len(row['lock_events'])==1 for row in output)


def test_primary_lock_kind_from_its_hypothesis_uses_the_same_registry_as_markers():
    context=frame_context()
    context['hypotheses']=[dict(mechanism='lock_contention',wait_detail=dict(lock_kind='art_runtime_lock'))]
    first=cause('lock_contention');first.pop('trace_markers')
    extra=cause('android_monitor_wait')
    extra['trace_markers']=[marker(name='Lock contention on InternTable lock (owner tid: 42)')]
    output=append_explanations([first],[extra],context=context)
    assert len(output)==2 and all(row['root_cause_id']=='art_runtime_lock' for row in output)
    assert output[0]['root_cause']=='lock_contention' and output[0]['impact_duration_ms']==4
    assert 'lock_group' not in output[0] and output[1].get('lock_group')


def test_same_root_collects_distinct_requests_in_details_for_known_scope():
    first=cause('network_wait',thread_id=7,request_id='one')
    extra=cause('network_wait',thread_id=8,request_id='two');extra['trace_markers']=[marker(tid=8)]
    output=append_explanations([first],[extra],context=frame_context())
    assert len(output)==1 and output[0]['request_ids']==['one','two']


def test_distinct_java_lock_groups_keep_their_own_measurements():
    first=cause('android_monitor_wait',thread_id=7)
    extra=cause('android_monitor_wait',thread_id=8)
    first['trace_markers']=[marker(name='monitor contention at foo() waiters=1')]
    extra['trace_markers']=[marker(tid=8,name='monitor contention at bar() waiters=2')]
    output=append_explanations([first],[extra],context=frame_context())
    assert len(output)==2 and all(row['root_cause_id']=='java_monitor' for row in output)
    assert all(len(row['lock_events'])==1 and row.get('lock_group') for row in output)
    assert [row['impact_duration_ms'] for row in output]==[4,4]
    assert append_explanations(output,[],context=frame_context())==output


def test_problem_summary_counts_shared_conclusion_once():
    from perfsage.vnext.problem_overview import cause_summary
    rows=append_explanations([cause(thread_id=7)],[cause('blocker_gc_pause',thread_id=10)],context=frame_context())
    summary=cause_summary(frame_context(),dict(root_cause='gc_pause',analysis_results=rows),
        dict(status='supported',mechanism='gc_pause',candidate_impact_ns=4_000_000))
    assert len(summary)==1


@pytest.mark.parametrize('raw,kind,expected',[
    ('blocker_runtime_gc_pause','','gc_pause'),
    ('blocker_pre_frame:blocker_runtime_gc_pause','','gc_pause'),
    ('scheduler_repeated_art_runtime_lock_abc','art_runtime_lock','art_runtime_lock'),
    ('java_lock_abc','java_monitor','java_monitor'),
    ('pre_frame:cpu_scheduling_delay','','cpu_scheduling_delay'),
    ('phase_work_abc','','phase_function_load'),
    ('rare_work_abc','','rare_function_load'),
])
def test_native_registry_is_shared_and_canonical_ids_are_stable(raw,kind,expected):
    from perfsage.analysis.conclusion_merge import canonical_identity
    canonical,scope=canonical_identity(raw,kind,participant=True)
    assert (canonical,scope)==(expected,'frame_thread')
    assert canonical_identity(canonical,kind,participant=True)==(canonical,scope)


def test_pre_frame_activity_does_not_claim_current_frame_causality():
    extra=cause('pre_frame:gc_pause',thread_id=7,analysis_context='pre_frame')
    output=append_explanations([cause(thread_id=7)],[extra],context=frame_context())
    assert len(output)==1 and output[0]['root_cause_scope']=='frame_thread'
    assert output[0]['merged_explanations'][0]['analysis_context']=='pre_frame'
    assert output[0]['merged_explanations'][0]['root_cause_scope']=='unresolved'


def test_supplementary_state_keeps_its_own_recursive_dependency():
    context=frame_context()
    context['hypotheses']=[dict(mechanism='sleep_dependency',sleep_detail=dict(blocker_thread_id=10,
        root_cause=dict(mechanism='gc_pause')))]
    extra=cause('scheduler_state_sleep',state_hypothesis=dict(mechanism='sleep_dependency',
        sleep_detail=dict(blocker_thread_id=11,root_cause=dict(mechanism='jit_compile'))))
    output=append_explanations([],[extra],context=context)
    assert output[0]['root_cause_id']=='jit_compile'
    assert output[0]['root_cause_thread_id']==11 and output[0]['root_cause_scope']=='blocking_dependency'


def test_compact_external_summary_preserves_causal_scope_and_original_identity():
    from perfsage.vnext.external_report import _frame_summary
    rows=append_explanations([cause(thread_id=7)],[cause('blocker_gc_pause',thread_id=10)],context=frame_context())
    summary=_frame_summary(dict(frame_key='one',target=dict(root_cause='gc_pause',analysis_results=rows)))
    projected=summary['target']['analysis_results']
    assert len(projected)==1
    assert projected[0]['root_cause_scopes']==['frame_thread','blocking_dependency']
    assert 'blocker_gc_pause' in projected[0]['original_root_cause_ids']


def test_promoted_generic_root_closes_previously_distinct_groups_and_is_idempotent():
    from perfsage.analysis.conclusion_merge import merge_conclusions
    first=dict(root_cause='original primary',root_cause_id='function_load',rank=1,
        primary_function='JSON.parse',primary_function_markers=[marker(name='JSON.parse')],
        impact_duration_ms=3,state_hypothesis=dict(mechanism='function_load'))
    specific=cause('json_parse',network_detail=dict(request_id='different investigation'))
    specific['trace_markers']=[marker(start=10_000_000,name='JSON.parse')]
    promoter=cause('json_parse');promoter['trace_markers']=[marker(name='JSON.parse')]
    output=merge_conclusions([first,specific,promoter])
    assert len(output)==1 and output[0]['root_cause_id']=='json_parse'
    assert output[0]['root_cause']=='original primary' and output[0]['impact_duration_ms']==3
    assert merge_conclusions(output)==output


def test_conflicting_request_metadata_does_not_disable_public_id_deduplication():
    first=cause('network_wait',request_id='one',network_detail=dict(request_id='nested'))
    extra=cause('network_wait',request_id='two')
    output=append_explanations([first],[extra])
    assert len(output)==1 and output[0]['request_ids']==['one','two']
    assert output[0]['network_detail']==first['network_detail']


def test_same_id_is_preserved_for_each_separate_frame():
    from perfsage.analysis.conclusion_merge import merge_conclusions
    assert len(merge_conclusions([cause()]))==len(merge_conclusions([cause()]))==1
