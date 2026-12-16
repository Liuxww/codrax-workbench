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
            windowed=False, ui_frames=None):
    data = request(tmp_path, 'harmony', 0, threshold=999)
    data['manifest']['config']['frame_platform'] = platform
    if windowed:
        data['manifest']['config']['frame_fact_window_ms'] = data['frame_fact_window_ms'] = 500
    if application:
        data['manifest']['config']['application_name'] = application
    lines = []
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
    span(1040, 1045, 200, 'ReceiveVsync name:rs now:1040000000 vsyncId:70')
    span(1046, 1040+rs_length, 201, 'RenderFrame')
    span(1047, 1048, 201, 'Render vsyncId:70')
    # The next main-thread callback can start before the prior RT reports.
    span(1060, 1070, 200, 'ReceiveVsync name:rs now:1060000000 vsyncId:71')
    span(1065, 1066, 201, f'RSJankStats::SetRSJankStats missedVsync 6 frameTime {stall}')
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


def test_two_real_scene_names_can_share_uid_and_selected_rs_frame(tmp_path):
    result = capture(tmp_path, ui_ms=25, stall=100, second_scene=True)
    metric, = result['metrics']
    assert len(result['findings']) == metric['count'] == 1
    hits = metric['scope']['harmony_radar_hits']
    assert {(h['scene_id'], h['unique_id'], h['count']) for h in hits} == {
        ('APP_LIST_FLING', 123, 1), ('LAUNCHER_SPRINGBACK_SCROLL', 123, 1)}
