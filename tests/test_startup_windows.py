import json

from perfsage.vnext.startup_windows import _match_launch, run_startup_workbook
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
    assert any('STARTUP_MILESTONES_UNAVAILABLE' in error['error'] for error in result['errors'])
    assert '候选绘帧' not in report.read_text(encoding='utf-8')


def test_window_matching_requires_all_milestones_inside_interval():
    launch = dict(start_us=1_000_000, response_us=1_050_000,
                  first_frame_us=1_400_000)
    assert _match_launch(dict(start_ms=1000, end_ms=1500), [launch]) == launch
    assert _match_launch(dict(start_ms=1000, end_ms=1300), [launch]) is None
