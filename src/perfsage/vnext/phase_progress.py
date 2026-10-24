"""Observability for bounded preparation phases, without changing work."""
import logging
from contextlib import nullcontext
from threading import Event,Lock,Thread
from time import monotonic

LOG=logging.getLogger('perfsage.vnext')


class PhaseProgress:
    def __init__(self,stage,*,heartbeat_seconds=10,**payload):
        self.stage=stage;self.payload=payload;self.interval=heartbeat_seconds
        self.stop=Event() if heartbeat_seconds is not None else None
        self.lock=Lock() if heartbeat_seconds is not None else nullcontext()
        self.thread=None;self.started=monotonic();self.last_emit=self.started
        self.phase_started=self.started

    def _emit(self,status):
        with self.lock:
            fields=' '.join('%s=%s' % (key,value) for key,value in self.payload.items())
            if 'phase' in self.payload:fields+=' phase_elapsed_s=%.3f' % (monotonic()-self.phase_started)
        LOG.warning('stage=%s status=%s elapsed_s=%.3f %s',self.stage,status,monotonic()-self.started,fields)
        self.last_emit=monotonic()

    def update(self,**payload):
        with self.lock:self.payload.update(payload)

    def observe(self,payload):
        """Update actual native counters; heartbeat never advances them."""
        with self.lock:
            changed=payload.get('phase')!=self.payload.get('phase')
            advanced=any(self.payload.get(key)!=value for key,value in payload.items())
            previous=self.payload.get('phase')
            phase_elapsed=monotonic()-self.phase_started
            if changed:self.phase_started=monotonic()
            self.payload.update(payload)
        # Emit only bounded phase transitions, not one log line per unit.
        if changed:
            if previous is not None:
                LOG.warning('stage=%s status=phase_completed phase=%s phase_elapsed_s=%.3f',
                    self.stage,previous,phase_elapsed)
            self._emit('running')
        elif advanced and monotonic()-self.last_emit>=5:
            self._emit('running')

    def __enter__(self):
        self._emit('running')
        if self.interval is not None:
            self.thread=Thread(target=self._heartbeat,name='progress-'+self.stage,daemon=True)
            self.thread.start()
        return self

    def _heartbeat(self):
        while not self.stop.wait(self.interval):self._emit('running')

    def __exit__(self,kind,value,traceback):
        if self.thread is not None:
            self.stop.set();self.thread.join()
        self._emit('failed' if kind else 'completed')
