"""Bounded metadata dispatch, independent of numerical analysis descriptors."""
import pytest
from perfsage.runtime.contracts import ObjectRef,ResourceDemand,StopReceipt,WorkUnit
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository


@pytest.fixture
def repository(tmp_path):
    return DurableTaskRepository(SQLiteDatabase(tmp_path/'dispatch.sqlite')).initialize()


def plan(repository):
    ref=ObjectRef('input','0'*64,'request/1','project')
    task=repository.create_idempotent('dispatch',ref)
    parents=tuple(WorkUnit(task.task_id,1,'case:'+str(n),'plan/1','analyze',(ref,),semantic_ordinal=n)
        for n in range(48))
    final=WorkUnit(task.task_id,1,'report','plan/1','assemble',(ref,),
        dependencies=tuple(unit.unit_id for unit in parents),semantic_ordinal=48)
    for unit in parents+(final,):repository.register_unit(unit)
    repository.seal_plan(task.task_id,1,tuple(unit.unit_id for unit in parents+(final,)))
    return task,parents,final,ref


def test_poll_is_bounded_without_decoding_descriptors(repository,monkeypatch):
    task,parents,final,ref=plan(repository)
    import perfsage.runtime.repository as module
    def forbidden(*args):raise AssertionError('dispatch must not decode WorkUnit descriptors')
    monkeypatch.setattr(module,'_unit',forbidden)
    snapshot=repository.execution_snapshot(task.task_id,16,300)
    assert snapshot['ready_units']==tuple(unit.unit_id for unit in parents[:16])
    assert snapshot['remaining']==49 and snapshot['plan_sealed']
    assert repository.ready_units(task.task_id)==tuple(unit.unit_id for unit in parents)


def test_dependency_barrier_and_leased_units_are_not_dispatched(repository):
    task,parents,final,ref=plan(repository)
    repository.register_node('node',ResourceDemand(1))
    assert repository.claim(final.unit_id,'premature','node',ResourceDemand()) is None
    lease=repository.claim(parents[0].unit_id,'owner','node',ResourceDemand())
    assert parents[0].unit_id not in repository.ready_units(task.task_id)
    repository.commit_unit_if_current(lease,1,(ref,))
    repository.record_stop(lease,StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True))
    for unit in parents[1:]:
        lease=repository.claim(unit.unit_id,'owner','node',ResourceDemand())
        repository.commit_unit_if_current(lease,1,(ref,))
        repository.record_stop(lease,StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True))
    assert repository.execution_snapshot(task.task_id,16,300)['remaining']==1
    assert repository.ready_units(task.task_id)==(final.unit_id,)
    assert repository.claim(final.unit_id,'owner','node',ResourceDemand()) is not None


def test_existing_plan_projection_is_backfilled_without_changing_identity(repository):
    task,parents,final,ref=plan(repository)
    with repository.database.transaction(write=True) as db:
        db.execute('DELETE FROM runtime_dependency')
        db.execute('DELETE FROM runtime_unit_schedule')
    repository.initialize();repository.initialize()
    assert repository.ready_units(task.task_id)==tuple(unit.unit_id for unit in parents)
    assert repository.load_unit(final.unit_id)==final
    with repository.database.transaction() as db:
        assert db.execute('SELECT COUNT(*) AS n FROM runtime_dependency').fetchone()['n']==48


def test_unsealed_and_cancelled_plans_do_not_dispatch(repository):
    ref=ObjectRef('input','0'*64,'request/1','project')
    task=repository.create_idempotent('pending',ref)
    unit=WorkUnit(task.task_id,1,'case','plan/1','analyze',(ref,))
    repository.register_unit(unit)
    assert repository.ready_units(task.task_id)==()
    repository.seal_plan(task.task_id,1,(unit.unit_id,))
    assert repository.ready_units(task.task_id)==(unit.unit_id,)
    repository.request_cancel(task.task_id,task.revision)
    assert repository.ready_units(task.task_id)==()
    assert repository.execution_snapshot(task.task_id,16,300)['cancel_requested']
