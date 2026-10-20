from perfsage.timeline_windows import select_timeline_windows


def frames(duration, jank=False, count=3):
    return [dict(frame_duration_ms=duration, _jank=jank) for _ in range(count)]


def test_target_jank_takes_all_slots_before_large_non_jank_shift():
    target = {0: frames(500), 3: frames(120, True, 1),
              6: frames(110, True, 3), 9: frames(130, True, 2),
              12: frames(150, True, 1)}
    baseline = {bucket: frames(8) for bucket in target}
    selected = select_timeline_windows(target, baseline)
    assert [run['first'] for run in selected] == [6, 9, 12]
    assert all(run['kind'] == 'target_jank' for run in selected)


def test_small_non_jank_shift_is_not_highlighted():
    assert not select_timeline_windows({0: frames(12)}, {0: frames(8)})
    # Both absolute and relative thresholds must pass.
    assert not select_timeline_windows({0: frames(28)}, {0: frames(20)})
    assert not select_timeline_windows({0: frames(6)}, {0: frames(2)})


def test_at_most_one_sustained_non_jank_shift_uses_remaining_slot():
    target = {0: frames(20), 3: frames(120, True, 1), 6: frames(24)}
    baseline = {bucket: frames(8) for bucket in target}
    selected = select_timeline_windows(target, baseline)
    assert [run['first'] for run in selected] == [3, 6]
    assert [run['kind'] for run in selected] == ['target_jank', 'strong_non_jank']
    assert len(select_timeline_windows({0: frames(20), 3: frames(24)},
                                      {0: frames(8), 3: frames(8)})) == 1


def test_non_jank_shift_needs_repeat_observations_and_typical_frame_shift():
    assert not select_timeline_windows({0: frames(80, count=1)}, {0: frames(8)})
    assert not select_timeline_windows({0: frames(80)}, {0: frames(8, count=1)})
    # P90 alone can be large while the typical frame has no change.
    target = frames(8) + frames(80, count=2)
    assert not select_timeline_windows({0: target}, {0: frames(8, count=5)})
    # Sustained changes may straddle adjacent screen buckets.
    target = {i: frames(16, count=1) for i in range(3)}
    baseline = {i: frames(8, count=1) for i in range(3)}
    selected = select_timeline_windows(target, baseline)
    assert len(selected) == 1 and selected[0]['first'] == 0 and selected[0]['last'] == 2


def test_missing_baseline_never_creates_non_jank_regression():
    assert not select_timeline_windows({0: frames(80)}, {})
    # Target jank remains visible, without claiming a measured baseline delta.
    run = select_timeline_windows({0: frames(120, True)}, {})[0]
    assert run['target_janks'] == 3
    assert run['baseline_janks'] is None and run['jank_delta'] is None
    assert run['p90_delta'] is None


def test_target_jank_remains_visible_even_when_baseline_is_worse():
    run = select_timeline_windows({0: frames(120, True)}, {0: frames(150, True, 4)})[0]
    assert run['kind'] == 'target_jank' and run['jank_delta'] == -1


def test_merged_jank_windows_count_intervening_frames_without_merging_non_jank_shift():
    target = {0: frames(120, True, 1), 1: frames(8), 2: frames(120, True, 1),
              3: frames(24), 4: frames(120, True, 1)}
    baseline = {i: frames(8) for i in target}
    baseline[1] = frames(120, True, 2)
    selected = select_timeline_windows(target, baseline)
    first = selected[0]
    assert first['first'] == 0 and first['last'] == 2
    assert first['target_janks'] == 2 and first['baseline_janks'] == 2
    assert len(selected) == 3


def test_empty_data_and_zero_limit_do_not_produce_windows():
    assert not select_timeline_windows({}, {0: frames(8)})
    assert not select_timeline_windows({0: frames(120, True)}, {}, limit=0)
