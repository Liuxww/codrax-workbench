"""Known-size transfer reservation, no per-block SQL/scan/gate, quota preserved."""
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor
import pytest
from test_workbench_inputs import environment
from perfsage.workbench.inputs import UploadSink
from perfsage.workbench.contracts import WorkbenchError


def test_two_reserved_200mb_downloads_stream_in_parallel_under_sql_writer(environment,monkeypatch):
    store,_=environment
    size=200*1024*1024
    sinks=[UploadSink(store,'project','user','trace%d.ftrace'%i,serialize_stream_writes=False) for i in range(2)]
    for sink in sinks:sink.reserve(size)
    barrier=Barrier(2)
    class Stream:
        def __init__(self,stream):self.stream=stream;self.first=True
        def __getattr__(self,name):return getattr(self.stream,name)
        def write(self,block):
            if self.first:
                self.first=False;barrier.wait(timeout=10)
            return self.stream.write(block)
    for sink in sinks:sink.stream=Stream(sink.stream)
    original=UploadSink._capacity_guard
    def forbidden(*args):raise AssertionError('per-block project gate or capacity scan')
    monkeypatch.setattr(UploadSink,'_capacity_guard',forbidden)
    def download(sink):
        block=b'x'*1024*1024
        for _ in range(200):sink.write(block)
        return sink.size
    try:
        with store.db(write=True):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures=[pool.submit(download,sink) for sink in sinks]
                assert [future.result(timeout=30) for future in futures]==[size,size]
    finally:monkeypatch.setattr(UploadSink,'_capacity_guard',original)
    for sink in sinks:
        accepted=sink.finish()
        assert sink.destination.stat().st_size==size and not sink.reservation.exists()
        with store.db() as db:assert db.execute('select size from assets where id=?',(accepted['asset_id'],)).fetchone()[0]==size


def test_reservation_prevents_concurrent_overcommit_and_abort_returns_quota(environment):
    store,_=environment
    limits={'max_project_bytes':100,'max_upload_bytes':100}
    first=UploadSink(store,'project','user','one.ftrace',limits=limits,serialize_stream_writes=False)
    second=UploadSink(store,'project','user','two.ftrace',limits=limits,serialize_stream_writes=False)
    try:
        first.reserve(80)
        with pytest.raises(WorkbenchError,match='capacity_exceeded'):second.reserve(30)
        first.abort();second.reserve(30);second.write(b'x'*30)
        assert second._disk_usage()==30
    finally:first.abort();second.abort()


def test_reservation_cleanup_failure_keeps_published_asset(environment,monkeypatch):
    store,_=environment
    sink=UploadSink(store,'project','user','one.ftrace',serialize_stream_writes=False)
    sink.reserve(8);sink.write(b'abcdefgh')
    original=__import__('pathlib').Path.unlink
    def unlink(path,*args,**kwargs):
        if path==sink.reservation:raise OSError('synthetic metadata cleanup failure')
        return original(path,*args,**kwargs)
    monkeypatch.setattr(__import__('pathlib').Path,'unlink',unlink)
    accepted=sink.finish()
    assert sink.destination.read_bytes()==b'abcdefgh'
    assert sink._disk_usage()==8  # Orphan reservation has no remaining part owner.
    with store.db() as db:assert db.execute('select available from assets where id=?',(accepted['asset_id'],)).fetchone()[0]==1
