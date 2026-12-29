"""Exercise scheduler priority through the native unit with recorded ftrace points."""
import pytest

from test_native_frame_difference import pair, trace
from test_native_frame_matching_parity import _native
from test_native_parallel_1_sources_scopes import _config
from test_native_priority_semantics import _execute, _finding, _nested, _trace


@pytest.fixture(autouse=True)
def marker_history(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))


@pytest.mark.parametrize('target,baseline,degraded_ranks', [
    (('guest', 20), ('aosp', 120), None),
    (('aosp', 120), ('guest', 20), None),
    (('guest', 30), ('aosp', 120), None),
    (('aosp', 110), ('guest', 20), None),
    (('guest', 10), ('aosp', 120), (130, 120)),
    (('aosp', 130), ('guest', 20), (130, 120)),
    (('guest', 20), ('aosp', 20), (120, 20)),
    (('aosp', 20), ('guest', 20), None),
    (('aosp', 110), ('aosp', 120), None),
    (('aosp', 120), ('aosp', 0), (120, 0)),
    (('guest', 0), ('aosp', 120), None),
    (('aosp', 140), ('aosp', 120), None),
])
def test_runnable_compares_scheduler_ranks_not_raw_numbers(tmp_path, target, baseline, degraded_ranks):
    paths = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    for path, (platform, priority), duration, resume in zip(
            paths, (target, baseline), (.060, .040), (1.035, 1.010)):
        trace(path, duration=duration, switches=[
            (1.005, 100, 200, 'R', priority), (resume, 200, 100, 'S', priority)])
        if platform == 'guest':
            host = ('render_service-900 (900) [001] .... 0.700000000: print: B|900|work\n'
                    'render_service-900 (900) [001] .... 0.800000000: print: E\n')
            path.write_text(host + path.read_text('utf8'), encoding='utf8')
    detection = dict(_config()['jank_detection'], frame_duration_ms=50)
    result = _native(tmp_path, *paths, raw=True, config_overrides=dict(
        jank_detection=detection, frame_platform='auto'))['analysis']
    sources = {s['side']: s for s in result['sources']}
    assert [sources[side]['analysis_platform'] for side in ('target', 'baseline')] == [target[0], baseline[0]]
    finding = next(row for row in result['findings'] if row['side'] == 'target' and row['metric_kind'] == 'jank')
    comparison = finding['comparison']
    assert comparison['frame_match']['status'] == 'baseline_normal'
    cause, = comparison['investigation']['local_observations']
    if degraded_ranks:
        assert cause['mechanism'] == 'priority_insufficiency'
        detail = cause['priority_detail']
        assert (detail['selected_priority'], detail['baseline_selected_priority']) == (target[1], baseline[1])
        assert detail['semantics'] == sources['target']['priority_semantics']
        assert detail['baseline_semantics'] == sources['baseline']['priority_semantics']
        assert (detail['selected_priority_rank'], detail['baseline_priority_rank']) == degraded_ranks
    else:
        assert cause['mechanism'] == 'cpu_scheduling_delay'
        competitor, = cause['priority_detail']['competitors']
        assert (competitor['thread_name'], competitor['running_delta_ns']) == ('Worker', 25_000_000)


@pytest.mark.parametrize('platform,waiting,worker,inversion', [
    ('aosp', 120, 120, False),
    ('guest', 20, 20, False),
    ('harmony', 20, 30, False),
    ('aosp', 120, 110, False),
    ('guest', 60, 50, True),
    ('harmony', 60, 50, True),
    ('aosp', 80, 90, True),
    ('aosp', 0, 1, True),
    ('aosp', 80, 120, True),
    ('guest', 60, 20, True),
    ('guest', 20, 0, False),
    ('harmony', 20, 0, False),
    ('harmony', 0, 20, False),
    ('aosp', 80, 140, False),
    ('all', 80, 120, False),
])
def test_wait_ledger_and_dependency_agree_on_relative_priority(tmp_path, platform, waiting, worker, inversion):
    path = _trace(tmp_path / 'dependency.ftrace', waiting=waiting, worker=worker)
    if platform == 'harmony':
        path.write_text(path.read_text('utf8').replace(
            'Choreographer#doFrame ', 'H:ReceiveVsync name:WM_10 vsyncId:'), encoding='utf8')
    finding = _finding(_execute(tmp_path, path, platform=platform))
    root = _nested(finding)
    assert root['mechanism'] == ('priority_inversion' if inversion else 'cpu_scheduling_delay')
    assert root['priority_relation']['blocker_lower_priority'] == int(inversion)
    rows = finding['frame_attribution']['wait_rows']['sleep']
    observed = [row for row in rows if row['part'] == 'blocker_priority_inversion']
    assert bool(observed) == inversion, rows
    if inversion:
        row, = observed
        sample, = row['priority_pairs']
        assert (sample['main_priority'], sample['blocker_priority']) == (waiting, worker)
        assert row['impact_us'] == sample['duration_us'] == 78_000


@pytest.mark.parametrize('platform,higher,worker,lower', [
    ('aosp', 80, 120, 125), ('guest', 60, 20, 15), ('harmony', 60, 20, 15),
])
@pytest.mark.parametrize('starts_inverted', [False, True])
def test_waiter_priority_change_splits_inversion_inside_one_runnable_interval(
        tmp_path, platform, higher, worker, lower, starts_inverted):
    # The owner waits on CPU from 1.006 to 1.034. The waiter changes
    # priority at 1.016, splitting that interval into 10 and 18 ms.
    waiting, changed = (higher, lower) if starts_inverted else (lower, higher)
    _, frame = pair(tmp_path, dict(platform=platform, duration=.08,
        switches=[(1.005, 100, 200, 'S', waiting), (1.006, 200, 300, 'R+', worker),
                  (1.034, 300, 200, 'S', worker), (1.035, 200, 100, 'S', changed)],
        points=[(1.016, f'sched_pi_setprio: comm=com.example.app pid=100 oldprio={waiting} newprio={changed}')]),
        dict(platform=platform, duration=.04), threshold_ms=50)
    ledger = frame['frame_attribution']
    row, = [r for r in ledger['wait_rows']['sleep'] if r['part'] == 'blocker_priority_inversion']
    assert row['impact_us'] == (10_000 if starts_inverted else 18_000)
    assert row['priority_pairs'] == [dict(main_tid=100, main_priority=higher, blocker_tid=200,
                                          blocker_priority=worker, duration_us=row['impact_us'])]
    assert sum(ledger['totals_us'].values()) == 80_000
