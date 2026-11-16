from copy import deepcopy
import json
import pytest

from perfsage.trace_clock import (filename_capture_time, source_clock_alignment, realtime_sync_point,
                                 remember_clock_sync, is_clock_sync_event)
from perfsage.vnext.local_tools import _scope_rows

PATH='trace_20251005080000@123456-999.sys'
WALL=1759622400000000  # 2025-10-05 08:00 Beijing == 00:00 UTC.


@pytest.mark.parametrize('suffix',['0','123456-999','999999999999999999','not-a-time'])
def test_filename_suffix_is_never_a_clock(suffix):
    value=filename_capture_time('trace_20251005080000@'+suffix+'.sys')
    assert value['capture_start_unix_us']==WALL
    assert value['timezone']=='Asia/Shanghai'


@pytest.mark.parametrize('path',['trace_20251305080000@1.sys','trace_20251005080000.sys',
                               'trace@20251005080000.sys','trace_20251005080000_20251005080001@1.sys'])
def test_invalid_or_ambiguous_dates_have_no_anchor(path):
    assert filename_capture_time(path) is None


@pytest.mark.parametrize('path',[
    'xxx_20260920205235_xxx.ftrace',
    r'\\host\share\case\hitrace\xxx_20260920205235_xxx.FTRACE',
])
def test_ftrace_underscore_capture_time(path):
    from datetime import datetime,timezone
    expected=int(datetime(2026,9,20,12,52,35,tzinfo=timezone.utc).timestamp())*1000000
    capture=filename_capture_time(path)
    assert capture['capture_start_unix_us']==expected
    assert capture['origin']=='filename_underscore'
    alignment=source_clock_alignment(path,dict(first_ns=123000000000))
    assert alignment['status']=='aligned'
    assert alignment['offset_ns']==expected*1000-123000000000


@pytest.mark.parametrize('path',[
    'xxx_20260920205235_xxx.sys','xxx_20260920205235_xxx.trace',
    'xxx_20260230205235_xxx.ftrace','xxx_20260920245235_xxx.ftrace',
    'xxx_20260920205235_20260920205236_xxx.ftrace',
    'xxx_120260920205235_xxx.ftrace','xxx_20260920205235.ftrace',
    '20260920205235_xxx.ftrace','xxx20260920205235xxx.ftrace',
    'xxx@20260920205235_xxx.ftrace',
])
def test_ftrace_invalid_or_ambiguous_filename_has_no_anchor(path):
    assert filename_capture_time(path) is None


def source(alignment):
    return dict(source_id='one',path=PATH,side='target',clock_alignment=alignment)


def observation(start=1_001_200_000_000,end=1_001_320_000_000):
    return dict(source_id='one',start_ns=start,end_ns=end,scope={})


def record(start=WALL+1_000_000,end=WALL+4_000_000,**fields):
    return dict(source_id='one',side='target',start_us=start,end_us=end,
                test_case_name='case',test_case_execution_id='exec',operation_name='scroll',**fields)








@pytest.mark.parametrize('first',[None,-1,True,1.5])
def test_filename_does_not_invent_missing_or_invalid_first_event(first):
    assert source_clock_alignment(PATH,dict(first_ns=first))['status']!='aligned'








def test_many_sync_events_use_bounded_metadata_and_keep_late_clock_jump():
    points=[]
    for index in range(1000):
        remember_clock_sync(points,dict(trace_ns=index*1000000,unix_ns=WALL*1000+index*1000000,
                                       uncertainty_ns=999999))
    remember_clock_sync(points,dict(trace_ns=1_000_000_000,unix_ns=WALL*1000+2_000_000_000,
                                   uncertainty_ns=999999))
    assert len(points)==2
    assert source_clock_alignment(PATH,dict(clock_sync_points=points))['status']=='conflicting_sync_points'


def test_parent_time_or_function_name_is_not_a_wall_clock_anchor():
    assert is_clock_sync_event('print','trace_event_clock_sync: parent_ts=123.5')
    assert realtime_sync_point(1,'trace_event_clock_sync: parent_ts=123.5') is None
    assert not is_clock_sync_event('print','B|10|trace_event_clock_sync: realtime_ts=1759622400000')
    assert realtime_sync_point(1,'realtime_ts=1759622400000 realtime_ts=1759622400001') is None
    assert realtime_sync_point(1,'realtime_ts=1759622400000.5') is None
    assert realtime_sync_point(1,'realtime_ts=bad realtime_ts=1759622400000') is None
