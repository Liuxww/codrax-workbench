"""Real executor shutdown semantics on every supported Python runtime."""
from threading import Event
import time

import pytest

from perfsage.workbench.evolution_collection import GapCollectionPump


@pytest.mark.parametrize('state', ['idle', 'queued', 'running'])
def test_close_cancels_queued_work_without_waiting_or_restarting(state):
    pump = GapCollectionPump(None)
    entered, release, called = Event(), Event(), Event()

    def occupy_worker():
        entered.set()
        assert release.wait(5)

    def batch():
        called.set()
        if state == 'running':
            occupy_worker()

    pump._batch = batch
    blocker = None
    try:
        if state == 'queued':
            blocker = pump.pool.submit(occupy_worker)
            assert entered.wait(5)
        if state != 'idle':
            pump.kick()
        if state == 'running':
            assert entered.wait(5)
        before = time.monotonic()
        pump.close()
        pump.close()
        assert time.monotonic() - before < 1
        assert pump.stop_event.is_set()
        previous = pump.future
        pump.kick()
        assert pump.future is previous
        if state == 'queued':
            assert previous.cancelled()
            assert not called.is_set()
        if state == 'running':
            assert not previous.cancelled()
            assert not previous.done()
    finally:
        release.set()
        # Public cleanup remains compatible even when the old close fails.
        pump.pool.shutdown(wait=True)
    if blocker is not None:
        blocker.result()
    if state == 'running':
        pump.future.result()
    if state == 'queued':
        assert not called.is_set()
