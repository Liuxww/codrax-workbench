"""Live task control reads stay narrow even for large frozen task payloads."""
from concurrent.futures import CancelledError,ThreadPoolExecutor
from contextlib import closing,contextmanager
from email.message import Message
from io import BytesIO
from pathlib import Path
import json
import sqlite3
from threading import Event

import pytest

from perfsage.vnext import window_tasks as tasks


def submitted(tmp_path,kind='fence-gap'):
    trace=tmp_path/'fixture.ftrace';trace.write_text('# controlled task input\n',encoding='utf-8')
    rows=[dict(trace=str(trace),application_name='demo',start_ms=1,end_ms=2)]
    workspace=tmp_path/'tasks'
    task=tasks.submit_window_task(workspace,'large-task',rows,kind=kind,
        configuration=dict(workers=2,fixture_padding='x'*(1024*1024+128)))
    database=workspace/'window-tasks.sqlite'
    with closing(sqlite3.connect(str(database))) as db:
        payload=db.execute('SELECT payload FROM window_task WHERE run_id=?',(task['run_id'],)).fetchone()[0]
    assert len(payload.encode('utf-8'))>1024*1024
    return workspace,task['run_id'],database,payload


@contextmanager
def guarded_probes(monkeypatch,payload):
    """Real SQLite authorizer rejects payload reads on each fresh probe connection."""
    enabled=Event();reads=[];decoded=[];connections=[]
    connect=sqlite3.connect;loads=json.loads
    def authorized(action,table,column,*unused):
        if action==sqlite3.SQLITE_READ and table=='window_task':
            reads.append(column)
            if column=='payload':return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    def connection(*args,**kwargs):
        db=connect(*args,**kwargs)
        if enabled.is_set():
            db.set_authorizer(authorized);connections.append(True)
        return db
    def decode(value,*args,**kwargs):
        if enabled.is_set() and value==payload:decoded.append(True)
        return loads(value,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',connection)
        patch.setattr(json,'loads',decode)
        enabled.set()
        try:yield dict(reads=reads,decoded=decoded,connections=connections,connect=connect)
        finally:enabled.clear()
    assert 'payload' not in reads
    assert not decoded
    assert reads
    assert set(reads)<=set(('cancel_requested','owner','run_id','status','lease_until'))


def write(database,statement,args=(),connect=None):
    with closing((connect or sqlite3.connect)(str(database))) as db:
        with db:db.execute(statement,args)


@pytest.mark.parametrize('kind',['fence-gap','startup'])
def test_execute_large_payload_live_probe_and_publication_fence(tmp_path,monkeypatch,kind):
    from perfsage.vnext import mode_execution
    workspace,run_id,database,payload=submitted(tmp_path,kind)
    observations=[]
    def working(rows,run,*,cancelled,publication_guard,**kwargs):
        with closing(sqlite3.connect(str(database))) as db:
            original=db.execute('SELECT * FROM window_task WHERE run_id=?',(run_id,)).fetchone()
        owner=original[5]
        with guarded_probes(monkeypatch,payload) as proof:
            before_probes=len(proof['connections'])
            for _ in range(32):assert cancelled() is False
            # A connection is still created in the thread doing each probe;
            # no cross-thread connection reuse is introduced by this change.
            with ThreadPoolExecutor(2) as pool:
                assert list(pool.map(lambda _:cancelled(),range(16)))==[False]*16
            assert len(proof['connections'])-before_probes==48
            with publication_guard():pass
            write(database,'UPDATE window_task SET cancel_requested=2 WHERE run_id=?',(run_id,),proof['connect'])
            assert cancelled() is True
            with pytest.raises(RuntimeError,match='task cancelled before publication'):
                with publication_guard():pass
            write(database,'UPDATE window_task SET cancel_requested=0,owner=? WHERE run_id=?',('other-owner',run_id),proof['connect'])
            assert cancelled() is True
            with pytest.raises(RuntimeError,match='task lease superseded before publication'):
                with publication_guard():pass
            write(database,'UPDATE window_task SET owner=? WHERE run_id=?',(owner,run_id),proof['connect'])
            assert cancelled() is False
            write(database,'DELETE FROM window_task WHERE run_id=?',(run_id,),proof['connect'])
            with pytest.raises(ValueError,match='^unknown window task$'):cancelled()
            with pytest.raises(ValueError,match='^unknown window task$'):
                with publication_guard():pass
            write(database,'INSERT INTO window_task VALUES(?,?,?,?,?,?,?)',original,proof['connect'])
            assert cancelled() is False
            observations.append(proof)
        return dict(status='partial')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    result=tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert result['status']=='partial' and len(observations)==1
    with closing(sqlite3.connect(str(database))) as db:
        after=db.execute('SELECT payload,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()
    assert after==(payload,0)


def test_frame_save_reuses_live_reader_only_until_exit(tmp_path,monkeypatch):
    from perfsage.vnext import completed_frames,mode_execution
    from perfsage.native_unit import NativeUnitCancelled
    from test_completed_frames import request,outcome
    workspace,run_id,database,_=submitted(tmp_path)
    connect=sqlite3.connect
    readers=[];queries=[];verified=[]
    def track(path,*args,**kwargs):
        db=connect(path,*args,**kwargs)
        if str(path).endswith('window-tasks.sqlite?mode=ro'):
            readers.append(db)
            db.set_trace_callback(queries.append)
        return db
    def working(rows,run,*,cancelled,publication_guard,**kwargs):
        with monkeypatch.context() as patch:
            patch.setattr(sqlite3,'connect',track)
            completed_frames.save(run,request(),outcome(),publication_guard,cancelled)
            assert len(readers)==1
            assert sum(q.startswith('SELECT cancel_requested,owner') for q in queries)==12
            with pytest.raises(sqlite3.ProgrammingError):readers[0].execute('SELECT 1')
            checks=0
            def cancel_mid_insert():
                nonlocal checks
                checks+=1
                if checks==8:
                    write(database,'UPDATE window_task SET cancel_requested=1',connect=connect)
                return cancelled()
            partial=tmp_path/'partial'
            with pytest.raises(NativeUnitCancelled):
                completed_frames.save(partial,request(),outcome(),publication_guard,cancel_mid_insert)
            assert checks==8 and len(readers)==2
            with pytest.raises(sqlite3.ProgrammingError):readers[1].execute('SELECT 1')
            assert completed_frames.load(partial,request())==(None,[])
            verified.append(True)
        return dict(status='cancelled')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='cancelled'
    assert verified


def test_full_task_download_chunk_cancellation_uses_same_live_probe(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution,window_inputs
    workspace,run_id,database,payload=submitted(tmp_path)
    calls=[];proofs=[]
    class Response:
        def __init__(self):
            self.stream=BytesIO(b'# controlled download\n'+b'x'*(2*1024*1024))
            self.headers=Message();self.headers.add_header('Content-Disposition','attachment; filename="fixture.ftrace"')
        def __enter__(self):return self
        def __exit__(self,*unused):self.stream.close()
        def read(self,size):
            block=self.stream.read(size);calls.append(size)
            # Cancellation commits between real 1MiB chunk reads.
            if len(calls)==1:write(database,'UPDATE window_task SET cancel_requested=1 WHERE run_id=?',(run_id,))
            return block
    monkeypatch.setattr(window_inputs,'urlopen',lambda request,timeout:Response())
    def working(rows,run,*,cancelled,**kwargs):
        remote=[dict(rows[0],trace='https://example.invalid/controlled.ftrace')]
        with guarded_probes(monkeypatch,payload) as proof:
            with pytest.raises(CancelledError):
                window_inputs.acquire_traces(remote,run/'download-fixture',workers=1,cancelled=cancelled)
            proofs.append(proof)
        return dict(status='cancelled')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    result=tasks.execute_window_task(workspace,run_id,defer_retention=True)
    assert result['status']=='cancelled'
    assert calls==[1024*1024]
    assert len(proofs[0]['connections'])>=3
    assert not list((workspace/run_id/'download-fixture').glob('*.part'))


def test_full_task_native_execution_observes_live_owner_without_payload(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import mode_execution
    from test_native_unit_error_context import request
    workspace,run_id,database,payload=submitted(tmp_path)
    native=tmp_path/'native-fixture';native.mkdir()
    data=request(native)
    calls=[]
    def working(rows,run,*,cancelled,**kwargs):
        with guarded_probes(monkeypatch,payload) as proof:
            result=native_unit.execute(data,cancelled=cancelled)
            assert result['analysis']['findings']
            write(database,'UPDATE window_task SET cancel_requested=1 WHERE run_id=?',(run_id,),proof['connect'])
            with pytest.raises(native_unit.NativeUnitCancelled):native_unit.execute(data,cancelled=cancelled)
            assert len(proof['connections'])>=3
            calls.append(True)
        return dict(status='cancelled')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='cancelled'
    assert calls==[True]


def test_partial_resume_keeps_frozen_input_and_saved_batch_with_live_probe(tmp_path,monkeypatch):
    from perfsage.vnext import mode_execution
    workspace,run_id,database,payload=submitted(tmp_path)
    attempts=[]
    def working(rows,run,*,cancelled,resume,completed_batches,on_batch,**kwargs):
        with closing(sqlite3.connect(str(database))) as db:
            owner=db.execute('SELECT owner FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
        with guarded_probes(monkeypatch,payload):
            assert cancelled() is False
            if not attempts:
                assert resume is False and not completed_batches
                on_batch(rows[0]['trace'],[dict(window=dict(row=rows[0]['row']),status='completed')])
            else:
                assert resume is True
                assert completed_batches[rows[0]['trace']][0]['status']=='completed'
            attempts.append(owner)
        return dict(status='partial')
    monkeypatch.setattr(mode_execution,'run_rows',working)
    assert tasks.execute_window_task(workspace,run_id,defer_retention=True)['status']=='partial'
    with pytest.raises(ValueError,match='task needs explicit resume'):
        tasks.execute_window_task(workspace,run_id,defer_retention=True)
    write(database,'UPDATE window_task SET cancel_requested=1 WHERE run_id=?',(run_id,))
    assert tasks.execute_window_task(workspace,run_id,resume=True,defer_retention=True)['status']=='partial'
    assert len(attempts)==2 and attempts[0]!=attempts[1]
    with closing(sqlite3.connect(str(database))) as db:
        assert db.execute('SELECT payload,cancel_requested FROM window_task WHERE run_id=?',(run_id,)).fetchone()==(payload,0)
