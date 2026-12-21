"""Reproduce sparse-target/full-baseline matching through raw ftrace and C++."""
import hashlib
import json

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_cleanup_matching_sync import frame, write_trace
from test_native_parallel_1_sources_scopes import _config, _source


def run_population(tmp_path, mode, missing_counters=False, changed_threads=False,
                   calibrate_first_two=False, report=False):
    sources, scopes = [], []
    # All eight baseline cases are supplied; only five target cases have jank.
    for side, count in [('target', 5), ('baseline', 8)]:
        for index in range(count):
            sid = f'{side}-{index}'
            markers = ['BusinessPaint']
            if side == 'target':
                markers.append('jank_event_sync: jank_frames=8')
            elif not missing_counters or index < 2:
                markers.append('jank_event_sync: jank_frames=2')
            name = 'com.example.app'
            if changed_threads and side == 'baseline' and index >= 2:
                name = 'com.other.app'
            path = tmp_path / sid / 'input.ftrace'
            frames = [frame(41, 1.5, .08 if side == 'target' else .01,
                            tuple(markers), name=name)]
            if calibrate_first_two and index < 2:
                frames.insert(0, frame(39, 1.49, .001, ('ActivityResume',), name=name))
            write_trace(path, frames)
            sources.append(_source(sid, path, side=side,
                sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                test_case_name=f'case-{index}', test_case_execution_id='A'))
            scopes.append(dict(source_id=sid, side=side, application_name='shared.app',
                test_case_name=f'case-{index}', test_case_execution_id='A',
                operation_index=1, operation_name='open', start_us=800000,
                end_us=4000000, time_domain='trace'))
    config = _config(mode)
    config['frame_platform'] = 'aosp'
    config['jank_detection']['frame_duration_ms'] = 50
    manifest = dict(run_id='sparse-diagnostic', config=config, sources=sources,
                    metrics=[], local_scopes=scopes, comparison_context={})
    request = _request(manifest, 'sparse-diagnostic', 'sparse-diagnostic',
                       native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts' / source['source_id']))
                               for source in sources]
    result = native_unit.execute(request)
    (tmp_path / 'outcome.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
    assert result['analysis']['status'] == 'succeeded'
    if report:
        from perfsage.vnext.legacy_report_adapter import adapt
        return adapt(result['analysis'])
    return result['analysis']['comparison_contract']['frame_matching']


@pytest.mark.parametrize('mode,missing_counters,changed_threads,matched', [
    ('frame_duration', False, False, 5),
    ('jank_event_sync', False, False, 5),
    ('jank_event_sync', True, False, 5),
    ('frame_duration', False, True, 2),
])
def test_full_baseline_sparse_target_coverage(tmp_path, monkeypatch, mode,
                                          missing_counters, changed_threads, matched):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    matching = run_population(tmp_path, mode, missing_counters, changed_threads)
    assert matching['counts'] == dict(baseline_normal=matched, baseline_jank=0, unmatched=5-matched)
    if changed_threads:
        assert all(row['sub_reason'] == 'baseline_thread_or_frame_type_unavailable_or_ambiguous'
                   for row in matching['rows'] if row['status'] == 'unmatched')


def test_report_counts_all_selected_baselines_regardless_of_calibration(tmp_path, monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS', str(tmp_path / 'markers.sqlite'))
    report = run_population(tmp_path, 'frame_duration', calibrate_first_two=True, report=True)
    overview = report['frame']['overview']
    assert overview['target_frame_count'] == 5
    assert overview['matched_frame_count'] == 5
    assert 'reference_frame_count' not in overview
    assert overview['unmatched_frame_count'] == 0
    assert overview['match_ratio'] == 100
