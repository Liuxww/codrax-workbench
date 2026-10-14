import sqlite3
import pytest
from perfsage.trace_streamer import TraceStreamerIndex,discovery,open_fact_index
from perfsage.trace_pipeline_vnext import _read_compact_query_facts
from perfsage.query_runtime import SourceQueryRuntime
from test_trace_streamer import database,_supply_database


def test_expanded_windows_reuse_supply_rows_without_sharing_connections(database,monkeypatch):
    _supply_database(database);raw=discovery(database)
    original=TraceStreamerIndex._supply_query;queries=[]
    def query(index,sql,values=()):
        queries.append(sql);return original(index,sql,values)
    monkeypatch.setattr(TraceStreamerIndex,'_supply_query',query)
    for windows in ([(120,150)],[(100,170)],[(170,210)]):
        actual=_read_compact_query_facts(raw,windows)
        assert isinstance(raw['_official_supply_columns'][1]['cpu_frequency'],tuple)
        before=len(queries)
        with TraceStreamerIndex(database,windows) as index:
            expected_frequency,expected_limits=index.supply_context()
        assert actual['cpu_frequencies']==expected_frequency and actual['cpu_frequency_limits']==expected_limits
        # One frequency and one limit read occurred only during the first
        # materialization; standalone oracle reads are deliberately separate.
        if windows!=[(120,150)]:assert before==2+2*(([(120,150)],[(100,170)],[(170,210)]).index(windows))


def test_source_release_drops_rows_and_next_generation_loads_again(database):
    _supply_database(database);raw=discovery(database)
    _read_compact_query_facts(raw,[(120,150)])
    first=raw['_official_supply_columns']
    SourceQueryRuntime._release(raw)
    assert '_official_supply_columns' not in raw
    _read_compact_query_facts(raw,[(120,150)])
    assert raw['_official_supply_columns'] is not first


def test_snapshot_change_is_rejected_before_stale_rows_can_be_reused(database):
    _supply_database(database);raw=discovery(database)
    with open_fact_index(raw,reuse_supply=True) as index:index.supply_context()
    with sqlite3.connect(str(database)) as db:db.execute('INSERT INTO measure VALUES(200,20,10,1)')
    with pytest.raises(ValueError,match='dependency is missing or changed'):open_fact_index(raw,reuse_supply=True)


def test_failed_generator_does_not_publish_partial_supply_rows(database):
    _supply_database(database)
    with sqlite3.connect(str(database)) as db:
        db.execute("UPDATE measure SET value='not a number' WHERE rowid=(SELECT max(rowid) FROM measure WHERE filter_id=1)")
    shared={}
    with TraceStreamerIndex(database,supply_columns=shared) as index:
        with pytest.raises((TypeError,ValueError)):list(index._supply_rows('cpu_frequency'))
    assert 'cpu_frequency' not in shared


def test_borrowed_rows_do_not_bypass_closed_index_validation(database):
    _supply_database(database);shared={}
    index=TraceStreamerIndex(database,supply_columns=shared)
    index.supply_context();index.close()
    assert shared
    with pytest.raises(sqlite3.ProgrammingError):list(index._supply_rows('cpu_frequency'))
