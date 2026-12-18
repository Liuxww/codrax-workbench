"""Bounded raw acquisition, independent of native compute admission.

Only source descriptors are retained here. Matching populations and parsed
facts remain owned by the original native analysis units.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Condition,Event,Thread
import logging
from time import monotonic
from .case_scheduler import resident_batch_bytes
from .execution_control import check_cancelled
LOG=logging.getLogger('perfsage.vnext')


class SourcePrefetch:
    def __init__(self,jobs,workers,byte_capacity,acquire,check,needed,*,download_workers=None,prepare_workers=8,
                 reserve=None,retained=None):
        if download_workers is not None and (type(download_workers) is not int or download_workers<1):
            raise ValueError('download_workers must be a positive integer')
        self.reserve,self.retained=reserve,retained
        self.jobs=jobs;self.capacity=byte_capacity;self.acquire=acquire
        self.download_workers=download_workers
        # Feed the frozen preparation pool without reserving transfer slots.
        self.download_window=max(8,min(prepare_workers,download_workers or 1))
        self.max_pending=2*max(1,workers,download_workers or 1)
        self.check=check;self.needed=needed;self.stop=Event();self.guard=Condition()
        self.pool=self._make_pool(workers)
        self.futures={};self.by_source={};self.weights={};self.resident=0;self.error=None
        self.pending_transfers=0;self.finished_sources=set()
        self.owner=Thread(target=self._coordinate,name='source-prefetch-admission',daemon=True)

    def __enter__(self):
        self.owner.start();return self

    def _check(self):
        self.check();check_cancelled(self.stop.is_set)

    def _make_pool(self,workers):
        # These threads coordinate unit futures, not individual transfers.
        # The transfer pool remains owned by the adapter. Version downloads
        # use a completion-driven prefix; shared-copy callers keep their
        # original resident-unit window and retirement policy.
        return ThreadPoolExecutor(max_workers=self.max_pending,thread_name_prefix='source-prefetch')

    def _shutdown_pool(self):
        self.pool.shutdown(wait=True)

    def _weight(self,job):
        return resident_batch_bytes(job['batch']['sources'],self.capacity)

    def _submit(self,job):
        return self.pool.submit(self.acquire,job['batch']['sources'],self._check)

    def _done(self,pending):
        return pending.done()

    def _result(self,pending):
        return pending.result()

    def _retire(self,job,weight):
        # Physical ownership stays with the acquisition adapter.
        return weight

    def _storage_blocked(self,job):
        pass

    def _storage_full(self,job,weight):
        return self.capacity is not None and self.resident+weight>self.capacity

    def _adjust_resident(self,job,delta):
        self.resident+=delta

    def _close_pending(self):
        pass

    def _cancel(self,pending):
        pending.cancel()

    def _window_full(self):
        if len(self.futures)>=self.max_pending:return True
        if self.download_workers is None:return False
        # Completed inputs retain their byte ownership, not a download turn.
        # Concentrate transfers on a small prefix, widening it for small units
        # so the independent download lease can still be filled.
        return (self.pending_transfers>=self.download_workers and
                sum(not self._done(future) for future in self.futures.values())>=self.download_window)

    def source_finished(self,source):
        """Release a transfer turn, never raw-input ownership or compute slots."""
        with self.guard:
            identity=source['source_id']
            if identity in self.by_source and identity not in self.finished_sources:
                self.finished_sources.add(identity);self.pending_transfers-=1
                self.guard.notify_all()

    def _coordinate(self):
        try:
            for job in self.jobs:
                if not self.needed(job):continue
                sources=job['batch']['sources']
                weight=self._weight(job) if self.reserve is None else None
                waiting=None
                while True:
                    # Cancellation can read the control database. Never do it
                    # while holding the prefetch state lock.
                    self.check()
                    if weight is None:
                        with self.guard:
                            if self.stop.is_set():return
                            if self._window_full():
                                self.guard.wait(.1)
                                continue
                        weight=self.reserve(sources,self._check)
                    with self.guard:
                        if self.stop.is_set():return
                        window_full=self._window_full()
                        storage_full=self._storage_full(job,weight)
                        full=window_full or storage_full
                        if not full:
                            if waiting is not None:
                                LOG.warning('stage=source_prefetch status=resumed unit=%s initial_reason=%s wait_s=%.6f',
                                            job.get('request',{}).get('unit_identity'),reason,monotonic()-waiting)
                            self._adjust_resident(job,weight)
                            self.pending_transfers+=sum(bool(row.get('acquisition_ref')) for row in sources)
                            LOG.warning('stage=source_prefetch status=admitted unit=%s sources=%d resident_bytes=%d '
                                'limit_bytes=%s pending_units=%d pending_sources=%s download_workers=%s download_window=%s',
                                job.get('request',{}).get('unit_identity'),len(sources),self.resident,self.capacity,
                                1+sum(not self._done(item) for item in self.futures.values()),
                                self.pending_transfers if self.download_workers is not None else None,self.download_workers,
                                self.download_window if self.download_workers is not None else None)
                            future=self._submit(job)
                            self.futures[id(job)]=future;self.weights[id(job)]=weight
                            for index,source in enumerate(sources):
                                self.by_source[source['source_id']]=(future,index)
                            self.guard.notify_all()
                            break
                        if waiting is None:
                            reason='download_window' if window_full else 'resident_storage'
                            if window_full and self.download_workers is None:reason='resident_units'
                            LOG.warning('stage=source_prefetch status=waiting reason=%s unit=%s resident_bytes=%d required_bytes=%d limit_bytes=%s',
                                reason,
                                job.get('request',{}).get('unit_identity'),self.resident,weight,self.capacity)
                            waiting=monotonic()
                        if storage_full:
                            self._storage_blocked(job)
                        self.guard.wait(.1)
        except BaseException as exc:
            with self.guard:self.error=exc;self.guard.notify_all()

    def ready(self,job):
        if not self.needed(job):return True
        with self.guard:
            if self.error is not None:raise self.error
            future=self.futures.get(id(job))
            return future is not None and self._done(future)

    def acquired(self,sources):
        with self.guard:references=[self.by_source[source['source_id']] for source in sources]
        completed={};rows=[]
        for future,index in references:
            if id(future) not in completed:completed[id(future)]=self._result(future)
            rows.append(completed[id(future)][index])
        return rows

    def contains(self,sources):
        with self.guard:return all(source['source_id'] in self.by_source for source in sources)

    def release(self,job):
        with self.guard:
            weight=self.weights.get(id(job),0)
            future=self.futures.get(id(job))
        # The consumer owns retirement after prepare has exited. A shared
        # working-copy retirement can wait for writers or delete files; keep
        # those operations outside the prefetch admission lock.
        retired=self._retire(job,weight)
        # A failed batch may still have sibling writers. The acquisition owner
        # settles those reservations only after draining the transfer pool.
        if (self.retained is not None and weight and future is not None and
                future.done() and not future.cancelled() and future.exception() is None):
            self.retained(job['batch']['sources'])
        with self.guard:
            self._adjust_resident(job,-retired)
            self.weights.pop(id(job),None)
            # Drop descriptors after the adapter retires physical ownership.
            self.futures.pop(id(job),None)
            for source in job['batch']['sources']:
                self.by_source.pop(source['source_id'],None)
                self.finished_sources.discard(source['source_id'])
            self.guard.notify_all()

    def __exit__(self,*exc):
        self.stop.set()
        with self.guard:self.guard.notify_all()
        self.owner.join()
        for future in self.futures.values():self._cancel(future)
        self._shutdown_pool()
        self._close_pending()
