"""Nonblocking optional output-size observation, outside dispatcher locks."""
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
import logging


class OutputSizeSampler:
    def __init__(self,workers,measure,*,interval=5,stage='output_size'):
        self.pool=ThreadPoolExecutor(max_workers=workers,thread_name_prefix=stage.replace('_','-'))
        self.measure=measure;self.pending={};self.last={};self.values={}
        self.interval=interval;self.stage=stage

    def sample(self,key,roots):
        future=self.pending.get(key)
        if future is not None and future.done():
            self.pending.pop(key)
            try:self.values[key]=future.result()
            except Exception:
                logging.getLogger(__name__).warning('stage=%s status=observation_unavailable',self.stage,exc_info=True)
        now=monotonic()
        if key not in self.pending and now-self.last.get(key,-self.interval)>=self.interval:
            self.pending[key]=self.pool.submit(self.measure,tuple(roots));self.last[key]=now
        return self.values.get(key)

    def discard(self,key):
        future=self.pending.pop(key,None)
        if future is not None:future.cancel()
        self.last.pop(key,None);self.values.pop(key,None)

    def close(self):
        for future in self.pending.values():future.cancel()
        self.pool.shutdown(wait=False)
