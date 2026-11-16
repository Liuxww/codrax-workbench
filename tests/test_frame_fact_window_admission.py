import pytest
from perfsage.analysis_execution_policy import deterministic_configuration
from perfsage.vnext.native_execution import _supports_frame_fact_windows


def test_new_admission_enables_window_policy_without_mutating_saved_input():
    original={}
    assert deterministic_configuration(original)['frame_fact_window_ms']==200
    assert original=={}
    assert deterministic_configuration({'frame_fact_window_ms':None})['frame_fact_window_ms'] is None
    assert deterministic_configuration({'frame_fact_window_ms':500})['frame_fact_window_ms']==500


@pytest.mark.parametrize('kind,mode,planning,formats,expected',[
    ('trace','frame_duration',None,['openharmony_sys'],True),
    ('trace','jank_event_sync',None,['openharmony_sys','openharmony_sys'],True),
    ('startup','frame_duration',None,['openharmony_sys'],False),
    ('fence-gap','frame_duration',None,['openharmony_sys'],False),
    ('trace','present_fence',None,['openharmony_sys'],True),
    ('trace','external',None,['openharmony_sys'],True),
    ('trace','frame_interval',None,['openharmony_sys'],True),
    ('trace','trace_marker',None,['text_ftrace'],True),
    ('trace',None,None,['text_ftrace'],True),
    ('trace','frame_duration','source_probe',['openharmony_sys'],False),
    ('trace','frame_duration',None,['text_ftrace'],True),
    ('trace','frame_duration',None,['openharmony_sys','text_ftrace'],True),
    ('trace','frame_duration',None,[],False),
])
def test_route_only_applies_to_supported_prepared_sys_units(kind,mode,planning,formats,expected):
    request=dict(kind=kind,planning_mode=planning,manifest=dict(config=dict(jank_detection=dict(mode=mode))))
    assert _supports_frame_fact_windows(request,[dict(format=f) for f in formats]) is expected


@pytest.mark.parametrize('name',['capture.sys','capture.SYS','capture.ftrace','capture.systrace'])
def test_shared_unverified_raw_trace_is_eligible_before_preparation(name):
    request=dict(kind='trace',manifest=dict(config=dict(jank_detection=dict(mode='external'))))
    assert _supports_frame_fact_windows(request,[dict(format='unverified_trace',path=name)])
