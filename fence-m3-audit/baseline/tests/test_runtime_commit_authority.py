"""P4 behavior: duplicate delivery, cancellation, fencing and retained capacity."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import asyncio

import pytest

from perfsage.runtime.contracts import ObjectRef,ResourceDemand,StopReceipt,WorkUnit
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import Conflict,DurableTaskRepository,StaleLease
from perfsage.runtime.workflow import OutboxDispatcher,WorkerActivity,PublicationService


def ref(name='input',domain='project'):
    return ObjectRef(name,'a'*64,'manifest/1',domain)


@pytest.fixture
def repository(tmp_path):
    return DurableTaskRepository(SQLiteDatabase(tmp_path/'runtime.sqlite')).initialize()


def prepare(repository,count=1):
    task=repository.create_idempotent('request',ref())
    units=[WorkUnit(task.task_id,1,str(i),'plan/1','analyze',(ref(),),semantic_ordinal=i) for i in range(count)]
    for unit in units:repository.register_unit(unit)
    repository.seal_plan(task.task_id,1,tuple(unit.unit_id for unit in units))
    repository.register_node('node',ResourceDemand(4,1000,1000))
    return task,units


def stopped(lease,**overrides):
    return StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,
        overrides.get('compute_stopped',True),overrides.get('memory_released',True),overrides.get('storage_released',True))


def test_duplicate_task_and_ack_loss_reuse_same_commit(repository):
    task,units=prepare(repository)
    assert repository.create_idempotent('request',ref())==task
    with pytest.raises(Conflict):repository.create_idempotent('request',ref('different'))
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    commit=repository.commit_unit_if_current(lease,1,(ref('result'),))
    assert repository.commit_unit_if_current(lease,1,(ref('result'),))==commit
    with pytest.raises(Conflict):repository.commit_unit_if_current(lease,1,(ref('changed'),))
    published=repository.finalize_if_current(task.task_id,1)
    assert published.status=='completed'
    assert repository.create_idempotent('request',ref())==published
    assert sum(row['action']=='start' for row in repository.pending_intents())==1


def test_cancellation_and_request_version_fence_prevent_publication(repository):
    task,units=prepare(repository)
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    repository.request_cancel(task.task_id,task.revision)
    with pytest.raises(StaleLease):repository.commit_unit_if_current(lease,1,(ref('result'),))
    with pytest.raises(Conflict):repository.finalize_if_current(task.task_id,1)
    with pytest.raises(Conflict):repository.finish_cancel_if_stopped(task.task_id)
    assert repository.load_unit_commit(units[0].unit_id) is None
    repository.record_stop(lease,stopped(lease))
    assert repository.finish_cancel_if_stopped(task.task_id).status=='cancelled'
    assert repository.claim(units[0].unit_id,'next','node',ResourceDemand()) is None


def test_concurrent_nodes_share_deployment_quota(repository):
    _,units=prepare(repository,24)
    repository.register_node('other',ResourceDemand(8,1000,1000))
    repository.configure_quota('*',ResourceDemand(4,1000,1000))
    with ThreadPoolExecutor(max_workers=12) as pool:
        leases=list(pool.map(lambda i:repository.claim(units[i].unit_id,str(i),
            'node' if i%2 else 'other',ResourceDemand()),range(24)))
    assert sum(value is not None for value in leases)==4


def test_claim_and_renew_deliver_the_reserved_worker_count(repository):
    _,units=prepare(repository)
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand(3,0,0))
    assert lease.workers==3 and repository.renew(lease).workers==3


def test_compute_release_does_not_release_resident_bytes(repository):
    _,units=prepare(repository,2)
    repository.register_node('node',ResourceDemand(1,100,100))
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand(1,80,20))
    repository.record_stop(lease,stopped(lease,memory_released=False,storage_released=False))
    assert repository.claim(units[1].unit_id,'next','node',ResourceDemand(1,30,20)) is None
    repository.record_stop(lease,stopped(lease))
    assert repository.claim(units[1].unit_id,'next','node',ResourceDemand(1,30,20)) is not None


def test_expired_owner_cannot_commit_or_reuse_unproved_capacity(repository):
    clock=[100.];repository.clock=lambda:clock[0]
    _,units=prepare(repository,2)
    repository.register_node('node',ResourceDemand(1,100,100))
    old=repository.claim(units[0].unit_id,'old','node',ResourceDemand(),ttl=10)
    clock[0]=111.
    assert repository.claim(units[0].unit_id,'new','node',ResourceDemand()) is None
    assert repository.claim(units[1].unit_id,'new','node',ResourceDemand()) is None
    with pytest.raises(StaleLease):repository.commit_unit_if_current(old,1,(ref('result'),))
    with pytest.raises(StaleLease):repository.record_stop(old,replace(stopped(old),owner_id='new'))
    repository.record_stop(old,stopped(old))
    new=repository.claim(units[0].unit_id,'new','node',ResourceDemand())
    assert new.fence_epoch==old.fence_epoch+1
    with pytest.raises(StaleLease):repository.commit_unit_if_current(old,1,(ref('result'),))


def test_dependencies_and_stable_plan_are_enforced(repository):
    task=repository.create_idempotent('request',ref())
    units=[WorkUnit(task.task_id,1,'0','plan/1','analyze',(ref(),))]
    repository.register_unit(units[0])
    repository.register_node('node',ResourceDemand(4,1000,1000))
    child=WorkUnit(task.task_id,1,'child','plan/1','publish',(ref(),),(units[0].unit_id,),1)
    repository.register_unit(child)
    with pytest.raises(Conflict):repository.register_unit(replace(child,stage='different'))
    repository.seal_plan(task.task_id,1,(units[0].unit_id,child.unit_id))
    assert repository.claim(child.unit_id,'owner','node',ResourceDemand()) is None
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    repository.commit_unit_if_current(lease,1,(ref('first'),))
    with pytest.raises(Conflict):repository.finalize_if_current(task.task_id,1)
    assert repository.claim(child.unit_id,'owner','node',ResourceDemand()) is not None


def test_work_and_artifact_references_cannot_cross_access_domains(repository):
    task,units=prepare(repository)
    with pytest.raises(PermissionError):repository.register_unit(WorkUnit(task.task_id,1,'foreign','plan/1','analyze',(ref(domain='other'),)))
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    with pytest.raises(PermissionError):repository.commit_unit_if_current(lease,1,(ref('result','other'),))


def test_incomplete_plan_cannot_run_or_publish(repository):
    task=repository.create_idempotent('request',ref())
    unit=WorkUnit(task.task_id,1,'first','plan/1','analyze',(ref(),))
    repository.register_unit(unit);repository.register_node('node',ResourceDemand())
    assert repository.claim(unit.unit_id,'owner','node',ResourceDemand()) is None
    with pytest.raises(Conflict):repository.finalize_if_current(task.task_id,1)
    repository.seal_plan(task.task_id,1,(unit.unit_id,))
    with pytest.raises(Conflict):repository.register_unit(replace(unit,semantic_key='late'))
    assert repository.claim(unit.unit_id,'owner','node',ResourceDemand()) is not None


def test_quarantined_node_cannot_publish_even_before_lease_expiry(repository):
    _,units=prepare(repository)
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    repository.quarantine_node('node')
    with pytest.raises(StaleLease):repository.commit_unit_if_current(lease,1,(ref('result'),))
    with pytest.raises(Conflict):repository.restore_node('node')
    repository.record_stop(lease,stopped(lease));repository.restore_node('node')


def test_receipts_and_ttl_require_explicit_valid_proof(repository):
    _,units=prepare(repository)
    with pytest.raises(ValueError):repository.claim(units[0].unit_id,'owner','node',ResourceDemand(),ttl=float('nan'))
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    with pytest.raises(ValueError):replace(stopped(lease),compute_stopped='false')


def test_outbox_retries_signal_after_transport_failure(repository):
    task,_=prepare(repository)
    class Workflow:
        attempts=0
        async def start(self,task):
            self.attempts+=1
            if self.attempts==1:raise OSError('lost acknowledgement')
        async def signal_cancel(self,task,reason):assert task.cancel_revision is not None
    workflow=Workflow();dispatcher=OutboxDispatcher(repository,workflow)
    with pytest.raises(OSError):asyncio.run(dispatcher.deliver_pending())
    assert len(repository.pending_intents())==1
    assert asyncio.run(dispatcher.deliver_pending())==1
    cancelled=repository.request_cancel(task.task_id,task.revision)
    assert cancelled.status=='cancelling'
    assert asyncio.run(dispatcher.deliver_pending())==1


def test_nontransport_events_do_not_starve_cancellation(repository):
    task,units=prepare(repository)
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    repository.commit_unit_if_current(lease,1,(ref('result'),))
    repository.request_cancel(task.task_id,task.revision)
    class Workflow:
        cancelled=False
        async def start(self,task):pass
        async def signal_cancel(self,task,reason):self.cancelled=True
    workflow=Workflow();dispatcher=OutboxDispatcher(repository,workflow)
    assert asyncio.run(dispatcher.deliver_pending(1))==1
    assert asyncio.run(dispatcher.deliver_pending(1))==1 and workflow.cancelled
    assert len(repository.pending_intents())==1 # commit event remains for its own consumer


def test_failure_terminal_requires_stop_proof_and_blocks_new_claims(repository):
    task,units=prepare(repository)
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    with pytest.raises(Conflict):repository.fail_if_stopped(task.task_id,1)
    repository.record_stop(lease,stopped(lease))
    assert repository.fail_if_stopped(task.task_id,1).status=='failed'
    assert repository.claim(units[0].unit_id,'late','node',ResourceDemand()) is None


def test_worker_activity_does_not_repeat_committed_analysis(repository):
    _,units=prepare(repository)
    class Executor:
        executions=0
        def execute(self,unit,lease):self.executions+=1;return (ref('result'),)
        def cancel(self,lease):return stopped(lease)
    class Store:
        def verify(self,ref):assert ref.object_id=='result'
    executor=Executor();worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(),
        access_domains=('project',),publication=PublicationService(repository,Store()))
    first=worker.execute(units[0].unit_id)
    assert worker.execute(units[0].unit_id)==first and executor.executions==1
