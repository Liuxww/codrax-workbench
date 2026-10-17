"""Formal coverage, lossless grouping and run-completeness projection contracts."""
from copy import deepcopy

import pytest

from perfsage.vnext import engine
from perfsage.vnext.cross_frame import hypothesis_signature
from perfsage.synthetic_trace import write_trace


def finding(identity, *, side='target', kind='jank', selected=True, count=1, duration=10):
    return dict(observation_id=identity, side=side, metric_kind=kind,
                selection={'selected': selected}, count=count, start_ns=0, end_ns=duration,
                hypotheses=[], validation_hypotheses=[])


def test_formal_coverage_keeps_candidate_diagnostics_and_complete_matrix_only():
    rows = [finding('a'), finding('b'), finding('reference', side='baseline'),
            finding('control', kind='jank_control'), finding('unselected', selected=False)]
    candidate_unexplained = ['unselected']
    candidate = dict(
        hypotheses=[{'id': 'complete', 'validation_complete': True, 'signature_key': 's'},
                    {'id': 'pending', 'validation_complete': False, 'signature_key': 'p'}],
        matrix=[{'hypothesis_id': 'complete', 'observation_id': 'a', 'side': 'target', 'status': 'supported'},
                {'hypothesis_id': 'complete', 'observation_id': 'a', 'side': 'target', 'status': 'supported'},
                {'hypothesis_id': 'complete', 'observation_id': 'reference', 'side': 'baseline', 'status': 'supported'},
                {'hypothesis_id': 'complete', 'observation_id': 'b', 'side': 'target', 'status': 'refuted'},
                {'hypothesis_id': 'pending', 'observation_id': 'b', 'side': 'target', 'status': 'supported'}],
        explained_target_frames=2, unexplained_target_observation_ids=candidate_unexplained, coverage_ratio=1)
    complete, ids, signatures = engine._complete_validation_hypotheses(candidate)
    formal = engine._project_formal_validation(rows, candidate, complete, ids)
    assert signatures == {'s'} and ids == {'complete'}
    assert formal['hypotheses'] == complete and all(row['hypothesis_id'] == 'complete' for row in formal['matrix'])
    assert candidate['hypotheses'][1]['id'] == 'pending'  # Original candidate evidence remains available.
    assert candidate['candidate_explained_target_frames'] == 2
    assert candidate['candidate_unexplained_target_observation_ids'] == ['unselected']
    assert candidate['candidate_unexplained_target_observation_ids'] is not candidate_unexplained
    assert candidate['explained_target_frames'] == 1 and candidate['coverage_ratio'] == 0.5
    assert candidate['unexplained_target_observation_ids'] == ['b']


def test_population_discovery_filters_formal_patterns_before_adding_anomalies(monkeypatch):
    rows = [finding('a')]
    candidate = dict(hypotheses=[{'id': 'h', 'validation_complete': True, 'signature_key': 's'}],
                     matrix=[], explained_target_frames=1, unexplained_target_observation_ids=[])
    patterns = [dict(id='formal', affected_frames=2, title='a', evidence={'signature_key': 's'}),
                dict(id='pending', affected_frames=9, title='b', evidence={'signature_key': 'p'})]
    anomaly = dict(id='anomaly', affected_frames=2, title='a', evidence={})
    order = []

    def discover(*args):
        order.append('discover')
        return patterns

    def validate(*args):
        order.append('validate')
        assert args[2:] == (4, 5)
        return candidate

    def anomalies(*args):
        order.append('anomalies')
        assert args[2] == {'sentinel': True}
        return [anomaly]

    def pattern_impact(current, *args):
        order.append('pattern_impact')
        assert [row['id'] for row in current] == ['formal', 'anomaly']
        assert 'candidate_explained_target_frames' not in candidate
        current[0]['impact_attribution'] = {'exclusive_frames': 1}
        current[1]['impact_attribution'] = {'exclusive_frames': 2}
        return {'patterns': 2}

    def impact(facts, formal):
        order.append('formal_impact')
        assert formal is not candidate and formal['explained_target_frames'] == 0
        return {'frames': 0}

    monkeypatch.setattr(engine, 'discover_cross_frame_patterns', discover)
    monkeypatch.setattr(engine, 'validate_hypotheses', validate)
    monkeypatch.setattr(engine, 'discover_cross_frame_anomalies', anomalies)
    monkeypatch.setattr(engine, 'build_pattern_attribution', pattern_impact)
    monkeypatch.setattr(engine, 'build_impact_attribution', impact)
    result = engine._validate_population_findings(rows, {},
        {'max_rounds': 4, 'max_residual_representatives_per_branch': 5,
         'cross_frame_validation': {'sentinel': True}}, False)
    assert order == ['discover', 'validate', 'anomalies', 'pattern_impact', 'formal_impact']
    assert [row['id'] for row in result.cross_frame_patterns] == ['anomaly', 'formal']
    assert result.hypothesis_validation is candidate and result.impact_attribution == {'frames': 0}


def test_group_budget_is_a_hint_and_formal_projection_does_not_replace_primary_roots(monkeypatch):
    complete = {'status': 'supported', 'mechanism': 'function_load', 'function': 'render'}
    pending = {'status': 'supported', 'mechanism': 'cpu_supply'}
    rows = [finding('short', duration=1), finding('long', duration=2), finding('many', count=2),
            finding('baseline', side='baseline'), finding('unselected', selected=False)]
    rows[0]['hypotheses'] = [pending, complete]
    rows[0]['validation_hypotheses'] = [complete, pending]
    rows[1]['hypotheses'] = [pending]
    before = deepcopy(rows)
    grouped_inputs = []

    def group(current):
        grouped_inputs.append(current)
        return [{'id': row['observation_id']} for row in current]

    monkeypatch.setattr(engine, 'group_findings', group)
    monkeypatch.setattr(engine, 'attach_counterexamples', lambda *args: None)
    monkeypatch.setattr(engine, 'invalidate_optimizations_from_group_validation', lambda *args: None)
    monkeypatch.setattr(engine, 'build_scope_views', lambda *args: [])
    result = engine._group_validated_findings(rows, {repr(hypothesis_signature(complete))},
                                            {'max_group_candidates': 1}, [])
    assert [row['id'] for row in result.groups] == ['many', 'long', 'short']
    assert result.formal_groups == [{'id': 'short'}]
    assert grouped_inputs[0][2] is rows[0] and grouped_inputs[1][0] is not rows[0]
    assert grouped_inputs[1][0]['hypotheses'] == [complete]
    assert grouped_inputs[1][0]['validation_hypotheses'] == [complete]
    assert rows == before
    assert result.grouping_coverage == dict(selected=3, grouped=3, deferred=0,
        formally_validated=1, pending_validation=2, batch_size_hint=1)


@pytest.mark.parametrize('sources,metrics,associations,contract,fences,io,status,acceptance', [
    ([], [], [], {'method': 'single_dataset'}, [], {}, 'succeeded', 'synthetic_only'),
    ([{'status': 'failed'}], [], [], {'method': 'single_dataset'}, [], {}, 'failed', 'unverified_input'),
    ([{'status': 'observed'}, {'status': 'unsupported'}], [], [], {'method': 'paired'}, [], {}, 'partial', 'unverified_input'),
    ([{'status': 'observed'}], [1], [{'status': 'matched'}], {'method': 'paired'}, [], {}, 'succeeded', 'analysis_reconciled'),
    ([{'status': 'observed'}], [1], [{'status': 'unmatched'}], {'method': 'paired'}, [], {}, 'partial', 'probe_passed'),
    ([{'status': 'observed'}], [1], [{'status': 'matched'}], {'method': 'paired', 'by_metric_kind': {'jank': {'method': 'not_comparable'}}}, [], {}, 'succeeded', 'probe_passed'),
    ([{'status': 'observed'}], [], [], {'method': 'paired'}, [{'status': 'partial'}], {}, 'partial', 'probe_passed'),
    ([{'status': 'observed'}], [], [], {'method': 'paired'}, [], {'enabled': True, 'requested': 1, 'status': 'partial'}, 'partial', 'probe_passed'),
    ([{'status': 'observed'}], [], [], {'method': 'paired'}, [], {'enabled': True, 'requested': 0, 'status': 'partial'}, 'succeeded', 'probe_passed'),
])
def test_run_status_and_acceptance_keep_distinct_completeness_rules(
        sources, metrics, associations, contract, fences, io, status, acceptance):
    result = engine._assess_run_status(sources, metrics, associations, contract, fences, io)
    assert result.run_status == status and result.acceptance_status == acceptance


def test_coverage_counts_baseline_references_separately_from_primary_observations():
    observations = [finding('target'), finding('control', kind='jank_control'),
                    finding('reference', side='baseline', kind='jank_reference')]
    status = engine._assess_run_status([{'status': 'observed'}], [], [], {'method': 'paired'}, [], {})
    result = engine._project_run_coverage([{'status': 'observed'}], [], [], observations, {'target'},
        {'candidate_fragments': 10, 'materialized_fragments': 3, 'summarized_only_fragments': 7,
         'omitted_planned_fragments': 1, 'omitted_anomaly_fragments': 1}, status)
    assert result['observations'] == 2 and result['baseline_reference_observations'] == 1
    assert result['normal_control_observations'] == 1 and result['deep_observations'] == 1
    assert result['shallow_only_observations'] == 1 and result['omitted_fragments'] == 7
    assert result['budget_omitted_fragments'] == 1 and result['omitted_anomaly_fragments'] == 1


def test_limitations_preserve_order_and_distinguish_converter_diagnostics():
    rows = [dict(thread_selection={'truncated': True}, result={'wakeup_source_graph': {'status': 'budget_exhausted'}})]
    from perfsage.vnext.publication_metadata import analysis_limitations
    result = analysis_limitations(
        {'present_fence': {'adapter': {'event_names': ['present']}}}, {'mode': 'external'},
        [{'status': 'partial'}], {'status': 'budget_exhausted'}, rows,
        {'enabled': True, 'requested': 0, 'status': 'failed'})
    assert result[-5:] == ['io_file_identity_conversion_failed', 'present_fence_trace_adapter_partial',
        'unlabelled_fragment_materialization_budget_exhausted', 'metric_thread_investigation_budget_truncated',
        'wakeup_graph_budget_exhausted_frontier_saved']


@pytest.mark.parametrize('helper', ['reduce', 'trace_result', '_publish_trace'])
def test_validation_failure_is_durable_and_resume_retries_before_publication(tmp_path, monkeypatch, helper):
    trace = tmp_path / 'target.trace'
    write_trace(trace, 2, 'running', 'target')
    run = engine.create_run([trace], tmp_path / 'workspace', workers=1)
    from perfsage import native_unit
    from perfsage.vnext import native_result_projection,native_execution
    owner={'reduce':native_unit,'trace_result':native_result_projection,'_publish_trace':native_execution}[helper]
    original = getattr(owner, helper)

    def fail(*args,**kwargs):
        raise RuntimeError('validation boundary failure: ' + helper)

    monkeypatch.setattr(owner, helper, fail)
    with pytest.raises(RuntimeError, match='validation boundary failure'):
        engine.analyze_run(run, workers=1)
    assert not (run / 'analysis.json').exists()
    terminal = [row for row in engine.run_status(run)['stages'] if row['stage'] == 'analyze'][-1]
    assert terminal['status'] == 'failed' and helper in terminal['error']
    monkeypatch.setattr(owner, helper, original)
    assert engine.analyze_run(run, workers=1, resume=True)['status'] == 'succeeded'
    assert (run / 'report.html').is_file()
