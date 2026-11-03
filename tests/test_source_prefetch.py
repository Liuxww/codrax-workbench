"""The shared/version acquisition window is independent of byte headroom."""
from threading import Event
import time

from perfsage.vnext.source_prefetch import SourcePrefetch


def test_byte_headroom_does_not_allow_unbounded_prefetch():
    jobs=[dict(batch=dict(sources=[dict(source_id=str(index),acquisition_ref=str(index),size_bytes=1)]))
          for index in range(6)]
    acquired=[Event() for _ in jobs]
    def acquire(sources,check):
        check();acquired[int(sources[0]['source_id'])].set()
        return sources
    with SourcePrefetch(jobs,1,1024,acquire,lambda:None,lambda job:True) as owner:
        assert acquired[1].wait(5)
        assert not acquired[2].wait(.05)
        assert owner.acquired(jobs[0]['batch']['sources'])==jobs[0]['batch']['sources']
        owner.release(jobs[0])
        assert acquired[2].wait(5)
        assert not acquired[3].is_set()
        deadline=time.monotonic()+5
        while not owner.ready(jobs[2]):
            assert time.monotonic()<deadline
            time.sleep(.01)
