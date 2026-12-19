"""Official paths and native descriptor lifetimes, independent of io_map."""
import sqlite3
import pytest
from test_trace_streamer import database
from perfsage.trace_streamer import TraceStreamerIndex


def filesystem(database,rows):
    with sqlite3.connect(database) as db:
        db.executescript('''CREATE TABLE file_system_sample(id,start_ts,end_ts,ipid,itid,type,fd,file_id,error_code);
            INSERT INTO data_dict VALUES(100,'/data/a file.db'),(101,'/data/new.db');''')
        db.executemany('INSERT INTO file_system_sample VALUES(?,?,?,?,?,?,?,?,?)',[(i,a*1000,b*1000,*rest) for i,a,b,*rest in rows])


def test_failed_close_and_open_completion_are_respected(database):
    filesystem(database,[(1,105,110,2,3,0,7,100,None),(2,120,125,2,3,1,7,None,'0x4'),
        (3,155,165,2,1,2,7,None,None),(4,140,190,2,3,0,8,101,None),(5,156,164,2,1,2,8,None,None)])
    with TraceStreamerIndex(database,[(150000,170000)]) as index:
        rows=[e['_file_io_row'] for e in index.iter_fact_events(kinds=['__file_io'])]
    assert next(e for e in rows if e['source_line']==3)['file_path']=='/data/a file.db'
    assert next(e for e in rows if e['source_line']==5)['file_path'] is None
