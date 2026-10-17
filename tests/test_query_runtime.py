from concurrent.futures import Future
from threading import Barrier, Lock
from time import sleep

import pytest

from perfsage.query_runtime import bounded_results
from perfsage.stage_cache_vnext import StageCache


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


@pytest.mark.parametrize('count', [0, 2])
def test_invalid_batch_substitute_does_not_publish_partial_cache(tmp_path, count):
    cache = StageCache(tmp_path/'invalid.sqlite', compute_many=lambda computes: iter([{}]*count))
    with pytest.raises(ValueError, match='result count mismatch'):
        cache.run_many('test','1',[({'id': 1},lambda: {})])
    assert cache.lookup_many('test','1',[{'id': 1}]) == [None]
    assert not list(cache.lease_dir.glob('*.lease'))
