"""Diagnostics explain drift; they neither approve it nor replace frozen gates."""
import hashlib
from pathlib import Path
import runpy
import subprocess

import pytest

ROOT=Path(__file__).resolve().parents[1]


def test_diagnostic_reconstructs_original_hashes_without_modifying_frozen_files():
    paths=[ROOT/'tests/fixtures/report_adapter_refactor_golden.json',
           ROOT/'tests/fixtures/report_saved_explanations_4539b29.json']
    before={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    diagnose=runpy.run_path(str(ROOT/'scripts/diagnose_report_contracts.py'))['diagnose']
    result=diagnose()
    assert result['reference_payload_hashes_verified']
    assert len(result['cases'])==11
    assert result['frozen_files']==before
    assert {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}==before
    assert all('current_hash' in row and 'original_cause_diffs' in row for row in result['cases'])


def test_diagnostic_refuses_an_unverified_historical_reconstruction(monkeypatch):
    diagnose=runpy.run_path(str(ROOT/'scripts/diagnose_report_contracts.py'))['diagnose']
    # The changing adapter is not the historical oracle; even if it loads,
    # the stored provenance must independently reject its payload.
    source=(ROOT/'src/perfsage/vnext/legacy_report_adapter.py').read_bytes()
    monkeypatch.setattr(subprocess,'check_output',lambda *a,**kw:source)
    with pytest.raises(ValueError,match='historical reconstruction differs'):
        diagnose()
