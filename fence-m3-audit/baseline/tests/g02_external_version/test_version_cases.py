"""G02-VERSION-CASES independent acceptance checks.

Runnable now (no native candidate): seal integrity, generator determinism,
coverage, raw-byte oracle, formal admission from synthetic ftrace, request
identity, duplicate-receipt staging and candidate refusal.

Prepared, not run: the native chain in ``native_chain.py`` / ``run_chain.py``.
These checks assert that the machinery refuses to execute it without an
explicit source-bound candidate; no group is reported as passed here.
"""
from __future__ import annotations

import json
import shutil
import sys
import uuid
from contextlib import nullcontext
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for entry in (str(HERE), str(ROOT / 'src')):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import generate  # noqa: E402
import guard  # noqa: E402
import oracle  # noqa: E402

SCRATCH_ROOT = ROOT / 'outputs/external-cooperation/G02-VERSION-CASES/scratch'


@pytest.fixture(scope='session')
def suite():
    return guard.load_suite()


@pytest.fixture()
def scratch():
    path = (SCRATCH_ROOT / ('pytest-' + uuid.uuid4().hex)).resolve()
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        assert SCRATCH_ROOT.resolve() in path.parents
        shutil.rmtree(path, ignore_errors=True)


def sealed_identity():
    """Reference identity of the sealed accepted candidate, not a live binding."""
    return dict(abi=1, artifact_sha256=guard.SEALED_VERSIONS['sealed_native_candidate_sha256'])


# --------------------------------------------------------------------------- #
# Seal, generator and coverage
# --------------------------------------------------------------------------- #

def test_freeze_is_sealed_and_self_consistent():
    freeze = guard.verify_freeze()
    assert freeze['schema'] == guard.SCHEMA
    assert freeze['suite_identity'] == guard.SUITE_IDENTITY
    assert freeze['update_allowed'] is False
    assert freeze['regenerated_to_pass'] is False
    assert freeze['production_approval'] == 'not_requested'
    assert freeze['real_business_effect'] == 'not_evaluated'
    assert freeze['thresholds']['frame_duration_ms'] == guard.THRESHOLD_MS
    assert freeze['thresholds']['anomaly_rule'] == 'frame_duration_ns > threshold_ns'
    assert freeze['files'] and freeze['source_guard'] and freeze['sealed_receipts']


def test_generator_reproduces_the_frozen_corpus_byte_for_byte():
    files, checked = generate.check()
    assert len(checked['cases']) >= 10
    assert len(files) == sum(len(case['sources']) for case in checked['cases'])


def test_source_guard_matches_current_product_sources():
    freeze = guard.verify_freeze()
    assert guard.source_drift(freeze) == []
    assert len(freeze['source_guard']) >= 20


def test_sealed_versions_only_reference_accepted_contracts():
    assert guard.SEALED_VERSIONS['sealed_native_candidate_sha256'].startswith('1041003f')
    assert guard.SEALED_VERSIONS['sealed_native_build_sha256'].startswith('55d342a3')
    assert guard.SEALED_VERSIONS['history_detail'] == 'history-comparison-detail/1'
    assert guard.SEALED_VERSIONS['comparison_measurements'] == 'comparison-measurements/1'
    assert guard.SEALED_VERSIONS['frame_matching_audit'] == 'frame-matching-audit/1'
    suite = json.loads((HERE / 'cases.json').read_text(encoding='utf-8'))
    for case in suite['cases']:
        assert not any(tag.startswith('h02') for tag in case['tags'])
        assert 'H02' not in case['id']


def test_suite_covers_every_required_dimension(suite):
    covered = {tag for case in suite['cases'] for tag in case['tags']}
    assert covered == guard.REQUIRED_TAGS
    adapters = {case['adapter'] for case in suite['cases']}
    assert adapters == {'formal_task', 'native_unit'}
    assert len(suite['cases']) >= 10


def test_every_case_has_an_independent_negative_control(suite):
    cases = {case['id']: case for case in suite['cases']}
    for case in suite['cases']:
        control = cases[case['negative_control']]
        assert control['id'] != case['id']
        assert control['expected'] != case['expected']


def test_expectation_is_not_derived_from_a_product_result(suite):
    """The frozen expectation is the authored truth; the seal forbids rewriting it."""
    copy = json.loads(json.dumps(suite))
    copy['cases'][0]['expected']['target']['anomaly'] += 1
    with pytest.raises(guard.FreezeViolation):
        guard.check_suite(copy)
    copy = json.loads(json.dumps(suite))
    copy['cases'][0]['negative_control'] = copy['cases'][0]['id']
    with pytest.raises(guard.FreezeViolation):
        guard.check_suite(copy)


# --------------------------------------------------------------------------- #
# Raw bytes and half-open intervals
# --------------------------------------------------------------------------- #

def test_oracle_reparses_every_raw_trace_against_frozen_counts(suite):
    for case in suite['cases']:
        target, baseline, adjacency = {}, {}, 0
        for item in case['sources']:
            path = HERE / 'inputs' / item['file']
            frames = oracle.parse(path)['frames']
            report = oracle.half_open_report(frames)
            assert report['valid'] and not report['overlaps'], item['file']
            adjacency += len(report['adjacency'])
            bucket = oracle.classify(frames, guard.THRESHOLD_NS)
            bucket['frames'] = bucket.pop('total')
            aggregate = target if item['side'] == 'target' else baseline
            for key in ('frames', 'normal', 'anomaly', 'unknown'):
                aggregate[key] = aggregate.get(key, 0) + bucket[key]
        expected = case['expected']
        for side, aggregate in (('target', target), ('baseline', baseline)):
            frozen = expected[side]
            empty = {'frames': 0, 'normal': 0, 'anomaly': 0, 'unknown': 0}
            assert (aggregate or empty) == {key: frozen[key] for key in empty}, case['id']
        assert adjacency == expected['adjacency'], case['id']


def test_half_open_frames_are_adjacent_never_shared(suite):
    checked = 0
    for case in suite['cases']:
        for item in case['sources']:
            frames = oracle.parse(HERE / 'inputs' / item['file'])['frames']
            ordered = sorted(frames, key=lambda row: (row['tid'], row['start_ns']))
            for left, right in zip(ordered, ordered[1:]):
                if left['tid'] != right['tid']:
                    continue
                assert left['end_ns'] <= right['start_ns']
                if left['end_ns'] == right['start_ns']:
                    checked += 1
                    # Adjacent half-open intervals share no instant: the boundary
                    # belongs to the second interval only.
                    assert left['duration_ns'] == left['end_ns'] - left['start_ns']
                    assert right['duration_ns'] == right['end_ns'] - right['start_ns']
    assert checked == sum(case['expected']['adjacency'] for case in suite['cases'])


def test_no_private_trace_or_result_json_is_shipped(suite):
    files = sorted(path for path in (HERE / 'inputs').rglob('*') if path.is_file())
    assert files
    for path in files:
        assert path.suffix == '.ftrace', path
        assert 'json' not in path.read_text(encoding='utf-8').lower()
    for case in suite['cases']:
        for item in case['sources']:
            assert (HERE / 'inputs' / item['file']).is_file()


def test_corpus_is_not_a_copy_of_author_or_g02_fixtures(suite):
    ours = {guard.digest(path) for path in (HERE / 'inputs').rglob('*.ftrace')}
    author_dirs = [ROOT / 'tests/g02_acceptance/inputs', ROOT / 'tests/fixtures/native_parallel']
    for directory in author_dirs:
        if not directory.is_dir():
            continue
        for path in directory.rglob('*.ftrace'):
            assert guard.digest(path) not in ours, 'reused author fixture: ' + str(path)


# --------------------------------------------------------------------------- #
# Formal admission from raw synthetic ftrace (runs without native)
# --------------------------------------------------------------------------- #

def test_formal_admission_derives_case_identity_from_raw_layout(suite, scratch):
    """Real create_run: raw ftrace in <case>_<execution>/hitrace becomes frozen sources."""
    from perfsage.vnext.run_admission import create_run
    case = {item['id']: item for item in suite['cases']}['V01-VERSION-AB']
    copied = {}
    for item in case['sources']:
        source = HERE / 'inputs' / item['file']
        target = scratch / item['file']
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        copied[item['file']] = target
    targets = [str(path) for item in case['sources'] if item['side'] == 'target'
               for path in [copied[item['file']]]]
    baselines = [str(path) for item in case['sources'] if item['side'] == 'baseline'
                 for path in [copied[item['file']]]]
    run = create_run(targets, scratch / 'workspace', baseline=baselines,
                     analysis_config=generate_style_config(), workers=1)
    manifest = json.loads((Path(run) / 'import.json').read_text(encoding='utf-8'))
    sources = manifest['sources']
    assert len(sources) == case['expected']['sources']
    assert sorted(row['side'] for row in sources) == ['baseline', 'baseline', 'target', 'target']
    assert sorted((row['test_case_name'], row['test_case_execution_id']) for row in sources) == \
        [('launch', 'e1'), ('launch', 'e1'), ('launch', 'e2'), ('launch', 'e2')]
    for row in sources:
        assert row['sha256'] == guard.digest(row['path'])
        assert row['format'] == 'text_ftrace'
        assert row['data_directory'].endswith(row['test_case_name'] + '_' + row['test_case_execution_id'])
    # No scope catalog is installed here, so operations must stay empty rather
    # than being inferred from the result or fabricated.
    assert manifest['local_scopes'] == []
    assert manifest['config']['jank_detection']['frame_duration_ms'] == guard.THRESHOLD_MS
    assert manifest['schema'] == 'perfsage-vnext-import/1'


def generate_style_config():
    from perfsage.vnext.configuration import load_configuration
    value = load_configuration()
    value['workers'] = 1
    value['frame_platform'] = 'aosp'
    value['jank_detection'].update(mode='frame_duration', frame_duration_ms=guard.THRESHOLD_MS)
    for key in ('llm', 'codrax', 'trace_streamer', 'trace_conversion', 'io_conversion'):
        value[key] = {'enabled': False}
    return value


def test_request_assembly_preserves_frozen_identity_and_order():
    from perfsage.vnext.native_execution import _request
    identity = sealed_identity()
    sources = [
        dict(source_id='source-baseline', path='b.ftrace', format='text_ftrace', sha256='b' * 64,
             side='baseline', status='observed', test_case_name='launch', test_case_execution_id='e1'),
        dict(source_id='source-target', path='t.ftrace', format='text_ftrace', sha256='t' * 64,
             side='target', status='observed', test_case_name='launch', test_case_execution_id='e1'),
    ]
    manifest = dict(run_id='assembly', config=generate_style_config(), sources=sources,
                    metrics=[], local_scopes=[])
    request = _request(manifest, 'unit-assembly', 'fingerprint-assembly', identity)
    assert request['schema'] == guard.SEALED_VERSIONS['native_request']
    assert request['unit_identity'] == 'unit-assembly'
    assert request['kind'] == 'trace'
    assert request['budget_receipt'] == {}
    assert request['input_assets'] == []
    assert request['attempt']
    assert [row['source_id'] for row in request['manifest']['sources']] == \
        ['source-baseline', 'source-target']
    assert request['implementation'] == identity


def test_checkpoint_identity_is_attempt_insensitive_order_sensitive():
    from perfsage.vnext.native_checkpoints import _request_identity
    from perfsage.vnext.native_execution import _request
    identity = sealed_identity()
    sources = [
        dict(source_id='source-%d' % index, path='%d.ftrace' % index, format='text_ftrace',
             sha256=('%d' % index) * 64, side='target', status='observed',
             test_case_name='case', test_case_execution_id='e1')
        for index in (1, 2)
    ]
    manifest = dict(run_id='order', config=generate_style_config(), sources=sources,
                    metrics=[], local_scopes=[])
    first = _request(manifest, 'unit-order', 'fp', identity)
    again = _request(manifest, 'unit-order', 'fp', identity)
    assert first['attempt'] != again['attempt']
    assert _request_identity(first) == _request_identity(again)
    reordered = _request(dict(manifest, sources=list(reversed(sources))), 'unit-order', 'fp', identity)
    assert _request_identity(reordered) != _request_identity(first)
    assert {row['source_id'] for row in reordered['manifest']['sources']} == \
        {row['source_id'] for row in first['manifest']['sources']}
    changed_case = _request(dict(manifest, sources=[dict(sources[0], test_case_execution_id='e2'),
                                                    sources[1]]), 'unit-order', 'fp', identity)
    assert _request_identity(changed_case) != _request_identity(first)


def test_duplicate_receipts_are_preserved_for_native_dedupe(scratch):
    from perfsage.vnext.native_checkpoints import _encode, stage_derived_receipts
    reference = dict(schema='native-analysis-unit-reference/1', path=str(scratch / 'unit.json'),
                     sha256='a' * 64, bytes=10, unit_identity='unit-a',
                     analysis_fingerprint='fp', run_id='run')
    plain = dict(schema='case-checkpoint-receipt/1', unit_identity='unit-b',
                 analysis_fingerprint='fp', run_id='run')
    run = scratch / 'run'
    references = stage_derived_receipts(run, [reference, reference, plain], 'fp',
                                        nullcontext, lambda: False)
    assert len(references) == 3
    assert references[0] is reference and references[1] is reference
    assert references[0]['unit_identity'] == 'unit-a'
    staged = Path(references[2]['path'])
    assert staged.is_file() and staged.read_bytes() == _encode(plain)
    assert references[2]['codec'] == 'case-checkpoint-receipt/1'
    assert references[2]['sha256'] == guard.digest(staged)


# --------------------------------------------------------------------------- #
# Candidate refusal and prepared-not-run boundary
# --------------------------------------------------------------------------- #

def test_candidate_binding_refuses_missing_default_and_stale(scratch):
    with pytest.raises(guard.WaitingForCandidate):
        guard.bind_candidate(None)
    with pytest.raises(guard.FreezeViolation):
        guard.bind_candidate(guard.default_library())
    library = scratch / 'candidate.dll'
    library.write_bytes(b'not a real native candidate; never executed')
    with pytest.raises(guard.WaitingForCandidate):
        guard.bind_candidate(library)
    sidecar = library.with_suffix(library.suffix + '.build.json')
    sidecar.write_text(json.dumps({'artifact_sha256': '0' * 64, 'sources': {}}), encoding='utf-8')
    with pytest.raises(guard.FreezeViolation):
        guard.bind_candidate(library)
    stale = {name: '0' * 64 for name in (
        'analysis_unit.cpp', 'unit_comparison.cpp', 'unit_frame_matching.cpp',
        'unit_population.cpp', 'unit_scopes.cpp', 'unit_sources.cpp',
        'unit_work_evidence.cpp')}
    stale = {str((ROOT / 'native' / name).resolve()): value for name, value in stale.items()}
    sidecar.write_text(json.dumps({'artifact_sha256': guard.digest(library),
                                   'sources': stale}), encoding='utf-8')
    with pytest.raises(guard.FreezeViolation):
        guard.bind_candidate(library)


def test_prepared_chain_is_not_run_without_a_candidate(scratch):
    import run_chain
    output = scratch / 'chain'
    code = run_chain.main(['--output', str(output)])
    assert code == 2
    assert not output.exists(), 'a prepared run must not create a pass receipt'
    freeze = guard.verify_freeze()
    assert guard.source_drift(freeze) == []


def test_freeze_tamper_is_rejected(scratch, monkeypatch):
    copy = scratch / 'freeze.json'
    copy.write_bytes(guard.FREEZE.read_bytes())
    assert guard.verify_freeze()['schema'] == guard.SCHEMA
    monkeypatch.setattr(guard, 'FREEZE', copy)
    assert guard.verify_freeze()['schema'] == guard.SCHEMA
    copy.write_bytes(copy.read_bytes().replace(b'"A16"', b'"A17"', 1))
    with pytest.raises(guard.FreezeViolation):
        guard.verify_freeze()


def test_source_guard_detects_injected_drift():
    freeze = guard.verify_freeze()
    tampered = json.loads(json.dumps(freeze))
    first = sorted(tampered['source_guard'])[0]
    tampered['source_guard'][first] = '0' * 64
    assert guard.source_drift(tampered) == [first]


def test_chain_receipt_cannot_claim_a_pass_without_native():
    """A prepared chain must never be recorded as passed by the runnable checks."""
    assert not (HERE / 'chain-receipt.json').exists()
    status = json.loads((ROOT / 'outputs/external-cooperation/G02-VERSION-CASES/status.json')
                        .read_text(encoding='utf-8'))
    assert status['native_chain']['status'] == 'prepared_not_run'
    assert status['native_chain']['passed'] == 0
    assert status['native_chain']['claimed_pass'] is False
