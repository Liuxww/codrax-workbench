from datetime import datetime, timezone, timedelta
import sqlite3
import pytest
from perfsage.workbench.job_filters import query_filter
from perfsage.workbench.contracts import WorkbenchError


def stamp(hour, day=8):
    return datetime(2026, 10, day, hour, tzinfo=timezone(timedelta(hours=8))).timestamp()


def test_started_morning_query_deduplicates_attempts_and_keeps_past_status():
    db = sqlite3.connect(':memory:')
    db.executescript('CREATE TABLE jobs(id TEXT,kind TEXT,created REAL,status TEXT); CREATE TABLE attempts(job_id TEXT,started REAL);')
    db.executemany('INSERT INTO jobs VALUES(?,?,?,?)', [('past','analysis',stamp(23,7),'completed'),('no-proof','analysis',stamp(8),'failed'),('noon','analysis',stamp(8),'running'),('prepare','prepare_dataset',stamp(8),'completed')])
    db.executemany('INSERT INTO attempts VALUES(?,?)', [('past',stamp(0)),('past',stamp(11)),('noon',stamp(12)),('prepare',stamp(8))])
    where, args = query_filter(dict(period='today_morning',kind='analysis',time_basis='started'), now=stamp(18))
    assert db.execute('SELECT j.id FROM jobs j WHERE 1=1'+where,args).fetchall() == [('past',)]
    where, args = query_filter(dict(period='today_morning',kind='analysis'), now=stamp(18))
    assert set(row[0] for row in db.execute('SELECT j.id FROM jobs j WHERE 1=1'+where,args)) == {'no-proof','noon'}


def test_yesterday_boundaries_and_bad_filters():
    _, args = query_filter(dict(period='yesterday_morning'), now=stamp(18))
    assert args == [stamp(0,7),stamp(12,7)]
    with pytest.raises(WorkbenchError):query_filter({'period':'invented'})
