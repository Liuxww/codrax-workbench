"""Production IO ownership: slow disks, cancellation, placement and single writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager,nullcontext
from pathlib import Path
from threading import Event,Lock
from copy import deepcopy
import hashlib
import json
import multiprocessing
import os
import time

import pytest

from perfsage import native_unit,report_recovery
from perfsage.runtime_storage import artifact_directory,execution_directory,validate_storage
from perfsage.vnext import native_execution as execution
from perfsage.vnext.io_writers import CompletionWriters,disk_writer
from perfsage.vnext.native_checkpoints import _save_outcome,_load_outcome
from perfsage.vnext.task_publication import PublicationGate
from perfsage.vnext import window_tasks
from test_native_execution_n01 import _job,_outcome
from test_native_parallel_1_sources_scopes import _config,FACT_TRACE
from test_workbench_app import service


def layout(run,**overrides):
    value=dict(control=str(run.parent/'control'),writers_per_disk=1,queue_units=2,queue_bytes=1024*1024)
    value.update(overrides);run.mkdir(parents=True,exist_ok=True)
    (run/'import.json').write_text(json.dumps({'_runtime_storage':value}),encoding='utf8')
    return value


def test_checkpoint_fsync_is_outside_task_fence_and_writes_payload_once(tmp_path,monkeypatch):
    held=False;syncs=[];written=[]
    @contextmanager
    def guard():
        nonlocal held
        held=True
        try:yield
        finally:held=False
    sync=report_recovery.os.fsync
    def fsync(fd):
        assert not held
        syncs.append(fd);sync(fd)
    monkeypatch.setattr(report_recovery.os,'fsync',fsync)
    from perfsage.vnext import native_checkpoints
    write=native_checkpoints._write_chunk
    def chunk(stream,data):written.append(len(data));return write(stream,data)
    monkeypatch.setattr(native_checkpoints,'_write_chunk',chunk)
    job=_job();outcome=_outcome(job['request'])
    reference=_save_outcome(tmp_path,job['request'],outcome,guard,lambda:False)
    assert _load_outcome(reference)==outcome
    assert len(syncs)==2
    assert sum(written)==sum(p.stat().st_size for p in tmp_path.glob('*.json'))
    assert not list(tmp_path.glob('*.tmp'))


def test_cancel_during_slow_checkpoint_sync_preserves_old_files(tmp_path,monkeypatch):
    job=_job();outcome=_outcome(job['request']);gate=PublicationGate(tmp_path,'task')
    original=_save_outcome(tmp_path,job['request'],outcome,gate.hold,lambda:False)
    old={p.name:p.read_bytes() for p in tmp_path.glob('*.json')}
    entered=Event();proceed=Event();cancel=Event();sync=report_recovery.os.fsync
    def slow(fd):entered.set();assert proceed.wait(5);sync(fd)
    monkeypatch.setattr(report_recovery.os,'fsync',slow)
    changed=deepcopy(outcome);changed['analysis']['extra']='replacement'
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(_save_outcome,tmp_path,job['request'],changed,gate.hold,cancel.is_set)
        try:
            assert entered.wait(3)
            # Cancellation can take the same filesystem gate during fsync.
            with PublicationGate(tmp_path,'task').hold(timeout_seconds=.1):cancel.set()
        finally:proceed.set()
        with pytest.raises(native_unit.NativeUnitCancelled):future.result(timeout=5)
    assert {p.name:p.read_bytes() for p in tmp_path.glob('*.json')}==old
    assert _load_outcome(original)==outcome
    assert not list(tmp_path.glob('*.tmp'))


def _process_writer(run,entered,release):
    with disk_writer(Path(run),Path(run)):
        entered.set();release.wait(10)


def test_device_slots_are_shared_between_processes_and_cancel_wait(tmp_path):
    run=tmp_path/'run';layout(run)
    ctx=multiprocessing.get_context('spawn');entered=ctx.Event();release=ctx.Event()
    child=ctx.Process(target=_process_writer,args=(str(run),entered,release));child.start()
    cancel=Event()
    try:
        assert entered.wait(8)
        def blocked():
            with disk_writer(run,run,cancel.is_set):pytest.fail('exceeded shared device quota')
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(blocked);time.sleep(.1);assert not future.done();cancel.set()
            with pytest.raises(native_unit.NativeUnitCancelled):future.result(timeout=2)
    finally:
        release.set();child.join(10)
        if child.is_alive():child.terminate();child.join(5)
    assert child.exitcode==0
    with disk_writer(run,run):pass  # Process exit returned the exact slot.


def test_completion_queue_bounds_and_drains_owned_actions_on_cancel(tmp_path):
    run=tmp_path/'run';layout(run,queue_units=1)
    release=Event();entered=Event();cancel=Event();closed=[]
    def action():
        try:entered.set();assert release.wait(5);return 'done'
        finally:closed.append(True)
    with CompletionWriters(run,cancel.is_set) as writers:
        first=writers.submit({'payload':'x'*100},action)
        assert entered.wait(3)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(writers.submit,{},lambda:None)
            time.sleep(.05);assert not pending.done();cancel.set()
            with pytest.raises(native_unit.NativeUnitCancelled):pending.result(timeout=2)
        assert writers.count==1
        release.set();assert first.result(timeout=3)=='done'
    assert closed==[True] and writers.count==writers.bytes==0


@pytest.mark.parametrize('queue_units,reason',[(1,'unit_limit'),(2,'none')])
def test_completion_queue_separates_admission_and_dispatch_wait(tmp_path,caplog,queue_units,reason):
    layout(tmp_path,queue_units=queue_units)
    release=Event();entered=Event()
    def first():
        entered.set();assert release.wait(5)
    with CompletionWriters(tmp_path,lambda:False) as writers:
        initial=writers.submit({},first,unit='first')
        assert entered.wait(3)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending=pool.submit(writers.submit,{},lambda:'done',unit='second')
            try:
                time.sleep(.08)
                assert pending.done()==(queue_units==2)
            finally:release.set()
            assert pending.result(timeout=3).result(timeout=3)=='done'
        initial.result(timeout=3)
    text=next(record.getMessage() for record in caplog.records
              if 'stage=completion_queue ' in record.getMessage() and 'unit=second ' in record.getMessage())
    fields=dict(part.split('=',1) for part in text.split())
    assert fields['status']=='completed' and fields['wait_reason']==reason
    assert float(fields['estimate_s'])>=0 and float(fields['action_s'])>=0
    field='admission_wait_s' if queue_units==1 else 'dispatch_wait_s'
    assert float(fields[field])>=.05
    assert writers.count==writers.bytes==0


def test_compute_continues_while_first_checkpoint_writer_is_slow(tmp_path,monkeypatch):
    layout(tmp_path,queue_units=3);writing=Event();second_compute=Event();release=Event()
    jobs=[]
    for index in range(3):
        job=_job();job['request']['unit_identity']='unit-'+str(index);jobs.append(job)
    save=execution._save_outcome
    def persist(root,request,*args,**kwargs):
        if request['unit_identity']=='unit-0':
            writing.set();assert release.wait(5)
        return save(root,request,*args,**kwargs)
    def compute(request,**kwargs):
        if request['unit_identity']=='unit-2':second_compute.set()
        return _outcome(request)
    monkeypatch.setattr(execution,'_save_outcome',persist)
    monkeypatch.setattr(execution.native_unit,'execute',compute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:([],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a:None)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(execution._execute_jobs,tmp_path,jobs,{'budgets':{'max_trace_bytes':1024}},2,
                           nullcontext,lambda:False,resume=False)
        try:
            assert writing.wait(3);assert second_compute.wait(3)
        finally:release.set()
        refs=future.result(timeout=8)
    assert [r['unit_identity'] for r in refs]==['unit-0','unit-1','unit-2']
    assert len(list(tmp_path.rglob('unit-*.json')))==6


@pytest.mark.parametrize('value',[{'traces':'relative'},{'writers_per_disk':False},{'queue_bytes':0},{'unknown':1}])
def test_invalid_storage_is_rejected(value):
    with pytest.raises(ValueError):validate_storage(value)


@pytest.mark.parametrize('sharded',[False,True])
def test_real_trace_task_uses_external_results_and_keeps_control_local(tmp_path,sharded):
    workspace=tmp_path/'home';trace=tmp_path/'input.ftrace';trace.write_bytes(FACT_TRACE.read_bytes())
    storage=dict(results=str(tmp_path/'results'),checkpoints=str(tmp_path/'checkpoints'),control=str(workspace),writers_per_disk=1)
    if sharded:
        storage.update(completed_frames_roots=[str(tmp_path/'db1'),str(tmp_path/'db2')],
                       shared_traces_roots=[str(tmp_path/'raw1'),str(tmp_path/'raw2')])
    task=window_tasks.submit_trace_task(workspace,'external', [str(trace)],configuration=_config(),storage=storage)
    result=window_tasks.execute_window_task(workspace,task['run_id'],defer_retention=True)
    assert result['status']=='completed'
    run=execution_directory(workspace,task['run_id'],'trace',storage)
    assert Path(result['artifacts']['analysis.json'])==run/'analysis.json'
    assert (workspace/'window-tasks.sqlite').is_file()
    assert not (workspace/'e'/task['run_id']).exists()
    from perfsage.runtime_storage import artifact_directories
    from perfsage.result_retention import clean_completed_run
    databases=[p for root in artifact_directories(run,'completed-frames') for p in root.glob('*.sqlite')]
    assert databases
    if sharded:assert all(run not in path.parents for path in databases)
    clean_completed_run(run,'completed')
    assert not any(p.exists() for p in databases)
    assert trace.is_file() and (run/'analysis.json').is_file()
    assert not list(run.glob('.publication-*'))
    assert not list(run.rglob('*.tmp'))
    assert artifact_directory(run,'native-unit-checkpoints').is_relative_to(tmp_path/'checkpoints')


def test_report_preparation_does_not_hold_fence_and_cancel_preserves_old_report(tmp_path,monkeypatch):
    from perfsage.vnext import run_publication,report_publication
    entered=Event();proceed=Event();cancel=Event();gate=PublicationGate(tmp_path,'task')
    (tmp_path/'result.json').write_text('old',encoding='utf8')
    @contextmanager
    def guard():
        with gate.hold():
            if cancel.is_set():raise RuntimeError('cancelled before publication')
            yield
    def render(run,result,kind):
        entered.set();assert proceed.wait(5)
        (run/'codrax-report.html').write_text('new report',encoding='utf8')
    monkeypatch.setattr(run_publication,'render_mode_report',render)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(run_publication.publish_mode_result,tmp_path,{'test':'new'},'fence-gap',guard,cancel.is_set,result_names=('result.json',))
        try:
            assert entered.wait(3)
            with PublicationGate(tmp_path,'task').hold(timeout_seconds=.1):cancel.set()
        finally:proceed.set()
        with pytest.raises((RuntimeError,native_unit.NativeUnitCancelled)):future.result(timeout=5)
    assert (tmp_path/'result.json').read_text()=='old'
    assert not (tmp_path/'codrax-report.html').exists()
    assert not list(tmp_path.glob('.publication-*'))


def test_heartbeat_renews_and_cancel_enters_during_real_completed_writer(tmp_path,monkeypatch):
    from perfsage.vnext import completed_frames
    trace=tmp_path/'input.ftrace';trace.write_bytes(FACT_TRACE.read_bytes())
    workspace=tmp_path/'control'
    storage=dict(results=str(tmp_path/'results'),control=str(workspace),writers_per_disk=1)
    monkeypatch.setattr(window_tasks,'HEARTBEAT_INTERVAL_SECONDS',.1)
    monkeypatch.setattr(window_tasks,'TASK_LEASE_SECONDS',10)
    task=window_tasks.submit_trace_task(workspace,'slow-writer',[str(trace)],configuration=_config(),storage=storage)
    entered=Event();release=Event();commit=completed_frames._commit_rows
    def slow(*args):entered.set();assert release.wait(8);return commit(*args)
    monkeypatch.setattr(completed_frames,'_commit_rows',slow)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(window_tasks.execute_window_task,workspace,task['run_id'],defer_retention=True)
        try:
            assert entered.wait(8)
            with window_tasks._catalog(workspace).db(write=False) as db:
                before=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(task['run_id'],)).fetchone()[0]
            deadline=time.monotonic()+3;after=before
            while after<=before and time.monotonic()<deadline:
                time.sleep(.05)
                with window_tasks._catalog(workspace).db(write=False) as db:
                    after=db.execute('SELECT lease_until FROM window_task WHERE run_id=?',(task['run_id'],)).fetchone()[0]
            assert after>before
            start=time.monotonic();cancelled=window_tasks.cancel_window_task(workspace,task['run_id'])
            assert cancelled['cancel_requested'] and time.monotonic()-start<2
        finally:release.set()
        assert future.result(timeout=8)['status']=='cancelled'
    run=execution_directory(workspace,task['run_id'],'trace',storage)
    assert not (run/'analysis.json').exists()
    assert not list(run.glob('.publication-*'))


def test_native_owned_checkpoint_transfers_to_writer_and_keeps_integrity(tmp_path,monkeypatch):
    from test_native_window_facts import request
    from perfsage.vnext.native_checkpoints import durable_outcome
    from threading import current_thread
    value=request(tmp_path,False)
    value.pop('final_frame_results');value.pop('frame_cards_only')
    value['frame_fact_window_ms']=200;value['execution_slots']=1
    expected=durable_outcome(native_unit.execute(deepcopy(value)))
    owned_write=native_unit.NativeOwnedOutcome.write_checkpoint;threads=[];owners=[]
    execute_owned=native_unit.execute_owned
    def retain(*args,**kwargs):
        owner=execute_owned(*args,**kwargs);owners.append(owner);return owner
    monkeypatch.setattr(native_unit,'execute_owned',retain)
    def write(self,*args,**kwargs):
        threads.append(current_thread().name)
        return owned_write(self,*args,**kwargs)
    monkeypatch.setattr(native_unit.NativeOwnedOutcome,'write_checkpoint',write)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**kw:(value['input_assets'],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a:None)
    refs=execution._execute_jobs(tmp_path,[dict(batch=dict(sources=value['manifest']['sources']),request=deepcopy(value))],
                                 value['manifest']['config'],1,nullcontext,lambda:False,resume=False,checkpoint_stream=True)
    actual=_load_outcome(refs[0])
    def normalized(result):
        def visit(node,path=()):
            if isinstance(node,dict):
                if path[-2:]==('resource_measurements','runnable_contention'):node.pop('elapsed_ns',None)
                for key,child in node.items():visit(child,(*path,key))
            elif isinstance(node,list):
                for child in node:visit(child,path)
        result=deepcopy(result);visit(result);return result
    assert normalized(actual)==normalized(expected)
    assert threads and all(name.startswith('result-writer') for name in threads)
    assert owners and all(not owner._handle.value for owner in owners)
    assert not list(tmp_path.rglob('*.psfacts'))
    path=Path(refs[0]['path']);path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(native_unit.NativeUnitRejected,match='integrity'):_load_outcome(refs[0])


def test_external_result_archive_restore_keeps_hash_checks(service,tmp_path):
    from test_workbench_artifacts import registered
    from test_result_archives import wait
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench.artifacts import publish_job
    from perfsage.workbench.result_archives import ResultArchives
    store,result=registered(service)
    storage=dict(results=str(tmp_path.parent/(tmp_path.name+'-results')));store.configure_storage(storage)
    project=service[3]['id'];workspace=execution_workspace(store,{'project_id':project})
    run=execution_directory(workspace,'run','trace',storage);run.mkdir(parents=True)
    for name,path in result['artifacts'].items():
        source=Path(path);target=run/source.name;source.rename(target);result['artifacts'][name]=str(target)
    publish_job(store,'job',result,attempt=1)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed',projection=? WHERE id='job'",(json.dumps({'runtime_storage':storage}),))
        job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        actor=dict(db.execute('SELECT * FROM users WHERE id=?',(job['creator'],)).fetchone())
    remote=tmp_path.parent/(tmp_path.name+'-archive');remote.mkdir();manager=ResultArchives(store,str(remote))
    expected=(run/'analysis.json').read_bytes()
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        assert not (run/'analysis.json').exists()
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
        assert (run/'analysis.json').read_bytes()==expected
    finally:manager.pool.shutdown(wait=True)


def test_external_trace_and_result_deletion_stays_inside_owned_roots(service,tmp_path):
    from test_workbench_job_deletion import task,API
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench.version_trace_files import cache_directory
    app,client,headers,project,_=service;store=app.state.store
    roots=tmp_path.parent/(tmp_path.name+'-disks')
    storage=dict(traces=str(roots/'traces'),results=str(roots/'results'),checkpoints=str(roots/'checkpoints'))
    store.configure_storage(storage)
    job,dataset,asset,old=task(service,key='external-delete')
    run=execution_directory(execution_workspace(store,job),job['engine_run_id'],'trace',storage)
    run.parent.mkdir(parents=True,exist_ok=True);old.rename(run)
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET projection=? WHERE id=?',(json.dumps({'runtime_storage':storage}),job['id']))
        db.execute('UPDATE artifacts SET path=? WHERE job_id=?',(str(run/'codrax-report.html'),job['id']))
        request=json.loads(db.execute('SELECT request FROM datasets WHERE id=?',(dataset,)).fetchone()[0])
        request['version_groups']=[dict(selection_id='test')]
        db.execute('UPDATE datasets SET request=? WHERE id=?',(json.dumps(request),dataset))
    raw=cache_directory(store,project['id'],dataset);raw.mkdir(parents=True)
    (raw/'test.part').write_bytes(b'owned trace')
    legacy=store.project_dir(project['id'])/'uploads'/raw.name;legacy.mkdir(parents=True)
    (legacy/'old.part').write_bytes(b'old owned trace')
    assert cache_directory(store,project['id'],dataset)==raw
    unrelated=roots/'traces'/'unrelated';unrelated.mkdir();(unrelated/'keep').touch()
    response=client.delete(API+'/datasets/'+dataset,headers=headers)
    assert response.status_code==200,response.text
    assert not raw.exists() and not legacy.exists() and (run/'codrax-report.html').exists()
    response=client.delete(API+'/jobs/'+job['id'],headers=headers)
    assert response.status_code==200,response.text
    assert not run.exists() and (unrelated/'keep').exists()


def test_final_publication_can_cancel_while_waiting_for_device_slot(tmp_path):
    from types import SimpleNamespace
    from perfsage.vnext.run_pipeline import ValidatedAnalysis
    from perfsage.vnext.run_publication import persist_analysis
    run=tmp_path/'run';layout(run);cancel=Event()
    context=SimpleNamespace(run=run,catalog=object(),manifest={'run_id':'run'})
    result=ValidatedAnalysis(result={'status':'succeeded','elapsed_ms':0},groups=[])
    with disk_writer(run,run),ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(persist_analysis,context,result,cancelled=cancel.is_set)
        time.sleep(.1);assert not future.done();cancel.set()
        with pytest.raises(native_unit.NativeUnitCancelled):future.result(timeout=2)
    assert not list(run.glob('.publication-*'))


def test_storage_does_not_change_native_request_or_analysis_fingerprint(tmp_path):
    from perfsage.vnext.native_checkpoints import _request_identity
    from perfsage.vnext.run_identity import _analysis_fingerprint
    first=_job()['request'];manifest=first['manifest']
    changed=dict(manifest,_runtime_storage={'results':str(tmp_path),'writers_per_disk':1})
    second=execution._request(changed,first['unit_identity'],first['analysis_fingerprint'],first['implementation'])
    first=dict(first,attempt='same');second=dict(second,attempt='same')
    assert _request_identity(first)==_request_identity(second)
    assert _analysis_fingerprint(manifest,'python')==_analysis_fingerprint(changed,'python')


def test_external_storage_full_backup_fails_instead_of_omitting_data(tmp_path):
    from perfsage.workbench.storage import Store
    from perfsage.workbench.operations import backup
    from perfsage.workbench.contracts import WorkbenchError
    store=Store(tmp_path/'control').initialize();store.configure_storage({'results':str(tmp_path/'results')})
    target=tmp_path/'backup.zip'
    with pytest.raises(WorkbenchError) as caught:backup(store,target,full=True)
    assert caught.value.code=='external_storage_backup_required'
    assert not target.exists()


def test_deployment_storage_is_validated_at_operator_boundary(tmp_path):
    from test_workbench_deployment import config
    from perfsage.workbench.deployment import load_deployment
    from perfsage.workbench.contracts import WorkbenchError
    value=dict(results=str(tmp_path/'results'),writers_per_disk=2,queue_units=4,queue_bytes=4096)
    assert load_deployment(config(tmp_path,storage=value),8765)['storage']==value
    with pytest.raises(WorkbenchError) as caught:
        load_deployment(config(tmp_path,storage={'control':str(tmp_path)}),8765)
    assert caught.value.code=='invalid_deployment_storage'


@pytest.mark.parametrize('hook',['on_unit','on_checkpoint'])
def test_ordered_callbacks_do_not_occupy_writer_threads_or_device_slots(tmp_path,monkeypatch,hook):
    from threading import current_thread
    layout(tmp_path,writers_per_disk=2,queue_units=3)
    head_ready=Event();head_callback=Event();lock=Lock();waiting=0;jobs=[]
    for index in range(3):
        job=_job();job['request']['unit_identity']='unit-'+str(index);jobs.append(job)
    def compute(request,**kwargs):
        if request['unit_identity']=='unit-0':assert head_ready.wait(5)
        return _outcome(request)
    def callback(job,value):
        nonlocal waiting
        assert not current_thread().name.startswith('result-writer')
        if job['request']['unit_identity']=='unit-0':head_callback.set();return
        with lock:
            waiting+=1
            if waiting==2:head_ready.set()
        assert head_callback.wait(5)
    monkeypatch.setattr(execution.native_unit,'execute',compute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:([],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a:None)
    try:
        refs=execution._execute_jobs(tmp_path,jobs,{'budgets':{'max_trace_bytes':1024}},3,
                                    nullcontext,lambda:False,resume=False,**{hook:callback})
    finally:head_ready.set();head_callback.set()
    assert [r['unit_identity'] for r in refs]==['unit-0','unit-1','unit-2']


@pytest.mark.skipif(os.name!='nt',reason='Windows WAL path boundary')
def test_completed_frame_wal_uses_existing_extended_path_at_windows_boundary(tmp_path):
    from perfsage.vnext import completed_frames as frames
    from test_completed_frames_concurrency import case
    request,outcome=case(0)
    padding=255-len(str(frames.database_path(tmp_path,request)))-1
    assert padding>0
    run=tmp_path/('x'*padding)
    assert len(str(frames.database_path(run,request)))==255
    frames.save(run,request,outcome,nullcontext,lambda:False)
    assert frames.load(run,request)[0]==outcome
    assert frames.committed_reference(run,request)['frames']==len(outcome['analysis']['findings'])
