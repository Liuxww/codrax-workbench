"""Completion-driven compute admission, ordered publication, separate residency."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from threading import Condition, Thread
from .source_lifecycle import SourceCapacityError


@contextmanager
def prepared_batches(jobs, capacity, prepare, release, check, *, parallel=True,
                     byte_capacity=None, can_admit=lambda: True):
    """Return compute slots on completion; keep raw bytes until ordered release."""
    capacity = max(1, capacity)
    if not parallel or capacity == 1:
        def serial():
            for job in jobs:
                check()
                owned=[row for row in job['batch']['sources'] if row.get('acquisition_ref')]
                if byte_capacity is not None and owned and all(row.get('size_bytes') for row in owned) and sum(int(row['size_bytes']) for row in owned)>byte_capacity:
                    raise SourceCapacityError('case raw inputs exceed resident storage budget')
                result=prepare(job,capacity)
                try:
                    check();yield job,result
                finally:release(result)
        iterator=serial()
        try:yield iterator
        finally:iterator.close()
        return
    pool=ThreadPoolExecutor(max_workers=capacity,thread_name_prefix='case-prepare')
    guard=Condition();pending=[];active={};cursor=0;reserved=0;resident_bytes=0
    stopped=False;admission_error=None

    def coordinate():
        nonlocal cursor,reserved,resident_bytes,admission_error
        try:
            with guard:
                while not stopped:
                    for future in list(active):
                        if future.done():reserved-=active.pop(future)
                    while cursor<len(jobs) and reserved<capacity and not stopped:
                        check()
                        if not can_admit():break
                        job=jobs[cursor]
                        owned=[row for row in job['batch']['sources'] if row.get('acquisition_ref')]
                        weight=0
                        if byte_capacity is not None and owned:
                            weight=sum(int(row.get('size_bytes') or row.get('max_size_bytes') or byte_capacity) for row in owned)
                            if any(not row.get('size_bytes') for row in owned):weight=min(byte_capacity,weight)
                            if weight>byte_capacity:raise SourceCapacityError('case raw inputs exceed resident storage budget')
                            if resident_bytes+weight>byte_capacity:break
                        slots=min(capacity-reserved,max(1,len(job['batch']['sources'])))
                        future=pool.submit(prepare,job,slots)
                        active[future]=slots;reserved+=slots;resident_bytes+=weight
                        pending.append((job,future,weight));cursor+=1
                        guard.notify_all()
                    if cursor==len(jobs) and not active:return
                    guard.wait(.05)
        except BaseException as exc:
            with guard:
                admission_error=exc;guard.notify_all()

    owner=Thread(target=coordinate,name='case-admission',daemon=True);owner.start()
    def consume():
        nonlocal resident_bytes
        while True:
            with guard:
                while not pending:
                    if admission_error is not None:raise admission_error
                    if cursor==len(jobs):return
                    guard.wait(.05);check()
                job,future,weight=pending[0]
            while not future.done():
                wait([future],timeout=.1);check()
            result=future.result()
            with guard:pending.pop(0)
            try:
                check();yield job,result
            finally:
                release(result)
                with guard:resident_bytes-=weight;guard.notify_all()
    iterator=consume()
    try:yield iterator
    finally:
        iterator.close()
        with guard:stopped=True;guard.notify_all()
        owner.join()
        for _,future,_ in pending:future.cancel()
        pool.shutdown(wait=True)
        for _,future,_ in pending:
            if not future.cancelled() and future.exception() is None:release(future.result())
