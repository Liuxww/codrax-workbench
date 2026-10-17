from perfsage.startup_auto import scan_startups




def _line(tid, process, second, tag, marker):
    return ('worker-%d (%d) [000] .... %.6f: tracing_mark_write: %s|%d|%s\n' %
            (tid,process,second,tag,process,marker))


def test_scans_launcher_click_to_app_buffer_with_nested_flow(tmp_path):
    trace=tmp_path/'startup.ftrace'
    trace.write_text(''.join([
        _line(20,20,1.000000,'B','publishMotionEvent(inputChannel=launcher, action=1)'),
        _line(30,30,1.050000,'B','startActivityInner'),
        _line(30,30,1.060000,'B','startProcess:com.example.app'),
        _line(42,42,1.100000,'B','bindApplication'),
        _line(42,42,1.200000,'B','activityStart'),
        _line(42,42,1.250000,'B','activityResume'),
        _line(44,42,1.400000,'C','QueuedBuffer - com.example.app/Main#0BLAST#0|1'),
    ]),encoding='utf-8')
    rows=scan_startups(trace)
    assert len(rows)==1
    row=rows[0]
    assert row['thread_id']==42 and row['application_name']=='com.example.app'
    assert row['start_us']==1_000_000 and row['first_frame_us']==1_400_000
    assert row['complete_us'] is None
    assert sum(item['duration_ms'] for item in row['android_flow'])==400
    assert all(item['group']=='启动过程' for item in row['android_flow'])
    assert row['response_us'] is None
    assert row['startup_request_us']==1_050_000


def test_does_not_infer_launch_without_launcher_up(tmp_path):
    trace=tmp_path/'startup.ftrace'
    trace.write_text(''.join([
        _line(30,30,1.050000,'B','startActivityInner'),
        _line(42,42,1.200000,'B','activityStart'),
        _line(42,42,1.250000,'B','activityResume'),
        _line(44,42,1.400000,'C','QueuedBuffer - com.example.app/Main#0BLAST#0|1'),
    ]),encoding='utf-8')
    assert scan_startups(trace)==[]


def test_missing_system_request_does_not_drop_launch(tmp_path):
    trace=tmp_path/'startup.ftrace'
    trace.write_text(''.join([
        _line(20,20,1.,'B','publishMotionEvent(inputChannel=launcher, action=1)'),
        _line(42,42,1.1,'B','bindApplication'),
        _line(42,42,1.2,'B','activityStart'),
        _line(42,42,1.25,'B','activityResume'),
        _line(44,42,1.4,'C','QueuedBuffer - com.example.app/Main#0BLAST#0|1')]),encoding='utf-8')
    row=scan_startups(trace)[0]
    assert row['response_us'] is None and row['startup_request_us'] is None


def test_launcher_owner_is_not_input_dispatcher_and_buffer_is_not_response(tmp_path):
    trace=tmp_path/'startup.ftrace'
    lines=[
        _line(21,20,1.,'B','publishMotionEvent(inputChannel=abc com.vendor.launcher/Home (server), action=1)'),
        _line(71,70,1.02,'C','QueuedBuffer - com.vendor.launcher/Home#1|1'),
        _line(42,42,1.1,'B','bindApplication'),
        _line(42,42,1.2,'B','activityStart'),
        _line(42,42,1.25,'B','activityResume'),
        _line(44,42,1.4,'C','QueuedBuffer - com.example.app/Main#0|1')]
    trace.write_text(''.join(lines),encoding='utf-8')
    row=scan_startups(trace)[0]
    assert row['desktop_click_thread_id']==21
    assert row['desktop_application_process_id']==70
    assert row['desktop_application_name']=='com.vendor.launcher'
    assert row['response_us'] is None
    lines.insert(2,_line(81,80,1.03,'C','QueuedBuffer - com.vendor.launcher/Home#2|1'))
    trace.write_text(''.join(lines),encoding='utf-8')
    assert 'desktop_application_process_id' not in scan_startups(trace)[0]
