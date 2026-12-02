"""Exercise ordinary report queries and their byte budget entirely in memory."""
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

from perfsage.workbench import report_replay_index as replay
from perfsage.vnext.result_store import ResultReader, ResultReadBudgetExceeded


def test_bounded_ordinary_index_reuses_offsets_and_has_no_persisted_tables():
    from perfsage.vnext.result_store import SCHEMA
    data=bytearray(b'{')
    fields={}
    findings=[]
    def emit(value):
        start=len(data)
        data.extend(json.dumps(value,separators=(',',':')).encode())
        return [start,len(data)-start]
    data.extend(b'"sources":')
    fields['sources']=emit([dict(source_id='s',side='target',trace_integrity=dict(status='complete'))])
    data.extend(b',"findings":[')
    with closing(sqlite3.connect(':memory:')) as db:
        db.execute('PRAGMA temp_store=MEMORY')
        db.executescript('CREATE TABLE entries(ordinal INTEGER PRIMARY KEY,observation_id,vsync_id,source_id,side,'
            'thread_id,application,start_ns,end_ns);CREATE TABLE source_catalog(source_id,side,sha256,identity_kind,ambiguous);')
        sizes=(7,5,1)
        for ordinal,waiting in enumerate(sizes):
            if ordinal:data.extend(b',')
            frame=ordinal+100
            lo=ordinal*100
            record=dict(source_id='s',side='target',observation_id=str(frame),thread_id=7,start_ns=lo,end_ns=lo+20,
                scope=dict(platform='aosp',operation_start_us=0,operation_end_us=4,operation_name='tap',
                           do_frame_start_ns=lo,do_frame_end_ns=lo+20),
                workbench_main_states=dict(target=dict(main_states_ns=dict(runnable=waiting,running=20-waiting,
                    sleep=0,d=0,io=0),main_unknown_ns=0)))
            if ordinal==0:record['detail']='x'*32
            findings.append([str(frame),*emit(record)])
            db.execute('INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?)',
                       (ordinal,str(frame),frame,'s','target',7,'app',lo,lo+20))
        db.execute("INSERT INTO source_catalog VALUES('s','target','same','content_sha256',0)")
        data.extend(b'],"_codrax_index":')
        offset=len(data)
        emit(dict(schema=SCHEMA,records=[],findings=findings,paths=[],fields=fields,pool_start=offset))
        data.extend((',"_codrax_index_start":"%020d"}'%offset).encode())

        class Stream(BytesIO):
            def fileno(self):return -1
        stat=SimpleNamespace(st_dev=1,st_ino=1,st_size=len(data),st_mtime_ns=1)
        with patch.object(Path,'open',lambda *args:Stream(data)),patch('os.fstat',return_value=stat):
            charges=[]
            seed,scope=replay.prepare(db,Path('report.json'),dict(replay_threshold_ns=4),(),[('same','target')],0,
                                      lambda:False,charges.append)
            assert seed==0 and not scope and charges
            result=replay.select(db,seed,4,())
            assert result['seed_measured_ns']==7 and result['seed_evidence_ref'].endswith('/runnable')
            assert [(r['role'],r['frame_id']) for r in result['frames']]==[('similar',101),('contrast',102)]
            assert db.execute("SELECT count(*) FROM main.sqlite_master WHERE name IN ('frame_callbacks','replay_hints')").fetchone()==(0,)
            limited=ResultReader('report.json',max_indexed_bytes=101)
            try:limited.finding_at(0)
            except ResultReadBudgetExceeded:pass
            else:raise AssertionError('byte budget was exceeded')
            db.executescript('DROP TABLE temp.replay_hints;DROP TABLE temp.frame_callbacks;')
            with patch.object(replay,'MAX_SEEDS',1),patch.object(replay,'MAX_OPERATION_ROWS',2):
                seed,scope=replay.prepare(db,'report.json',dict(replay_threshold_ns=4),(),[('same','target')],0,lambda:False)
                assert '1 条' in scope and '2 条' in scope
                assert [r['frame_id'] for r in replay.select(db,seed,4,())['frames']]==[101]
            db.executescript('DROP TABLE temp.replay_hints;DROP TABLE temp.frame_callbacks;')
            # Even if a larger individual record cannot fit, smaller subsequent records remain eligible.
            def exclude_large_record(length):
                if length==findings[0][2]:raise ResultReadBudgetExceeded('byte limit')
            with patch.object(replay,'MAX_SEEDS',3):
                seed,scope=replay.prepare(db,'report.json',dict(replay_threshold_ns=4),(),[('same','target')],0,
                                          lambda:False,exclude_large_record)
                assert seed==1 and 'byte limit' in scope
