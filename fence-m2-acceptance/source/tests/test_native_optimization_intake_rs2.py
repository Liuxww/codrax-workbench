"""Agent 4 production input/freeze contracts; run after all RS2 work is integrated."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.optimization_evidence_input import freeze_sources, evidence_identities
from perfsage.vnext.run_admission import create_run
from perfsage.vnext.run_identity import _analysis_fingerprint
from test_aosp16_native_p1 import trace
from test_native_parallel_1_sources_scopes import _config
from test_native_optimization_evidence import context as reviewed_context, proposal, execute


def admit(tmp_path, *, bundle=False, mutate=None):
    path = trace(tmp_path, 'endCapture', render=True).resolve()
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    binding = dict(source_id='source-rs2-intake', sha256=sha, side='target')
    evidence = reviewed_context(tmp_path, binding)
    # Exercise production identity binding, not test-side finding mutation.
    del evidence['source_id']; del evidence['trace_sha256']
    metadata = dict(data_directory=str(tmp_path.resolve()))
    if bundle:
        data = json.dumps(dict(schema='optimization-evidence-bundle/1',
            trace_sha256=sha, evidence=evidence), ensure_ascii=False).encode('utf8')
        (tmp_path/'evidence.json').write_bytes(data)
        metadata['optimization_evidence_ref'] = dict(path='evidence.json', sha256=hashlib.sha256(data).hexdigest())
    else: metadata['optimization_evidence'] = evidence
    if mutate: mutate(metadata, evidence)
    config = _config(); config['frame_platform'] = 'aosp'
    config['source_contexts'] = {str(path): metadata}
    run = create_run([str(path)], tmp_path/'runs', run_id='intake', backend='python', workers=1,
        source_bindings={str(path): binding}, analysis_config=config)
    manifest = json.loads((run/'import.json').read_text(encoding='utf8'))
    return run, manifest, evidence


def frozen_context(source):
    asset = source['optimization_evidence_asset']
    data = Path(asset['path']).read_bytes()
    assert hashlib.sha256(data).hexdigest() == asset['sha256'] and len(data) == asset['bytes']
    return json.loads(data.decode('utf8'))['context']


@pytest.mark.parametrize('bundle', [False, True])
def test_production_admission_freezes_actual_metadata_and_source_bytes(tmp_path, bundle):
    run, manifest, original = admit(tmp_path, bundle=bundle)
    source = manifest['sources'][0]
    assert source['optimization_evidence_intake']['status'] == 'frozen'
    assert 'optimization_evidence' not in source
    frozen = frozen_context(source)
    assert frozen['source_id'] == source['source_id']
    assert frozen['trace_sha256'] == source['sha256']
    copied = Path(frozen['enablement_site']['snapshot_path'])
    assert run in copied.parents
    assert copied.read_bytes() == Path(original['enablement_site']['snapshot_path']).read_bytes()
    assert hashlib.sha256(copied.read_bytes()).hexdigest() == frozen['enablement_site']['sha256']


def test_actual_production_analysis_uses_frozen_evidence_and_preserves_primary(tmp_path):
    from perfsage.vnext.engine import analyze_run
    run, _, evidence = admit(tmp_path)
    # Once admitted, original transport files are no longer needed for analysis.
    Path(evidence['enablement_site']['snapshot_path']).unlink()
    result = analyze_run(run, workers=1, backend='python')
    ready = proposal(result, 'capture_disable')
    assert ready['research_level'] == 2 and ready['source_content_verified']
    assert not ready['device_source_location_verified']
    assert (run/'report.html').is_file()
    for finding in result['findings']:
        assert finding['primary_conclusion'] == finding['hypotheses'][0]


@pytest.mark.parametrize('bundle', [False, True])
def test_resume_reuses_frozen_input_without_reopening_originals(tmp_path, bundle):
    run, manifest, evidence = admit(tmp_path, bundle=bundle)
    Path(evidence['enablement_site']['snapshot_path']).unlink()
    if bundle: (tmp_path/'evidence.json').unlink()
    source = dict(manifest['sources'][0]); before = deepcopy(source['optimization_evidence_asset'])
    source.pop('optimization_evidence_asset'); source.pop('optimization_evidence_intake')
    freeze_sources(run, [source], manifest['config']['source_contexts'])
    assert source['optimization_evidence_asset'] == before
    assert source['optimization_evidence_intake'] == manifest['sources'][0]['optimization_evidence_intake']


def test_missing_frozen_auxiliary_does_not_fail_the_production_analysis(tmp_path):
    from perfsage.vnext.engine import analyze_run
    run, manifest, _ = admit(tmp_path)
    Path(manifest['sources'][0]['optimization_evidence_asset']['path']).unlink()
    result = analyze_run(run, workers=1, backend='python')
    candidate = proposal(result, 'capture_disable')
    assert candidate['research_level'] == 1
    assert candidate['solution_evidence_reason'] == 'evidence_frozen_asset_unavailable_or_changed'
    assert result.get('execution_status', result['status']) not in ('failed', 'cancelled')


def test_source_copy_preserves_crlf_exactly(tmp_path):
    def change(_, evidence):
        site = evidence['enablement_site']; path = Path(site['snapshot_path'])
        path.write_bytes(b'# frozen harness\r\nsetprop debug.hwui.capture_skp_enabled true\r\n')
        site['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    _, manifest, _ = admit(tmp_path, mutate=change)
    site = frozen_context(manifest['sources'][0])['enablement_site']
    assert hashlib.sha256(Path(site['snapshot_path']).read_bytes()).hexdigest() == site['sha256']
    assert b'\r\n' in Path(site['snapshot_path']).read_bytes()


@pytest.mark.parametrize('mode', ['escape', 'missing', 'bad_hash', 'conflict', 'ambiguous'])
def test_bad_auxiliary_input_is_visible_without_marking_trace_failed(tmp_path, mode):
    def change(metadata, evidence):
        if mode == 'escape': evidence['enablement_site']['snapshot_path'] = '../outside.cpp'
        elif mode == 'missing': evidence['enablement_site']['snapshot_path'] = 'not-present.cpp'
        elif mode == 'bad_hash': evidence['enablement_site']['sha256'] = '0'*64
        elif mode == 'conflict': evidence['source_id'] = 'source-another'
        else: metadata['optimization_evidence_ref'] = dict(path='missing.json', sha256='0'*64)
    _, manifest, _ = admit(tmp_path, mutate=change)
    source = manifest['sources'][0]
    assert source['status'] == 'observed'
    assert 'optimization_evidence' not in source
    assert source['optimization_evidence_intake']['status'] == 'unavailable'
    assert source['optimization_evidence_intake']['reason']


def test_evidence_is_part_of_analysis_identity_without_changing_trace_identity(tmp_path):
    _, manifest, _ = admit(tmp_path)
    before = _analysis_fingerprint(manifest, 'python')
    altered = deepcopy(manifest)
    altered['sources'][0]['optimization_evidence_asset']['sha256'] = '0'*64
    assert _analysis_fingerprint(altered, 'python') != before
    assert altered['sources'][0]['sha256'] == manifest['sources'][0]['sha256']
    assert evidence_identities([dict(source_id='s', sha256='a'*64)]) == []


def test_cancelled_input_does_not_become_optional_unknown(tmp_path):
    with pytest.raises(native_unit.NativeUnitCancelled):
        freeze_sources(tmp_path, [dict(path='unused', source_id='s')], cancelled=lambda: True)


def test_mode_transport_alias_is_only_an_input_binding(tmp_path):
    run, manifest, _ = admit(tmp_path)
    source = dict(manifest['sources'][0]); source.pop('optimization_evidence_asset'); source.pop('optimization_evidence_intake')
    original = manifest['config']['source_contexts'][source['path']]
    freeze_sources(run, [source], {'https://fixture.invalid/trace': original},
        aliases={source['path']: ['https://fixture.invalid/trace']})
    assert source['optimization_evidence_intake']['status'] == 'frozen'
    assert frozen_context(source)['source_id'] == source['source_id']


def test_multiple_transport_aliases_cannot_select_conflicting_evidence(tmp_path):
    run, manifest, _ = admit(tmp_path)
    source = dict(manifest['sources'][0]); source.pop('optimization_evidence_asset'); source.pop('optimization_evidence_intake')
    a = manifest['config']['source_contexts'][source['path']]; b = deepcopy(a)
    b['optimization_evidence']['setting']['value'] = 'false'
    freeze_sources(run, [source], {'a': a, 'b': b}, aliases={source['path']: ['a', 'b']})
    assert source['optimization_evidence_intake']['reason'] == 'evidence_source_context_ambiguous'
    assert 'optimization_evidence' not in source


@pytest.mark.parametrize('body,line', [
    (b'// continued\\\nProperties::waitForGpuCompletion = true;\n', 2),
    (b'// continued\\ \t\nProperties::waitForGpuCompletion = true;\n', 2),
    (b'#if 0\nProperties::waitForGpuCompletion = true;\n#endif\n', 2),
    (b'const char* x = R"(\nProperties::waitForGpuCompletion = true;\n)";\n', 2),
    (b'"""\nProperties::waitForGpuCompletion = true;\n"""\n', 2),
    (b'\\u002f\\u002f hidden\nProperties::waitForGpuCompletion = true;\n', 2),
    (b'// invalid \xff\nProperties::waitForGpuCompletion = true;\n', 2),
    (b'// nul \x00\nProperties::waitForGpuCompletion = true;\n', 2),
])
def test_shared_native_verifier_does_not_promote_apparent_inactive_code(tmp_path, body, line):
    def mutate(context):
        site = context['enablement_site']; path = Path(site['snapshot_path'])
        path.write_bytes(body); site['line'] = line
        site['sha256'] = hashlib.sha256(body).hexdigest()
    candidate = proposal(execute(tmp_path, recipe='forced_sync_disable', mutate=mutate), 'forced_sync_disable')
    assert candidate['research_level'] == 1
    assert not candidate.get('source_content_verified', False)
