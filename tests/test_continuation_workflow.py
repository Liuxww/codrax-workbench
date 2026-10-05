"""Continuation publication and recovery boundaries, independent of report UI."""
from copy import deepcopy

import pytest

from perfsage.synthetic_trace import write_trace
from perfsage.vnext import engine


def make_frontier_run(tmp_path):
    trace = tmp_path / 'target.trace'
    baseline = tmp_path / 'baseline.trace'
    write_trace(trace, 1, 'sleep', 'target')
    write_trace(baseline, 1, 'running', 'baseline')
    metrics = tmp_path / 'metrics.json'
    engine.write_json(metrics, {'records': [
        {'record_id': side, 'metric_kind': 'jank', 'metric_definition_id': 'j',
         'definition_revision': '1', 'side': side, 'count': count, 'sample_id': 's',
         'locations': [{'trace_id': source.name, 'thread_id': 10, 'unit': 'us',
                        'start': 1000001, 'end': 1000095}]}
        for side, source, count in [('target', trace, 1), ('baseline', baseline, 0)]
    ]})
    config = tmp_path / 'config.json'
    engine.write_json(config, {'budgets': {'max_investigation_nodes': 1},
                              'thresholds': {'sleep_wakeup_min_duration_us': 0}})
    run = engine.create_run([trace], tmp_path / 'workspace', baseline=[baseline],
                            metrics=metrics, config_path=config, workers=1)
    result = engine.analyze_run(run, workers=1)
    assert engine._select_continuation_candidates(result['findings'], None)
    return run, result


def test_candidate_filter_preserves_order_and_fact_identity():
    def finding(identity, status, frontier):
        return {'observation_id': identity, 'result': {
            'wakeup_source_graph': {'status': status, 'frontier': frontier}}}
    rows = [finding('b', 'budget_exhausted', [1]),
            finding('empty', 'budget_exhausted', []),
            finding('a', 'budget_exhausted', [2]),
            finding('done', 'observed_sources', [3])]
    selected = engine._select_continuation_candidates(rows, ['a', 'b', 'a'])
    assert selected == [rows[0], rows[2]]
    assert selected[0] is rows[0] and selected[1] is rows[2]
    with pytest.raises(ValueError, match='no resumable wakeup frontier: done, empty'):
        engine._select_continuation_candidates(rows, ['empty', 'done'])
    with pytest.raises(ValueError, match='no budget-exhausted'):
        engine._select_continuation_candidates(rows[1:2], None)


@pytest.mark.parametrize('budget', [True, False, 0, -1])
def test_invalid_budget_does_not_parse_or_publish(tmp_path, monkeypatch, budget):
    run = tmp_path / 'run'
    engine.write_json(run / 'import.json', {'run_id': 'r'})
    engine.write_json(run / 'analysis.json', {'run_id': 'r', 'findings': []})
    before = (run / 'analysis.json').read_bytes()
    monkeypatch.setattr(engine, '_parse_cache_hit', lambda *args: pytest.fail('must not parse'))
    with pytest.raises(ValueError, match='positive integer'):
        engine._continue_investigation(run, additional_nodes=budget)
    assert (run / 'analysis.json').read_bytes() == before
    assert not (run.parent / 'fact-query-cache.sqlite').exists()


@pytest.mark.parametrize('target_only', [False, True])
def test_cancel_after_query_keeps_previous_generation_and_explicit_continue_recovers(tmp_path, monkeypatch, target_only):
    run, first = make_frontier_run(tmp_path)
    before = (run / 'analysis.json').read_bytes()
    observation_ids = ([next(row['observation_id'] for row in first['findings']
                             if row['side'] == 'target')] if target_only else None)
    query = engine.query_snapshot
    calls = []

    def query_then_cancel(*args, **kwargs):
        calls.append(args[1][0])
        facts = query(*args, **kwargs)
        engine.request_cancel(run, 'after_frontier_query')
        return facts

    monkeypatch.setattr(engine, 'query_snapshot', query_then_cancel)
    checkpoint = 'continue_investigation_recompute' if target_only else 'continue_investigation'
    with pytest.raises(engine.AnalysisCancelled, match='during ' + checkpoint):
        engine.continue_investigation(run, additional_nodes=4, observation_ids=observation_ids)
    assert (run / 'analysis.json').read_bytes() == before
    terminal = engine.run_status(run)['stages'][-1]
    assert terminal['stage'] == 'continue_investigation' and terminal['status'] == 'cancelled'
    monkeypatch.setattr(engine, 'query_snapshot', query)
    recovered = engine.continue_investigation(run, additional_nodes=4, observation_ids=observation_ids)
    assert recovered['analysis_generation'] == first.get('analysis_generation', 1) + 1
    assert recovered['continuations'][-1]['status'] == 'succeeded'
    if target_only:
        # An unrelated exhausted frontier remains a limitation, not a partial
        # status for the successfully completed requested continuation.
        assert 'wakeup_graph_budget_exhausted_frontier_saved' in recovered['limitations']
    assert len(calls) == 1
    assert any(row['cache_hit'] for row in recovered['stage_metrics']
               if row['stage'] == 'deep_query_continue')


def test_render_failure_retains_published_generation_and_can_be_repaired(tmp_path, monkeypatch):
    run, first = make_frontier_run(tmp_path)
    before_report = (run / 'report.html').read_bytes()
    render = engine.render_run

    def fail_render(*args):
        raise RuntimeError('report failure after publication')

    monkeypatch.setattr(engine, 'render_run', fail_render)
    with pytest.raises(RuntimeError, match='after publication'):
        engine.continue_investigation(run, additional_nodes=4)
    published = engine.read_json(run / 'analysis.json')
    assert published['analysis_generation'] == first.get('analysis_generation', 1) + 1
    assert published['continuations'][-1]['status'] == 'succeeded'
    assert engine.read_json(run / 'reconciliation.json')['run_id'] == published['run_id']
    assert (run / 'report.html').read_bytes() == before_report
    monkeypatch.setattr(engine, 'render_run', render)
    render(run)
    assert engine.read_json(run / 'analysis.json')['analysis_generation'] == 2
    assert (run / 'report.html').is_file()


@pytest.mark.parametrize('stage', ['_recompute_continuation_findings', '_rebuild_continuation_aggregates'])
def test_recompute_failure_does_not_publish_and_retry_reuses_frontier_queries(tmp_path, monkeypatch, stage):
    run, first = make_frontier_run(tmp_path)
    before = (run / 'analysis.json').read_bytes()
    original = getattr(engine, stage)

    def fail(*args):
        raise RuntimeError('recompute failed before publication')

    monkeypatch.setattr(engine, stage, fail)
    with pytest.raises(RuntimeError, match='before publication'):
        engine.continue_investigation(run, additional_nodes=4)
    assert (run / 'analysis.json').read_bytes() == before
    monkeypatch.setattr(engine, stage, original)
    monkeypatch.setattr(engine, 'query_snapshot', lambda *args: pytest.fail('retry must reuse saved facts'))
    recovered = engine.continue_investigation(run, additional_nodes=4)
    assert recovered['analysis_generation'] == first.get('analysis_generation', 1) + 1
    assert len(recovered['continuations']) == 1


def test_token_rejection_keeps_source_validation_before_integrity_check(tmp_path, monkeypatch):
    run, result = make_frontier_run(tmp_path)
    finding = engine._select_continuation_candidates(result['findings'], None)[0]
    finding['result']['continuation']['continuation_token'] = 'tampered'
    engine.write_json(run / 'analysis.json', result)
    before = (run / 'analysis.json').read_bytes()
    parse = engine._parse_cache_hit
    order = []

    def record_parse(*args):
        order.append('parse')
        return parse(*args)

    monkeypatch.setattr(engine, '_parse_cache_hit', record_parse)
    monkeypatch.setattr(engine, 'query_snapshot', lambda *args: pytest.fail('token must reject query'))
    with pytest.raises(ValueError, match='token integrity'):
        engine.continue_investigation(run, additional_nodes=4)
    assert order == ['parse']
    assert (run / 'analysis.json').read_bytes() == before


def test_multiple_frontiers_share_source_facts_and_keep_independent_budgets(tmp_path, monkeypatch):
    run, result = make_frontier_run(tmp_path)
    finding = engine._select_continuation_candidates(result['findings'], None)[0]
    second = deepcopy(finding)
    second['observation_id'] = 'second-frontier'
    second['result'].pop('continuation')  # Saved graphs predating tokens remain resumable.
    candidates = [finding, second]
    parse = engine._parse_cache_hit
    query = engine.query_snapshot
    loads = []
    queries = []

    def record_parse(*args):
        loads.append(args)
        return parse(*args)

    def record_query(raw, batch, backend):
        queries.append((raw, batch[0]))
        return query(raw, batch, backend)

    monkeypatch.setattr(engine, '_parse_cache_hit', record_parse)
    monkeypatch.setattr(engine, 'query_snapshot', record_query)
    priors = [row['result']['wakeup_source_graph'] for row in candidates]
    evidence = engine._resume_investigation_frontiers(
        run, engine.read_json(run / 'import.json'), result, candidates, 4)
    assert len(loads) == 1 and len(queries) == 2
    assert queries[0][0] is queries[1][0]
    for (_, request), prior in zip(queries, priors):
        assert request['resume_wakeup_graph'] is prior
        assert request['max_wakeup_nodes'] == len(prior['nodes']) + 4
        assert request['start_time_us'] == finding['start_ns'] // 1000
        assert request['end_time_us'] == max(finding['start_ns'] // 1000 + 1, finding['end_ns'] // 1000)
    assert [row['observation_id'] for row in evidence.observations] == [finding['observation_id'], 'second-frontier']
    assert all(row['remaining_frontier'] == 0 for row in evidence.observations)


def test_continuation_publishes_the_same_formal_population_projection(tmp_path, monkeypatch):
    run, _ = make_frontier_run(tmp_path)
    validate = engine._validate_population_findings
    populations = []

    def capture(*args):
        population = validate(*args)
        populations.append(population)
        return population

    monkeypatch.setattr(engine, '_validate_population_findings', capture)
    result = engine.continue_investigation(run, additional_nodes=4)
    assert len(populations) == 1
    assert result['hypothesis_validation'] == populations[0].hypothesis_validation
    assert result['impact_attribution'] == populations[0].impact_attribution
    assert result['cross_frame_patterns'] == populations[0].cross_frame_patterns


def test_llm_candidates_stay_separate_on_run_rerun_and_continuation(tmp_path, monkeypatch):
    from perfsage.vnext import llm_runner
    monkeypatch.setenv('PERFSAGE_SYNTHETIC_LLM_KEY','synthetic')
    config=dict(enabled=True,max_deterministic_explained_ratio=1,
                endpoints=[dict(id='test',url='https://example.com/api',model='test',
                                api_key_env='PERFSAGE_SYNTHETIC_LLM_KEY')])
    generation=['旧候选']
    monkeypatch.setattr(llm_runner,'ask',lambda *args:dict(
        conclusion=generation[0],evidence_ids=['scheduler'],reason='仅引用调度事实',
        source='llm',evidence_status='candidate',endpoint_id='test'))
    monkeypatch.setattr(engine,'resolve_llm_frames',lambda rows,_config:llm_runner.resolve_frames(rows,config))
    run,first=make_frontier_run(tmp_path)

    def check(result, expected):
        targets=[row for row in result['findings'] if row['side']=='target']
        assert targets and any(row.get('llm_candidates') for row in targets)
        for row in targets:
            if not row.get('llm_candidates'):continue
            assert [candidate['conclusion'] for candidate in row['llm_candidates']]==[expected]
            assert all(h.get('source')!='llm' and h['mechanism']!='llm_candidate'
                       for h in row['hypotheses'])
            assert all(candidate['status']=='candidate' for candidate in row['llm_candidates'])
        assert all(group['mechanism']!='llm_candidate' for group in result['groups'])
        assert all(row.get('mechanism')!='llm_candidate'
                   for row in result['impact_attribution'].get('problems',[]))

    check(first,'旧候选')
    rerun=engine.analyze_run(run,workers=1)
    check(rerun,'旧候选')
    roots={row['observation_id']:row['hypotheses'] for row in first['findings']}
    assert {row['observation_id']:row['hypotheses'] for row in rerun['findings']}==roots
    generation[0]='续查候选'
    continued=engine.continue_investigation(run,additional_nodes=4)
    check(continued,'续查候选')
    # Next continuation with fallback disabled must remove the previous generation.
    disabled=dict(config,enabled=False)
    monkeypatch.setattr(engine,'resolve_llm_frames',lambda rows,_config:llm_runner.resolve_frames(rows,disabled))
    engine._recompute_continuation_findings(run,continued,{})
    assert all(not row.get('llm_candidates') and not row.get('llm_resolution') for row in continued['findings'])
