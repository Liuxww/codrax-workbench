"""Behavior at run-stage boundaries, including durable interrupted runs."""
from concurrent.futures.process import BrokenProcessPool
from time import perf_counter

import pytest

from perfsage.vnext import engine
from perfsage import native_unit
from perfsage.vnext.run_pipeline import AnalysisContext, ValidatedAnalysis


STAGES = ((native_unit, 'execute'), (native_unit, 'reduce'), (engine, '_persist_run_analysis'))













@pytest.mark.parametrize('broken_at', [1, 2])
def test_failed_native_worker_resumes_only_uncommitted_cases(tmp_path, monkeypatch, broken_at):
    from test_case_execution_pipeline import make_run as make_case_run
    run,traces=make_case_run(tmp_path)
    execute=native_unit.execute
    calls=[];source_order=[]
    def stopped(request, **options):
        calls.append(request['unit_identity'])
        source_order.extend(row['source_id'] for row in request['manifest']['sources'])
        if len(calls)==broken_at:raise BrokenProcessPool('worker stopped')
        return execute(request,**options)
    monkeypatch.setattr(native_unit,'execute',stopped)
    with pytest.raises(BrokenProcessPool,match='worker stopped'):
        engine.analyze_run(run,workers=1)
    assert not (run/'analysis.json').exists()
    completed=calls[:-1];pending=calls[-1]
    before=len(calls)
    def continued(request,**options):
        calls.append(request['unit_identity'])
        source_order.extend(row['source_id'] for row in request['manifest']['sources'])
        return execute(request,**options)
    monkeypatch.setattr(native_unit,'execute',continued)
    result=engine.analyze_run(run,workers=1,resume=True)
    assert result['status']=='succeeded'
    assert pending in calls[before:]
    assert not set(completed)&set(calls[before:])
    assert result['case_batch_execution']['completed']==2
    assert all(path.is_file() for path in traces)
    manifest=engine.read_json(run/'import.json')
    actual=[row['source_id'] for row in result['sources']]
    assert actual==list(dict.fromkeys(source_order))  # Ordered case receipts, including both roles.
    assert set(actual)=={row['source_id'] for row in manifest['sources']}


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
