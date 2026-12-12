"""Source planning must preserve complete native results, not just counts."""
from copy import deepcopy
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from release_probe import assert_same_result
from test_native_parallel_1_sources_scopes import FACT_TRACE, _config, _source


def planning_request(directory, mode, *, count=6, comparison=False, windowed=True, missing=False):
    directory.mkdir(parents=True, exist_ok=True)
    sources, assets, signals = [], [], []
    for index in range(count):
        path = directory / ('capture-%02d.ftrace' % index)
        # Identical timestamps/TIDs across sources must remain distinct. Source
        # sizes and thread names differ, exercising offsets and application IDs.
        data = FACT_TRACE.read_bytes().replace(b'com.example.app',
                                               ('com.example.app%d' % (index % 3)).encode())
        data += ('\n# physical-source %d\n' % index).encode()
        path.write_bytes(data)
        source = _source('source-%02d' % index, path, platform='all',
                         side='baseline' if comparison and index % 2 else 'target',
                         sha256=hashlib.sha256(data).hexdigest(), execution_id='same-execution')
        if missing and index == 1:
            source['status'] = 'failed'
        else:
            assets.append(dict(source, cache_directory=str(directory / 'facts' / str(index))))
        sources.append(source)
        for sequence, time in ((1, 990_000_000), (2, 1_056_666_667)):
            signals.append(dict(source_id=source['source_id'], fence_kind='present', display_id='primary',
                                sequence_id=sequence, signal_ns=time, refresh_hz=60,
                                active_range_known=True))
    config = _config(mode)
    config['frame_platform'] = 'all'
    if mode == 'trace_marker':
        config['jank_detection']['marker'] = dict(name='Choreographer#doFrame', match='prefix', rule='occurrence')
    if mode == 'present_fence':
        config['jank_detection']['fence_refresh_hz'] = 60
    manifest = dict(run_id='source-planning', config=config, sources=sources,
                    metrics=[], local_scopes=[], present_fences=signals, comparison_context={})
    # External mode needs an explicitly authorized range; otherwise it takes
    # the unrelated unlabelled whole-Trace investigation path.
    rows = [dict(row=index, source_id=source['source_id'], thread_id=100,
                 start_ns=1_000_000_000, end_ns=1_100_000_000, platform='aosp', threshold_ms=33.3)
            for index, source in enumerate(sources)] if mode == 'external' else []
    value = _request(manifest, 'source-planning', 'source-planning-fingerprint',
                     native_unit.implementation_identity(),
                     kind='fence-gap' if mode == 'external' else 'trace', rows=rows)
    value.update(input_assets=assets, execution_slots=1)
    if windowed:
        value['frame_fact_window_ms'] = 200
    return value


def assert_equal_execution(actual, expected):
    actual, expected = deepcopy(actual), deepcopy(expected)
    for result in (actual, expected):
        elapsed = result['diagnostics'].pop('elapsed_ms')
        assert isinstance(elapsed, (int, float)) and elapsed >= 0
    # Keep every business field, receipt, array order, identity and type.
    assert_same_result(actual, expected)


@pytest.mark.parametrize('mode,windowed', [
    (mode, windowed)
    for mode in ('frame_duration', 'frame_interval', 'jank_event_sync', 'trace_marker', 'present_fence', 'external')
    for windowed in (False, True)
    if mode != 'external' or not windowed
])
def test_source_planning_matches_one_slot_for_all_detectors(tmp_path, mode, windowed):
    value = planning_request(tmp_path, mode, windowed=windowed)
    expected = native_unit.execute(value)
    assert expected['analysis']['frame_inventory']['frame_count'] > 0
    if mode in ('frame_duration', 'jank_event_sync', 'trace_marker', 'present_fence'):
        assert expected['analysis']['metrics']
    for slots in (2, 4, 8):
        assert_equal_execution(native_unit.execute(dict(value, execution_slots=slots)), expected)
    if mode == 'jank_event_sync':
        metrics = expected['analysis']['metrics']
        platforms = [metric['scope']['platform'] for metric in metrics]
        assert 'aosp' in platforms and 'openharmony' in platforms
        assert platforms == sorted(platforms, key=lambda platform: platform != 'aosp')
        assert len({metric['record_id'] for metric in metrics}) == len(metrics)
    if windowed:
        assert not list(tmp_path.rglob('*.psfacts'))


@pytest.mark.parametrize('mode', ['frame_duration', 'jank_event_sync', 'frame_interval', 'present_fence'])
def test_twenty_source_comparison_and_failed_source_preserve_order(tmp_path, mode):
    value = planning_request(tmp_path, mode, count=20, comparison=True, missing=True)
    expected = native_unit.execute(value)
    assert len(expected['analysis']['sources']) == 20
    assert expected['analysis']['findings'] or mode == 'frame_interval'
    for slots in (4, 8, 16):
        assert_equal_execution(native_unit.execute(dict(value, execution_slots=slots)), expected)
    assert not list(tmp_path.rglob('*.psfacts'))


def test_comparison_features_and_deferred_frames_match_serial(tmp_path, monkeypatch, capfd):
    value = planning_request(tmp_path, 'jank_event_sync', count=4, comparison=True)
    value.update(output_profile='report', final_frame_results=True, frame_cards_only=True,
                 defer_frame_explanations=True)
    results = []
    for slots in (1, 4):
        monkeypatch.setenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS', str(int(slots > 1)))
        with native_unit.execute_owned(dict(value, execution_slots=slots)) as owner:
            result = owner.finalize_frames(value['manifest'], lambda: False, execution_slots=slots)
            results.append(result['analysis'])
        log = capfd.readouterr().err
        for group in ('matching_features', 'scope_finalize', 'result_assembly'):
            assert (f'group={group} ' in log) == (slots > 1)
    assert results[0]['findings']
    assert_same_result(results[1], results[0])


def test_source_planning_invalid_detector_keeps_original_failure(tmp_path):
    value = planning_request(tmp_path, 'trace_marker')
    value['manifest']['config']['jank_detection']['marker']['rule'] = 'invalid'
    failures = []
    for slots in (1, 4):
        with pytest.raises(native_unit.NativeUnitRejected) as caught:
            native_unit.execute(dict(value, execution_slots=slots))
        failures.append(str(caught.value))
    assert failures[0] == failures[1]
    assert 'invalid trace_marker rule' in failures[0]
