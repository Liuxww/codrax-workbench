"""H01 global history hook: actual native execute, durable refs and reduce."""
from contextlib import nullcontext
import copy
import ctypes
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_checkpoints import _save_outcome
from perfsage.vnext.native_execution import _request
from test_history_h01 import freeze, saved_result
from test_native_unit_sources_production import TRACE


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope='module', autouse=True)
def current_candidate():
    supplied = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert supplied, 'Explicit freshly built candidate required'
    path = Path(supplied).resolve()
    build = json.loads(path.with_suffix(path.suffix + '.build.json').read_text())
    assert digest(path) == build['artifact_sha256']
    assert all(digest(name) == sha for name, sha in build['sources'].items())
    assert native_unit.implementation_identity() == dict(abi=1, artifact_sha256=digest(path))
    yield
    assert all(digest(name) == sha for name, sha in build['sources'].items())
    assert digest(path) == build['artifact_sha256']


@pytest.fixture(scope='module')
def cases(tmp_path_factory):
    root = tmp_path_factory.mktemp('native-history-cases')
    config = load_configuration()
    config['jank_detection']['mode'] = 'external'
    for key in ('llm', 'codrax', 'trace_streamer', 'io_conversion'):
        config[key]['enabled'] = False
    sources, references = [], []
    identity = native_unit.implementation_identity()
    for index in range(4):
        path = root / ('case-%d.ftrace' % index)
        path.write_text(TRACE, encoding='utf8')
        source = dict(source_id='case-%d' % index, path=str(path), format='text_ftrace',
                      sha256=digest(path), side='target', status='observed')
        sources.append(source)
        # Measured zero target records prove history does not require a finding.
        metric = dict(source_id=source['source_id'], metric_id='metric-%d' % index,
            record_id='metric-%d' % index, side='target', metric_kind='jank',
            metric_definition_id='external', definition_revision='1', count=0, scope={})
        manifest = dict(run_id='global-history', config=config, sources=[source],
                        metrics=[metric], local_scopes=[])
        request = _request(manifest, 'case-unit-%d' % index, 'history-fp', identity)
        request['input_assets'] = [dict(source, cache_directory=str(root / ('facts-%d' % index)))]
        outcome = native_unit.execute(request)
        references.append(_save_outcome(root / 'receipts', request, outcome, nullcontext, lambda: False))
    return root, dict(run_id='global-history', config=config, sources=sources, metrics=[], local_scopes=[]), references


def reduce(cases, number=0, envelope=None, *, manifest_history=False):
    _, manifest, references = cases
    manifest = copy.deepcopy(manifest)
    manifest['sources'] = manifest['sources'][:number]
    frozen = dict(manifest=manifest, analysis_fingerprint='history-fp', kind='trace',
                  implementation=native_unit.implementation_identity())
    if envelope is not None:
        (manifest if manifest_history else frozen)['history_summary_input'] = envelope
    return native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',
                                   receipts=references[:number], frozen_input=frozen))


@pytest.mark.parametrize('number', [1, 2, 4])
def test_global_population_once_and_existing_output_unchanged(cases, tmp_path, number):
    _, envelope = freeze(tmp_path)
    before = reduce(cases, number)
    after = reduce(cases, number, envelope)
    detail = after['comparison_contract'].pop('history_comparison_detail')
    assert detail['snapshot_identity'] == envelope['snapshot_identity']
    assert len(detail['cohorts']) == len(detail['populations']) == 1
    assert detail['cohorts'][0]['sample_count'] == detail['cohorts'][0]['normal_samples'] == 1
    assert detail['populations'][0]['frame_population']['frame_count'] == 10
    assert detail['causal_claim'] is False
    assert all('history_comparison_detail' not in row for row in after['case_comparison_contracts'])
    assert after == before


def test_empty_target_keeps_normal_unknown_and_unavailable_history(cases, tmp_path):
    unknown = saved_result('unknown')
    unknown['metrics'][0]['count'] = None
    _, envelope = freeze(tmp_path, {'normal': saved_result(), 'unknown': unknown},
                         ['normal', 'unknown', 'missing'])
    result = reduce(cases, envelope=envelope)
    detail = result['comparison_contract']['history_comparison_detail']
    assert result['unit_count'] == 0
    assert sum(row['sample_count'] for row in detail['cohorts']) == 2
    assert sum(row['normal_samples'] for row in detail['cohorts']) == 1
    assert sum(row['unknown_samples'] for row in detail['cohorts']) == 1
    assert detail['unavailable'] == [dict(run_id='missing', reason='saved_result_missing')]


def test_legacy_not_recorded_and_manifest_input_is_not_global_input(cases):
    envelope = dict(schema='history-summary-input/1', snapshot_identity='old-snapshot',
                    selected_runs=['legacy'], selected_revisions=[], results=[], status='not_recorded')
    baseline = reduce(cases)
    assert reduce(cases, envelope=envelope, manifest_history=True) == baseline
    detail = reduce(cases, envelope=envelope)['comparison_contract']['history_comparison_detail']
    assert detail['input_status'] == 'not_recorded'
    assert detail['selected_runs'] == ['legacy']
    assert detail['cohorts'] == detail['populations'] == []


@pytest.mark.parametrize('conflict', ['none', 'snapshot', 'population'])
def test_existing_case_population_is_validated_not_added(cases, tmp_path, conflict):
    _, envelope = freeze(tmp_path)
    local = copy.deepcopy(envelope)
    if conflict == 'snapshot':
        local['snapshot_identity'] = 'another-snapshot'
    if conflict == 'population':
        local['results'][0]['summary']['metrics'][0]['count'] = 1
    _, manifest, _ = cases
    part = copy.deepcopy(manifest)
    part['sources'] = part['sources'][:1]
    part['history_summary_input'] = local
    source = part['sources'][0]
    request = _request(part, 'with-case-history', 'history-fp', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    outcome = native_unit.execute(request)
    reference = _save_outcome(tmp_path / 'receipts', request, outcome, nullcontext, lambda: False)
    modified = (tmp_path, part, [reference])
    if conflict == 'none':
        result = reduce(modified, 1, envelope)
        assert result['comparison_contract']['history_comparison_detail']['cohorts'][0]['normal_samples'] == 1
    else:
        with pytest.raises(native_unit.NativeUnitRejected, match='conflicting frozen historical summary ' + conflict):
            reduce(modified, 1, envelope)
    # No global envelope preserves the original case-only behavior even when
    # that case would conflict with a different frozen population.
    reduce(modified, 1)


def test_malformed_global_input_is_rejected_without_normalizing_to_empty(cases):
    with pytest.raises(native_unit.NativeUnitRejected, match='invalid frozen historical summary envelope'):
        reduce(cases, envelope={})


def test_native_control_flag_reaches_reduce_boundary():
    # Invoke the C ABI directly to prove cancellation is native, rather than
    # merely the Python wrapper's pre-call check.
    library = native_unit.available_library()
    call = library.perfsage_reduce_analysis_units
    call.argtypes = (ctypes.c_char_p, ctypes.c_size_t,
                     ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(native_unit._Result))
    call.restype = ctypes.c_int
    raw = b'{"schema":"native-analysis-unit-reduce/1","receipts":[],"frozen_input":{}}'
    flag, result = ctypes.c_uint32(1), native_unit._Result()
    code = call(raw, len(raw), ctypes.byref(flag), ctypes.byref(result))
    try:
        assert code == 5
        assert json.loads(ctypes.string_at(result.data, result.size))['error_code'] == 'cancelled'
    finally:
        if result.owner:
            release = library.perfsage_analysis_unit_result_free
            release.argtypes = (ctypes.c_void_p,)
            release.restype = None
            release(result.owner)
