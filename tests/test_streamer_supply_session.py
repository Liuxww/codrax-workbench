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
    for generation,windows in enumerate(([(120,150)],[(100,170)],[(170,210)])):
        before=len(queries)
        actual=_read_compact_query_facts(raw,windows)
        assert len(queries)-before==(2 if generation==0 else 0)
        assert isinstance(raw['_official_supply_columns'][1]['cpu_frequency'],tuple)
        with TraceStreamerIndex(database,windows) as index:
            expected_frequency,expected_limits=index.supply_context()
        assert actual['cpu_frequencies']==expected_frequency and actual['cpu_frequency_limits']==expected_limits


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


@pytest.mark.parametrize('workers',[1,2])
def test_independent_startups_borrow_buffers_but_keep_private_query_state(database,monkeypatch,workers):
    from pathlib import Path
    from perfsage import startup_pipeline
    _supply_database(database);raw=discovery(database)
    with open_fact_index(raw,reuse_supply=True) as index:
        expected=index.supply_context()
    original_cache=raw['_official_supply_columns']
    raw['_query_hydration']={'sentinel':True}
    queries=[];investigations=[]
    original_query=TraceStreamerIndex._supply_query
    def query(index,sql,values=()):
        queries.append(sql);return original_query(index,sql,values)
    monkeypatch.setattr(TraceStreamerIndex,'_supply_query',query)
    def describe(row,facts):
        private=facts['_trace_snapshot'];investigations.append(private)
        assert '_query_hydration' not in private
        assert private['_official_supply_columns'][1] is not original_cache[1]
        for kind,rows in original_cache[1].items():
            assert private['_official_supply_columns'][1][kind] is rows
        with open_fact_index(private,reuse_supply=True) as index:
            assert index.supply_context()==expected
        private['_official_supply_columns'][1]['local_only']=()
        return {'wait_analysis':{}}
    monkeypatch.setattr(startup_pipeline,'describe_startup',describe)
    path=str(Path(database).resolve())
    records=[dict(trace_path=path,startup_id=str(i)) for i in range(2)]
    result=list(startup_pipeline._describe_records(records,{path:{'_trace_snapshot':raw}},workers))
    assert len(result)==2 and not queries
    assert investigations[0]['_fact_query_index'] is not investigations[1]['_fact_query_index']
    assert investigations[0]['_official_supply_columns'][1] is not investigations[1]['_official_supply_columns'][1]
    assert 'local_only' not in original_cache[1]
    assert raw['_query_hydration']=={'sentinel':True}
