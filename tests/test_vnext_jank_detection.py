from perfsage.vnext.jank_detection import detect,validate_config


def _raw():
    return {'functions':{'10':[
        {'id':0,'parent_id':None,'name':'Choreographer#doFrame 42','start_ns':100_000_000,
         'end_ns':140_000_000},
        {'id':1,'parent_id':0,
         'name':'jank_event_sync: start_ts=90, end_ts=150, jank_frames=7, appid=123',
         'start_ns':139_000_000,'end_ns':139_100_000},
        {'id':2,'parent_id':None,'name':'frameTimelineInfo(frameNumber=8, vsyncId=42, inputEventId=0x0)',
         'start_ns':200_000_000,'end_ns':200_100_000},
        {'id':3,'parent_id':None,'name':'frameTimelineInfo(frameNumber=9, vsyncId=43, inputEventId=0x0)',
         'start_ns':250_000_000,'end_ns':250_100_000},
    ]}}


def _source():return {'source_id':'trace-a','side':'target'}


def test_modes_are_mutually_exclusive_and_produce_different_authorities():
    event=detect(_raw(),_source(),{'mode':'jank_event_sync','refresh_hz':60})
    duration=detect(_raw(),_source(),{'mode':'frame_duration','refresh_hz':60})
    interval=detect(_raw(),_source(),{'mode':'frame_interval','refresh_hz':60})
    assert [(row['metric_definition_id'],row['count'],row['count_unit']) for row in event]==[
        ('jank_event_sync',1,'affected_frames')]
    assert [(row['metric_definition_id'],row['count'],row['count_unit']) for row in duration]==[
        ('frame_duration',1,'affected_frames')]
    assert [(row['metric_definition_id'],row['count'],row['count_unit']) for row in interval]==[
        ('frame_interval',1,'affected_frames')]
    assert event[0]['scope']['declared_jank_frames']==7
    assert event[0]['scope']['analysis_window_basis']=='severity_refresh_periods_ending_at_do_frame_end'
    assert event[0]['locations'][0]['end']==140_000_000
    assert event[0]['locations'][0]['end']-event[0]['locations'][0]['start']==round(7*1_000_000_000/60)
    assert event[0]['scope']['detector_window_start_ns']==90
    assert event[0]['scope']['detector_window_end_ns']==150
    assert duration[0]['scope']['missed_refresh_opportunities']==2
    assert interval[0]['scope']['missed_refresh_opportunities']==2
    assert detect(_raw(),_source(),{'mode':'external','refresh_hz':60})==[]


def test_thresholds_are_configurable():
    assert detect(_raw(),_source(),{'mode':'frame_duration','refresh_hz':60,'frame_duration_ms':50})==[]
    assert detect(_raw(),_source(),{'mode':'frame_interval','refresh_hz':60,'frame_interval_ms':60})==[]


def test_only_four_modes_are_accepted():
    for mode in ('jank_event_sync','frame_duration','frame_interval','external'):
        assert validate_config({'mode':mode})['mode']==mode
    try:validate_config({'mode':'auto'})
    except ValueError as exc:assert 'jank_detection.mode' in str(exc)
    else:raise AssertionError('auto must not silently mix jank definitions')
