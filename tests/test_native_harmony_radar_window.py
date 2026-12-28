"""OH radar severity windows through the production native ABI."""
import hashlib
from pathlib import Path
import re

import pytest

from perfsage import native_unit
from test_native_radar_threshold import request


def radar_request(tmp_path, durations=(150,), frame_ms=5, trace_start_ms=700,
                  format='text_ftrace', frame_name=None, neighbour=False, blocked=False,
                  filter_types=None):
    data = request(tmp_path, 'harmony', durations[0])
    path = Path(data['input_assets'][0]['path'])
    lines = []
    def event(ms, body, tid=100):
        name = 'controlled' if tid == 100 else 'worker'
        lines.append(f'{name}-{tid} ({tid}) [000] .... {ms/1000:.9f}: {body}\n')
    event(trace_start_ms, 'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=controlled next_pid=100 next_prio=120')
    if trace_start_ms < 860:
        if neighbour:
            event(857, 'tracing_mark_write: B|100|H:ReceiveVsync name:WM_100 now:857000000 vsyncId:42')
            event(859, 'tracing_mark_write: E|100')
        event(860, 'tracing_mark_write: B|100|work_before_receive')
        if blocked:
            event(875, 'sched_switch: prev_comm=controlled prev_pid=100 prev_prio=120 prev_state=D ==> next_comm=idle next_pid=0 next_prio=120')
            event(975, 'sched_wakeup: comm=controlled pid=100 prio=120 target_cpu=0 success=1', tid=200)
            event(975, 'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=controlled next_pid=100 next_prio=120')
        event(980, 'tracing_mark_write: E|100')
    event(1000, 'tracing_mark_write: B|100|'+(frame_name or 'H:ReceiveVsync name:WM_100 now:1000000000 vsyncId:42'))
    for i, duration in enumerate(durations):
        filter_type = 0 if filter_types is None else filter_types[i]
        event(1001+i, f'tracing_mark_write: B|100|H:JANK_FRAME_UNFILTERED: skipppedFrameTime={duration}(ms), filterType={filter_type}, timestamp=1001000000(ns)')
        event(1001.1+i, 'tracing_mark_write: E|100')
    event(1000+frame_ms, 'tracing_mark_write: E|100')
    event(1010+frame_ms, 'sched_switch: prev_comm=controlled prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
    if format == 'openharmony_sys':
        from test_sys_native_facts import capture
        events = []
        for line in lines:
            tid, stamp, kind, body = re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'tracing_mark_write' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            events.append((round(float(stamp)*1e9), 'print' if kind == 'tracing_mark_write' else kind, int(tid), fields))
        path = capture(tmp_path/'radar.sys', events, names={100: 'controlled', 200: 'worker'}, processes={100: 100, 200: 200})
    else:
        path.write_text(''.join(lines), encoding='utf8')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    for source in (data['input_assets'][0], data['manifest']['sources'][0]):
        source.update(sha256=digest, path=str(path), format=format)
    return data


@pytest.mark.parametrize('filter_type', [0, 1024, 2048, 4096])
@pytest.mark.parametrize('duration', [100, 100.001])
def test_ui_stall_filter_types_keep_strict_time_threshold(tmp_path, filter_type, duration):
    data = radar_request(tmp_path, (duration,), filter_types=(filter_type,))
    data['manifest']['config']['frame_platform'] = 'auto'
    metrics = native_unit.execute(data)['analysis']['metrics']
    if duration == 100:
        assert metrics == []
    else:
        metric, = metrics
        assert metric['scope']['filter_type'] == filter_type


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
def test_ui_stall_counts_one_frame_and_reports_longest_accepted_event(tmp_path, format):
    from perfsage.vnext.frame_card_records import prepare

    data = radar_request(tmp_path, (125, 160, 145, 200, 220), frame_ms=10, format=format,
                         filter_types=(0, 2048, 4096, 3072, 1))
    metric, = native_unit.execute(data)['analysis']['metrics']
    scope = metric['scope']
    assert [event['filter_type'] for event in scope['radar_events']] == [0, 2048, 4096]
    assert (scope['filter_type'], scope['skipped_frame_time_ms']) == (2048, 160)
    assert scope['analysis_end_ns'] - scope['analysis_start_ns'] == 160_000_000
    hit, = scope['harmony_radar_hits']
    assert (hit['kind'], hit['count'], hit['filter_type']) == ('ui_stall', 1, 2048)
    data.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    published, = prepare(native_unit.execute(data), data['manifest'])['analysis']['findings']
    assert published['frame_card']['target']['harmony_radar_hits'] == [hit]


@pytest.mark.parametrize('durations,frame_ms,expected_start', [
    ((150,), 5, 855_000_000),
    ((125, 150), 5, 855_000_000),
    ((150, 125), 5, 855_000_000),
    ((150.125,), 5, 854_875_000),
    ((150,), 200, 1_000_000_000),
])
@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
def test_radar_window_includes_delay_and_actual_callback(tmp_path, durations, frame_ms, expected_start, format):
    result = native_unit.execute(radar_request(tmp_path, durations, frame_ms, format=format))
    metric, = result['analysis']['metrics']
    # The shared SYS fixture encodes event offsets relative to a 1s page base.
    offset = 1_000_000_000 if format == 'openharmony_sys' else 0
    expected_start += offset
    end = (1000+frame_ms)*1_000_000+offset
    assert metric['duration_ns'] == end-expected_start
    finding, = result['analysis']['findings']
    assert (finding['start_ns'], finding['end_ns']) == (expected_start, end)
    assert finding['count'] == 1
    assert metric['scope']['skipped_frame_time_ms'] == max(durations)
    assert metric['scope']['receive_vsync_start_ns'] == 1_000_000_000+offset
    assert metric['scope']['receive_vsync_end_ns'] == end
    assert len(metric['scope']['radar_events']) == len(durations)
    from perfsage.vnext.frame_card_records import prepare
    data = radar_request(tmp_path, durations, frame_ms, format=format)
    data.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    report_result = prepare(native_unit.execute(data), data['manifest'])
    published, = report_result['analysis']['findings']
    assert (published['start_ns'], published['end_ns']) == (expected_start, end)
    card = published['frame_card']
    assert card['target']['frame_duration_ms'] == (end-expected_start)/1_000_000
    links = card['trace_evidence']['target']['frame_links']
    assert any(link['start_ns'] == 1_000_000_000+offset and link['end_ns'] == end
               and link['frame_identity'] == 42 for link in links)
    if frame_ms == 5:
        assert 'work_before_receive' in str(card)


def test_radar_window_keeps_requested_bounds_when_trace_starts_late(tmp_path):
    result = native_unit.execute(radar_request(tmp_path, trace_start_ms=990))
    finding, = result['analysis']['findings']
    assert (finding['start_ns'], finding['end_ns']) == (855_000_000, 1_005_000_000)
    assert finding['count'] == 1
    assert finding['unknown_ns'] >= 135_000_000


@pytest.mark.parametrize('trace_format,offset', [('text_ftrace', 0), ('openharmony_sys', 1_000_000_000)])
def test_workbench_handoff_resolves_original_harmony_window(tmp_path, trace_format, offset):
    data = radar_request(tmp_path, format=trace_format)
    request = dict(schema='native-summary-frame-scan-request/1', source=data['input_assets'][0],
        configuration=data['manifest']['config'], thread_id=0, start_ns=700_000_000+offset,
        end_ns=1_016_000_000+offset, workbench_frame=dict(frame_id=42, tid=100,
            start_ns=1_000_000_000+offset, end_ns=1_005_000_000+offset))
    windows = native_unit.execute(request)
    assert windows['original'] == dict(start_ns=855_000_000+offset, end_ns=1_005_000_000+offset,
        rule='skipped_time_or_actual_start_to_receive_end')
    assert 'common' not in windows
    result = native_unit.execute(dict(request, workbench_window=windows['original'],
        workbench_functions=['work_before_receive'], workbench_evidence_ref='harmony-wide-window'))
    assert result['main_unknown_ns'] == 0
    assert result['main_states_ns']['running'] == 150_000_000
    measured = result['function_measurements']['work_before_receive']
    assert (measured['exclusive_running_ns'], measured['inclusive_wall_ns'], measured['calls']) == (120_000_000, 120_000_000, 1)


@pytest.mark.parametrize('frame_name', [None, 'H:ReceiveVsync 42'])
def test_expanded_window_keeps_only_own_callback_link(tmp_path, frame_name):
    result = native_unit.execute(radar_request(tmp_path, frame_name=frame_name, neighbour=True))
    finding, = result['analysis']['findings']
    links = finding['frame_trace_window']['frame_links']
    assert len(links) == 1
    assert (links[0]['start_ns'], links[0]['end_ns']) == (1_000_000_000, 1_005_000_000)
    assert links[0]['frame_identity'] == (42 if frame_name is None else -1)


def test_unrepresentable_delay_is_diagnosed_instead_of_saturated(tmp_path):
    result = native_unit.execute(radar_request(tmp_path, durations=(100000000000000000000,)))
    assert result['analysis']['metrics'] == []
    assert result['diagnostics']['scope_plan']['jank_detection']['sources'][0]['harmony_invalid_fields'] == 1


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
def test_blocking_before_callback_enters_actual_root_query(tmp_path, format):
    result = native_unit.execute(radar_request(tmp_path, format=format, blocked=True))
    finding, = result['analysis']['findings']
    assert finding['states_ns']['d'] == 100_000_000
    assert finding['result']['states_ns']['d'] == 100_000_000
    assert 'work_before_receive' in str(finding)
