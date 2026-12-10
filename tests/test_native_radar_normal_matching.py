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
    assert bound['frame_window_status']=='unavailable'
    assert not outside.get('operation_name')
    assert outside['operation_binding_reason']=='frame_outside_operation_intervals'
    from perfsage.vnext.frame_card_records import prepare
    manifest=dict(run_id=result['receipt']['run_id'],config=result['receipt']['configuration'],
                  sources=result['analysis']['sources'])
    saved=prepare(result,manifest)['analysis']['findings']
    assert next(row for row in saved if row['start_ns']==findings[1]['start_ns'])[
        'scope']['operation_binding_reason']=='frame_outside_operation_intervals'
    assert not result['analysis'].get('operation_threshold_counts')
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
    assert row['correspondence_use'] == 'reference_only'


@pytest.mark.parametrize('windowed', [False, True])
@pytest.mark.parametrize('count', [0, 2, 6, 7])
def test_stronger_behavior_precedes_radar_candidate(tmp_path, windowed, count):
    result = execute(tmp_path,
        [frame(41, 1.5, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(900, 1., .005), frame(901, 1.5, .2),
         frame(902, 1.8, .005, ('OtherPaint', f'jank_event_sync: jank_frames={count}'))],
        mode='jank_event_sync', windowed=windowed)
    matching, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == 901
    assert row['status'] == 'baseline_normal'
    population=next(source for source in matching['matching_audit']['population']['sources']
                    if source['side']=='baseline')
    assert population['anomaly_frames']==int(count==7)
    candidates = matching['matching_audit']['groups'][0]['algorithm_detail']
    assert candidates['candidate_preference'] == 'key_event_then_position_then_score_then_radar_duration'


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


def test_key_event_correspondence_precedes_radar_preference(tmp_path):
    result = execute(tmp_path,
        [frame(39, 1., .001, ('ActivityResume',)),
         frame(41, 1.01, .15, ('BusinessPaint', 'jank_event_sync: jank_frames=8'))],
        [frame(899, 1., .001, ('ActivityResume',)), frame(901, 1.01, .005),
         frame(902, 1.3, .01, ('BusinessPaint', 'jank_event_sync: jank_frames=9'))],
        mode='jank_event_sync')
    _, row, reference = match_for(result, 41)
    assert row['matching_route'] == 'aligned'
    assert reference['frame_identity'] == 901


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
