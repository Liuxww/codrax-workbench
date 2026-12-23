"""Replay operation pairing and producer coverage on both native acquisition paths."""
import pytest

from test_native_cleanup_matching_sync import execute, frame
from test_operation_frame_owner import producer


@pytest.mark.parametrize('platform', ['guest', 'aosp', 'harmony'])
def test_repeated_smooth_steps_align_by_ordinal_not_position(tmp_path, platform):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    windows = [(1, 800000, 1400000), (3, 1800000, 2400000), (4, 2800000, 3400000)]
    frames = [frame(i, i, .01, platform=family) for i in (1, 2, 3)]
    result = execute(tmp_path, frames, frames[1:], selected_platform=platform, application_name='',
                     frame_cards=True,
                     operation_windows={'target': windows, 'baseline': windows[1:]})
    lanes = result['analysis']['comparison_contract']['frame_matching']['operation_alignment']
    pairs = {int(row['operation_ordinal']): (row['target']['start_ns'], row['baseline']['start_ns'])
             for row in lanes if row.get('target') and row.get('baseline')}
    assert pairs == {3: (1800000000, 1800000000), 4: (2800000000, 2800000000)}


@pytest.mark.parametrize('platform', ['guest', 'aosp', 'harmony'])
def test_same_step_different_apps_has_no_analytical_pair(tmp_path, platform):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    result = execute(tmp_path, producer('org.first', platform=family, slow=False),
                     producer('org.second', platform=family, slow=False),
                     selected_platform=platform, application_name='', frame_cards=True)
    analysis = result['analysis']
    lanes = analysis['comparison_contract']['frame_matching']['operation_alignment']
    assert len(lanes) == 2 and not any(r.get('target') and r.get('baseline') for r in lanes)
    assert {(r['side'], r['application_identity']['name']) for r in analysis['user_operation_replays']} == {
        ('target', 'org.first'), ('baseline', 'org.second')}


@pytest.mark.parametrize('platform', ['guest', 'aosp', 'harmony'])
@pytest.mark.parametrize('windowed', [True, False])
def test_paired_report_keeps_only_focused_peer_on_both_sides(tmp_path, platform, windowed):
    family = 'harmony' if platform == 'harmony' else 'aosp'
    frames = producer('org.first', 100, family)
    frames += producer('org.second', 200, family, input_event=False, slow=False)
    frames += producer('org.hidden', 300, family, input_event=False, slow=False, count=7)
    calls = []
    if platform == 'harmony':
        frames += producer('render_service', 600, family, input_event=False, count=1, slow=False)
        for tid, name, at in [(100, 'first', .91), (200, 'second', 1.31)]:
            calls.append((600, f'H:RSUniDirtyOcclusionUtil::IsParticipateInOcclusion:[{name}0] isFocus:[1]',
                          at, at + .001))
            calls.append((600, f'H:RSSurfaceRenderNodeDrawable::OnDraw[{name}0](0, 0, 400, 900), '
                          f'id:{(tid << 32) + 7}, alpha:[1.0]', at + .01, at + .011))
    else:
        calls = [(100, f'publishFocusEvent(inputChannel={token} org.{name}/Main, hasFocus=true)', at, at + .001)
                 for token, name, at in [('aa1', 'first', .91), ('aa2', 'second', 1.31)]]
    result = execute(tmp_path, frames, frames, selected_platform=platform, application_name='',
                     frame_cards=True, windowed=windowed, target_calls=calls, baseline_calls=calls)
    rows = result['analysis']['user_operation_replays']
    for side in ('target', 'baseline'):
        assert sorted(r['thread_id'] for r in rows if r['side'] == side and r['frames']) == [100, 200]
