"""Regressions for failures narrowed with real text and HiTrace requests."""
import hashlib
import io
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.checkpoint_codec import decode
from perfsage.vnext.native_execution import _request
from test_native_frame_matching_parity import _trace
from test_native_parallel_1_sources_scopes import FACT_TRACE, _config, _source


def _execute(tmp_path, sources, mode, owned, slots):
    config = _config(mode)
    config['frame_platform'] = 'all' if mode == 'external' else 'aosp'
    for source in sources:
        source['sha256'] = hashlib.sha256(Path(source['path']).read_bytes()).hexdigest()
    manifest = dict(run_id='optional-scope-evidence', config=config, sources=sources,
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'optional-scope-evidence', 'optional-scope-evidence',
                       native_unit.implementation_identity())
    request.update(final_frame_results=True, frame_cards_only=True, output_profile='report',
                   frame_fact_window_ms=200, execution_slots=slots)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / source['source_id']))
                               for source in sources]
    if not owned:
        return native_unit.execute(request)['analysis']
    with native_unit.execute_owned(request) as result:
        stream = io.BytesIO()
        result.write_checkpoint(stream.write, cancelled=lambda: False)
        analysis = decode(json.loads(stream.getvalue()))['analysis']
    assert not result._handle.value
    return analysis


@pytest.mark.parametrize('owned', [False, True])
@pytest.mark.parametrize('slots', [1, 8])
@pytest.mark.parametrize('baseline_count', [2, 9])
def test_duration_reference_keeps_own_counter_without_operation_scope(tmp_path, owned, slots, baseline_count):
    target, baseline = tmp_path / 'target.ftrace', tmp_path / 'baseline.ftrace'
    _trace(target, [(42, 1., .08, ('jank_event_sync: jank_frames=8',))], render=True)
    original = _trace(baseline, [(142, 1., .08, (f'jank_event_sync: jank_frames={baseline_count}',))], render=True)
    analysis = _execute(tmp_path, [_source('target', target), _source('baseline', baseline, side='baseline')],
                        'frame_duration', owned, slots)
    matching = analysis['comparison_contract']['frame_matching']
    assert matching['counts']['baseline_jank'] == 1  # Duration mode must not be reclassified by the counter.
    reference, = matching['baseline_references']
    scope = reference['scope']
    marker = original['functions']['100'][1]
    assert reference['source_id'] == 'baseline'
    assert scope['do_frame_vsync_id'] == 142
    assert scope['declared_jank_frames'] == baseline_count
    assert scope['jank_frame_period_ms'] == 16.6
    assert scope['marker_start_ns'] == marker['start_ns']
    assert scope['marker_end_ns'] == marker['end_ns']
    assert scope['severity_window_ns'] == baseline_count * 16_600_000
    assert reference['start_ns'] == marker['start_ns'] - baseline_count * 16_600_000
    assert reference['end_ns'] == 1_080_000_000


@pytest.mark.parametrize('owned', [False, True])
@pytest.mark.parametrize('slots', [1, 8])
def test_unlabelled_basic_investigation_preserves_shallow_authorization(tmp_path, owned, slots):
    analysis = _execute(tmp_path, [_source('source', FACT_TRACE, platform='all')],
                        'external', owned, slots)
    findings = [row for row in analysis['findings'] if row.get('metric_kind') == 'basic_investigation']
    assert findings
    for finding in findings:
        assert finding['analysis_depth'] == 'shallow'
        assert finding['query_profile'] == 'shallow'
        work = finding['native_frame_work_facts']
        coverage = finding['query_coverage']
        assert coverage['requested_ns'] > 0
        assert coverage['known_ns'] + coverage['unknown_ns'] == coverage['requested_ns']
        assert 'scenario_evidence' not in work  # Never fabricate an empty lifecycle query as evidence.
