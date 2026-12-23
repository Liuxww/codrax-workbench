"""Bounded in-memory completion ownership and per-device process-shared IO slots."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Condition
from pathlib import Path
from time import monotonic,sleep
import logging
import os
import sys
import errno

from ..runtime_storage import run_storage
from .task_publication import PublicationGate
from .execution_control import check_cancelled

LOG=logging.getLogger('perfsage.vnext')


@contextmanager
def disk_writer(run,target,cancelled=lambda:False,unit=None):
    settings=run_storage(run)
    root=Path(settings.get('control',Path(run).parent))/'io-capacity'
    path=Path(target).resolve()
    while not path.exists() and path.parent!=path:path=path.parent
    device=os.stat(path).st_dev
    count=settings.get('writers_per_disk',2)
    started=monotonic();held=None
    while held is None:
        check_cancelled(cancelled)
        for index in range(count):
            candidate=PublicationGate(root,str(device),filename=str(index)+'.lock').hold(timeout_seconds=0)
            try:candidate.__enter__()
            except TimeoutError as error:
                cause=error.__cause__
                if isinstance(cause,OSError) and cause.errno not in (errno.EACCES,errno.EAGAIN):raise
                continue
            held=candidate;break
        if held is None:sleep(.05)
    acquired=monotonic()
    try:
        check_cancelled(cancelled)
        yield
    finally:
        held.__exit__(*sys.exc_info())
        LOG.warning('stage=result_writer device=%s wait_s=%.6f write_s=%.6f slots=%d unit=%s',
                    device,acquired-started,monotonic()-acquired,count,unit)


def resident_size(value,limit):
    """Conservative Python ownership estimate; never encode/spool the result."""
    seen=set();pending=[value];total=0
    while pending and total<=limit:
        item=pending.pop();identity=id(item)
        if identity in seen:continue
        seen.add(identity);total+=sys.getsizeof(item)
        if isinstance(item,dict):pending.extend(item.keys());pending.extend(item.values())
        elif isinstance(item,(list,tuple)):pending.extend(item)
    return total


class CompletionWriters:
    def __init__(self,run,cancelled):
        self.run=run;self.cancelled=cancelled;self.guard=Condition()
        settings=run_storage(run);workers=settings.get('writers_per_disk',2)
        roots=settings.get('completed_frames_roots',())
        if len(roots)>1:
            devices=set()
            for root in roots:
                path=Path(root)
                while not path.exists() and path.parent!=path:path=path.parent
                devices.add(path.stat().st_dev)
            workers*=len(devices)
        # Queue ownership and disk throughput are different budgets. New
        # workbench runs can buffer a preparation wave without adding writers.
        self.units=settings.get('queue_units',max(2*workers,settings.get('unit_prepare_workers',1)))
        self.capacity=settings.get('queue_bytes',256*1024*1024)
        self.count=0;self.bytes=0;self.closed=False
        self.pool=ThreadPoolExecutor(max_workers=workers,thread_name_prefix='result-writer')

    def submit(self,value,action,*,unit=None):
        from ..native_unit import NativeOwnedOutcome
        started=monotonic()
        # Encoded cards expand in the writer. Charge the same exclusive
        # allowance as an owned native result without walking a Python tree.
        weight=self.capacity if isinstance(value,(NativeOwnedOutcome,bytes)) else resident_size(value,self.capacity)
        measured=monotonic();wait_reason='none'
        # One oversized result may enter alone; never deadlock on its own size.
        while True:
            try:check_cancelled(self.cancelled)
            except BaseException:
                LOG.warning('stage=completion_queue status=cancelled run_id=%s unit=%s '
                    'estimate_s=%.6f admission_wait_s=%.6f wait_reason=%s result_bytes=%d',
                    Path(self.run).name,unit,measured-started,monotonic()-measured,wait_reason,weight)
                raise
            with self.guard:
                if self.closed:raise RuntimeError('completion writer is closed')
                if self.count<self.units and (self.count==0 or self.bytes+weight<=self.capacity):
                    self.count+=1;self.bytes+=weight
                    count,owned=self.count,self.bytes
                    break
                wait_reason='unit_limit' if self.count>=self.units else 'byte_limit'
                self.guard.wait(.05)
        admitted=monotonic()
        def finish():
            dispatched=monotonic();status='failed'
            try:
                result=action();status='completed';return result
            finally:
                with self.guard:
                    self.count-=1;self.bytes-=weight;self.guard.notify_all()
                LOG.warning('stage=completion_queue status=%s run_id=%s unit=%s estimate_s=%.6f admission_wait_s=%.6f '
                    'dispatch_wait_s=%.6f action_s=%.6f wait_reason=%s result_bytes=%d queued_units=%d '
                    'queued_bytes=%d limit_units=%d limit_bytes=%d',
                    status,Path(self.run).name,unit,measured-started,admitted-measured,dispatched-admitted,
                    monotonic()-dispatched,wait_reason,weight,count,owned,self.units,self.capacity)
        try:return self.pool.submit(finish)
        except BaseException:
            with self.guard:self.count-=1;self.bytes-=weight;self.guard.notify_all()
            raise

    def __enter__(self):return self
    def __exit__(self,*exc):
        with self.guard:self.closed=True;self.guard.notify_all()
        # Do not cancel queued futures: each owns native handles and must run
        # its finally, including after the caller has cancelled or failed.
        self.pool.shutdown(wait=True)
