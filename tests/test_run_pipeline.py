"""Behavior at run-stage boundaries, including durable interrupted runs."""
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from dataclasses import FrozenInstanceError
from time import perf_counter

import pytest

from perfsage.synthetic_trace import write_trace
from perfsage.vnext import engine
from perfsage.vnext.run_pipeline import AnalysisContext, ValidatedAnalysis


STAGES = (
    '_parse_run_sources', '_prepare_run_facts', '_extract_run_evidence',
    '_investigate_run_evidence', '_validate_run_findings', '_persist_run_analysis',
)


def make_run(tmp_path):
    trace = tmp_path / 'target.trace'
    write_trace(trace, 2, 'running', 'target')
    return engine.create_run([trace], tmp_path / 'workspace', workers=1)


@pytest.mark.parametrize('stage', STAGES)
def test_stage_failure_is_durable_and_explicit_resume_retries(tmp_path, monkeypatch, stage):
    run = make_run(tmp_path)
    original = getattr(engine, stage)

    def fail(*args):
        raise RuntimeError('injected stage failure: ' + stage)

    monkeypatch.setattr(engine, stage, fail)
    with pytest.raises(RuntimeError, match='injected stage failure'):
        engine.analyze_run(run, workers=1)
    terminal = [row for row in engine.run_status(run)['stages'] if row['stage'] == 'analyze'][-1]
    assert terminal['status'] == 'failed'
    assert stage in terminal['error']
    assert not (run / 'analysis.json').exists()
    monkeypatch.setattr(engine, stage, original)
    recovered = engine.analyze_run(run, workers=1, resume=True)
    assert recovered['status'] == 'succeeded'
    assert (run / 'analysis.json').is_file()
    assert (run / 'reconciliation.json').is_file()
    assert (run / 'report.html').is_file()


def test_cancel_between_fact_preparation_and_evidence_does_not_publish_analysis(tmp_path, monkeypatch):
    run = make_run(tmp_path)
    prepare = engine._prepare_run_facts

    def cancel_after_prepare(*args):
        facts = prepare(*args)
        engine.request_cancel(run, 'after_fact_preparation')
        return facts

    monkeypatch.setattr(engine, '_prepare_run_facts', cancel_after_prepare)
    with pytest.raises(engine.AnalysisCancelled):
        engine.analyze_run(run, workers=1)
    terminal = [row for row in engine.run_status(run)['stages'] if row['stage'] == 'analyze'][-1]
    assert terminal['status'] == 'cancelled'
    assert not (run / 'analysis.json').exists()
    assert not (run / 'report.html').exists()
    monkeypatch.setattr(engine, '_prepare_run_facts', prepare)
    assert engine.analyze_run(run, workers=1, resume=True)['status'] == 'succeeded'


def test_completed_resume_skips_all_analysis_stages(tmp_path, monkeypatch):
    run = make_run(tmp_path)
    engine.analyze_run(run, workers=1)
    before = engine.read_json(run / 'analysis.json')

    def unexpected(*args):
        pytest.fail('successful matching resume must not repeat a stage')

    for name in STAGES:
        monkeypatch.setattr(engine, name, unexpected)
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
    for name in STAGES:
        monkeypatch.setattr(engine, name, unexpected)
    assert engine.analyze_run(run, workers=1, resume=True)['status'] == 'succeeded'
    assert (run / 'report.html').is_file()


@pytest.mark.parametrize('broken_at', [1, 2])
def test_broken_parse_pool_retries_only_unfinished_content_and_keeps_alias_order(tmp_path, monkeypatch, broken_at):
    run = tmp_path / 'workspace' / 'run'
    run.mkdir(parents=True)
    from perfsage.vnext.importer import digest
    paths = {}
    for name in ('a', 'b'):
        path = tmp_path / (name + '.ftrace')
        write_trace(path, 2, 'running', 'target' if name == 'a' else 'baseline')
        paths[name] = path
    sources = [dict(source_id=name, path=str(paths[original]),
                    sha256=digest(paths[original]), status='observed')
               for name, original in [('a', 'a'), ('b', 'b'), ('alias-a', 'a')]]
    # All aliases belong to this copy batch; only two distinct digests need
    # parser workers. Exercise real admission/copy validation, not pathless
    # entries which are intentionally excluded before pool execution.
    context = AnalysisContext(run, dict(run_id='run', sources=sources), {}, 3,
                              'python', 'fingerprint', None, perf_counter())
    submitted, retried, capacities = [], [], []
    raw = {'threads': {}}

    class BrokenPool:
        def __init__(self, **kwargs):
            capacities.append(kwargs['max_workers'])

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def submit(self, function, task):
            submitted.append(task[0]['source_id'])
            future = Future()
            if len(submitted) == broken_at:
                future.set_exception(BrokenProcessPool('worker stopped'))
            else:
                future.set_result((task[0], raw, dict(stage='parse', cache_hit=False)))
            return future

    def retry(task):
        retried.append(task[0]['source_id'])
        return task[0], {'threads': {}}, dict(stage='parse', cache_hit=False)

    monkeypatch.setattr(engine, 'discover_native_library', lambda: None)
    monkeypatch.setattr(engine, '_validated_source', lambda row: row)
    monkeypatch.setattr(engine, '_parse_cache_hit', lambda task: None)
    monkeypatch.setattr(engine, 'ProcessPoolExecutor', BrokenPool)
    monkeypatch.setattr(engine, 'as_completed', lambda futures: iter(futures))
    monkeypatch.setattr(engine, '_parse_source', retry)
    parsed = engine._parse_run_sources(context)
    assert submitted == ['a', 'b']
    assert capacities == [2]
    assert retried == (['a', 'b'] if broken_at == 1 else ['b'])
    assert [row[0]['source_id'] for row in parsed.parsed] == ['a', 'b', 'alias-a']
    assert parsed.parsed[0][1] is parsed.parsed[2][1]
    assert parsed.parsed[2][2]['shared_content'] is True
    assert parsed.parsed[2][2]['cache_reason'] == 'shared_content_identity'
    assert [row[0]['path'] for row in parsed.parsed] == [row['path'] for row in sources]
    assert all(path.is_file() for path in paths.values())
    assert not list((run / 'case-inputs').glob('*'))
    with pytest.raises(FrozenInstanceError):
        parsed.parsed = []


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
