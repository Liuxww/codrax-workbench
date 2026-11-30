"""Per-unit writes, final publication fencing and existing multi-file delivery."""
from concurrent.futures import ThreadPoolExecutor,TimeoutError
from contextlib import nullcontext,closing,contextmanager
from threading import Barrier,Event
from pathlib import Path
from io import BytesIO
import json
import sqlite3

import pytest

from perfsage.vnext import completed_frames as frames
from perfsage.vnext.completed_reports import CompletedReportSource
from perfsage.vnext.task_publication import PublicationGate
from test_completed_frames_concurrency import case


def test_units_enter_row_transactions_concurrently_without_task_gate(tmp_path,monkeypatch):
    arrived=Barrier(2);commit=frames._commit_rows;gate=PublicationGate(tmp_path,'run')
    def together(*args):
        arrived.wait(timeout=5)
        return commit(*args)
    monkeypatch.setattr(frames,'_commit_rows',together)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(frames.save,tmp_path,*case(i),gate.hold,lambda:False) for i in range(2)]
        refs=[f.result(timeout=10) for f in futures]
    assert len({r['path'] for r in refs})==2
    with CompletedReportSource(refs,lambda:False,max_connections=1) as source:
        for i in range(2):
            assert source.read(i,['findings'])['findings']==case(i)[1]['analysis']['findings']
            assert len(source.connections)==1


def test_same_unit_writers_serialize_entire_save(tmp_path,monkeypatch):
    entered=Event();proceed=Event();second_encoded=Event();encode=frames._encode
    request,a=case(0);_,b=case(0)
    for row in a['analysis']['findings']:row['writer']='first'
    for row in b['analysis']['findings']:row['writer']='second'
    def observed(value):
        if isinstance(value,dict) and value.get('writer')=='first' and not entered.is_set():
            entered.set();assert proceed.wait(5)
        if isinstance(value,dict) and value.get('writer')=='second':second_encoded.set()
        return encode(value)
    monkeypatch.setattr(frames,'_encode',observed)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first=pool.submit(frames.save,tmp_path,request,a,nullcontext,lambda:False)
        assert entered.wait(5)
        second=pool.submit(frames.save,tmp_path,request,b,nullcontext,lambda:False)
        try:
            with pytest.raises(TimeoutError):second.result(timeout=.2)
            assert not second_encoded.is_set()
        finally:proceed.set()
        first.result(timeout=10);second.result(timeout=10)
    assert frames.load(tmp_path,request)[0]==b


def test_rejected_task_fence_never_commits_completion_header(tmp_path):
    request,outcome=case(0)
    def rejected():raise RuntimeError('task lease superseded')
    with pytest.raises(RuntimeError,match='lease superseded'):
        frames.save(tmp_path,request,outcome,rejected,lambda:False)
    saved,rows=frames.load(tmp_path,request)
    assert saved is None and rows==outcome['analysis']['findings']
    assert frames.committed_reference(tmp_path,request) is None


def test_completed_frames_io_attributes_row_and_batch_cancel_checks(tmp_path,monkeypatch,caplog):
    request,outcome=case(0)
    rows=len(outcome['analysis']['findings'])
    elapsed=0.
    checks=0

    def cancelled():
        nonlocal elapsed,checks
        elapsed+=.25;checks+=1
        return False

    monkeypatch.setattr(frames,'perf_counter',lambda:elapsed)
    monkeypatch.setattr(frames,'_BATCH_ROWS',1)
    frames.save(tmp_path,request,outcome,nullcontext,cancelled)
    message=next(r.getMessage() for r in caplog.records if r.getMessage().startswith('stage=completed_frames_io '))
    fields=dict(part.split('=',1) for part in message.split())
    assert int(fields['row_cancel_checks'])==rows
    assert int(fields['batch_cancel_checks'])==rows*3
    assert checks==rows*4+3  # Initial, schema and final-header checks are outside the row batches.
    assert float(fields['row_cancel_check_s'])==rows*.25
    assert float(fields['batch_cancel_check_s'])==float(fields['batch_write_s'])==rows*.75
    assert float(fields['cancel_check_s'])==rows
    assert float(fields['batch_insert_s'])==float(fields['batch_commit_s'])==0


def test_only_header_is_fenced_and_database_close_is_outside_task_lock(tmp_path,monkeypatch):
    active=[False];closed=[];headers=[];connect=sqlite3.connect
    class Connection(sqlite3.Connection):
        def execute(self,sql,*args):
            if sql.startswith('INSERT OR REPLACE INTO completed_unit'):
                assert not active[0]
                assert super().execute('PRAGMA wal_autocheckpoint').fetchone()==(0,)
                headers.append(True)
            elif sql.startswith(('CREATE','PRAGMA journal_mode','PRAGMA synchronous')):
                assert not active[0]
            return super().execute(sql,*args)
        def executemany(self,sql,rows):
            assert not active[0]
            assert self.execute('PRAGMA wal_autocheckpoint').fetchone()==(1000,)
            return super().executemany(sql,rows)
        def close(self):
            assert not active[0]
            super().close();closed.append(True)
    monkeypatch.setattr(frames.sqlite3,'connect',lambda *a,**kw:connect(*a,**dict(kw,factory=Connection)))
    @contextmanager
    def guard():
        active[0]=True
        try:yield
        finally:active[0]=False
    ref=frames.save(tmp_path,*case(0),guard,lambda:False)
    assert headers==closed==[True]
    assert not Path(ref['path']+'-wal').exists()


def test_legacy_single_database_remains_readable(tmp_path):
    request,outcome=case(0)
    frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    legacy=tmp_path/'completed-frames.sqlite'
    frames.database_path(tmp_path,request).rename(legacy)
    assert frames.load(tmp_path,request)[0]==outcome
    assert frames.reference(tmp_path,request,outcome)['path']==str(legacy)
    assert frames.committed_reference(tmp_path,request)['path']==str(legacy)


@pytest.mark.parametrize('cancel',[False,True])
def test_slow_header_keeps_real_heartbeat_and_cancel_available(tmp_path,monkeypatch,cancel):
    import time,subprocess,sys,os
    from perfsage.vnext import window_tasks as tasks
    from perfsage.vnext.task_heartbeat import TaskHeartbeat
    from test_native_parallel_1_sources_scopes import _config,FACT_TRACE
    task=tasks.submit_trace_task(tmp_path/'tasks','slow-header',[str(FACT_TRACE)],configuration=_config())
    workspace=tmp_path/'tasks';run_id=task['run_id'];catalog=workspace/'window-tasks.sqlite'
    until=time.time()+10
    with closing(sqlite3.connect(catalog)) as db:
        with db:db.execute("UPDATE window_task SET status='running',owner='test',lease_until=? WHERE run_id=?",(until,run_id))
    entered=Event();proceed=Event();errors=[];connect=sqlite3.connect
    class Connection(sqlite3.Connection):
        def execute(self,sql,*args):
            if sql.startswith('INSERT OR REPLACE INTO completed_unit'):
                entered.set();assert proceed.wait(10)
            return super().execute(sql,*args)
    monkeypatch.setattr(frames.sqlite3,'connect',lambda *a,**kw:connect(*a,**dict(kw,factory=Connection)))
    gate=PublicationGate(workspace,run_id)
    @contextmanager
    def fenced():
        with gate.hold():
            with closing(connect(catalog)) as db:
                cancelled,owner,status,lease=db.execute('SELECT cancel_requested,owner,status,lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()
            if cancelled:raise RuntimeError('task cancelled before publication')
            assert owner=='test' and status=='running' and lease>time.time()
            yield
    request,outcome=case(0)
    with TaskHeartbeat() as heartbeat,ThreadPoolExecutor(max_workers=2) as pool:
        heartbeat.prepare()
        heartbeat.activate(catalog,run_id,'test',until,lease_seconds=10,interval=.1,retry=.02,lock_wait=1,on_error=errors.append)
        with closing(connect(catalog)) as db:initial=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
        future=pool.submit(frames.save,tmp_path/'results',request,outcome,fenced,lambda:False)
        try:
            assert entered.wait(5)
            deadline=time.monotonic()+3
            while time.monotonic()<deadline:
                with closing(connect(catalog)) as db:renewed=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(run_id,)).fetchone()[0]
                if renewed>initial:break
                time.sleep(.02)
            assert renewed>initial and not errors
            # Use a separate process: Windows byte locks have process ownership.
            # Another instance in this process cannot prove API isolation.
            operation=('from perfsage.vnext.window_tasks import cancel_window_task; '
                       'cancel_window_task(sys.argv[1],sys.argv[2])' if cancel else
                       'from perfsage.vnext.task_publication import PublicationGate; '
                       'gate=PublicationGate(sys.argv[1],sys.argv[2]); '
                       'with_gate=gate.hold(timeout_seconds=.5); with_gate.__enter__(); with_gate.__exit__(None,None,None)')
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',
                     PYTHONPATH=str(Path(frames.__file__).resolve().parents[2]))
            subprocess.run([getattr(sys,'_base_executable',sys.executable),'-B','-c',
                            'import sys; '+operation,str(workspace),run_id],
                           env=env,check=True,timeout=4,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        finally:proceed.set()
        if cancel:
            with pytest.raises(RuntimeError,match='cancelled'):future.result(timeout=5)
            assert frames.committed_reference(tmp_path/'results',request) is None
        else:
            future.result(timeout=5)
            assert frames.load(tmp_path/'results',request)[0]==outcome
        heartbeat.check()
    assert heartbeat.process.poll() is not None
    with PublicationGate(workspace,run_id).hold(timeout_seconds=.5):pass


def test_header_commit_failure_rolls_back_and_releases_both_gates(tmp_path,monkeypatch):
    connect=sqlite3.connect
    class Connection(sqlite3.Connection):
        header=False
        def execute(self,sql,*args):
            if sql.startswith('INSERT OR REPLACE INTO completed_unit'):self.header=True
            return super().execute(sql,*args)
        def commit(self):
            if self.header:raise sqlite3.OperationalError('controlled header commit IO error')
            return super().commit()
    monkeypatch.setattr(frames.sqlite3,'connect',lambda *a,**kw:connect(*a,**dict(kw,factory=Connection)))
    request,outcome=case(0);gate=PublicationGate(tmp_path,'task')
    with pytest.raises(sqlite3.OperationalError,match='header commit IO error'):
        frames.save(tmp_path,request,outcome,gate.hold,lambda:False)
    assert frames.committed_reference(tmp_path,request) is None
    assert frames.load(tmp_path,request)[1]==outcome['analysis']['findings']
    with gate.hold(timeout_seconds=.5):pass
    path=frames.database_path(tmp_path,request)
    with PublicationGate(tmp_path,'completed-frames',filename=path.stem+'.lock').hold(timeout_seconds=.5):pass


def test_sharded_native_results_deliver_and_read_without_original_files(tmp_path):
    from test_completed_batch_reports import case as native_case
    from perfsage import native_unit
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.runtime.artifacts import LocalArtifactStore
    from perfsage.runtime.analysis_child import deliver_assets
    from perfsage.runtime.source_materialization import read_descriptor
    from perfsage.runtime.case_results import validate_case_receipts
    requests=[native_case(tmp_path/name,name) for name in ['one','two']]
    refs=[];expected=[]
    for request in requests:
        request.update(final_frame_results=True,frame_cards_only=True)
        outcome=prepare(native_unit.execute(request),request['manifest'])
        refs.append(frames.save(tmp_path,request,outcome,nullcontext,lambda:False))
        expected.append(outcome['analysis']['findings'])
    (tmp_path/'analysis.json').write_text('{}',encoding='utf8')
    (tmp_path/'import.json').write_text(json.dumps({'config':requests[0]['manifest']['config']}),encoding='utf8')
    (tmp_path/'case-receipts.json').write_text(json.dumps(dict(schema='native-analysis-unit-order/1',
        analysis_fingerprint=requests[0]['analysis_fingerprint'],implementation=requests[0]['implementation'],receipts=refs)),encoding='utf8')
    objects=LocalArtifactStore(tmp_path/'objects')
    parent=objects.put(BytesIO(b'{}'),schema_version='test-request/1',access_domain='project')
    exported=deliver_assets(objects,parent,tmp_path,'run','succeeded',{'analysis.json':tmp_path/'analysis.json'},2)
    descriptor=read_descriptor(objects,exported,access_domain='project')
    delivered=validate_case_receipts(objects,descriptor,'project')
    assert len(delivered)==2 and len({item.path for item in delivered})==2
    for request in requests:
        for source in request['manifest']['sources']:Path(source['path']).unlink()
    for ref in refs:Path(ref['path']).unlink()
    with CompletedReportSource([item.load() for item in delivered],lambda:False,max_connections=1) as source:
        assert [source.read(i,['findings'])['findings'] for i in range(2)]==expected


def test_shard_for_another_unit_is_rejected_by_export(tmp_path):
    from perfsage.runtime.artifacts import LocalArtifactStore
    from perfsage.runtime.analysis_child import deliver_assets
    refs=[frames.save(tmp_path,*case(i),nullcontext,lambda:False) for i in range(2)]
    refs[0]['path']=refs[1]['path']
    (tmp_path/'analysis.json').write_text('{}',encoding='utf8')
    (tmp_path/'case-receipts.json').write_text(json.dumps(dict(schema='native-analysis-unit-order/1',
        analysis_fingerprint='fingerprint',implementation={},receipts=refs)),encoding='utf8')
    objects=LocalArtifactStore(tmp_path/'objects')
    parent=objects.put(BytesIO(b'{}'),schema_version='test-request/1',access_domain='project')
    with pytest.raises(ValueError,match='outside result workspace'):
        deliver_assets(objects,parent,tmp_path,'run','succeeded',{'analysis.json':tmp_path/'analysis.json'},2)
