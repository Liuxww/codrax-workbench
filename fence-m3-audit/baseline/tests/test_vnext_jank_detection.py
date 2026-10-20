from pathlib import Path
import json
import pytest

from perfsage.vnext.jank_detection import validate_config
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








def test_only_declared_modes_are_accepted():
    for mode in ('jank_event_sync','trace_marker','frame_duration','frame_interval','present_fence','external'):
        assert validate_config({'mode':mode,'marker':{'name':'custom'}})['mode']==mode
    try:validate_config({'mode':'auto'})
    except ValueError as exc:assert 'jank_detection.mode' in str(exc)
    else:raise AssertionError('auto must not silently mix jank definitions')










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


