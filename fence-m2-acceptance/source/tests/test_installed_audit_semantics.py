"""Audit normalization must distinguish run/storage identity from business data."""
from pathlib import Path
import runpy


def semantic(value):
    script = Path(__file__).resolve().parents[1]/'scripts/verify_workbench_installed.py'
    return runpy.run_path(str(script))['semantic'](value)


def test_storage_offsets_and_current_run_alias_do_not_change_business_output():
    def result(identity, offset):
        return dict(run_id=identity, analysis_fingerprint='fingerprint-'+identity,
                    _codrax_index={'pool_start': offset},
                    _codrax_index_start=str(offset),
                    deep_investigation_plan={'history_dataset_id': identity,
                                             'history_evidence_snapshot': 'fingerprint-'+identity},
                    findings=[dict(root_cause='shader', duration_ns=17)])
    assert semantic(result('console', 20)) == semantic(result('direct', 40))


def test_historical_selection_and_causal_measurements_are_not_normalized_away():
    a = dict(run_id='current', deep_investigation_plan={'history_dataset_id': 'history-a'},
             findings=[dict(root_cause='shader', duration_ns=17)])
    b = dict(a, deep_investigation_plan={'history_dataset_id': 'history-b'})
    assert semantic(a) != semantic(b)
    assert semantic(a) != semantic(dict(a, findings=[dict(root_cause='shader', duration_ns=18)]))
