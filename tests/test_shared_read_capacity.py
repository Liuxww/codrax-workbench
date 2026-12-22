"""Shared-directory admission across independent analysis runs."""
from concurrent.futures import ThreadPoolExecutor
import errno
import io
import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from perfsage import native_unit
from perfsage.vnext import case_working_set as copies
from test_shared_working_prefetch import jobs, wait_ready


def owner(root, name, device, check=lambda: None, *, buffered=True):
    run = root / name
    run.mkdir()
    (run / 'import.json').write_text(json.dumps({
        '_runtime_storage': {'control': str(root), 'copy_workers_per_server': 1}
    }), encoding='utf8')
    job, = jobs(run / 'shared', 1)
    job['batch']['sources'][0]['file_identity']['fingerprint'][0] = device
    prefetch = copies.WorkingSetPrefetch(run, [job], 1, check, lambda job: True)
    if buffered:
        prefetch.prefer_buffer(job)
    return prefetch, job


def read(prefetch, job):
    wait_ready(prefetch, job)
    return prefetch.read_buffers(job, reservation=1024**2, max_trace_bytes=1024**2,
                                 cancelled=lambda: False)


@pytest.mark.parametrize('copy_first', [False, True])
def test_aliases_share_read_capacity_before_stat(tmp_path, monkeypatch, copy_first):
    monkeypatch.setattr(copies, '_cifs_servers', lambda: {1: 'host', 2: 'host', 3: 'other'})
    first, a = owner(tmp_path, 'first', 1, buffered=not copy_first)
    second, b = owner(tmp_path, 'second', 2)
    third, c = owner(tmp_path, 'third', 3)
    held, release, attempted = Event(), Event(), Event()
    original = Path.is_file

    def remote_stat(path):
        if path.parent.name == 'shared':
            if path.parent.parent.name == 'first':
                held.set()
                assert release.wait(10)
            elif path.parent.parent.name == 'second':
                attempted.set()
                if not release.is_set():
                    raise OSError(errno.EMFILE, 'Too many open files', str(path))
        return original(path)

    monkeypatch.setattr(Path, 'is_file', remote_stat)
    with first, second, third, ThreadPoolExecutor(2) as pool:
        try:
            if not copy_first:
                initial = pool.submit(read, first, a)
            assert held.wait(5)
            waiting = pool.submit(read, second, b)
            assert read(third, c)[1][0] is not None
            assert not attempted.wait(.2)
        finally:
            release.set()
        assert waiting.result(5)[1][0] is not None
        assert attempted.is_set()
        if copy_first:
            wait_ready(first, a)
            assert first.acquired_job(a)[0]['status'] == 'observed'
        else:
            assert initial.result(5)[1][0] is not None


def test_waiting_for_share_is_cancellable(tmp_path, monkeypatch):
    monkeypatch.setattr(copies, '_cifs_servers', lambda: {1: 'host'})
    cancel = Event()
    def check():
        if cancel.is_set():
            raise native_unit.NativeUnitCancelled('stopped')

    prefetch, job = owner(tmp_path, 'waiting', 1, check)
    with prefetch, ThreadPoolExecutor(1) as pool:
        with prefetch._read_slot(job['batch']['sources'][0]):
            pending = pool.submit(read, prefetch, job)
            with pytest.raises(TimeoutError):
                pending.result(.2)
            cancel.set()
            with pytest.raises(native_unit.NativeUnitCancelled, match='stopped'):
                pending.result(3)


def test_buffer_reads_once_and_isolates_failed_stat(tmp_path, monkeypatch):
    planned = jobs(tmp_path / 'shared', 1, 2)
    run = tmp_path / 'run'
    run.mkdir()
    job, = planned
    sources = job['batch']['sources']
    bad, good = [Path(s['path']) for s in sources]
    original = Path.is_file
    expected = good.read_bytes()

    def remote_stat(path):
        if path == bad:
            raise OSError(errno.EMFILE, 'Too many open files', str(path))
        return original(path)

    monkeypatch.setattr(Path, 'is_file', remote_stat)
    prefetch = copies.WorkingSetPrefetch(run, planned, 1, lambda: None, lambda job: True)
    prefetch.prefer_buffer(job)
    with prefetch, patch('io.open', wraps=io.open) as probe, patch('builtins.open', wraps=open) as raw:
        rows, buffers = read(prefetch, job)
        assert not any(call.args[0] == good for call in probe.call_args_list)
        assert sum(str(call.args[0]).endswith(good.name) for call in raw.call_args_list) == 1
    assert rows[0]['status'] == 'failed' and 'Errno 24' in rows[0]['error']
    assert buffers[0] is None and bytes(buffers[1]) == expected
