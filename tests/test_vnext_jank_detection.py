from pathlib import Path
import json
import pytest

from perfsage.vnext.jank_detection import detect,validate_config
from perfsage.vnext.engine import create_run, analyze_run
from perfsage.vnext.provider_jank import metrics as provider_jank_metrics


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




@pytest.mark.parametrize('name',['xxx.xxx','xxx.xxx.xxx','tencent.qqmusic','wei.hmos.photos'])
def test_package_suffix_frame_threads_are_retained(name):
    raw=_raw();raw['thread_names']={'10':name}
    assert len(detect(raw,_source(),{'mode':'frame_duration'}))==1






@pytest.mark.parametrize('name',['android.anim',' Android.Anim '])
@pytest.mark.parametrize('mode',['frame_duration','frame_interval','jank_event_sync','trace_marker'])
def test_aosp_detectors_exclude_animation_thread(name,mode):
    raw=_raw();raw['thread_names']={'10':name}
    config={'mode':mode,'refresh_hz':60}
    if mode=='trace_marker':config['marker']={'name':'jank_event_sync:','match':'prefix','rule':'occurrence'}
    assert detect(raw,_source(),config)==[]






@pytest.mark.parametrize('refresh',[60,90,120])
def test_default_duration_threshold_excludes_frames_up_to_33_3ms(refresh):
    raw={'functions':{'10':[
        dict(name='Choreographer#doFrame %s'%i,start_ns=i*100_000_000,
             end_ns=i*100_000_000+duration)
        for i,duration in enumerate([20_000_000,33_300_000,33_300_001],1)]}}
    records=detect(raw,_source(),{'mode':'frame_duration','refresh_hz':refresh})
    assert len(records)==1
    assert records[0]['scope']['do_frame_vsync_id']==3
    assert records[0]['scope']['threshold_ms']==33.3
    explicit=detect(raw,_source(),{'mode':'frame_duration','refresh_hz':refresh,'frame_duration_ms':19})
    assert len(explicit)==3


@pytest.mark.parametrize('with_event',[False,True])
def test_event_sync_zero_does_not_fall_back_to_generic_fragments(tmp_path,with_event):
    from perfsage.vnext.legacy_report_adapter import adapt
    from report_oracle import render
    trace=tmp_path/'normal.ftrace'
    lines=[
        'reader-10 ( 10) [001] .... 100.000000: tracing_mark_write: B|10|Choreographer#doFrame 42',
    ]
    if with_event:lines.extend([
        'reader-10 ( 10) [001] .... 100.001000: tracing_mark_write: B|10|jank_event_sync: jank_frames=6',
        'reader-10 ( 10) [001] .... 100.002000: tracing_mark_write: E|10'])
    lines.append('reader-10 ( 10) [001] .... 100.050000: tracing_mark_write: E|10')
    trace.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    config=tmp_path/'config.json'
    config.write_text(json.dumps({'frame_platform':'aosp'}),encoding='utf-8')
    run=create_run([trace],tmp_path/'runs',jank_mode='jank_event_sync',config_path=config,workers=1)
    result=analyze_run(run,workers=1)
    assert result['metrics']==[] and result['findings']==[]
    assert result['fragment_inventory']['candidate_fragments']==0
    report=adapt(result)
    assert 'frame' in report['report_layout']['pages']
    assert 'application' in report['report_layout']['pages']
    assert report['frame']['items']==[]
    assert report['frame']['overview']['target_frame_count']==0
    assert report['overview']['version_comparison']['target_frame_count']==0
    assert all(row['target_count']==0 for row in report['overview']['application_distribution'])
    html=render(result)
    assert 'id="page-frame"' in html and '无丢帧' in html


def test_unscoped_radar_run_does_not_materialize_normal_frame_controls(tmp_path):
    trace=tmp_path/'mixed.ftrace'
    trace.write_text('\n'.join([
        'reader-10 ( 10) [001] .... 100.000000: tracing_mark_write: B|10|Choreographer#doFrame 42',
        'reader-10 ( 10) [001] .... 100.148000: tracing_mark_write: B|10|jank_event_sync: jank_frames=7',
        'reader-10 ( 10) [001] .... 100.149000: tracing_mark_write: E|10',
        'reader-10 ( 10) [001] .... 100.150000: tracing_mark_write: E|10',
        'reader-10 ( 10) [001] .... 100.200000: tracing_mark_write: B|10|Choreographer#doFrame 43',
        'reader-10 ( 10) [001] .... 100.205000: tracing_mark_write: E|10',
    ])+'\n',encoding='utf-8')
    result=analyze_run(create_run([trace],tmp_path/'runs',jank_mode='jank_event_sync',workers=1),workers=1)
    assert len(result['metrics'])==1
    assert {row['metric_kind'] for row in result['findings']}=={'jank'}
    assert not any(row.get('selection_hint',{}).get('kind')=='normal_frame_control'
                   for row in result['findings'])


def test_modes_are_mutually_exclusive_and_produce_different_authorities():
    event=detect(_raw(),_source(),{'mode':'trace_marker','refresh_hz':60,'marker':{'name':'jank_event_sync:', 'match':'prefix','rule':'positive_field','field':'jank_frames'}})
    duration=detect(_raw(),_source(),{'mode':'frame_duration','refresh_hz':60})
    interval=detect(_raw(),_source(),{'mode':'frame_interval','refresh_hz':60})
    assert [(row['metric_definition_id'],row['count'],row['count_unit']) for row in event]==[
        ('trace_marker',1,'affected_frames')]
    assert [(row['metric_definition_id'],row['count'],row['count_unit']) for row in duration]==[
        ('frame_duration',1,'affected_frames')]
    assert [(row['metric_definition_id'],row['count'],row['count_unit']) for row in interval]==[
        ('frame_interval',1,'affected_frames')]
    assert event[0]['scope']['severity']==7
    assert event[0]['locations'][0]['start']==139_000_000
    assert event[0]['locations'][0]['end']==139_100_000
    assert duration[0]['scope']['missed_refresh_opportunities']==2
    assert interval[0]['scope']['missed_refresh_opportunities']==2
    assert detect(_raw(),_source(),{'mode':'external','refresh_hz':60})==[]


def test_thresholds_are_configurable():
    assert detect(_raw(),_source(),{'mode':'frame_duration','refresh_hz':60,'frame_duration_ms':50})==[]
    assert detect(_raw(),_source(),{'mode':'frame_interval','refresh_hz':60,'frame_interval_ms':60})==[]


def test_harmony_app_frame_reuses_frame_detection_and_exact_rs_transaction_link():
    ms=1_000_000
    raw=dict(thread_process_ids={'10':100,'11':100,'20':200},functions={
        '10':[
            dict(name='H:ReceiveVsync name:WM_100 now:1000000000 expectedEnd:1016666667 '
                      'vsyncId:7, fd:1',start_ns=1000*ms,end_ns=1001*ms),
            dict(name='H:OnVsyncEvent now:1000000000',start_ns=1001*ms,end_ns=1040*ms,
                 marker_complete=True),
            dict(name='H:MarshRSTransactionData cmdCount: 2, '
                      'transactionFlag:[100,6], tid:10, timestamp:1000000000',
                 start_ns=1030*ms,end_ns=1031*ms),
            dict(name='H:OnVsyncEvent now:1050000000',start_ns=1051*ms,end_ns=1055*ms,
                 marker_complete=True)],
        '20':[dict(name='H:RSMainThread::DoComposition: 1044',
                   start_ns=1044*ms,end_ns=1048*ms,marker_complete=True),
              dict(name='H:RSMainThread::ProcessCommandUni [100,6]',
                   start_ns=1045*ms,end_ns=1046*ms)]})
    frames=detect(raw,_source(),{'mode':'frame_duration','refresh_hz':60})
    assert len(frames)==1
    assert frames[0]['locations'][0]['phase']=='application_frame_production'
    assert frames[0]['scope']['vsync_id']==7
    assert frames[0]['scope']['transaction_flag']==[100,6]
    assert frames[0]['scope']['rs_association']=='transaction_flag_exact'
    assert frames[0]['scope']['rs_command_start_ns']==1045*ms
    assert frames[0]['scope']['rs_frame_start_ns']==1044*ms
    assert frames[0]['scope']['rs_frame_end_ns']==1048*ms
    intervals=detect(raw,_source(),{'mode':'frame_interval','refresh_hz':60,
                                  'frame_interval_ms':45})
    assert len(intervals)==1
    assert intervals[0]['scope']['platform']=='openharmony'
    assert intervals[0]['scope']['vsync_id'] is None


def test_only_declared_modes_are_accepted():
    for mode in ('jank_event_sync','trace_marker','frame_duration','frame_interval','present_fence','external'):
        assert validate_config({'mode':mode,'marker':{'name':'custom'}})['mode']==mode
    try:validate_config({'mode':'auto'})
    except ValueError as exc:assert 'jank_detection.mode' in str(exc)
    else:raise AssertionError('auto must not silently mix jank definitions')


def test_present_fence_requires_more_than_two_missed_slots_and_unique_app_frame():
    ms=1_000_000
    # Four normal 10 ms periods establish cadence. 30 ms misses exactly two
    # opportunities and is intentionally excluded. 40 ms misses three.
    times=[10,20,30,40,50,80,120]
    rows=[dict(id=i,name='H:Waiting for PresentFence_0 %d|I38' % (100+i),
               start_ns=(stamp-1)*ms,end_ns=stamp*ms,marker_complete=True)
          for i,stamp in enumerate(times)]
    rows.append(dict(id=10,name='Choreographer#doFrame 42',start_ns=90*ms,end_ns=110*ms))
    raw=dict(functions={'20':rows})
    diagnostics={}
    records=detect(raw,_source(),{'mode':'present_fence','refresh_hz':60},diagnostics)
    assert len(records)==1
    record=records[0]
    assert record['count']==1 and record['count_unit']=='affected_frames'
    assert record['scope']['do_frame_vsync_id']==42
    assert record['scope']['missed_refresh_opportunities']==3
    assert record['scope']['frame_association_quality']=='temporal_candidate_not_buffer_confirmed'
    assert record['locations'][0]['start']==90*ms
    assert diagnostics['qualifying_gaps']==1
    assert diagnostics['associated_frames']==1
    raw['thread_names']={'10':'android.anim','20':'main'}
    raw['functions']['10']=[dict(id=12,name='Choreographer#doFrame 99',
                                start_ns=95*ms,end_ns=112*ms)]
    assert len(detect(raw,_source(),{'mode':'present_fence','refresh_hz':60}))==1
    raw['functions']['20'].append(dict(id=11,name='Choreographer#doFrame 43',
                                       start_ns=100*ms,end_ns=115*ms))
    ambiguous=detect(raw,_source(),{'mode':'present_fence','refresh_hz':60})
    assert len(ambiguous)==1 and ambiguous[0]['scope']['frame_association']=='ambiguous'


def test_frame_interval_never_uses_android_anim_as_a_neighbor():
    ms=1_000_000
    def frame(identity,start):
        return dict(id=identity,name='frameTimelineInfo(frameNumber=%d, vsyncId=%d)' %
                    (identity,identity),start_ns=start*ms,end_ns=(start+1)*ms)
    raw=dict(thread_names={'10':'android.anim','20':'main'},functions={
        '10':[frame(1,15),frame(2,25)],'20':[frame(3,10),frame(4,50)]})
    rows=detect(raw,_source(),{'mode':'frame_interval','refresh_hz':60})
    assert len(rows)==1 and rows[0]['locations'][0]['thread_id']==20






def test_android_anim_frame_is_removed_before_jank_analysis(tmp_path):
    path=tmp_path/'two-threads.ftrace'
    path.write_text('\n'.join([
        'android.anim-10 ( 100) [000] .... 1.000000: print: B|100|Choreographer#doFrame 1',
        'android.anim-10 ( 100) [000] .... 1.120000: print: E|100',
        'main-20 ( 200) [001] .... 1.200000: print: B|200|Choreographer#doFrame 2',
        'main-20 ( 200) [001] .... 1.320000: print: E|200',
    ])+'\n',encoding='utf-8')
    run=create_run([path],tmp_path/'runs',jank_mode='frame_duration',workers=1)
    result=analyze_run(run,workers=1)
    janks=[row for row in result['metrics'] if row['metric_kind']=='jank']
    assert len(janks)==1
    assert janks[0]['locations'][0]['thread_id']==20
    assert all(row.get('thread_id')!=10 for row in result['findings'] if row.get('metric_kind')=='jank')






def test_marker_rules_and_quality_are_explicit():
    import pytest
    raw={'functions':{'10':[
        dict(id=1,name='Late: missed=3',start_ns=100,end_ns=200),
        dict(id=2,name='Late: missed=0',start_ns=201,end_ns=300),
        dict(id=3,name='Late: other=3',start_ns=301,end_ns=400),
        dict(id=4,name='Late: missed=nan',start_ns=401,end_ns=500),
        dict(id=5,name='Late: missed=2',start_ns=501,end_ns=600,marker_complete=False),
        dict(id=6,name='NotLate: missed=4',start_ns=601,end_ns=700)]}}
    cfg=dict(mode='trace_marker',marker=dict(name='Late:',match='prefix',rule='positive_field',field='missed'))
    diagnostics={};rows=detect(raw,_source(),cfg,diagnostics)
    assert len(rows)==1 and rows[0]['scope']['severity']==3 and rows[0]['count']==1
    assert diagnostics['invalid_fields']==2 and diagnostics['incomplete_markers']==1
    assert diagnostics['matched_markers']==5
    for invalid in ({'mode':'trace_marker'},
                    dict(mode='trace_marker',marker=dict(name='X',rule='positive_field'))):
        with pytest.raises(ValueError):validate_config(invalid)
    duration=dict(mode='trace_marker',marker=dict(name='Late:',match='prefix',rule='duration',threshold_ms=.0001))
    assert detect(raw,_source(),duration)==[]  # strictly greater, not >=
    exact=dict(mode='trace_marker',marker=dict(name='Late: missed=3'))
    assert len(detect(raw,_source(),exact))==1
    assert detect(raw,_source(),exact)[0]['definition_revision']!=rows[0]['definition_revision']






def test_restored_event_sync_uses_strict_threshold_and_fixed_16ms_window():
    from copy import deepcopy
    raw=_raw();diagnostics={}
    row=detect(raw,_source(),dict(mode='jank_event_sync',refresh_hz=120),diagnostics)[0]
    assert row['scope']['declared_jank_frames']==7
    assert row['scope']['do_frame_vsync_id']==42
    assert row['scope']['platform']=='aosp'
    assert row['locations'][0]['start']==28_000_000
    assert row['locations'][0]['end']==140_000_000
    assert row['count']==1 and row['count_unit']=='affected_frames'
    assert diagnostics['qualifying_markers']==1
    # Payload endpoints and 120 Hz do not replace the explicit 16 ms formula.
    assert row['scope']['severity_window_ns']==112_000_000
    for count in (0,5,6):
        changed=deepcopy(raw)
        changed['functions']['10'][1]['name']=changed['functions']['10'][1]['name'].replace('jank_frames=7','jank_frames='+str(count))
        assert detect(changed,_source(),{'mode':'jank_event_sync'})==[]
    wider=detect(raw,_source(),dict(mode='jank_event_sync',jank_frame_period_ms=20))[0]
    assert wider['locations'][0]['start']==0
    assert wider['definition_revision']!=row['definition_revision']
    assert detect(raw,_source(),dict(mode='jank_event_sync',jank_frames_gt=7))==[]


def test_event_sync_missing_frame_invalid_fields_and_non_stack_markers_are_audited():
    from copy import deepcopy
    import pytest
    raw=_raw();raw['functions']['10'][1]['parent_id']=None
    assert detect(raw,_source(),{'mode':'jank_event_sync'})[0]['scope']['frame_association']=='unique_same_thread_containing_do_frame'
    raw['functions']['10'][0]['marker_complete']=False
    diagnostics={}
    assert detect(raw,_source(),{'mode':'jank_event_sync'},diagnostics)==[]
    assert diagnostics['unassociated_markers']==1
    for count in ('nan','7.5','-1',''):
        changed=_raw()
        changed['functions']['10'][1]['name']='jank_event_sync: jank_frames='+count
        audit={}
        assert detect(changed,_source(),{'mode':'jank_event_sync'},audit)==[]
        assert audit['invalid_fields']==1
    for tag in ('C','S','F'):
        changed=_raw();changed['functions']['10'][1]['marker_type']=tag
        assert detect(changed,_source(),{'mode':'jank_event_sync'})==[]
    changed=_raw();changed['thread_names']={'10':'android.anim'}
    assert detect(changed,_source(),{'mode':'jank_event_sync'})==[]
    for override in (dict(jank_frames_gt=True),dict(jank_frames_gt=-1),dict(jank_frames_gt=6.5),
                     dict(jank_frame_period_ms=0),dict(jank_frame_period_ms=float('inf'))):
        with pytest.raises(ValueError):validate_config(dict(mode='jank_event_sync',**override))




@pytest.mark.parametrize('platform',['aosp','guest'])
def test_miniprogram_radar_reaches_findings_and_report(tmp_path,platform):
    from perfsage.vnext.legacy_report_adapter import adapt
    trace=tmp_path/'miniprogram.ftrace'
    trace.write_text('\n'.join([
        'com.tencent.mm:appbrand0-10 (10) [000] .... 99.900000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.tencent.mm:appbrand0 next_pid=10 next_prio=120',
        'com.tencent.mm:appbrand0-10 (10) [000] .... 100.000000: tracing_mark_write: B|10|Choreographer#doFrame 42',
        'com.tencent.mm:appbrand0-10 (10) [000] .... 100.139000: tracing_mark_write: B|10|jank_event_sync: jank_frames=7',
        'com.tencent.mm:appbrand0-10 (10) [000] .... 100.139100: tracing_mark_write: E|10',
        'com.tencent.mm:appbrand0-10 (10) [000] .... 100.140000: tracing_mark_write: E|10',
        'com.tencent.mm:appbrand0-10 (10) [000] .... 100.150000: sched_switch: prev_comm=com.tencent.mm:appbrand0 prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120',
    ])+'\n',encoding='utf-8')
    config=tmp_path/'config.json'
    config.write_text(json.dumps({'frame_platform':platform,'analysis_intensity':'low'}),encoding='utf-8')
    run=create_run([trace],tmp_path/'runs',jank_mode='jank_event_sync',config_path=config,workers=1)
    result=analyze_run(run,workers=1)
    assert len(result['metrics'])==1
    assert result['metrics'][0]['scope']['do_frame_vsync_id']==42
    assert result['findings']
    report=adapt(result)
    assert len(report['frame']['items'])==1
    assert report['frame']['items'][0]['target']['vsync_id']==42


