"""Bounded provider progress logs: never emit payloads, locals or source text."""
from contextvars import ContextVar
from pathlib import Path
from threading import Event, Thread, Lock, get_ident
from time import monotonic
from uuid import uuid4
import logging
import math
import sys

LOGGER=logging.getLogger('perfsage.pipeline')
CURRENT=ContextVar('provider_progress',default=None)


def progress(phase, **counts):
    monitor=CURRENT.get()
    if monitor is not None:
        monitor.update(phase,**counts)


def locations(frame):
    result=[]
    while frame is not None and len(result)<8:
        try:
            line=frame.f_lineno
            result.append('%s:%s:%s' % (Path(frame.f_code.co_filename).name,
                line if isinstance(line,int) else '?',frame.f_code.co_name))
            frame=frame.f_back
        except Exception as exc:
            # Sampling is best effort and must never kill a heartbeat worker.
            # Do not include exception text: it may contain source payloads.
            result.append('stack_unavailable:'+type(exc).__name__)
            break
    return ' <- '.join(result)


def current_frames():
    try:
        return sys._current_frames()
    except Exception as exc:
        LOGGER.warning('stage=watchdog_sampling status=unavailable error_type=%s',type(exc).__name__)
        return {}


class ProviderProgress:
    def __init__(self, method, scope_id, interval=30, *, verbose=True):
        if not isinstance(interval,(int,float)) or not math.isfinite(interval) or interval<=0:
            raise ValueError('provider heartbeat interval must be positive and finite')
        self.method,self.scope_id,self.interval=method,scope_id,interval
        self.verbose=bool(verbose)
        self.call_id=uuid4().hex[:12]
        self.lock=Lock()
        self.stop=Event()
        self.started=self.changed=monotonic()
        self.phase='waiting_for_same_request'
        self.counts={}

    def update(self, phase, **counts):
        with self.lock:
            if phase!=self.phase or counts!=self.counts: self.changed=monotonic()
            self.phase=phase
            self.counts=counts
        if self.verbose:
            self.emit('progress')

    def emit(self,event,**extra):
        with self.lock:
            phase=self.phase
            details=dict(self.counts,**extra)
            elapsed=(monotonic()-self.started)*1000
            phase_elapsed=(monotonic()-self.changed)*1000
        LOGGER.info('stage=provider_progress event=%s call_id=%s method=%s scope_id=%s phase=%s elapsed_ms=%.2f phase_elapsed_ms=%.2f %s',
            event,self.call_id,self.method,self.scope_id,phase,elapsed,phase_elapsed,
            ' '.join('%s=%s' % (k,v) for k,v in details.items()))

    def __enter__(self):
        self.owner=get_ident()
        self.token=CURRENT.set(self)
        def beat():
            while not self.stop.wait(self.interval):
                frame=current_frames().get(self.owner)
                stack=locations(frame)
                del frame
                self.emit('heartbeat',pid=__import__('os').getpid(),thread_id=self.owner,
                          waiting_at=stack,meaning='alive_not_proof_of_progress')
        self.worker=Thread(target=beat,daemon=True,name='perfsage-provider-heartbeat')
        self.worker.start()
        self.emit('started')
        return self

    def __exit__(self,kind,error,tb):
        self.stop.set()
        self.worker.join(timeout=1)
        if kind is not None:
            sites=[]
            while tb is not None:
                sites.append('%s:%s:%s' % (Path(tb.tb_frame.f_code.co_filename).name,
                    tb.tb_lineno if isinstance(tb.tb_lineno,int) else '?',tb.tb_frame.f_code.co_name))
                tb=tb.tb_next
            LOGGER.error('stage=provider_progress event=failed call_id=%s method=%s phase=%s error_type=%s failure_at=%s',
                         self.call_id,self.method,self.phase,kind.__name__,' <- '.join(sites[-8:]))
        else:
            self.emit('completed')
        CURRENT.reset(self.token)
