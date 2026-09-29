from perfsage.vnext.engine import _configuration
from perfsage.vnext import window_analysis
from perfsage.vnext.window_analysis import _analyze_one_trace, _candidate_frames
import json
from test_sys_trace import write_sys


def _trace(tmp_path):
    path = tmp_path / 'two_frames.ftrace'
    path.write_text('\n'.join([
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 1',
        'app-main-123 ( 123) [000] .... 100.030000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.040000: print: B|123|Choreographer#doFrame 2',
        'app-main-123 ( 123) [000] .... 100.060000: print: E|123',
    ]) + '\n', encoding='utf-8')
    return path


def _row(path, start, end):
    return dict(row=2, local_trace=str(path), application_name='阅读器',
                start_us=start, end_us=end)


def test_fence_window_covers_partial_and_multiple_frames_without_counting_it_as_jank(tmp_path):
    path = _trace(tmp_path)
    config = _configuration(None)
    config['_workspace'] = str(tmp_path)
    rows = [_row(path, 100020000, 100050000), _row(path, 100011000, 100029000),
            _row(path, 100031000, 100039000)]
    result = _analyze_one_trace(path, rows, 'fence-gap', config, 'python')
    assert [item['frame_count'] for item in result] == [2, 1, 0]
    assert result[0]['application_attribution'] == 'unverified'
    assert result[0]['details'][0]['frame']['overlap_ns'] == 10_000_000
    assert 'doFrame' in result[2]['conclusion']


def test_startup_uses_same_trace_windows_without_jank_count(tmp_path):
    path = _trace(tmp_path)
    config = _configuration(None)
    config['_workspace'] = str(tmp_path)
    result = _analyze_one_trace(path, [_row(path, 100010000, 100060000)],
                                'startup', config, 'python')
    assert result[0]['status'] == 'analyzed'
    assert result[0]['frame_count'] == 2
    assert 'jank_count' not in result[0]


def test_window_command_pipeline_writes_report_without_exposing_trace_url(tmp_path, monkeypatch):
    path = _trace(tmp_path)
    monkeypatch.setattr(window_analysis, 'read_windows', lambda *_, **__: [
        dict(row=2, trace=str(path), application_name='阅读器',
             start_us=100020000, end_us=100050000)])
    output = tmp_path / 'report-output'
    report = window_analysis.run_window_workbook('internal.xlsx', output,
        kind='fence-gap', download_workers=2, trace_workers=1, backend='python')
    assert report.is_file()
    result = json.loads((output / 'result.json').read_text(encoding='utf-8'))
    assert result['windows'][0]['frame_count'] == 2
    assert result['windows'][0]['window']['application_name'] == '阅读器'
    assert 'codrax分析报告' in report.read_text(encoding='utf-8')


def test_binary_sys_uses_native_trace_reader_without_converter(tmp_path):
    path = write_sys(tmp_path / 'capture.sys')
    config = _configuration(None)
    config['_workspace'] = str(tmp_path)
    result = _analyze_one_trace(path, [_row(path, 1_000_000, 1_000_001)],
                                'fence-gap', config, 'python')
    assert result[0]['status'] == 'analyzed'
    assert result[0]['frame_count'] == 0
    assert not (tmp_path / 'converted-traces').exists()


def test_binary_sys_window_uses_physical_event_bounds_when_decoded_bounds_are_narrow(tmp_path,monkeypatch):
    path=write_sys(tmp_path/'capture.sys')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    original=window_analysis._parse_source
    def narrow_decoded_bounds(payload):
        source,raw,status=original(payload)
        raw['first_ns']=1_100_000_000;raw['last_ns']=1_200_000_000
        return source,raw,status
    monkeypatch.setattr(window_analysis,'_parse_source',narrow_decoded_bounds)
    result=_analyze_one_trace(path,[_row(path,1_000_000,1_000_001)],
                              'fence-gap',config,'python')
    assert result[0]['status']=='analyzed'


def test_outside_binary_sys_window_reports_both_clock_ranges(tmp_path,caplog):
    path=write_sys(tmp_path/'capture.sys')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    result=_analyze_one_trace(path,[_row(path,2_000_000,2_000_001)],
                              'fence-gap',config,'python')
    assert result[0]['status']=='outside_trace'
    assert result[0]['trace_bounds_us']==(1_000_000,1_000_000)
    assert 'input_us=2000000..2000001' in caplog.text
    assert 'trace_us=1000000..1000000' in caplog.text


def test_resynced_doframe_diagnostic_is_not_a_second_frame():
    raw = dict(thread_names={'10': 'main'}, functions={'10': [
        dict(name='Choreographer#doFrame 641508', start_ns=10, end_ns=100),
        dict(name='Choreographer#doFrame - resynced to 641518 in 20.3ms',
             start_ns=20, end_ns=90)]})
    frames, truncated = _candidate_frames(raw, 0, 110)
    assert not truncated
    assert [row['name'] for row in frames] == ['Choreographer#doFrame 641508']
