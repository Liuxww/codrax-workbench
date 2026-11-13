"""Bounded raw acquisition, independent of native compute admission.

Only source descriptors are retained here. Matching populations and parsed
facts remain owned by the original native analysis units.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Condition,Event,Thread
import logging
from .case_scheduler import resident_batch_bytes
from .execution_control import check_cancelled
LOG=logging.getLogger('perfsage.vnext')


class SourcePrefetch:
    def __init__(self,jobs,workers,byte_capacity,acquire,check,needed):
        self.jobs=jobs;self.capacity=byte_capacity;self.acquire=acquire
        self.max_pending=2*max(1,workers)
        self.check=check;self.needed=needed;self.stop=Event();self.guard=Condition()
        self.pool=self._make_pool(workers)
        self.futures={};self.by_source={};self.weights={};self.resident=0;self.error=None
        self.owner=Thread(target=self._coordinate,name='source-prefetch-admission',daemon=True)

    def __enter__(self):
        self.owner.start();return self

    def _check(self):
        self.check();check_cancelled(self.stop.is_set)

    def _make_pool(self,workers):
        # These threads coordinate unit futures, not individual transfers.
        # Keep the existing 2*workers frontier; a slow first unit must not
        # prevent another admitted unit from using the source download pool.
        return ThreadPoolExecutor(max_workers=self.max_pending,thread_name_prefix='source-prefetch')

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

    def _close_pending(self):
        pass

    def _cancel(self,pending):
        pending.cancel()

    def _coordinate(self):
        try:
            for job in self.jobs:
                if not self.needed(job):continue
                sources=job['batch']['sources'];weight=self._weight(job)
                waiting=False
                while True:
                    # Cancellation can read the control database. Never do it
                    # while holding the prefetch state lock.
                    self.check()
                    with self.guard:
                        if self.stop.is_set():return
                        full=(len(self.futures)>=self.max_pending or
                              (self.capacity is not None and self.resident+weight>self.capacity))
                        if not full:
                            self.resident+=weight
                            LOG.warning('stage=source_prefetch status=admitted unit=%s sources=%d resident_bytes=%d limit_bytes=%s',
                                job.get('request',{}).get('unit_identity'),len(sources),self.resident,self.capacity)
                            future=self._submit(job)
                            self.futures[id(job)]=future;self.weights[id(job)]=weight
                            for index,source in enumerate(sources):
                                self.by_source[source['source_id']]=(future,index)
                            self.guard.notify_all()
                            break
                        if not waiting:
                            LOG.warning('stage=source_prefetch status=waiting reason=%s unit=%s resident_bytes=%d required_bytes=%d limit_bytes=%s',
                                'unit_slots' if len(self.futures)>=self.max_pending else 'resident_storage',
                                job.get('request',{}).get('unit_identity'),self.resident,weight,self.capacity)
                            waiting=True
                        if self.capacity is not None and self.resident+weight>self.capacity:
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
        # The consumer owns retirement after prepare has exited. A shared
        # working-copy retirement can wait for writers or delete files; keep
        # those operations outside the prefetch admission lock.
        retired=self._retire(job,weight)
        with self.guard:
            self.resident-=retired
            self.weights.pop(id(job),None)
            # Drop descriptors after the adapter retires physical ownership.
            self.futures.pop(id(job),None)
            for source in job['batch']['sources']:self.by_source.pop(source['source_id'],None)
            self.guard.notify_all()

    def __exit__(self,*exc):
        self.stop.set()
        with self.guard:self.guard.notify_all()
        self.owner.join()
        for future in self.futures.values():self._cancel(future)
        self.pool.shutdown(wait=True)
        self._close_pending()
