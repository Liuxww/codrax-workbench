"""Bounded, real-resource regression witnesses; synthetic owned workspaces only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Thread
import time
from types import SimpleNamespace

import pytest

from test_workbench_inputs import environment,TRACE
from test_workbench_app import service
from test_workbench_scheduler import store,job,get_job
from perfsage.workbench.inputs import UploadSink,prepare_dataset
from perfsage.workbench.storage import encode


def evidence(tmp_path,**values):
    root=Path(os.environ.get('STABILITY_EVIDENCE_DIR',str(tmp_path)))
    root.mkdir(parents=True,exist_ok=True)
    (root/(hashlib.sha256(tmp_path.name.encode()).hexdigest()[:8]+'.json')).write_text(json.dumps(values,indent=2),encoding='utf8')


def test_real_process_writer_upload_prepare_retry(environment,tmp_path,monkeypatch):
    """Separate cold interpreter setup from actual, observed SQL contention."""
    from threading import Event
    from perfsage.workbench import storage
    store,_=environment;ready=tmp_path/'holder.ready';release=tmp_path/'holder.release'
    code="import sqlite3,sys,time,pathlib; c=sqlite3.connect(sys.argv[1]);c.execute('BEGIN IMMEDIATE');pathlib.Path(sys.argv[2]).write_text('locked');exec(\"started=time.monotonic()\\nwhile not pathlib.Path(sys.argv[3]).exists() and time.monotonic()-started<20: time.sleep(.01)\");c.commit();c.close()"
    setup_started=time.monotonic()
    process=subprocess.Popen([sys.executable,'-c',code,str(store.path),str(ready),str(release)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    writing=Event();attempted=[];real_admission=storage._acquire_write
    def admission(db,cancelled,wait_seconds=None):
        attempted.append(time.monotonic());writing.set()
        return real_admission(db,cancelled,wait_seconds)
    def upload():
        sink=UploadSink(store,'project','user','process.ftrace',serialize_stream_writes=False)
        sink.write(TRACE);return sink.finish()
    try:
        while not ready.exists() and process.poll() is None and time.monotonic()-setup_started<15:time.sleep(.01)
        if not ready.exists():
            if process.poll() is None:process.terminate()
            out,err=process.communicate(timeout=3)
            pytest.fail('writer child initialization failed within 15s: exit=%r stderr=%r stdout=%r'%(process.returncode,err.decode(errors='replace'),out.decode(errors='replace')))
        startup=time.monotonic()-setup_started
        monkeypatch.setattr(storage,'_acquire_write',admission)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(upload)
            assert writing.wait(10),'upload never reached real SQLite writer admission'
            time.sleep(.35)
            assert not future.done(),'real SQLite writer did not block while child held BEGIN IMMEDIATE'
            released=time.monotonic();release.write_text('release')
            accepted=future.result(timeout=10)
        process.wait(timeout=3)
        assert process.returncode==0,process.stderr.read().decode(errors='replace')
        manifest=prepare_dataset(store,accepted['id'])
        assert manifest['complete'] and len(manifest['entries'])==1
        with store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==1
        assert Path(manifest['entries'][0]['path']).read_bytes()==TRACE
        evidence(tmp_path,setup_startup_s=startup,setup_deadline_s=15,sql_locked_after_admission_s=released-attempted[0],
                 elapsed_s=time.monotonic()-attempted[0],writer_exit=process.returncode,assets=1,prepared=True,
                 python=sys.version,sqlite_errorcode_present=hasattr(sqlite3.OperationalError('database is locked'),'sqlite_errorcode'))
    finally:
        release.write_text('release')
        if process.poll() is None:process.terminate();process.wait(timeout=3)


def test_http_writer_deadline_has_retryable_response_and_recovers(service,monkeypatch,tmp_path):
    """A short test-only timeout exercises the real HTTP error mapping."""
    from fastapi.testclient import TestClient
    from perfsage.workbench import storage
    app,client,headers,project,_=service;store=app.state.store
    monkeypatch.setattr(storage,'WRITE_LOCK_WAIT_SECONDS',.2)
    probe=TestClient(app,raise_server_exceptions=False);probe.cookies.update(client.cookies)
    url='/api/workbench/v1/projects/'+project['id']+'/uploads'
    started=time.monotonic()
    try:
        with store.db(write=True):
            blocked=probe.post(url,params={'name':'retry.ftrace'},content=TRACE,headers=headers)
        elapsed=time.monotonic()-started
        recovered=probe.post(url,params={'name':'retry.ftrace'},content=TRACE,headers=headers)
        assert recovered.status_code in (200,201,202),recovered.text
        assert elapsed<3
        evidence(tmp_path,blocked_http=blocked.status_code,elapsed_s=elapsed,recovered_http=recovered.status_code,
                 error_body=blocked.text[:256])
        assert blocked.status_code==503,'real SQLite lock deadline surfaced as HTTP %s, not a retryable service failure'%blocked.status_code
        assert blocked.json()['error_code']=='timeout' and blocked.json()['retryable'] is True
        assert blocked.json()['request_id']
        with store.db() as db:
            assert db.execute("SELECT COUNT(*) FROM assets WHERE name='retry.ftrace'").fetchone()[0]==1
    finally:probe.close()


def test_parallel_acquire_release_upload_prepare_preserves_manifest(environment,tmp_path):
    from test_version_release_contention import setup_release
    from perfsage.vnext.source_preparation import release_sources
    from perfsage.workbench.version_transfer import acquire_item
    store,owner,keys,sources,lifecycle=setup_release(environment)
    with store.db() as db:request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    from perfsage.workbench.contracts import LIMITS
    request['limits']=dict(LIMITS)
    group=dict(selection_id='selection',side='target',snapshot_id='snapshot',version_id='v1')
    item=dict(id='c',name='new.ftrace',kind='trace',revision='r1',size=len(TRACE),sha256=hashlib.sha256(TRACE).hexdigest())
    provider=SimpleNamespace(settings={},transfer=lambda message,sink,cancelled:sink.write(TRACE))
    working=dict(unit_id='unit-a',sources=[sources['a']],manifest={},committed=True,release_safe=True)
    def uploaded():
        sink=UploadSink(store,'project','user','upload.ftrace',serialize_stream_writes=False)
        sink.write(TRACE+b'\n');accepted=sink.finish()
        return prepare_dataset(store,accepted['id'])
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(release_sources,tmp_path,working,lifecycle),
                 pool.submit(acquire_item,store,owner,dict(id='version',creator='user'),request,provider,group,item,'context','trace',lambda:False),
                 pool.submit(uploaded)]
        released,acquired,prepared=[future.result(timeout=10) for future in futures]
    with store.db() as db:
        saved=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        available={row['id']:row['available'] for row in db.execute("SELECT id,available FROM assets WHERE dataset_id='version'")}
    assert working['released'] and lifecycle.completed==1
    assert keys['a'] not in saved['version_completed']
    assert saved['version_completed'][keys['b']]=='b'
    assert saved['version_completed'][encode(['selection','c'])]==acquired['id']
    assert available['a']==0 and available['b']==available[acquired['id']]==1
    assert prepared['complete'] and len(prepared['entries'])==1
    evidence(tmp_path,workers=3,release_complete=True,remaining_completed=len(saved['version_completed']),uploaded_prepared=True)


def test_reclaim_conflict_obeys_configured_deadline(tmp_path):
    """Forced replacement race: actual lease files, bounded owned child."""
    code=r'''
import json,os,pathlib,socket,sys,time
from perfsage.stage_cache_vnext import StageCache
root=pathlib.Path(sys.argv[1]);cache=StageCache(root/'cache.sqlite',lease_wait_seconds=.15,lease_stale_seconds=.01)
cache.lease_dir.mkdir();lease=cache._lease_path('a'*64)
payload=json.dumps(dict(pid=0,host=socket.gethostname(),created=0,token='expired'))
lease.write_text(payload);unlink=pathlib.Path.unlink
def race(path,*args,**kwargs):
    result=unlink(path,*args,**kwargs)
    if path==lease:path.write_text(payload);time.sleep(.005)
    return result
pathlib.Path.unlink=race
(root/'lease-ready').write_text('algorithm-start')
started=time.monotonic()
try:
    cache._acquire('a'*64)
except TimeoutError:
    elapsed=time.monotonic()-started
    pathlib.Path.unlink=unlink
    lease.unlink()
    acquired,token=cache._acquire('a'*64)
    cache._release(acquired,'wrong-owner');assert acquired.exists()
    cache._release(acquired,token);assert not acquired.exists()
    print(json.dumps(dict(result='bounded_timeout',elapsed_s=elapsed,recovered=True,ownership_preserved=True)),flush=True)
else:
    raise AssertionError('unexpected acquire during forced persistent conflict')
'''
    process=subprocess.Popen([sys.executable,'-c',code,str(tmp_path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    timed_out=False
    try:
        initialized=time.monotonic()
        while not (tmp_path/'lease-ready').exists() and process.poll() is None and time.monotonic()-initialized<8:time.sleep(.01)
        assert (tmp_path/'lease-ready').exists(),'lease child did not finish initialization'
        try:out,err=process.communicate(timeout=1.5)
        except subprocess.TimeoutExpired:
            timed_out=True;process.terminate();out,err=process.communicate(timeout=3)
        evidence(tmp_path,forced_real_file_replacement=True,algorithm_started=True,configured_wait_s=.15,child_deadline_s=1.5,
                 timed_out=timed_out,exit_code=process.returncode,stdout=out.decode(errors='replace'),stderr=err.decode(errors='replace'))
        assert not timed_out,'reclaimable -> unlink -> continue bypassed the cache lease deadline under forced persistent replacement'
        assert process.returncode==0,err.decode(errors='replace')
        saved=json.loads(out)
        assert saved['elapsed_s']<1 and saved['recovered'] and saved['ownership_preserved']
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=3)


def test_queue_cancel_between_selection_and_launch_releases_guard(store,tmp_path,monkeypatch):
    from perfsage.workbench.scheduler import Scheduler
    from perfsage.workbench.job_authority import request_cancel
    job(store,'race')
    scheduler=Scheduler(store,dict(workers=2)).start(background=False)
    original=scheduler._launch;calls=[];failures=[]
    def cancel_then_launch(selected,workers=None):
        calls.append(selected['id'])
        with store.db(write=True) as db:request_cancel(db,selected['id'],expected_attempt=selected['attempt'])
        return original(selected,workers)
    monkeypatch.setattr(scheduler,'_launch',cancel_then_launch)
    def tick():
        try:scheduler.tick()
        except BaseException as error:failures.append(repr(error))
    thread=Thread(target=tick,daemon=True);started=time.monotonic();thread.start();thread.join(3)
    assert not thread.is_alive(),'tick did not progress after a real cancel-before-launch race'
    try:
        assert not failures and calls==['race'] and not scheduler.active
        assert scheduler.guard.acquire(blocking=False)
        scheduler.guard.release()
        assert get_job(store,'race')['status']=='cancelled'
        job(store,'later');assert [row['id'] for row in scheduler._queue('analysis')]==['later']
        with store.db(write=True) as db:request_cancel(db,'later',expected_attempt=0)
        evidence(tmp_path,elapsed_s=time.monotonic()-started,launch_calls=calls,guard_released=True,next_job_eligible=True)
    finally:scheduler.stop()


def _registered_child(store,tmp_path,name,program,budget):
    from perfsage.workbench.processes import ProcessTree
    from perfsage.workbench.scheduler import Scheduler
    job(store,name,status='running',attempt=1,engine_request_id=None)
    with store.db(write=True) as db:db.execute('INSERT INTO attempts(id,job_id,number,status,started) VALUES(?,?,?,?,?)',('attempt-'+name,name,1,'running',time.time()))
    tree=ProcessTree([sys.executable,'-c',program,str(tmp_path/'ready')],log_path=tmp_path/'child.log',memory_bytes=budget)
    scheduler=Scheduler(store,dict(workers=2,max_tree_rss_bytes=budget,stop_grace_seconds=0))
    with store.db(write=True) as db:db.execute('UPDATE jobs SET pid=?,start_identity=? WHERE id=?',(tree.pid,tree.identity,name))
    scheduler.active[name]=dict(tree=tree,kind='analysis',project='p1',user='u1',workers=2,attempt=1)
    tree.release('test')
    return tree,scheduler


def test_observed_memory_preserves_admitted_child_and_explicit_cancel_reaps_it(store,tmp_path):
    budget=32*1024**2
    program="import json,sys,pathlib,time;json.loads(sys.stdin.readline());data=bytearray(64*1024*1024);pathlib.Path(sys.argv[1]).write_text('ready');time.sleep(20)"
    tree,scheduler=_registered_child(store,tmp_path,'memory',program,budget)
    sample=None
    try:
        deadline=time.monotonic()+5
        while not (tmp_path/'ready').exists() and tree.process.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert (tmp_path/'ready').exists()
        sample=tree.sample()
        assert sample['uss_bytes']>budget and sample['rss_bytes']>0
        scheduler._poll()
        # Memory is an admission budget, not permission to kill an admitted run.
        assert tree.process.poll() is None and 'memory' in scheduler.active
        assert not get_job(store,'memory')['cancel_requested']
        assert not scheduler.active['memory'].get('resource_diagnostic')
        with store.db(write=True) as db:
            db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',('memory',))
        deadline=time.monotonic()+5
        while scheduler.active and time.monotonic()<deadline:
            scheduler._poll();time.sleep(.02)
        assert tree.process.poll() is not None and not scheduler.active
        value=get_job(store,'memory');assert value['status']=='cancelled' and value['cancel_requested']
        projection=json.loads(value['projection'])
        assert projection.get('resource_limit_kind')!='memory'
        assert not scheduler._queue('analysis')
        evidence(tmp_path,controlled_allocation_bytes=64*1024**2,budget_bytes=budget,real_sample=sample,
                 admitted_run_preserved=True,explicit_cancel=True,status=value['status'],child_exit=tree.process.returncode)
    finally:
        if tree.process.poll() is None:tree.terminate()
        tree.close();scheduler.stop()


@pytest.mark.skipif(os.name!='nt',reason='Windows Job exit proof must survive handle cleanup')
def test_closed_windows_tree_retains_confirmed_exit(tmp_path):
    from perfsage.workbench.processes import ProcessTree
    tree=ProcessTree([sys.executable,'-c',
        "import json,sys,time;json.loads(sys.stdin.readline());time.sleep(60)"],log_path=tmp_path/'closed-child.log')
    try:
        tree.release('test');tree.terminate()
        assert tree.stopped()
        tree.close()
        assert tree.stopped()
        tree.close()
        assert tree.stopped()
    finally:
        tree.terminate();tree.close()


def test_real_worker_exit_requires_explicit_resume(store,tmp_path):
    from perfsage.workbench.job_authority import request_resume
    program="import json,sys,pathlib;json.loads(sys.stdin.readline());pathlib.Path(sys.argv[1]).write_text('ready');sys.exit(17)"
    tree,scheduler=_registered_child(store,tmp_path,'crash',program,128*1024**2)
    try:
        initialized=time.monotonic()
        while not (tmp_path/'ready').exists() and tree.process.poll() is None and time.monotonic()-initialized<10:time.sleep(.02)
        assert (tmp_path/'ready').exists(),'worker did not initialize'
        tree.process.wait(timeout=5);scheduler._poll()
        value=get_job(store,'crash');assert value['status']=='recovery_required' and not scheduler.active
        assert not scheduler._queue('analysis')
        with store.db(write=True) as db:assert request_resume(db,'crash',1,'recovery_required','u1') is not None
        assert get_job(store,'crash')['status']=='queued'
        assert [row['id'] for row in scheduler._queue('analysis')]==['crash']
        evidence(tmp_path,exit_code=17,initial_status=value['status'],after_explicit_resume='queued',completed=False)
    finally:
        if tree.process.poll() is None:tree.terminate()
        tree.close();scheduler.stop()


def test_storage_timeout_preserves_sqlite_error_and_body_errors_are_not_retryable(environment,service,monkeypatch,tmp_path):
    from perfsage.workbench import storage
    from fastapi.testclient import TestClient
    store,_=environment;monkeypatch.setattr(storage,'WRITE_LOCK_WAIT_SECONDS',.1)
    def blocked():
        try:
            with store.db(write=True):pytest.fail('body entered before admission')
        except sqlite3.OperationalError as exc:return exc
        pytest.fail('missing actual SQLite error')
    with ThreadPoolExecutor(max_workers=1) as pool:
        with store.db(write=True):exc=pool.submit(blocked).result(timeout=3)
    assert storage.is_write_admission_timeout(exc)
    assert str(exc)=='database is locked'
    assert not hasattr(exc,'sqlite_errorcode') or exc.sqlite_errorcode & 255 in (5,6)
    app,client,headers,_,_=service;calls=[]
    @app.get('/stability-body-error')
    def body_error():
        with app.state.store.db(write=True) as db:
            calls.append(True)
            db.execute('SELECT missing_column FROM settings')
    probe=TestClient(app,raise_server_exceptions=False);probe.cookies.update(client.cookies)
    try:
        response=probe.get('/stability-body-error',headers=headers)
        assert response.status_code==500 and calls==[True]
    finally:probe.close()
    assert not storage.is_write_admission_timeout(sqlite3.OperationalError('database is locked'))
    evidence(tmp_path,raw_sqlite_error_preserved=True,body_calls=1,body_error_http=500,body_error_retryable=False)
