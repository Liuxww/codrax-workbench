"""S01: native proposal contracts, using existing synthetic Trace fixtures."""
from copy import deepcopy
from pathlib import Path

import pytest

from test_native_optimization_evidence import execute, findings, proposal


@pytest.mark.parametrize('recipe', ['capture_disable', 'forced_sync_disable'])
def test_s01_replay_keeps_identity_root_and_upstream_separate(tmp_path, recipe):
    first = execute(tmp_path, recipe=recipe)
    second = execute(tmp_path, recipe=recipe)
    a, b = proposal(first, recipe), proposal(second, recipe)
    assert a == b
    assert a['readiness'] == 'ready_for_implementation'
    assert a['status'] == 'proposed' and a['research_level'] == 2
    assert a['component_locations'][0]['role'] == 'upstream_reference'
    assert a['component_locations'][0]['applicability'] == 'upstream_reference_not_device_change_location'
    assert a['component_locations'][-1]['role'] == 'verified_enablement_site'
    assert a['component_locations'][-1]['repository'] == 'fixture-performance-harness'
    assert a['expected_effect']['estimated_gain_ns'] is None
    assert not a['device_source_location_verified'] and not a['code_change_approved']
    assert all(c['status'] != 'unknown' for c in a['preconditions'])
    assert a['source_content_verified'] is True
    assert a['kind'] == ('configuration' if recipe == 'capture_disable' else 'code')
    expected = {'trace_evidence_binding', 'thread_lifetime_and_scope',
                'reviewed_build_mapping', 'business_completion_contract', 'source_content'}
    assert expected <= {c['condition'] for c in a['preconditions']}
    assert [f['primary_conclusion'] for f in findings(first)] == [f['primary_conclusion'] for f in findings(second)]


@pytest.mark.parametrize('mutate,reason', [
    (lambda c: c['build']['components'][0].pop('mapping_evidence'), 'reviewed_component_mapping_missing'),
    (lambda c: c.update(source_id='other-source'), 'trace_evidence_identity_mismatch'),
    (lambda c: c['scope'].update(thread_id=999), 'evidence_scope_or_thread_lifetime_mismatch'),
    (lambda c: c['scope'].update(incarnation=2), 'evidence_scope_or_thread_lifetime_mismatch'),
    (lambda c: c.pop('enablement_site'), 'actual_change_location_missing'),
    (lambda c: c['intent'].update(required_outputs=['skp']), 'diagnostic_output_or_completion_contract_unknown'),
])
def test_s01_missing_condition_never_promotes_or_changes_primary(tmp_path, mutate, reason):
    complete = execute(tmp_path)
    missing = execute(tmp_path, mutate=mutate)
    p = proposal(missing, 'capture_disable')
    assert p['status'] == 'candidate' and p['research_level'] == 1
    assert p['readiness'] == 'conditions_required' and p['unresolved_gaps']
    assert p['solution_evidence_reason'] == reason
    assert p['component_locations'][0]['role'] == 'upstream_reference'
    assert len(p['component_locations']) == 1 and 'code_changes' not in p
    assert all(c['status'] == 'unknown' for c in p['preconditions']
               if c['condition'] not in {'admitted_native_mechanism', 'pattern_specific_witness'})
    assert p['source_content_verified'] is False and p['kind'] == 'code'
    # Compare the actual native primary and measurement, not only its label.
    for a, b in zip(list(findings(complete)), list(findings(missing)), strict=True):
        for key in ('primary_conclusion', 'hypotheses', 'start_ns', 'end_ns', 'states_ns'):
            assert a.get(key) == b.get(key)


def test_s01_evidence_revision_changes_id_but_snapshot_relocation_does_not(tmp_path):
    first = deepcopy(proposal(execute(tmp_path), 'capture_disable'))

    def relocate(c):
        old = Path(c['enablement_site']['snapshot_path'])
        new = tmp_path / 'relocated-source.txt'
        new.write_bytes(old.read_bytes())
        c['enablement_site']['snapshot_path'] = str(new)

    relocated = proposal(execute(tmp_path, mutate=relocate), 'capture_disable')
    changed = proposal(execute(tmp_path, mutate=lambda c: c['intent'].update(evidence_ref='revised-contract')), 'capture_disable')
    assert first['proposal_id'] == relocated['proposal_id']
    assert first['solution_evidence_digest'] == relocated['solution_evidence_digest']
    assert changed['proposal_id'] != first['proposal_id']
    assert changed['solution_evidence_digest'] != first['solution_evidence_digest']
    assert first['status'] == 'proposed'  # Old saved object remains unchanged.


def test_s01_upstream_emitter_bytes_are_not_an_actual_enablement_change(tmp_path):
    import hashlib

    def upstream_only(c):
        site = c['enablement_site']
        snapshot = Path(site['snapshot_path'])
        snapshot.write_bytes(b'// synthetic upstream emitter\nATRACE_NAME("endCapture");\n')
        site.update(repository=c['build']['components'][0]['repository'],
                    commit=c['build']['components'][0]['commit'],
                    path='libs/hwui/pipeline/skia/SkiaPipeline.cpp',
                    symbol='endCapture', sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest())

    p = proposal(execute(tmp_path, mutate=upstream_only), 'capture_disable')
    assert p['readiness'] == 'conditions_required'
    assert p['solution_evidence_reason'] == 'enablement_expression_not_reviewed'
    assert p['source_content_verified'] is False
    assert [x['role'] for x in p['component_locations']] == ['upstream_reference']
