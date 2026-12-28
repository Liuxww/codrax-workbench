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
            missing_render=(),refresh_hz=60.,baseline_execution='A',operation_names=None):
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
                test_case_execution_id=execution,operation_index=index,
                operation_name=operation_names[index] if operation_names else 'open' if side=='target' else baseline_operation,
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
@pytest.mark.parametrize('stamp',[1.2,1.3])
def test_weak_resume_match_uses_first_callback_before_jank_priority(tmp_path,windowed,stamp):
    result=execute(tmp_path,[frame(39,1.,.001,('ActivityResume',)),frame(41,1.01,.15,('TargetOnly',))],
        [frame(899,1.,.001,('ActivityResume',)),frame(901,1.01,.005,('FirstOnly',)),frame(902,stamp,.2,('LongestOnly',))],windowed=windowed)
    matching,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert row['baseline_priority']=='ordinary'
    assert row['status']=='baseline_normal'
    assert row['selection_evidence']['reference_position_residual_us']==0
    assert row['quality']=='low'
    assert matching['algorithm']=='exact_operation_frame_correspondence/9-harmony-radar-window'
    assert matching['matching_audit']['population']['matching_feature_scope']['anomaly_discovery_preserved']
    assert any(item.get('side')=='baseline' and item.get('metric_kind')=='jank' for item in result['analysis']['findings'])


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('case',['shared','normal','occupied','execution','thread'])
def test_baseline_card_preserves_operation_evidence(tmp_path,platform,windowed,case):
    from perfsage.vnext.frame_card_records import prepare
    lane='harmony' if platform=='harmony' else 'aosp'
    target=[frame(100,1.,.08 if case in ('shared','occupied') else .01,platform=lane)]
    if case=='normal':target.append(frame(101,1.5,.01,platform=lane))
    baseline=[frame(900,1.,.08,tid=200,platform=lane,
                    name='com.other.app' if case=='thread' else 'com.example.app')]
    if case=='occupied':baseline.append(frame(901,1.3,.10,tid=200,platform=lane))
    out=execute(tmp_path,target,baseline,frame_cards=True,selected_platform=platform,windowed=windowed,
                application_name='com.example.app',baseline_execution='B' if case=='execution' else 'A')
    matching=out['analysis']['comparison_contract']['frame_matching']
    assert len(matching['rows'])==int(case in ('shared','occupied'))
    report=prepare(out,dict(run_id='reverse'))['analysis']
    cards={r['frame_card']['target']['vsync_id']:r['frame_card'] for r in report['findings']
           if r['metric_kind']=='jank' and r.get('frame_card')}
    card=cards[901 if case=='occupied' else 900]
    assert card['comparison_direction']=='baseline_to_target'
    match=card['baseline_match']
    if case in ('shared','normal','occupied'):
        binding=card['drawing_timeline']
        series=report['drawing_series'][binding['series_id']]
        assert (series['target_source'],series['target_tid'])==('target',100)
        assert (series['baseline_source'],series['baseline_tid'])==('baseline',200)
        assert series['baseline_jank_cards'][str(binding['positions'][1])]==card['frame_key']
        assert series['intervals'] and len(report['drawing_series'])==1
        if case=='shared':
            assert binding==cards[100]['drawing_timeline']
            assert binding['positions']==[200000,200000]
        if case=='normal':
            assert match['matched'] and card['baseline']['frame_status']=='normal'
            assert binding['positions']==[200000 if card['baseline']['vsync_id']==100 else 700000,200000]
            assert {c['side'] for c in card['preanalysis_candidates']}=={'target'}
        if case=='occupied':
            assert binding['positions']==[None,500000]
            assert '目标' in match['reason']
    else:
        assert 'drawing_timeline' not in card
    if case not in ('normal','shared'):
        assert not match['matched'] and card['baseline'] is None
        assert not card['difference_results'] and not card['target'].get('frame_attribution_difference')
        conditions=match['matching_conditions']
        assert conditions['target']['thread_id']==200
        if case=='execution':
            assert '目标同用例下缺少相同执行 ID' in match['reason'] and conditions['baselines']==[]
        else:
            peer,=conditions['baselines']
            assert peer['source_id']=='target' and peer['thread_id']==100
            if case=='thread':assert peer['rejection']==match['reason']


@pytest.mark.parametrize('size,count,radar',[(20,1,False),(130,10,False),(130,10,True),(2900,1,False)])
def test_harmony_operation_charts_survive_short_long_and_batched_windows(tmp_path,size,count,radar):
    from perfsage.vnext.frame_card_records import prepare
    hits=(15,40,80,110)
    marker='H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), filterType=0, timestamp=1001000000(ns)'
    def series(first):
        return [frame(first+10000*k+i,1.+k*70+.02*i,.06 if i==5 else .004,
                      (marker,) if radar and i in hits else ('BusinessPaint',),platform='harmony')
                for k in range(count) for i in range(size) if i not in (6,7,8)]
    duration=max(2000000,size*20000)
    starts=[1000000+70000000*k for k in range(count)]
    out=execute(tmp_path,series(100),series(500000),selected_platform='harmony',
        mode='jank_event_sync' if radar else 'frame_duration',
        application_name='com.example.app',frame_cards=True,
        operation_windows=[(k,start,start+duration) for k,start in enumerate(starts,1)],
        operation_names={k:f'open{k}' for k in range(1,count+1)})
    report=prepare(out,dict(run_id='chart-coverage'))['analysis']
    charts=report['drawing_series']
    cards=[r['frame_card'] for r in report['findings'] if r['side']=='target' and r.get('frame_card')]
    assert len(charts)==count
    assert len(cards)==count*(len(hits) if radar else 1)
    assert {card['drawing_timeline']['series_id'] for card in cards}==set(charts)
    for card in cards:
        lane=charts[card['drawing_timeline']['series_id']]
        assert lane['operation_duration_us']==[duration,duration]
        assert lane['target'].count(';')==lane['baseline'].count(';')==size-3
        assert set(lane['baseline_jank_cards'])=={p.split(',')[0] for p in lane['baseline'].split(';') if p.endswith(',1')}
        if size==20:
            assert lane['intervals'][0]['signal']=='window'


def test_equal_behavior_prefers_nearer_radar_reference_and_keeps_duration_features(tmp_path):
    result=execute(tmp_path,[frame(41,1.5,.01,('BusinessPaint','jank_event_sync: jank_frames=8'))],
        [frame(901,1.5,.005,('BusinessPaint','jank_event_sync: jank_frames=6')),
         frame(902,1.7,.2,('BusinessPaint','jank_event_sync: jank_frames=2'))],mode='jank_event_sync')
    doc,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert row['frame_duration_features']['target']['matching_duration_ns']==142600000
    assert row['frame_duration_features']['baseline']['matching_duration_ns']==104400000
    stage=doc['drawing_stages'][0]
    assert '700000,142600,1;' in stage['target_points']
    assert '700000,104400;' in stage['baseline_points']
    # Unselected radar frame: 2 periods plus the remaining 199.8 ms after the marker.
    assert '900000,233000;' in stage['baseline_points']
    assert row['frame_duration_features']['baseline']['actual_duration_ns']==5000000
    assert row['status']=='baseline_normal'
    assert reference['end_ns']-reference['start_ns']==104400000
    assert row['correspondence_use']=='matched'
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


@pytest.mark.parametrize('start,duration',[(1.52,.01),(1.8,.04),(1.8,.2)])
def test_uncalibrated_reference_uses_position_before_priority(tmp_path,start,duration):
    result=execute(tmp_path,[frame(41,1.5,.15,('TargetOnly',))],
        [frame(901,1.5,.01,('UnrelatedShort',)),frame(902,start,duration,('UnrelatedLong',))])
    _,row,reference=match_for(result,41)
    assert reference['frame_identity']==901
    assert row['quality']=='low'
    assert row['match_basis']=='same_operation_position'
    assert row['baseline_priority']=='ordinary'
    assert reference['correspondence_use']=='matched'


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
def test_identical_distribution_survives_different_markers(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    def population(first,marker):
        return [frame(first+i,1+i*.12,.07 if i==4 else .006,
                      ('SharedDraw' if i==4 else marker,),platform=lane) for i in range(10)]
    names=('H:Pipeline::FlushLayout','H:Pipeline::FlushRender') if platform=='harmony' else ('CartLayout','PlayerDraw')
    result=execute(tmp_path,population(100,names[0]),population(200,names[1]),
                   selected_platform=platform,application_name='com.example.app',frame_cards=True)
    _,row,ref=match_for(result,104)
    assert ref and row.get('route_reason')!='operation_behavior_mismatch'


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
def test_same_two_drawing_bursts_survive_tail_reweighting(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    def bursts(first,gap,tail,period):
        frames=[]
        t=1.
        for i in range(30):
            duration=.06 if i==4 and first==100 else .035 if i in (2,4,6) else .005
            frames.append(frame(first+i,t,duration,('OpeningLayout',),platform=lane))
            t+=max(.016,duration+.001)
        frames.extend(frame(first+30+i,t+gap+i*period,.004,('ContentDraw',),platform=lane)
                      for i in range(tail))
        return frames
    result=execute(tmp_path,bursts(100,3.,60,.05),bursts(500,3.8,300,1/60),
                   selected_platform=platform,application_name='com.example.app',
                   operation_windows=[(1,800000,12000000)])
    _,row,ref=match_for(result,104)
    assert row.get('route_reason')!='operation_behavior_mismatch'
    assert ref and 500<=ref['frame_identity']<530


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('valley,normal_duration',[(True,.001),(True,.002),(False,.001)])
def test_continuous_short_phase_and_local_conflict(tmp_path,platform,valley,normal_duration):
    lane='harmony' if platform=='harmony' else 'aosp'
    def series(first,low):
        return [frame(first+i,.8+i*.1,.065 if first==100 and i in (5,34) else
                      normal_duration if low and 20<=i<50 else .012,('Paint',),platform=lane)
                for i in range(71)]
    result=execute(tmp_path,series(100,True),series(300,valley),
                   selected_platform=platform,application_name='com.example.app',
                   operation_windows=[(1,800000,8000000)],frame_cards=True)
    doc,row,ref=match_for(result,134)
    assert [s[2] for s in doc['drawing_stages'][0]['target']]==[1,-1,1]
    assert match_for(result,105)[2]
    if valley:
        if normal_duration==.001:
            # Identical cadence alone cannot support a 65:1 duration gap.
            assert ref is None and row['sub_reason']=='event_position_mismatch'
            return
        assert ref and 320<=ref['frame_identity']<350
        return
    assert ref is None and not row.get('preanalysis_candidates')
    assert row['route_reason']=='operation_behavior_mismatch'
    assert not row['codrax_context'].get('baseline')
    assert '低绘制阶段' in row['reason_summary']
    from perfsage.vnext.frame_card_records import prepare
    findings=prepare(result,dict(run_id='matching-sync'))['analysis']['findings']
    card=next(r['frame_card'] for r in findings if r['observation_id']==row['target_observation_id'])
    assert card['baseline_match']['reason']==row['reason_summary']


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('valley',[True,False])
def test_uncertain_shoulders_join_low_phase_before_pairing(tmp_path,platform,valley):
    lane='harmony' if platform=='harmony' else 'aosp'
    def series(first,low):
        rows=[]
        counts=[10,10,4,4,1,1,4,4,10,10,10] if low else [10]*11
        for n,count in enumerate(counts):
            for k in range(count):
                rows.append(frame(first+n*10+k,.8+n*.5+k*.5/count,
                    .065 if n==4 and not k and low else .004,platform=lane))
        return rows
    result=execute(tmp_path,series(100,True),series(300,valley),selected_platform=platform,
                   application_name='com.example.app',operation_windows=[(1,800000,6500000)],frame_cards=True)
    doc,row,_=match_for(result,140)
    stages=doc['drawing_stages'][0]
    assert [s[2] for s in stages['target']]==[1,-1,1]
    low=stages['target'][1]
    assert low[:2]==[1000000,4000000]
    assert not low[4] and row.get('route_reason')!='operation_behavior_mismatch'
    if valley:assert low[3]==stages['baseline'][1][3]>0


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('peer',['same','flat','repeat','shifted','one_bin'])
def test_drawing_neighborhood_without_click_requires_distinct_local_change(tmp_path,platform,peer):
    lane='harmony' if platform=='harmony' else 'aosp'
    def sample(first,variant):
        rows=[]
        for n in range(161):
            at=n-(110 if variant=='shifted' else 80)
            if variant!='flat' and -10<=at<(0 if variant=='one_bin' else 10) and at%4:continue
            layout=at==0 or (variant=='repeat' and at==40)
            markers=('VRI[Reader]-relayoutWindow#first=false','LayoutTitle','DrawArticle') if layout else ('Paint',)
            start=.8+n*.025
            if variant=='one_bin' and 0<at<10:
                start=2.87+(at-1)*.02
            rows.append(frame(first+n,start,.065 if at==0 and first==100 else .004,markers,platform=lane))
        return rows
    target=sample(100,'one_bin' if peer=='one_bin' else 'same')
    result=execute(tmp_path,target,sample(300,peer),selected_platform=platform,
        frame_cards=True,application_name='com.example.app',operation_windows=[(1,800000,5000000)])
    _,row,_=match_for(result,180)
    evidence=row['selection_evidence']['drawing_neighborhood']
    assert evidence['confirmed']==(peer=='same')
    assert row['correspondence_use']=='matched'
    if peer=='same':
        assert row['selection_tier']=='drawing_neighborhood'
        assert evidence['shape_error']==0 and evidence['stage_delta_us']==0
    if peer=='shifted':assert evidence['stage_delta_us']==750000


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('peer',['dense','shifted','partial'])
def test_local_sparse_interval_uses_arrivals_and_protects_neighbors(tmp_path,platform,peer):
    lane='harmony' if platform=='harmony' else 'aosp'
    def series(first):
        rows=[]
        for i in range(160):
            # 20 -> 4 Hz with unchanged aggregate work. The baseline has
            # a different initial phase and can end during the comparison.
            if first==300 and peer=='partial' and i>=84:
                break
            sparse=(60<=i<120 if first==100 else i<20 or (peer=='shifted' and 80<=i<140))
            if sparse and i%5 or i in (41,81,141):
                continue
            duration=.06 if i in (40,80,140) else .01 if sparse else .002
            rows.append(frame(first+i,.8+i*.05,duration,('Paint',),platform=lane))
        return rows
    result=execute(tmp_path,series(100),series(300),selected_platform=platform,frame_cards=True,
                   application_name='com.example.app',operation_windows=[(1,800000,9000000)])
    doc,row,ref=match_for(result,180)
    interval=doc['drawing_stages'][0]
    assert interval['signal']=='density'
    assert [(s[0],s[1]) for s in interval['target'] if s[2]<0]==[(3000000,6000000)]
    if peer!='dense':
        assert not any(s[4] for s in interval['target'])
        assert row.get('route_reason')!='operation_behavior_mismatch'
        if peer=='shifted':
            valley=next(s for s in interval['target'] if s[2]<0)
            counterpart=next(s for s in interval['baseline'] if s[3]==valley[3])
            assert valley[3]>0 and counterpart[:2]==[4000000,7000000]
        return
    assert ref is None and row['route_reason']=='operation_behavior_mismatch'
    assert row['operation_behavior']['signal']=='density'
    # The peer has a dense run following its sparse prefix, not a
    # second copy of the target valley at offsets 3–6 s.
    context=interval['baseline'][-1]
    assert row['operation_behavior']['context_start_us']==context[0]==1000000
    assert row['operation_behavior']['context_end_us']==context[1]>7000000
    assert interval['missing']==[dict(side='target',start_us=3000000,end_us=6000000,
        context_start_us=context[0],context_end_us=context[1])]
    assert not any(s[4] for s in interval['baseline'])
    from perfsage.vnext.frame_card_records import prepare
    prepared=prepare(result,dict(run_id='sparse-report'))['analysis']
    records=prepared['findings']
    pages={r['observation_id']:r['frame_card'] for r in records if r.get('frame_card')}
    blocked=pages[row['target_observation_id']]['drawing_timeline']
    assert blocked['positions']==[4000000]
    assert set(blocked)=={'series_id','positions'}
    assert list(prepared['drawing_series'])==[blocked['series_id']]
    shared=prepared['drawing_series'][blocked['series_id']]
    assert shared['intervals'][0]['target']==interval['target']
    assert shared['intervals'][0]['missing']==interval['missing']
    duration=pages[row['target_observation_id']]['target']['frame_duration_ms']
    assert f'4000000,{round(duration*1000)},1;' in shared['target']
    assert shared['target'].count(';')==len(series(100))
    assert shared['baseline'].count(';')==len(series(300))
    for identity in (140,240):
        _,neighbor,chosen=match_for(result,identity)
        assert chosen and neighbor['preanalysis_candidates']
        chart=pages[neighbor['target_observation_id']]['drawing_timeline']
        assert len(chart['positions'])==2
        assert set(chart)=={'series_id','positions'}
        assert chart['series_id']==blocked['series_id']
        # A continuous peer run is split in proportion to the two
        # surrounding bursts. There is no fabricated 3–6 s exclusion.
        seam=context[0]+(context[1]-context[0])*3000000/(3000000+interval['target'][-1][1]-6000000)
        assert all(((c['frame_id']-300)*50000<seam if identity==140 else (c['frame_id']-300)*50000>=seam)
                   for c in neighbor['preanalysis_candidates'])


@pytest.mark.parametrize('paired',[True,False])
def test_click_without_drawing_change_keeps_one_stage(tmp_path,paired):
    def series(first):
        return [frame(first+i,1+i*.1,.07 if i==14 else .008) for i in range(28)]
    tap=[(100,'ACTION_DOWN',2.02,2.021),(100,'ACTION_UP',2.06,2.061)]
    result=execute(tmp_path,series(100),series(200),target_calls=tap,
                   baseline_calls=[(tid,name,a+.2,b+.2) for tid,name,a,b in tap] if paired else [])
    doc,row,_=match_for(result,114)
    assert row.get('route_reason')!='operation_behavior_mismatch'
    assert len(doc['drawing_stages'])==1
    assert not doc['drawing_stages'][0]['click']
    events=doc['drawing_stages'][0]['events']
    click=next(e for e in events['target'] if e[1]=='click')
    if paired:
        other=next(e for e in events['baseline'] if e[1]=='click')
        assert other[3]==click[3]>0 and other[0]-click[0]==200000
        assert all(c['frame_id']>=213 for c in row['preanalysis_candidates'])
    else:assert not click[3]


@pytest.mark.parametrize('ys,label',[
    ((20,20,20),'stationary'),((20,10,20),'return'),((20,10,0),'up'),
])
def test_touch_trajectory_is_display_evidence_not_a_phase(tmp_path,ys,label):
    frames=[frame(100+i,1+i*.1,.07 if i==6 else .008,platform='harmony') for i in range(20)]
    calls=[(100,f'H:DispatchTouchEvent id:0, pointX=10 pointY={y} type={typ}',
            1.52+i*.01,1.521+i*.01) for i,(typ,y) in enumerate(zip((0,2,1),ys))]
    result=execute(tmp_path,frames,frames,target_calls=calls,baseline_calls=calls,
        selected_platform='harmony',application_name='com.example.app',frame_cards=True)
    doc,_,_=match_for(result,106)
    interval,=doc['drawing_stages']
    for side in ('target','baseline'):
        event=next(e for e in interval['events'][side] if e[1]=='gesture')
        assert event[2]=='DispatchTouchEvent:'+label
        assert event[3]>0


def test_last_burst_before_pause_stays_together_across_bin_edges(tmp_path):
    def series(first,tail):
        starts=[i*.05 for i in range(20)]+tail+[3,3.02]
        return [frame(first+i,.8+t,.065 if t==tail[-1] else .005,platform='harmony')
                for i,t in enumerate(starts)]
    result=execute(tmp_path,series(100,[1.01,1.05,1.13,1.22,1.32]),series(300,[1.13,1.22]),
        selected_platform='harmony',application_name='com.example.app',frame_cards=True)
    doc,row,ref=match_for(result,124)
    interval,=doc['drawing_stages']
    for side in ('target','baseline'):
        burst,pause=interval[side]
        assert 1320000<burst[1]==pause[0]<3000000
    assert ref and any(c['frame_id']==321 for c in row['preanalysis_candidates'])


@pytest.mark.parametrize('event', ['click', 'focus'])
@pytest.mark.parametrize('baseline_levels', [(0,1,0,1), (1,0,1)])
def test_aligned_event_keeps_third_stage_despite_other_jank(tmp_path,event,baseline_levels):
    def series(target):
        rows=[]
        for k,dense in enumerate((1,0,1,0,1) if target else baseline_levels):
            for i in range(80 if dense else 10):
                selected=k==2 and i==0
                slow=selected if target else k==i==0
                rows.append(frame((41 if target else 91) if selected else 1000+k*100+i,
                                  1+k*2+i*(.025 if dense else .2),.09 if slow else .005,
                                  ('ClickWork',) if selected or k==0 else ()))
        return rows
    calls=([(100,'ACTION_DOWN',5.76,5.761),(100,'ACTION_UP',5.81,5.811)] if event=='click'
           else [(100,'MSG_WINDOW_FOCUS_CHANGED',5.81,5.811)])
    result=execute(tmp_path,series(True),series(False),target_calls=calls,baseline_calls=calls,
                   selected_platform='guest',operation_windows=[(1,1000000,16000000)])
    doc,row,ref=match_for(result,41)
    span=doc['drawing_stages'][0]
    assert span['target'][2][3]==span['baseline'][2][3]>0
    assert ref['frame_identity']==91 or 1200<ref['frame_identity']<1300
    # Ordinary drawing boundaries inform ranking without excluding neighbouring candidates.
    assert row['preanalysis_candidates'][0]['frame_id']==ref['frame_identity']


@pytest.mark.parametrize('with_click',[False,True])
def test_idle_prefix_ends_at_first_draw_and_cannot_steal_a_pair(tmp_path,with_click):
    def series(target):
        start=1. if target else 6.36
        rows=[frame(1000+i,start+.02*i,.009) for i in range(105)]
        rows.extend(frame(2000+i,start+2.1+.16*i,.001) for i in range(22))
        rows.append(frame(41 if target else 91,start+5.73,.09 if target else .005,('ClickWork',)))
        return rows
    def tap(start):
        return [(100,'ACTION_DOWN',start+2.36,start+2.361),
                (100,'ACTION_UP',start+2.41,start+2.411)] if with_click else []
    result=execute(tmp_path,series(True),series(False),target_calls=tap(1.),baseline_calls=tap(6.36),
                   selected_platform='guest',operation_windows=[(1,1000000,16000000)])
    doc,_,ref=match_for(result,41)
    stages=doc['drawing_stages']
    left,right=([part for span in stages for part in span[side]] for side in ('target','baseline'))
    assert right[0]==[0,5360000,-1,0,False]
    assert right[1][0]==5360000
    assert left[-1][3]==right[-1][3]>0
    assert ref['frame_identity']==91


@pytest.mark.parametrize('baseline_changes',[True,False])
def test_paired_click_with_sustained_density_change_splits_both_clocks(tmp_path,baseline_changes):
    def series(first,shift):
        return [frame(first+i,.8+shift+.05*i,.07 if i==60 else .006)
                for i in range(110) if i<50 or i%5==0 or (first==300 and not baseline_changes)]
    click=[(100,'ACTION_DOWN',3.25,3.251),(100,'ACTION_UP',3.30,3.301)]
    result=execute(tmp_path,series(100,0),series(300,.2),target_calls=click,
        baseline_calls=[(tid,name,a+.2,b+.2) for tid,name,a,b in click],
        operation_windows=[(1,800000,7000000)])
    doc,_,_=match_for(result,160)
    opening,after=doc['drawing_stages']
    assert after['click']
    assert opening['target'][-1][1]==after['target'][0][0]==2500000
    assert opening['baseline'][-1][1]==after['baseline'][0][0]==2700000


@pytest.mark.parametrize('paired',[True,False])
def test_early_window_focus_does_not_split_short_prefix(tmp_path,paired):
    def series(first,offset):
        return [frame(first+i,1+offset+i*.05,.065 if i==90 else .004)
                for i in range(190) if not 60<=i<120 or i%5==0]
    focus='MSG_WINDOW_FOCUS_CHANGED'
    result=execute(tmp_path,series(100,0),series(400,.2),
        target_calls=[(100,focus,1.5,1.501)],
        baseline_calls=[(100,focus,1.7,1.701)] if paired else [],
        selected_platform='guest',application_name='com.example.app',
        operation_windows=[(1,800000,11000000)])
    doc,row,_=match_for(result,190)
    spans=doc['drawing_stages']
    assert [s['signal'] for s in spans]==['density']
    assert [s[2] for s in spans[-1]['target']]==[1,-1,1]
    if paired:
        assert spans[0]['events']['target'][0][0]==700000
        assert spans[0]['events']['baseline'][0][0]==900000
        assert row['preanalysis_candidates']
        assert all(c['frame_id']>=410 for c in row['preanalysis_candidates'])


def test_opening_focus_does_not_consume_an_unsegmented_baseline(tmp_path):
    def series(target):
        return [frame((100 if target else 600)+i,1.+.02*i,.065 if target and i==125 else .004)
                for i in range(190) if not target or i>=50 or i%10==0]
    focus=[(100,'MSG_WINDOW_FOCUS_CHANGED',1.51,1.511)]
    result=execute(tmp_path,series(True),series(False),target_calls=focus,baseline_calls=focus,
                   selected_platform='guest',operation_windows=[(1,1000000,5000000)])
    doc,_,_=match_for(result,225)
    span,=doc['drawing_stages']
    opening,drawing=span['target']
    peer,=span['baseline']
    assert opening[3]==0
    assert drawing[3]==peer[3]>0


@pytest.mark.parametrize('anchors,peer_size',[(0,290),(1,290),(2,290),(2,340)])
def test_tail_requires_repeated_aligned_cadence_changes(tmp_path,anchors,peer_size):
    def series(first,size,shift):
        stops=(75+shift,225+shift)[:anchors]
        return [frame(first+i,.8+.02*i,.065 if i==375 else .004)
                for i in range(size) if not any(end-6<i<end for end in stops)
                and i not in (376,377,378)]
    result=execute(tmp_path,series(100,450,0),series(600,peer_size,15),
        selected_platform='guest',application_name='com.example.app',
        operation_windows=[(1,800000,10000000)])
    doc,row,ref=match_for(result,475)
    span=doc['drawing_stages'][0]
    if anchors<2:
        assert not span.get('missing')
        assert row.get('route_reason')!='operation_behavior_mismatch'
        return
    tail,=span['missing']
    assert tail['signal']=='coverage' and tail['side']=='target'
    assert tail['start_us']==span['baseline'][-1][1]-300000
    assert [s[0] for s in span['target'][:-1]]==[0,1500000,4500000]
    assert [s[0] for s in span['baseline']]==[0,1800000,4800000]
    assert [s[3] for s in span['target'][:-1]]==[s[3] for s in span['baseline']]
    assert span['target'][-1][0]==tail['start_us'] and span['target'][-1][4]
    assert not any(s[4] for s in span['baseline'])
    assert ref is None and row['route_reason']=='operation_behavior_mismatch'
    assert '超出基线观测范围' in row['reason_summary']


@pytest.mark.parametrize('short_tail',[True,False])
def test_stretched_changes_preserve_independent_short_frame_tail(tmp_path,short_tail):
    def series(first,second,short):
        return [frame(first+i,1.+.02*i,.065 if i==100 else
                      (.001 if short and i>=400 else .005),platform='harmony')
                for i in range(550) if not any(end-6<i<end for end in (100,second))
                and i not in (101,102,103)]
    result=execute(tmp_path,series(100,250,short_tail),series(800,200,False),
        selected_platform='harmony',application_name='com.example.app',
        operation_windows=[(1,1000000,12500000)])
    doc,row,ref=match_for(result,200)
    span=doc['drawing_stages'][0]
    assert [s[0] for s in span['target']]==[0,2000000,5000000]+([8000000] if short_tail else [])
    assert [s[0] for s in span['baseline']]==[0,2000000,4000000]
    assert span['target'][-1][3]==span['baseline'][-1][3]>0
    assert not span.get('missing')
    assert ref and 900<=ref['frame_identity']<1000
    assert row['preanalysis_candidates'][0]['frame_id']==ref['frame_identity']


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('reverse',[False,True])
def test_partial_tail_keeps_prefix_and_excludes_both_suffixes(tmp_path,platform,reverse):
    lane='harmony' if platform=='harmony' else 'aosp'
    def series(first,short):
        changes=(100,250 if short else 200)
        # Android and guest card windows follow radar periods, not callback cost.
        def markers(i):
            if lane=='harmony':
                return ('BusinessPaint',)
            periods=9 if i in (100,549) else 1 if short and i>=400 else 4
            return ('BusinessPaint',f'jank_event_sync: jank_frames={periods}')
        return [frame(first+i,1.+.02*i,.065 if i in (100,549) else
                      .001 if short and i>=400 else .005,markers(i),platform=lane)
                for i in range(550) if not any(end-6<i<end for end in changes)
                and not (short and i in (398,399)) and i not in (101,102,103)]
    result=execute(tmp_path,series(100,not reverse),series(800,reverse),
        mode='frame_duration' if lane=='harmony' else 'jank_event_sync',
        selected_platform=platform,application_name='com.example.app',
        operation_windows=[(1,1000000,12500000)])
    doc,row,ref=match_for(result,200)
    assert ref and row['preanalysis_candidates']
    span=doc['drawing_stages'][0]
    split,steady=(span['baseline'],span['target']) if reverse else (span['target'],span['baseline'])
    assert split[-1][4] and split[-1][0]==8000000
    assert not steady[-1][4] and steady[-1][0]==4000000
    assert [(r['signal'],r['start_us']) for r in span['missing']]==[
        ('short_tail',8000000),('continued_tail',7000000)]
    _,row,ref=match_for(result,649)
    assert ref is None and row['route_reason']=='operation_behavior_mismatch'
    assert '极短帧' in row['reason_summary']


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('reverse',[False,True])
def test_unpaired_valley_keeps_three_dense_pairs(tmp_path,platform,reverse):
    lane='harmony' if platform=='harmony' else 'aosp'
    def series(first,split):
        changes=[100] if split else [115,210]
        return [frame(first+i,.8+.02*i,.065 if i in changes else .004,platform=lane)
                for i in range(550 if split else 450)
                if not any(end-6<i<end or end<i<end+4 for end in changes)
                and not (split and 175<=i<350 and i%5)]
    result=execute(tmp_path,series(100,not reverse),series(800,reverse),
        selected_platform=platform,application_name='com.example.app',
        operation_windows=[(1,800000,12000000)])
    doc,row,ref=match_for(result,215 if reverse else 200)
    span=doc['drawing_stages'][0]
    split,steady=(span['baseline'],span['target']) if reverse else (span['target'],span['baseline'])
    assert [s[0] for s in split]==[0,2000000,3500000,7000000]
    assert [s[0] for s in steady]==[0,2300000,4200000]
    assert split[2][4] and not any(s[4] for s in steady)
    assert [s[3] for s in split if not s[4]]==[s[3] for s in steady]
    assert ref and row['preanalysis_candidates']
    low,high=(900,975) if reverse else (915,1010)
    assert low<=ref['frame_identity']<high
    assert row['preanalysis_candidates'][0]['frame_id']==ref['frame_identity']


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_first_aligned_change_excludes_later_local_jank(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    def series(first,changes,jank):
        return [frame(first+i,1.+.02*i,.065 if i==jank else .012 if i in changes else .005,platform=lane)
                for i in range(330) if not any(end-6<i<end for end in changes)
                and not jank<i<jank+4]
    result=execute(tmp_path,series(100,[100],100),series(600,[92,210],210),
        selected_platform=platform,application_name='com.example.app',
        operation_windows=[(1,1000000,8000000)])
    doc,row,ref=match_for(result,200)
    span=doc['drawing_stages'][0]
    assert not span.get('missing')
    assert span['target'][1][3]==span['baseline'][1][3]>0
    assert ref and row['preanalysis_candidates']
    assert all(692<=c['frame_id']<810 for c in row['preanalysis_candidates'])


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_cadence_pairs_restrict_candidates_when_baseline_continues(tmp_path,platform):
    lane='harmony' if platform=='harmony' else 'aosp'
    def series(first,size,shift):
        return [frame(first+i,.8+.02*i,.065 if first==100 and i==225 else .004,platform=lane)
                for i in range(size) if not any(end-6<i<end for end in (75+shift,225+shift))
                and (first!=100 or i not in (226,227,228))]
    result=execute(tmp_path,series(100,290,0),series(600,450,15),
        selected_platform=platform,application_name='com.example.app',
        operation_windows=[(1,800000,11000000)])
    doc,row,ref=match_for(result,325)
    span=doc['drawing_stages'][0]
    tail,=span['missing']
    assert tail['side']=='baseline' and tail['signal']=='coverage'
    assert ref and row['preanalysis_candidates']
    assert 840<=ref['frame_identity']<905
    assert row['preanalysis_candidates'][0]['frame_id']==ref['frame_identity']


def test_shifted_density_valley_keeps_independent_bounds(tmp_path):
    def series(first,start,stop):
        return [frame(first+i,.8+i*.05,.065 if i==90 else .004)
                for i in range(200) if not start<=i<stop or i%5==0]
    result=execute(tmp_path,series(100,60,120),series(400,80,160),
                   selected_platform='guest',application_name='com.example.app',
                   operation_windows=[(1,800000,11000000)],frame_cards=True)
    doc,row,ref=match_for(result,190)
    interval=doc['drawing_stages'][0]
    left,right=interval['target'][1],interval['baseline'][1]
    assert left[:2]==[3000000,6000000] and right[:2]==[4000000,8000000]
    assert left[3]==right[3]>0 and not left[4] and not right[4]
    assert ref and 480<=ref['frame_identity']<560
    assert row.get('route_reason')!='operation_behavior_mismatch'


def test_behavior_gate_ignores_frame_count_length_and_call_repetitions(tmp_path):
    target=[frame(100+i,1+i*.12,.07 if i==3 else .03,('Paint','Paint')) for i in range(8)]
    baseline=[frame(200+i,1+i*.08,.002,('Paint',)) for i in range(24)]
    _,row,ref=match_for(execute(tmp_path,target,baseline),103)
    assert ref and row['preanalysis_candidates']


@pytest.mark.parametrize('n,changed',[(7,6),(10,3),(10,4),(10,10)])
def test_marker_coverage_is_not_a_veto(tmp_path,n,changed):
    target=[frame(100+i,1+i*.1,.07 if i==0 else .005,('Paint','Layout')) for i in range(n)]
    baseline=[frame(200+i,1+i*.1,.005,('Paint',) if i>=n-changed else ('Paint','Layout')) for i in range(n)]
    _,row,ref=match_for(execute(tmp_path,target,baseline),100)
    assert ref and row.get('route_reason')!='operation_behavior_mismatch'


def test_weighted_marker_distance_is_not_a_veto(tmp_path):
    def markers(first,names):
        return [frame(first+i,1+i*.1,.07 if i==0 else .005,('Paint',names[i%4])) for i in range(12)]
    result=execute(tmp_path,markers(100,['Home','Cart','Search','Profile']),
                   markers(200,['Player','Video','Music','Lyrics']))
    _,row,ref=match_for(result,100)
    assert ref and row.get('route_reason')!='operation_behavior_mismatch'


def test_marker_difference_keeps_both_occurrences(tmp_path):
    target=[frame(100+i,1+i*.1,.07 if i==3 else .005,('PaintCart',)) for i in range(9)]
    # Keep both windows within the five displayed candidates, independent of ranking.
    baseline=[frame(200+i,1+i*.1,.005,('PaintVideo',)) for i in range(2)]
    baseline.extend(frame(300+i,2+i*.1,.005,('PaintCart',)) for i in range(2))
    result=execute(tmp_path,target,baseline,operation_windows={
        'target':[(1,900000,1900000)],'baseline':[(1,900000,1900000),(2,1900000,2900000)]})
    _,row,ref=match_for(result,103)
    assert ref['scope']['operation_index'] in (1,2)
    assert {c['frame_id']//100 for c in row['preanalysis_candidates']}=={2,3}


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
    peer,=row['matching_conditions']['baselines']
    assert peer['rejection']==row['reason_summary']
    assert ('帧平台不同' if baseline[0][-1]=='harmony' else '应用名不一致') in peer['rejection']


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
    assert all(row['matching_route']=='aligned' and row['correspondence_use']=='matched' for row in matched)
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
        assert row['correspondence_use']=='matched'
        references.append(reference['frame_identity'])
    assert references[0]<references[1]
