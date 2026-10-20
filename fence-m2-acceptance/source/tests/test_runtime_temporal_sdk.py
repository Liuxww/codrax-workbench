"""Optional SDK tests run in the isolated cluster verification environment."""
import asyncio
from io import BytesIO

import pytest

pytest.importorskip('temporalio')
from temporalio import workflow
from temporalio.exceptions import CancelledError
from temporalio.testing import ActivityEnvironment
from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner

from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,StopReceipt,WorkUnit
from perfsage.runtime.coordinator import ExecutionCoordinator
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.runtime.temporal_activities import RuntimeActivities
from perfsage.runtime.temporal_workflow import CodraxAnalysisWorkflow
from perfsage.runtime.workflow import PublicationService,WorkerActivity


@pytest.fixture
def runtime(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects')
    request=objects.put(BytesIO(b'input'),schema_version='request/1',access_domain='project')
    repository=DurableTaskRepository(SQLiteDatabase(tmp_path/'state.sqlite')).initialize()
    task=repository.create_idempotent('sdk',request)
    unit=WorkUnit(task.task_id,1,'case/id','plan/1','analyze',(request,))
    publication=PublicationService(repository,objects)
    coordinator=ExecutionCoordinator(repository,publication)
    coordinator.register_plan(task,(unit,));repository.register_node('node',ResourceDemand(2,0,0))
    class Executor:
        executions=0
        def execute(self,unit,lease):
            self.executions+=1
            return (objects.put(BytesIO(b'result'),schema_version='result/1',access_domain='project'),)
        def cancel(self,lease):return StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True)
    executor=Executor()
    worker=WorkerActivity(repository,executor,'node',lambda _:ResourceDemand(),
        access_domains=('project',),publication=publication)
    activities=RuntimeActivities(repository,coordinator,worker,workers=2,unit_timeout_seconds=300)
    return repository,task,unit,executor,activities


def test_workflow_passes_actual_sdk_sandbox():
    async def verify():
        SandboxedWorkflowRunner().prepare_workflow(workflow._Definition.must_from_class(CodraxAnalysisWorkflow))
    asyncio.run(verify())


def test_sdk_activity_commits_reuses_and_finalizes(runtime):
    repository,task,unit,executor,activities=runtime
    environment=ActivityEnvironment();heartbeats=[]
    environment.on_heartbeat=lambda *args:heartbeats.append(args)
    snapshot=environment.run(activities.inspect,task.task_id)
    assert snapshot['ready_units']==(unit.unit_id,)
    assert environment.run(activities.execute,unit.unit_id)==environment.run(activities.execute,unit.unit_id)
    assert executor.executions==1 and heartbeats
    result=environment.run(activities.finalize,dict(task_id=task.task_id,request_revision=1))
    assert result['status']=='completed'
    assert repository.load(task.task_id).published_commit_ref==result['published_commit_ref']


def test_sdk_cancel_before_claim_does_not_execute(runtime):
    repository,task,unit,executor,activities=runtime
    environment=ActivityEnvironment();environment.cancel()
    with pytest.raises(CancelledError):environment.run(activities.execute,unit.unit_id)
    assert executor.executions==0 and not repository.committed_units(task.task_id)


def test_workflow_advances_only_database_snapshot(runtime,monkeypatch):
    repository,task,unit,executor,activities=runtime
    environment=ActivityEnvironment();calls=[]
    async def invoke(name,arg,**options):
        calls.append(name)
        method=dict(inspect=activities.inspect,execute=activities.execute,finalize=activities.finalize)[name.rsplit('.',1)[1]]
        return environment.run(method,arg)
    class Info:
        def is_continue_as_new_suggested(self):return False
    monkeypatch.setattr(workflow,'execute_activity',invoke)
    monkeypatch.setattr(workflow,'start_activity',lambda name,arg,**options:asyncio.create_task(invoke(name,arg,**options)))
    async def wait_condition(predicate):
        while not predicate():await asyncio.sleep(0)
    monkeypatch.setattr(workflow,'wait_condition',wait_condition)
    monkeypatch.setattr(workflow,'info',lambda:Info())
    result=asyncio.run(CodraxAnalysisWorkflow().run(dict(task_id=task.task_id,request_revision=1)))
    assert result['status']=='completed' and executor.executions==1
    assert calls==['codrax.runtime.inspect','codrax.runtime.execute','codrax.runtime.inspect',
        'codrax.runtime.finalize','codrax.runtime.inspect']


def test_signal_is_not_cancel_authority(runtime,monkeypatch):
    _,task,_,_,activities=runtime
    environment=ActivityEnvironment();instance=CodraxAnalysisWorkflow()
    instance.cancel(dict(revision=999,reason='untrusted hint'))
    assert environment.run(activities.inspect,task.task_id)['cancel_requested'] is False


def test_completed_unit_refills_before_slow_sibling_finishes(monkeypatch):
    async def verify():
        first=asyncio.Event();refill=asyncio.Event();completed=set();started=[];peak=[0];active=set()
        async def invoke(name,arg,**options):
            if name.endswith('.inspect'):
                return dict(status='completed' if len(completed)==3 else 'running',cancel_requested=False,
                    result_ref=None,plan_sealed=True,remaining=3-len(completed),dispatch_limit=2,
                    ready_units=tuple(str(n) for n in range(3) if str(n) not in completed),unit_timeout_seconds=30)
            assert name.endswith('.execute')
            started.append(arg);active.add(arg);peak[0]=max(peak[0],len(active))
            if arg=='0':
                first.set();await asyncio.wait_for(refill.wait(),2)
            if arg=='2':
                assert first.is_set() and '0' not in completed
                refill.set()
            completed.add(arg);active.remove(arg)
        class Info:
            def is_continue_as_new_suggested(self):return False
        async def wait_condition(predicate):
            while not predicate():await asyncio.sleep(0)
        monkeypatch.setattr(workflow,'execute_activity',invoke)
        monkeypatch.setattr(workflow,'start_activity',lambda name,arg,**options:asyncio.create_task(invoke(name,arg,**options)))
        monkeypatch.setattr(workflow,'wait_condition',wait_condition)
        monkeypatch.setattr(workflow,'info',lambda:Info())
        result=await CodraxAnalysisWorkflow().run(dict(task_id='rolling',request_revision=1))
        assert result['status']=='completed' and started==['0','1','2'] and peak[0]==2
    asyncio.run(verify())


def test_failed_unit_stops_sibling_before_failure_publication(monkeypatch):
    async def verify():
        running=asyncio.Event();stopped=asyncio.Event();failed=[]
        async def invoke(name,arg,**options):
            if name.endswith('.inspect'):
                return dict(status='running',cancel_requested=False,result_ref=None,plan_sealed=True,
                    remaining=2,dispatch_limit=2,ready_units=('bad','sibling'),unit_timeout_seconds=30)
            if name.endswith('.fail'):
                assert stopped.is_set();failed.append(arg);return {}
            if arg=='bad':
                await running.wait();raise ValueError('invalid work')
            running.set()
            try:await asyncio.Future()
            finally:stopped.set()
        class Info:
            def is_continue_as_new_suggested(self):return False
        async def wait_condition(predicate):
            while not predicate():await asyncio.sleep(0)
        monkeypatch.setattr(workflow,'execute_activity',invoke)
        monkeypatch.setattr(workflow,'start_activity',lambda name,arg,**options:asyncio.create_task(invoke(name,arg,**options)))
        monkeypatch.setattr(workflow,'wait_condition',wait_condition)
        monkeypatch.setattr(workflow,'info',lambda:Info())
        with pytest.raises(ValueError,match='invalid work'):
            await CodraxAnalysisWorkflow().run(dict(task_id='failed',request_revision=1))
        assert len(failed)==1
    asyncio.run(verify())


def test_cancel_signal_during_snapshot_is_not_lost(monkeypatch):
    async def verify():
        instance=CodraxAnalysisWorkflow();reads=[];finished=[]
        async def invoke(name,arg,**options):
            if name.endswith('.inspect'):
                reads.append(1)
                if len(reads)==1:instance.cancel({'revision':2})
                return dict(status='cancelled' if finished else 'running',cancel_requested=len(reads)>1,
                    result_ref=None,plan_sealed=True,remaining=1,dispatch_limit=1,
                    ready_units=('slow',),unit_timeout_seconds=30)
            if name.endswith('.finish_cancel'):finished.append(1);return {}
            await asyncio.Future()
        class Info:
            def is_continue_as_new_suggested(self):return False
        async def wait_condition(predicate):
            while not predicate():await asyncio.sleep(0)
        monkeypatch.setattr(workflow,'execute_activity',invoke)
        monkeypatch.setattr(workflow,'start_activity',lambda name,arg,**options:asyncio.create_task(invoke(name,arg,**options)))
        monkeypatch.setattr(workflow,'wait_condition',wait_condition)
        monkeypatch.setattr(workflow,'info',lambda:Info())
        result=await asyncio.wait_for(instance.run(dict(task_id='race',request_revision=1)),2)
        assert result['status']=='cancelled' and len(finished)==1
    asyncio.run(verify())


def test_continue_as_new_drains_active_handles_before_restarting(monkeypatch):
    class Continued(Exception):pass
    async def verify():
        release=asyncio.Event();completed=set();started=[];checks=[]
        async def invoke(name,arg,**options):
            if name.endswith('.inspect'):
                return dict(status='running',cancel_requested=False,result_ref=None,plan_sealed=True,
                    remaining=3-len(completed),dispatch_limit=2,
                    ready_units=tuple(str(n) for n in range(3) if str(n) not in completed),unit_timeout_seconds=30)
            started.append(arg)
            if arg=='0':await release.wait()
            completed.add(arg)
        class Info:
            def is_continue_as_new_suggested(self):
                checks.append(1)
                if len(checks)>1:release.set();return True
                return False
        def restart(request):
            assert started==['0','1'] and completed=={'0','1'}
            raise Continued()
        async def wait_condition(predicate):
            while not predicate():await asyncio.sleep(0)
        monkeypatch.setattr(workflow,'execute_activity',invoke)
        monkeypatch.setattr(workflow,'start_activity',lambda name,arg,**options:asyncio.create_task(invoke(name,arg,**options)))
        monkeypatch.setattr(workflow,'wait_condition',wait_condition)
        monkeypatch.setattr(workflow,'info',lambda:Info())
        monkeypatch.setattr(workflow,'continue_as_new',restart)
        with pytest.raises(Continued):await instance_run()
    async def instance_run():return await CodraxAnalysisWorkflow().run(dict(task_id='continue',request_revision=1))
    asyncio.run(verify())
