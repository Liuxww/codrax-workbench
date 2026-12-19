"""One read-only catalogue selection, preserving the former chunk contract."""
import sqlite3
import pytest
from perfsage.trace_streamer import TraceStreamerIndex
from test_trace_streamer import database


def original(index,names):
    names=sorted(names)
    original_start=dict(index.db.execute('SELECT id,ts FROM callstack'))
    return sorted([row for offset in range(0,len(names),400)
        for row in index._functions(names[offset:offset+400])],key=lambda row:(original_start[row['id']],row['id']))


@pytest.mark.parametrize('windows',[None,[(120000,130000)],[(100000,110000),(190000,200000)]])
def test_large_selector_uses_one_scan_and_preserves_complete_rows(database,windows):
    names=['work%04d'%i for i in range(1100)]
    with sqlite3.connect(str(database)) as db:
        db.executemany('INSERT INTO callstack VALUES(?,?,?,?,?,?,?,?,?)',
            [(i+100,11,name,(100+i%100)*1000+i%999,10000,1,None,None,None) for i,name in enumerate(names)])
    before=database.read_bytes()
    with TraceStreamerIndex(database,windows) as index:
        expected=original(index,names);queries=[]
        index.db.set_trace_callback(queries.append)
        actual=index.select_functions(iter(names))
        assert actual==expected
        assert len([q for q in queries if ' FROM callstack c ' in q])==1
        assert not index.db.in_transaction
        assert not list(index.db.execute("SELECT name FROM sqlite_temp_master WHERE name LIKE 'perfsage_functions_%'"))
    assert database.read_bytes()==before


def test_duplicate_names_across_buckets_keep_original_multiplicity(database):
    with TraceStreamerIndex(database) as index:
        names=['draw']*801
        assert index.select_functions(names)==original(index,names)
        assert [row['id'] for row in index.select_functions(names)]==[12,12,12]


def test_selector_is_dropped_after_projection_failure_and_retry_works(database):
    with TraceStreamerIndex(database) as index:
        normal=index._semantic_name
        def fail(name):raise RuntimeError('projection failed')
        index._semantic_name=fail
        names=['draw']+['absent%04d'%i for i in range(401)]
        with pytest.raises(RuntimeError,match='projection failed'):index.select_functions(names)
        assert not list(index.db.execute("SELECT name FROM sqlite_temp_master WHERE name LIKE 'perfsage_functions_%'"))
        index._semantic_name=normal
        assert index.select_functions(names)==original(index,names)


def test_empty_small_and_non_string_keys_keep_existing_sql_semantics(database):
    with TraceStreamerIndex(database) as index:
        assert index.select_functions([],fallback_limit=1)==list(index._functions(limit=1))
        assert index.select_functions(['draw'])==original(index,['draw'])
        assert index.select_functions([123]*401)==original(index,[123]*401)
        with pytest.raises(TypeError):index.select_functions([None]*401)
        with pytest.raises(TypeError):original(index,[None]*401)


def test_read_only_source_connection_remains_read_only(database):
    with TraceStreamerIndex(database) as index:
        index.select_functions(['draw']+['absent%04d'%i for i in range(401)])
        with pytest.raises(sqlite3.OperationalError):index.db.execute('DELETE FROM callstack')


def test_existing_name_index_keeps_indexed_query_path(database):
    with sqlite3.connect(str(database)) as db:db.execute('CREATE INDEX name_lookup ON callstack(name)')
    with TraceStreamerIndex(database) as index:
        names=['draw']+['absent%04d'%i for i in range(900)];queries=[]
        expected=original(index,names)
        index.db.set_trace_callback(queries.append)
        assert index.select_functions(names)==expected
        assert not any('CREATE TEMP TABLE' in q for q in queries)


def test_selector_preserves_callers_read_transaction(database):
    with TraceStreamerIndex(database) as index:
        index.db.execute('BEGIN')
        index.select_functions(['draw']+['absent%04d'%i for i in range(401)])
        assert index.db.in_transaction
        index.db.rollback()
