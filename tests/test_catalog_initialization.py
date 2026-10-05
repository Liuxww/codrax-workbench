import sqlite3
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
