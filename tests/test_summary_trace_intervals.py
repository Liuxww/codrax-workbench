"""Target frames own investigations and may reuse aligned Trace materials."""
from pathlib import Path
import json

import pytest

from perfsage import native_unit
from perfsage.vnext import summary_framewise as module


SECOND=1_000_000_000


def context(target='s',baseline='b',*,basis='paired_key_events'):
    def window(source,thread,start,end):
        return dict(source_id=source,thread_id=thread,start_ns=start*SECOND,end_ns=end*SECOND,
                    trace_start_ns=0,trace_end_ns=10*SECOND)
    return dict(schema='aligned-trace-context/1',basis=basis,
        target=window(target,10,1,2),baseline=window(baseline,20,3,4) if baseline else None)


def owner(tmp_path,*,paired=True,count=2):
    sources=[]
    for side,sid in [('target','s')]+([('baseline','b')] if paired else []):
        trace=tmp_path/(sid+'.ftrace');trace.write_text('saved Trace',encoding='utf-8')
        sources.append(dict(source_id=sid,side=side,path=str(trace),format='text_ftrace',
            test_case_name='Case',test_case_execution_id='execution-A',display_execution_id='real-A',
            trace_start_ns=0,trace_end_ns=10*SECOND))
    exe=tmp_path/'codrax.exe';exe.write_bytes(b'offline fixture')
    rows=[]
    for index in range(count):
        start=1_100_000_000+index*200_000_000
        row=dict(observation_id='f'+str(index),source_id='s',side='target',thread_id=10,
            operation_id='op',start_ns=start,end_ns=start+20_000_000,count=1,
            frame_metrics=dict(vsync_id=800+index),conclusions=[],
            scope=dict(test_case_name='Case',test_case_execution_id='execution-A',
                operation_name='scroll',operation_start_us=500_000,operation_end_us=5_000_000),
            comparison=dict(matched=paired,reference_only=False,codrax_context=context(baseline='b' if paired else None)))
        if paired:
            row['baseline']=dict(observation_id='b'+str(index),source_id='b',side='baseline',
                thread_id=20,start_ns=start+2*SECOND,end_ns=start+2*SECOND+20_000_000,
                frame_metrics=dict(vsync_id=700+index),conclusions=[],
                scope=dict(test_case_name='Case',test_case_execution_id='execution-A',
                    operation_name='scroll',operation_start_us=2_500_000,operation_end_us=6_000_000))
        rows.append(row)
    facts=tmp_path/'facts.jsonl'
    facts.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
    result=module.FramewisePlan(tmp_path,dict(sources=sources),
        dict(operation_id='op',atom_scene_operation='scroll',has_baseline=paired,target_count=count),
        facts,[dict(id='fixture',path=str(exe),runtime_args=[])])
    result.finish_unconfirmed('saved review')
    return result


def groups(plan):
    from perfsage.vnext.summary_trace_intervals import plan_interval_groups
    # Consumer contract tests exercise the requested frames directly. Runtime
    # tests below independently cover the existing execution-coverage filter.
    return plan_interval_groups(plan,plan.targets)


@pytest.mark.parametrize('paired',[False,True])
def test_trace_request_directory_names_report_frames_and_reuses_legacy(tmp_path,paired):
    plan=owner(tmp_path,paired=paired,count=1)
    plan.sources['s']['capture_name']=r'uploads\冷启动01.htrace'
    selected,errors=groups(plan)
    assert not errors
    directory,*materials=plan._interval_materials(selected[0])
    suffix=directory.name.rsplit('-',1)[1]
    expected='trace-request-目标VSync-800'
    if paired:expected+='-基线VSync-700'
    assert directory.name==expected+'-'+suffix
    capture_name='trace-request-target-冷启动01.htrace'+('-baseline-b.ftrace' if paired else '')
    capture=directory.with_name(capture_name+'-'+suffix)
    capture.mkdir(parents=True)
    assert plan._interval_materials(selected[0])[0]==capture
    legacy=directory.with_name('trace-request-'+suffix)
    legacy.mkdir(parents=True)
    resumed,*old_materials=plan._interval_materials(selected[0])
    assert resumed==legacy and old_materials==materials


def test_aligned_interval_precedes_larger_operation_fallback_for_each_frame(tmp_path):
    plan=owner(tmp_path)
    selected,errors=groups(plan)
    assert not errors and [item['target_ids'] for item in selected]==[['f0'],['f1']]
    group,other=selected
    assert group['frame_ids']==['f0','b0'] and other['frame_ids']==['f1','b1']
    assert group['windows']==other['windows']
    assert group['basis']=='paired_key_events'
    assert [(w['side'],w['start_ns'],w['end_ns']) for w in group['windows']]==[
        ('target',SECOND,2*SECOND),('baseline',3*SECOND,4*SECOND)]
    assert [(w['export_start_ns'],w['export_end_ns']) for w in group['windows']]==[
        (800_000_000,2_200_000_000),(2_800_000_000,4_200_000_000)]


def test_padding_is_clamped_independently_to_each_original_trace(tmp_path):
    plan=owner(tmp_path)
    for row in plan.rows.values():
        if row['side']!='target':continue
        value=row['comparison']['codrax_context']
        value['target'].update(trace_start_ns=950_000_000,trace_end_ns=2_050_000_000)
        value['baseline'].update(trace_start_ns=2_900_000_000,trace_end_ns=4_100_000_000)
    selected,errors=groups(plan)
    assert not errors
    assert [(w['export_start_ns'],w['export_end_ns']) for w in selected[0]['windows']]==[
        (950_000_000,2_050_000_000),(2_900_000_000,4_100_000_000)]


@pytest.mark.parametrize('baseline_available',[True, False])
def test_behavior_gap_keeps_same_operation_search_without_confirming_frame(tmp_path,baseline_available):
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow

    plan=owner(tmp_path,count=1)
    plan.rows['f0']['comparison'].update(matched=False,codrax_context=context(baseline=None))
    plan.operation['baseline_count']=0
    bounds={'s':(SECOND,2*SECOND),'b':(3*SECOND,4*SECOND)}
    observed=bounds if baseline_available else {'s':bounds['s']}
    flow=dict(stages=[],windows={},executions=[dict(execution_id='execution-A',frame_refs={'target':['f0']},
        observed_windows=observed,operation_windows=bounds,paired_sources={'target':'s','baseline':'b'})])
    scoped=limit_to_comparable_flow(plan,flow,allow_operation_search=True)
    scoped.use_native_matching(persist=False)
    from perfsage.vnext.summary_trace_intervals import plan_interval_groups
    selected,errors=plan_interval_groups(scoped._interval_inputs(),scoped.targets)
    assert not errors
    group,=selected
    assert group['basis']==('same_execution_operation' if baseline_available else 'frame')
    assert not group.get('comparable_stage')
    assert group['frame_ids']==['f0']
    expected=[('target',SECOND,1_320_000_000)]
    request_dir=scoped._interval_materials(group)[0]
    expected_frames='目标VSync-800'+('-基线VSync-未记录' if baseline_available else '')
    assert request_dir.name.startswith('trace-request-'+expected_frames+'-')
    if baseline_available:
        expected.append(('baseline',3*SECOND,3_320_000_000))
    assert [(w['side'],w['export_start_ns'],w['export_end_ns']) for w in group['windows']]==expected
    assert not scoped.candidates


@pytest.mark.parametrize('baseline_end,saved_reference',[
    (3_420_000_000,False),(4_050_000_000,False),(3_420_000_000,True)],
    ids=['disjoint','padding_only','saved_reference'])
def test_focused_frame_without_common_events_searches_observed_baseline_operation(
        tmp_path,monkeypatch,baseline_end,saved_reference):
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow

    plan=owner(tmp_path,count=1)
    plan.candidates.clear()
    plan.rows['f0'].update(metric_kind='jank',baseline=None,comparison={})
    operation={'s':(0,2*SECOND),'b':(3*SECOND,4_500_000_000)}
    observed={'s':operation['s'],'b':(3_040_000_000,baseline_end)}
    decision=dict(execution_id='execution-A',reason='aligned_stage_unavailable',
        paired_sources={'target':'s','baseline':'b'},
        operation_windows=operation,observed_windows=observed)
    if saved_reference:
        decision['reference_windows']=observed
    else:
        decision['frame_refs']={'target':['f0']}
    flow=dict(stages=[],windows={},executions=[decision])
    scoped=limit_to_comparable_flow(plan,flow,allow_operation_search=True,allow_reference_work=saved_reference)
    scoped.use_native_matching(persist=False)
    _,calls,_=stub_codrax(monkeypatch)

    frame,=scoped.run(None,lambda:False)

    packet,=calls
    assert packet['analysis_task']=='trace_difference_analysis'
    target,baseline=packet['clips']
    assert (target['source_id'],target['start_ns'],target['end_ns'])==('s',900_000_000,1_320_000_000)
    assert (baseline['source_id'],baseline['start_ns'],baseline['end_ns'])==('b',*observed['b'])
    assert frame['context_basis']=='operation_reference' and not frame['baseline_frames']
    assert '结论限于参考级观察' in packet['question']
    scoped.directory=tmp_path/'resume'
    scoped.directory.mkdir()
    old=dict(frame,context_basis='frame',windows=frame['windows'][:1])
    scoped.restore_frame_reports({'f0':old},cancelled=lambda:False)
    assert not scoped.completed_frames
    scoped.restore_frame_reports({'f0':dict(frame,context_basis='same_execution_operation')},cancelled=lambda:False)
    assert not scoped.completed_frames
    scoped.restore_frame_reports({'f0':frame},cancelled=lambda:False)
    assert set(scoped.completed_frames)=={'f0'}


def test_same_operation_covered_sources_dispatch_without_event_or_frame_pair(tmp_path,monkeypatch):
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow, operation_trace_comparable
    plan=owner(tmp_path,count=1)
    plan.candidates.clear()
    plan.rows['f0'].update(metric_kind='jank',baseline=None,comparison={})
    bounds={'s':(SECOND,2*SECOND),'b':(3*SECOND,4*SECOND)}
    execution=dict(execution_id='execution-A',source_ids={'target':['s'],'baseline':['b']},
                   observed_windows=bounds,operation_windows=bounds,frame_refs={'target':['f0']})
    assert operation_trace_comparable(execution)
    scoped=limit_to_comparable_flow(plan,dict(stages=[],windows={},executions=[execution]),allow_operation_search=True)
    scoped.use_native_matching(persist=False)
    _,calls,_=stub_codrax(monkeypatch)
    frame,=scoped.run(None,lambda:False)
    packet,=calls
    assert packet['analysis_task']=='trace_difference_analysis'
    assert packet['clips'][1]['source_id']=='b' and 'comparison.target_frame_vsync=800' in packet['question']
    assert frame['context_basis']=='operation_reference' and not frame['baseline_frames']


@pytest.mark.parametrize('fragment_field,coverage',[
    ('fragment_reference_ranges','unique'),('fragment_comparisons','unique'),
    ('fragment_reference_ranges','outside'),('fragment_reference_ranges','ambiguous'),
    ('fragment_comparisons','query_loss'),('fragment_comparisons','capture_loss')])
def test_focused_frame_uses_unique_covered_fragment_without_common_events(
        tmp_path,monkeypatch,fragment_field,coverage):
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow

    plan=owner(tmp_path,count=1)
    plan.candidates.clear()
    plan.rows['f0'].update(metric_kind='jank',baseline=None,comparison={})
    operation={'s':(0,2*SECOND),'b':(2*SECOND,4*SECOND)}
    fragments={'s':(SECOND,1_250_000_000),'b':(3*SECOND,3_250_000_000)}
    if coverage=='outside':
        fragments={'s':(SECOND,1_100_000_000),'b':(3*SECOND,3_100_000_000)}
    part=dict(execution_id='execution-A',paired_sources={'target':'s','baseline':'b'},
              operation_windows=operation,observed_windows=fragments)
    if fragment_field=='fragment_reference_ranges':
        part['reference_windows']=fragments
    if coverage=='query_loss':
        part.update(reason='trace_loss_observed',coverage_gaps={'baseline':{'b':'trace_loss_observed'}})
    elif coverage=='capture_loss':
        part.update(reason='aligned_stage_unavailable',behavior={'captures':[
            {'source_id':'s','side':'target','trace_integrity':{'status':'loss_observed'}},
            {'source_id':'b','side':'baseline','trace_integrity':{'status':'not_reported'}}]})
    parts=[part]
    observed=dict(operation)
    if coverage=='ambiguous':
        trace_path=tmp_path/'b2.ftrace'
        trace_path.write_text('second baseline fragment',encoding='utf-8')
        plan.sources['b2']=dict(plan.sources['b'],source_id='b2',path=str(trace_path))
        observed['b2']=operation['b']
        other={'s':fragments['s'],'b2':fragments['b']}
        parts.append(dict(part,paired_sources={'target':'s','baseline':'b2'},
            operation_windows={'s':operation['s'],'b2':operation['b']},
            observed_windows=other,reference_windows=other))
    decision=dict(execution_id='execution-A',reason='fragment_stage_unverified',
        frame_refs={'target':['f0']},source_ids={'target':['s'],'baseline':[sid for sid in observed if sid!='s']},
        observed_windows=observed,operation_windows=observed,**{fragment_field:parts})
    flow=dict(stages=[],windows={},executions=[decision])
    scoped=limit_to_comparable_flow(plan,flow,allow_operation_search=True,
                                    allow_reference_work=fragment_field=='fragment_reference_ranges')
    scoped.use_native_matching(persist=False)
    _,calls,_=stub_codrax(monkeypatch)

    frame,=scoped.run(None,lambda:False)

    packet,=calls
    if coverage=='unique':
        assert packet['analysis_task']=='trace_difference_analysis'
        baseline=packet['clips'][1]
        assert (baseline['source_id'],baseline['start_ns'],baseline['end_ns'])==('b',*fragments['b'])
        assert frame['context_basis']=='operation_reference' and not frame['baseline_frames']
    else:
        assert packet['analysis_task']=='single_trace_interval_analysis'
        assert [clip['side'] for clip in packet['clips']]==['target']


@pytest.mark.parametrize('scenario',[None,'catalogue_gap','missing_execution','foreign_execution',
    'application_mismatch','missing_window','uncovered_baseline','disjoint','reference','key_event_reference','no_frame','partial'])
def test_focused_search_without_paired_sources_preserves_saved_frame_pair(tmp_path,monkeypatch,scenario):
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow

    plan=owner(tmp_path)
    plan.rows['f1']['comparison'].update(matched=False,codrax_context=context(baseline=None))
    plan.candidates.pop('f1')
    observed={'s':(SECOND,2*SECOND),'b':(3*SECOND,4*SECOND)}
    decision=dict(execution_id='execution-A',reason='aligned_stage_unavailable',
        observed_windows=observed,frame_refs={'target':['f0','f1']})
    if scenario=='catalogue_gap':
        decision.update(reason='operation_window_unavailable',missing_side='baseline')
    elif scenario=='missing_execution':
        decision.update(reason='missing_execution',missing_side='baseline')
    elif scenario=='foreign_execution':
        plan.sources['b']['test_case_execution_id']='other-execution'
    elif scenario=='application_mismatch':
        decision.update(reason='application_mismatch',source_ids={'target':['s'],'baseline':['b']})
    elif scenario=='missing_window':
        plan.rows['f0']['comparison']['codrax_context']['baseline']=None
    elif scenario=='uncovered_baseline':
        observed['b']=(3_500_000_000,4*SECOND)
    elif scenario=='disjoint':
        plan.rows['b0'].update(start_ns=4*SECOND,end_ns=4*SECOND+1)
    elif scenario in ('reference','key_event_reference','no_frame','partial'):
        comparison=plan.rows['f0']['comparison']
        if scenario!='key_event_reference':
            comparison['codrax_context']['basis']='same_execution_operation'
        if scenario!='partial':
            comparison.update(matched=False,reference_only=True)
            comparison['codrax_context']['baseline_frame_confirmed']=False
        if scenario=='no_frame':
            plan.candidates.pop('f0')
        if scenario=='partial':
            plan.rows['b0']['end_ns']=4*SECOND+1

    scoped=limit_to_comparable_flow(plan,dict(stages=[],windows={},executions=[decision]),allow_operation_search=True)
    scoped.use_native_matching(persist=False)
    _,calls,_=stub_codrax(monkeypatch)
    results=scoped.run(None,lambda:False)
    by_frame={packet['frame']:packet for packet in calls}
    assert set(by_frame)=={'f0','f1'}
    assert by_frame['f1']['analysis_task']=='single_trace_interval_analysis'
    assert results[1]['baseline_frames']==[]
    if scenario in ('reference','key_event_reference','no_frame','partial'):
        assert by_frame['f0']['analysis_task']=='trace_difference_analysis'
        assert results[0]['context_basis']=='operation_reference'
        assert '结论限于参考级观察' in by_frame['f0']['question']
        assert '沿用已核验且完整覆盖的基线帧' not in by_frame['f0']['question']
    elif scenario not in (None,'catalogue_gap'):
        assert by_frame['f0']['analysis_task']=='single_trace_interval_analysis'
        assert results[0]['matching_review']['decision']=='insufficient'
    else:
        assert by_frame['f0']['analysis_task']=='trace_difference_analysis'
        assert {clip['source_id']:(clip['start_ns'],clip['end_ns']) for clip in by_frame['f0']['clips']}==observed
        assert results[0]['context_basis']=='paired_frame'
        assert results[0]['matching_review']['decision']=='retain'
        assert results[0]['baseline_frames'][0]['observation_id']=='b0'
        assert not scoped.admitted_stages and scoped.operation['baseline_count']==0
        old=dict(results[0],windows=results[0]['windows'][:1])
        scoped.directory=tmp_path/'resume'
        scoped.directory.mkdir()
        scoped.restore_frame_reports({'f0':old,'f1':results[1]},cancelled=lambda:False)
        assert set(scoped.completed_frames)=={'f1'}
        scoped.restore_frame_reports({'f0':results[0]},cancelled=lambda:False)
        assert set(scoped.completed_frames)=={'f0','f1'}


def test_focused_target_inside_stage_retains_its_baseline_outside_stage(tmp_path):
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow

    plan=owner(tmp_path,count=1)
    stages={'s':(SECOND,2*SECOND),'b':(3_600_000_000,4*SECOND)}
    flow=dict(windows={sid:[span] for sid,span in stages.items()},
        stages=[dict(windows=stages,execution_id='execution-A',index=0)],
        executions=[dict(execution_id='execution-A',observed_windows={'s':stages['s'],'b':(3*SECOND,4*SECOND)},
            frame_refs={'target':['f0']})])
    scoped=limit_to_comparable_flow(plan,flow,allow_operation_search=True)
    scoped.use_native_matching(persist=False)
    selected,errors=groups(scoped)
    assert not errors
    group,=selected
    assert group['basis']=='paired_frame' and not group.get('comparable_stage')
    assert group['frame_ids']==['f0','b0']
    assert group['windows'][1]['start_ns']==3*SECOND
    assert scoped.admitted_stages==flow['stages'] and scoped.operation['baseline_count']==0


def test_different_source_pairs_split_calls_instead_of_attaching_multiple_traces(tmp_path):
    plan=owner(tmp_path)
    other=tmp_path/'s2.ftrace';other.write_text('other saved Trace',encoding='utf-8')
    plan.sources['s2']=dict(plan.sources['s'],source_id='s2',path=str(other))
    plan.rows['f1']['source_id']='s2'
    plan.rows['f1']['comparison']['codrax_context']['target']['source_id']='s2'
    selected,errors=groups(plan)
    assert not errors and len(selected)==2
    assert {tuple(g['target_ids']) for g in selected}=={('f0',),('f1',)}
    for group in selected:
        assert len(group['windows'])==2
        assert [w['side'] for w in group['windows']]==['target','baseline']
        identity=group['target_ids'][0]
        assert group['windows'][0]['source_id']==plan.rows[identity]['source_id']


@pytest.mark.parametrize('basis',['paired_key_events','same_execution_operation','original_traces'])
def test_cross_execution_pair_is_rejected_before_any_export(tmp_path,basis):
    plan=owner(tmp_path)
    for identity in plan.targets:plan.rows[identity]['comparison']['codrax_context']['basis']=basis
    plan.sources['b']['test_case_execution_id']='execution-B'
    selected,errors=groups(plan)
    assert not selected and set(errors)=={'f0','f1'}


def test_context_cannot_borrow_another_trace_as_the_frame_source(tmp_path):
    plan=owner(tmp_path)
    plan.sources['foreign']=dict(plan.sources['s'],source_id='foreign')
    plan.rows['f0']['comparison']['codrax_context']['target']['source_id']='foreign'
    selected,errors=groups(plan)
    assert 'f0' in errors
    assert all('f0' not in group['target_ids'] for group in selected)


def test_single_trace_uses_actual_frames_without_aligned_or_operation_bounds(tmp_path):
    plan=owner(tmp_path,paired=False)
    for row in plan.rows.values():
        row.pop('comparison',None);row['scope'].pop('operation_start_us');row['scope'].pop('operation_end_us')
    selected,errors=groups(plan)
    assert not errors and len(selected)==2
    for group in selected:
        assert group['basis']=='frame'
        window,=group['windows']
        row=plan.rows[group['target_ids'][0]]
        assert (window['start_ns'],window['end_ns'])==(row['start_ns'],row['end_ns'])
        assert (window['export_start_ns'],window['export_end_ns'])==(row['start_ns']-200_000_000,row['end_ns']+200_000_000)


def test_explicit_original_trace_pair_without_alignment_uses_target_frames(tmp_path):
    plan=owner(tmp_path)
    plan.use_native_matching(persist=False)
    for source in plan.sources.values():source.pop('test_case_execution_id')
    for identity in plan.targets:
        value=plan.rows[identity]['comparison']['codrax_context'];value['basis']='original_traces'
        for side in ('target','baseline'):value[side].update(start_ns=0,end_ns=10*SECOND)
    selected,errors=groups(plan)
    assert not errors and len(selected)==2
    assert all(group['basis']=='frame' and len(group['windows'])==1 for group in selected)


def test_same_operation_pair_with_partial_baseline_frame_uses_dual_reference(tmp_path):
    plan=owner(tmp_path,count=1)
    plan.use_native_matching(persist=False)
    value=plan.rows['f0']['comparison']['codrax_context']
    value['basis']='same_execution_operation'
    value['baseline']['end_ns']=plan.rows['b0']['end_ns']-1

    selected,errors=groups(plan)

    group,=selected
    assert not errors and group['basis']=='operation_reference'
    assert group['frame_ids']==['f0','b0']
    assert len(group['windows'])==2


def test_original_trace_basis_cannot_claim_full_capture_for_partial_materials(tmp_path):
    plan=owner(tmp_path)
    for identity in plan.targets:plan.rows[identity]['comparison']['codrax_context']['basis']='original_traces'
    selected,errors=groups(plan)
    if errors:
        assert not selected and set(errors)=={'f0','f1'}
    else:
        assert len(selected)==1
        assert all((w['start_ns'],w['end_ns'])==(w['trace_start_ns'],w['trace_end_ns']) for w in selected[0]['windows'])


@pytest.mark.parametrize('basis',['paired_key_events','same_execution_operation'])
def test_unknown_execution_cannot_claim_an_aligned_or_same_operation_pair(tmp_path,basis):
    plan=owner(tmp_path)
    for source in plan.sources.values():source.pop('test_case_execution_id')
    for identity in plan.targets:plan.rows[identity]['comparison']['codrax_context']['basis']=basis
    selected,errors=groups(plan)
    assert not selected and set(errors)=={'f0','f1'}


@pytest.mark.parametrize('basis',['paired_key_events','same_execution_operation'])
def test_native_verified_identity_is_usable_when_source_descriptors_lack_execution(tmp_path,basis):
    plan=owner(tmp_path)
    for source in plan.sources.values():source.pop('test_case_execution_id')
    for identity in plan.targets:
        plan.rows[identity]['comparison']['codrax_context'].update(
            basis=basis,execution_id='native-verified-execution',operation_key='native-operation-key')
    selected,errors=groups(plan)
    assert not errors and len(selected)==2
    for group in selected:
        assert group['basis']==('paired_key_events' if basis=='paired_key_events' else 'operation_reference')
        assert [window['source_id'] for window in group['windows']]==['s','b']


@pytest.mark.parametrize('side',['s','b'])
def test_native_verified_identity_cannot_override_a_conflicting_source_execution(tmp_path,side):
    plan=owner(tmp_path)
    for source in plan.sources.values():source['test_case_execution_id']='native-verified-execution'
    plan.sources[side]['test_case_execution_id']='foreign-execution'
    for identity in plan.targets:
        plan.rows[identity]['comparison']['codrax_context'].update(
            execution_id='native-verified-execution',operation_key='native-operation-key')
    selected,errors=groups(plan)
    assert not selected and set(errors)=={'f0','f1'}


@pytest.mark.parametrize('field',['execution_id','operation_key'])
def test_different_verified_native_identity_does_not_merge_same_source_windows(tmp_path,field):
    plan=owner(tmp_path)
    for source in plan.sources.values():source.pop('test_case_execution_id')
    for identity in plan.targets:
        plan.rows[identity]['comparison']['codrax_context'].update(
            execution_id='native-verified-execution',operation_key='native-operation-key')
    plan.rows['f1']['comparison']['codrax_context'][field]='different-native-identity'
    selected,errors=groups(plan)
    assert not errors and len(selected)==2
    assert {tuple(group['target_ids']) for group in selected}=={('f0',),('f1',)}


@pytest.mark.parametrize('invalid',[{},[],False,'invalid context'])
def test_malformed_canonical_context_is_not_hidden_by_legacy_fallback(tmp_path,invalid):
    plan=owner(tmp_path)
    for identity in plan.targets:
        plan.rows[identity]['codrax_context']=plan.rows[identity]['comparison']['codrax_context']
        plan.rows[identity]['comparison']['codrax_context']=invalid
    selected,errors=groups(plan)
    assert not selected and set(errors)=={'f0','f1'}


def test_saved_operation_bounds_alone_do_not_make_a_comparable_stage(tmp_path):
    plan=owner(tmp_path)
    for identity in plan.targets:plan.rows[identity]['comparison'].pop('codrax_context')
    selected,errors=groups(plan)
    assert not errors and len(selected)==2
    assert all(group['basis']=='frame' and len(group['windows'])==1 for group in selected)


def test_missing_original_trace_bounds_rejects_legacy_operation_fallback(tmp_path):
    plan=owner(tmp_path)
    for identity in plan.targets:plan.rows[identity]['comparison'].pop('codrax_context')
    for source in plan.sources.values():source.pop('trace_start_ns');source.pop('trace_end_ns')
    selected,errors=groups(plan)
    assert not selected and set(errors)=={'f0','f1'}


@pytest.mark.parametrize('field,value',[
    ('test_case_execution_id','another-execution'),('test_case_name','Other Case'),('operation_name','other-operation'),
])
def test_legacy_operation_fallback_cannot_borrow_other_execution_or_operation(tmp_path,field,value):
    plan=owner(tmp_path)
    for identity in plan.targets:
        plan.rows[identity]['comparison'].pop('codrax_context')
        plan.rows[identity]['scope'][field]=value
    selected,errors=groups(plan)
    assert not selected and set(errors)=={'f0','f1'}


def test_same_trace_interval_keeps_distinct_frame_threads(tmp_path):
    plan=owner(tmp_path)
    plan.rows['f1']['thread_id']=11;plan.rows['b1']['thread_id']=21
    value=plan.rows['f1']['comparison']['codrax_context']
    value['target']['thread_id']=11;value['baseline']['thread_id']=21
    selected,errors=groups(plan)
    assert not errors and [item['target_ids'] for item in selected]==[['f0'],['f1']]
    assert [item['windows'][0]['thread_id'] for item in selected]==[10,11]


def test_interval_for_another_frame_is_rejected_instead_of_exported(tmp_path):
    plan=owner(tmp_path)
    for identity in plan.targets:
        plan.rows[identity]['comparison']['codrax_context']['target'].update(start_ns=5*SECOND,end_ns=6*SECOND)
    selected,errors=groups(plan)
    assert not selected and set(errors)=={'f0','f1'}


def test_padding_cannot_make_a_foreign_event_interval_own_the_frame(tmp_path):
    plan=owner(tmp_path)
    plan.rows['f0']['comparison']['codrax_context']['target']['start_ns']=1_250_000_000
    selected,errors=groups(plan)
    assert 'f0' in errors
    assert all('f0' not in group['target_ids'] for group in selected)


def stub_codrax(monkeypatch,*,missing=0,fail_export=False,answers=(),captured=None):
    exports=[];calls=[];commands=[]
    def export(source,path,start_ns,end_ns,**options):
        exports.append((source['source_id'],start_ns,end_ns))
        if fail_export:raise RuntimeError('native export rejected the requested source window')
        Path(path).parent.mkdir(parents=True,exist_ok=True)
        Path(path).write_text('bounded interval',encoding='utf-8')
        return dict(start_ns=start_ns,end_ns=end_ns,complete=True)
    def invoke(endpoint,directory,packet,timeout,cancelled,*,argument_builder,**options):
        if captured is not None:
            for clip in packet['clips']:
                captured[clip['path']]=Path(clip['path']).read_bytes()
        calls.append(packet)
        assert timeout is None
        commands.append(argument_builder(endpoint,packet,directory/'report.html',directory/'report.md',directory/'request.json'))
        assert options['endpoint_admitted'] is True
        if len(calls)<=missing:raise RuntimeError('no answer')
        md=directory/'report.md';html=directory/'report.html'
        answer=answers[len(calls)-1] if len(calls)<=len(answers) else 'Independent frame explanation'
        md.write_text('# 回答\n\n'+answer,encoding='utf-8')
        html.write_text('<body><h1>回答</h1><p>Independent frame explanation</p></body>',encoding='utf-8')
        return dict(markdown_path=str(md),html_path=str(html),markdown_sha256=module.digest(md),html_sha256=module.digest(html))
    monkeypatch.setattr(module,'export_window',export)
    monkeypatch.setattr(module,'export_windows',lambda source,windows,**options:
        [export(source,path,start,end,**options) for path,start,end in windows])
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    return exports,calls,commands


def test_successful_interval_commits_before_cache_release_and_can_resume(tmp_path,monkeypatch):
    from perfsage.vnext import agent_report
    plan=owner(tmp_path,paired=False,count=1)
    exports,calls,_=stub_codrax(monkeypatch)
    invoke=agent_report.invoke_report
    def with_scratch(endpoint,directory,*args,**kwargs):
        for name in ('blob/session','logs','output'):
            scratch=directory/'.codrax'/name
            scratch.mkdir(parents=True)
            (scratch/'detail.json').write_text('{}')
        return invoke(endpoint,directory,*args,**kwargs)
    monkeypatch.setattr(agent_report,'invoke_report',with_scratch)
    first=plan.run(None,lambda:False)
    [receipt]=(plan.directory/'intervals').glob('*/completed.json')
    assert first[0]['status']=='succeeded' and receipt.is_file()
    assert not (receipt.parent/'target.ftrace').exists()
    assert not list(receipt.parent.rglob('detail.json'))
    assert 'frames' not in json.loads((plan.directory/'frame-progress.json').read_bytes())
    calls.clear()
    exports.clear()
    resumed=owner(tmp_path,paired=False,count=1)
    resumed.resume_investigation=True
    resumed.restore_frame_reports({},cancelled=lambda:False)
    results=resumed.run(None,lambda:False)
    assert not calls and not exports
    assert results[0]['answer_markdown']==first[0]['answer_markdown']


def test_invocation_preserves_cited_exports_and_raw_selection_receipts(tmp_path):
    scratch=tmp_path/'.codrax'
    blob=scratch/'blob'/'session'
    blob.mkdir(parents=True)
    names=['query-html.json','query-md.json','query-root.json','trace-frame-selection-receipt.json']
    for name in [*names,'unused.json']:(blob/name).write_text('original')
    for document,name in zip(('report.html','report.md','root-causes.json'),names):
        (tmp_path/document).write_text(str(blob/name),encoding='utf8')
    module._release_invocation_cache(scratch)
    assert not (blob/'unused.json').exists()
    assert all((blob/name).read_text()=='original' for name in names)


def test_failed_attempt_cache_stays_available_when_retry_succeeds(tmp_path,monkeypatch):
    from perfsage.vnext import agent_report
    plan=owner(tmp_path,paired=False,count=1)
    stub_codrax(monkeypatch,missing=1)
    invoke=agent_report.invoke_report
    logs=[]
    def with_log(endpoint,directory,*args,**kwargs):
        log=directory/'.codrax'/'logs'/'tool.log'
        log.parent.mkdir(parents=True)
        log.write_text(directory.name)
        logs.append(log)
        return invoke(endpoint,directory,*args,**kwargs)
    monkeypatch.setattr(agent_report,'invoke_report',with_log)
    [result]=plan.run(None,lambda:False)
    assert result['status']=='succeeded'
    assert logs[0].read_text()=='attempt-1' and not logs[1].exists()


def test_sys_window_with_an_undecodable_event_reaches_interval_agent(tmp_path,monkeypatch):
    from test_sys_native_facts import capture
    from perfsage.native_trace_text import export_window

    plan=owner(tmp_path,paired=False,count=1)
    source=capture(tmp_path/'target.sys',[
        (100_000_000,'print',10,dict(buf='B|10|draw')),
        (110_000_000,'custom_event',10,dict(value=7)),
        (120_000_000,'print',10,dict(buf='E')),
    ])
    source.write_bytes(source.read_bytes().replace(b'value; offset:8;',b'value; offset:9;'))
    plan.sources['s'].update(path=str(source),format='openharmony_sys')
    captured={}
    _,calls,_=stub_codrax(monkeypatch,captured=captured)
    monkeypatch.setattr(module,'export_window',export_window)

    result=plan.run(None,lambda:False)
    assert len(result)==1 and {row['status'] for row in result}=={'succeeded'}
    packet,=calls
    clip,=packet['clips']
    assert clip['export_receipt']['malformed_events']==1
    assert '跳过 1 条无法解码的事件' in packet['question']
    assert b'B|10|draw' in captured[clip['path']]
    assert not Path(clip['path']).exists()


def test_shared_interval_exports_once_but_dispatches_each_frame(tmp_path,monkeypatch):
    plan=owner(tmp_path);exports,calls,commands=stub_codrax(monkeypatch)
    plan.targets.append('f0')
    progress=[];plan.frame_observer=lambda rows:progress.append([r['target_observation_id'] for r in rows])
    result=plan.run(None,lambda:False)
    assert len(calls)==2 and len(exports)==2
    assert [r['target_observation_id'] for r in result]==['f0','f1']
    assert {r['status'] for r in result}=={'succeeded'}
    assert len({r['comparison_id'] for r in result})==2
    assert len({r['investigation_id'] for r in result})==2
    assert len({r['report']['html_path'] for r in result})==2
    assert [r['matching_review']['target_observation_id'] for r in result]==['f0','f1']
    assert [r['baseline_frames'][0]['observation_id'] for r in result]==['b0','b1']
    assert progress[-1]==['f0','f1']
    assert sorted(packet['frames'] for packet in calls)==[['f0'],['f1']]
    assert {clip['source_id'] for clip in calls[0]['clips']}=={'s','b'}
    assert [clip['path'] for clip in calls[0]['clips']]==[clip['path'] for clip in calls[1]['clips']]
    assert not list((plan.directory/'intervals').rglob('*.ftrace'))
    for args in commands:
        assert '--request' in args and '--htrace' not in args
        assert not any('frame-comparison' in arg for arg in args)
        assert all(source['path'] not in args for source in plan.sources.values())


def test_shared_source_keeps_separate_target_and_baseline_clip_paths(tmp_path,monkeypatch):
    plan=owner(tmp_path)
    plan.sources['b']['path']=plan.sources['s']['path']
    for identity in plan.targets:
        plan.rows[identity]['comparison']['codrax_context']['baseline'].update(start_ns=SECOND,end_ns=2*SECOND)
        baseline=plan.rows[plan.candidates[identity]]
        baseline['start_ns']-=2*SECOND
        baseline['end_ns']-=2*SECOND
    exports,calls,_=stub_codrax(monkeypatch)

    results=plan.run(None,lambda:False)

    assert len(exports)==2 and len(calls)==2
    assert {row['status'] for row in results}=={'succeeded'}
    paths=[[clip['path'] for clip in packet['clips']] for packet in calls]
    assert paths[0]==paths[1] and paths[0][0]!=paths[0][1]


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
@pytest.mark.parametrize('native_context',[True,False])
def test_retained_frames_have_separate_dual_operation_requests_without_key_events(tmp_path,monkeypatch,platform,native_context):
    from perfsage.native_trace_text import export_windows

    plan=owner(tmp_path)
    bounds={'s':(500_000_000,5*SECOND),'b':(2_500_000_000,6*SECOND)}
    for row in plan.rows.values():
        row['frame_platform']=platform
    for identity in plan.targets:
        comparison=plan.rows[identity]['comparison']
        if native_context:
            value=comparison['codrax_context']
            value.update(basis='same_execution_operation',execution_id='execution-A',operation_key='scroll')
            for side in ('target','baseline'):
                window=value[side]
                window['start_ns'],window['end_ns']=bounds[window['source_id']]
        else:
            comparison.pop('codrax_context')
    for sid,thread in [('s',10),('b',20)]:
        events=[]
        for index,row in enumerate(row for row in plan.rows.values() if row['source_id']==sid):
            marker=(f'H:ReceiveVsync vsyncId:{41+index}' if platform=='harmony'
                    else f'Choreographer#doFrame {41+index}')
            events.extend(((row['start_ns'],f'B|{thread}|{marker}'),(row['end_ns'],'E')))
        if platform=='harmony':
            from test_sys_native_facts import capture
            source=capture(tmp_path/f'{sid}.sys',[(stamp,'print',thread,dict(buf=text)) for stamp,text in events])
            plan.sources[sid].update(path=str(source),format='openharmony_sys')
        else:
            Path(plan.sources[sid]['path']).write_text('# tracer: nop\n'+''.join(
                f'app-{thread} [000] .... {stamp/SECOND:.9f}: tracing_mark_write: {text}\n'
                for stamp,text in events),encoding='utf8')
    plan.use_native_matching(persist=False)
    _,calls,commands=stub_codrax(monkeypatch)
    monkeypatch.setattr(module,'export_windows',export_windows)

    frames=plan.run(None,lambda:False)

    assert sorted(packet['frames'] for packet in calls)==[['f0'],['f1']]
    assert all('--htrace' not in command for command in commands)
    for packet in calls:
        assert packet['analysis_task']=='trace_difference_analysis'
        assert packet['question'].count('沿用已核验且完整覆盖的基线帧')==1
        assert [(w['start_ns'],w['end_ns']) for w in packet['clips']]==list(bounds.values())
        assert all(w['export_receipt']['complete'] and w['export_receipt']['event_count'] for w in packet['clips'])
    assert all(frame['status']=='succeeded' and frame['context_basis']=='same_execution_operation' for frame in frames)
    assert [frame['baseline_frames'][0]['observation_id'] for frame in frames]==['b0','b1']


@pytest.mark.parametrize('paired',[False,True])
def test_frame_dispatch_exports_all_known_windows_once_per_source(tmp_path,monkeypatch,caplog,paired):
    from perfsage.native_trace_text import export_window,export_windows

    plan=owner(tmp_path,paired=paired)
    if paired:
        second=plan.rows['f1']['comparison']['codrax_context']
        second['target']['end_ns']=1_600_000_000
        second['baseline']['end_ns']=3_600_000_000
    else:
        alias=dict(plan.sources['s'],source_id='alias')
        plan.sources['alias']=alias
        plan.rows['f1']['source_id']='alias'
        plan.rows['f1']['comparison']['codrax_context']['target']['source_id']='alias'
    for sid,thread,prefix in [('s',10,1)]+([('b',20,3)] if paired else []):
        Path(plan.sources[sid]['path']).write_text('# tracer: nop\n'+''.join(
            f'worker-{thread} [000] .... {prefix}.{offset:06d}: tracing_mark_write: B|{thread}|draw\n'
            for offset in (100_000,300_000,900_000)),encoding='utf8')
    captured={}
    _,calls,_=stub_codrax(monkeypatch,captured=captured)
    monkeypatch.setattr(module,'export_windows',export_windows)
    monkeypatch.setattr(module,'export_window',lambda *a,**kw:pytest.fail('unexpected individual export'))
    caplog.set_level('INFO',logger='perfsage.native_trace_text')

    result=plan.run(None,lambda:False)
    assert len(calls)==2
    assert {row['status'] for row in result}=={'succeeded'}
    messages=[record.message for record in caplog.records if record.message.startswith('stage=trace_export_batch')]
    assert len(messages)==(2 if paired else 1)
    assert all('windows=2 source_passes=1 scanned_records=4' in message for message in messages)
    for i,packet in enumerate(calls):
        for clip in packet['clips']:
            reference=tmp_path/f"reference-{i}-{clip['side']}.ftrace"
            receipt=export_window(plan.sources[clip['source_id']],reference,clip['export_start_ns'],clip['export_end_ns'])
            assert clip['export_receipt']==receipt
            assert captured[clip['path']]==reference.read_bytes()
            assert not Path(clip['path']).exists()
    assert plan.run(None,lambda:False)==result and len(calls)==2


def test_each_investigation_report_is_navigable(tmp_path,monkeypatch):
    plan=owner(tmp_path);stub_codrax(monkeypatch)
    frames=plan.run(None,lambda:False)
    result=module.assemble_framewise(tmp_path,dict(answer={},display_answer={}),{},frames,plan,True,None,'','')
    html=Path(result['html_path']).read_text('utf-8')
    assert html.count('sandbox="" srcdoc=')==2
    for frame in frames:
        assert frame['comparison_id'] in html
    assert len(result['frame_comparisons'])==2


def test_operation_summary_shows_retained_frame_differences_before_codrax(tmp_path):
    plan=owner(tmp_path,count=3)
    plan.use_native_matching()
    plan.rows['f0']['end_ns']+=12_000_000
    plan.rows['f0']['frame_metrics']['function_name']='relayoutWindow'
    plan.rows['f0']['conclusions']=[dict(root_cause='Java锁竞争')]
    for observation,sleep in (('f0',24),('b0',9)):
        plan.rows[observation]['frame_metrics'].update(scheduler_accounting='main_thread_time',
            scheduler_threads=[dict(role='main',available=True,metrics=[
                dict(name='sleep',value=sleep,unit='ms'),dict(name='io',value=sleep*2,unit='ms')])])
    plan.rows['b1']['end_ns']+=8_000_000
    plan.rows['f1']['frame_metrics']['function_name']='measure'
    plan.rows['f2']['end_ns']+=90_000_000
    plan.reviews['f2']['decision']='reference_only'

    report=module.assemble_framewise(tmp_path,{}, {},[],plan,True,None,'','')
    html=Path(report['html_path']).read_text('utf-8')
    markdown=Path(report['markdown_path']).read_text('utf-8')
    collapsed='<details><summary><h3 style="display:inline">对照帧时长差异</h3></summary>'
    assert html.index('<h2>辅助统计与快速分析</h2>')<html.index('预分析根因统计')<html.index(collapsed)
    assert markdown.index('### 预分析根因统计')<markdown.index('### 对照帧时长差异')
    assert '+12.000 ms' in html and '目标更慢' in html and '目标预分析首因：Java锁竞争' in html
    assert '-8.000 ms' in html and '目标更快' in html and 'measure' in html
    assert '+90.000 ms' not in html
    assert '主线程可中断睡眠 24.000 对 9.000 ms（+15.000 ms）' in html
    assert '+30.000 ms' not in html
    assert '800 / 700' in markdown and '801 / 701' in markdown


def test_prompt_and_preanalysis_use_only_the_investigated_frame_and_its_baseline(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    for identity in plan.targets:plan.rows[identity]['comparison']['quality']='high'
    result=plan.run(None,lambda:False)
    assert len(calls)==len(result)==2
    for packet in calls:
        index=int(packet['frame'][1:])
        text=Path(packet['preanalysis']['path']).read_text('utf-8')
        for vsync in (800+index,700+index):assert '帧号：doFrame '+str(vsync) in text
        assert text.count('## 目标帧')==1 and text.count('## 基线帧')==1
        assert '帧匹配预分析参考' in text and '不是准确率' in text
        assert '目标侧与基线侧的耗时差异' in packet['question']
        assert 'reference_only' not in packet['question']


def test_difference_question_leads_with_target_scene_and_demotes_baseline_frames(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    plan.run(None,lambda:False)
    assert len(calls)==2
    for packet in calls:
        index=int(packet['frame'][1:]);question=packet['question']
        assert question.startswith('你是 Trace 性能分析专家。')
        assert f'目标帧 doFrame {800+index}：线程号' in question
        assert f'基线参考帧（仅供定位） doFrame {700+index}：线程号' in question
        assert 'read_file' not in question
        assert '保存的帧配对' not in Path(packet['preanalysis']['path']).read_text('utf-8')


@pytest.mark.parametrize('baseline_window_available',[True,False])
def test_outside_saved_baseline_does_not_block_interval_request(tmp_path,monkeypatch,baseline_window_available):
    plan=owner(tmp_path,count=1)
    plan.use_native_matching(persist=False)
    plan.rows['b0'].update(start_ns=5*SECOND,end_ns=5*SECOND+20_000_000)
    if not baseline_window_available:
        plan.rows['f0']['comparison']['codrax_context']['baseline']=None
    _,calls,_=stub_codrax(monkeypatch)
    plan.run(None,lambda:False)
    packet,=calls
    question=packet['question']
    if baseline_window_available:
        assert 'comparison.target_frame_vsync=800' in question
        assert '该参考帧未被本次基线裁片完整覆盖' in question
        assert 'time_start=3.000000000，time_end=4.000000000' in question
    else:
        assert len(packet['clips'])==1
        assert 'comparison.target_frame_vsync' not in question


def test_reference_clues_do_not_declare_a_baseline_anchor(tmp_path,monkeypatch):
    plan=owner(tmp_path)
    plan.use_native_matching()
    plan.reviews['f0']['candidate_observation_ids']=['b0','b1']
    plan.reviews['f1']['candidate_observation_ids']=['b1']
    plan.rows['b0']['conclusions']=[dict(root_cause='基线等待',evidence=['基线独有证据'])]
    _,calls,_=stub_codrax(monkeypatch)
    plan.run(None,lambda:False)
    first,second=[packet['question'] for packet in sorted(calls,key=lambda packet:packet['frame'])]
    assert '基线参考帧（仅供定位） doFrame 700：线程号' in first
    assert '基线参考帧（仅供定位） doFrame 701：线程号' in first
    assert '基线独有证据' in first and '基线独有证据' not in second
    assert not any(line.startswith('基线帧 ') for line in first.splitlines())
    assert 'comparison.target_frame_vsync=800，' in first
    assert '基线参考帧（仅供定位）' not in second
    assert '基线帧 doFrame 701：线程号' in second and '详细预分析' not in second.split('基线帧 doFrame 701：线程号')[1]


def test_original_trace_prompt_does_not_assume_event_or_operation_alignment(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    for identity in plan.targets:
        value=plan.rows[identity]['comparison']['codrax_context'];value['basis']='original_traces'
        for side in ('target','baseline'):value[side].update(start_ns=0,end_ns=10*SECOND)
    plan.run(None,lambda:False)
    assert len(calls)==2
    assert all(packet['request_mode']=='single_trace_interval' for packet in calls)
    assert all('缺少已对齐的双侧调查区间' in packet['question'] for packet in calls)


def test_original_trace_prompt_without_baseline_observation_never_claims_alignment(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    plan.candidates.clear()
    for identity in plan.targets:
        plan.reviews[identity].update(decision='insufficient',candidate_observation_id='')
        value=plan.rows[identity]['comparison']['codrax_context'];value['basis']='original_traces'
        for side in ('target','baseline'):value[side].update(start_ns=0,end_ns=10*SECOND)
    result=plan.run(None,lambda:False)
    assert len(calls)==2 and not any(row['baseline_frames'] for row in result)
    assert all(len(packet['clips'])==1 and '基线 Trace 路径' not in packet['question'] for packet in calls)


def test_saved_reference_in_original_traces_dispatches_both_frames(tmp_path,monkeypatch):
    plan=owner(tmp_path,count=1)
    comparison=plan.rows['f0']['comparison']
    comparison.update(matched=False,reference_only=True)
    context=comparison['codrax_context']
    context['basis']='original_traces'
    for side in ('target','baseline'):
        context[side].update(start_ns=0,end_ns=10*SECOND)
    plan.use_native_matching()
    _,calls,_=stub_codrax(monkeypatch)
    frame,=plan.run(None,lambda:False)
    packet,=calls
    assert packet['analysis_task']=='trace_difference_analysis'
    assert [(clip['side'],clip['start_ns']) for clip in packet['clips']]==[
        ('target',plan.rows['f0']['start_ns']),('baseline',plan.rows['b0']['start_ns'])]
    assert frame['baseline_frames'][0]['vsync_id']==700
    assert frame['context_basis']=='operation_reference' and 'baseline' not in packet['frame_scope']


def test_focused_single_window_recovers_saved_operation_reference(tmp_path,monkeypatch):
    from perfsage.vnext.operation_execution_flow import limit_to_comparable_flow
    plan=owner(tmp_path,count=1)
    row=plan.rows['f0']
    row.update(metric_kind='jank',comparison=dict(matched=False,reference_only=True))
    base=plan.rows['b0']
    plan.saved_operation_references['f0']=[dict(base,frame_id=700,state=0)]
    bounds={'s':(SECOND,2*SECOND),'b':(3*SECOND,4*SECOND)}
    decision=dict(execution_id='execution-A',frame_refs={'target':['f0']},observed_windows=bounds,
                  operation_windows=bounds,reference_windows=bounds)
    scoped=limit_to_comparable_flow(plan,dict(stages=[],windows={},executions=[decision]),
        allow_operation_search=True,allow_reference_work=True)
    scoped.use_native_matching(persist=False)
    _,calls,_=stub_codrax(monkeypatch)
    result,=scoped.run(None,lambda:False)
    packet,=calls
    assert packet['analysis_task']=='trace_difference_analysis'
    assert result['matching_review']['decision']=='reference_only'
    assert result['baseline_frames'][0]['vsync_id']==700

@pytest.mark.parametrize('decision',['retain','reference_only','insufficient'])
def test_top_operation_submits_aligned_clips_and_keeps_whole_operation_native_context(tmp_path,monkeypatch,decision):
    plan=owner(tmp_path)
    plan.operation_configuration={}
    plan.operation_scopes.append(dict(source_id='b',side='baseline',test_case_name='Case',
        test_case_execution_id='execution-A',operation_name='scroll',time_domain='trace',
        start_us=2_500_000,end_us=6_000_000))
    plan.operation['startup_state_comparison']=dict(status='different',
        counts=dict(target=dict(cold=1),baseline=dict(hot=1)),executions=[
        dict(source_id='s',side='target',main_thread_id=10,state='cold',reason='saved cold'),
        dict(source_id='other-execution',side='target',main_thread_id=30,state='hot',reason='unrelated startup'),
    ])
    for identity in plan.targets:
        if decision=='reference_only':
            plan.rows[identity]['comparison'].update(matched=False,reference_only=True)
        elif decision=='insufficient':
            plan.candidates.pop(identity)
    plan.use_native_matching()
    assert {review['decision'] for review in plan.reviews.values()}=={decision}
    _,calls,_=stub_codrax(monkeypatch)
    from threading import Event
    from perfsage.vnext import agent_report
    observed=Event()
    original_invoke=agent_report.invoke_report
    def invoke(*args,**kwargs):
        assert observed.wait(20), 'operation evidence was not published before the Codrax response'
        return original_invoke(*args,**kwargs)
    monkeypatch.setattr(agent_report,'invoke_report',invoke)
    def publish(rows):
        if not rows and plan.operation_observations:observed.set()
    plan.frame_observer=publish
    scanned=[]
    def scan(clip,source,config,cancelled,*,execute=None):
        assert Path(clip['path']).resolve()==Path(source['path']).resolve()
        expected_start=SECOND if clip['side']=='target' else 3*SECOND
        assert clip['timing_segment']==dict(start_ns=expected_start,end_ns=expected_start+SECOND,bins=20)
        scanned.append((clip['side'],clip['start_ns'],clip['end_ns']))
        target=clip['side']=='target'
        first=dict(frame_id=41,start_ns=clip['start_ns'],end_ns=clip['start_ns']+50_000_000,
            normal_records_since_previous_jank=None,unknown_records_since_previous_jank=None)
        second=dict(frame_id=42,start_ns=clip['start_ns']+55_000_000,end_ns=clip['start_ns']+100_000_000,
            previous_jank_frame_id=41,normal_records_since_previous_jank=0,unknown_records_since_previous_jank=0)
        return dict(counts=dict(normal=6,jank=2 if target else 1,unknown=0,longest_observed_jank_run=2 if target else 1),
            truncated=False,selected_thread_coverage=dict(catalogue_scan_complete=True),
            distribution=dict(jank_samples=[first,second] if target else [first]))
    monkeypatch.setattr('perfsage.vnext.summary_scan.scan_operation_clip',scan)
    results=plan.run(None,lambda:False)
    assert observed.is_set()
    packet=next(packet for packet in calls if packet['frame']=='f0')
    assert {row['status'] for row in results}=={'succeeded'}
    assert [(clip['start_ns'],clip['end_ns']) for clip in packet['clips']]==[(SECOND,2*SECOND),(3*SECOND,4*SECOND)]
    if decision=='insufficient':
        assert all(not row['baseline_frames'] for row in results)
    assert len({row['investigation_id'] for row in results})==2
    assert scanned==[('target',500_000_000,5*SECOND),('baseline',2_500_000_000,6*SECOND)]
    assert '操作「scroll」' in packet['question']
    assert 'unrelated startup' not in packet['question']
    materials=Path(packet['preanalysis']['path']).read_text(encoding='utf8')
    assert '调查区间帧记录' in materials and '正常 6，丢帧 2' in materials
    assert '目标 [1000000000, 2000000000) ns；基线 [3000000000, 4000000000) ns' in materials
    assert '冷启动' in materials and 'unrelated startup' not in materials
    assert plan.run(None,lambda:False)==results and len(calls)==2 and len(scanned)==2
    report=module.assemble_framewise(tmp_path,{}, {},results,plan,True,None,'','')
    html=Path(report['html_path']).read_text('utf8')
    assert '启动条件不同 · 目标 冷启动 1 次；基线 热启动 1 次' in html
    assert '绘帧时序与异常时段' in html and 'VSync 41 至 42' in html
    saved=next(iter(report['operation_observations'].values()))
    assert saved['comparable_stage']
    target,baseline=saved['sides']
    target['counts']=baseline['counts']
    for side,duration in ((target,20_000_000),(baseline,10_000_000)):
        side['timing_buckets']=[dict(start_ns=side['start_ns'],end_ns=side['end_ns'],count=3,
            median_ns=duration,p90_ns=duration)]
    assert '正常帧时长中位数 20.000 对 10.000 ms（+10.000 ms）' in module._operation_sequence_summary(
        report['operation_observations'],True)[0]
    saved['comparable_stage']=False
    assert module._operation_sequence_summary(report['operation_observations'],True)==('','')
    saved['comparable_stage']=True
    saved['sides'][1]['incomplete']=True
    assert module._operation_sequence_summary(report['operation_observations'],True)==('','')
    assert module._startup_comparison_text(dict(plan.operation,has_baseline=False))=='启动条件 · 目标 冷启动 1 次'
    from perfsage.vnext.summary_trace_intervals import plan_interval_groups
    for identity in plan.targets:
        plan.rows[identity]['scope']['operation_end_us']=15_000_000
    fallback,errors=plan_interval_groups(plan._interval_inputs(),plan.targets)
    assert not errors and [group['basis'] for group in fallback]==['paired_key_events','paired_key_events']

def test_top_operation_export_failure_retains_narrow_investigation(tmp_path,monkeypatch):
    plan=owner(tmp_path)
    plan.operation_configuration={}
    exports,calls,_=stub_codrax(monkeypatch)
    export=module.export_window
    def limited(source,path,start,end,**options):
        if end-start>2*SECOND:
            raise RuntimeError('operation export exceeds byte budget')
        return export(source,path,start,end,**options)
    monkeypatch.setattr(module,'export_window',limited)
    results=plan.run(None,lambda:False)
    assert {row['status'] for row in results}=={'succeeded'}
    assert {row['context_basis'] for row in results}=={'paired_key_events'}
    assert len(calls)==2 and len(exports)==2


def test_version_projection_preserves_each_frames_answer(tmp_path,monkeypatch):
    from perfsage.vnext.summary_trace_intervals import version_frame_results
    plan=owner(tmp_path);stub_codrax(monkeypatch)
    frames=plan.run(None,lambda:False);before=json.dumps(frames,sort_keys=True)
    result=version_frame_results(frames)
    assert len(result)==2
    assert [row['target_frame']['observation_id'] for row in result]==['f0','f1']
    assert [row['baseline_frames'][0]['observation_id'] for row in result]==['b0','b1']
    assert [row['status'] for row in result]==['succeeded','succeeded']
    assert all(row['answer_markdown'].splitlines()==['# 回答','','Independent frame explanation'] for row in result)
    assert result[0]['investigation_id']!=result[1]['investigation_id']
    assert json.dumps(frames,sort_keys=True)==before


def test_interval_cache_reuses_each_answer_and_invalidates_only_changed_frame(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    first=plan.run(None,lambda:False)
    again=plan.run(None,lambda:False)
    assert len(calls)==2
    assert {r['report']['html_path'] for r in again}=={r['report']['html_path'] for r in first}
    value=plan.rows['f0']['comparison']['codrax_context']
    value['target']['end_ns']+=50_000_000
    changed=plan.run(None,lambda:False)
    assert len(calls)==3 and calls[-1]['frame']=='f0'
    assert changed[0]['report']['html_path']!=first[0]['report']['html_path']
    assert changed[1]['report']['html_path']==first[1]['report']['html_path']


def test_missing_answer_retries_only_the_failing_target(tmp_path,monkeypatch):
    from perfsage.vnext import agent_report
    plan=owner(tmp_path);exports,calls,_=stub_codrax(monkeypatch)
    original=agent_report.invoke_report
    failures=[]
    def invoke(endpoint,directory,packet,*args,**options):
        if packet['frame']=='f0':
            failures.append(directory.name)
            raise RuntimeError('no answer')
        return original(endpoint,directory,packet,*args,**options)
    monkeypatch.setattr(agent_report,'invoke_report',invoke)
    result=plan.run(None,lambda:False)
    assert failures==['attempt-1','attempt-2'] and [packet['frame'] for packet in calls]==['f1']
    assert len(exports)==2
    assert [row['status'] for row in result]==['failed','succeeded']
    assert len({row['investigation_id'] for row in result})==2


def test_aligned_behavior_stage_keeps_comparison_and_attachment_ranges_separate(tmp_path):
    plan=owner(tmp_path,count=1)
    ranges={'s':(SECOND,2*SECOND),'b':(3*SECOND,4*SECOND)}
    plan.admitted_ranges={source:[span] for source,span in ranges.items()}
    plan.admitted_stages=[dict(windows=ranges)]
    selected,errors=groups(plan)
    group,=selected
    assert not errors and group['basis']=='comparable_stage'
    for window in group['windows']:
        start,end=ranges[window['source_id']]
        assert (window['start_ns'],window['end_ns'])==(start,end)
        assert (window['export_start_ns'],window['export_end_ns'])==(start-200_000_000,end+200_000_000)


def test_explicit_boundary_gap_is_published_without_another_request(tmp_path,monkeypatch):
    plan=owner(tmp_path)
    gap='已有等待证据。\n\n## 裁切边界缺证\n\n基线 TID 20 在 4.2 秒处仍未收到回复。'
    exports,calls,_=stub_codrax(monkeypatch,answers=(gap,gap))
    result=plan.run(None,lambda:False)
    assert len(calls)==2 and len(exports)==2
    assert all(r['status']=='succeeded' and r['answer_markdown'].splitlines()==('# 回答\n\n'+gap).splitlines() for r in result)
    assert plan.run(None,lambda:False)==result and len(calls)==2


@pytest.mark.parametrize('name,content',[
    ('report.html','<p>saved</p>'),('report.md','# 问题'),('root-causes.json','{}')])
@pytest.mark.parametrize('failure',[TimeoutError,RuntimeError])
def test_artifact_survives_command_error_without_content_based_redispatch(tmp_path,monkeypatch,name,content,failure):
    plan=owner(tmp_path)
    stub_codrax(monkeypatch)
    calls=[]
    def invoke(endpoint,directory,*args,**kwargs):
        calls.append(directory)
        (directory/name).write_text(content,'utf8')
        raise failure('command ended after writing output')
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    result=plan.run(None,lambda:False)
    assert all(r['status']=='succeeded' and r['attempts'][0]['failure']['error_type']==failure.__name__ for r in result)
    if name=='report.html':
        assert all(r['answer_html']==content for r in result)
    assert plan.run(None,lambda:False)==result
    plan.restore_frame_reports({},cancelled=lambda:False)
    assert set(plan.completed_frames)==set(plan.dispatch_targets)
    assert len(calls)==2


def test_generic_inconclusive_answer_does_not_expand(tmp_path,monkeypatch):
    plan=owner(tmp_path)
    _,calls,_=stub_codrax(monkeypatch,answers=('## 结论\n\n证据不足，保留未知。',))
    plan.run(None,lambda:False)
    assert len(calls)==2


@pytest.mark.parametrize('paired,artifact,body',[
    (False,'root-causes.json','{}'),
    (False,'report.md','# 回答\n保存的 Markdown'),
    (True,'report.html','<p>saved</p>'),
])
def test_resume_picks_up_raw_agent_outputs_before_reexport(tmp_path,monkeypatch,paired,artifact,body):
    plan=owner(tmp_path,paired=paired)
    if paired:
        plan.directory=tmp_path/'operation-summary-before'
        plan.directory.mkdir()
        (plan.directory/'input.jsonl').write_bytes(plan.facts_path.read_bytes())
    exports,calls,_=stub_codrax(monkeypatch)
    from perfsage.vnext import agent_report
    original=agent_report.invoke_report
    def invoke(endpoint,directory,packet,*args,**kwargs):
        (directory/'request.json').write_text(json.dumps(packet),'utf8')
        return original(endpoint,directory,packet,*args,**kwargs)
    monkeypatch.setattr(agent_report,'invoke_report',invoke)
    first=plan.run(None,lambda:False)
    intervals=plan.directory/'intervals'
    for marker in intervals.glob('*/completed.json'):marker.unlink()
    (plan.directory/'frame-progress.json').unlink()
    requests=sorted(intervals.glob('*/attempt-1/request.json'))
    assert len(requests)==2
    for i,request in enumerate(requests):
        attempt=request.parent
        (attempt/'report.md').unlink()
        (attempt/'report.html').unlink()
        (attempt.parent/'attempts.json').unlink()
        if i==0:
            (attempt/artifact).write_text(body,'utf8')
            recovered=json.loads(request.read_text('utf8'))['frames']
        else:
            (attempt/'agent.log').write_text('started','utf8')
            (attempt/'report.html').touch()
    calls.clear();exports.clear()
    resumed=owner(tmp_path,paired=paired)
    if paired:
        resumed.directory=tmp_path/'operation-summary-after'
        resumed.directory.mkdir()
    resumed.resume_investigation=True
    resumed.restore_frame_reports({},cancelled=lambda:False)
    assert set(resumed.completed_frames)==set(recovered)
    assert not calls and not exports
    assert (requests[0].parent.parent/'completed.json').is_file()
    frames=resumed.run(None,lambda:False)
    assert len(frames)==len(first) and all(f['status']=='succeeded' for f in frames)
    assert len(calls)==1 and len(exports)==(2 if paired else 1)
    assert not calls or set(calls[0]['frames']).isdisjoint(recovered)
    progress=json.loads((resumed.directory/'frame-progress.json').read_text('utf8'))
    assert progress['completed']==progress['total']==len(first)


def test_resume_retains_single_frame_output_and_redispatches_legacy_group(tmp_path,monkeypatch):
    plan=owner(tmp_path,count=3)
    _,calls,_=stub_codrax(monkeypatch)
    single=plan.investigate_frame('f0',None,lambda:False)
    legacy=dict(single,investigation_id='historical-group',investigation_target_ids=['f1','f2'])
    published={'f0':single,**{identity:dict(legacy,target_observation_id=identity) for identity in ('f1','f2')}}
    plan.restore_frame_reports(published,cancelled=lambda:False)

    frames=plan.run(None,lambda:False)

    assert frames[0]==single
    assert sorted(packet['frames'] for packet in calls)==[['f0'],['f1'],['f2']]
    assert [row['investigation_target_ids'] for row in frames]==[['f0'],['f1'],['f2']]


def test_export_failure_never_calls_codrax_with_raw_trace(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch,fail_export=True)
    result=plan.run(None,lambda:False)
    assert not calls and len(result)==2 and {r['status'] for r in result}=={'failed'}


def test_invalid_frame_context_does_not_block_valid_interval_conclusion(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    plan.rows['f1']['comparison']['codrax_context']['target']['source_id']='unavailable-source'
    result=plan.run(None,lambda:False)
    assert len(calls)==1
    assert [r['target_observation_id'] for r in result]==['f0','f1']
    assert [r['status'] for r in result]==['succeeded','failed']


def test_refresh_error_does_not_discard_independent_results(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    def refresh(rows):raise OSError('report writer unavailable')
    plan.frame_observer=refresh
    result=plan.run(None,lambda:False)
    assert len(calls)==2 and {r['status'] for r in result}=={'succeeded'}


def test_cancelled_interval_does_not_become_failed_or_start_codrax(tmp_path,monkeypatch):
    plan=owner(tmp_path);_,calls,_=stub_codrax(monkeypatch)
    with pytest.raises(native_unit.NativeUnitCancelled):plan.run(None,lambda:True)
    assert not calls
