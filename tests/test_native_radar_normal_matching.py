"""Radar absence means normal; candidate preference stays in the C++ unit."""
import pytest

from test_native_cleanup_matching_sync import execute, frame, match_for


def _saved_operations(tmp_path,result):
    from contextlib import nullcontext
    from perfsage import native_unit
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.frame_card_report import compose

    manifest=dict(run_id=result['receipt']['run_id'],config=result['receipt']['configuration'],
                  sources=result['analysis']['sources'])
    implementation=native_unit.implementation_identity()
    fingerprint=result['analysis_fingerprint']
    request=dict(unit_identity=result['unit_identity'],analysis_fingerprint=fingerprint,
                 manifest=manifest,implementation=implementation)
    ref=completed_frames.save(tmp_path,request,prepare(result,manifest),nullcontext,lambda:False)
    report=compose(manifest,[ref],fingerprint,implementation,cancelled=lambda:False)
    try:
        return report['overview']['operation_comparison']['rows']
    finally:
        report['findings'].close()


def _saved_operation(tmp_path,result):
    return next(row for row in _saved_operations(tmp_path,result) if row['atom_scene_operation']=='open')


@pytest.mark.parametrize('platform,windowed',[('aosp',False),('aosp',True),('guest',True)])
def test_radar_operation_uses_containing_frame_with_main_comm(tmp_path,platform,windowed):
    frames=[frame(identity,start,.05,('jank_event_sync: jank_frames=9',),name='main')
            for identity,start in [(41,1.1),(42,1.4)]]
    result=execute(tmp_path,frames,None,mode='jank_event_sync',windowed=windowed,
        selected_platform=platform,frame_cards=True,application_name='',
        missing_render=(41,42),operation_windows=[(1,1_100_000,1_400_000)])
    findings=sorted(result['analysis']['findings'],key=lambda row:row['start_ns'])
    bound,outside=[row['scope'] for row in findings]
    assert (bound['operation_name'],bound['operation_start_us'],bound['operation_end_us'])==(
        'open',1_100_000,1_400_000)
    assert bound['frame_window_status']=='available'
    assert bound['analysis_window_basis']=='jank_marker_lookback_to_do_frame_end'
    assert bound['analysis_end_ns']==bound['do_frame_end_ns']
    assert not outside.get('operation_name')
    assert outside['operation_binding_reason']=='frame_outside_operation_intervals'
    from perfsage.vnext.frame_card_records import prepare
    manifest=dict(run_id=result['receipt']['run_id'],config=result['receipt']['configuration'],
                  sources=result['analysis']['sources'])
    saved=prepare(result,manifest)['analysis']['findings']
    assert next(row for row in saved if row['start_ns']==findings[1]['start_ns'])[
        'scope']['operation_binding_reason']=='frame_outside_operation_intervals'
    threshold, = result['analysis']['operation_threshold_counts']
    assert (threshold['operation_name'], threshold['detector'], threshold['sample_count']) == ('open','radar_count',1)
    rows=_saved_operations(tmp_path,result)
    assert {row['atom_scene_operation']:row['target_count'] for row in rows}=={
        'open':1,'未提供操作':1}


def test_radar_metric_carries_exact_operation_occurrence(tmp_path):
    result=execute(tmp_path,[
        frame(41,1.1,.05,('jank_event_sync: jank_frames=9',)),
        frame(42,1.4,.05,('jank_event_sync: jank_frames=9',)),
    ],None,mode='jank_event_sync',selected_platform='aosp',missing_render=(42,),
        operation_windows=[(1,1_000_000,1_200_000),(1,1_300_000,1_500_000)])
    for collection in ('metrics','findings'):
        scopes=sorted((row['scope'] for row in result['analysis'][collection]),
                      key=lambda scope:scope['do_frame_vsync_id'])
        assert [(s['operation_name'],s['operation_start_us'],s['operation_end_us']) for s in scopes]==[
            ('open',1_000_000,1_200_000),('open',1_300_000,1_500_000)]


@pytest.mark.parametrize('platform,windowed',[('aosp',False),('aosp',True),('guest',True)])
def test_single_version_binds_radar_jank_without_render_end(tmp_path,platform,windowed):
    result=execute(tmp_path,[
        frame(41,1.1,.15,('jank_event_sync: jank_frames=7',)),
        # The first counter stays in the window catalogue. The second
        # marker qualifies the frame as jank without supplying a sample.
        frame(42,1.4,.15,('jank_event_sync: jank_frames=6','jank_event_sync: jank_frames=7')),
    ],None,mode='jank_event_sync',windowed=windowed,selected_platform=platform,frame_cards=True,
        missing_render=(42,),operation_windows=[(1,1_050_000,1_500_000)])

    rows=_saved_operations(tmp_path,result)
    assert [(row['atom_scene_operation'],row['target_count']) for row in rows]==[('open',2)]
    count,=result['analysis']['operation_threshold_counts']
    assert (count['sample_count'],count['near_jank_count'],count['near_normal_count'])==(1,1,0)


@pytest.mark.parametrize('platform,windowed',[('aosp',False),('aosp',True),('guest',True)])
def test_operation_radar_threshold_counts_use_observed_counters(tmp_path,platform,windowed):
    def radar(identity,start,value):
        markers=() if value is None else (f'jank_event_sync: jank_frames={value}',)
        return frame(identity,start,.15,markers)

    result=execute(tmp_path,
        [radar(41,1.1,7),radar(42,1.4,7),radar(43,1.7,12)],
        [radar(91,1.1,5),radar(92,1.4,6),radar(93,1.7,7),radar(94,2.0,None),radar(95,4.1,6)],
        mode='jank_event_sync',windowed=windowed,selected_platform=platform,frame_cards=True)
    counts={row['side']:row for row in result['analysis']['operation_threshold_counts']}
    assert {side:[row[k] for k in ('sample_count','near_jank_count','near_normal_count')]
            for side,row in counts.items()} == {'target':[3,2,0],'baseline':[3,1,2]}
    assert all(row['threshold']==6 and row['operation_name']=='open' for row in counts.values())
    operation=_saved_operation(tmp_path,result)
    assert (operation['target_count'],operation['baseline_count'],operation['frame_count_delta'])==(3,1,2)
    sensitivity=operation['threshold_sensitivity']
    assert sensitivity['near_jank_delta']==1
    assert sensitivity['bands'][0]['baseline_near_normal']==2


@pytest.mark.parametrize('platform,mode,detector',[
    ('aosp','frame_duration','frame_duration'),('guest','frame_duration','frame_duration'),
    ('harmony','frame_duration','frame_duration'),('aosp','frame_interval','frame_interval'),
    ('harmony','frame_interval','frame_interval'),('harmony','jank_event_sync','radar_time'),
])
def test_operation_time_thresholds_use_detector_measurements(tmp_path,platform,mode,detector):
    actual='harmony' if platform=='harmony' else 'aosp'

    def observations(values):
        frames=[]
        start=1
        for i,value in enumerate(values):
            duration=.008 if mode=='frame_interval' else .15 if detector=='radar_time' else value/1000
            if detector=='radar_time':
                mark=f'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={value}(ms), windowName=app, filterType=0'
                marks=(mark,mark)
            elif mode=='frame_interval' and actual=='aosp':
                marks=(f'frameTimelineInfo(frameNumber={i + 1}, vsyncId={i + 1})',)
            else:
                marks=()
            frames.append(frame(i+1,start,duration,marks,platform=actual))
            start+=value/1000 if mode=='frame_interval' else .3
        return frames

    threshold=100 if detector=='radar_time' else 50
    target=[threshold+2,threshold+20]
    baseline=[threshold-4,threshold,threshold+20]
    if mode=='frame_interval':
        target.append(1)
        baseline.append(1)
    result=execute(tmp_path,observations(target),observations(baseline),mode=mode,
        windowed=True,frame_cards=True,selected_platform=platform,interval_threshold_ms=50)
    counts={row['side']:row for row in result['analysis']['operation_threshold_counts']}
    assert {side:[row[k] for k in ('sample_count','near_jank_count','near_normal_count')]
            for side,row in counts.items()}=={'target':[2,1,0],'baseline':[3,0,2]}
    assert all(row['threshold']==threshold*1_000_000 and row['detector']==detector
               for row in counts.values())
    operation=_saved_operation(tmp_path,result)
    assert operation['frame_count_delta']==1
    assert operation['threshold_sensitivity']['possible_fluctuation_frames']==1


def test_threshold_counters_follow_native_application_selection(tmp_path):
    def radar(identity,start,value,**kwargs):
        return frame(identity,start,.15,(f'jank_event_sync: jank_frames={value}',),**kwargs)

    result=execute(tmp_path,
        [radar(10,1.1,25,tid=20,name='com.example.noise'),radar(12,1.4,7)],
        [radar(20,1.1,25,tid=20,name='com.example.noise'),radar(22,1.4,7),radar(23,1.7,5)],
        mode='jank_event_sync',windowed=True,frame_cards=True,selected_platform='aosp',
        requested_application='com.example.app')
    counts={row['side']:row for row in result['analysis']['operation_threshold_counts']}
    assert [counts[side]['sample_count'] for side in ('target','baseline')]==[1,2]
    assert [counts[side]['near_jank_count'] for side in ('target','baseline')]==[1,1]


@pytest.mark.parametrize('windowed', [False, True])
def test_radar_baseline_without_draw_uses_its_own_main_window(tmp_path,windowed):
    result=execute(tmp_path,
        [frame(41,1.5,.08,('BusinessPaint','jank_event_sync: jank_frames=8'))],
        [frame(901,1.5,.05,('BusinessPaint','jank_event_sync: jank_frames=3'))],
        mode='jank_event_sync',windowed=windowed,missing_render=(901,))
    _,row,reference=match_for(result,41)
    assert row['status']=='baseline_normal'
    scope=reference['scope']
    assert scope['analysis_window_basis']=='jank_marker_lookback_to_do_frame_end'
    assert scope['analysis_end_basis']=='closed_do_frame_end_no_matching_draw'
    assert reference['start_ns']==scope['marker_start_ns']-3*16_600_000
    assert reference['end_ns']==scope['do_frame_end_ns']==1_550_000_000
    target,=[f for f in result['analysis']['findings'] if f['side']=='target']
    assert target['scope']['analysis_end_basis']=='closed_same_process_render_thread_draw_end'


@pytest.mark.parametrize('windowed', [False, True])
@pytest.mark.parametrize('count', [None, 'invalid', 0, 6, 7])
def test_radar_only_classifies_counts_above_six_as_jank(tmp_path, windowed, count):
    markers = ('BusinessPaint',) + (() if count is None else (f'jank_event_sync: jank_frames={count}',))
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        # Isolate classification from candidate-ranking policy. Otherwise an
        # invalid marker can change behavior similarity and select frame 900.
        [frame(901, 1.5, .2, markers)],
        mode='jank_event_sync', windowed=windowed)
    _, row, reference = match_for(result, 41)
    assert row['status'] == ('baseline_jank' if count == 7 else 'baseline_normal')
    assert reference['frame_identity'] == 901
    assert row['correspondence_use'] == 'matched'


@pytest.mark.parametrize('windowed', [False, True])
@pytest.mark.parametrize('count', [0, 2, 6, 7])
def test_radar_priority_skips_disjoint_jank_only(tmp_path, windowed, count):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(900, 1., .005), frame(901, 1.5, .2),
         frame(902, 1.8, .005, ('OtherPaint', f'jank_event_sync: jank_frames={count}'))],
        mode='jank_event_sync', windowed=windowed)
    matching, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == (901 if count==7 else 902)
    assert row['status'] == 'baseline_normal'
    assert row['baseline_priority'] == ('long_ordinary' if count==7 else 'radar_normal')
    assert row['preanalysis_candidates'][0]['baseline_priority']==row['baseline_priority']
    assert row['correspondence_use']=='matched'
    population=next(source for source in matching['matching_audit']['population']['sources']
                    if source['side']=='baseline')
    assert population['anomaly_frames']==int(count==7)
    candidates = matching['matching_audit']['groups'][0]['algorithm_detail']
    assert candidates['candidate_preference'] == 'jank_then_radar_normal_then_long_ordinary_then_ordinary_then_event_position_score'


@pytest.mark.parametrize('windowed', [False, True])
def test_unmarked_references_prefer_behavior_and_operation_position(tmp_path, windowed):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(900, 1., .005), frame(901, 1.5, .005),
         frame(902, 2.3, .005, ('OtherPaint',))],
        mode='jank_event_sync', windowed=windowed)
    _, row, reference = match_for(result, 41)
    assert row['status'] == 'baseline_normal'
    assert reference['frame_identity'] == 901
    assert 'full_window_similarity' not in row['similarity_components']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('count,priority',[(2,'radar_normal'),(9,'jank')])
@pytest.mark.parametrize('windowed',[False,True])
def test_full_window_behavior_outweighs_nearer_radar_frame(tmp_path,platform,count,priority,windowed):
    def marked(identity,start,value):
        radar=(f'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={value*15}(ms), filterType=0'
               if platform=='harmony' else f'jank_event_sync: jank_frames={value}')
        return frame(identity,start,.01,('PaintCart','ShowItem',radar),
                     platform='harmony' if platform=='harmony' else 'aosp')

    # Both candidates paint the same content. Only the later one also prepares
    # the cart, near the far edge of its preceding context.
    result=execute(tmp_path,[marked(41,1.5,9)],[marked(901,1.5,count),marked(902,2.,count)],
        target_calls=[(100,'PrepareCart',1.46,1.47)],
        baseline_calls=[(100,'PrepareCart',1.82,1.83)],
        mode='jank_event_sync',selected_platform=platform,windowed=windowed)
    _,row,ref=match_for(result,41)
    assert row['baseline_priority']==priority
    assert ref['frame_identity']==902
    assert row['similarity_components']['full_window_similarity']==pytest.approx(1.)
    assert row['selection_evidence']['ranking_score']==pytest.approx(
        .6+.4*row['similarity_components']['identity_score'])


def test_full_window_includes_points_beyond_sequence_limit(tmp_path):
    common=tuple('Paint'+chr(65+i//26)+chr(65+i%26) for i in range(55))
    radar='jank_event_sync: jank_frames=9'
    result=execute(tmp_path,
        [frame(41,1.5,.01,(*common,'SubmitCart',radar))],
        [frame(901,1.5,.01,(*common,'SubmitOrder',radar))],
        mode='jank_event_sync')
    _,row,_=match_for(result,41)
    assert 0<row['similarity_components']['full_window_similarity']<1


@pytest.mark.parametrize('stamp,expected,priority',[(1.2,902,'jank'),(1.3,901,'ordinary')])
def test_event_distance_limits_radar_jank_priority(tmp_path,stamp,expected,priority):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)),
         frame(41, 1.01, .15, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(899, 1., .001, ('ActivityResume',)), frame(901, 1.01, .005),
         frame(902, stamp, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=9'))],
        mode='jank_event_sync')
    _, row, reference = match_for(result, 41)
    assert row['matching_route'] == 'aligned'
    assert reference['frame_identity'] == expected
    assert row['baseline_priority']==priority


def test_radar_normal_target_never_creates_anomaly_from_long_duration(tmp_path):
    result = execute(tmp_path, [frame(41, 1.5, .5)], [frame(901, 1.5, .5)],
                     mode='jank_event_sync')
    matching = result['analysis']['comparison_contract']['frame_matching']
    assert matching['rows'] == []
    assert not any(f.get('metric_kind') == 'jank' for f in result['analysis']['findings'])


@pytest.mark.parametrize('windowed', [False, True])
def test_guest_radar_mode_matches_unmarked_normal_baseline(tmp_path, windowed):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(900, 1., .005), frame(901, 1.5, .2)],
        mode='jank_event_sync', windowed=windowed, selected_platform='guest')
    _, row, reference = match_for(result, 41)
    assert row['status'] == 'baseline_normal'
    assert reference['frame_identity'] == 901


@pytest.mark.parametrize('platform',['guest','aosp'])
@pytest.mark.parametrize('windowed',[False,True])
def test_priority_is_optimized_for_whole_ordered_group(tmp_path,platform,windowed):
    def radar(number,at,count):
        return frame(number,at,.01,('BusinessPaint',f'jank_event_sync: jank_frames={count}'))
    result=execute(tmp_path,[radar(41,1.1,9),radar(42,1.4,7)],
        [frame(900,1.,.01),radar(901,1.05,1),radar(902,1.1,8),frame(903,1.4,.01)],
        mode='jank_event_sync',selected_platform=platform,windowed=windowed)
    _,first,left=match_for(result,41)
    _,second,right=match_for(result,42)
    assert [left['frame_identity'],right['frame_identity']]==[901,902]
    assert [first['baseline_priority'],second['baseline_priority']]==['radar_normal','jank']
    assert first['preanalysis_candidates'][0]['frame_id']==902


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('value,priority',[(1,'radar_normal'),(100,'radar_normal'),(101,'jank')])
def test_harmony_radar_prioritizes_only_attributed_callback(tmp_path,windowed,value,priority):
    def ui(number,at,ms,filtered=0):
        return frame(number,at,.01,(f'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={ms}(ms), filterType={filtered}',),
                     platform='harmony')
    result=execute(tmp_path,[ui(41,1.1,130)],
        [ui(900,1.1,130,4),frame(901,1.2,.01,platform='harmony'),ui(902,1.4,value)],
        mode='jank_event_sync',selected_platform='harmony',windowed=windowed)
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==902
    assert row['baseline_priority']==priority
    assert [c['baseline_priority'] for c in row['preanalysis_candidates']]==[priority,'long_ordinary','ordinary']


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('lower',['radar_normal','long_ordinary','ordinary'])
def test_unrelated_jank_is_available_for_the_next_target(tmp_path,platform,lower):
    def marked(identity,start,work,ms):
        marker=(f'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={ms}(ms), filterType=0'
                if platform=='harmony' else f'jank_event_sync: jank_frames={ms//15}')
        return frame(identity,start,.01,(work,marker) if ms else (work,),
                     platform='harmony' if platform=='harmony' else 'aosp')

    baseline=[marked(901,1.2,'DrawCart',30 if lower=='radar_normal' else 0),
              marked(902,1.8,'PlayVideo',135)]
    if lower=='long_ordinary':
        baseline.insert(0,marked(900,1.,'OpenPage',0))
    result=execute(tmp_path,[marked(41,1.2,'DrawCart',135),marked(42,1.8,'PlayVideo',135)],
                   baseline,mode='jank_event_sync',selected_platform=platform)
    _,first,left=match_for(result,41)
    _,second,right=match_for(result,42)
    assert (left['frame_identity'],first['baseline_priority'])==(901,lower)
    assert (right['frame_identity'],second['baseline_priority'])==(902,'jank')
    assert first['preanalysis_candidates'][0]['frame_id']==901


def test_ordered_assignment_covers_both_similar_janks_before_perfect_normal(tmp_path):
    result=execute(tmp_path,
        [frame(41,1.1,.08,('DrawCart','UpdateRows')),frame(42,1.7,.08,('PlayVideo',))],
        [frame(901,1.,.08,('DrawCart','LoadRows')),frame(902,1.1,.01,('DrawCart','UpdateRows')),
         frame(903,1.7,.08,('PlayVideo',))])
    matching,_,left=match_for(result,41)
    _,_,right=match_for(result,42)
    assert matching['counts']['baseline_jank']==2
    assert (left['frame_identity'],right['frame_identity'])==(901,903)


def test_guest_does_not_take_harmony_jank_in_same_trace(tmp_path):
    result=execute(tmp_path,[frame(41,1.1,.01,('jank_event_sync: jank_frames=9',))],
        [frame(901,1.1,.01,('H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), filterType=0',),
               platform='harmony',tid=300),
         frame(902,1.2,.01,('jank_event_sync: jank_frames=1',))],
        mode='jank_event_sync',selected_platform='all')
    _,row,ref=match_for(result,41)
    assert ref['frame_identity']==902
    assert row['baseline_priority']=='radar_normal'
    assert [candidate['frame_id'] for candidate in row['preanalysis_candidates']]==[902]


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('reported,expected_start',[(0,1500),(80.5,1429.5),(130,1380)])
def test_harmony_similarity_and_reference_use_own_radar_start(tmp_path,windowed,reported,expected_start):
    def ui(number,at,*values):
        return frame(number,at,.01,tuple(
            f'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={ms}(ms), filterType=0' for ms in values),
            platform='harmony')
    result=execute(tmp_path,[ui(41,1.2,130)],[ui(901,1.5,reported,0)],
        target_calls=[(100,'PrepareContent',1.080,1.090)],
        baseline_calls=[(100,'PrepareContent',1.445,1.455)],
        mode='jank_event_sync',selected_platform='harmony',windowed=windowed)
    _,row,ref=match_for(result,41)
    durations=row['frame_duration_features']
    start=int(expected_start*1_000_000)
    assert durations['target']['matching_start_ns']==1_080_000_000
    assert durations['baseline']['matching_start_ns']==ref['start_ns']==start
    assert durations['baseline']['actual_duration_ns']==10_000_000
    assert durations['baseline']['matching_duration_ns']==ref['end_ns']-start
    assert ref['scope']['severity_window_ns']==int(reported*1_000_000)
    assert ref['scope']['receive_vsync_start_ns']==row['baseline_frame_ref']['start_ns']==1_500_000_000
    assert 'radar_events' not in ref['scope']
    for side in ('target','baseline'):
        anchor,=[a for a in row['anchor_evidence'][side]['rows'] if 'PrepareContent' in a['name']]
        assert anchor['relation']==('preceding' if side=='baseline' and not reported else 'in_frame')


@pytest.mark.parametrize('at',[1.25,1.5])
def test_unmarked_harmony_reference_does_not_inherit_target_delay(tmp_path,at):
    result=execute(tmp_path,
        [frame(41,1.1,.01,('H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), filterType=0',),
               platform='harmony')],[frame(901,at,.01,platform='harmony')],
        mode='jank_event_sync',selected_platform='harmony')
    _,row,ref=match_for(result,41)
    if at==1.5:
        assert ref is None and row['sub_reason']=='event_position_mismatch'
        return
    assert row['baseline_priority']=='ordinary'
    assert ref['start_ns']==ref['scope']['analysis_start_ns']==1_250_000_000
    assert 'severity_window_ns' not in ref['scope'] and 'harmony_radar_hits' not in ref['scope']


def test_harmony_similarity_aligns_behavior_to_reported_origins(tmp_path):
    def ui(number,at,ms):
        return frame(number,at,.01,(f'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={ms}(ms), filterType=0',),
                     platform='harmony')
    def work(at):
        return [(100,name,at+i*.002,at+i*.002+.001)
                for i,name in enumerate(('PrepareContent','SetupDraw','DispatchRequest','PerformLayout'))]
    def compare(at):
        result=execute(tmp_path/str(at),[ui(41,1.2,130)],[ui(901,1.15,80)],
            target_calls=work(1.084),baseline_calls=work(at),mode='jank_event_sync',selected_platform='harmony')
        return match_for(result,41)[1]
    aligned,shifted=compare(1.084),compare(1.134)
    # The callbacks are 50 ms apart, but both reports start at 1.080 seconds.
    assert aligned['similarity_components']['time']==pytest.approx(1.)
    assert aligned['similarity_components']['position']>shifted['similarity_components']['position']
    assert aligned['score']>shifted['score']


@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('rs_ms,stall',[(33,0),(0,100)])
def test_harmony_animation_and_rs_stall_stay_in_own_frame_family(tmp_path,windowed,rs_ms,stall):
    import hashlib
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config,_source
    from test_native_harmony_animation_radar import capture

    sources=[]
    operations=[]
    for side in ('target','baseline'):
        folder=tmp_path/side
        folder.mkdir()
        capture(folder,**({} if side=='target' else dict(ui_ms=33,rs_ms=rs_ms,stall=stall)))
        path=folder/'controlled.ftrace'
        sources.append(_source(side,path,side=side,platform='harmony',
            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        operations.append(dict(source_id=side,side=side,application_name='com.example.app',
            test_case_name='scroll',test_case_execution_id='A',operation_index=1,
            operation_name='scroll',start_us=850000,end_us=1300000,time_domain='trace'))
    config=_config('jank_event_sync')
    config['frame_platform']='harmony'
    if windowed:config['frame_fact_window_ms']=500
    manifest=dict(run_id='radar-paired',config=config,sources=sources,metrics=[],
                  local_scopes=operations,comparison_context={})
    req=_request(manifest,'radar-paired','radar-paired',native_unit.implementation_identity())
    req['input_assets']=[dict(src,cache_directory=str(tmp_path/'facts'/src['source_id'])) for src in sources]
    if windowed:req['frame_fact_window_ms']=500
    matching=native_unit.execute(req)['analysis']['comparison_contract']['frame_matching']
    assert len(matching['rows'])==2
    assert all(row['baseline_priority']=='radar_normal' for row in matching['rows'])
    assert {(ref['thread_id'],ref['frame_identity']) for ref in matching['baseline_references']}=={(100,3),(200,70)}
    for row in matching['rows']:
        assert row['target_thread_identity']['thread_id']==row['baseline_thread_identity']['thread_id']
        assert sum(c['baseline_priority']=='radar_normal' for c in row['preanalysis_candidates'])==1
        ui=row['baseline_thread_identity']['thread_id']==100
        durations=row['frame_duration_features']
        assert durations['target']['matching_start_ns']==(1038 if ui else 984)*1_000_000
        assert durations['baseline']['matching_start_ns']==(1050 if ui else 1085-max(45,stall))*1_000_000
        assert durations['baseline']['matching_end_ns']==(1098 if ui else 1085)*1_000_000
