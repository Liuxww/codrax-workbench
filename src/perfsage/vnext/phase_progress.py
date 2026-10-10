"""Observability for bounded preparation phases, without changing work."""
import logging
from threading import Event,Lock,Thread
from time import monotonic

LOG=logging.getLogger('perfsage.vnext')


class PhaseProgress:
    def __init__(self,stage,*,heartbeat_seconds=10,**payload):
        self.stage=stage;self.payload=payload;self.interval=heartbeat_seconds
        self.stop=Event();self.lock=Lock();self.started=monotonic()

    def _emit(self,status):
        with self.lock:
            fields=' '.join('%s=%s' % (key,value) for key,value in self.payload.items())
        LOG.warning('stage=%s status=%s elapsed_s=%.1f %s',self.stage,status,monotonic()-self.started,fields)

    def update(self,**payload):
        with self.lock:self.payload.update(payload)

    def __enter__(self):
        self._emit('running')
        self.thread=Thread(target=self._heartbeat,name='progress-'+self.stage,daemon=True)
        self.thread.start();return self

    def _heartbeat(self):
        while not self.stop.wait(self.interval):self._emit('running')

    def __exit__(self,kind,value,traceback):
        self.stop.set();self.thread.join()
        self._emit('failed' if kind else 'completed')
