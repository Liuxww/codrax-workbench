"""Check actual on-disk retirement and cross-process admission without service SQL."""
import json
import multiprocessing
from threading import Event
from types import SimpleNamespace

import pytest

from perfsage.vnext.source_prefetch import SourcePrefetch
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_trace_budget import TraceBudget
from perfsage.workbench.version_trace_retention import gate


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv('CODRAX_TRACE_RESIDENT_BYTES', '10')
    monkeypatch.setenv('CODRAX_TRACE_MIN_FREE_BYTES', '0')
    return SimpleNamespace(root=tmp_path)


def _write(path, size):
    target = path / 'source' / 'capture.sys'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b'x' * size)
    return target


def _other_job(store, waiting, admitted):
    with gate(store, 'second').hold():
        budget = TraceBudget(store, 'second')
        budget.reserve('b', [store.root/'b'], 5, waiting.set)
        admitted.set()
        budget.close()


def test_process_waits_for_real_unlink_and_exclusive_oversize(store):
    context = multiprocessing.get_context('spawn')
    waiting, admitted = context.Event(), context.Event()
    with gate(store, 'first').hold():
        budget = TraceBudget(store, 'first')
        path = store.root/'a'
        assert budget.reserve('a', [path], 15, lambda: None) == 15
        target = _write(path, 15)
        budget.settle('a')
        other = context.Process(target=_other_job, args=(store, waiting, admitted))
        other.start()
        try:
            assert waiting.wait(8) and not admitted.wait(.25)
            target.unlink()
            budget.settle('a', retired=True)
            assert admitted.wait(5)
            other.join(5)
            assert other.exitcode == 0
        finally:
            if other.is_alive():
                other.terminate()
                other.join()
        assert json.loads(budget.path.read_text()) == {}


def test_kept_file_charged_until_deleted_and_resume_is_idempotent(store):
    with gate(store, 'first').hold():
        budget = TraceBudget(store, 'first')
        path = store.root/'a'
        budget.reserve('a', [path], 9, lambda: None)
        target = _write(path, 7)
        budget.settle('a', retired=True)
        with pytest.raises(WorkbenchError, match='retained=7'):
            budget.reserve('b', [store.root/'b'], 5, lambda: None)
        assert budget.reserve('a', [path], 0, lambda: None) == 7
        budget.close()
        target.unlink()
        assert budget.reserve('b', [store.root/'b'], 5, lambda: None) == 5


def test_worker_exit_reclaims_only_unused_reservation(store):
    with gate(store, 'first').hold():
        budget = TraceBudget(store, 'first')
        budget.reserve('a', [store.root/'a'], 9, lambda: None)
        _write(store.root/'a', 3)
    with gate(store, 'second').hold():
        second = TraceBudget(store, 'second')
        second.reserve('b', [store.root/'b'], 7, lambda: None)
        assert json.loads(second.path.read_text())['a']['reserved'] == 3
        with pytest.raises(WorkbenchError, match='Unknown Trace'):
            second.extend('b', 1)


def test_disk_floor(store, monkeypatch):
    monkeypatch.setenv('CODRAX_TRACE_MIN_FREE_BYTES', str(2**60))
    budget = TraceBudget(store, 'first')
    with pytest.raises(WorkbenchError, match='free_space'):
        budget.reserve('a', [store.root/'a'], 7, lambda: None)


def test_100_slow_consumers_stop_at_capacity_then_cancel(store):
    jobs = [dict(batch=dict(sources=[dict(source_id=str(i), acquisition_ref=str(i))]))
            for i in range(100)]
    budget = TraceBudget(store, 'first')
    paths = {}
    waiting = Event()

    def reserve(sources, check):
        key = sources[0]['source_id']
        def poll():
            if key == '2':
                waiting.set()
            check()
        return budget.reserve(key, [store.root/key], 5, poll)

    def acquire(sources, check):
        key = sources[0]['source_id']
        paths[key] = _write(store.root/key, 5)
        budget.settle(key)
        prefetch.source_finished(sources[0])
        return sources

    prefetch = SourcePrefetch(jobs, 16, None, acquire, lambda: None, lambda job: True,
                              download_workers=16, reserve=reserve)
    with prefetch:
        assert waiting.wait(5)
        for job in jobs[:2]:
            prefetch.acquired(job['batch']['sources'])
        assert len(paths) == 2 and prefetch.resident == 10
        assert sum(path.stat().st_size for path in paths.values()) == 10
    assert not prefetch.owner.is_alive()
    budget.close()
    assert all(path.exists() for path in paths.values())


def test_unknown_length_growth_checked_before_write(store):
    from perfsage.workbench.version_trace_files import TraceFileSink
    with gate(store, 'first').hold():
        budget = TraceBudget(store, 'first')
        path = store.root/'a'
        budget.reserve('a', [path], 4, lambda: None)
        budget.reserve('b', [store.root/'b'], 4, lambda: None)
        sink = TraceFileSink(path/'source', dict(size=0, name='a.sys'), {})
        try:
            sink.covered = 4
            sink.extend_budget = lambda delta: budget.extend('a', delta)
            sink.reserve(6)
            sink.reserve(6)
            sink.write(b'abcdef')
            assert json.loads(budget.path.read_text())['a']['reserved'] == 6
            with pytest.raises(WorkbenchError, match='Unknown Trace'):
                sink.write(b'g')
            assert sink.size == 6
        finally:
            sink.abort()
            budget.close()


def test_prefetch_window_counts_completed_inputs_even_when_tiny():
    jobs = [dict(batch=dict(sources=[dict(source_id=str(i), acquisition_ref=str(i))]))
            for i in range(10)]
    events = [Event() for job in jobs]

    def acquire(sources, check):
        owner.source_finished(sources[0])
        events[int(sources[0]['source_id'])].set()
        return sources

    owner = SourcePrefetch(jobs, 1, None, acquire, lambda: None, lambda job: True,
                           download_workers=2)
    with owner:
        assert events[3].wait(3) and not events[4].wait(.2)
        owner.release(jobs[0])
        assert events[4].wait(3)


def test_failed_batch_does_not_refund_while_sibling_can_write():
    job = dict(batch=dict(sources=[dict(source_id='a', acquisition_ref='a')]))
    retired = []

    def failed(sources, check):
        raise OSError('transfer failed')

    with SourcePrefetch([job], 1, None, failed, lambda: None, lambda job: True,
                        download_workers=1, reserve=lambda sources, check: 5,
                        retained=retired.append) as owner:
        owner.owner.join(3)
        with pytest.raises(OSError, match='transfer failed'):
            owner.acquired(job['batch']['sources'])
        owner.release(job)
        assert not retired
