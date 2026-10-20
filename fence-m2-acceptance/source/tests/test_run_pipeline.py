"""Behavior at run-stage boundaries, including durable interrupted runs."""
from concurrent.futures.process import BrokenProcessPool
from time import perf_counter

import pytest

from perfsage.vnext import engine
from perfsage import native_unit
from perfsage.vnext.run_pipeline import AnalysisContext, ValidatedAnalysis


STAGES = ((native_unit, 'execute'), (native_unit, 'reduce'), (engine, '_persist_run_analysis'))


def test_persistence_accepts_catalog_contract_without_sqlite_or_inheritance(tmp_path, monkeypatch):
    events = []

    class Catalog:
        def stage(self, run_id, stage, status, artifact=None, error=None, elapsed_ms=None):
            events.append(('stage', run_id, status))

        def save_groups(self, run_id, groups):
            events.append(('groups', run_id, groups))

        def annotate_history(self, run_id, groups, selected_run_ids=None):
            return groups

    result = dict(status='succeeded', elapsed_ms=1, groups=[dict(id='group')])
    context = AnalysisContext(tmp_path, dict(run_id='run'), {}, 1, 'python',
                              'fingerprint', Catalog(), perf_counter())
    monkeypatch.setattr(engine, 'append_event', lambda *args, **kwargs: None)
    monkeypatch.setattr(engine, '_export_reconciliation',
                        lambda *args: events.append(('reconcile',)))
    monkeypatch.setattr(engine, 'render_run', lambda *args: events.append(('render',)))
    returned = engine._persist_run_analysis(context, ValidatedAnalysis(result, result['groups']))
    assert returned is result
    assert engine.read_json(tmp_path / 'analysis.json') == result
    assert events == [('groups', 'run', result['groups']), ('stage', 'run', 'succeeded'),
                      ('reconcile',), ('render',)]
