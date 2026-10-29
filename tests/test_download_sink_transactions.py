"""Parallel download streams do not acquire SQLite's global write lock."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier, Event, Lock
import hashlib
import subprocess
import sys

import pytest

from test_workbench_inputs import environment
from perfsage.workbench.inputs import UploadSink
from perfsage.workbench.contracts import WorkbenchError


def _finished_tool(sink):
    with subprocess.Popen([sys.executable,'-B','-c','pass']) as process:
        sink.bind_external(process.pid)
        process.wait(timeout=10)
    sink.external_finished()


@pytest.mark.parametrize('external',[False,True])
def test_download_transfer_does_not_wait_for_project_publication(environment,monkeypatch,external):
    from perfsage.vnext.task_publication import PublicationGate
    store,_=environment
    sink=UploadSink(store,'project','user','download.sys',serialize_stream_writes=False)
    workspace=store.root/'upload-capacity'
    try:
        with PublicationGate(workspace,'project').hold():
            if external:
                sink.prepare_external(6)
                sink.temporary.write_bytes(b'123456')
                _finished_tool(sink)
                sink.accept_external(lambda:False)
            else:sink.write(b'123456')
            assert sink.size==6
            accepted=sink.finish()
        assert not sink.temporary.exists() and sink.destination.read_bytes()==b'123456'
        with store.db() as db:
            assert db.execute('SELECT COUNT(*) FROM assets WHERE id=?',(accepted['asset_id'],)).fetchone()[0]==1
    finally:sink.abort()


def test_two_200_mib_download_streams_progress_with_service_writer_held(environment,monkeypatch):
    store,_=environment
    original=store.db;writes=[];lock=Lock();streaming=Event()
    @contextmanager
    def observed(write=False,**options):
        if write:
            if streaming.is_set():raise AssertionError('streaming attempted a SQLite write transaction')
            with lock:writes.append(True)
        with original(write=write,**options) as db:yield db
    monkeypatch.setattr(store,'db',observed)
    sinks=[UploadSink(store,'project','user','download%d.sys'%i,serialize_stream_writes=False) for i in range(2)]
    for sink in sinks:sink.reserve(200*1024*1024)
    writes.clear()
    block=b'x'*(1024*1024)
    def download(sink):
        for _ in range(200):sink.write(block)
        return sink.size
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            # Actual BEGIN IMMEDIATE on a separate connection remains held
            # throughout both streams. No sleep or simulated SQLite error.
            with original(write=True):
                streaming.set()
                futures=[pool.submit(download,sink) for sink in sinks]
                # Check writer independence, not disk throughput. The observer
                # fails immediately on an attempted SQLite write transaction.
                assert [future.result(timeout=60) for future in futures]==[200*1024*1024]*2
                streaming.clear()
                assert writes==[]
        accepted=[sink.finish() for sink in sinks]
        assert len(writes)==2  # One publication transaction per complete file.
        with original() as db:
            rows=db.execute('SELECT id,size,sha256 FROM assets ORDER BY id').fetchall()
        expected=hashlib.sha256()
        for _ in range(200):expected.update(block)
        assert len(rows)==2 and all(row['size']==200*1024*1024 and row['sha256']==expected.hexdigest() for row in rows)
        assert {row['id'] for row in rows}=={row['asset_id'] for row in accepted}
    finally:
        streaming.clear()
        for sink in sinks:
            sink.abort();sink.destination.unlink(missing_ok=True)


def test_concurrent_unknown_size_streams_cannot_overcommit(environment):
    store,_=environment;limits={'max_upload_bytes':10,'max_project_bytes':10}
    sinks=[UploadSink(store,'project','user','download%d.sys'%i,limits=limits,serialize_stream_writes=False) for i in range(2)]
    barrier=Barrier(2)
    def write(sink):
        barrier.wait(timeout=10)
        try:sink.write(b'123456');return True
        except WorkbenchError as exc:
            assert exc.code=='capacity_exceeded';return False
    with ThreadPoolExecutor(max_workers=2) as pool:written=list(pool.map(write,sinks))
    assert sum(written)==1
    accepted=sinks[written.index(True)].finish()
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==1
        assert db.execute('SELECT size FROM assets WHERE id=?',(accepted['asset_id'],)).fetchone()[0]==6


def test_external_tool_polling_and_hashing_do_not_open_write_transactions(environment,monkeypatch):
    store,_=environment
    sink=UploadSink(store,'project','user','tool.sys',serialize_stream_writes=False)
    original=store.db
    @contextmanager
    def read_only(write=False):
        assert not write,'download monitoring must not acquire a write transaction'
        with original() as db:yield db
    sink.prepare_external(13)
    sink.temporary.write_bytes(b'tool-download')
    _finished_tool(sink)
    monkeypatch.setattr(store,'db',read_only)
    try:
        sink.check_external(13)
        sink.accept_external(lambda:False)
        assert sink.size==13 and sink.digest.hexdigest()==hashlib.sha256(b'tool-download').hexdigest()
    finally:
        monkeypatch.setattr(store,'db',original)
        sink.abort()


def test_stream_upload_limit_still_aborts_before_publication(environment):
    store,_=environment
    sink=UploadSink(store,'project','user','too-large.sys',limits={'max_upload_bytes':3},serialize_stream_writes=False)
    with pytest.raises(WorkbenchError,match='upload_too_large'):sink.write(b'1234')
    assert not sink.temporary.exists()
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==0
