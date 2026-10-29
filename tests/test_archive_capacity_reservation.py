"""Archive expansion shares upload quota before any member is written."""
from zipfile import ZipFile, ZIP_DEFLATED
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.inputs import UploadSink, prepare_dataset
from test_workbench_inputs import environment, TRACE


def uploaded(store, tmp_path, limits):
    archive = tmp_path / 'bundle.zip'
    with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as writer:
        writer.writestr('one.ftrace', TRACE * 10)
    sink = UploadSink(store, 'project', 'user', archive.name, limits=limits)
    sink.write(archive.read_bytes())
    return sink.finish()


def test_remaining_quota_is_checked_before_opening_archive_members(environment, tmp_path, monkeypatch):
    store, _ = environment
    limits = dict(max_project_bytes=len(TRACE) * 10 + 20)
    record = uploaded(store, tmp_path, limits)
    opened = []
    original = ZipFile.open
    def opening(self, *args, **kwargs):
        opened.append(args[0])
        return original(self, *args, **kwargs)
    monkeypatch.setattr(ZipFile, 'open', opening)
    with pytest.raises(WorkbenchError, match='capacity_exceeded'):
        prepare_dataset(store, record['id'])
    assert opened == []
    assert not list((store.project_dir('project') / 'uploads').glob('zip-*'))


def test_expansion_reservation_blocks_concurrent_upload_and_is_released(environment, tmp_path, monkeypatch):
    store, _ = environment
    limits = dict(max_project_bytes=len(TRACE) * 10 + 500)
    record = uploaded(store, tmp_path, limits)
    original = ZipFile.open
    def opening(self, *args, **kwargs):
        contender = UploadSink(store, 'project', 'user', 'contender.ftrace', limits=limits)
        try:
            with pytest.raises(WorkbenchError, match='capacity_exceeded'):
                contender.write(b'x' * 500)
        finally:
            contender.abort()
        return original(self, *args, **kwargs)
    monkeypatch.setattr(ZipFile, 'open', opening)
    first = prepare_dataset(store, record['id'])
    assert len(first['entries']) == 1
    assert not list((store.project_dir('project') / 'uploads').glob('*.capacity.*'))
    # A replay needs no second reservation for already registered members.
    assert prepare_dataset(store, record['id']) == first


def test_cancelled_expansion_releases_reservation_and_partial_members(environment, tmp_path, monkeypatch):
    store, _ = environment
    record = uploaded(store, tmp_path, dict(max_project_bytes=10000))
    original = ZipFile.open
    stop = [False]
    def opening(self, *args, **kwargs):
        stop[0] = True
        return original(self, *args, **kwargs)
    monkeypatch.setattr(ZipFile, 'open', opening)
    with pytest.raises(WorkbenchError, match='cancelled'):
        prepare_dataset(store, record['id'], cancelled=lambda: stop[0])
    directory = store.project_dir('project') / 'uploads'
    assert not list(directory.glob('zip-*'))
    assert not list(directory.glob('*.capacity.*'))
    assert not list(directory.glob('*.part'))


def test_slow_unreserved_downloads_share_the_same_capacity_fence(environment, monkeypatch):
    store, _ = environment
    limits = dict(max_project_bytes=10, max_upload_bytes=10)
    first = UploadSink(store, 'project', 'user', 'first.ftrace', limits=limits, serialize_stream_writes=False)
    second = UploadSink(store, 'project', 'user', 'second.ftrace', limits=limits, serialize_stream_writes=False)
    entered, release, checked = Event(), Event(), Event()
    original = first.stream
    class SlowDisk:
        def __getattr__(self, key):
            return getattr(original, key)
        def write(self, block):
            entered.set()
            assert release.wait(3)
            return original.write(block)
    first.stream = SlowDisk()
    check = second._ensure_capacity
    def checking(*args):
        result = check(*args)
        checked.set()
        return result
    monkeypatch.setattr(second, '_ensure_capacity', checking)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(first.write, b'123456')
            assert entered.wait(3)
            two = pool.submit(second.write, b'123456')
            checked.wait(.2)
            release.set()
            one.result(timeout=3)
            with pytest.raises(WorkbenchError, match='capacity_exceeded'):
                two.result(timeout=3)
    finally:
        release.set()
        first.abort()
        second.abort()


def test_failed_archive_cleanup_keeps_its_capacity_reservation(environment, tmp_path, monkeypatch):
    import shutil
    store, _ = environment
    record = uploaded(store, tmp_path, dict(max_project_bytes=10000))
    directory = store.project_dir('project') / 'uploads'
    stop = [False]
    opening, remove = ZipFile.open, shutil.rmtree
    def cancelling(self, *args, **kwargs):
        stop[0] = True
        return opening(self, *args, **kwargs)
    def failed_cleanup(stage, *args, **kwargs):
        # Releasing quota first lets another writer over-admit while these
        # owned, unregistered members remain on disk.
        with store.db() as db:
            assert db.execute("SELECT reserved_bytes FROM input_capacity_projects WHERE project_id='project'").fetchone()[0]>0
        raise OSError('archive cleanup denied')
    try:
        with monkeypatch.context() as patch:
            patch.setattr(ZipFile, 'open', cancelling)
            patch.setattr(shutil, 'rmtree', failed_cleanup)
            with pytest.raises(OSError, match='archive cleanup denied'):
                prepare_dataset(store, record['id'], cancelled=lambda: stop[0])
        with store.db() as db:
            assert db.execute("SELECT reserved_bytes FROM input_capacity_projects WHERE project_id='project'").fetchone()[0]>0
    finally:
        for stage in directory.glob('zip-*'):
            remove(stage)
        for pattern in ('*.capacity.*', '*.part'):
            for owned in directory.glob(pattern):
                owned.unlink()
