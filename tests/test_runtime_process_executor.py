"""Real owned process launch, cancellation and immutable receipt delivery."""
from dataclasses import asdict
from io import BytesIO
import json
import os
import sys
import time
from threading import Thread

import pytest

from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,WorkLease,WorkUnit
from perfsage.runtime.process_executor import ProcessWorkExecutor
from perfsage.runtime.repository import DurableTaskRepository,StaleLease
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.workflow import PublicationService,WorkerActivity
from perfsage.workbench.processes import ProcessTree


CHILD='''import json,sys,time,subprocess
from pathlib import Path
descriptor,token,ref,slow=sys.argv[1:]
assert json.loads(sys.stdin.readline())=={'gate':token}
if slow=='yes':
    child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])
    (Path(descriptor).parent/'grandchild').write_text(str(child.pid))
    time.sleep(60)
(Path(descriptor).parent/'completion.json').write_text('['+ref+']')
'''


@pytest.fixture
def setup(tmp_path):
    store=LocalArtifactStore(tmp_path/'objects')
    ref=store.put(BytesIO(b'result'),schema_version='result/1',access_domain='project')
    repository=DurableTaskRepository(SQLiteDatabase(tmp_path/'state.sqlite')).initialize()
    task=repository.create_idempotent('process',ref)
    unit=WorkUnit(task.task_id,1,'unit','plan/1','test',(ref,))
    repository.register_unit(unit);repository.seal_plan(task.task_id,1,(unit.unit_id,))
    repository.register_node('node',ResourceDemand(1,0,0))
    return store,repository,task,unit


def test_owned_process_receipt_reaches_real_commit(setup,tmp_path):
    store,repository,task,unit=setup
    command=lambda unit,lease,path,token:[sys.executable,'-c',CHILD,str(path),token,json.dumps(asdict(unit.input_refs[0])),'no']
    executor=ProcessWorkExecutor(tmp_path/'scratch',ProcessTree,command,timeout_seconds=20,release_storage=lambda _:True)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(),access_domains=('project',),publication=PublicationService(repository,store))
    commit=worker.execute(unit.unit_id)
    assert commit.artifacts==(unit.input_refs[0],)
    assert not list((tmp_path/'scratch').iterdir())
    assert repository.finalize_if_current(task.task_id,1).status=='completed'


def test_large_assembly_edge_set_keeps_private_envelope_small(setup,tmp_path):
    from dataclasses import replace
    from perfsage.runtime.contracts import content_digest
    store,_,_,original=setup
    unit=replace(original,stage='result-assembly',dependencies=tuple('unit-'+('%064x'%i) for i in range(2000)))
    lease=WorkLease(unit.unit_id,'owner','node',1,time.time()+60,'large-assembly')
    def command(unit,lease,path,token):
        envelope=json.loads(path.read_text(encoding='utf8'))
        assert len(path.read_bytes())<65536 and envelope['unit']['dependencies']==[]
        assert envelope['unit_descriptor_digest']==content_digest(asdict(unit))
        return [sys.executable,'-c',CHILD,str(path),token,json.dumps(asdict(unit.input_refs[0])),'no']
    executor=ProcessWorkExecutor(tmp_path/'scratch',ProcessTree,command,timeout_seconds=20,release_storage=lambda _:True)
    assert executor.execute(unit,lease)==(unit.input_refs[0],)


def test_cancel_before_launch_is_a_tombstone(setup,tmp_path):
    _,_,task,unit=setup
    lease=WorkLease(unit.unit_id,'owner','node',1,time.time()+60,'grant')
    def forbidden(*args,**kwargs):raise AssertionError('cancelled lease launched')
    executor=ProcessWorkExecutor(tmp_path/'scratch',forbidden,forbidden,timeout_seconds=20,release_storage=lambda _:True)
    assert executor.cancel(lease).compute_stopped
    with pytest.raises(StaleLease):executor.execute(unit,lease)


@pytest.mark.skipif(os.name!='nt',reason='Windows Job descendant ownership proof')
def test_running_cancellation_stops_grandchild_and_releases_grant(setup,tmp_path):
    import psutil
    store,repository,task,unit=setup
    # Isolate explicit cancellation from lease expiry during cold interpreter
    # startup/SQLite IO. Readiness and cancellation retain real wall deadlines;
    # expiry/fencing has its own controlled-clock commit-authority test.
    now=repository.clock();repository.clock=lambda:now
    command=lambda unit,lease,path,token:[sys.executable,'-c',CHILD,str(path),token,json.dumps(asdict(unit.input_refs[0])),'yes']
    executor=ProcessWorkExecutor(tmp_path/'scratch',ProcessTree,command,timeout_seconds=20,release_storage=lambda _:True)
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(),access_domains=('project',),publication=PublicationService(repository,store),ttl=.3)
    errors=[]
    def execute():
        try:worker.execute(unit.unit_id)
        except Exception as exc:errors.append(exc)
    thread=Thread(target=execute);thread.start()
    try:
        deadline=time.monotonic()+10;marker=None
        while marker is None and thread.is_alive() and time.monotonic()<deadline:
            candidates=list((tmp_path/'scratch').glob('*/grandchild'))
            if candidates:marker=candidates[0]
            else:time.sleep(.02)
        assert marker is not None,repr(errors)
        descendant=psutil.Process(int(marker.read_text()));identity=descendant.create_time()
        repository.request_cancel(task.task_id,repository.load(task.task_id).revision)
        thread.join(15)
        assert not thread.is_alive() and errors and isinstance(errors[0],StaleLease)
        assert not psutil.pid_exists(descendant.pid) or psutil.Process(descendant.pid).create_time()!=identity
        assert repository.load_unit_commit(unit.unit_id) is None
        assert repository.finish_cancel_if_stopped(task.task_id).status=='cancelled'
    finally:
        if thread.is_alive():
            repository.request_cancel(task.task_id,repository.load(task.task_id).revision)
            thread.join(15)
        assert not thread.is_alive(),'cancellation witness left its worker running'
