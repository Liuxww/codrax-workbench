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


@pytest.mark.parametrize('mode',['python','compact','windowed'])
@pytest.mark.parametrize('envelope',['trace_event_clock_sync','print','tracing_mark_write','trace_marker'])
@pytest.mark.parametrize('anchor',['sync','filename'])
def test_real_run_matches_each_trace_using_its_own_clock(tmp_path,monkeypatch,mode,envelope,anchor):
    from perfsage.vnext.engine import create_run, analyze_run
    from perfsage.native_trace import discover_trace_lexer_library
    if mode=='python':
        monkeypatch.setenv('PERFSAGE_DISABLE_NATIVE','1')
    elif discover_trace_lexer_library() is None:
        pytest.skip('native library must be built for compact clock acceptance')
    traces=[]
    for boot,suffix in [(1000,'123'),(5000,'999999')]:
        path=tmp_path/('trace_20251005080000@'+suffix+'.ftrace')
        def line(delta,kind,body):
            return 'com.clock.app-10 ( 100) [000] .... %.6f: %s: %s\n' % (boot+delta,kind,body)
        sync_body=('' if envelope=='trace_event_clock_sync' else 'trace_event_clock_sync: ')
        path.write_text(line(0,'sched_switch','prev_pid=0 prev_state=R ==> next_pid=10')+
            (line(.01,envelope,sync_body+'realtime_ts=%d' % (WALL//1000+10)) if anchor=='sync' else '')+
            line(1.2,'print','B|10|Choreographer#doFrame 1')+
            line(1.32,'print','E')+
            line(5,'sched_switch','prev_pid=10 prev_state=S ==> next_pid=0'),encoding='utf-8')
        traces.append(path)
    directory=tmp_path/'tools';directory.mkdir()
    records=[dict(test_case_name='case',execution_id='e',operation_name='scroll',
                  start_us=WALL+1_000_000,end_us=WALL+4_000_000)]
    (directory/'scope_catalog.py').write_text(
        'import argparse,json\np=argparse.ArgumentParser();p.add_argument("--request-json");'
        'p.add_argument("--result-json");a=p.parse_args()\n'
        'json.dump('+repr(records)+',open(a.result_json,"w",encoding="utf-8"))\n',encoding='utf-8')
    config=tmp_path/'config.json'
    config.write_text(json.dumps(dict(budgets=dict(compact_direct_max_bytes=0 if mode=='windowed' else 8*1024*1024))),encoding='utf-8')
    run=create_run(traces,tmp_path/'workspace',jank_mode='frame_duration',tool_dir=directory,workers=1,
                   config_path=config,backend='python')
    result=analyze_run(run,workers=1)
    assert len(result['findings'])==2
    assert all(row['scope']['operation_name']=='scroll' for row in result['findings'])
    assert len({row['start_ns'] for row in result['findings']})==2
    expected='trace_event_clock_sync' if anchor=='sync' else 'filename_and_first_observed_event'
    assert all(row['scope_alignment']['origin']==expected for row in result['findings'])
    again=analyze_run(run,workers=1)
    assert [row['scope'] for row in again['findings']]==[row['scope'] for row in result['findings']]
