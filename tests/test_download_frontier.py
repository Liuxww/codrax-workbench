"""Download depth is independent of input residency and compute retirement."""
from threading import Event, Lock

from perfsage.vnext.source_prefetch import SourcePrefetch


def planned(count, width):
    return [dict(id=i, batch=dict(sources=[dict(source_id=f'{i}-{j}', acquisition_ref=f'{i}-{j}',
                                               size_bytes=1) for j in range(width)])) for i in range(count)]


def exercise(count, width, workers, expected, stragglers=False,prepare_workers=8):
    jobs = planned(count, width)
    release, full, overflow, last = Event(), Event(), Event(), Event()
    started = []
    lock = Lock()

    def acquire(sources, check):
        with lock:
            started.append(sources[0]['source_id'])
            if len(started) == expected:
                full.set()
            elif len(started) > expected:
                overflow.set()
            if len(started) == count:
                last.set()
        if stragglers:
            for row in sources[:-1]:
                owner.source_finished(row)
        while not release.wait(.01):
            check()
        for row in sources:
            owner.source_finished(row)
            owner.source_finished(row)  # Completion notifications are idempotent.
        return sources

    owner = SourcePrefetch(jobs, workers, 10000, acquire, lambda: None, lambda _: True,
                           download_workers=workers,prepare_workers=prepare_workers)
    with owner:
        try:
            assert full.wait(5)
            if not stragglers:
                assert not overflow.wait(.1), 'downloads spread past their unfinished prefix'
            else:
                assert overflow.wait(5), 'slow tail files left download lanes idle'
        finally:
            release.set()
        assert last.wait(5), 'completed inputs retained download turns until compute retirement'
    assert owner.pending_transfers == 0
    assert len(owner.futures) == count, 'download completion retired raw-input ownership'
    assert owner.resident == count * width
    for job in jobs:
        assert owner.acquired(job['batch']['sources']) == job['batch']['sources']
        owner.release(job)
    assert owner.resident == 0 and not owner.by_source and not owner.finished_sources


def test_large_units_concentrate_downloads_without_waiting_for_compute():
    exercise(20, 8, 43, 8)


def test_wide_preparation_pool_can_receive_more_than_eight_large_units():
    exercise(211, 8, 48, 16, prepare_workers=16)
    exercise(24, 8, 12, 12, prepare_workers=16)


def test_small_units_widen_prefix_to_fill_download_lease():
    exercise(50, 1, 43, 43)


def test_slow_tail_sources_do_not_starve_new_downloads():
    exercise(20, 8, 43, 8, stragglers=True)
