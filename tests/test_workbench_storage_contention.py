"""Real SQLite contention during asset publication; no real traces or network."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import sqlite3
import time
import hashlib
import json
from types import SimpleNamespace

import pytest

from test_workbench_inputs import environment
from perfsage.workbench import storage
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.inputs import UploadSink


def test_download_publication_survives_writer_beyond_old_ten_second_limit(environment):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'download.sys', serialize_stream_writes=False)
    sink.write(b'already downloaded bytes')
    waiting = Event()
    def publish():
        waiting.set()
        return sink.finish(cancelled=lambda: False)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.db(write=True):
            future = pool.submit(publish)
            assert waiting.wait(5)
            time.sleep(11)
            assert not future.done()
            with store.db() as db:
                assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 0
        result = future.result(timeout=10)
    assert sink.destination.read_bytes() == b'already downloaded bytes'
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets WHERE id=?', (result['asset_id'],)).fetchone()[0] == 1


def test_cancel_during_publication_lock_wait_leaves_no_asset(environment):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'cancel.sys', serialize_stream_writes=False)
    sink.write(b'bytes')
    cancelled, waiting = Event(), Event()
    def check():
        waiting.set()
        return cancelled.is_set()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.db(write=True):
            future = pool.submit(sink.finish, cancelled=check)
            assert waiting.wait(5)
            cancelled.set()
            with pytest.raises(WorkbenchError, match='cancelled'):
                future.result(timeout=2)
    assert not sink.temporary.exists() and not sink.destination.exists()
    from perfsage.workbench.input_capacity import recover_stopped_writers,cancellation_marker
    recover_stopped_writers(store)
    assert not cancellation_marker(sink.temporary).exists()
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 0
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects WHERE project_id=?',('project',)).fetchone()[0]==0


def test_writer_deadline_does_not_enter_body_and_remains_usable(environment, monkeypatch,caplog):
    store, _ = environment
    monkeypatch.setattr(storage, 'WRITE_LOCK_WAIT_SECONDS', .2)
    def blocked():
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match='locked'):
            with store.db(write=True):
                pytest.fail('transaction body entered without writer ownership')
        return time.monotonic() - started
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.db(write=True):
            elapsed = pool.submit(blocked).result(timeout=3)
    assert .15 <= elapsed < 2
    message=next(record.getMessage() for record in caplog.records if 'status=lock_timeout' in record.getMessage())
    assert str(store.path) in message
    assert 'statement=BEGIN IMMEDIATE' in message
    assert 'pid=' in message and 'thread=' in message and 'caller=' in message
    with store.db(write=True) as db:
        db.execute("INSERT INTO settings VALUES('after-timeout','ok')")


def test_cancel_during_quota_admission_closes_part_without_waiting_for_writer(environment):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'admission.sys', serialize_stream_writes=False)
    cancelled, waiting = Event(), Event()
    def check():
        waiting.set()
        return cancelled.is_set()
    sink.capacity_cancelled = check
    def reserve():
        try:
            sink.reserve(64)
        finally:
            sink.abort()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.db(write=True):
            future = pool.submit(reserve)
            assert waiting.wait(5)
            cancelled.set()
            with pytest.raises(WorkbenchError, match='cancelled'):
                future.result(timeout=2)
    assert not sink.temporary.exists() and not sink.destination.exists()
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0] == 0
        assert db.execute('SELECT reserved_bytes FROM input_capacity_projects WHERE project_id=?',
                          ('project',)).fetchone()[0] == 0


def test_body_error_rolls_back_without_replay(environment):
    store, _ = environment
    calls = []
    with pytest.raises(sqlite3.OperationalError, match='database is locked'):
        with store.db(write=True) as db:
            calls.append(True)
            db.execute("INSERT INTO settings VALUES('rolled-back','value')")
            raise sqlite3.OperationalError('database is locked')
    assert calls == [True]
    with store.db() as db:
        assert db.execute("SELECT 1 FROM settings WHERE key='rolled-back'").fetchone() is None


def test_non_contention_error_is_not_retried(environment):
    store, _ = environment
    with store.db(write=True) as db:
        started=time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match='within a transaction'):
            storage._acquire_write(db, None)
        assert time.monotonic()-started < 2
        db.execute("INSERT INTO settings VALUES('original-transaction','still-active')")


def test_version_transfer_publishes_once_after_lock_contention(environment):
    from perfsage.workbench.version_transfer import acquire_item
    from perfsage.workbench.storage import encode
    from perfsage.workbench.contracts import LIMITS
    store, _ = environment
    data=b'downloaded version source'
    request=dict(limits=LIMITS,sources=[])
    dataset=dict(id='version-data',creator='user')
    job=dict(id='version-job',project_id='project',attempt=1)
    group=dict(selection_id='selection',side='target',snapshot_id='snapshot',version_id='v1')
    item=dict(id='source',name='version.sys',size=len(data),sha256=hashlib.sha256(data).hexdigest(),
              revision='r1',kind='trace')
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,0)',
                   (dataset['id'],'project','user','ready',encode(request)))
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) '
                   'VALUES(?,?,?,?,?,?,?,?,?,0,0)',
                   (job['id'],'project','user','analysis','once','digest','{}','running',1))
    downloaded=Event();publish=Event();calls=[]
    def transfer(message,sink,cancelled):
        calls.append(message)
        sink.write(data)
        downloaded.set()
        assert publish.wait(5)
    provider=SimpleNamespace(settings={},transfer=transfer)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(acquire_item,store,job,dataset,request,provider,group,item,'context','trace',lambda:False)
        assert downloaded.wait(5)
        with store.db(write=True):
            publish.set()
            time.sleep(.3)
            assert not future.done()
        asset=future.result(timeout=5)
    assert len(calls)==1 and asset['sha256']==item['sha256']
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==1
        saved=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset['id'],)).fetchone()[0])
    assert saved['version_completed'][encode(['selection','source'])]==asset['id']
