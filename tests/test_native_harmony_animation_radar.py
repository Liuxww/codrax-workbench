"""Whole-Trace radar through the production C++ detector and frame projection."""
import hashlib
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from test_native_radar_threshold import request


def capture(tmp_path, *, explicit=True, ui_ms=60, rs_ms=55, ui_length=48, rs_length=45,
            stall=101, ui_stall=False, duplicate=False, platform='harmony', report=False,
            app_async=True, application=None, rs_window=True, second_scene=False,
            windowed=False, ui_frames=None, rs_wait=None, render_id=70, with_frequency=False, draws=()):
    data = request(tmp_path, 'harmony', 0, threshold=999)
    data['manifest']['config']['frame_platform'] = platform
    if windowed:
        data['manifest']['config']['frame_fact_window_ms'] = data['frame_fact_window_ms'] = 500
    if application:
        data['manifest']['config']['application_name'] = application
    lines = []
    if with_frequency:
        for ms in (980, 1190):
            lines.append((ms, f'idle-0 (0) [000] .... {ms/1000:.9f}: cpu_frequency: state=2000000 cpu_id=0\n'))
    def mark(ms, tid, body):
        name = {100: 'com.example.app', 200: 'render_service', 201: 'RSUniRenderThre'}[tid]
        pid = 200 if tid == 201 else tid
        lines.append((ms, f'{name}-{tid} ({pid}) [000] .... {ms/1000:.9f}: tracing_mark_write: {body}\n'))
    def span(start, end, tid, name):
        pid = 200 if tid == 201 else tid
        mark(start, tid, f'B|{pid}|H:{name}|M0538')
        mark(end, tid, f'E|{pid}')
    scene = 'APP_LIST_FLING'
    kind = 'EXPLICIT_ANIMATOR' if explicit else 'IMPLICIT_ANIMATOR'
    desc = f'{scene}, com.example.app, pages/Home, 5000, {kind}, uid123'
    if app_async:
        mark(1000, 100, f'S|100|H:{scene}|0|I39')
        mark(1154, 100, f'F|100|H:{scene}|0|I39')
    else:
        span(1000, 1001, 100, f'Animation start and current sceneId={scene}')
        span(1148, 1149, 100, f'Animation end and current sceneId={scene}')
    if rs_window:
        mark(1001, 201, f'S|200|H:{desc}|1230|M0538')
        mark(1155, 201, f'F|200|H:{desc}|1230|M0538')
    if ui_frames is None:
        ui_frames = [(900, 89, 1), (1010, 11, 2), (1050, ui_length, 3), (1110, 32, 4), (1200, 90, 5)]
    for start, duration, vsync in ui_frames:
        span(start, start+duration, 100, f'ReceiveVsync name:WM_100 now:{start*1000000} vsyncId:{vsync}')
    if ui_stall:
        span(1060, 1061, 100, 'JANK_FRAME_UNFILTERED: skipppedFrameTime=120(ms), filterType=0')
    span(1040, 1059 if rs_wait else 1045, 200, 'ReceiveVsync name:rs now:1040000000 vsyncId:70')
    if rs_wait:
        span(1042, 1054, 200, rs_wait)
        lines.append((1055, 'RSUniRenderThre-201 (200) [000] .... 1.055000000: sched_wakeup: '
                            'comm=render_service pid=200 prio=120 success=1 target_cpu=0\n'))
        for ms, prev, pid, nxt, nid in [
            (1039, 'idle', 0, 'render_service', 200),
            (1044, 'render_service', 200, 'idle', 0),
            (1046, 'idle', 0, 'RSUniRenderThre', 201),
            (1056, 'RSUniRenderThre', 201, 'render_service', 200),
            (1086, 'render_service', 200, 'idle', 0),
        ]:
            lines.append((ms, f'{prev}-{pid} ({200 if pid else 0}) [000] .... {ms/1000:.9f}: '
                          f'sched_switch: prev_comm={prev} prev_pid={pid} prev_prio=120 prev_state=S '
                          f'==> next_comm={nxt} next_pid={nid} next_prio=120\n'))
    span(1046, 1040+rs_length, 201, 'RenderFrame')
    span(1047, 1048, 201, f'Render vsyncId:{render_id}')
    for start,end,name in draws:
        span(start,end,201,'RSSurfaceRenderNodeDrawable::OnDraw'+name)
    # The next main-thread callback can start before the prior RT reports.
    span(1060, 1070, 200, 'ReceiveVsync name:rs now:1060000000 vsyncId:71')
    marker = f'RSJankStats::SetRSJankStats missedVsync 6 frameTime {stall}'
    if render_id != 70:
        span(1057, 1058, 200, marker)
    else:
        span(1065, 1066, 201, marker)
    span(1150, 1151, 100, f'INTERACTION_APP_JANK: sceneId ={scene}, startTime=5000(ms),maxFrameTime={ui_ms}(ms), pageName=Home')
    span(1152, 1153, 100, f'EVENT_REPORT_JANK_RS sceneId = {scene}, uniqueId = 123')
    summary = f'RSJankStats::ReportEventJankFrame maxFrameTime is {rs_ms}ms, maxFrameRefreshRate is 90fps: {desc}'
    span(1156, 1157, 201, summary)
    if duplicate:
        span(1158, 1159, 201, summary)
    if second_scene:
        other = desc.replace(scene, 'LAUNCHER_SPRINGBACK_SCROLL')
        mark(1002, 201, f'S|200|H:{other}|1231|M0538')
        mark(1154, 201, f'F|200|H:{other}|1231|M0538')
        span(1160, 1161, 201, summary.replace(desc, other))
    trace = ''.join(line for _, line in sorted(lines)).encode()
    Path(data['input_assets'][0]['path']).write_bytes(trace)
    data['manifest']['sources'][0]['sha256'] = data['input_assets'][0]['sha256'] = hashlib.sha256(trace).hexdigest()
    if report:
        data.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
        return prepare(native_unit.execute(data), data['manifest'])['analysis']
    return native_unit.execute(data)['analysis']


@pytest.mark.parametrize('stall,rs_ms', [(101, 33), (100, 55), (101, 55)])
@pytest.mark.parametrize('wait,delegated', [('RSDrawFrame::PostAndWait', 8), ('postAndWait', 8),
                                            ('PostAndWait, parallel type 0', 8),
                                            ('OtherPostAndWait', 0)])
def test_rs_joint_work(tmp_path, stall, rs_ms, wait, delegated):
    result = capture(tmp_path, ui_ms=33, rs_wait=wait, stall=stall, rs_ms=rs_ms)
    finding, = result['findings']
    frame = finding['frame_analysis']
    assert finding['joint_frame_scope']['render_thread_id'] == 201
    parts = {p['thread_id']: p['states_ns'] for p in frame['participants']}
    assert set(parts) == {200, 201}
    assert parts[201]['running'] == 10_000_000
    assert finding['frame_display_states_ns']['sleep'] == 11_000_000
    assert parts[200]['runnable'] == 1_000_000
    assert frame['delegated_main_sleep_ns'] == delegated * 1_000_000
    assert parts[200]['sleep'] == (11 - delegated) * 1_000_000
    assert frame['work_states_ns']['running'] == parts[200]['running'] + parts[201]['running']


def test_rs_wrong_vsync_keeps_main_only(tmp_path):
    result = capture(tmp_path, ui_ms=33, rs_wait='PostAndWait', render_id=72, rs_length=45)
    finding, = result['findings']
    assert not finding.get('frame_analysis')
    assert finding['states_ns']['sleep'] == 11_000_000


@pytest.mark.parametrize('windowed', [False, True])
def test_rs_report_uses_each_sides_render_cycle(tmp_path, monkeypatch, windowed):
    import test_native_cleanup_matching_sync as matching

    capture(tmp_path, rs_wait='PostAndWait', ui_ms=33, rs_ms=33)
    trace = (tmp_path / 'controlled.ftrace').read_bytes()

    def write_trace(path, side, *args, **kwargs):
        path.parent.mkdir(parents=True, exist_ok=True)
        data = trace
        if side == 'baseline':
            data = (data.replace(b'frameTime 101', b'frameTime 90')
                    .replace(b'vsyncId:70', b'vsyncId:80')
                    .replace(b'1.054000000', b'1.051000000'))
        path.write_bytes(data)

    monkeypatch.setattr(matching, 'write_trace', write_trace)
    result = matching.execute(tmp_path, 'target', 'baseline', mode='jank_event_sync',
                              frame_cards=True, selected_platform='harmony',
                              application_name='render_service', windowed=windowed)
    manifest = dict(run_id=result['receipt']['run_id'], config=result['receipt']['configuration'],
                    sources=result['analysis']['sources'])
    rows = prepare(result, manifest)['analysis']['findings']
    page, = [row['frame_card'] for row in rows if row['side'] == 'target']
    assert page['baseline']['frame_status'] == 'normal'
    for side, delegated in [('target', 8), ('baseline', 5)]:
        assert page[side]['frame_analysis']['delegated_main_sleep_ns'] == delegated * 1_000_000
        assert [p['thread_id'] for p in page[side]['scheduler_threads']] == [200, 201]


@pytest.mark.parametrize('platform', ['auto', 'harmony'])
@pytest.mark.parametrize('windowed', [False, True])
def test_harmony_all_hits_keep_callback_identity_and_independent_sides(tmp_path, platform, windowed):
    result = capture(tmp_path, platform=platform, duplicate=True, ui_stall=True, windowed=windowed)
    ui, rs = sorted(result['metrics'], key=lambda r: r['locations'][0]['thread_id'])
    assert [ui['count'], rs['count']] == [1, 1]
    assert len(result['findings']) == 2
    for row, vsync, actual, kinds in [(ui, 3, 48, {'ui_animation': 60, 'ui_stall': 120}),
                                      (rs, 70, 45, {'rs_animation': 55, 'rs_stall': 101})]:
        scope = row['scope']
        assert scope['vsync_id'] == vsync
        assert scope['actual_frame_ns'] == actual*1_000_000
        hits = scope['harmony_radar_hits']
        assert len(hits) == len(kinds)
        assert {hit['kind']: hit['reported_ms'] for hit in hits} == kinds


@pytest.mark.parametrize('config,expected', [
    ({'explicit': False}, {'rs_animation': 55}),
    ({'ui_ms': 33, 'rs_ms': 33}, {}),
    ({'ui_length': 33, 'rs_length': 33}, {}),
    ({'ui_ms': 34, 'rs_length': 33}, {'ui_animation': 34}),
    ({'ui_length': 33, 'rs_ms': 34}, {'rs_animation': 34}),
    ({'app_async': False, 'rs_window': False}, {'ui_animation': 60}),
    ({'application': 'com.example.app'}, {'ui_animation': 60, 'rs_animation': 55}),
    ({'platform': 'guest'}, {}),
    ({'platform': 'aosp'}, {}),
])
def test_harmony_fixed_dual_thresholds_and_platforms(tmp_path, config, expected):
    result = capture(tmp_path, stall=100, **config)
    assert len(result['metrics']) == len(expected)
    for row in result['metrics']:
        hit, = row['scope']['harmony_radar_hits']
        assert row['duration_ns'] == expected[hit['kind']]*1_000_000
        assert hit['unique_id'] == 123


def test_ui_animation_uses_half_open_start_and_earliest_longest_frame(tmp_path):
    result = capture(tmp_path, stall=100, rs_ms=33,
                     ui_frames=[(1000, 48, 1), (1050, 48, 2), (1154, 80, 3)])
    metric, = result['metrics']
    assert metric['scope']['vsync_id'] == 1


def test_harmony_frame_card_keeps_both_clocks(tmp_path):
    result = capture(tmp_path, stall=100, report=True)
    assert len(result['findings']) == 2
    for row in result['findings']:
        target = row['frame_card']['target']
        assert target['harmony_radar_hits'] == row['scope']['harmony_radar_hits']
        assert target['actual_frame_ns'] == row['scope']['actual_frame_ns']
        if row['thread_id'] == 200:
            assert {p['thread_id'] for p in target['frame_analysis']['participants']} == {200, 201}
            assert target['frame_analysis']['delegated_main_sleep_ns'] == 0
        else:
            assert not target.get('frame_analysis')


@pytest.mark.parametrize('windowed', [False, True])
def test_card_animation_coverage_is_independent_of_radar_hits(tmp_path, windowed):
    result = capture(tmp_path, explicit=False, ui_stall=True, rs_ms=25,
                     second_scene=True, report=True, windowed=windowed)
    ui, rs = sorted(result['findings'], key=lambda r: r['thread_id'])
    assert [h['kind'] for h in ui['scope']['harmony_radar_hits']] == ['ui_stall']
    assert [h['kind'] for h in rs['scope']['harmony_radar_hits']] == ['rs_stall']
    app, = ui['frame_card']['target']['animation_coverage']
    assert (app['scene_id'], app['owner'], app['animator_type']) == (
        'APP_LIST_FLING', 'ui', 'IMPLICIT_ANIMATOR')
    assert (app['start_ns'], app['end_ns']) == (1_000_000_000, 1_154_000_000)
    assert {(a['owner'], a['scene_id']) for a in rs['frame_card']['target']['animation_coverage']} == {
        ('rs', 'APP_LIST_FLING'), ('rs', 'LAUNCHER_SPRINGBACK_SCROLL')}


def test_two_real_scene_names_can_share_uid_and_selected_rs_frame(tmp_path):
    result = capture(tmp_path, ui_ms=25, stall=100, second_scene=True)
    metric, = result['metrics']
    assert len(result['findings']) == metric['count'] == 1
    hits = metric['scope']['harmony_radar_hits']
    assert {(h['scene_id'], h['unique_id'], h['count']) for h in hits} == {
        ('APP_LIST_FLING', 123, 1), ('LAUNCHER_SPRINGBACK_SCROLL', 123, 1)}


@pytest.mark.parametrize('platform,marker', [('guest', None), ('auto', None), ('aosp', None),
                                              ('guest', 42), ('guest', 99)])
@pytest.mark.parametrize('start,end', [(1.0, 1.00005), (.95, 1.0), (1.01, 1.2)])
def test_guest_card_only_shows_concurrent_host_animation(tmp_path, platform, marker, start, end):
    data = request(tmp_path, 'aosp', 9)
    config = data['manifest']['config']
    config['frame_platform'] = platform
    path = Path(data['input_assets'][0]['path'])
    if marker is not None:
        from test_native_cleanup_matching_sync import frame, write_trace
        config['jank_detection'].update(mode='frame_interval', frame_interval_ms=50)
        write_trace(path, [frame(vsync, stamp, .02, (
            f'frameTimelineInfo(frameNumber={vsync}, vsyncId={marker if vsync == 42 else vsync})',))
            for vsync, stamp in [(41, .9), (42, 1.)]])
    lines = path.read_text().splitlines()
    scene = 'LAUNCHER_APP_LAUNCH_FROM_ICON, com.ohos.sceneboard, Home, 5000, IMPLICIT_ANIMATOR, uid123'
    for stamp, edge in [(start, 'S'), (end, 'F')]:
        lines.append(f'render_service-200 (200) [000] .... {stamp:.9f}: tracing_mark_write: {edge}|200|H:{scene}|1230|M0538')
    lines.sort(key=lambda line: float(line.split('.... ')[1].split(':')[0]))
    path.write_text('\n'.join(lines)+'\n')
    for source in (data['manifest']['sources'][0], data['input_assets'][0]):
        source.update(platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    data.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    row, = prepare(native_unit.execute(data), data['manifest'])['analysis']['findings']
    card = row['frame_card']['target']
    if platform == 'aosp' or start != 1.0 or marker == 99:
        assert 'animation_coverage' not in card
    else:
        span, = card['animation_coverage']
        assert (span['owner'], span['scene_id']) == ('host_rs', 'LAUNCHER_APP_LAUNCH_FROM_ICON')
        assert 'harmony_radar_hits' not in card


@pytest.mark.parametrize('windowed', [False, True])
@pytest.mark.parametrize('closed', [False, True])
def test_normal_baseline_has_its_own_animation_without_jank_report(tmp_path, windowed, closed):
    from test_native_cleanup_matching_sync import execute, frame
    def scene(name):
        return [(100, f'H:Animation start and current sceneId={name}', 1., 1.001),
                (100, f'H:Animation end and current sceneId={name}', 1.3, 1.301)]
    result = execute(tmp_path, [frame(41, 1.1, .08, platform='harmony')],
                     [frame(91, 1.1, .01, platform='harmony')],
                     target_calls=scene('TARGET_SCROLL'),
                     baseline_calls=scene('BASE_FLING')[:2 if closed else 1],
                     selected_platform='harmony', windowed=windowed, frame_cards=True)
    manifest = dict(run_id=result['receipt']['run_id'], config=result['receipt']['configuration'],
                    sources=result['analysis']['sources'])
    rows = prepare(result, manifest)['analysis']['findings']
    page, = [row['frame_card'] for row in rows if row['side'] == 'target']
    assert page['baseline']['frame_status'] == 'normal'
    assert [a['scene_id'] for a in page['target']['animation_coverage']] == ['TARGET_SCROLL']
    assert [a['scene_id'] for a in page['baseline'].get('animation_coverage', [])] == (
        ['BASE_FLING'] if closed else [])
