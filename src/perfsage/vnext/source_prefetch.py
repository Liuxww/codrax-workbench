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
        self.pool=ThreadPoolExecutor(max_workers=max(1,workers),thread_name_prefix='source-prefetch')
        self.futures={};self.by_source={};self.weights={};self.resident=0;self.error=None
        self.owner=Thread(target=self._coordinate,name='source-prefetch-admission',daemon=True)

    def __enter__(self):
        self.owner.start();return self

    def _check(self):
        self.check();check_cancelled(self.stop.is_set)

    def _coordinate(self):
        try:
            for job in self.jobs:
                if not self.needed(job):continue
                sources=job['batch']['sources'];weight=resident_batch_bytes(sources,self.capacity)
                with self.guard:
                    def full():
                        return (len(self.futures)>=self.max_pending if self.capacity is None else
                                self.resident+weight>self.capacity)
                    if full():
                        LOG.warning('stage=source_prefetch status=waiting reason=%s unit=%s resident_bytes=%d required_bytes=%d limit_bytes=%s',
                            'unit_slots' if self.capacity is None else 'resident_storage',
                            job.get('request',{}).get('unit_identity'),self.resident,weight,self.capacity)
                    while full() and not self.stop.is_set():
                        self.guard.wait(.1);self.check()
                    if self.stop.is_set():return
                    self.check();self.resident+=weight
                    LOG.warning('stage=source_prefetch status=admitted unit=%s sources=%d resident_bytes=%d limit_bytes=%s',
                        job.get('request',{}).get('unit_identity'),len(sources),self.resident,self.capacity)
                    future=self.pool.submit(self.acquire,sources,self._check)
                    self.futures[id(job)]=future;self.weights[id(job)]=weight
                    for index,source in enumerate(sources):
                        self.by_source[source['source_id']]=(future,index)
                    self.guard.notify_all()
        except BaseException as exc:
            with self.guard:self.error=exc;self.guard.notify_all()

    def ready(self,job):
        if not self.needed(job):return True
        with self.guard:
            if self.error is not None:raise self.error
            future=self.futures.get(id(job))
            return future is not None and future.done()

    def acquired(self,sources):
        with self.guard:references=[self.by_source[source['source_id']] for source in sources]
        return [future.result()[index] for future,index in references]

    def contains(self,sources):
        with self.guard:return all(source['source_id'] in self.by_source for source in sources)

    def release(self,job):
        with self.guard:
            self.resident-=self.weights.pop(id(job),0)
            # Drop completed descriptor ownership; no raw input is deleted.
            self.futures.pop(id(job),None)
            for source in job['batch']['sources']:self.by_source.pop(source['source_id'],None)
            self.guard.notify_all()

    def __exit__(self,*exc):
        self.stop.set()
        with self.guard:self.guard.notify_all()
        self.owner.join()
        for future in self.futures.values():future.cancel()
        self.pool.shutdown(wait=True)
