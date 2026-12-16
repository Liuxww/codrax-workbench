"""Radar and frame length cannot outrank stronger correspondence evidence."""
import pytest

from test_native_frame_matching_m02 import (
    actual_m02_candidate, isolated_marker_history, run_raw,
)


@pytest.mark.parametrize('split_baseline',[False,True])
@pytest.mark.parametrize('correct_has_radar',[False,True])
def test_radar_precedes_ordinary_and_behavior_orders_same_tier(tmp_path,split_baseline,correct_has_radar):
    target=[(41,1.5,.01,('BusinessPaint','jank_event_sync: jank_frames=8'))]
    correct=[(901,1.5,.005,('BusinessPaint',)+
              (('jank_event_sync: jank_frames=6',) if correct_has_radar else ()))]
    wrong=[(902,1.7,.2,('UnrelatedWork','jank_event_sync: jank_frames=2'))]
    populations=[('target','target',target)]
    populations += ([('baseline-a','baseline',correct),('baseline-b','baseline',wrong)]
                    if split_baseline else [('baseline','baseline',correct+wrong)])
    _,_,matching=run_raw(tmp_path,populations,operations=True,overrides=dict(
        jank_detection=dict(mode='jank_event_sync',jank_frames_gt=6,jank_frame_period_ms=16,refresh_hz=60.)))
    row,=matching['rows']
    assert ('901' if correct_has_radar else '902') in row['baseline_frame_key']
    assert row['baseline_priority']=='radar_normal'
    assert row['status']=='baseline_normal'
    assert matching['counts']['unmatched']==0
    assert len(matching['baseline_references'])==1
    assert row['correspondence_use']=='reference_only'
