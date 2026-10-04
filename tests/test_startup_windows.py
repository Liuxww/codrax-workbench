import json
import struct

from perfsage.vnext.startup_windows import _discover_in_window, _match_launch, run_startup_workbook
from perfsage.sys_trace import FILE_HEADER, SEGMENT_HEADER, PAGE_HEADER, EVENT_HEADER, PAGE_SIZE
from test_vnext_window_inputs import _workbook


def _line(tid, process, second, tag, marker):
    return ('worker-%d (%d) [000] .... %.6f: tracing_mark_write: %s|%d|%s\n' %
            (tid, process, second, tag, process, marker))


def test_startup_excel_uses_existing_startup_report_not_frame_report(tmp_path):
    trace = tmp_path / 'startup.ftrace'
    trace.write_text(''.join([
        _line(20, 20, 1.000000, 'B', 'publishMotionEvent(inputChannel=launcher, action=1)'),
        _line(30, 30, 1.050000, 'B', 'startActivityInner'),
        _line(42, 42, 1.100000, 'B', 'bindApplication'),
        _line(42, 42, 1.200000, 'B', 'activityStart'),
        _line(42, 42, 1.250000, 'B', 'activityResume'),
        _line(44, 42, 1.400000, 'C', 'QueuedBuffer - com.example.app/Main#0BLAST#0|1'),
        _line(42, 42, 1.600000, 'B', 'contentDone'),
        _line(42, 42, 1.601000, 'E', ''),
    ]), encoding='utf-8')
    book = tmp_path / 'launch.xlsx'
    _workbook(book, trace=trace.as_uri(), start=1000, end=1500)
    output = tmp_path / 'out'
    report = run_startup_workbook(book, output, trace_workers=1)
    html = report.read_text(encoding='utf-8')
    result = json.loads((output / 'result.json').read_text(encoding='utf-8'))
    assert '启动详情' in html and '首帧提交' in html
    assert '主要帧内发现' not in html and '候选绘帧' not in html
    assert result['startups'][0]['durations_ms']['complete'] == 500
    assert result['startups'][0]['application_name'] == '阅读器'


def test_unmatched_startup_window_is_not_reinterpreted_as_a_frame(tmp_path):
    trace = tmp_path / 'empty.ftrace'
    trace.write_text(_line(42, 42, 1.000000, 'B', 'unrelated') +
                     _line(42, 42, 1.600000, 'E', ''), encoding='utf-8')
    book = tmp_path / 'launch.xlsx'
    _workbook(book, trace=trace.as_uri(), start=1000, end=1500)
    report = run_startup_workbook(book, tmp_path / 'out', trace_workers=1)
    result = json.loads((report.parent / 'result.json').read_text(encoding='utf-8'))
    assert not result['startups']
    assert any('STARTUP_APPLICATION_UNRESOLVED' in error['error'] for error in result['errors'])
    assert '候选绘帧' not in report.read_text(encoding='utf-8')


def test_window_matching_requires_all_milestones_inside_interval():
    launch = dict(start_us=1_000_000, response_us=1_050_000,
                  first_frame_us=1_400_000)
    assert _match_launch(dict(start_ms=1000, end_ms=1500), [launch]) == launch
    assert _match_launch(dict(start_ms=1000, end_ms=1300), [launch]) is None


def test_window_locates_application_without_launcher_input():
    window=dict(row=2,start_ms=1000,end_ms=1600,application_name='音乐')
    facts=dict(thread_names={42:'com.example.music',44:'RenderThread',30:'system_server'},
        thread_process_ids={42:42,44:42,30:30},slices=[
            dict(thread_id=30,name='startActivityInner',start_us=1_030_000,end_us=1_040_000),
            dict(thread_id=42,name='bindApplication',start_us=1_100_000,end_us=1_150_000),
            dict(thread_id=42,name='activityResume',start_us=1_220_000,end_us=1_240_000),
            dict(thread_id=42,name='Choreographer#doFrame 1',start_us=1_300_000,end_us=1_350_000),
            dict(thread_id=44,name='eglSwapBuffers',start_us=1_390_000,end_us=1_400_000)])
    record,error=_discover_in_window(window,facts,'music.ftrace')
    assert error is None
    assert record['thread_id']==42 and record['application_name']=='音乐'
    assert record['response_us'] is None
    assert record['response_anchor_us']==1_030_000
    assert record['first_frame_us']==1_400_000
    assert record['complete_us']==1_600_000


def test_harmony_ui_frame_and_transaction_locate_process():
    window=dict(row=3,start_ms=1000,end_ms=1700,application_name='应用')
    facts=dict(thread_names={100:'sample.app',101:'RenderThread'},
        thread_process_ids={100:100,101:100},slices=[
            dict(thread_id=100,name='AbilityOnStart',start_us=1_050_000,end_us=1_080_000),
            dict(thread_id=100,name='H:OnVsyncEvent now:123',start_us=1_210_000,
                 end_us=1_260_000),
            dict(thread_id=101,name='MarshRSTransactionData',start_us=1_300_000,
                 end_us=1_320_000)])
    record,error=_discover_in_window(window,facts,'capture.sys')
    assert error is None
    assert record['thread_id']==100
    assert record['first_frame_us']==1_320_000


def test_excel_fallback_prefers_actual_focus_thread_not_binder_process_leader():
    window=dict(row=3,start_ms=1000,end_ms=1700,application_name='应用')
    facts=dict(thread_names={100:'Binder:100_1',101:'com.example.app',102:'RenderThread',
                              103:'com.android.launcher3'},
        thread_process_ids={100:100,101:100,102:100,103:200},slices=[
            dict(thread_id=100,name='activityResume',start_us=1_050_000,end_us=1_100_000),
            dict(thread_id=100,name='Choreographer#doFrame 2',start_us=1_110_000,end_us=1_120_000),
            dict(thread_id=101,name='MSG_WINDOW_FOCUS_CHANGED',start_us=1_200_000,end_us=1_220_000),
            dict(thread_id=102,name='eglSwapBuffers',start_us=1_300_000,end_us=1_320_000),
            dict(thread_id=103,name='MSG_WINDOW_FOCUS_CHANGED',start_us=1_190_000,end_us=1_195_000)])
    record,error=_discover_in_window(window,facts,'capture.sys')
    assert error is None
    assert record['thread_id']==101 and record['application_process_id']==100
    assert record['platform']=='aosp' and record['render_thread_ids']==[102]
    assert record['main_thread_evidence']['method']=='MSG_WINDOW_FOCUS_CHANGED'
    facts['slices']=[s for s in facts['slices'] if s['thread_id']!=101]
    record,error=_discover_in_window(window,facts,'capture.sys')
    assert record is None and error


def test_excel_startup_without_launcher_marker_still_analyzes(tmp_path):
    trace=tmp_path/'startup.ftrace'
    trace.write_text(''.join([
        _line(30,30,1.030000,'B','startActivityInner'),
        _line(42,42,1.100000,'B','bindApplication'),
        _line(42,42,1.150000,'E',''),
        _line(42,42,1.220000,'B','activityResume'),
        _line(42,42,1.240000,'E',''),
        _line(42,42,1.300000,'B','Choreographer#doFrame 1'),
        _line(42,42,1.350000,'E',''),
        _line(44,42,1.390000,'B','eglSwapBuffers'),
        _line(44,42,1.400000,'E',''),
        _line(42,42,1.600000,'B','contentDone'),
        _line(42,42,1.601000,'E',''),
    ]),encoding='utf-8')
    book=tmp_path/'startup.xlsx'
    _workbook(book,trace=trace.as_uri(),start=1000,end=1500)
    report=run_startup_workbook(book,tmp_path/'out',trace_workers=1)
    result=json.loads((report.parent/'result.json').read_text(encoding='utf-8'))
    assert result['windows'][0]['status']=='matched'
    assert result['startups'][0]['thread_id']==42
    assert '启动详情' in report.read_text(encoding='utf-8')


def test_startup_without_first_submission_keeps_application_analysis(tmp_path):
    trace=tmp_path/'startup.ftrace'
    trace.write_text(''.join([
        _line(42,42,1.100000,'B','bindApplication'),
        _line(42,42,1.150000,'E',''),
        _line(42,42,1.220000,'B','activityResume'),
        _line(42,42,1.240000,'E',''),
        _line(42,42,1.300000,'B','Choreographer#doFrame 1'),
        _line(42,42,1.350000,'E',''),
        _line(42,42,1.600000,'B','contentDone'),
        _line(42,42,1.601000,'E',''),
    ]),encoding='utf-8')
    book=tmp_path/'startup.xlsx'
    _workbook(book,trace=trace.as_uri(),start=1000,end=1500)
    report=run_startup_workbook(book,tmp_path/'out',trace_workers=1)
    result=json.loads((report.parent/'result.json').read_text(encoding='utf-8'))
    assert result['windows'][0]['status']=='matched'
    assert result['startups'][0]['thread_id']==42
    assert result['startups'][0]['first_frame_us'] is None
    assert '首帧未观测' in report.read_text(encoding='utf-8')


def test_binary_sys_startup_window_uses_trace_facts(tmp_path):
    format_text='''name: tracing_mark_write
ID: 43
format:
 field:unsigned short common_type; offset:0; size:2; signed:0;
 field:int common_pid; offset:4; size:4; signed:1;
 field:char buf[128]; offset:8; size:128; signed:1;
print fmt: ignored
'''.encode()
    rows=[]
    for stamp,tid,marker in [
        (1_050_000_000,100,'B|100|AbilityOnStart'),
        (1_080_000_000,100,'E'),
        (1_210_000_000,100,'B|100|H:OnVsyncEvent now:123'),
        (1_260_000_000,100,'E'),
        (1_300_000_000,101,'B|100|MarshRSTransactionData'),
        (1_320_000_000,101,'E'),
        (1_600_000_000,100,'B|100|contentDone'),
        (1_601_000_000,100,'E')]:
        data=bytearray(136)
        struct.pack_into('<H',data,0,43)
        struct.pack_into('<i',data,4,tid)
        data[8:8+len(marker)]=marker.encode()
        rows.append(EVENT_HEADER.pack(stamp-1_000_000_000,len(data))+bytes(data))
    payload=b''.join(rows)
    page=bytearray(PAGE_SIZE)
    PAGE_HEADER.pack_into(page,0,1_000_000_000,len(payload),0)
    page[PAGE_HEADER.size:PAGE_HEADER.size+len(payload)]=payload
    trace=tmp_path/'startup.sys'
    trace.write_bytes(FILE_HEADER.pack(0x1234,1,1,2)+b''.join(
        SEGMENT_HEADER.pack(kind,len(value))+value for kind,value in [
            (1,format_text),(2,b'100 sample.app\n101 RenderThread\n'),
            (3,b'100 100\n101 100\n'),(4,bytes(page))]))
    book=tmp_path/'startup.xlsx'
    _workbook(book,trace=trace.as_uri(),start=1000,end=1500)
    report=run_startup_workbook(book,tmp_path/'out',trace_workers=1)
    result=json.loads((report.parent/'result.json').read_text(encoding='utf-8'))
    assert result['windows'][0]['status']=='matched'
    assert result['startups'][0]['thread_id']==100
    assert result['startups'][0]['first_frame_us']==1_320_000
