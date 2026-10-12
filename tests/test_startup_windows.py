import json
import struct

from perfsage.vnext.startup_windows import _discover_in_window, _match_launch, run_startup_workbook
from perfsage.sys_trace import FILE_HEADER, SEGMENT_HEADER, PAGE_HEADER, EVENT_HEADER, PAGE_SIZE
from test_vnext_window_inputs import _workbook


def _line(tid, process, second, tag, marker):
    return ('worker-%d (%d) [000] .... %.6f: tracing_mark_write: %s|%d|%s\n' %
            (tid, process, second, tag, process, marker))


def test_empty_startup_window_trace_is_successful_skip(tmp_path,monkeypatch):
    from perfsage.vnext import startup_windows
    from perfsage.vnext.engine import _configuration
    from perfsage.trace_validity import InvalidTraceError
    trace=tmp_path/'empty.sys';trace.write_bytes(b'placeholder')
    monkeypatch.setattr(startup_windows,'_prepare_source',lambda path,*args:
                        (path,None,[],[],InvalidTraceError('no events')))
    output=tmp_path/'out'
    startup_windows.run_startup_rows([dict(trace=str(trace),start_ms=1000,end_ms=2000,application_name='app')],
                                    output,analysis_config=_configuration(None),trace_workers=1)
    result=json.loads((output/'result.json').read_text(encoding='utf-8'))
    assert result['status']=='PASS' and result['invalid_traces']==1 and result['errors']==[]
    assert result['windows'][0]['status']=='skipped_invalid'


def test_first_draw_fallback_is_shared_by_excel_and_automatic_startup(tmp_path):
    from perfsage.startup_auto import run_startup_traces
    trace=tmp_path/'draw-only.ftrace'
    trace.write_text(''.join([
        _line(20,20,1.,'B','publishMotionEvent(inputChannel=com.android.launcher3/Home, action=1)'),
        _line(20,20,1.001,'E',''),
        _line(42,42,1.1,'B','bindApplication'),_line(42,42,1.11,'E',''),
        _line(42,42,1.2,'B','activityStart'),_line(42,42,1.21,'E',''),
        _line(42,42,1.25,'B','activityResume'),_line(42,42,1.26,'E',''),
        _line(42,42,1.3,'B','Choreographer#doFrame 123'),
        _line(42,42,1.31,'B','draw'),_line(42,42,1.35,'E',''),_line(42,42,1.36,'E',''),
        _line(42,42,1.5,'B','end'),_line(42,42,1.6,'E',''),
    ]),encoding='utf-8')
    book=tmp_path/'launch.xlsx';_workbook(book,trace=trace.as_uri(),start=1000,end=1500)
    report=run_startup_workbook(book,tmp_path/'window',trace_workers=1)
    auto=run_startup_traces([trace],tmp_path/'auto',workers=1,stop_at_first_frame=True)
    for result_path in (report.parent/'result.json',tmp_path/'auto'/'analysis.json'):
        row=json.loads(result_path.read_text(encoding='utf-8'))['startups'][0]
        assert row['first_frame_us']==1350000
        assert row['milestone_evidence']['first_frame']=='application_draw_completed_fallback'
        assert row['first_frame_evidence']['name']=='draw'
    automatic=json.loads((tmp_path/'auto'/'analysis.json').read_text(encoding='utf-8'))['startups'][0]
    assert automatic['complete_us']==automatic['first_frame_us']
    assert '首帧绘制完成' in report.read_text(encoding='utf-8')


def test_excel_fallback_retains_desktop_response_before_application_work(tmp_path):
    trace=tmp_path/'window-only.ftrace'
    trace.write_text(''.join([
        'com.android.launcher3-20 (20) [000] .... 1.000000: tracing_mark_write: B|20|launcherWork\n',
        'com.android.launcher3-20 (20) [000] .... 1.010000: tracing_mark_write: E|20|\n',
        _line(21,20,1.040,'B','eglSwapBuffers'),_line(21,20,1.050,'E',''),
        _line(42,42,1.100,'B','bindApplication'),_line(42,42,1.150,'E',''),
        _line(42,42,1.200,'B','activityResume'),_line(42,42,1.210,'E',''),
        _line(42,42,1.300,'B','Choreographer#doFrame 123'),
        _line(42,42,1.310,'B','draw'),_line(42,42,1.350,'E',''),_line(42,42,1.360,'E',''),
        _line(42,42,3.100,'B','tail'),_line(42,42,3.110,'E',''),
    ]),encoding='utf-8')
    book=tmp_path/'launch.xlsx';_workbook(book,trace=trace.as_uri(),start=1000,end=3100)
    report=run_startup_workbook(book,tmp_path/'out',trace_workers=1)
    row=json.loads((report.parent/'result.json').read_text(encoding='utf-8'))['startups'][0]
    assert row['start_us']==1000000
    assert row['response_us']==1050000
    assert row['first_frame_us']==1350000
    assert row['milestone_evidence']['first_frame']=='application_draw_completed_fallback'
    assert [p['duration_ms'] for p in row['trace_view']['phase_status']]==[50,300,1750]
    assert [p['label'] for p in row['trace_view']['overview_phases']]==['响应','首帧','完成']
    assert trace.is_file()
    assert not (report.parent/'trace_cache').exists()
    assert not (report.parent/'trace-downloads').exists()
    assert json.loads((report.parent/'result-retention.json').read_text())['status']=='completed'


def test_excel_focus_does_not_hide_first_draw_before_focus():
    from perfsage.startup_presentation import resolve_startup_presentation
    window=dict(row=2,start_ms=1000,end_ms=3100,application_name='音乐')
    facts=dict(end_us=3100000,thread_names={42:'app',44:'RenderThread'},
        thread_process_ids={42:40,44:40},slices=[
            dict(id='frame',thread_id=42,name='Choreographer#doFrame 123',start_us=1100000,end_us=1200000),
            dict(id='draw',thread_id=44,name='DrawFrame 123',start_us=1120000,end_us=1250000),
            dict(id='focus',thread_id=42,name='MSG_WINDOW_FOCUS_CHANGED',start_us=1300000,end_us=1310000)])
    row,error=_discover_in_window(window,facts,'capture.sys')
    assert error is None
    resolved=resolve_startup_presentation(row,facts)
    assert resolved['first_frame_us']==1250000
    assert resolved['first_frame_evidence']['event_id']=='draw'
    assert resolved['response_us'] is None  # Never fabricate a desktop frame.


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


def test_aosp_excel_uses_three_phases_official_flow_and_interactive_report(tmp_path):
    trace=tmp_path/'three-phases.ftrace'
    trace.write_text(''.join([
        _line(20,20,1.,'B','publishMotionEvent(inputChannel=com.android.launcher3/Home, action=1)'),
        _line(20,20,1.001,'E',''),
        _line(30,30,1.030,'B','startActivityInner'),_line(30,30,1.031,'E',''),
        _line(67,66,1.040,'B','eglSwapBuffers'),_line(67,66,1.050,'E',''),
        _line(67,66,1.050,'C','QueuedBuffer - com.android.launcher3/Home#0|1'),
        'idle-0 (0) [000] .... 1.100000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=42 next_prio=120\n',
        _line(42,42,1.100,'B','bindApplication'),
        _line(42,42,1.110,'B','postAndWait'),
        'app-42 (42) [000] .... 1.110000: sched_switch: prev_comm=app prev_pid=42 prev_prio=120 prev_state=S ==> next_comm=worker next_pid=77 next_prio=120\n',
        _line(77,77,1.110,'B','decodeImage'),_line(77,77,1.140,'E',''),
        'worker-77 (77) [000] .... 1.140000: sched_waking: comm=app pid=42 prio=120 target_cpu=0\n',
        'worker-77 (77) [000] .... 1.140000: sched_switch: prev_comm=worker prev_pid=77 prev_prio=120 prev_state=S ==> next_comm=app next_pid=42 next_prio=120\n',
        _line(42,42,1.140,'E',''),_line(42,42,1.150,'E',''),
        'app-42 (42) [000] .... 1.150000: sched_switch: prev_comm=app prev_pid=42 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',
        _line(42,42,1.200,'B','activityStart'),_line(42,42,1.230,'E',''),
        _line(42,42,1.250,'B','activityResume'),_line(42,42,1.260,'E',''),
        _line(42,42,1.300,'B','Choreographer#doFrame 1'),
        _line(42,42,1.301,'B','performTraversals'),_line(42,42,1.350,'E',''),
        _line(42,42,1.351,'E',''),
        _line(44,42,1.380,'B','DrawFrames 1'),
        _line(44,42,1.390,'B','eglSwapBuffers'),_line(44,42,1.400,'E',''),
        _line(44,42,1.400,'C','QueuedBuffer - com.example.app/Main#0|1'),
        _line(44,42,1.405,'E',''),
        _line(42,42,1.450,'B','contentDone'),_line(42,42,1.600,'E',''),
    ]),encoding='utf-8')
    book=tmp_path/'launch.xlsx';_workbook(book,trace=trace.as_uri(),start=1000,end=1500)
    report=run_startup_workbook(book,tmp_path/'out',trace_workers=1)
    result=json.loads((report.parent/'result.json').read_text(encoding='utf-8'))
    row=result['startups'][0]
    assert [p['label'] for p in row['trace_view']['phase_status']]==['响应','首帧','完成']
    assert [p['duration_ms'] for p in row['trace_view']['phase_status']]==[50,350,100]
    assert row['response_evidence']['process_id']==66
    assert row['response_evidence']['thread_id']==67
    html=report.read_text(encoding='utf-8')
    assert all(label in html for label in ('Application 初始化','Activity 创建与初始化','UI 初始化与首次绘制'))
    assert 'data-startup-stage=' in html and 'data-startup-stage-picker' in html
    assert 'data-startup-problem-start' in html and 'const selectStage=' in html
    causes=row['startup_causes']
    assert any(c['title']=='postAndWait被worker阻塞，decodeImage高负载' for c in causes)
    assert 'postAndWait被worker阻塞，decodeImage高负载' in html
    assert not any(c['title']=='postAndWait等待' for c in causes)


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
    config=tmp_path/'reference-reader.json'
    config.write_text(json.dumps({'trace_streamer':{'enabled':False}}),encoding='utf-8')
    report=run_startup_workbook(book,tmp_path/'out',trace_workers=1,config_path=config)
    result=json.loads((report.parent/'result.json').read_text(encoding='utf-8'))
    assert result['windows'][0]['status']=='matched'
    assert result['startups'][0]['thread_id']==100
    assert result['startups'][0]['first_frame_us']==1_320_000
