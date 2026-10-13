"""Substitution and lifetime boundaries of the remaining maintenance stages."""
from types import SimpleNamespace
import sys

import pytest

from perfsage.vnext import engine
from perfsage.vnext.run_pipeline import DeepQueryPlan
from perfsage import provider_loading


def test_deep_source_queries_only_misses_and_preserves_result_order(monkeypatch):
    rows = [dict(observation_id=name, thread_id=10, start_ns=1500, end_ns=1800,
                 metric_kind=kind, scope={'do_frame_vsync_id': 42})
            for name, kind in [('cached', 'jank_reference'), ('miss', 'jank')]]
    cached = {'from': 'cache'}
    fresh = {'from': 'query'}
    calls = []

    class Cache:
        def lookup_many(self, stage, version, inputs):
            assert stage == 'deep_query' and version == ['unchanged']
            calls.extend(inputs)
            return [SimpleNamespace(value=cached), None]

        def run_many(self, stage, version, jobs):
            assert len(jobs)==1  # Verified cache hits must not be reloaded.
            return [SimpleNamespace(value=job()) for _, job in jobs]

    raw = {}

    def query(facts, windows, backend):
        assert facts is raw and backend == 'replacement'
        assert windows == [calls[1]['query']]
        assert windows[0]['investigation_profile'] == 'all'
        assert windows[0]['start_time_us'] == 1 and windows[0]['end_time_us'] == 2
        assert windows[0]['frame_start_ns'] == 1500 and windows[0]['frame_vsync_id'] == 42
        assert windows[0]['max_wakeup_nodes'] == 7 and windows[0]['max_wakeup_depth'] == 4
        return [fresh]

    monkeypatch.setattr(engine, '_continuation_protocol', lambda *args, **kwargs: {'generation': kwargs['generation']})
    materialized = set()
    finished = engine._query_deep_source(rows, raw, {'sha256': 'source'},
        {'cached': {'sleep'}, 'miss': {'running', 'sleep'}},
        {'max_investigation_nodes': 7, 'max_wakeup_depth': 4}, {},
        'replacement', Cache(), ['unchanged'], materialized, query)
    assert finished == 2 and materialized == {'cached', 'miss'}
    assert rows[0]['result'] is cached and rows[1]['result'] is fresh
    assert all(row['analysis_depth'] == 'deep' and row['result']['continuation'] == {'generation': 1} for row in rows)


def test_deep_source_progress_separates_query_from_cache_publication(monkeypatch):
    row=dict(observation_id='frame',thread_id=10,start_ns=1000,end_ns=2000,metric_kind='jank')
    events=[]
    class Cache:
        def lookup_many(self,*args):return [None]
        def run_many(self,stage,version,jobs):
            assert events[-1]['phase']=='cache_publish'
            return [SimpleNamespace(value=compute()) for _,compute in jobs]
    def query(raw,windows,backend):
        assert events[-1]['phase']=='fact_query' and events[-1]['query_count']==1
        return [{}]
    monkeypatch.setattr(engine,'_continuation_protocol',lambda *args,**kwargs:{})
    engine._query_deep_source([row],{}, {'sha256':'test'}, {'frame':{'running'}}, {}, {},
        'numpy',Cache(),[],set(),query,lambda **payload:events.append(payload))
    assert [event['phase'] for event in events]==['cache_lookup','fact_query','cache_publish','source_complete']
    assert events[-1]['total']==1 and events[-1]['status']=='completed'


def test_equal_deep_requests_query_once_but_keep_observation_continuations(tmp_path,monkeypatch):
    from perfsage.stage_cache_vnext import StageCache
    cache=StageCache(tmp_path/'facts.sqlite')
    rows=[dict(observation_id=name,thread_id=10,start_ns=1000,end_ns=2000,
               metric_kind='jank') for name in ('a','b','c')]
    calls=[]
    def query(raw,requests,backend):
        calls.append(len(requests))
        return [{'functions':[{'name':'decode','cost':5}]} for _ in requests]
    monkeypatch.setattr(engine,'_continuation_protocol',lambda observation,*args,**kwargs:
        {'observation_id':observation['observation_id']})
    plan={row['observation_id']:{'running'} for row in rows}
    for _ in range(2):
        assert engine._query_deep_source(rows,{}, {'sha256':'same'},plan,{}, {},
            'numpy',cache,[],set(),query)==3
        assert [row['result']['continuation']['observation_id'] for row in rows]==['a','b','c']
        assert len({id(row['result']) for row in rows})==3
    assert calls==[1]
    rows[0]['result']['functions'][0]['cost']=999
    assert rows[1]['result']['functions'][0]['cost']==5


def test_deep_expansion_materializes_references_before_analyzer_and_reuses_observations():
    rows = {name: {'observation_id': name, 'investigation_plan': {'profile': 'running'}}
            for name in ['seed', 'applicable', 'residual', 'baseline']}
    plan = DeepQueryPlan(rows, {name: {'running'} for name in rows}, {'seed': {'baseline'}},
                         {'seed', 'applicable', 'residual'})
    materialized = set()
    events = []
    analyses = []

    def query(identities, stage):
        events.append((stage, sorted(identities)))
        materialized.update(identities)

    def make_analyzer():
        assert materialized == {'seed', 'baseline'}

        def analyze(row):
            analyses.append(row)
            return [{'status': 'supported', 'mechanism': 'function_load'}] if row['observation_id'] == 'seed' else []
        return analyze

    ids, summary = engine._expand_deep_investigation(plan,
        {'representative_observation_ids': ['seed'], 'groups': [{'member_observation_ids': ['residual']}]},
        materialized, {'max_rounds': 2, 'max_residual_representatives_per_branch': 1}, make_analyzer, query)
    assert events == [('deep_representatives', ['baseline', 'seed']),
                      ('deep_population_validation_round_1', ['applicable', 'residual'])]
    assert ids == {'baseline', 'seed', 'applicable', 'residual'}
    assert all(row is rows[row['observation_id']] for row in analyses)
    assert len(analyses) == 3 and summary['deferred_target_ids'] == []
    assert summary['rounds'][0]['residual_seed_ids'] == ['residual']
    assert summary['rounds'][1]['requested_fact_ids'] == []


def test_file_provider_keeps_lazy_sibling_imports_and_registers_before_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'path', list(sys.path))
    # Ensure pytest restores both the previous file registration and test sibling.
    monkeypatch.setitem(sys.modules, '_perfsage_user_provider', None)
    monkeypatch.setitem(sys.modules, 'perfsage_contract_sibling', None)
    sys.modules.pop('perfsage_contract_sibling')
    (tmp_path / 'perfsage_contract_sibling.py').write_text('value = 42\n', encoding='utf-8')
    path = tmp_path / 'adapter.py'
    path.write_text(
        'import sys\nassert sys.modules[__name__] is not None\n'
        'class Provider:\n'
        '    def query(self):\n'
        '        from perfsage_contract_sibling import value\n'
        '        return value\n'
        'def create_provider(): return Provider()\n', encoding='utf-8')
    module = provider_loading.load_provider_file(path, lambda error: pytest.fail(error))
    provider = provider_loading.create_provider(module, lambda error: pytest.fail(error))
    assert sys.path[0] == str(tmp_path.resolve())
    assert sys.modules['_perfsage_user_provider'] is module
    assert provider.query() == 42


def test_failed_file_execution_preserves_existing_import_lifetime(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setitem(sys.modules, '_perfsage_user_provider', None)
    path = tmp_path / 'failure.py'
    path.write_text('marker = 1\nraise RuntimeError("provider execution failed")\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='provider execution failed'):
        provider_loading.load_provider_file(path, lambda error: pytest.fail(error))
    assert sys.path[0] == str(tmp_path.resolve())
    assert sys.modules['_perfsage_user_provider'].marker == 1
