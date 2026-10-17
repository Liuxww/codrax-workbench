from copy import deepcopy
import json
import pytest

from perfsage.trace_clock import (filename_capture_time, source_clock_alignment, realtime_sync_point,
                                 remember_clock_sync, is_clock_sync_event)
from perfsage.vnext.local_tools import apply_scopes, _scope_rows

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


def source(alignment):
    return dict(source_id='one',path=PATH,side='target',clock_alignment=alignment)


def observation(start=1_001_200_000_000,end=1_001_320_000_000):
    return dict(source_id='one',start_ns=start,end_ns=end,scope={})


def record(start=WALL+1_000_000,end=WALL+4_000_000,**fields):
    return dict(source_id='one',side='target',start_us=start,end_us=end,
                test_case_name='case',test_case_execution_id='exec',operation_name='scroll',**fields)


def test_capture_start_pair_converts_whole_frame_without_mutating_trace_clock():
    alignment=source_clock_alignment(PATH,dict(capture_start_ns=1_000_000_000_000,first_ns=1_000_100_000_000))
    row=observation();before=deepcopy(row)
    apply_scopes([row],[source(alignment)],[record()])
    assert row['scope']['operation_name']=='scroll'
    assert row['start_ns']==before['start_ns'] and row['end_ns']==before['end_ns']
    assert row['scope_alignment']['uncertainty_us']==999999.999


def test_filename_first_event_contract_confirms_operation_without_mutating_clock():
    alignment=source_clock_alignment(PATH,dict(first_ns=1_000_000_000_000))
    row=observation()
    before=deepcopy(row)
    apply_scopes([row],[source(alignment)],[record()],include_bounds=True)
    assert row['scope']['operation_name']=='scroll'
    assert row['scope_alignment']['status']=='aligned'
    assert row['scope_alignment']['uncertainty_us']==0
    assert row['scope']['operation_start_us']==1_001_000_000
    assert row['start_ns']==before['start_ns'] and row['end_ns']==before['end_ns']
    assert 'scope_candidates' not in row


def test_filename_first_event_assigns_adjacent_operations_at_half_open_boundary():
    alignment=source_clock_alignment(PATH,dict(first_ns=1_000_000_000_000))
    rows=[observation(1_000_999_000_000,1_001_000_000_000),
          observation(1_001_000_000_000,1_001_010_000_000),
          observation(1_000_999_000_000,1_001_010_000_000)]
    scopes=[record(WALL,WALL+1_000_000,operation_index=1),
            record(WALL+1_000_000,WALL+2_000_000,operation_index=2)]
    apply_scopes(rows,[source(alignment)],scopes)
    assert rows[0]['scope']['operation_index']==1
    assert rows[1]['scope']['operation_index']==2
    assert rows[2]['scope']=={}  # A crossing frame is not silently clipped.


@pytest.mark.parametrize('first',[None,-1,True,1.5])
def test_filename_does_not_invent_missing_or_invalid_first_event(first):
    assert source_clock_alignment(PATH,dict(first_ns=first))['status']!='aligned'


def test_filename_precision_or_frame_crossing_boundary_does_not_force_match():
    alignment=source_clock_alignment(PATH,dict(capture_start_ns=1_000_000_000_000))
    row=observation()
    apply_scopes([row],[source(alignment)],[record(end=WALL+1_500_000)])
    assert row['scope']=={}


def test_sync_event_uses_its_own_timestamp_not_first_event_or_filename_suffix():
    point=realtime_sync_point(1_001_000_000_000,'parent_ts=1 realtime_ts=%d' % ((WALL+1_000_000)//1000))
    alignment=source_clock_alignment(PATH,dict(first_ns=1,clock_sync_points=[point]))
    row=observation()
    apply_scopes([row],[source(alignment)],[record(end=WALL+1_500_000)])
    assert row['scope']['operation_name']=='scroll'
    assert row['scope_alignment']['origin']=='trace_event_clock_sync'


def test_clock_jump_is_not_silently_aligned():
    points=[dict(trace_ns=1000,unix_ns=WALL*1000,uncertainty_ns=999999),
            dict(trace_ns=2000,unix_ns=WALL*1000+20_000_000,uncertainty_ns=999999)]
    alignment=source_clock_alignment(PATH,dict(clock_sync_points=points))
    row=observation()
    apply_scopes([row],[source(alignment)],[record()])
    assert row['scope']=={} and row['scope_alignment']['status']=='conflicting_sync_points'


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


def test_epoch_records_are_recognized_and_old_trace_domain_remains_compatible():
    rows=_scope_rows([dict(test_case_name='case',execution_id='e',operation_name='open',
                           start_us=WALL,end_us=WALL+5_000_000)],dict(side='target',data_directory='/data'))
    assert rows[0]['time_domain']=='unix'
    row=observation(12000,15000)
    apply_scopes([row],[source({})],[record(10,20,time_domain='trace')])
    assert row['scope']['operation_name']=='scroll'


def test_missing_wall_anchor_cannot_match_epoch_as_trace_time():
    row=observation()
    apply_scopes([row],[source({})],[record()])
    assert row['scope']=={} and row['scope_alignment']['status']=='wall_clock_anchor_missing'


