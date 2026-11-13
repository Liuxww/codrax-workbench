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
def disk_writer(run,target,cancelled=lambda:False):
    settings=run_storage(run)
    root=Path(settings.get('control',Path(run).parent))/'io-capacity'
    path=Path(target).resolve()
    while not path.exists():path=path.parent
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
        LOG.warning('stage=result_writer device=%s wait_s=%.6f write_s=%.6f slots=%d',
                    device,acquired-started,monotonic()-acquired,count)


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
        self.units=settings.get('queue_units',2*workers)
        self.capacity=settings.get('queue_bytes',256*1024*1024)
        self.count=0;self.bytes=0;self.closed=False
        self.pool=ThreadPoolExecutor(max_workers=workers,thread_name_prefix='result-writer')

    def submit(self,value,action):
        from ..native_unit import NativeOwnedOutcome
        weight=self.capacity if isinstance(value,NativeOwnedOutcome) else resident_size(value,self.capacity)
        # One oversized result may enter alone; never deadlock on its own size.
        while True:
            check_cancelled(self.cancelled)
            with self.guard:
                if self.closed:raise RuntimeError('completion writer is closed')
                if self.count<self.units and (self.count==0 or self.bytes+weight<=self.capacity):
                    self.count+=1;self.bytes+=weight;break
                self.guard.wait(.05)
        def finish():
            try:
                return action()
            finally:
                with self.guard:
                    self.count-=1;self.bytes-=weight;self.guard.notify_all()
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
