import sqlite3
import pytest
from perfsage.trace_streamer import TraceStreamerIndex,discovery,open_fact_index
from perfsage.query_runtime import SourceQueryRuntime
from test_trace_streamer import database,_supply_database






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
