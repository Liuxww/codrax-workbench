"""Production ABI boundary tests; require the newly matching native library."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import FACT_TRACE,_config,_source


def request(tmp_path,platform,value,threshold=None,refresh=60,legacy=None,frame_name=None):
    marker=('jank_event_sync: jank_frames=%s'%value if platform=='aosp' else
            'H:JANK_FRAME_UNFILTERED: skipppedFrameTime=%s(ms), windowName=controlled, filterType=0, pageName=Test, vsyncTime=1000000000(ns)'%value)
    frame=frame_name or ('Choreographer#doFrame 42' if platform=='aosp' else 'H:ReceiveVsync 42')
    path=tmp_path/'controlled.ftrace'
    path.write_text('\n'.join([
        'controlled-100 (100) [000] .... 0.990000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=controlled next_pid=100 next_prio=120',
        'controlled-100 (100) [000] .... 1.000000000: tracing_mark_write: B|100|'+frame,
        'controlled-100 (100) [000] .... 1.140000000: tracing_mark_write: B|100|'+marker,
        'controlled-100 (100) [000] .... 1.141000000: tracing_mark_write: E|100',
        'controlled-100 (100) [000] .... 1.150000000: tracing_mark_write: E|100',
        'controlled-100 (100) [000] .... 1.160000000: sched_switch: prev_comm=controlled prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120',
    ])+'\n',encoding='utf-8')
    source=_source('radar-controlled',path,platform=platform)
    source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    config=_config('jank_event_sync');config['frame_platform']=platform
    config['jank_detection']['refresh_hz']=refresh
    if legacy is not None:config['jank_detection']['jank_frames_gt']=legacy
    if threshold is not None:
        config['jank_detection'].update(radar_frames_gt=threshold,jank_frames_gt=threshold)
    manifest=dict(run_id='radar-threshold',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'radar-threshold','radar-threshold',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return request


def execute(tmp_path,platform,value,threshold=None,refresh=60,legacy=None,include_diagnostics=False,frame_name=None):
    result=native_unit.execute(request(tmp_path,platform,value,threshold,refresh,legacy,frame_name))
    return result if include_diagnostics else result['analysis']


@pytest.mark.parametrize('value,threshold,expected',[
    (6,None,0),(7,None,1),(2,2,0),(3,2,1),(0,0,0),(1,0,1),
])
def test_aosp_radar_strict_greater_than_declared_frame_count(tmp_path,value,threshold,expected):
    result=execute(tmp_path,'aosp',value,threshold)
    assert len(result['metrics'])==expected
    assert len([row for row in result['findings'] if row.get('metric_kind')=='jank'])==expected


@pytest.mark.parametrize('refresh',[60,120])
@pytest.mark.parametrize('value,expected',[(100,0),(100.001,1)])
def test_oh_omitted_override_preserves_strict_100ms_even_custom_refresh(tmp_path,refresh,value,expected):
    assert len(execute(tmp_path,'harmony',value,refresh=refresh)['metrics'])==expected


@pytest.mark.parametrize('value',[25.001,150])
def test_oh_manual_platform_ignores_android_count_override(tmp_path,value):
    result=execute(tmp_path,'harmony',value,threshold=3,refresh=120,include_diagnostics=True)
    assert len(result['analysis']['metrics'])==int(value>100)
    diagnostics=result['diagnostics']['scope_plan']['jank_detection']['sources'][0]
    assert diagnostics['harmony_matched_markers']==1
    assert diagnostics['harmony_qualifying_frames']==int(value>100)


@pytest.mark.parametrize('value,expected',[(100,0),(100.001,1),(150,1)])
def test_auto_oh_radar_keeps_duration_threshold_with_frame_override(tmp_path,value,expected):
    data=request(tmp_path,'harmony',value,threshold=6,refresh=120)
    data['manifest']['config']['frame_platform']='auto'
    result=native_unit.execute(data)
    source=result['diagnostics']['scope_plan']['jank_detection']['sources'][0]
    assert source['harmony_matched_markers']==1
    assert len(result['analysis']['metrics'])==expected,source
    assert not source.get('harmony_count_missing')


@pytest.mark.parametrize('threshold,expected',[(6,['aosp','openharmony']),(8,['openharmony'])])
def test_auto_mixed_radar_threshold_only_filters_declared_counts(tmp_path,threshold,expected):
    data=request(tmp_path,'harmony',150,threshold=threshold)
    data['manifest']['config']['frame_platform']='auto'
    # This fixture's receiver is owned by com.harmony.app, not RenderService.
    trace=FACT_TRACE.read_bytes().replace(b'ReceiveVsync name:rs ',b'ReceiveVsync name:WM_200 ')
    (tmp_path/'controlled.ftrace').write_bytes(trace)
    data['manifest']['sources'][0]['sha256']=data['input_assets'][0]['sha256']=hashlib.sha256(trace).hexdigest()
    result=native_unit.execute(data)
    assert sorted(row['scope']['platform'] for row in result['analysis']['metrics'])==expected


def test_legacy_aosp_threshold_does_not_override_oh_100ms_without_public_field(tmp_path):
    assert len(execute(tmp_path,'harmony',99,legacy=1)['metrics'])==0


@pytest.mark.parametrize('platform,reading,threshold,expected',[
    ('aosp',4,3,('radar_count',3)),('harmony',110,None,('radar_time',100_000_000)),
    ('harmony',110,3,('radar_time',100_000_000)),
])
def test_operation_boundary_uses_actual_threshold_and_measurement_unit(
        tmp_path,platform,reading,threshold,expected):
    data=request(tmp_path,platform,reading,threshold)
    data['manifest']['config']['application_name']='controlled'
    data['manifest']['local_scopes']=[dict(source_id='radar-controlled',side='target',
        application_name='controlled',test_case_name='case',operation_name='open',
        test_case_execution_id='A',operation_index=1,
        start_us=995000,end_us=1155000,time_domain='trace')]
    analysis=native_unit.execute(data)['analysis']
    counts=analysis.get('operation_threshold_counts',[])
    if expected:
        count,=counts
        assert (count['detector'],count['threshold'])==expected
        assert count['near_jank_count']==1
    else:
        assert not counts


@pytest.mark.parametrize('frame_name,now,vsync',[
    ('H:ReceiveVsync 42',None,None),
    ('H:ReceiveVsync name:WM_100 now:1000000000',1000000000,None),
    ('H:ReceiveVsync name:WM_100 vsyncId:42',None,42),
    ('H:ReceiveVsync name:WM_100 now:1000000000 vsyncId:42',1000000000,42),
])
def test_oh_radar_uses_recorded_parent_without_inventing_missing_identity(tmp_path,capfd,frame_name,now,vsync):
    outcome=execute(tmp_path,'harmony',150,frame_name=frame_name,include_diagnostics=True)
    metric,=outcome['analysis']['metrics']
    assert metric['scope']['app_vsync_timestamp_ns']==now
    assert metric['scope']['vsync_id']==vsync
    assert metric['scope']['frame_association']=='receive_vsync_ancestor'
    assert metric['duration_ns']==150000000
    assert len(outcome['analysis']['findings'])==1
    assert 'oh_rs_analysis' not in outcome['analysis']
    assert 'oh_rs_frame_' not in capfd.readouterr().err


def test_oh_radar_does_not_match_receive_prefix_lookalike(tmp_path):
    assert execute(tmp_path,'harmony',150,frame_name='H:ReceiveVsyncExtra 42')['metrics']==[]


def test_oh_radar_does_not_attach_unparented_marker_to_nearby_frame(tmp_path):
    from pathlib import Path
    data=request(tmp_path,'harmony',150)
    path=Path(data['input_assets'][0]['path']);lines=path.read_text().splitlines()
    frame_end=lines.pop(4).replace('1.150000000','1.130000000')
    lines.insert(2,frame_end)
    path.write_text('\n'.join(lines)+'\n',encoding='utf8')
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    data['input_assets'][0]['sha256']=data['manifest']['sources'][0]['sha256']=digest
    result=native_unit.execute(data)
    assert result['analysis']['metrics']==[]
    assert result['diagnostics']['scope_plan']['jank_detection']['sources'][0]['harmony_unassociated_markers']==1


@pytest.mark.parametrize('auto',[False,True])
def test_oh_radar_missing_vsync_identity_reaches_html_report(tmp_path,auto):
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.reporting import ReportRenderer
    data=request(tmp_path,'harmony',150,threshold=6 if auto else None)
    if auto:data['manifest']['config']['frame_platform']='auto'
    outcome=native_unit.execute(data)
    report=adapt(trace_result(outcome['analysis'],data['manifest']))
    assert len(report['frame']['items'])==1
    assert 'oh_rs_analysis' not in report
    html=''.join(ReportRenderer().chunks(report,scratch_dir=tmp_path))
    assert 'id="page-frame"' in html
