"""Source-local dependencies and shallow/control cache substitution contracts."""
from types import SimpleNamespace

import pytest

from perfsage.vnext import engine
from perfsage.vnext.run_pipeline import ShallowQueryJobs


class BatchCache:
    """A non-inheriting cache with independent ordered records for both stages."""
    def __init__(self, shallow_hit=None, control_hit=None):
        self.hits = {'shallow_observations': shallow_hit, 'normal_frame_controls': control_hit}
        self.calls = []

    def lookup_many(self, stage, version, inputs, dependencies=()):
        self.calls.append(('lookup', stage, inputs))
        return [self.hits[stage]]

    def run_many(self, stage, version, jobs, dependencies=()):
        self.calls.append(('run', stage, [inputs for inputs, _ in jobs]))
        return [SimpleNamespace(value=self.hits[stage] if self.hits[stage] is not None else job())
                for _, job in jobs]


def compact_plan(raw):
    source = {'source_id': 's', 'side': 'target'}
    metrics = [{'metric_kind': 'jank', 'metric_id': 'm'}]
    shallow_inputs = {'source_id': 's', 'metrics': metrics}
    control_inputs = {'source_id': 's', 'max_controls': 2}
    shallow = lambda: [{'observation_id': 'separate-shallow'}]
    control = lambda: [{'observation_id': 'separate-control'}]
    return ShallowQueryJobs(
        [(source, raw, metrics, None, shallow_inputs)], [(shallow_inputs, shallow)],
        [(source, raw, metrics)], [(control_inputs, control)], 2)


@pytest.mark.parametrize('shallow_hit,control_hit,index,hydrated,shared', [
    (None, None, True, False, True),
    ([], None, True, False, False),
    (None, [], True, False, False),
    ([], [], True, False, False),
    (None, None, False, False, False),
    (None, None, True, True, False),
])
def test_compact_coalescing_keeps_warm_stages_independent_and_cold_windows_batched(
        monkeypatch, shallow_hit, control_hit, index, hydrated, shared):
    raw = {'_compact_index_path': 'index.sqlite' if index else None, '_compact_hydrated': hydrated}
    plan = compact_plan(raw)
    cache = BatchCache(shallow_hit, control_hit)
    original_inputs = [plan.shallow_jobs[0][0], plan.control_jobs[0][0]]
    pending = [({'thread_id': tid, 'start_time_us': tid, 'end_time_us': tid + 1},
                {'observation_id': name}) for tid, name in [(1, 'shallow'), (2, 'control')]]

    def shallow(*args, **kwargs):
        assert kwargs['defer_query'] is True
        assert kwargs['max_threads'] == 3 and kwargs['max_wakeup_nodes'] == 7
        assert kwargs['max_wakeup_depth'] == 4 and kwargs['candidate_plan'] is None
        return pending[:1]

    def control(*args, **kwargs):
        assert kwargs['defer_query'] is True and args[4] == 2
        return pending[1:]

    monkeypatch.setattr(engine, 'derive_observations', shallow)
    monkeypatch.setattr(engine, 'derive_normal_frame_controls', control)
    calls = []

    class Query:
        def __bool__(self):
            return False

        def __call__(self, facts, windows, backend):
            assert facts is raw and backend == 'replacement'
            calls.append(windows)
            return [{'fact': 'shallow'}, {'fact': 'control'}]

    engine._coalesce_compact_query_jobs(plan, cache, ['v'], 'replacement',
        {'max_investigation_nodes': 7, 'max_wakeup_depth': 4}, 3, Query())
    assert not calls  # Planning never materializes Trace windows.
    result = engine._query_run_shallow_facts(plan, cache, ['v'])
    assert plan.shallow_jobs[0][0] is original_inputs[0]
    assert plan.control_jobs[0][0] is original_inputs[1]
    assert [row[1] for row in cache.calls] == [
        'shallow_observations', 'normal_frame_controls', 'shallow_observations', 'normal_frame_controls']
    if shared:
        assert calls == [[row[0] for row in pending]]
        assert result == [{'observation_id': 'shallow', 'result': {'fact': 'shallow'}},
                          {'observation_id': 'control', 'result': {'fact': 'control'}}]
    else:
        assert not calls
        expected = ([] if shallow_hit is not None else [{'observation_id': 'separate-shallow'}])
        expected += ([] if control_hit is not None else [{'observation_id': 'separate-control'}])
        assert result == expected


def test_shallow_planning_rejects_negative_controls_before_query(monkeypatch):
    monkeypatch.setattr(engine, 'derive_observations', lambda *args: pytest.fail('planning must not query'))
    entries = [({'source_id': 's', 'side': 'target'}, {}, [{'metric_kind': 'jank'}], {'source_id': 's'})]
    with pytest.raises(ValueError, match='non-negative'):
        engine._plan_shallow_query_jobs(entries, {'by_source': {}}, {},
            {'max_normal_control_frames_per_source': -1}, 'numpy', 3)


def test_jank_only_planning_never_queries_or_loads_normal_controls(monkeypatch):
    source={'source_id':'s','side':'target'}
    entries=[(source,{},[{'metric_kind':'jank','metric_id':'miss'}],{'source_id':'s'})]
    monkeypatch.setattr(engine,'derive_observations',lambda *args,**kwargs:[{'observation_id':'miss'}])
    monkeypatch.setattr(engine,'derive_normal_frame_controls',lambda *args,**kwargs:pytest.fail('normal frame queried'))
    plan=engine._plan_shallow_query_jobs(entries,{'by_source':{}},{},{},'numpy',3,
        include_normal_controls=False)
    assert plan.control_entries==[] and plan.control_jobs==[]
    assert engine._query_run_shallow_facts(plan,BatchCache(),[])==[{'observation_id':'miss'}]


@pytest.mark.parametrize('empty_kind', ['shallow', 'control'])
def test_missing_cohort_retains_independent_query_jobs(monkeypatch, empty_kind):
    plan = compact_plan({'_compact_index_path': 'index.sqlite'})
    pending = [({'thread_id': 1}, {'observation_id': 'pending'})]
    monkeypatch.setattr(engine, 'derive_observations',
                        lambda *args, **kwargs: [] if empty_kind == 'shallow' else pending)
    monkeypatch.setattr(engine, 'derive_normal_frame_controls',
                        lambda *args, **kwargs: [] if empty_kind == 'control' else pending)
    cache = BatchCache()
    engine._coalesce_compact_query_jobs(plan, cache, ['v'], 'numpy', {}, 3,
                                       lambda *args: pytest.fail('empty cohort must not coalesce'))
    assert engine._query_run_shallow_facts(plan, cache, ['v']) == [
        {'observation_id': 'separate-shallow'}, {'observation_id': 'separate-control'}]


def test_failed_shared_query_does_not_publish_partial_results_and_can_retry(monkeypatch):
    plan = compact_plan({'_compact_index_path': 'index.sqlite'})
    pending = [({'thread_id': tid}, {'observation_id': name})
               for tid, name in [(1, 'shallow'), (2, 'control')]]
    monkeypatch.setattr(engine, 'derive_observations', lambda *args, **kwargs: pending[:1])
    monkeypatch.setattr(engine, 'derive_normal_frame_controls', lambda *args, **kwargs: pending[1:])
    attempts = []

    def query(*args):
        attempts.append(args)
        if len(attempts) == 1:
            raise RuntimeError('compact read failed')
        return [{'complete': 1}, {'complete': 2}]

    cache = BatchCache()
    engine._coalesce_compact_query_jobs(plan, cache, ['v'], 'numpy', {}, 3, query)
    with pytest.raises(RuntimeError, match='compact read failed'):
        engine._query_run_shallow_facts(plan, cache, ['v'])
    assert all('result' not in observation for _, observation in pending)
    recovered = engine._query_run_shallow_facts(plan, cache, ['v'])
    assert len(attempts) == 2 and len(recovered) == 2
    assert [row['result']['complete'] for row in recovered] == [1, 2]


def test_source_inventory_keeps_only_located_metric_dependencies_and_borrows_trace(monkeypatch):
    source = {'source_id': 's', 'side': 'target', 'format': 'openharmony_sys', 'path': 'capture.sys'}
    raw = {'functions': [], 'source_conversion': {'output_format': 'text_ftrace', 'path': 'converted.trace'}}
    measurement = {'stage': 'parse'}
    located = {'metric_id': 'm', 'metric_kind': 'jank', 'side': 'target',
               'locations': [{'trace_id': 's'}, {'trace_id': 'capture.sys'}]}
    unrelated = {'metric_id': 'other', 'metric_kind': 'jank'}
    monkeypatch.setattr(engine, 'fact_capabilities', lambda facts: {'same_raw': facts is raw})
    result = engine._prepare_source_fact_inventory(
        [(source, raw, measurement), ({'source_id': 'failed', 'side': 'target'}, None, {})],
        [located, unrelated], 'numpy', 5)
    assert result.raw_by_source == {'s': raw}
    assert result.raw_by_source['s'] is raw and result.stage_metrics[0] is measurement
    assert result.sources[0] is not source and 'dfx_evidence_requirements' not in source
    assert result.sources[0]['codrax_trace_path'] == 'converted.trace'
    assert result.sources[0]['fact_capabilities'] == {'same_raw': True}
    assert len(result.shallow_entries) == 1
    _, facts, metrics, inputs = result.shallow_entries[0]
    assert facts is raw and metrics == [located] and metrics[0] is located
    assert inputs['metrics'] is metrics and inputs['max_threads'] == 5
    assert inputs['frame_trace_schema'] == 'whole-frame-evidence/1'


def test_baseline_references_skip_unavailable_sources_and_preserve_frame_bounds(monkeypatch):
    references = [dict(source_id=source, observation_id=source, thread_id='10',
                       start_ns=1500, end_ns=1800) for source in ['missing', 'available']]
    matches = {'baseline_references': references,
               'rows': [{'baseline_observation_id': row['observation_id']} for row in references]}
    monkeypatch.setattr(engine, 'plan_frame_matches', lambda *args, **kwargs: matches)
    monkeypatch.setattr(engine, 'attach_comparisons', lambda *args: None)
    raw = {}
    calls = []

    def query(facts, windows, backend):
        assert facts is raw
        calls.extend(windows)
        return [{'complete': True}]

    observations = []
    contract = {}
    engine._attach_baseline_frame_references(observations, {'available': raw}, {},
        contract, None, 'numpy', query)
    assert observations == [references[1]]
    assert references[1]['result'] == {'complete': True}
    assert contract['frame_matches'] == [{'baseline_observation_id': 'available'}]
    assert calls[0]['start_time_us'] == 1 and calls[0]['end_time_us'] == 2
    assert calls[0]['frame_start_ns'] == 1500 and calls[0]['frame_end_ns'] == 1800
