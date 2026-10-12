"""Bounded, ordered execution prefetch; no facts or analysis policy."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager


@contextmanager
def prepared_batches(jobs, capacity, prepare, release, check, *, parallel=True):
    """Reserve Trace slots until consumed, including completed prefetched facts.

    Exact executions can use the remaining slots. Ambiguous batches remain a
    barrier. Consumption is ordered so task-wide decisions/budgets stay stable.
    On failure, drain producers before releasing their DB/query resources.
    """
    capacity = max(1, capacity)
    pending = []
    cursor = 0
    reserved = 0
    pool = ThreadPoolExecutor(max_workers=capacity) if parallel and capacity > 1 else None

    def admit():
        nonlocal cursor, reserved
        while cursor < len(jobs) and reserved < capacity:
            check()
            job = jobs[cursor]
            exact = len(job['batch']['case_identities']) == 1
            if not exact and reserved:
                break
            slots = min(capacity - reserved, max(1, len(job['batch']['sources'])))
            if not exact or pool is None:
                slots = capacity
            future = pool.submit(prepare, job, slots) if pool else None
            pending.append((job, slots, future))
            reserved += slots
            cursor += 1
            if not exact or pool is None:
                break

    def consume():
        nonlocal reserved
        admit()
        while pending:
            job, slots, future = pending.pop(0)
            result = future.result() if future else prepare(job, slots)
            try:
                check()
                yield job, result
            finally:
                release(result)
                reserved -= slots
            admit()

    iterator = consume()
    try:
        yield iterator
    finally:
        iterator.close()
        # Cancel work that has not started. Running work owns its resources
        # until preparation finishes; never delete underneath a query borrower.
        for _, _, future in pending:
            if future:
                future.cancel()
        if pool:
            pool.shutdown(wait=True)
        for _, _, future in pending:
            if future and not future.cancelled() and future.exception() is None:
                release(future.result())
