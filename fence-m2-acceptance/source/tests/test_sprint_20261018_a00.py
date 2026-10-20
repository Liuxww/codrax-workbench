"""A00 coordination integrity, not native/business or whole-sprint acceptance."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('a00_audit', ROOT / 'scripts/audit_sprint_20261018_a00.py')
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


def ledger():
    return json.loads((ROOT / AUDIT.SPRINT / 'ledger.json').read_text(encoding='utf-8'))


def test_live_task_registry_and_public_document_navigation():
    result = AUDIT.audit(ROOT)
    assert result['validation_errors'] == []
    assert result['missing_document_links'] == []
    assert result['tasks'] == 18


def test_registry_rejects_duplicate_claim_and_false_completion():
    value = ledger()
    value['tasks'][1].update(claim='confirmed', owned_files=value['tasks'][0]['owned_files'][:1])
    value['tasks'][2].update(state='implemented', delivery_evidence=[])
    errors = AUDIT.validate_ledger(ROOT, value)
    assert any('ownership conflict' in item for item in errors)
    assert any('completed without delivery evidence' in item for item in errors)


def test_registry_rejects_missing_evidence_and_unacknowledged_handoff():
    value = ledger()
    value['tasks'][1]['existing_evidence'] = [{'path': 'does-not-exist'}]
    value['tasks'][1]['owned_files'] = ['AGENTS.md']
    errors = AUDIT.validate_ledger(ROOT, value)
    assert any('missing file' in item for item in errors)
    assert any('unconfirmed file ownership' in item for item in errors)


@pytest.mark.parametrize('value', ['../secret', '/tmp/secret', 'F:/secret', 'docs\\secret'])
def test_registry_never_accepts_paths_outside_the_repository(value):
    with pytest.raises(ValueError):
        AUDIT.local_path(ROOT, value)


def test_registry_rejects_missing_or_duplicate_tasks_and_bad_dependencies():
    value = ledger()
    value['tasks'][1] = copy.deepcopy(value['tasks'][0])
    value['tasks'][2]['depends_on'] = ['A99']
    errors = AUDIT.validate_ledger(ROOT, value)
    assert 'exactly A00..A17 required' in errors
    assert any('invalid dependencies' in item for item in errors)


def test_document_audit_reports_missing_local_links_and_preserves_external_links(tmp_path):
    (tmp_path / 'ok.md').write_text('ok', encoding='utf-8')
    (tmp_path / 'index.md').write_text(
        '[existing](ok.md#part) [missing](absent.md) [web](https://example.invalid/page) [anchor](#part)',
        encoding='utf-8')
    assert AUDIT.missing_document_links(tmp_path, ['index.md']) == [
        {'document': 'index.md', 'target': 'absent.md', 'line': 1}]
