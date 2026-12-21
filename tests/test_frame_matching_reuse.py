"""A shared baseline remains a single confirmed observation in the native ABI."""
import pytest

from perfsage.vnext.frame_card_records import prepare
from test_native_cleanup_matching_sync import execute, frame, match_for


def reuse_case(tmp_path, platform, scene):
    lane = 'harmony' if platform == 'harmony' else 'aosp'
    event = 'H:JsUIAbility::OnForeground' if lane == 'harmony' else 'ActivityResume'
    calls = [(100, event, 1.02, 1.021)]
    markers = ('DrawList', 'ItemContent', 'TextLayout')
    other = ('DecodeAlbum', 'NavigationChanged', 'RenderImage')

    def draw(n, t, work, target=True):
        return frame(n, t, .061 if target else .006, work, platform=lane)

    target = [draw(40, 1.04, ('FirstDraw',)), draw(41, 1.15, markers)]
    for i in range(3):
        target.append(draw(42 + i, 1.24 + .09 * i, other if scene == 'unrelated' else markers))
    target.append(draw(45, 1.57, ('Footer',)))
    baseline = [draw(90, 1.04, ('FirstDraw',), False), draw(91, 1.15, markers, False),
                draw(95, 1.57, ('Footer',), False)]
    if scene == 'boundary':
        calls.append((100, event, 1.225, 1.226))
    return execute(tmp_path, target, baseline, target_calls=calls, baseline_calls=calls,
                   selected_platform=platform, frame_cards=True)


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('scene', ['competition', 'unrelated', 'boundary'])
def test_reuse_only_within_supported_sequence(tmp_path, platform, scene):
    result = reuse_case(tmp_path, platform, scene)
    doc, owner, ref = match_for(result, 41)
    assert ref['frame_identity'] == 91
    assert owner['correspondence_use'] == 'matched'
    assert len({r['observation_id'] for r in doc['baseline_references']}) == len(doc['baseline_references'])
    extra = [r for r in doc['rows'] if r.get('route_reason') == 'confirmed_baseline_reused']
    if scene != 'competition':
        assert not extra
        return
    assert len(extra) == 1
    assert extra[0]['correspondence_use'] == 'matched'
    assert extra[0]['baseline_observation_id'] == owner['baseline_observation_id']
    assert sum(r.get('baseline_observation_id') == owner['baseline_observation_id'] for r in doc['rows']) == 2
    analysis = prepare(result, dict(run_id='matching-sync'))['analysis']
    cards = {r['observation_id']: r['frame_card'] for r in analysis['findings'] if r.get('frame_card')}
    shared = cards[extra[0]['target_observation_id']]
    assert shared['target']['vsync_id'] == 42
    assert shared['baseline_match']['matched']
    assert 'reference_only' not in shared['baseline_match']
    assert shared['target']['frame_attribution_difference']['status'] == 'measured'
    assert cards[owner['target_observation_id']]['baseline_match']['matched']
