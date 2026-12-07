import pytest

from perfsage.workbench.frame_lock_evidence import collect_frame_lock_evidence


def test_explicit_radar_uses_original_detector_for_valid_marker(tmp_path):
    from perfsage import native_unit
    events=[(700,100,'print: B|100|Choreographer#doFrame 41'),(705,100,'print: E'),
            (1000,100,'print: B|100|Choreographer#doFrame 42'),
            (1001,100,'print: B|100|jank_event_sync: jank_frames=2'),(1002,100,'print: E'),
            (1092,200,'print: B|200|DrawFrames 42'),(1096,100,'print: E'),(1103,200,'print: E')]
    path=tmp_path/'radar.ftrace'
    path.write_text(''.join(f'{"RenderThread" if tid==200 else "app"}-{tid} (100) [000] .... '
                            f'{ms//1000}.{ms%1000:03d}000000: {payload}\n'
                            for ms,tid,payload in events),encoding='utf-8')
    request=dict(schema='native-summary-frame-scan-request/1',start_ns=0,end_ns=2**63-1,thread_id=0,
        source=dict(source_id='selected',side='target',path=str(path),format='text_ftrace',frame_platform='aosp'),
        configuration=dict(frame_platform='aosp',jank_detection=dict(mode='jank_event_sync',jank_frames_gt=0)),
        workbench_trace_overview='radar')
    result=native_unit.execute(request)
    assert result['radar']['matched_markers']==1
    assert result['radar_frames']==1 and 'callbacks' not in result


@pytest.mark.parametrize('platform,callback', [
    ('aosp', 'Choreographer#doFrame 4'), ('guest', 'Choreographer#doFrame 4'),
    ('harmony', 'H:ReceiveVsync name:WM_app dataCount: 24bytes now:4 vsyncId:4, fd:17'),
])
def test_measure_only_selected_callback_and_waiter(tmp_path, platform, callback):
    events = []

    def event(tid, timestamp, payload):
        events.append(f'fixture-{tid} (100) [000] .... 1.{timestamp:03d}000000: {payload}\n')

    def switch(timestamp, previous, following, state):
        event(previous, timestamp, f'sched_switch: prev_comm=task prev_pid={previous} prev_prio=120 '
              f'prev_state={state} ==> next_comm=task next_pid={following} next_prio=120')

    switch(1, 0, 100, 'R')
    event(100, 10, 'print: B|100|' + callback)
    event(100, 12, 'print: B|100|monitor contention with owner Worker (77) at A.hold() waiters=0 blocking from B.wait()')
    event(333, 13, 'print: B|100|Lock contention on OTHER lock (owner tid: 888)')
    switch(15, 100, 200, 'S')
    event(200, 18, 'sched_wakeup: comm=fixture pid=100 prio=120 target_cpu=0 success=1')
    switch(20, 200, 100, 'S')
    event(333, 21, 'print: E')
    event(100, 22, 'print: E')
    event(100, 24, 'print: B|100|Lock contention on InternTable lock (owner tid: 2324)')
    event(100, 25, 'print: E')
    event(100, 30, 'print: E')
    # Immediately adjacent marker at the right bound does not belong to the callback.
    event(100, 30, 'print: B|100|Lock contention on AFTER lock (owner tid: 999)')
    event(100, 32, 'print: E')
    switch(35, 100, 0, 'S')
    clip = tmp_path / 'selected.ftrace'
    clip.write_text(''.join(events), encoding='utf-8')
    frame = dict(vsync_id=4, thread_id=100, source_id='selected', side='target',
                 start_ns=1_010_000_000, end_ns=1_030_000_000)
    result = collect_frame_lock_evidence(clip, frame, platform)
    assert result['status'] == 'ready'
    assert result['callback']['name'] == callback
    first, second = result['waits']
    assert (first['owner_name'], first['owner_tid_raw'], first['owner_host_tid']) == ('Worker', '77', None)
    assert (first['blocked_ns'], first['blocked_intervals'][0]['wake_line']) == (3_000_000, 6)
    assert (first['wait_site'], first['holder_site']) == ('B.wait()', 'A.hold()')
    assert (second['owner_name'], second['owner_tid_raw'], second['blocked_ns']) == (None, '2324', 0)
    assert collect_frame_lock_evidence(clip, dict(frame, thread_id=333), platform)['status'] == 'insufficient'
    from perfsage import native_unit
    request=dict(schema='native-summary-frame-scan-request/1',start_ns=0,end_ns=2**63-1,thread_id=0,
        source=dict(source_id='selected',side='target',path=str(clip),format='text_ftrace'))
    overview=native_unit.execute(dict(request,configuration=dict(frame_platform='all'),workbench_trace_overview='auto'))
    assert overview['callback_count']==1 and overview['callbacks'][0]['callback']['name']==callback
    assert overview['callbacks'][0]['waits'][0]['blocked_ns']==3_000_000
    radar=native_unit.execute(dict(request,configuration=dict(frame_platform=platform,
        jank_detection=dict(mode='jank_event_sync')),workbench_trace_overview='radar'))
    assert 'callbacks' not in radar
    assert not radar['radar']['matched_markers'] and not radar['radar']['harmony_matched_markers']


def test_lock_marker_without_scheduler_coverage_preserves_unknown(tmp_path):
    clip = tmp_path / 'markers-only.ftrace'
    markers = ['B|100|Choreographer#doFrame 3', 'B|100|Lock contention on InternTable lock (owner tid: 2324)',
               'E', 'E']
    clip.write_text(''.join(f'app-100 (100) [000] .... 1.{i:03d}000000: print: {marker}\n'
                            for i, marker in enumerate(markers, 10)), encoding='utf-8')
    frame = dict(vsync_id=3, thread_id=100, source_id='s', side='target',
                 start_ns=1_010_000_000, end_ns=1_013_000_000)
    result = collect_frame_lock_evidence(clip, frame, 'aosp')
    assert result['status'] == 'ready'
    assert result['waits'][0]['owner_tid_raw'] == '2324'
    assert result['waits'][0]['blocked_ns'] is None
