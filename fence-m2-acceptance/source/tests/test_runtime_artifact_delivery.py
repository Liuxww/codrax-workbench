from io import BytesIO

import pytest

from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,WorkUnit
from perfsage.runtime.coordinator import ExecutionCoordinator
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.runtime.workflow import PublicationService,WorkerActivity
from perfsage.runtime.contracts import StopReceipt


def test_content_store_worker_commit_and_finalization(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects')
    source=objects.put(BytesIO(b'input'),schema_version='request/1',access_domain='project')
    assert objects.put(BytesIO(b'input'),schema_version='request/1',access_domain='project')==source
    repository=DurableTaskRepository(SQLiteDatabase(tmp_path/'state.sqlite')).initialize()
    task=repository.create_idempotent('run',source)
    unit=WorkUnit(task.task_id,1,'case/id','plan/1','analyze',(source,))
    publication=PublicationService(repository,objects)
    coordinator=ExecutionCoordinator(repository,publication)
    assert coordinator.register_plan(task,(unit,))==(unit.unit_id,)
    repository.register_node('node',ResourceDemand())
    class Executor:
        def execute(self,unit,lease):
            with objects.open(unit.input_refs[0],access_domain='project') as stream:
                return (objects.put(BytesIO(stream.read()+b':result'),schema_version='result/1',access_domain='project'),)
        def cancel(self,lease):return StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True)
    worker=WorkerActivity(repository,Executor(),'node',lambda _:ResourceDemand(),
        access_domains=('project',),publication=publication)
    assert coordinator.ready_units(task.task_id)==(unit.unit_id,)
    commit=worker.execute(unit.unit_id)
    assert coordinator.ready_units(task.task_id)==()
    assert coordinator.finalize(task.task_id,1).status=='completed'
    assert worker.execute(unit.unit_id)==commit
    with pytest.raises(PermissionError):objects.open(source,access_domain='other')


def test_corrupt_object_cannot_be_committed(tmp_path):
    store=LocalArtifactStore(tmp_path/'objects')
    ref=store.put(BytesIO(b'original'),schema_version='result/1',access_domain='project')
    # Deliberate disk corruption is a fixture, never a regenerated oracle.
    store._path(ref).write_bytes(b'corrupt')
    class Repository:
        def commit_unit_if_current(self,*args):raise AssertionError('invalid bytes reached transaction')
    with pytest.raises(ValueError,match='checksum'):
        PublicationService(Repository(),store).commit(None,1,(ref,))
