"""Bounded scheduling and residency, separate from evidence and cache policy."""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import wait,FIRST_COMPLETED
from threading import Condition, Lock
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Protocol
from .fact_query_index import FactQueryIndex


class QueryExecution(Protocol):
    def query(self, raw, queries, backend): ...
    def compute_many(self, computes: Iterable[Callable[[], Any]]) -> Iterable[Any]: ...


def bounded_results(pool, function, items, limit, check=lambda: None, source_key=None):
    """Submit at most limit items; yield in input order and cancel queued work."""
    iterator = iter(items)
    pending = []
    tails = {}
    def execute(item, previous):
        if previous is not None:
            previous.result()
        return function(item)
    def submit():
        check()
        try:
            item = next(iterator)
        except StopIteration:
            return False
        key = source_key(item) if source_key is not None else None
        if key is None:
            future = pool.submit(function, item)
        else:
            future = pool.submit(execute, item, tails.get(key))
            tails[key] = future
        pending.append(future)
        return True
    try:
        for _ in range(limit):
            if not submit():
                break
        while pending:
            check()
            future = pending.pop(0)
            yield future.result()
            submit()
    finally:
        for future in pending:
            future.cancel()


def bounded_completed_results(pool,function,items,limit,check=lambda:None):
    """Refill on completion, without a slow first item idling other workers."""
    iterator=iter(items);pending=set()
    def submit():
        check()
        try:item=next(iterator)
        except StopIteration:return False
        pending.add(pool.submit(function,item));return True
    try:
        for _ in range(limit):
            if not submit():break
        while pending:
            check()
            done,_=wait(pending,timeout=.1,return_when=FIRST_COMPLETED)
            for future in done:
                pending.remove(future)
                value=future.result()
                submit()
                yield value
    finally:
        for future in pending:future.cancel()


@dataclass(frozen=True)
class SourceQueryJob:
    """Scheduling identity is independent of the cache's semantic identity."""
    source_identity: int
    compute: Callable[[], Any]

    def __call__(self):
        return self.compute()


class SourceQueryRuntime:
    """Borrow facts in-process; serialize aliases and evict idle materializations."""
    def __init__(self, workers, query, check=lambda: None):
        if workers < 1:
            raise ValueError('workers must be positive')
        self.workers, self.query_facts, self.check = workers, query, check
        self.pool = None
        self.guard = Condition()
        self.resident = OrderedDict()
        self.locks = {}
        self.active = set()

    def __enter__(self):
        if self.workers > 1:
            self.pool = ThreadPoolExecutor(max_workers=self.workers)
        return self

    @staticmethod
    def _release(raw):
        raw.pop('_query_hydration', None)
        if raw.get('_query_index_owned'):
            raw.pop('_fact_query_index',None)
            raw.pop('_explanation_state_index',None)
        records = raw.pop('_compact_query_records', None)
        if records is not None:
            raw['_compact_source_metadata'] = (records.identity, records.metadata)
        release = getattr(raw, 'release_read_cache', None)
        if release is not None:
            release()

    def __exit__(self, *_):
        if self.pool is not None:
            self.pool.shutdown(wait=True)
        for raw in self.resident.values():
            self._release(raw)
        self.resident.clear()

    def compute_many(self, computes):
        if self.pool is None:
            for compute in computes:
                self.check()
                yield compute()
        else:
            yield from bounded_results(self.pool, lambda compute: compute(), computes,
                                       self.workers, self.check,
                                       lambda job: getattr(job,'source_identity',None))

    def compute_completed(self,computes):
        """Independent source side effects; only small counts cross this port.

        Unlike cache-result batches, these completions have no positional
        meaning. Source borrowing remains serialized by query(), and in-flight
        work remains bounded by the same deployed worker allocation.
        """
        if self.pool is None:
            yield from self.compute_many(computes)
        else:
            yield from bounded_completed_results(self.pool,lambda compute:compute(),
                                                 computes,self.workers,self.check)

    def query(self, raw, queries, backend):
        compact=raw.get('_compact_index_path') and not raw.get('_compact_hydrated')
        if not compact and not raw.get('_query_index_owned'):
            return self.query_facts(raw, queries, backend)
        key = id(raw)
        with self.guard:
            lock = self.locks.setdefault(key, Lock())
        with lock:
            with self.guard:
                while key not in self.resident and len(self.resident) >= self.workers:
                    idle = next((owner for owner in self.resident if owner not in self.active), None)
                    if idle is not None:
                        self._release(self.resident.pop(idle))
                        break
                    self.guard.wait(0.05)
                    self.check()
                self.resident[key] = raw
                self.resident.move_to_end(key)
                self.active.add(key)
            try:
                self.check()
                acquire = getattr(raw, 'acquire_read_cache', None)
                if acquire is not None:
                    acquire(self.check)
                if raw.get('_query_index_owned') and '_fact_query_index' not in raw:
                    raw['_fact_query_index']=FactQueryIndex()
                return self.query_facts(raw, queries, backend)
            finally:
                with self.guard:
                    self.active.remove(key)
                    self.guard.notify_all()
