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


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('last_end', [1_055_000_000, 1_103_000_000])
def test_serial_draws_on_one_render_thread_close_at_last_end(tmp_path, platform, last_end):
    query=request(tmp_path, [
        (200,100,'RenderThread','DrawFrames 42',1_040_000_000,1_042_000_000),
        (200,100,'RenderThread','DrawFrames 42',1_050_000_000,last_end),
        (200,100,'RenderThread','DrawFrames 43',1_110_000_000,1_120_000_000),
    ])
    query['source'].update(platform=platform, frame_platform=platform)
    query['configuration']['frame_platform']=platform
    windows=native_unit.execute(query)
    assert windows['original']==dict(start_ns=967_800_000,end_ns=last_end,rule='jank_marker_lookback_to_render_end')
    assert windows['common']['end_ns']==query['workbench_frame']['end_ns']


@pytest.mark.parametrize('draws', [
    [],
    [(200,777,'RenderThread','DrawFrame 42',1_040_000_000,1_111_000_000)],
    [(200,100,'VideoLayer','DrawFrames 42',1_040_000_000,1_111_000_000)],
    [(200,100,'RenderThread','syncAndDrawFrame 42',1_040_000_000,1_111_000_000)],
    [(200,100,'RenderThread','DrawFrame 43',1_040_000_000,1_111_000_000)],
])
def test_no_matching_draw_retains_main_analysis(tmp_path,draws):
    query=request(tmp_path,draws)
    window=native_unit.execute(query)['original']
    assert window==dict(start_ns=967_800_000,end_ns=1_096_000_000,rule='jank_marker_lookback_to_do_frame_end')
    result=native_unit.execute(dict(query,workbench_window=window,workbench_evidence_ref='fixture'))
    assert result['frame_analysis']['end_ns']==window['end_ns']
    assert len(result['frame_analysis']['participants'])==1


@pytest.mark.parametrize('draws,duplicate', [
    ([(200,100,'RenderThread','DrawFrame 42',1_040_000_000,1_060_000_000),
      (200,100,'RenderThread','DrawFrames 42',1_050_000_000,1_055_000_000)],False),
    ([(200,100,'RenderThread','DrawFrames 42',1_040_000_000,1_042_000_000),
      (201,100,'RenderThread','DrawFrames 42',1_050_000_000,1_055_000_000)],False),
    ([(200,100,'RenderThread','DrawFrame 42',1_040_000_000,1_042_000_000)],True),
])
def test_ambiguous_counter_endpoint_preserves_only_comparison_window(tmp_path,draws,duplicate):
    query=request(tmp_path,draws,duplicate=duplicate)
    windows=native_unit.execute(query)
    assert 'original' not in windows
    assert windows['common']['end_ns']==query['workbench_frame']['end_ns']

def test_zero_duration_positive_marker_is_a_physical_point(tmp_path):
    windows = native_unit.execute(request(tmp_path, [(200,100,'RenderThread','DrawFrames 42',1_092_000_000,1_103_000_000)], marker_duration_ns=0))
    assert windows['original']['start_ns'] == 967_800_000


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('post_wait', [True, False])
def test_splash_and_content_draws_are_both_measured_without_gap(tmp_path,platform,post_wait):
    from test_native_frame_report_parity import execute, joint_trace
    from test_native_parallel_1_sources_scopes import _source

    path=joint_trace(tmp_path/'two-vri.ftrace',post_wait=post_wait)
    trace=path.read_text(encoding='utf8').replace('com.example.app','main')
    trace=trace.replace('1.013000000: print: B|100|shader_compile',
        '1.013000000: print: B|100|draw-VRI[Splash]\n'
        'RenderThread-101 (100) [000] .... 1.034000000: print: E\n'
        'RenderThread-101 (100) [000] .... 1.035000000: print: E\n'
        'RenderThread-101 (100) [000] .... 1.036000000: print: B|100|unrelatedGap\n'
        'RenderThread-101 (100) [000] .... 1.054000000: print: E\n'
        'RenderThread-101 (100) [000] .... 1.055000000: print: B|100|DrawFrames 42\n'
        'RenderThread-101 (100) [000] .... 1.056000000: print: B|100|draw-VRI[Content]')
    trace=trace.replace('1.100000000: print: E',
        '1.097000000: print: B|100|jank_event_sync: jank_frames=7\n'
        'main-100 (100) [000] .... 1.098000000: print: E\n'
        'main-100 (100) [000] .... 1.100000000: print: E')
    path.write_text(trace,encoding='utf8')
    analysis=execute(tmp_path,[_source('two-vri',path,platform='all')],platform,'jank_event_sync')
    finding,=analysis['findings']
    assert finding['count']==1 and finding['end_ns']==1_085_000_000
    responsibility=finding['result']['frame_responsibility']
    assert responsibility['render_observed_ns']==53_000_000
    assert responsibility['delegated_sleep_ns']==(53_000_000 if post_wait else 0)
    component,=finding['result']['frame_components']
    functions={row['name']:row['exclusive_running_ns'] for row in component['finding']['functions']}
    assert functions['draw-VRI[Splash]']==21_000_000
    assert functions['draw-VRI[Content]']==24_000_000
    assert 'unrelatedGap' not in functions
