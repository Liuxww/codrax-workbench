"""Operation alignment uses complete OH animations, including normal frames."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source

from test_native_cleanup_matching_sync import execute, frame, match_for


def scene(start, end, name='APP_LIST_FLING', tid=100):
    return [(tid, f'H:Animation start and current sceneId={name}', start, start + .001),
            (tid, f'H:Animation end and current sceneId={name}', end, end + .001)]


@pytest.mark.parametrize('windowed', [False, True])
@pytest.mark.parametrize('mode', ['frame_duration', 'jank_event_sync'])
def test_animation_without_jank_report_is_a_paired_operation_event(tmp_path, windowed, mode):
    def ui(vsync, start, duration, skipped):
        markers = ('BusinessPaint', f'H:JANK_FRAME_UNFILTERED: skipppedFrameTime={skipped}(ms), filterType=0')
        return frame(vsync, start, duration, markers, platform='harmony')

    result = execute(tmp_path, [ui(41, 1.12, .06, 120)], [ui(81, 1.62, .01, 10)],
                     target_calls=scene(1., 1.4), baseline_calls=scene(1.5, 1.9),
                     selected_platform='harmony', mode=mode, windowed=windowed)
    _, row, reference = match_for(result, 41)
    assert reference['frame_identity'] == 81
    assert reference['match_status'] == 'baseline_normal'
    for side in ('target', 'baseline'):
        pos = row['selection_evidence'][side + '_event_position']
        assert pos['before_meaning'] == 'animation_start:APP_LIST_FLING'
        assert pos['after_meaning'] == 'animation_end:APP_LIST_FLING'
        assert pos['elapsed_us'] == pytest.approx(120000)
        assert pos['remaining_us'] == pytest.approx(280000)


@pytest.mark.parametrize('platform,other', [
    ('harmony', scene(1., 1.4, 'APP_SWIPER_SCROLL')),
    ('harmony', scene(1., 1.4)[:1]),
    ('guest', scene(1., 1.4)),
    ('aosp', scene(1., 1.4)),
])
def test_unpaired_or_foreign_animation_does_not_calibrate_frames(tmp_path, platform, other):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    result = execute(tmp_path, [frame(41, 1.12, .06, platform=family)],
                     [frame(81, 1.12, .01, platform=family)],
                     target_calls=scene(1., 1.4), baseline_calls=other, selected_platform=platform)
    _, row, _ = match_for(result, 41)
    assert 'animation_start:' not in str(row.get('selection_evidence'))
    assert 'animation_end:' not in str(row.get('selection_evidence'))


@pytest.mark.parametrize('other_page,paired', [('Home', True), ('Settings', False)])
def test_normal_rs_interval_uses_render_process_and_ignores_capture_local_uid(tmp_path, other_page, paired):
    sources, ops = [], []
    for side, uid, page, end in [('target', 110, 'Home', 1.18), ('baseline', 220, other_page, 1.13)]:
        path = tmp_path / (side + '.ftrace')
        desc = f'APP_LIST_FLING, com.example.app, {page}, 5000, IMPLICIT_ANIMATOR, uid{uid}'
        path.write_text(
            f'RSUniRenderThre-201 (200) [001] .... 1.000000000: print: S|200|H:{desc}|123|M0538\n'
            f'render_service-200 (200) [000] .... 1.120000000: print: B|200|H:ReceiveVsync name:rs now:1120000000 vsyncId:{uid}\n'
            f'render_service-200 (200) [000] .... 1.121000000: print: B|200|H:ProcessCommand\n'
            f'render_service-200 (200) [000] .... 1.122000000: print: E|200\n'
            f'render_service-200 (200) [000] .... {end:.9f}: print: E|200\n'
            f'RSUniRenderThre-201 (200) [001] .... 1.400000000: print: F|200|H:{desc}|123|M0538\n',
            encoding='utf8')
        sources.append(_source(side, path, side=side, platform='harmony', execution_id='A',
                               sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        ops.append(dict(source_id=side, side=side, application_name='render_service',
                        test_case_name=sources[-1]['test_case_name'], test_case_execution_id='A',
                        operation_index=1, operation_name='open', start_us=900000, end_us=1600000,
                        time_domain='trace'))
    config = _config('frame_duration')
    config['frame_platform'] = 'harmony'
    config['jank_detection']['frame_duration_ms'] = 50
    manifest = dict(run_id='rs-match', config=config, sources=sources, metrics=[], local_scopes=ops,
                    comparison_context={})
    req = _request(manifest, 'rs-match', 'rs-match', native_unit.implementation_identity())
    req['input_assets'] = [dict(s, cache_directory=str(tmp_path / s['side'])) for s in sources]
    _, row, _ = match_for(native_unit.execute(req), 110)
    evidence = row['selection_evidence']
    assert ('animation_start:APP_LIST_FLING' in str(evidence)) == paired
    assert ('animation_end:APP_LIST_FLING' in str(evidence)) == paired
