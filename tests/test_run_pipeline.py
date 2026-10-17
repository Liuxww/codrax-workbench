"""Behavior at run-stage boundaries, including durable interrupted runs."""
from concurrent.futures.process import BrokenProcessPool
from time import perf_counter

import pytest

from perfsage.synthetic_trace import write_trace
from perfsage.vnext import engine
from perfsage import native_unit
from perfsage.vnext.run_pipeline import AnalysisContext, ValidatedAnalysis


STAGES = ((native_unit, 'execute'), (native_unit, 'reduce'), (engine, '_persist_run_analysis'))



def make_run(tmp_path):
    trace = tmp_path / 'target.trace'
    write_trace(trace, 2, 'running', 'target')
    return engine.create_run([trace], tmp_path / 'workspace', workers=1)


@pytest.mark.parametrize('owner,stage', STAGES)
def test_stage_failure_is_durable_and_explicit_resume_retries(tmp_path, monkeypatch, owner, stage):
    run = make_run(tmp_path)
    original = getattr(owner, stage)

    def fail(*args, **kwargs):
        raise RuntimeError('injected stage failure: ' + stage)

    monkeypatch.setattr(owner, stage, fail)
    with pytest.raises(RuntimeError, match='injected stage failure'):
        engine.analyze_run(run, workers=1)
    terminal = [row for row in engine.run_status(run)['stages'] if row['stage'] == 'analyze'][-1]
    assert terminal['status'] == 'failed'
    assert stage in terminal['error']
    assert not (run / 'analysis.json').exists()
    monkeypatch.setattr(owner, stage, original)
    recovered = engine.analyze_run(run, workers=1, resume=True)
    assert recovered['status'] == 'succeeded'
    assert (run / 'analysis.json').is_file()
    assert (run / 'reconciliation.json').is_file()
    assert (run / 'report.html').is_file()


def test_cancel_after_native_execution_does_not_publish_analysis(tmp_path, monkeypatch):
    run = make_run(tmp_path)
    execute = native_unit.execute

    def cancel_after_execute(*args, **kwargs):
        outcome = execute(*args, **kwargs)
        engine.request_cancel(run, 'after_native_execution')
        return outcome

    monkeypatch.setattr(native_unit, 'execute', cancel_after_execute)
    with pytest.raises(engine.AnalysisCancelled):
        engine.analyze_run(run, workers=1)
    terminal = [row for row in engine.run_status(run)['stages'] if row['stage'] == 'analyze'][-1]
    assert terminal['status'] == 'cancelled'
    assert not (run / 'analysis.json').exists()
    assert not (run / 'report.html').exists()
    monkeypatch.setattr(native_unit, 'execute', execute)
    assert engine.analyze_run(run, workers=1, resume=True)['status'] == 'succeeded'


def test_completed_resume_skips_all_analysis_stages(tmp_path, monkeypatch):
    run = make_run(tmp_path)
    engine.analyze_run(run, workers=1)
    before = engine.read_json(run / 'analysis.json')

    def unexpected(*args):
        pytest.fail('successful matching resume must not repeat a stage')

    for owner,name in STAGES:
        monkeypatch.setattr(owner, name, unexpected)
    assert engine.analyze_run(run, workers=1, resume=True) == before


def test_report_failure_keeps_completed_analysis_and_resume_repairs_report(tmp_path, monkeypatch):
    run = make_run(tmp_path)
    render = engine.render_run

    def fail_report(*args):
        raise RuntimeError('injected report failure')

    monkeypatch.setattr(engine, 'render_run', fail_report)
    with pytest.raises(RuntimeError, match='injected report failure'):
        engine.analyze_run(run, workers=1)
    # Persistence is intentionally not atomic with report generation. Preserve
    # the established recovery contract rather than discarding completed facts.
    assert engine.read_json(run / 'analysis.json')['status'] == 'succeeded'
    assert (run / 'reconciliation.json').is_file()
    assert not (run / 'report.html').exists()
    terminal = [row for row in engine.run_status(run)['stages'] if row['stage'] == 'analyze'][-1]
    assert terminal['status'] == 'failed'

    def unexpected(*args):
        pytest.fail('report repair must not repeat completed analysis stages')

    monkeypatch.setattr(engine, 'render_run', render)
    for owner,name in STAGES:
        monkeypatch.setattr(owner, name, unexpected)
    assert engine.analyze_run(run, workers=1, resume=True)['status'] == 'succeeded'
    assert (run / 'report.html').is_file()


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
