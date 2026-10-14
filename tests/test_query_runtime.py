from concurrent.futures import Future
from threading import Barrier, Lock
from time import sleep

import pytest

from perfsage.query_runtime import SourceQueryRuntime, SourceQueryJob, bounded_results
from perfsage.stage_cache_vnext import StageCache


def test_deep_source_completions_refill_before_slow_first_source():
    from threading import Event
    release=Event();third_started=Event()
    def slow():
        assert release.wait(3)
        return 'slow'
    def third():
        third_started.set()
        return 'third'
    with SourceQueryRuntime(2,lambda *args:None) as runtime:
        completed=runtime.compute_completed([slow,lambda:'fast',third])
        try:
            assert next(completed)=='fast'
            assert third_started.wait(3)
            assert next(completed)=='third'
        finally:
            release.set()
        assert list(completed)==['slow']


def test_serial_source_completions_keep_order():
    with SourceQueryRuntime(1,lambda *args:None) as runtime:
        assert list(runtime.compute_completed([lambda:1,lambda:2]))==[1,2]


def test_stage_boundary_releases_idle_generation_and_can_requery():
    raw={'_compact_index_path':'unused'}
    seen=[]
    def query(facts,requests,backend):
        seen.append(1)
        facts['_query_hydration']={'facts':{'rows':[1,2]}}
        return [{'evidence':[1,2]}]
    with SourceQueryRuntime(2,query) as runtime:
        result=runtime.query(raw,[{}],'python')
        assert runtime.release_idle()==1
        assert '_query_hydration' not in raw
        assert result==[{'evidence':[1,2]}]
        assert runtime.query(raw,[{}],'python')==result
    assert seen==[1,1]


def test_bounded_queue_preserves_order_and_cancels_on_failure():
    class Pool:
        def __init__(self):
            self.futures = []
        def submit(self, function, item):
            future = Future()
            if item == 3:
                future.set_exception(ValueError('failure'))
            elif item < 3:
                future.set_result(function(item))
            self.futures.append(future)
            return future
    pool = Pool()
    results = bounded_results(pool, lambda i: i*2, range(10), 2)
    assert next(results) == 0 and len(pool.futures) == 4
    assert next(results) == 2 and len(pool.futures) == 4
    assert next(results) == 4 and len(pool.futures) == 4
    with pytest.raises(ValueError, match='failure'):
        next(results)
    assert all(future.done() or future.cancelled() for future in pool.futures)


def test_independent_sources_overlap_but_aliases_never_race():
    barrier = Barrier(2)
    guard = Lock()
    active, peaks = {}, {}
    def query(raw, queries, backend):
        key = id(raw)
        with guard:
            active[key] = active.get(key, 0)+1
            peaks[key] = max(peaks.get(key, 0), active[key])
        if queries == ['barrier']:
            barrier.wait(timeout=3)
        sleep(0.01)
        with guard:
            active[key] -= 1
        raw['_query_hydration'] = {'facts': {}}
        return queries
    first, second = ({'_compact_index_path': name} for name in ('first', 'second'))
    with SourceQueryRuntime(2, query) as runtime:
        assert list(runtime.compute_many([
            lambda raw=raw: runtime.query(raw, ['barrier'], 'numpy') for raw in (first, second)
        ])) == [['barrier'], ['barrier']]
        assert list(runtime.compute_many([
            lambda i=i: runtime.query(first, [i], 'numpy') for i in range(8)
        ])) == [[i] for i in range(8)]
        assert len(runtime.resident) <= 2
    assert max(peaks.values()) == 1
    assert '_query_hydration' not in first and '_query_hydration' not in second


def test_parallel_cache_retains_atomic_failure_duplicates_and_warm_hits(tmp_path):
    calls = []
    def job(i, fail=False):
        def compute():
            calls.append(i)
            if fail:
                raise ValueError('failed compute')
            return {'value': i}
        return compute
    with SourceQueryRuntime(2, lambda *args: None) as runtime:
        cache = StageCache(tmp_path/'cache.sqlite', compute_many=runtime.compute_many)
        inputs = [{'id': i} for i in (2, 1, 2, 3)]
        jobs = [(value, job(value['id'])) for value in inputs]
        results = cache.run_many('test', '1', jobs)
        assert [row.value for row in results] == [{'value': i} for i in (2, 1, 2, 3)]
        assert sorted(calls) == [1, 2, 3]
        results = cache.run_many('test', '1', jobs)
        assert all(row.cache_hit for row in results) and len(calls) == 3
        with pytest.raises(ValueError, match='failed compute'):
            cache.run_many('failure', '1', [({'id': 4}, job(4)), ({'id': 5}, job(5, True))])
        assert cache.lookup_many('failure', '1', [{'id': 4}, {'id': 5}]) == [None, None]
        assert not list(cache.lease_dir.glob('*.lease'))


def test_cache_artifact_publication_overlaps_next_compute_without_early_commit(tmp_path,monkeypatch):
    from threading import Event
    publisher_started=Event();release=Event();computed=[];published=[]
    cache=StageCache(tmp_path/'overlap.sqlite')
    original=cache._prepare_store
    def prepare(key,value):
        published.append(value)
        if len(published)==1:
            publisher_started.set()
            assert release.wait(3)
        return original(key,value)
    monkeypatch.setattr(cache,'_prepare_store',prepare)
    def compute(i):
        computed.append(i)
        if len(computed)==2:
            assert publisher_started.wait(3)
            assert cache.state.get_many([cache.identity('batch','1',{'id':j}) for j in range(4)])=={}
            release.set()
        return {'value':i}
    results=cache.run_many('batch','1',[({'id':i},lambda i=i:compute(i)) for i in range(4)])
    assert [row.value for row in results]==[{'value':i} for i in range(4)]
    assert len(published)==4


def test_async_cache_publication_failure_does_not_commit_any_miss(tmp_path,monkeypatch):
    cache=StageCache(tmp_path/'failure.sqlite')
    original=cache._prepare_store
    def prepare(key,value):
        if value['id']==2: raise ValueError('publisher failed')
        return original(key,value)
    monkeypatch.setattr(cache,'_prepare_store',prepare)
    inputs=[{'id':i} for i in range(5)]
    with pytest.raises(ValueError,match='publisher failed'):
        cache.run_many('batch','1',[(item,lambda item=item:item) for item in inputs])
    assert cache.lookup_many('batch','1',inputs)==[None]*5
    assert not list(cache.lease_dir.glob('*.lease'))


def test_alias_jobs_keep_prior_materialization_order_even_before_query():
    # Source-local assembly can depend on the previously expanded coverage.
    # A lock acquired only inside query() would not preserve scheduling order.
    coverage = []
    def compute(i):
        if i == 0:
            sleep(0.03)
        coverage.append(i)
        return list(coverage)
    with SourceQueryRuntime(3, lambda *args: None) as runtime:
        results = list(runtime.compute_many([
            SourceQueryJob(7, lambda i=i: compute(i)) for i in range(6)]))
    assert results == [list(range(i+1)) for i in range(6)]


def test_waiting_alias_does_not_occupy_an_independent_worker():
    from threading import Event, Thread
    release=Event();independent=Event();calls=[]
    def first():
        assert release.wait(3)
        calls.append(1)
        return 1
    def second():
        calls.append(2)
        return 2
    def other():
        independent.set()
        release.set()
        return 3
    with SourceQueryRuntime(3,lambda *args:None) as runtime:
        # Two actual execution slots, three accepted items: the alias must
        # stay in the coordinator so the other source can release the first.
        runtime.pool.shutdown()
        from concurrent.futures import ThreadPoolExecutor
        runtime.pool=ThreadPoolExecutor(max_workers=2)
        values=list(runtime.compute_many([SourceQueryJob(1,first),
            SourceQueryJob(1,second),SourceQueryJob(2,other)]))
    assert independent.is_set() and calls==[1,2] and values==[1,2,3]


@pytest.mark.parametrize('count', [0, 2])
def test_invalid_batch_substitute_does_not_publish_partial_cache(tmp_path, count):
    cache = StageCache(tmp_path/'invalid.sqlite', compute_many=lambda computes: iter([{}]*count))
    with pytest.raises(ValueError, match='result count mismatch'):
        cache.run_many('test','1',[({'id': 1},lambda: {})])
    assert cache.lookup_many('test','1',[{'id': 1}]) == [None]
    assert not list(cache.lease_dir.glob('*.lease'))


def test_run_parallel_queries_preserve_complete_business_outputs(tmp_path):
    import json
    from perfsage.synthetic_trace import write_trace
    from perfsage.vnext import engine
    target = tmp_path/'target.trace'
    alias = tmp_path/'alias.trace'
    baseline = tmp_path/'baseline.trace'
    write_trace(target, 3, 'running', 'target')
    alias.write_bytes(target.read_bytes())
    write_trace(baseline, 3, 'running', 'baseline')
    records = []
    for i, (side, path, start, end) in enumerate([
            ('target', target, 1000001, 1000095),
            ('target', alias, 1000101, 1000195),
            ('baseline', baseline, 1000001, 1000080)]):
        records.append(dict(record_id=str(i),metric_kind='jank',metric_definition_id='external',
            definition_revision='1',side=side,count=1,sample_id='sample',
            scope=dict(application='reader',test_case='case',operation='scroll'),
            locations=[dict(trace_id=path.name,thread_id=10,unit='us',start=start,end=end)]))
    metrics = tmp_path/'metrics.json'
    metrics.write_text(json.dumps({'records': records}),encoding='utf-8')
    outputs = []
    for workers in (1, 3):
        run = engine.create_run([target,alias],tmp_path/str(workers),baseline=[baseline],
                                metrics=metrics,jank_mode='external',workers=3)
        result = engine.analyze_run(run,workers=workers,backend='numpy')
        outputs.append({key: result.get(key) for key in (
            'metrics','findings','groups','decisions','coverage','comparison_contract',
            'population_discovery','deep_investigation_plan','hypothesis_validation',
            'impact_attribution','scope_views','application_resource_lenses')})
        # Separate catalogs intentionally allocate different persistent IDs.
        # Compare every other group field, including conclusions and statistics.
        outputs[-1]['groups']=[{key:value for key,value in group.items()
                               if key not in ('problem_id','problem_revision_id')}
                              for group in outputs[-1]['groups']]
        assert result['findings']
        assert (run/'report.html').is_file()
    assert outputs[0] == outputs[1]
