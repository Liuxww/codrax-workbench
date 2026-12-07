"""The counted Android marker and the physical RenderThread close determine the original window."""
import pytest
from perfsage import native_unit


def request(tmp_path, draws, *, period=16, marker_ns=1_001_000_000, duplicate=False, marker_duration_ns=5_000):
    records = []
    def record(ns, tid, pid, comm, body):
        stamp = f'{ns//10**9}.{ns%10**9:09d}'
        records.append((ns, f'{comm}-{tid} ({pid}) [000] .... {stamp}: {body}\n'))
    def span(start, end, tid, pid, comm, name):
        record(start, tid, pid, comm, 'print: B|21|' + name)
        record(end, tid, pid, comm, 'print: E')
    record(700_000_000, 100, 100, 'com.example.app', 'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    span(850_000_000, 855_000_000, 100, 100, 'com.example.app', 'Choreographer#doFrame 41')
    span(1_000_000_000, 1_096_000_000, 100, 100, 'com.example.app','Choreographer#doFrame 42')
    span(marker_ns, marker_ns+marker_duration_ns, 100, 100, 'com.example.app','jank_event_sync: jank_frames=2')
    if duplicate:
        span(marker_ns+50_000, marker_ns+55_000, 100, 100, 'com.example.app','jank_event_sync: jank_frames=2')
    for tid,pid,comm,name,start,end in draws:
        span(start,end,tid,pid,comm,name)
    record(1_150_000_000, 100, 100, 'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120')
    path = tmp_path/'guest.ftrace'
    path.write_text(''.join(row for _,row in sorted(records,key=lambda x:x[0])),encoding='utf8')
    detector = dict(mode='jank_event_sync',jank_frames_gt=0,refresh_hz=60)
    if period is not None:
        detector['jank_frame_period_ms']=period
    return dict(schema='native-summary-frame-scan-request/1',
        source=dict(source_id='guest',path=str(path),format='text_ftrace',side='target',platform='guest',frame_platform='guest'),
        configuration=dict(frame_platform='guest',jank_detection=detector),thread_id=0,start_ns=700_000_000,end_ns=1_150_000_000,
        workbench_frame=dict(frame_id=42,tid=100,start_ns=1_000_000_000,end_ns=1_096_000_000))


@pytest.mark.parametrize('period',[None,16,8.333])
def test_counted_window_uses_fixed_marker_lookback_and_physical_draw(tmp_path, period):
    query=request(tmp_path,[(200,100,'RenderThread','DrawFrames 42',1_092_000_000,1_103_000_000)],
                  period=period)
    windows=native_unit.execute(query)
    assert windows['original']==dict(start_ns=967_800_000,end_ns=1_103_000_000,rule='jank_marker_lookback_to_render_end')
    assert windows['common']==dict(start_ns=855_000_000,end_ns=1_096_000_000,rule='previous_do_frame_end_to_do_frame_end')
    measured=native_unit.execute(dict(query,workbench_window=windows['original'],workbench_evidence_ref='fixture'))
    assert (measured['frame_analysis']['start_ns'],measured['frame_analysis']['end_ns'])==(967_800_000,1_103_000_000)


def test_counted_window_can_fit_inside_callback(tmp_path):
    query=request(tmp_path,[(200,100,'RenderThread','DrawFrame 42',1_070_000_000,1_090_000_000)],marker_ns=1_070_000_000)
    windows=native_unit.execute(query)
    assert windows['original']==dict(start_ns=1_036_800_000,end_ns=1_090_000_000,rule='jank_marker_lookback_to_render_end')


@pytest.mark.parametrize('draws,duplicate', [
    ([],False),
    ([(200,777,'RenderThread','DrawFrame 42',1_040_000_000,1_111_000_000)],False),
    ([(200,100,'VideoLayer','DrawFrames 42',1_040_000_000,1_111_000_000)],False),
    ([(200,100,'RenderThread','syncAndDrawFrame 42',1_040_000_000,1_111_000_000)],False),
    ([(200,100,'RenderThread','DrawFrame 43',1_040_000_000,1_111_000_000)],False),
    ([(200,100,'RenderThread','DrawFrame 42',1_040_000_000,1_042_000_000),
      (200,100,'RenderThread','DrawFrames 42',1_050_000_000,1_055_000_000)],False),
    ([(200,100,'RenderThread','DrawFrame 42',1_040_000_000,1_042_000_000)],True),
])
def test_missing_or_ambiguous_counter_endpoint_preserves_only_comparison_window(tmp_path,draws,duplicate):
    query=request(tmp_path,draws,duplicate=duplicate)
    windows=native_unit.execute(query)
    assert 'original' not in windows
    assert windows['common']['end_ns']==query['workbench_frame']['end_ns']

def test_zero_duration_positive_marker_is_a_physical_point(tmp_path):
    windows = native_unit.execute(request(tmp_path, [(200,100,'RenderThread','DrawFrames 42',1_092_000_000,1_103_000_000)], marker_duration_ns=0))
    assert windows['original']['start_ns'] == 967_800_000
