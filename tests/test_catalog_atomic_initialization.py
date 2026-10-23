"""Schema failure must not publish a half-initialized metadata catalog."""
import sqlite3

import pytest

from perfsage.vnext.catalog import Catalog
from perfsage.vnext import catalog as catalog_module
from perfsage.vnext import problem_identity


def tables(path):
    with sqlite3.connect(str(path)) as db:
        return {row[0] for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}


def test_failed_initial_migration_rolls_back_schema_and_can_retry(tmp_path,monkeypatch):
    path=tmp_path/'catalog.sqlite'
    migrate=problem_identity.migrate
    def fail(db):
        db.execute('CREATE TABLE incomplete_migration(value TEXT)')
        raise RuntimeError('controlled migration failure')
    monkeypatch.setattr(problem_identity,'migrate',fail)
    with pytest.raises(RuntimeError,match='controlled migration failure'):
        Catalog(path)
    assert tables(path)==set()
    monkeypatch.setattr(problem_identity,'migrate',migrate)
    catalog=Catalog(path)
    with catalog.db(write=False) as db:
        assert db.execute('PRAGMA journal_mode').fetchone()[0]=='wal'
        assert db.execute('PRAGMA synchronous').fetchone()[0]==2
        assert db.execute("SELECT 1 FROM catalog_initialized WHERE version='catalog/1'").fetchone()


def test_failed_extension_leaves_original_data_and_schema_unchanged(tmp_path):
    path=tmp_path/'catalog.sqlite';catalog=Catalog(path)
    catalog.create('original',{},'input.json')
    before=tables(path)
    with catalog.db(write=False) as db:
        markers=list(db.execute('SELECT version FROM catalog_initialized ORDER BY version'))
    with pytest.raises(sqlite3.OperationalError):
        catalog.initialize('CREATE TABLE incomplete_extension(value TEXT); INVALID SQL;')
    assert tables(path)==before
    with catalog.db(write=False) as db:
        assert list(db.execute('SELECT version FROM catalog_initialized ORDER BY version'))==markers
        assert db.execute("SELECT input_manifest FROM run WHERE run_id='original'").fetchone()[0]=='input.json'
    catalog.initialize('CREATE TABLE complete_extension(value TEXT);')
    assert tables(path)==before|{'complete_extension'}


def test_schema_body_contention_is_rolled_back_without_replay(tmp_path,monkeypatch):
    connect=sqlite3.connect;attempts=[]
    class Connection(sqlite3.Connection):
        def executescript(self,script):
            attempts.append(script)
            super().executescript(script)
            raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(catalog_module.sqlite3,'connect',
        lambda *args,**kwargs:connect(*args,factory=Connection,**kwargs))
    path=tmp_path/'catalog.sqlite'
    with pytest.raises(sqlite3.OperationalError,match='locked'):
        Catalog(path)
    assert len(attempts)==1
    assert tables(path)==set()
