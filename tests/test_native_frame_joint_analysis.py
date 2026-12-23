"""One production frame owns both threads' admission and supply accounting."""
import hashlib
import json
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_preview_projection import project_previews
from test_native_frame_report_parity import joint_trace
from test_native_parallel_1_sources_scopes import _config, _source


def joint_supply_trace(path, *, frequency=1_000_000, missing_render_frequency=False,
                       short_wait=False, same_function=False):
    joint_trace(path)
    text=path.read_text(encoding='utf8')
    if short_wait:text=text.replace('1.095000000: print: E','1.020000000: print: E')
    if same_function:text=text.replace('measureWork','shader_compile')
    # Put RT on its own CPU so parallel CPU work is a measured fact.
    text=''.join(line.replace('[000]','[001]') if line.startswith('RenderThread-101') else line
                 for line in text.splitlines(keepends=True))
    text=text.replace('next_comm=RenderThread next_pid=101', 'next_comm=swapper next_pid=0')
    text=text.replace('RenderThread-101 (100) [001] .... 1.091000000: sched_switch: prev_comm=RenderThread prev_pid=101',
                      'swapper-0 (0) [000] .... 1.091000000: sched_switch: prev_comm=swapper prev_pid=0')
    rows=text.splitlines(keepends=True)
    rows.append('RenderThread-101 (100) [001] .... 1.092000000: sched_switch: prev_comm=RenderThread prev_pid=101 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n')
    for cpu in (0,1):
        if cpu==1 and missing_render_frequency:continue
        rows.extend([f'com.example.app-100 (100) [{cpu:03d}] .... 0.980000000: cpu_frequency: state=2000000 cpu_id={cpu}\n',
                     f'com.example.app-100 (100) [{cpu:03d}] .... 0.995000000: cpu_frequency: state={frequency} cpu_id={cpu}\n'])
    rows.extend([f'com.example.app-100 (100) [000] .... 0.995000000: cpu_frequency_limits: min=300000 max={frequency} cpu_id=0\n',
                 'swapper-0 (0) [000] .... 0.989000000: sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0\n',
                 'swapper-0 (0) [001] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=S ==> next_comm=RenderThread next_pid=101 next_prio=120\n'])
    # Complete the main Sleep between observations rather than manufacturing
    # a scheduler gap in the fixture's second (selected) frame.
    second=re.sub(r'(\d+\.\d{9}):',lambda m:f'{float(m[1])+.6:.9f}:',''.join(rows))
    second=second.replace('doFrame 42','doFrame 43').replace('DrawFrame 42','DrawFrame 43')
    rows.extend(second.splitlines(keepends=True))
    rows.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    path.write_text(''.join(rows),encoding='utf8')
    return path


def execute(tmp_path, path, *, baseline=False, final=False, window=None):
    config=_config();config['frame_platform']='guest'
    config['analysis_policy']['function_load_min_running_ratio']=.01
    sources=[_source('target',path,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())]
    if baseline:
        sources.append(_source('baseline',path,side='baseline',platform='all',sha256=sources[0]['sha256']))
    manifest=dict(run_id='joint-frame',config=config,sources=sources,metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'joint-frame','joint-frame',native_unit.implementation_identity())
    request['input_assets']=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    if window is not None:request['frame_fact_window_ms']=window
    if final:request.update(final_frame_results=True,frame_cards_only=True,output_profile='report')
    outcome=native_unit.execute(request)
    if final:return outcome,manifest,request
    return project_previews(outcome['analysis']),manifest,request


def selected(analysis):
    return next(f for f in analysis['findings'] if f.get('frame_analysis') and f.get('side')=='target')


@pytest.mark.parametrize('short_wait',[False,True])
def test_final_card_keeps_dominant_sleep_alongside_load_and_supply(tmp_path,short_wait):
    from perfsage.vnext.frame_card_records import prepare
    path=joint_supply_trace(tmp_path/'sleep.ftrace',short_wait=short_wait)
    outcome,manifest,_=execute(tmp_path,path,final=True)
    frame=selected(outcome['analysis'])
    causes=[h['mechanism'] for h in frame['hypotheses']]
    assert causes==['cpu_supply','function_load']
    load=frame['hypotheses'][1]
    assert load['impact_duration_ns']==load['function_detail']['equivalent_exclusive_running_ns']
    [work]=frame['dominant_states']
    # 73 ms of renderer work overlaps Sleep, including 65 ms after a short postAndWait.
    assert frame['frame_display_states_ns']['sleep']==558_000_000
    assert work['thread_role']=='work' and work['state']=='sleep' and work['duration_ns']==485_000_000
    assert work['scope_ns']==600_000_000 and work['causal_claim'] is False
    assert work['reason']=='insufficient'
    identity=frame['observation_id']
    result=prepare(outcome,manifest)['analysis']
    target=next(r['frame_card']['target'] for r in result['findings'] if r['observation_id']==identity)
    assert work in target['dominant_states']
    # Saved rows are evidence in native order. The rendered card ranks the
    # exclusive ledger, never the overlapping shader and function evidence.
    assert target['frame_attribution']['totals_us']==frame['frame_attribution']['totals_us']
    assert target['frame_attribution']['totals_us']['sleep']==485_000
    expected=['cpu_supply','shader_compile','function_load'] if short_wait else ['cpu_supply','shader_compile']
    measured=target['analysis_results'][-1]
    assert measured['impact_duration_ns']==33_500_000
    assert '等效大核 33.50 ms' in measured['evidence']
    assert '实测贡献 33.50 ms' not in measured['evidence']
    assert [c['root_cause_id'] for c in target['analysis_results']]==expected
    from perfsage.report_html_projection import project_frame_fields
    displayed=project_frame_fields(dict(target=target))['target']['analysis_results']
    assert [c['root_cause_id'] for c in displayed]==expected+['unknown']
    assert displayed[-1]['state_supplement'] and 'Sleep 485.00 ms' in displayed[-1]['evidence']
    assert '去重后累计线程时间 80.83%' in displayed[-1]['evidence']
    assert len(target['analysis_results'])==len(expected)


@pytest.mark.parametrize('window',[None,200])
def test_direct_card_keeps_joint_evidence_through_validation_and_preview(tmp_path,window):
    path=joint_supply_trace(tmp_path/'joint-evidence.ftrace')
    direct,manifest,request=execute(tmp_path,path,baseline=True,final=True,window=window)
    with native_unit.execute_owned(dict(request,defer_frame_explanations=True)) as owned:
        deferred=owned.finalize_frames(manifest,lambda:False)
    expected={row['observation_id']:row for row in deferred['analysis']['findings']}
    rows=direct['analysis']['findings']
    assert [row['observation_id'] for row in rows]==list(expected)
    assert {row['side'] for row in rows if row.get('frame_components')}=={'target','baseline'}
    assert selected(direct['analysis'])['frame_analysis']['candidate_audit']
    for row in rows:
        saved=expected[row['observation_id']]
        audit=row.get('frame_analysis',{}).get('candidate_audit',[])
        assert audit==saved.get('frame_analysis',{}).get('candidate_audit',[])
        for candidate in audit:
            assert candidate['frame_scope_identity']==row['scope_identity']
        assert row['result'].get('primary_conclusion')==saved['result'].get('primary_conclusion')
        assert '_defer_card_evidence' not in row.get('native_frame_work_facts',{})
        assert '_paired_function_groups' not in row
        # The two executions time their own contention queries independently.
        for record in (row,saved):
            for envelope in (record,record['result']):
                measurements=envelope.get('resource_context',{}).get('resource_measurements') or {}
                measurements.get('runnable_contention',{}).pop('elapsed_ns',None)
                for component in envelope.get('frame_components',[]):
                    assert '_paired_function_groups' not in component['finding']
                    measurements=component['finding']['resource_context']['resource_measurements']
                    measurements.get('runnable_contention',{}).pop('elapsed_ns',None)
        for field in ('primary_conclusion','hypotheses','validation_hypotheses','completed_evidence_checks'):
            assert row.get(field)==saved.get(field)
        for field in ('frame_components','d_wakeup_investigation','wakeup_source_graph','frame_trace_window',
                      'functions','resource_context','validation_hypotheses','frame_timeline','source_status'):
            assert row.get(field)==saved.get(field)
            assert row['result'].get(field)==saved['result'].get(field)
            if row.get(field) is not None:
                assert row['result'][field]==row[field]
        # Some mirrors belong only to original scopes or only to additions.
        for field in ('frame_analysis','frame_attribution','content_paths','content_path_validation',
                      'presentation_validation','content_submission_summaries'):
            assert (field in row['result']) == (field in saved['result'])
            assert row['result'].get(field)==saved['result'].get(field)


@pytest.mark.parametrize('owned',[False,True],ids=['direct','deferred'])
def test_joint_card_parallel_projection_matches_full_evidence_in_source_order(tmp_path,owned):
    from test_marker_learning_transport import stable
    from perfsage.vnext.frame_card_records import prepare

    path=joint_supply_trace(tmp_path/'joint-projection.ftrace',short_wait=True)
    direct,manifest,request=execute(tmp_path,path,baseline=True,final=True,window=200)
    request['execution_slots']=2
    if owned:
        with native_unit.execute_owned(dict(request,defer_frame_explanations=True)) as owner:
            cards=owner.finalize_frames(manifest,lambda:False,execution_slots=2,card_projection=True)
    else:
        raw=native_unit.execute(dict(request,marker_learning_transport='native-frame-card-projection/1'),
                                defer_card_decode=True)
        aliases=json.loads(raw)['_native_subtree_aliases']
        positions=[target[2] for target,source in aliases]
        assert positions==sorted(positions)
        assert all(target[:3]==source[:3] for target,source in aliases)
        cards=native_unit.decode_frame_cards(raw,lambda:False)
    expected=direct['analysis']['findings']
    actual=cards['analysis']['findings']
    assert {row['side'] for row in actual}=={'target','baseline'}
    assert [row['observation_id'] for row in actual]==[row['observation_id'] for row in expected]
    assert any(row.get('frame_components') for row in actual)
    for row,original in zip(actual,expected):
        assert 'completed_evidence_checks' not in row
        for field in ('primary_conclusion','hypotheses','validation_hypotheses','frame_analysis',
                      'frame_components','frame_local_conclusion','frame_trace_window','comparison',
                      'native_frame_explanations','native_frame_explanation_evidence','dominant_states'):
            assert stable(row.get(field))==stable(original.get(field)),field
        for field in ('primary_conclusion','frame_components','frame_trace_window','sleep_investigation'):
            assert stable(row['result'].get(field))==stable(original['result'].get(field)),field
    assert any(row.get('frame_trace_window') and row['result'].get('frame_trace_window') is row['frame_trace_window']
               for row in actual)
    assert any(row.get('frame_components') and row['result'].get('frame_components') is row['frame_components']
               for row in actual)
    assert stable(prepare(cards,manifest))==stable(prepare(direct,manifest))


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_private_page_preserves_scheduler_ranges_and_competitor_order(tmp_path,platform,monkeypatch):
    from test_native_frame_difference import trace
    from test_marker_learning_transport import stable
    from perfsage.report_frame_info import display_ledger
    from perfsage.vnext.frame_card_records import prepare

    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'markers.sqlite'))
    target,base=tmp_path/'target.ftrace',tmp_path/'base.ftrace'
    trace(target,platform=platform,duration=.08,switches=[
        (1.002,100,200,'R+',90),(1.006,200,100,'S',90),
        (1.012,100,200,'R+',90),(1.016,200,100,'S',90)])
    trace(base,platform=platform,duration=.032)
    lines=[line+(' next_info=1,166,1,0,0,0,3' if 'next_pid=100 ' in line else '')
           for line in target.read_text(encoding='utf8').splitlines()]
    for t,prev,nxt in [(.99,0,30),(1.003,30,0),(1.005,0,30)]:
        lines.append(f'thread-{prev} ({prev}) [001] .... {t:.9f}: sched_switch: '
                     f'prev_pid={prev} prev_prio=120 prev_state=R ==> next_pid={nxt} next_prio=120')
    lines.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    target.write_text('\n'.join(lines)+'\n',encoding='utf8')
    sources=[_source(side,path,side=side,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
             for side,path in [('target',target),('baseline',base)]]
    manifest=dict(run_id='page-ledger',config=dict(_config(),frame_platform=platform),sources=sources,
                  metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'page-ledger','page-ledger',native_unit.implementation_identity())
    request.update(frame_fact_window_ms=200,output_profile='report',final_frame_results=True,
                   frame_cards_only=True,input_assets=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id']))
                                                      for s in sources])
    full=native_unit.execute(request)
    private=native_unit.execute(dict(request,marker_learning_transport='native-frame-card-projection/1'))
    frame=next(r for r in full['analysis']['findings'] if r['side']=='target' and r['metric_kind']=='jank')
    ledger=frame['frame_attribution']
    assert len(ledger['scheduler'])>=2
    identity=frame['observation_id']
    compact=next(r for r in private['analysis']['findings'] if r['observation_id']==identity)
    assert 'scheduler' not in compact['frame_attribution']
    actual=prepare(private,manifest)
    saved=next(r for r in actual['analysis']['findings'] if r['observation_id']==identity)
    projected=saved['frame_card']['target']['frame_attribution']
    assert projected['ready_ranges_us']
    assert json.dumps(projected,ensure_ascii=False)==json.dumps(display_ledger(ledger),ensure_ascii=False)
    assert stable(actual)==stable(prepare(full,manifest))


def test_small_sleep_lock_is_visible_but_not_promoted(tmp_path):
    from test_native_small_lock_wait import wait_trace
    path=wait_trace(tmp_path,'text_ftrace',3)
    # Keep the wait, without a worker whose Runnable time would explain it.
    text=path.read_text(encoding='utf8').replace(
        'worker-200 (100) [001] .... 1.090000000: sched_wakeup',
        'idle-0 (0) [000] .... 1.090000000: sched_wakeup')
    path.write_text(text,encoding='utf8')
    outcome,_,_=execute(tmp_path,path,final=True)
    frame=selected(outcome['analysis'])
    [work]=frame['dominant_states']
    assert work['state']=='sleep' and work['duration_ns']==75_000_000
    assert work['reason']=='below_threshold' and work['mechanism']=='lock_contention'
    assert work['impact_ns']==3_000_000 and work['threshold_ns']==5_000_000
    assert frame['primary_conclusion']['mechanism']=='unknown'


@pytest.mark.parametrize('short_wait',[False,True])
def test_one_frame_threshold_full_work_and_supply_hierarchy(tmp_path,short_wait):
    path=joint_supply_trace(tmp_path/'joint.ftrace',short_wait=short_wait)
    analysis,_,_=execute(tmp_path,path)
    frame=selected(analysis);whole=frame['frame_analysis'];parts=whole['participants']
    assert {p['thread_id'] for p in parts}=={100,101}
    assert whole['impact_threshold_ns']==(frame['end_ns']-frame['start_ns']+19)//20
    assert all(h['impact_threshold_ns']==whole['impact_threshold_ns'] for h in frame['hypotheses'])
    assert whole['work_states_ns']['running']==sum(p['states_ns']['running'] for p in parts)
    main=next(p for p in parts if p['thread_id']==100)
    assert main['states_ns']['sleep']==frame['states_ns']['sleep']-whole['delegated_main_sleep_ns']
    if short_wait:assert whole['delegated_main_sleep_ns']==8_000_000
    else:assert whole['delegated_main_sleep_ns']==73_000_000
    supply=whole['supply']
    assert supply['status']=='estimated'
    assert 0<supply['limit_saved_ns']<=supply['frequency_total_saved_ns']<=supply['impact_duration_ns']
    assert supply['unexplained_saved_ns']==sum(p['frequency_supply']['unexplained_saved_ns'] for p in parts)
    assert supply['frequency_total_saved_ns']==supply['limit_saved_ns']+supply['ramp_saved_ns']+supply['unexplained_saved_ns']
    assert supply['impact_duration_ns']==sum(p['supply_measurement']['compute_saved_ns'] for p in parts)
    assert supply['wall_clock_benefit_ns'] is None
    assert supply['counterfactual_estimate_ns'] is None
    assert sum(h['mechanism']=='cpu_supply' for h in frame['hypotheses'])==1
    assert not any(c['root_cause_id'] in ('resource_frequency_cap','frequency_ramp_delay')
                   for c in frame.get('native_frame_explanations',[]))
    [component]=frame['frame_components']
    child=component['finding']
    assert component['thread_id']==101
    assert component['thread_role']==child['thread_role']=='render'
    assert component['frame_identities'] and component['frame_identities']==child['frame_identities']
    assert child['decision_scope']=='frame_participant_measurement'


@pytest.mark.parametrize('window',[None,200])
def test_frame_supply_without_cap_or_rise_is_unexplained_on_final_card(tmp_path,window):
    from perfsage.report_html_projection import project_frame_fields
    from perfsage.vnext.frame_card_records import prepare
    path=joint_supply_trace(tmp_path/'no-cap.ftrace')
    path.write_text(''.join(line for line in path.read_text('utf8').splitlines(keepends=True)
                            if 'cpu_frequency_limits:' not in line),encoding='utf8')
    outcome,manifest,_=execute(tmp_path,path,final=True,window=window)
    frame=selected(outcome['analysis'])
    supply=frame['frame_analysis']['supply']
    assert supply['frequency_total_saved_ns']==supply['unexplained_saved_ns']>0
    assert supply['limit_saved_ns']==supply['ramp_saved_ns']==0
    assert 0<supply['sustained_low_saved_ns']<=supply['unexplained_saved_ns']
    assert supply['sustained_low_running_ns']==sum(
        p['frequency_supply']['sustained_low_running_ns'] for p in frame['frame_analysis']['participants'])
    target=next(f['frame_card']['target'] for f in prepare(outcome,manifest)['analysis']['findings']
                if f['observation_id']==frame['observation_id'])
    displayed=project_frame_fields(dict(target=target))['target']
    [evidence]=[c['evidence'] for c in displayed['analysis_results'] if c['root_cause_id']=='cpu_supply']
    assert '全部未归因' in evidence and '限频 0.' not in evidence and '提频慢 0.' not in evidence
    assert '持续低频运行' in evidence and '已计入未归因部分' in evidence


def test_local_cap_and_supply_do_not_bypass_frame_threshold(tmp_path):
    path=joint_supply_trace(tmp_path/'small.ftrace',frequency=1_980_000)
    analysis,_,_=execute(tmp_path,path)
    frame=selected(analysis);whole=frame['frame_analysis']
    assert 0<whole['supply']['impact_duration_ns']<whole['impact_threshold_ns']
    assert all(h['mechanism']!='cpu_supply' for h in frame['hypotheses'])
    assert any(c['mechanism']=='cpu_supply' and c['impact_admission']=='below_frame_threshold'
               for c in whole['candidate_audit'])
    assert not any(c['root_cause_id']=='resource_frequency_cap' for c in frame.get('native_frame_explanations',[]))


def test_missing_thread_frequency_is_partial_not_zero(tmp_path):
    path=joint_supply_trace(tmp_path/'missing.ftrace',missing_render_frequency=True)
    analysis,_,_=execute(tmp_path,path)
    frame=selected(analysis);supply=frame['frame_analysis']['supply']
    assert supply['status']=='partial'
    assert supply['unexplained_saved_ns'] is None
    assert supply['sustained_low_saved_ns'] is None
    assert supply['impact_duration_ns'] is None
    assert supply['known_saved_ns']>0
    assert all(h['mechanism']!='cpu_supply' for h in frame['hypotheses'])


def test_same_function_keeps_thread_call_identity_and_saved_report(tmp_path):
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.vnext.frame_card_records import visible_card
    path=joint_supply_trace(tmp_path/'names.ftrace',same_function=True,short_wait=True)
    analysis,manifest,_=execute(tmp_path,path)
    frame=selected(analysis)
    candidates=[c for c in frame['frame_analysis']['candidate_audit'] if c['mechanism']=='function_load']
    assert {c['thread_id'] for c in candidates}=={100,101}
    assert all(c.get('function_detail',{}).get('source_call_ids') for c in candidates)
    for candidate in candidates:
        assert all(ref['thread_id']==candidate['thread_id'] and ref['source_id']==frame['source_id']
                   for ref in candidate['function_detail']['source_call_refs'])
    report=adapt(trace_result(analysis,manifest),explanation_source=lambda *args,**kwargs:{})
    card=next(item for item in report['frame']['items'] if item['target'].get('frame_analysis'))
    saved=visible_card(json.loads(json.dumps(card)))
    compact=saved['target']['frame_analysis']
    original=card['target']['frame_analysis']
    assert compact['work_states_ns']==original['work_states_ns']
    assert len(compact['candidate_audit'])==len(original['candidate_audit'])
    for entry,raw in zip(compact['candidate_audit'],original['candidate_audit']):
        assert all(entry.get(k)==raw.get(k) for k in ('thread_id','mechanism','outcome','impact_duration_ns'))
        if raw.get('function_detail'):
            detail=entry['function_detail']
            assert detail.get('function_key')==raw['function_detail'].get('function_key')
            assert 'source_call_refs' not in detail
    assert all('intervals' not in p.get('frequency_supply',{}) for p in compact['participants'])
    assert '不等于帧墙钟收益' in json.dumps(saved,ensure_ascii=False)


def test_both_sides_and_window_use_the_same_frame_contract(tmp_path):
    path=joint_supply_trace(tmp_path/'paired.ftrace')
    analysis,_,_=execute(tmp_path,path,baseline=True,window=200)
    frames=[f for f in analysis['findings'] if f.get('frame_analysis')]
    assert {f['side'] for f in frames}=={'target','baseline'}
    assert len({f['frame_analysis']['impact_threshold_ns'] for f in frames})==1
    assert all(len(f['frame_analysis']['participants'])==2 for f in frames)


def test_cancelled_frame_work_can_be_rerun_without_new_state(tmp_path):
    path=joint_supply_trace(tmp_path/'cancel.ftrace')
    _,_,request=execute(tmp_path,path)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request,cancelled=lambda:True)
    rerun=native_unit.execute(request)['analysis']
    assert selected(rerun)['frame_analysis']['decision_scope']=='frame'


def test_saved_function_refs_keep_renderer_tail_and_ignore_same_main_name():
    from perfsage.analysis.evidence_dedup import primary_function_evidence
    finding=dict(thread_id=100,start_ns=100,end_ns=200,result=dict(android_frame_scope={}),
        native_frame_work_facts=dict(functions=[dict(name='draw',thread_id=100,start_ns=110,end_ns=120)]))
    hypothesis=dict(mechanism='function_load',function='draw',function_detail=dict(name='draw',
        source_call_refs=[dict(source_id='source',thread_id=101,source_call_id=4,start_ns=180,end_ns=250)]))
    projected=primary_function_evidence(finding,hypothesis)
    assert projected['primary_function_markers']==[dict(name='draw',source_id='source',thread_id=101,
        source_call_id=4,start_ns=180,end_ns=250)]


def test_default_multi_frame_investigation_merges_distinct_candidates(tmp_path):
    path=joint_supply_trace(tmp_path/'multiple.ftrace',frequency=1_980_000)
    text=path.read_text(encoding='utf8')
    # Leave several weak mechanisms below the whole-frame threshold. The
    # default population flow can request residual investigations of this group.
    rows=[]
    for line in text.splitlines(keepends=True):
        stamp=float(line.split('.... ')[1].split(':')[0])
        local=stamp if stamp<1.5 else stamp-.6
        if 'B|100|measureWork' in line or 'B|100|shader_compile' in line:continue
        if ': print: E' in line and any(abs(local-t)<1e-8 for t in (1.009,1.08)):continue
        rows.append(line)
    text=''.join(rows)
    extra=re.sub(r'(\d+\.\d{9}):',lambda m:f'{float(m[1])+1.2:.9f}:',text)
    for original,replacement in ((42,44),(43,45)):
        extra=extra.replace(f'doFrame {original}',f'doFrame {replacement}').replace(
            f'DrawFrame {original}',f'DrawFrame {replacement}')
    rows=(text+extra).splitlines(keepends=True)
    rows.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    path.write_text(''.join(rows),encoding='utf8')
    analysis,_,_=execute(tmp_path,path,window=200)
    assert analysis['status']=='succeeded'
    assert len(analysis['metrics'])==4
    identities=[f['observation_id'] for f in analysis['findings']]
    assert len(identities)==len(set(identities))==4
    assert any(f.get('frame_analysis') for f in analysis['findings'])
