import sqlite3
import pytest
from perfsage.trace_streamer import TraceStreamerIndex
from test_trace_streamer import database,_supply_database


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
