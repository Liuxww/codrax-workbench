import sqlite3
import threading
import time
import pytest
from perfsage.vnext import catalog


def test_only_schema_initialization_lock_is_retried(tmp_path,monkeypatch):
    connect=sqlite3.connect;attempts=[];bodies=[]
    class Connection:
        def __init__(self,*args,**kwargs):self.db=connect(*args,**kwargs)
        def __getattr__(self,name):return getattr(self.db,name)
        def executescript(self,script):
            attempts.append(script)
            if len(attempts)==1:raise sqlite3.OperationalError('database is locked')
            return self.db.executescript(script)
    monkeypatch.setattr(catalog.sqlite3,'connect',Connection)
    with pytest.raises(sqlite3.OperationalError,match='body locked'):
        with catalog.Catalog(tmp_path/'catalog.sqlite').db():
            bodies.append('once')
            raise sqlite3.OperationalError('body locked')
    assert len(attempts)==2 and bodies==['once']


def test_schema_errors_other_than_contention_are_not_retried(tmp_path,monkeypatch):
    connect=sqlite3.connect;attempts=[]
    class Connection:
        def __init__(self,*args,**kwargs):self.db=connect(*args,**kwargs)
        def __getattr__(self,name):return getattr(self.db,name)
        def executescript(self,script):
            attempts.append(script)
            raise sqlite3.OperationalError('malformed schema')
    monkeypatch.setattr(catalog.sqlite3,'connect',Connection)
    with pytest.raises(sqlite3.OperationalError,match='malformed'):
        with catalog.Catalog(tmp_path/'catalog.sqlite').db():pytest.fail('entered')
    assert len(attempts)==1


def test_begin_immediate_failure_retries_without_replaying_body(tmp_path,monkeypatch):
    store=catalog.Catalog(tmp_path/'catalog.sqlite');store.initialize()
    connect=sqlite3.connect;attempts=[];bodies=[]
    class Connection:
        def __init__(self,*args,**kwargs):self.db=connect(*args,**kwargs)
        def __getattr__(self,name):return getattr(self.db,name)
        def execute(self,sql,*args):
            if sql=='BEGIN IMMEDIATE':
                attempts.append(sql)
                if len(attempts)==1:raise sqlite3.OperationalError('database is locked')
            return self.db.execute(sql,*args)
    monkeypatch.setattr(catalog.sqlite3,'connect',Connection)
    with store.db() as db:
        bodies.append('once')
        assert db.in_transaction
    assert len(attempts)==2 and bodies==['once']


def test_actual_writer_lock_release_allows_catalog_transaction(tmp_path):
    path=tmp_path/'catalog.sqlite';store=catalog.Catalog(path)
    with store.db():pass
    locked=threading.Event();release=threading.Event();errors=[]
    def writer():
        try:
            with sqlite3.connect(str(path)) as db:
                db.execute('BEGIN IMMEDIATE');locked.set()
                release.wait(3)
        except Exception as exc:errors.append(exc);locked.set()
    worker=threading.Thread(target=writer);worker.start()
    assert locked.wait(3)
    timer=threading.Timer(.25,release.set);timer.start()
    try:
        start=time.monotonic()
        store.create('after-lock',{},'manifest')
        assert time.monotonic()-start>=.1
    finally:
        release.set();worker.join(3);timer.join(3)
    assert not errors
    with store.db() as db:
        assert db.execute('SELECT run_id FROM run').fetchone()[0]=='after-lock'


def test_lock_wait_is_bounded_and_body_not_entered(tmp_path,monkeypatch):
    store=catalog.Catalog(tmp_path/'catalog.sqlite')
    with store.db():pass
    connect=sqlite3.connect;attempts=[]
    class Connection:
        def __init__(self,*args,**kwargs):self.db=connect(*args,**kwargs)
        def __getattr__(self,name):return getattr(self.db,name)
        def execute(self,sql,*args):
            if sql=='BEGIN IMMEDIATE':
                attempts.append(sql);raise sqlite3.OperationalError('database is locked')
            return self.db.execute(sql,*args)
    monkeypatch.setattr(catalog.sqlite3,'connect',Connection)
    monkeypatch.setattr(catalog,'LOCK_WAIT_SECONDS',.2)
    start=time.monotonic()
    with pytest.raises(sqlite3.OperationalError,match='locked'):
        with store.db():pytest.fail('entered')
    assert len(attempts)>1 and time.monotonic()-start<1


def test_read_only_catalog_does_not_wait_for_writer_or_allow_mutation(tmp_path):
    store=catalog.Catalog(tmp_path/'catalog.sqlite');store.create('one',{},'manifest')
    with sqlite3.connect(str(store.path)) as writer:
        writer.execute('BEGIN IMMEDIATE')
        with store.db(write=False) as reader:
            assert not reader.in_transaction
            assert reader.execute('SELECT run_id FROM run').fetchone()[0]=='one'
            with pytest.raises(sqlite3.OperationalError,match='readonly'):
                reader.execute("UPDATE run SET status='changed'")


def test_schema_and_migration_are_not_repeated_by_normal_transactions(tmp_path,monkeypatch):
    store=catalog.Catalog(tmp_path/'catalog.sqlite');store.initialize()
    monkeypatch.setattr(catalog.problem_identity,'migrate',lambda db:pytest.fail('repeated migration'))
    store.create('one',{},'manifest')
    assert store.stages('one')==[]


def test_first_catalog_operation_may_be_read_only(tmp_path):
    store=catalog.Catalog(tmp_path/'fresh.sqlite')
    assert store.investigation_plan('new')==(0,{})
    with store.db(write=False) as db:
        assert not db.in_transaction
        with pytest.raises(sqlite3.OperationalError,match='readonly'):
            db.execute("INSERT INTO event(run_id) VALUES('never')")
