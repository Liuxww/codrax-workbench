"""Actual fences and SQLite ownership around the second IO/compute batch."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from threading import Event, local
import json
import sqlite3
import time

import pytest

from perfsage import native_unit, report_recovery
from perfsage.vnext import native_tools, result_writer, window_tasks
from perfsage.vnext.io_writers import disk_writer
from perfsage.vnext.result_store import read_result
from perfsage.vnext.task_publication import PublicationGate
from test_native_result_stream import owned_request
from test_native_parallel_1_sources_scopes import _config, FACT_TRACE


def test_tool_journals_sync_outside_fence_preserve_budget_and_replay(tmp_path,monkeypatch):
    request,outcome=owned_request(tmp_path,codrax=dict(executables=[dict(id='fake',path='unused')],timeout_seconds=1))
    held=False;syncs=[];published=[];calls=[]
    @contextmanager
    def guard():
        nonlocal held
        held=True
        try:yield
        finally:held=False
    sync=report_recovery.os.fsync;replace=report_recovery._replace_prepared
    def fsync(fd):assert not held;syncs.append(fd);return sync(fd)
    def commit(source,destination):
        assert held;published.append(Path(destination));return replace(source,destination)
    monkeypatch.setattr(report_recovery.os,'fsync',fsync)
    monkeypatch.setattr(report_recovery,'_replace_prepared',commit)
    def tool(*args,**kwargs):calls.append(True);return dict(result=dict(status='unknown',conclusions=[]))
    monkeypatch.setattr('perfsage.vnext.codrax_runner._execute',tool)
    run=tmp_path/'run';config=request['manifest']['config']['codrax']
    session=native_tools.ToolSession(run,codrax=config,io_conversion={},cancelled=lambda:False,guard=guard)
    first=session.run(0,deepcopy(outcome),request['input_assets'])
    state=json.loads(session.admission.read_text(encoding='utf8'))
    replay=native_tools.ToolSession(run,codrax=config,io_conversion={},cancelled=lambda:False,guard=guard)
    second=replay.run(0,deepcopy(outcome),request['input_assets'])
    assert first==second and state==json.loads(session.admission.read_text(encoding='utf8'))
    assert len(calls)==1 and len(syncs)==len(published)==3
    assert not list(run.rglob('*.tmp'))


def test_tool_device_wait_does_not_hold_task_gate_and_cancels(tmp_path):
    run=tmp_path/'run';run.mkdir()
    (run/'import.json').write_text(json.dumps({'_runtime_storage':dict(control=str(tmp_path/'control'),writers_per_disk=1)}),encoding='utf8')
    cancel=Event();gate=PublicationGate(tmp_path,'task')
    session=native_tools.ToolSession(run,codrax={},io_conversion={},cancelled=cancel.is_set,guard=gate.hold)
    with disk_writer(run,run),ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(session._save,session.admission,{'before':True})
        time.sleep(.05)
        with gate.hold(timeout_seconds=.2):cancel.set()
        with pytest.raises(native_unit.NativeUnitCancelled):pending.result(timeout=2)
    assert not session.admission.exists() and not list(run.rglob('*.tmp'))


def test_failed_tool_sync_keeps_previous_reservation_and_releases_fence(tmp_path,monkeypatch):
    request,outcome=owned_request(tmp_path)
    run=tmp_path/'run';run.mkdir()
    previous={'previous':True}
    path=run/'native-tool-admission.json';path.write_text(json.dumps(previous),encoding='utf8')
    gate=PublicationGate(tmp_path,'task')
    session=native_tools.ToolSession(run,codrax={},io_conversion={},cancelled=lambda:False,guard=gate.hold)
    def fail(fd):raise OSError('controlled tool fsync failure')
    monkeypatch.setattr(report_recovery.os,'fsync',fail)
    # A save failure must not consume the admission index or replace old state.
    monkeypatch.setattr(native_tools,'_native',lambda *a,**k:dict(state={'new':True},reservation={}))
    with pytest.raises(OSError,match='controlled tool fsync failure'):
        session.run(0,outcome,request['input_assets'])
    assert session.next==0 and session.state==previous
    assert json.loads(path.read_text(encoding='utf8'))==previous
    with gate.hold(timeout_seconds=.2):pass
    assert not list(run.rglob('*.tmp'))


def test_slow_tool_sync_allows_real_heartbeat_cancel_and_owner_cleanup(tmp_path,monkeypatch):
    import sys
    trace=tmp_path/'input.ftrace';trace.write_bytes(FACT_TRACE.read_bytes())
    # Trace admission disables the startup agent. Batch IO still enters the
    # real tool fence, where this test cancels before any converter dispatch.
    config=_config()
    config['io_conversion']=dict(enabled=True,mode='batch_requests',semantic_version='test/1',executable=sys.executable)
    monkeypatch.setattr(window_tasks,'HEARTBEAT_INTERVAL_SECONDS',.1)
    monkeypatch.setattr(window_tasks,'TASK_LEASE_SECONDS',10)
    workspace=tmp_path/'control'
    task=window_tasks.submit_trace_task(workspace,'tool-sync',[str(trace)],configuration=config)
    entered=Event();release=Event();scope=local();owners=[]
    save=native_tools.ToolSession._save;sync=report_recovery.os.fsync;execute=native_unit.execute_owned
    def retain(*a,**k):
        owner=execute(*a,**k);owners.append(owner);return owner
    monkeypatch.setattr(native_unit,'execute_owned',retain)
    def saving(self,path,value):
        scope.tool=path.name=='native-tool-admission.json'
        try:return save(self,path,value)
        finally:scope.tool=False
    def delayed(fd):
        if getattr(scope,'tool',False) and not entered.is_set():
            entered.set();assert release.wait(10)
        return sync(fd)
    monkeypatch.setattr(native_tools.ToolSession,'_save',saving)
    monkeypatch.setattr(report_recovery.os,'fsync',delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(window_tasks.execute_window_task,workspace,task['run_id'],defer_retention=True)
        try:
            assert entered.wait(8)
            with window_tasks._catalog(workspace).db(write=False) as db:
                before=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(task['run_id'],)).fetchone()[0]
            after=before;deadline=time.monotonic()+2
            while after<=before and time.monotonic()<deadline:
                time.sleep(.05)
                with window_tasks._catalog(workspace).db(write=False) as db:
                    after=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(task['run_id'],)).fetchone()[0]
            assert after>before
            started=time.monotonic()
            assert window_tasks.cancel_window_task(workspace,task['run_id'])['cancel_requested']
            assert time.monotonic()-started<2
        finally:release.set()
        assert pending.result(timeout=8)['status']=='cancelled'
    run=window_tasks.task_execution_directory(workspace,task['run_id'])
    assert owners and all(not owner._handle.value for owner in owners)
    assert not (run/'native-tool-admission.json').exists()
    assert not (run/'analysis.json').exists() and not list(run.rglob('*.tmp'))


def evidence():
    return dict(status='succeeded',findings=[dict(observation_id=str(index),result=dict(functions=[
        dict(name='unique-'+str(index),text='汉字'*1024,integer=2**64-1),
        dict(name='shared',payload=[1,True,None,'🙂'])])) for index in range(24)])


def connections(monkeypatch):
    opened=[];connect=sqlite3.connect
    def capture(path,*args,**kwargs):
        db=connect(path,*args,**kwargs);opened.append((str(path),db));return db
    monkeypatch.setattr(result_writer.sqlite3,'connect',capture)
    return opened


def closed(opened):
    for _,db in opened:
        with pytest.raises(sqlite3.ProgrammingError):db.execute('SELECT 1')


def test_memory_spill_and_disk_pool_keep_identical_bytes_and_single_pass(tmp_path,monkeypatch):
    value=evidence();before=deepcopy(value);outputs=[]
    opened=connections(monkeypatch)
    for label,limit in [('memory',512*1024*1024),('spill',32768),('disk',0)]:
        seen=[];offset=len(opened)
        def rows():
            for row in value['findings']:seen.append(row['observation_id']);yield row
        monkeypatch.setattr(result_writer,'_MEMORY_POOL_BYTES',limit)
        path=tmp_path/(label+'.json');result_writer.write_indexed(path,dict(value,findings=rows()))
        assert read_result(path)==before and seen==[str(i) for i in range(24)]
        assert len(opened[offset:])==(0 if label=='memory' else 1)
        outputs.append(path.read_bytes());closed(opened[offset:])
    assert value==before and outputs[0]==outputs[1]==outputs[2]
    assert not list(tmp_path.glob('codrax-result-*')) and not list(tmp_path.glob('*.tmp'))


@pytest.mark.parametrize('limit',[0,32768,512*1024*1024])
def test_cancelled_result_closes_pool_and_preserves_old_publication(tmp_path,monkeypatch,limit):
    monkeypatch.setattr(result_writer,'_MEMORY_POOL_BYTES',limit);opened=connections(monkeypatch)
    path=tmp_path/'analysis.json';path.write_bytes(b'previous')
    def rows():
        yield from evidence()['findings'][:12]
        raise native_unit.NativeUnitCancelled('cancelled during streamed evidence')
    with pytest.raises(native_unit.NativeUnitCancelled):result_writer.write_indexed(path,dict(findings=rows()))
    assert path.read_bytes()==b'previous';closed(opened)
    assert sorted(p.name for p in tmp_path.iterdir())==['analysis.json']


def test_failed_pool_spill_keeps_old_result_and_cleans_both_owners(tmp_path,monkeypatch):
    monkeypatch.setattr(result_writer,'_MEMORY_POOL_BYTES',0)
    path=tmp_path/'analysis.json';path.write_bytes(b'previous');connect=sqlite3.connect;opened=[]
    def fail(name,*args,**kwargs):
        if str(name)!=':memory:':raise sqlite3.OperationalError('controlled spill failure')
        db=connect(name,*args,**kwargs);opened.append((str(name),db));return db
    monkeypatch.setattr(result_writer.sqlite3,'connect',fail)
    with pytest.raises(sqlite3.OperationalError,match='controlled spill failure'):
        result_writer.write_indexed(path,evidence())
    closed(opened);assert path.read_bytes()==b'previous'
    assert sorted(p.name for p in tmp_path.iterdir())==['analysis.json']
