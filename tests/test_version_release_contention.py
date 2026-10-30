"""Real SQLite release contention, including Python 3.8's uncoded errors."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sqlite3
from threading import Event,Lock
import time

import pytest

from test_workbench_inputs import environment
from perfsage.workbench import storage
from perfsage.workbench.storage import encode
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_release import release_item
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from perfsage.vnext.source_preparation import release_sources


def setup_release(environment):
    store,_=environment;root=store.project_dir('project')/'uploads';root.mkdir()
    keys={};entries=[]
    for name in ('a','b'):
        path=root/(name+'.sys');path.write_bytes(('synthetic-'+name).encode())
        key=encode(['selection',name]);keys[name]=key
        entries.append(dict(asset_id=name,path=str(path),side='target',kind='trace'))
    request=dict(version_completed={keys[name]:name for name in keys},sources=list(entries))
    job=dict(id='release-job',project_id='project',attempt=1)
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,manifest,created) VALUES('version','project','user','ready',?,?,0)",
                   (encode(request),encode(dict(entries=entries,complete=True))))
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) VALUES('release-job','project','user','analysis','key','digest','{}','running',1,0,0)")
        for entry in entries:
            path=Path(entry['path']);data=path.read_bytes()
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind) VALUES(?,?,?,?,?,?,?,?,?)',
                       (entry['asset_id'],'version','project',path.name,str(path),hashlib.sha256(data).hexdigest(),len(data),'target','trace'))
    lifecycle=VersionSourceLifecycle.__new__(VersionSourceLifecycle)
    lifecycle.store,lifecycle.job=store,job
    lifecycle.lock,lifecycle.completed=Lock(),0
    lifecycle.progress=lambda *args,**kwargs:None
    lifecycle.objects={name:dict(dataset=dict(id='version'),group=dict(selection_id='selection'),item=dict(id=name)) for name in keys}
    sources={entry['asset_id']:dict(entry,acquired_ref=entry['asset_id']) for entry in entries}
    return store,job,keys,sources,lifecycle


def test_completed_source_release_deletes_inputs_outside_writer(environment,tmp_path,monkeypatch):
    store,job,keys,sources,lifecycle=setup_release(environment)
    run=tmp_path/'run';run.mkdir()
    working=dict(unit_id='unit-a',sources=[sources['a']],manifest={},committed=True,release_safe=True)
    original=Path.unlink
    removed=[]
    def checked(path,*args,**kwargs):
        if path==Path(sources['a']['path']):
            with store.db(write=True) as db:db.execute('SELECT 1')
            removed.append(path)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',checked)
    release_sources(run,working,lifecycle)
    assert working['released'] and lifecycle.completed==1
    assert removed==[Path(sources['a']['path'])]
    with store.db() as db:
        row=db.execute("SELECT request,manifest FROM datasets WHERE id='version'").fetchone()
    assert json.loads(row['request'])['version_completed']=={keys['b']:'b'}
    assert len(json.loads(row['manifest'])['entries'])==1
    assert not Path(sources['a']['path']).exists() and Path(sources['b']['path']).exists()


def test_parallel_case_release_deletes_completed_prepared_sources(environment,tmp_path):
    store,job,keys,sources,lifecycle=setup_release(environment)
    def release(name):
        working=dict(unit_id='unit-'+name,sources=[sources[name]],manifest={},committed=True,release_safe=True)
        release_sources(tmp_path,working,lifecycle)
        return working
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(release,('a','b')))
    assert all(row['released'] for row in results) and lifecycle.completed==2
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        assert db.execute('SELECT COUNT(*) FROM assets WHERE available=1').fetchone()[0]==0
    assert not request['version_completed'] and 'version_release_pending' not in request


@pytest.mark.parametrize('committed,safe',[(False,False),(True,False)])
def test_uncommitted_or_failed_unit_keeps_recovery_sources(environment,tmp_path,committed,safe):
    store,job,keys,sources,lifecycle=setup_release(environment)
    working=dict(unit_id='unit-a',sources=[sources['a']],manifest={},committed=committed,release_safe=safe)
    release_sources(tmp_path,working,lifecycle)
    assert Path(sources['a']['path']).exists() and lifecycle.completed==0
    with store.db() as db:assert db.execute("SELECT available FROM assets WHERE id='a'").fetchone()[0]==1


def test_cancelled_release_never_unlinks_owned_input(environment):
    store,job,keys,sources,lifecycle=setup_release(environment)
    with store.db(write=True) as db:db.execute("UPDATE jobs SET cancel_requested=1 WHERE id='release-job'")
    with pytest.raises(WorkbenchError,match='cancelled'):release_item(store,'version',keys['a'],job)
    assert Path(sources['a']['path']).exists()
    with store.db() as db:assert db.execute("SELECT available FROM assets WHERE id='a'").fetchone()[0]==1


def test_unlink_failure_retains_pending_for_safe_retry(environment,monkeypatch):
    store,job,keys,sources,lifecycle=setup_release(environment)
    path=Path(sources['a']['path']);original=Path.unlink
    def fail(target,*args,**kwargs):
        if target==path:raise OSError('synthetic unlink failure')
        return original(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail)
    with pytest.raises(OSError,match='synthetic'):release_item(store,'version',keys['a'],job)
    with store.db() as db:request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    assert request['version_release_pending'][keys['a']]=='a' and path.exists()
    monkeypatch.setattr(Path,'unlink',original)
    release_item(store,'version',keys['a'],job)
    assert not path.exists()


@pytest.mark.parametrize('message,contended',[
    ('database is locked',True),('database table is locked: settings',True),
    ('database schema is locked: main',True),('database disk image is malformed',False),
    ('disk I/O error',False),('cannot start a transaction within a transaction',False),
    ('arbitrary object is locked',False)])
def test_uncoded_error_retry_is_limited_to_canonical_sqlite_lock_messages(monkeypatch,message,contended):
    error=sqlite3.OperationalError(message)
    calls=[]
    class Connection:
        def execute(self,statement):
            if statement=='BEGIN IMMEDIATE':
                calls.append(statement)
                if len(calls)==1:raise error
    monkeypatch.setattr(storage.time,'sleep',lambda duration:None)
    if contended:
        storage._acquire_write(Connection(),None)
        assert len(calls)==2
    else:
        with pytest.raises(sqlite3.OperationalError) as caught:storage._acquire_write(Connection(),None)
        assert caught.value is error and len(calls)==1
