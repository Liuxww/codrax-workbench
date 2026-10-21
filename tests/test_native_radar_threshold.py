"""Production ABI boundary tests; require the newly matching native library."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config,_source


def execute(tmp_path,platform,value,threshold=None,refresh=60,legacy=None,include_diagnostics=False):
    marker=('jank_event_sync: jank_frames=%s'%value if platform=='aosp' else
            'H:JANK_FRAME_UNFILTERED: skipppedFrameTime=%s(ms), windowName=controlled, filterType=0, pageName=Test, vsyncTime=1000000000(ns)'%value)
    frame='Choreographer#doFrame 42' if platform=='aosp' else 'H:ReceiveVsync 42'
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
    result=native_unit.execute(request)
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
def test_oh_duration_only_cannot_satisfy_explicit_frame_count(tmp_path,value):
    result=execute(tmp_path,'harmony',value,threshold=3,refresh=120,include_diagnostics=True)
    assert result['analysis']['metrics']==[]
    diagnostics=result['diagnostics']['scope_plan']['jank_detection']['sources'][0]
    assert diagnostics['harmony_matched_markers']==1
    assert diagnostics['harmony_count_missing']==1


def test_legacy_aosp_threshold_does_not_override_oh_100ms_without_public_field(tmp_path):
    assert len(execute(tmp_path,'harmony',99,legacy=1)['metrics'])==0
