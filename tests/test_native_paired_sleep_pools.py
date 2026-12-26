"""Normal-baseline sleep observations from paired raw frame traces."""
import pytest

from test_native_business_workers import workers
from test_native_frame_matching_parity import _native
from test_native_parallel_1_sources_scopes import _config


def sleep_observations(tmp_path, platform, target, baseline, functions=()):
    left, right = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    workers(left, platform, .080, target)
    workers(right, platform, .040, baseline)
    for trace, names in zip((left, right), functions):
        data = trace.read_text(encoding='utf8')
        for name in names:
            data = data.replace('Lcom/app/Request;', name, 1)
        trace.write_text(data, encoding='utf8')
    detection = _config()['jank_detection']
    detection['frame_duration_ms'] = 50
    result = _native(tmp_path, left, right, config_overrides={
        'jank_detection': detection, 'frame_platform': platform})
    finding = next(row for row in result['findings']
                   if row.get('side') == 'target' and row['metric_kind'] == 'jank')
    assert finding['comparison']['frame_match']['status'] == 'baseline_normal'
    investigation = finding['comparison']['investigation']
    assert investigation['state_deltas_ns']['sleep'] > 0
    return [row for row in investigation['local_observations'] if row['state'] == 'sleep']


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_paired_sleep_sums_each_side_before_selecting_increase(tmp_path, platform):
    observation, = sleep_observations(tmp_path, platform,
        [('#tp-fixed-1081', 12, 9, 0, 100), ('#tp-fixed-1082', 10, 8, 0, 100)],
        [('#tp-fixed-1138', 9, 7, 0, 100), ('#tp-fixed-1139', 6, 4, 0, 100)])
    assert (observation['target_contribution_ns'], observation['baseline_contribution_ns'],
            observation['contribution_delta_ns']) == (22_000_000, 15_000_000, 7_000_000)
    detail = observation['sleep_detail']
    assert detail['worker_key'] == '#tp-fixed'
    assert detail['sleep_segment_count'] == 2
    assert detail['root_cause'] is None
    for side, ordinals, durations in [('members', (1081, 1082), (12, 10)),
                                       ('baseline_members', (1138, 1139), (9, 6))]:
        assert {(m['thread_id'], m['thread_name'], m['process_id'], m['contribution_ns'])
                for m in detail[side]} == {
                    (200 + i, f'#tp-fixed-{n}', 100, ms * 1_000_000)
                    for i, (n, ms) in enumerate(zip(ordinals, durations))}


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
@pytest.mark.parametrize('names', [('Decoder', 'Decoder'), ('Decoder', 'Decoder-2')])
def test_same_name_sleep_uses_both_sides_and_preserves_members(tmp_path, platform, names):
    observation, = sleep_observations(tmp_path, platform,
        [(names[0], 12, 9, 0, 100), (names[1], 10, 8, 0, 100)],
        [('Decoder', 9, 7, 0, 100), ('Decoder', 6, 4, 0, 100)])
    assert observation['contribution_delta_ns'] == 7_000_000
    detail = observation['sleep_detail']
    assert detail['worker_key'] == 'Decoder'
    assert detail['root_cause'] is None
    for field, expected in [('members', names), ('baseline_members', ('Decoder', 'Decoder'))]:
        assert {m['thread_id']: m['thread_name'] for m in detail[field]} == dict(enumerate(expected, 200))


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
@pytest.mark.parametrize('order,expected,delta', [
    (('DecodePacket', 'UploadBuffer'), 'UploadBuffer', 4_000_000),
    (('UploadBuffer', 'DecodePacket'), 'DecodePacket', 6_000_000),
])
def test_same_name_sleep_compares_each_confirmed_issue(tmp_path, platform, order, expected, delta):
    observation, = sleep_observations(tmp_path, platform,
        [('Queue', 12, 9, 0, 100), ('Queue', 10, 8, 0, 100)],
        [('Queue', 9, 7, 0, 100), ('Queue', 6, 4, 0, 100)],
        (('DecodePacket', 'UploadBuffer'), order))
    detail = observation['sleep_detail']
    assert observation['contribution_delta_ns'] == delta
    assert detail['root_cause']['function'] == expected
    member, = detail['members']
    prior, = detail['baseline_members']
    assert member['thread_id'] == (201 if expected == 'UploadBuffer' else 200)
    assert prior['thread_id'] == 201


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_paired_sleep_ranks_increases_after_merging(tmp_path, platform):
    observation, = sleep_observations(tmp_path, platform,
        [('Upload-7', 12, 9, 0, 100), ('Decode-8', 6, 4, 0, 100)],
        [('Upload-1', 8, 6, 0, 100), ('Upload-2', 5, 3, 0, 100)])
    assert observation['sleep_detail']['blocker_thread_name'] == 'Decode-8'
    assert observation['contribution_delta_ns'] == 6_000_000


@pytest.mark.parametrize('target_pid,baseline_pid', [(100, 999), (999, 100)])
def test_unknown_process_on_either_side_cannot_establish_a_new_pool(tmp_path, target_pid, baseline_pid):
    # PID 999 has no process-name observation in either Trace. The first
    # target member alone is larger than the baseline witness.
    observations = sleep_observations(tmp_path, 'aosp',
        [('#tp-fixed-1081', 18, 16, 0, target_pid)],
        [('#tp-fixed-1138', 9, 7, 0, baseline_pid)])
    assert observations == []
