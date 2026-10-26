"""Actual complete-unit execution across more sources than the resident cache."""
from copy import deepcopy
import hashlib
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, FACT_TRACE


def request(directory, count=8, *, workers=2, planning=None):
    directory.mkdir(parents=True, exist_ok=True)
    sources, assets = [], []
    for number in range(count):
        # Distinct physical sources and content exercise eviction rather than
        # deduplication of one repeated content SHA.
        path = directory / ('capture-%d.ftrace' % number)
        path.write_bytes(FACT_TRACE.read_bytes() + ('\n# source %d\n' % number).encode())
        source = _source('resident-%d' % number, path,
                         side='target' if number % 2 == 0 else 'baseline',
                         sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        source.update(test_case_name='one-case', test_case_execution_id='one-execution')
        sources.append(source)
        assets.append(dict(source, cache_directory=str(directory / 'facts' / str(number))))
    config = _config()
    manifest = dict(run_id='residency-run', config=config, sources=sources, metrics=[],
                    local_scopes=[], comparison_context={})
    value = _request(manifest, 'residency-unit', 'residency-fingerprint', native_unit.implementation_identity())
    value.update(input_assets=assets, execution_slots=workers)
    if planning is not None:
        value['planning_mode'] = planning
    return value


def business_result(value):
    result = deepcopy(value)
    result.pop('diagnostics', None)
    def remove_query_stopwatch(node, path=()):
        if isinstance(node, dict):
            if path[-2:] == ('resource_measurements', 'runnable_contention') and 'elapsed_ns' in node:
                # Runtime spent executing the query, not measured Trace time.
                elapsed = node.pop('elapsed_ns')
                assert isinstance(elapsed, int) and elapsed >= 0
            for key, child in node.items():
                remove_query_stopwatch(child, (*path, key))
        elif isinstance(node, list):
            for child in node:
                remove_query_stopwatch(child, path)
    remove_query_stopwatch(result)
    # Only these established runtime provenance paths differ on recovery.
    # Preserve every business field, its ordering and its original type.
    for section in (result['analysis'], result['receipt']['payload']):
        for inventory in (section.get('fragment_inventory', {}).get('sources', []),
                          section.get('frame_inventory', {}).get('source_fact_inventory', [])):
            for source in inventory:
                diagnostics = source.get('source_diagnostics', {})
                if 'recovery_status' in diagnostics:
                    assert diagnostics.pop('recovery_status') in ('saved', 'reused')
        for finding in section.get('findings', []):
            for node in (finding, finding.get('result', {})):
                diagnostics = node.get('source_status', {}).get('diagnostics', {})
                if 'recovery_status' in diagnostics:
                    assert diagnostics.pop('recovery_status') in ('saved', 'reused')
    return result


@pytest.mark.parametrize('workers', [1, 4])
def test_many_source_case_and_verified_recovery_preserve_the_complete_result(tmp_path, workers):
    value = request(tmp_path, workers=workers)
    before = deepcopy(value)
    original = native_unit.execute(value)
    assert value == before
    assert len(original['analysis']['sources']) == len(value['manifest']['sources'])
    recovered = dict(value, input_assets=deepcopy(original['continuation']['assets']))
    replay = native_unit.execute(recovered)
    assert business_result(original) == business_result(replay)


def test_released_completed_fact_assets_allow_explicit_reparse_of_frozen_sources(tmp_path):
    value = request(tmp_path, count=2, workers=1)
    original = native_unit.execute(value)
    for asset in original['continuation']['assets']:
        Path(asset['path']).unlink()
    # This is the explicit preparation path used by native_execution after
    # completion cleanup, not recovery from a corrupt/mismatched fact file.
    replay = native_unit.execute(value)
    assert business_result(replay) == business_result(original)


@pytest.mark.parametrize('planning', ['source_probe', 'fragment_inventory'])
def test_many_source_planning_preserves_source_order_and_recovery_assets(tmp_path, planning):
    value = request(tmp_path, planning=planning)
    result = native_unit.execute(value)
    assert [s['source_id'] for s in result['analysis']['sources']] == [s['source_id'] for s in value['manifest']['sources']]
    assert len(result['continuation']['assets']) == 8


def test_many_source_execution_observes_cancellation(tmp_path):
    value = request(tmp_path)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(value, cancelled=lambda: True)


@pytest.mark.parametrize('workers', [1, 4])
def test_cancel_during_verified_recovery_allows_same_request_retry(tmp_path, workers):
    value = request(tmp_path, count=24, workers=workers)
    original = native_unit.execute(value)
    recovered = dict(value, input_assets=deepcopy(original['continuation']['assets']))
    before = deepcopy(recovered)
    polls = 0

    def cancelled():
        nonlocal polls
        polls += 1
        return polls > 1

    with pytest.raises(native_unit.NativeUnitCancelled, match='during native execution'):
        native_unit.execute(recovered, cancelled=cancelled)
    assert polls > 1 and recovered == before
    replay = native_unit.execute(recovered)
    assert business_result(replay) == business_result(original)
    assert recovered == before


@pytest.mark.parametrize('workers', [1, 4])
def test_corrupt_verified_source_is_not_silently_reparsed_and_can_be_restored(tmp_path, workers):
    value = request(tmp_path, workers=workers)
    original = native_unit.execute(value)
    recovered = dict(value, input_assets=deepcopy(original['continuation']['assets']))
    before = deepcopy(recovered)
    asset = recovered['input_assets'][0]
    path = Path(asset['path'])
    saved = path.read_bytes()
    path.write_bytes(saved + b'controlled corruption')
    try:
        rejected = native_unit.execute(recovered)
        rows = rejected['analysis']['sources']
        assert rows[0]['source_id'] == asset['source_id']
        assert rows[0]['status'] == 'failed' and rows[0]['error']
        assert [row['source_id'] for row in rows] == [
            row['source_id'] for row in original['analysis']['sources']]
        assert all(row['status'] == 'observed' for row in rows[1:])
        assert recovered == before
    finally:
        path.write_bytes(saved)
    restored = native_unit.execute(recovered)
    assert business_result(restored) == business_result(original)
    assert recovered == before


def test_parallel_residency_preserves_serial_business_output(tmp_path):
    value = request(tmp_path, workers=1)
    serial = native_unit.execute(value)
    parallel = native_unit.execute(dict(value, execution_slots=4))
    assert business_result(serial) == business_result(parallel)
