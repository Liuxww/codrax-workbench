"""Sealed acceptance input, source guard and candidate binding for G02-VERSION-CASES.

Three separate authorities are kept apart on purpose:

* ``freeze.json`` seals the reviewer-written corpus, expectations and suite
  machinery; it is never regenerated to make a failing check pass.
* the source guard binds this prepared run to the exact product bytes it was
  authored against, so a later native run cannot silently execute other sources;
* ``bind_candidate`` refuses the default library, a missing candidate, a stale
  build sidecar or a drifted source tree.  Absence of a candidate is
  ``prepared_not_run``, never a pass and never a Python fallback.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FREEZE = HERE / 'freeze.json'
CASES = HERE / 'cases.json'
INPUTS = HERE / 'inputs'

SCHEMA = 'g02-external-version-freeze/1'
SUITE_SCHEMA = 'g02-external-version-suite/1'
SUITE_IDENTITY = 'A16-G02-VERSION-CASES-20261018-v1'
PROVENANCE = 'A16 independent synthetic; not production data'
THRESHOLD_MS = 20.0
THRESHOLD_NS = 20_000_000

# H02 is still in progress; this suite references only sealed contract versions.
SEALED_VERSIONS = {
    'frame_matching_document': 'perfsage-vnext-frame-matching/1',
    'frame_matching_algorithm': 'exact_operation_frame_correspondence/3',
    'frame_matching_audit': 'frame-matching-audit/1',
    'history_detail': 'history-comparison-detail/1',
    'comparison_measurements': 'comparison-measurements/1',
    'native_request': 'native-analysis-unit-request/1',
    'native_result': 'native-analysis-unit-result/1',
    'native_receipt': 'native-analysis-unit-receipt/1',
    'native_order': 'native-analysis-unit-order/1',
    'native_reduce': 'native-analysis-unit-reduce/1',
    'sealed_native_candidate_sha256':
        '1041003f6631584adae8863ac3c625ec20bd10ec993e65d415ae3fbf231f90b9',
    'sealed_native_build_sha256':
        '55d342a32e9e786b353b043798a5ef62e822f90ddeddbabd02595e538053ffaa',
    'sealed_g02_suite_freeze_sha256':
        '3ae8f05118cb612476e7c63c71bd9f7d9257ea4ffb97caaa173a5d127395d112',
}

REQUIRED_TAGS = {
    'target_ab_baseline_ab',
    'multiple_executions',
    'multiple_cases_multiple_executions',
    'same_operation_across_traces',
    'inserted_frame',
    'missing_frame',
    'ambiguous_correspondence',
    'normal_baseline',
    'target_zero_anomaly',
    'one_execution_cycle_failed',
    'missing_operation',
    'clock_alignment_failure',
    'incremental_recovery',
    'duplicate_receipts',
    'input_order_change',
    'missing_measurement_not_comparable',
    'baseline_zero',
    'half_open_interval',
    'identity',
    'complete_denominator',
    'facts_and_unknown',
    'counts_independent_of_root_cause',
}

# Production surface this prepared run is bound to.  Python owns ingress,
# request assembly, checkpoint/recovery and publication; C++ owns matching,
# measurement, population and history population.
SOURCE_GUARD = (
    'native/analysis_unit.cpp',
    'native/analysis_unit_contract.h',
    'native/unit_comparison.cpp',
    'native/unit_comparison_frame_work.cpp',
    'native/unit_comparison_frame_work.h',
    'native/unit_frame_matching.cpp',
    'native/unit_frame_matching.h',
    'native/unit_investigation.cpp',
    'native/unit_population.cpp',
    'native/unit_scopes.cpp',
    'native/unit_sources.cpp',
    'native/unit_work_evidence.cpp',
    'src/perfsage/trace_versions.py',
    'src/perfsage/vnext/case_batches.py',
    'src/perfsage/vnext/case_identity.py',
    'src/perfsage/vnext/engine.py',
    'src/perfsage/vnext/history_snapshots.py',
    'src/perfsage/vnext/native_checkpoints.py',
    'src/perfsage/vnext/native_execution.py',
    'src/perfsage/vnext/paired_frame_report.py',
    'src/perfsage/vnext/result_store.py',
    'src/perfsage/vnext/run_admission.py',
    'src/perfsage/vnext/window_tasks.py',
)

SEALED_RECEIPTS = (
    'tests/g02_acceptance/freeze.json',
    'tests/g02_acceptance/suite.json',
    'outputs/sprint-20261018-a00/auto-intake/m03-independent-engineering-intake.json',
    'outputs/sprint-20261018-a02/h01-assembly/delivery.json',
    'outputs/sprint-20261018-a03/m03/final/manifest.json',
    'outputs/sprint-20261018-a16/m02-shared-budget/delivery.json',
    'outputs/sprint-20261018-a16/m03-independent/delivery.json',
)


class FreezeViolation(RuntimeError):
    """Frozen bytes, source bytes or a sealed receipt changed."""


class WaitingForCandidate(RuntimeError):
    """No explicit source-bound native candidate: prepared, not run."""


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def default_library():
    name = 'perfsage_vnext.dll' if sys.platform == 'win32' else 'libperfsage_vnext.so'
    return (ROOT / 'build' / name).resolve()


def existing_baselines():
    """The G02 frozen baselines are read-only here; never regenerate them."""
    reference = ROOT / 'tests/g02_acceptance/freeze.json'
    if not reference.is_file():
        return {}
    value = json.loads(reference.read_text(encoding='utf-8'))
    return dict(value.get('existing_baselines') or {})


def suite_files():
    files = {}
    for path in sorted(HERE.rglob('*')):
        if not path.is_file():
            continue
        name = str(path.relative_to(ROOT)).replace('\\', '/')
        if name.endswith('freeze.json') or name.endswith('seal.py') or '__pycache__' in name:
            continue
        files[name] = digest(path)
    return files


def build_freeze():
    missing = [name for name in SOURCE_GUARD if not (ROOT / name).is_file()]
    missing += [name for name in SEALED_RECEIPTS if not (ROOT / name).is_file()]
    if missing:
        raise FreezeViolation('guard target is missing: ' + ', '.join(missing))
    return dict(
        schema=SCHEMA,
        suite_identity=SUITE_IDENTITY,
        owner='A16',
        task='G02-VERSION-CASES',
        provenance=PROVENANCE,
        files=suite_files(),
        source_guard={name: digest(ROOT / name) for name in SOURCE_GUARD},
        sealed_receipts={name: digest(ROOT / name) for name in SEALED_RECEIPTS},
        sealed_versions=SEALED_VERSIONS,
        existing_baselines=existing_baselines(),
        thresholds=dict(frame_duration_ms=THRESHOLD_MS, frame_duration_ns=THRESHOLD_NS,
                        anomaly_rule='frame_duration_ns > threshold_ns',
                        denominator='admitted frames, normal+anomaly+unknown'),
        update_allowed=False,
        regenerated_to_pass=False,
        production_approval='not_requested',
        real_business_effect='not_evaluated',
    )


def seal():
    """Write freeze.json, then the seal anchor that pins its bytes."""
    freeze = build_freeze()
    FREEZE.write_text(json.dumps(freeze, ensure_ascii=False, indent=2, sort_keys=True) + '\n',
                      encoding='utf-8')
    anchor = HERE / 'seal.py'
    anchor.write_text('"""Generated seal anchor for freeze.json; never hand-edited."""\n'
                      'EXPECTED_FREEZE_SHA256 = %r\n' % digest(FREEZE), encoding='utf-8')
    return freeze


def _anchor_sha():
    seal_path = HERE / 'seal.py'
    if not seal_path.is_file():
        raise FreezeViolation('freeze seal anchor is missing')
    namespace = {}
    exec(compile(seal_path.read_text(encoding='utf-8'), str(seal_path), 'exec'), namespace)
    return namespace['EXPECTED_FREEZE_SHA256']


def verify_freeze(repository=ROOT):
    if not FREEZE.is_file():
        raise FreezeViolation('acceptance freeze is missing')
    if digest(FREEZE) != _anchor_sha():
        raise FreezeViolation('acceptance freeze changed after sealing; no update supported')
    freeze = json.loads(FREEZE.read_text(encoding='utf-8'))
    if freeze.get('schema') != SCHEMA or freeze.get('suite_identity') != SUITE_IDENTITY:
        raise FreezeViolation('unsupported acceptance freeze identity')
    if freeze.get('update_allowed') is not False:
        raise FreezeViolation('this freeze cannot be updated in place')
    for name, expected in freeze['files'].items():
        path = (repository / name).resolve()
        if repository.resolve() not in path.parents or not path.is_file() or digest(path) != expected:
            raise FreezeViolation('frozen file changed or escaped: ' + name)
    for name, expected in freeze['source_guard'].items():
        path = (repository / name).resolve()
        if not path.is_file() or digest(path) != expected:
            raise FreezeViolation('product source drifted from the prepared candidate: ' + name)
    for name, expected in freeze['sealed_receipts'].items():
        path = (repository / name).resolve()
        if not path.is_file() or digest(path) != expected:
            raise FreezeViolation('sealed delivery receipt changed: ' + name)
    for name, expected in freeze['existing_baselines'].items():
        path = (repository / name).resolve()
        if not path.is_file() or digest(path) != expected:
            raise FreezeViolation('frozen output baseline changed: ' + name)
    if freeze.get('sealed_versions') != SEALED_VERSIONS:
        raise FreezeViolation('sealed contract versions differ from the reference set')
    return freeze


def source_drift(freeze):
    return sorted(name for name, expected in freeze['source_guard'].items()
                  if not (ROOT / name).is_file() or digest(ROOT / name) != expected)


def load_suite(repository=ROOT):
    suite = json.loads((HERE / 'cases.json').read_text(encoding='utf-8'))
    check_suite(suite, repository)
    return suite


def _require(condition, message):
    if not condition:
        raise FreezeViolation(message)


def check_suite(suite, repository=ROOT):
    _require(suite.get('schema') == SUITE_SCHEMA, 'unsupported suite schema')
    _require(suite.get('suite_identity') == SUITE_IDENTITY, 'unsupported suite identity')
    _require(suite.get('provenance') == PROVENANCE, 'suite provenance changed')
    _require(suite.get('threshold_ms') == THRESHOLD_MS, 'threshold changed')
    _require(suite.get('update_allowed') is False, 'suite update must stay disabled')
    cases = suite['cases']
    ids = [case['id'] for case in cases]
    _require(len(ids) == len(set(ids)), 'duplicate case id')
    covered = set()
    for case in cases:
        _require(case['adapter'] in ('formal_task', 'native_unit'), 'unknown adapter: ' + case['id'])
        _require(case['provenance'] == PROVENANCE, 'case provenance changed: ' + case['id'])
        _require(case['product_path'], 'case lacks a product path: ' + case['id'])
        _require(case['negative_control'] in ids and case['negative_control'] != case['id'],
                 'case lacks an independent negative control: ' + case['id'])
        _require(case['sources'], 'case lacks sources: ' + case['id'])
        source_names = [item['file'] for item in case['sources']]
        _require(len(source_names) == len(set(source_names)), 'duplicate source file: ' + case['id'])
        for name in source_names:
            path = (HERE / 'inputs' / name).resolve()
            _require(INPUTS.resolve() in path.parents and path.is_file(),
                     'input escaped the corpus or is missing: ' + name)
        expected = case['expected']
        _require(expected['sources'] == len(case['sources']), 'source count mismatch: ' + case['id'])
        _require(expected['sides'] == {
            side: sum(1 for item in case['sources'] if item['side'] == side)
            for side in ('target', 'baseline')}, 'side counts mismatch: ' + case['id'])
        _require(expected['case_identities'] ==
                 [[item['case'], item['execution']] for item in case['sources']],
                 'case identity record mismatch: ' + case['id'])
        for side in ('target', 'baseline'):
            bucket = expected[side]
            _require(bucket['frames'] == bucket['normal'] + bucket['anomaly'] + bucket['unknown'],
                     'incomplete denominator: ' + case['id'] + '/' + side)
            _require(bucket['unknown'] == 0 or any(item['status'] != 'observed'
                                                   for item in case['sources']),
                     'unknown denominator without an unavailable source: ' + case['id'])
        if case['adapter'] == 'formal_task' and all(item['run'] == 'main' for item in case['sources']):
            _require(expected['batches'] == len({(item['case'], item['execution'])
                                                 for item in case['sources']}),
                     'batch count mismatch: ' + case['id'])
        covered.update(case['tags'])
    missing = REQUIRED_TAGS - covered
    _require(not missing, 'coverage tags not exercised: ' + ', '.join(sorted(missing)))
    return suite


def cases_by_id(suite):
    return {case['id']: case for case in suite['cases']}


def bind_candidate(library=None, build=None, freeze=None):
    """Bind an explicit, source-complete native candidate; nothing else runs."""
    if not library:
        raise WaitingForCandidate(
            'no explicit G01-style candidate supplied; the default DLL and Python fallback are forbidden')
    path = Path(library).resolve()
    if path == default_library():
        raise FreezeViolation('the default library is not an independent source-bound candidate')
    sidecar = Path(build).resolve() if build else path.with_suffix(path.suffix + '.build.json')
    if not path.is_file() or not sidecar.is_file():
        raise WaitingForCandidate('candidate library or its existing native build sidecar is missing')
    receipt = json.loads(sidecar.read_text(encoding='utf-8'))
    if receipt.get('artifact_sha256') != digest(path):
        raise FreezeViolation('candidate bytes differ from the actual build receipt')
    sources = receipt.get('sources')
    _require(isinstance(sources, dict) and sources, 'candidate receipt has no production source set')
    required = {'analysis_unit.cpp', 'unit_comparison.cpp', 'unit_frame_matching.cpp',
                'unit_population.cpp', 'unit_scopes.cpp', 'unit_sources.cpp',
                'unit_work_evidence.cpp'}
    _require(required <= {Path(name).name for name in sources},
             'candidate does not bind the complete production units')
    for name, expected in sources.items():
        target = Path(name).resolve()
        _require((ROOT / 'native').resolve() in target.parents and target.is_file(),
                 'candidate source escapes native/: ' + str(name))
        _require(digest(target) == expected, 'candidate source snapshot is stale: ' + str(name))
    freeze = freeze or verify_freeze()
    drift = source_drift(freeze)
    _require(not drift, 'product source drifted from the prepared freeze: ' + ', '.join(drift))
    from perfsage import native_unit
    identity = native_unit.implementation_identity()
    if identity.get('abi') != 1 or identity.get('artifact_sha256') != receipt['artifact_sha256']:
        raise FreezeViolation('loaded native identity differs from the bound candidate')
    return dict(path=str(path), metadata_path=str(sidecar),
                artifact_sha256=receipt['artifact_sha256'],
                metadata_sha256=digest(sidecar), source_count=len(sources),
                compiler=receipt.get('compiler'), identity=identity)
