"""Direct frame cards retain the groups of the full validation pass."""
from copy import deepcopy

import pytest

from perfsage import native_unit
from perfsage.vnext import frame_card_records, legacy_report_adapter
from test_baseline_jank_analysis_parity import radar_request
from test_native_window_facts import request as sys_request


@pytest.mark.parametrize('radar', [False, True])
def test_card_groups_match_full_validation(tmp_path, radar):
    request = radar_request(tmp_path) if radar else sys_request(tmp_path, True)
    request.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    full = native_unit.execute(dict(request, defer_frame_explanations=True))['analysis']
    direct = native_unit.execute(request)['analysis']
    assert full['hypothesis_validation']['matrix']
    assert direct['groups'] == full['groups'] != []
    assert direct['status'] == full['status']
    assert [r['observation_id'] for r in direct['findings']] == [
        r['observation_id'] for r in full['findings']]
    assert 'hypothesis_validation' not in direct


def test_target_pages_consumed_individually_with_baseline_first(tmp_path, monkeypatch):
    request = radar_request(tmp_path)
    request.update(output_profile='report', final_frame_results=True, frame_cards_only=True)
    outcome = native_unit.execute(request)
    rows = outcome['analysis']['findings']
    target = next(r for r in rows if r['side'] == 'target')
    other = dict(deepcopy(target), observation_id='second-target')
    rows[:] = [r for r in rows if r['side'] == 'baseline'] + [target, other]
    expected = [r['observation_id'] for r in rows]
    projected = legacy_report_adapter._project_frames
    visible = frame_card_records.visible_card
    events = []

    def project(batch, *args, **kwargs):
        events.extend(('open', r['observation_id']) for r in batch if r['side'] == 'target'
                      and r['observation_id'] in expected[-2:])
        return projected(batch, *args, **kwargs)

    def finish(page):
        if page and page['frame_key'] in expected[-2:]:
            events.append(('save', page['frame_key']))
        return visible(page)

    monkeypatch.setattr(legacy_report_adapter, '_project_frames', project)
    monkeypatch.setattr(frame_card_records, 'visible_card', finish)
    result = frame_card_records.prepare(outcome, request['manifest'])['analysis']['findings']
    assert [r['observation_id'] for r in result] == expected
    assert events == [(action, key) for key in expected[-2:] for action in ('open', 'save')]
    assert result[-1]['frame_card']['baseline'] == result[-2]['frame_card']['baseline']
