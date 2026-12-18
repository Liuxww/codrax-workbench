"""Cleanup production-ABI matching policy; no standalone SDK entry points."""
import hashlib
from pathlib import Path
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def write_trace(path, frames, calls=(), *, missing_render=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    threads={tid:name for tid,name,identity,start,duration,markers,platform in frames}
    events=[]
    cpus={tid:index for index,tid in enumerate(sorted(threads))}
    def event(stamp,tid,body):
        name=threads[tid]
        events.append((stamp,f'{name}-{tid} ({tid}) [{cpus[tid]:03d}] .... {stamp:.9f}: {body}\n'))
    for tid,name in threads.items():
        event(.8,tid,f'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={name} next_pid={tid} next_prio=120')
    for tid,name,identity,start,duration,markers,platform in frames:
        end=start+duration
        marker=f'H:ReceiveVsync name:WM_app vsyncId:{identity}' if platform=='harmony' else f'Choreographer#doFrame {identity}'
        event(start,tid,f'print: B|{tid}|{marker}')
        for index,child in enumerate(markers):
            left=start+.0001*(index+1)
            event(left,tid,f'print: B|{tid}|{child}')
            event(min(end-.00001,left+.00005),tid,'print: E')
        event(end,tid,'print: E')
        if platform=='aosp' and identity not in missing_render and any(child.startswith('jank_event_sync:') for child in markers):
            render_tid=tid+5000
            for at,payload in ((end-.000005,f'B|{tid}|DrawFrames {identity}'),(end,'E')):
                events.append((at,f'RenderThread-{render_tid} ({tid}) [007] .... {at:.9f}: print: {payload}\n'))
    for tid,name,start,end in calls:
        event(start,tid,f'print: B|{tid}|{name}')
        event(end,tid,'print: E')
    last=max(start+duration for _,_,_,start,duration,_,_ in frames)+.01
    for tid,name in threads.items():
        event(last,tid,f'sched_switch: prev_comm={name} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(text for _,text in sorted(events,key=lambda item:item[0])),encoding='utf-8')


def frame(identity,start,duration,markers=('BusinessPaint',),*,tid=100,name='com.example.app',platform='aosp'):
    return tid,name,identity,start,duration,markers,platform


def execute(tmp_path,target,baseline,*,mode='frame_duration',windowed=False,baseline_operation='open',period_ms=16,
            baseline_calls=(),target_calls=(),frame_cards=False,selected_platform='all',operation_window_basis=None,
            application_name='shared.app', operation_windows=None, interval_threshold_ms=None, requested_application=None,
            missing_render=(),refresh_hz=60.,baseline_execution='A'):
    sources=[];operations=[]
    for side,frames in [('target',target),('baseline',baseline)]:
        if frames is None:
            continue
        path=tmp_path/side/'case_A/hitrace'/f'{side}.ftrace'
        write_trace(path,frames,baseline_calls if side=='baseline' else target_calls,missing_render=missing_render)
        execution='A' if side=='target' else baseline_execution
        source=_source(side,path,side=side,platform='all',test_case_name='case',test_case_execution_id=execution)
        source.update(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),data_directory=str(path.parent.parent))
        sources.append(source)
        windows = operation_windows or [(1, 800000, 4000000)]
        if isinstance(windows, dict):
            windows = windows[side]
        for index, start, end in windows:
            operations.append(dict(source_id=side,side=side,application_name=application_name,test_case_name='case',
                test_case_execution_id=execution,operation_index=index,operation_name='open' if side=='target' else baseline_operation,
                start_us=start,end_us=end,time_domain='trace'))
            if operation_window_basis:
                operations[-1]['operation_window_basis']=operation_window_basis
    config=_config(mode);config['frame_platform']=selected_platform;config['jank_detection']['frame_duration_ms']=50
    if interval_threshold_ms is not None:config['jank_detection']['frame_interval_ms']=interval_threshold_ms
    if requested_application is not None:config['application_name']=requested_application
    config['jank_detection']['jank_frame_period_ms']=period_ms
    config['jank_detection']['refresh_hz']=refresh_hz
    if windowed:config['frame_fact_window_ms']=500
    manifest=dict(run_id='matching-sync',config=config,sources=sources,metrics=[],local_scopes=operations,comparison_context={})
    request=_request(manifest,'matching-sync','matching-sync',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/source['source_id'])) for source in sources]
    if frame_cards:
        request.update(output_profile='report',final_frame_results=True,frame_cards_only=True)
        if windowed:request['frame_fact_window_ms']=config['frame_fact_window_ms']
    return native_unit.execute(request)


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('hz,expected',[(60.,'ordinary'),(80.,'ordinary'),(90.,'long_ordinary')])
def test_two_refresh_periods_use_adjacent_callback_ends(tmp_path,platform,hz,expected):
    lane='harmony' if platform=='harmony' else 'aosp'
    # Start gap 40 ms, end gap 25 ms, current callback 5 ms.
    result=execute(tmp_path,[frame(41,1.04,.08,platform=lane)],
        [frame(900,1.,.02,platform=lane),frame(901,1.04,.005,platform=lane)],
        selected_platform=platform,refresh_hz=hz)
    _,row,_=match_for(result,41)
    priority={c['frame_id']:c['baseline_priority'] for c in row['preanalysis_candidates']}
    assert priority=={900:'ordinary',901:expected}


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_long_ordinary_beats_short_ordinary_but_not_a_near_far_conflict(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    event='H:JsUIAbility::OnForeground' if platform=='harmony' else 'ActivityResume'
    calls=[(100,event,1.,1.001)]
    result=execute(tmp_path,[frame(41,1.02,.08,platform=lane)],
        [frame(900,1.02,.005,platform=lane),frame(901,1.05,.012,platform=lane),
         frame(902,1.8,.005,platform=lane)],selected_platform=platform,
        target_calls=calls,baseline_calls=calls)
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==901
    assert row['baseline_priority']=='long_ordinary'
    assert row['status']=='baseline_normal'


def match_for(result,identity):
    matching=result['analysis']['comparison_contract']['frame_matching']
    reference={row['observation_id']:row for row in matching['baseline_references']}
    # Target scopes are linked by their trace-recorded frame ID.
    target={row['observation_id']:row for row in result['analysis'].get('observations',[])}
    findings={row.get('observation_id'):row for row in result['analysis']['findings']}
    for row in matching['rows']:
        observation=target.get(row['target_observation_id'],findings.get(row['target_observation_id'],{}))
        scope=observation.get('scope',{})
        if observation.get('frame_identity',scope.get('do_frame_vsync_id',scope.get('vsync_id')))==identity:
            return matching,row,reference.get(row.get('baseline_observation_id'))
    # Single-target fixtures do not depend on result projection aliases.
    assert len(matching['rows'])==1,matching['rows']
    row=matching['rows'][0]
    return matching,row,reference.get(row.get('baseline_observation_id'))


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('stamp,expected,priority',[(1.2,902,'jank'),(1.3,901,'ordinary')])
def test_resume_distance_limits_jank_priority_on_production_path(tmp_path,windowed,stamp,expected,priority):
    result=execute(tmp_path,[frame(39,1.,.001,('ActivityResume',)),frame(41,1.01,.15,('TargetOnly',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(901,1.01,.005,('FirstOnly',)),frame(902,stamp,.2,('LongestOnly',))],windowed=windowed)
    matching,row,reference=match_for(result,41)
    assert reference['frame_identity']==expected
    assert row['baseline_priority']==priority
    assert row['status']==('baseline_jank' if priority=='jank' else 'baseline_normal')
    assert matching['algorithm']=='exact_operation_frame_correspondence/9-harmony-radar-window'
    assert matching['matching_audit']['population']['matching_feature_scope']['anomaly_discovery_preserved']
    assert any(item.get('side')=='baseline' and item.get('metric_kind')=='jank' for item in result['analysis']['findings'])


def test_equal_behavior_prefers_nearer_radar_reference_and_keeps_duration_features(tmp_path):
    result=execute(tmp_path,[frame(41,1.5,.01,('BusinessPaint','jank_event_sync: jank_frames=8'))],
        [frame(901,1.5,.005,('BusinessPaint','jank_event_sync: jank_frames=6')),
         frame(902,1.7,.2,('BusinessPaint','jank_event_sync: jank_frames=2'))],mode='jank_event_sync')
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert row['frame_duration_features']['target']['matching_duration_ns']==142600000
    assert row['frame_duration_features']['baseline']['matching_duration_ns']==104400000
    assert row['frame_duration_features']['baseline']['actual_duration_ns']==5000000
    assert row['status']=='baseline_normal'
    assert reference['end_ns']-reference['start_ns']==104400000
    assert row['correspondence_use']=='reference_only'
    position=row['selection_evidence']['position_reference']
    assert position['basis']=='trusted_operation_progress'
    assert position['residual_us']==0
    alternative,=position['alternatives']
    assert alternative['behavior_score']==row['selection_evidence']['identity_score']
    assert alternative['residual_us']==200000


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('period_ms',[16,10])
@pytest.mark.parametrize('baseline_count',[3,6,8])
def test_matched_reference_uses_counter_window_end_to_end(tmp_path,windowed,period_ms,baseline_count):
    from perfsage.vnext.legacy_report_adapter import adapt
    result=execute(tmp_path,[frame(41,1.5,.01,('BusinessPaint','jank_event_sync: jank_frames=9'))],
        [frame(901,1.5,.005,('BusinessPaint',f'jank_event_sync: jank_frames={baseline_count}'))],
        mode='jank_event_sync',windowed=windowed,period_ms=period_ms,
        target_calls=[(100,'ActivityResume',.9,.901)],
        baseline_calls=[(100,'ActivityResume',.9,.901),(100,'BeforeDoFrameWork',1.48,1.49),
                        (100,'AcrossWindowStart',1.5002-baseline_count*.0166-.001,
                         1.5002-baseline_count*.0166+.001),
                        (100,'OutsideSeverityWindow',1.2,1.3),
                        (100,'AtWindowEnd',1.505,1.506)])
    _,row,reference=match_for(result,41)
    duration_ns=baseline_count*16_600_000+4_800_000
    assert row['status']==('baseline_jank' if baseline_count>6 else 'baseline_normal')
    assert reference['end_ns']==1505000000
    assert reference['start_ns']==1505000000-duration_ns
    assert reference['scope']['do_frame_start_ns']==1500000000
    assert reference['scope']['do_frame_end_ns']==1505000000
    finding=next(f for f in result['analysis']['findings']
                 if f['observation_id']==reference['observation_id'])
    assert finding['scope_identity']['start_ns']==reference['start_ns']
    assert finding['scope_identity']['end_ns']==reference['end_ns']
    assert sum(finding['result']['states_ns'].values())==duration_ns
    target=next(f for f in result['analysis']['findings'] if f['observation_id']==row['target_observation_id'])
    investigation=target['comparison']['investigation']
    if baseline_count>6:
        assert investigation['status']=='baseline_jank_not_compared'
        assert investigation['causes']==[]
        assert 'state_deltas_ns' not in investigation
    else:
        assert investigation['state_deltas_ns']['running']==(9-baseline_count)*16_600_000+5_000_000
    function_deltas={f['function']:f for f in target['comparison']['function_deltas']}
    assert function_deltas['BeforeDoFrameWork']['baseline_wall_ns']==10000000
    assert function_deltas['AcrossWindowStart']['baseline_wall_ns']==1000000
    assert 'OutsideSeverityWindow' not in function_deltas
    assert 'AtWindowEnd' not in function_deltas
    report=adapt(result['analysis'])
    card=next(f for f in report['frame']['items'] if f.get('baseline'))
    assert card['baseline']['frame_duration_ms']==pytest.approx(duration_ns/1_000_000)
    assert card['baseline']['frame_status']==('jank' if baseline_count>6 else 'normal')
    assert card['baseline_match']['baseline_priority']==('jank' if baseline_count>6 else 'radar_normal')


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('target_layout_ms',[100,120])
@pytest.mark.parametrize('frame_cards',[False,True])
def test_matched_layout_uses_baseline_exclusive_work_and_preview(tmp_path,windowed,target_layout_ms,frame_cards):
    """Same-name main-thread work inside doFrame survives both report paths."""
    from perfsage.vnext.legacy_report_adapter import adapt
    result=execute(tmp_path,
        [frame(41,1.5,.3,('BusinessPaint','jank_event_sync: jank_frames=20'))],
        [frame(901,1.5,.2,('BusinessPaint','jank_event_sync: jank_frames=16'))],
        mode='jank_event_sync',windowed=windowed,frame_cards=frame_cards,
        target_calls=[(100,'layout',1.51,1.51+target_layout_ms/1000)],
        baseline_calls=[(100,'layout',1.51,1.61)])
    _,match,reference=match_for(result,41)
    findings={row['observation_id']:row for row in result['analysis']['findings']}
    target=findings[match['target_observation_id']]
    baseline=findings[reference['observation_id']]
    for finding,duration in ((target,target_layout_ms),(baseline,100)):
        layout=next(row for row in finding['functions'] if row['name']=='layout')
        assert layout['measurement_complete'] is True
        assert layout['exclusive_running_ns']==duration*1000000
    investigation=target['comparison']['investigation']
    assert investigation['status']=='baseline_jank_not_compared'
    assert investigation['causes']==[]
    if frame_cards:
        from perfsage.vnext.frame_card_records import prepare
        prepared=prepare(result,dict(run_id='matching-sync'))
        record=next(row for row in prepared['analysis']['findings'] if row['observation_id']==target['observation_id'])
        card=record['frame_card']
    else:
        report=adapt(result['analysis'])
        card=next(row for row in report['frame']['items'] if row['frame_key']==target['observation_id'])
    preview=card['trace_evidence']['baseline']
    assert card['conclusion_mode']=='target'
    assert card['difference_results']==[]
    assert preview['source_id']=='baseline'
    assert preview['start_ns']==reference['start_ns']
    assert preview['end_ns']==reference['end_ns']
    layout,=[event for track in preview['tracks'] if track['kind']=='slice'
             for event in track['events'] if event['name']=='layout']
    assert layout['source_id']=='baseline'
    assert layout['end_ms']-layout['start_ms']==100


@pytest.mark.parametrize('marker',['BusinessPaint','jank_event_sync: jank_frames=invalid'])
@pytest.mark.parametrize('duration',[.006,.06])
def test_baseline_without_counter_or_boundary_has_unavailable_window(tmp_path,marker,duration):
    result=execute(tmp_path,[frame(41,1.5,.08,('BusinessPaint',))],
        [frame(901,1.5,duration,('BusinessPaint',marker))])
    _,row,reference=match_for(result,41)
    assert row['status']==('baseline_jank' if duration>.05 else 'baseline_normal')
    assert reference['start_ns']==1500000000
    assert reference['end_ns']==round((1.5+duration)*1e9)
    assert 'analysis_window_basis' not in reference
    assert reference['scope']['frame_window_status']=='unavailable'
    assert row['frame_duration_features']['baseline']['matching_duration_ns'] is None


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('baseline_count',[3,8])
def test_batch_jank_references_keep_individual_severity_windows(tmp_path,windowed,baseline_count):
    markers=('BusinessPaint','jank_event_sync: jank_frames=8')
    baseline_markers=('BusinessPaint',f'jank_event_sync: jank_frames={baseline_count}')
    result=execute(tmp_path,[frame(41+i,1+i*.3,.01,markers) for i in range(8)],
        [frame(901+i,1+i*.3,.005,baseline_markers) for i in range(8)],
        mode='jank_event_sync',windowed=windowed)
    matching=result['analysis']['comparison_contract']['frame_matching']
    assert matching['counts']==dict(baseline_jank=8 if baseline_count>6 else 0,
                                   baseline_normal=0 if baseline_count>6 else 8,unmatched=0)
    assert len(matching['baseline_references'])==8
    for reference in matching['baseline_references']:
        scope=reference['scope']
        assert reference['start_ns']==scope['marker_start_ns']-baseline_count*16_600_000
        assert scope['analysis_end_basis']=='closed_same_process_render_thread_draw_end'
        assert reference['end_ns']==reference['scope']['do_frame_end_ns']


def test_wrong_thread_is_not_used_and_its_own_anomaly_remains(tmp_path):
    result=execute(tmp_path,[frame(41,1.5,.15,name='com.target.app')],
        [frame(901,1.5,.01,tid=300,name='com.target.app'),frame(999,1.5,.2,tid=400,name='com.other.app')])
    matching,row,reference=match_for(result,41)
    assert reference['frame_identity']==901 and reference['thread_id']==300
    assert any(item.get('side')=='baseline' and item.get('thread_id')==400 for item in result['analysis']['findings'])
    scope=matching['matching_audit']['population']['matching_feature_scope']
    assert scope['candidate_frames']<scope['directory_frames']


@pytest.mark.parametrize('start,duration,expected,priority',[
    (1.52,.01,901,'ordinary'),(1.8,.04,902,'long_ordinary'),(1.8,.2,901,'ordinary')])
def test_uncalibrated_reference_uses_priority_then_position(tmp_path,start,duration,expected,priority):
    result=execute(tmp_path,[frame(41,1.5,.15,('TargetOnly',))],
        [frame(901,1.5,.01,('UnrelatedShort',)),frame(902,start,duration,('UnrelatedLong',))])
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==expected
    assert row['quality']=='low'
    if expected==901:assert row['match_basis']=='same_operation_position'
    assert row['baseline_priority']==priority
    assert reference['correspondence_use']=='reference_only'


def test_harmony_does_not_use_aosp_jank_count_for_duration(tmp_path):
    result=execute(tmp_path,[frame(41,1.5,.15,('BusinessPaint',),platform='harmony')],
        [frame(901,1.5,.01,('BusinessPaint','jank_event_sync: jank_frames=99'),platform='harmony'),
         frame(902,1.8,.2,('BusinessPaint','jank_event_sync: jank_frames=1'),platform='harmony')])
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==902
    assert row['baseline_priority']=='jank'
    assert row['frame_duration_features']['baseline']['duration_source']=='actual_frame'
    assert row['frame_duration_features']['baseline']['matching_duration_ns']==200000000


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_same_named_operation_matches_across_step_numbers(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    result=execute(tmp_path,[frame(41,1.,.08,platform=lane)],[frame(91,2.,.005,platform=lane)],
        selected_platform=platform,application_name='com.example.app',
        operation_windows={'target':[(5,800000,1400000)],'baseline':[(6,1800000,2400000)]})
    _,row,ref=match_for(result,41)
    assert ref and ref['scope']['operation_index']==6
    assert row['codrax_context']['baseline']['source_id']=='baseline'
    assert [c['frame_id'] for c in row['preanalysis_candidates']]==[91]


def test_repeated_operation_pools_both_windows(tmp_path):
    result=execute(tmp_path,[frame(41,1.,.08,('PaintCart',))],
        [frame(90,1.,.004,('Other',)),frame(91,2.,.005,('PaintCart',))],
        operation_windows={'target':[(5,800000,1400000)],
                           'baseline':[(5,800000,1400000),(6,1800000,2400000)]})
    matching,row,ref=match_for(result,41)
    group,=matching['matching_audit']['groups']
    assert group['baseline_frame_count']==2
    assert {c['frame_id'] for c in row['preanalysis_candidates']}=={90,91}
    assert ref['frame_identity']==91 and ref['scope']['operation_index']==6


def test_same_name_cannot_borrow_another_execution(tmp_path):
    result=execute(tmp_path,[frame(41,1.,.08)],[frame(91,1.,.005)],baseline_execution='B')
    _,row,ref=match_for(result,41)
    assert ref is None and row['status']=='unmatched' and not row.get('preanalysis_candidates')
    assert '执行 ID' in row['reason_summary']


def test_different_operation_does_not_receive_fallback(tmp_path):
    result=execute(tmp_path,[frame(41,1.5,.15)], [frame(901,1.5,.2)],baseline_operation='close')
    _,row,reference=match_for(result,41)
    assert reference is None and row['status']=='unmatched'
    assert '同名操作' in row['reason_summary']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_full_operation_behavior_blocks_even_identical_jank_frame(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    def population(first,marker):
        return [frame(first+i,1+i*.12,.07 if i==4 else .006,
                      ('SharedDraw' if i==4 else marker,),platform=lane) for i in range(10)]
    names=('H:Pipeline::FlushLayout','H:Pipeline::FlushRender') if platform=='harmony' else ('CartLayout','PlayerDraw')
    result=execute(tmp_path,population(100,names[0]),population(200,names[1]),
                   selected_platform=platform,application_name='com.example.app',frame_cards=True)
    _,row,ref=match_for(result,104)
    assert row['status']=='unmatched' and ref is None and not row.get('preanalysis_candidates')
    assert row['route_reason']=='operation_behavior_mismatch'
    assert row['operation_behavior']['target_marker_frames']==10
    assert row['operation_behavior']['baseline_marker_frames']==10
    assert not row['codrax_context'].get('baseline')
    from perfsage.vnext.frame_card_records import prepare
    findings=prepare(result,dict(run_id='matching-sync'))['analysis']['findings']
    card=next(r['frame_card'] for r in findings if r['observation_id']==row['target_observation_id'])
    assert card['baseline_match']['reason']==row['reason_summary']
    assert '全量帧行为差异' in row['reason_summary']


def test_behavior_gate_ignores_frame_count_length_and_call_repetitions(tmp_path):
    target=[frame(100+i,1+i*.12,.07 if i==3 else .03,('Paint','Paint')) for i in range(8)]
    baseline=[frame(200+i,1+i*.08,.002,('Paint',)) for i in range(24)]
    _,row,ref=match_for(execute(tmp_path,target,baseline),103)
    assert ref and row['preanalysis_candidates']


@pytest.mark.parametrize('n,changed,blocked',[(7,6,False),(10,3,False),(10,4,True)])
def test_marker_coverage_threshold_and_insufficient_evidence(tmp_path,n,changed,blocked):
    target=[frame(100+i,1+i*.1,.07 if i==0 else .005,('Paint','Layout')) for i in range(n)]
    baseline=[frame(200+i,1+i*.1,.005,('Paint',) if i>=n-changed else ('Paint','Layout')) for i in range(n)]
    _,row,ref=match_for(execute(tmp_path,target,baseline),100)
    assert (row.get('route_reason')=='operation_behavior_mismatch') is blocked
    assert (ref is None) is blocked


def test_weighted_distance_can_block_without_a_large_single_marker_delta(tmp_path):
    def markers(first,names):
        return [frame(first+i,1+i*.1,.07 if i==0 else .005,('Paint',names[i%4])) for i in range(12)]
    result=execute(tmp_path,markers(100,['Home','Cart','Search','Profile']),
                   markers(200,['Player','Video','Music','Lyrics']))
    _,row,ref=match_for(result,100)
    assert ref is None
    evidence=row['operation_behavior']
    assert abs(evidence['target_per_mille']-evidence['baseline_per_mille'])==250
    assert evidence['weighted_jaccard_distance']==pytest.approx(2/3)


def test_behavior_gate_filters_only_incompatible_occurrence(tmp_path):
    target=[frame(100+i,1+i*.1,.07 if i==3 else .005,('PaintCart',)) for i in range(9)]
    baseline=[frame(200+i,1+i*.1,.005,('PaintVideo',)) for i in range(9)]
    baseline.extend(frame(300+i,2+i*.1,.005,('PaintCart',)) for i in range(9))
    result=execute(tmp_path,target,baseline,operation_windows={
        'target':[(1,900000,1900000)],'baseline':[(1,900000,1900000),(2,1900000,2900000)]})
    _,row,ref=match_for(result,103)
    assert ref['scope']['operation_index']==2
    assert all(c['frame_id']>=300 for c in row['preanalysis_candidates'])


def test_near_event_beats_longer_same_priority_outside_one_second(tmp_path):
    result=execute(tmp_path,
        [frame(39,1.,.001,('ActivityResume',)),frame(40,1.01,.001),frame(41,1.4,.15,('TargetOnly',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(900,1.01,.001),
         frame(901,1.4,.01,('NearOnly',)),frame(902,2.4,.04,('FarOnly',))])
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert row['selection_tier']=='key_event_proximity'


@pytest.mark.parametrize('baseline',[
    [frame(901,1.5,.2,name='another.app')],
    [frame(901,1.5,.2,platform='harmony')],
])
def test_missing_platform_or_unambiguous_thread_stays_unmatched(tmp_path,baseline):
    _,row,reference=match_for(execute(tmp_path,[frame(41,1.5,.15)],baseline),41)
    assert reference is None and row['status']=='unmatched'
    assert row['sub_reason']=='baseline_thread_or_frame_type_unavailable_or_ambiguous'


def test_same_name_threads_remain_matchable_without_process_names(tmp_path):
    _,row,reference=match_for(execute(tmp_path,[frame(41,1.5,.15)],
        [frame(901,1.5,.2,tid=300),frame(902,1.6,.2,tid=400)]),41)
    assert row['status']=='baseline_jank'
    assert reference is not None
    assert row['baseline_thread_identity']['process_name'] is None


def test_uncalibrated_batch_obeys_unique_reference_capacity(tmp_path):
    result=execute(tmp_path,[frame(41,1.3,.15),frame(42,1.6,.15)], [frame(901,1.5,.2)])
    matching=result['analysis']['comparison_contract']['frame_matching']
    matched=[row for row in matching['rows'] if row['status']!='unmatched']
    assert len(matching['rows'])==2 and len(matched)==1
    assert all(row['matching_route']=='aligned' and row['correspondence_use']=='reference_only' for row in matched)
    assert len(matching['baseline_references'])==1
    assert len({row['baseline_observation_id'] for row in matched})==1


@pytest.mark.parametrize('route',['aosp','guest','harmony'])
def test_ranked_candidates_survive_without_operation_catalogue(tmp_path,route):
    from perfsage.vnext.frame_card_records import prepare
    platform='harmony' if route=='harmony' else 'aosp'
    target=[frame(101,1,.065,platform=platform)]
    baseline=[frame(201,1,.012,platform=platform),frame(202,1.04,.012,platform=platform)]
    result=execute(tmp_path,target,baseline,selected_platform=route,frame_cards=True,
                   operation_windows={'target':[],'baseline':[]},application_name='com.example.app')
    _,row,reference=match_for(result,101)
    ranked=row['preanalysis_candidates']
    assert [c['rank'] for c in ranked]==[1,2]
    assert {c['frame_id'] for c in ranked}=={201,202}
    assert all(c['source_id']=='baseline' and c['thread_id']==100 for c in ranked)
    records=prepare(result,dict(run_id='matching-sync'))['analysis']['findings']
    card=next(r['frame_card'] for r in records if r['side']=='target')
    assert card['preanalysis_candidates']==ranked
    assert card['baseline']['vsync_id']==reference['frame_identity']


@pytest.mark.parametrize('route',['aosp','guest','harmony'])
def test_ranked_normal_baseline_survives_frame_card_and_summary(tmp_path,route):
    platform='harmony' if route=='harmony' else 'aosp'
    events=('com.example.Profile.open','draw-VRI[Profile]')
    target=[frame(101,1,.065,events,platform=platform)]
    baseline=[frame(201,1,.012,events,platform=platform)]
    result=execute(tmp_path/'default',target,baseline,selected_platform=route,frame_cards=True,
                     application_name='com.example.app')
    _,row,_=match_for(result,101)
    ranked,=row['preanalysis_candidates']
    assert ranked['rank']==1 and ranked['frame_id']==201 and ranked['state']==0
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.version_summary import _frame
    records=prepare(result,dict(run_id='matching-sync'))['analysis']['findings']
    target_record=next(record for record in records if record['observation_id']==row['target_observation_id'])
    assert target_record['frame_card']['preanalysis_candidates']==[ranked]
    assert _frame(target_record)['preanalysis_candidates']==[ranked]


def test_both_tied_baseline_candidates_are_preserved(tmp_path):
    result=execute(tmp_path,[frame(101,1.1,.065)],[frame(201,1,.012),frame(202,1.2,.012)],
                   selected_platform='aosp',application_name='com.example.app',frame_cards=True)
    _,row,_=match_for(result,101)
    assert len(row['preanalysis_candidates'])==2


@pytest.mark.parametrize('route',['aosp','guest','harmony'])
def test_fixed_target_centers_contribute_to_normalized_reference_score(tmp_path,route):
    platform='harmony' if route=='harmony' else 'aosp'
    markers=[('measure','draw'),('measure','draw'),('measure','draw'),('layout','draw'),
             ('draw',),('draw',),('measure','draw'),('measure','draw'),('layout','draw'),
             ('layout','draw'),('draw',),('measure','draw')]
    target=[frame(100+i,1+.08*i,.065 if i in (4,8) else .014,points,platform=platform)
            for i,points in enumerate(markers)]
    baseline=[frame(300+i,1+.075*i,.012,points,platform=platform)
              for i,points in enumerate(markers)]
    result=execute(tmp_path,target,baseline,selected_platform=route)
    references=[]
    for identity in (104,108):
        _,row,reference=match_for(result,identity)
        evidence=row['selection_evidence']
        term=evidence['target_competition']
        cosine=evidence['frame_svd']['cosine_similarity']
        assert term['affinity']==pytest.approx(max(0.,cosine-term['strongest_other_cosine']))
        assert evidence['identity_score']==pytest.approx((term['original_score']+.24*term['affinity'])/1.24)
        assert term['weight']==pytest.approx(.24/1.24)
        assert row['correspondence_use']=='reference_only'
        references.append(reference['frame_identity'])
    assert references[0]<references[1]
