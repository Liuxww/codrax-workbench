"""Opt-in real Temporal RPC verification; never starts a server in normal tests."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
import os
from threading import Event

import pytest

pytest.importorskip('temporalio')
if os.environ.get('PERFSAGE_TEMPORAL_INTEGRATION')!='1':
    pytest.skip('requires explicit local Temporal integration opt-in',allow_module_level=True)

from temporalio.testing import WorkflowEnvironment
from temporalio.client import Client
from temporalio.runtime import Runtime,TelemetryConfig
from temporalio.worker import Worker,Replayer
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,StopReceipt,WorkUnit
from perfsage.runtime.coordinator import ExecutionCoordinator
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.runtime.temporal import TemporalWorkflowAdapter
from perfsage.runtime.temporal_activities import RuntimeActivities
from perfsage.runtime.temporal_workflow import CodraxAnalysisWorkflow
from perfsage.runtime.workflow import PublicationService,WorkerActivity


def test_real_workflow_two_workers_commit_then_reuse(tmp_path):
    async def verify():
        objects=LocalArtifactStore(tmp_path/'objects')
        request=objects.put(BytesIO(b'input'),schema_version='request/1',access_domain='project')
        repository=DurableTaskRepository(SQLiteDatabase(tmp_path/'state.sqlite')).initialize()
        task=repository.create_idempotent('server',request)
        units=tuple(WorkUnit(task.task_id,1,str(i),'plan/1','analyze',(request,),semantic_ordinal=i) for i in range(6))
        publication=PublicationService(repository,objects);coordinator=ExecutionCoordinator(repository,publication)
        coordinator.register_plan(task,units);repository.configure_quota('*',ResourceDemand(2,0,0))
        executions=[];slow_started=Event();slow_stopped=Event();refilled=Event()
        class Executor:
            def execute(self,unit,lease):
                executions.append(unit.unit_id)
                if unit.semantic_key=='0':
                    if not refilled.wait(15):raise RuntimeError('slow unit prevented continuous refill')
                elif unit.semantic_key=='2':refilled.set()
                if unit.semantic_key=='cancel-in-flight':
                    slow_started.set()
                    if not slow_stopped.wait(30):raise RuntimeError('fixture stop was not observed')
                return (objects.put(BytesIO(unit.unit_id.encode()),schema_version='result/1',access_domain='project'),)
            def cancel(self,lease):
                slow_stopped.set()
                return StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True)
        executor=Executor();bindings=[]
        for node in ('node-a','node-b'):
            repository.register_node(node,ResourceDemand(2,0,0))
            worker=WorkerActivity(repository,executor,node,lambda _:ResourceDemand(),access_domains=('project',),publication=publication,ttl=3)
            bindings.append(RuntimeActivities(repository,coordinator,worker,workers=2,unit_timeout_seconds=120))
        (tmp_path/'server').mkdir()
        async with await WorkflowEnvironment.start_local(ip='127.0.0.1',ui=False,
                download_dest_dir=str(tmp_path/'server'),
                dev_server_existing_path=os.environ.get('PERFSAGE_TEMPORAL_BINARY')) as environment:
            second_client=await Client.connect(environment.client.service_client.config.target_host,
                runtime=Runtime(telemetry=TelemetryConfig()))
            with ThreadPoolExecutor(max_workers=6) as pool:
                async with Worker(environment.client,task_queue='codrax-test',workflows=[CodraxAnalysisWorkflow],
                        activities=bindings[0].registered(),activity_executor=pool,max_concurrent_activities=2), \
                    Worker(second_client,task_queue='codrax-test',activities=bindings[1].registered(),
                        activity_executor=pool,max_concurrent_activities=2):
                    transport=TemporalWorkflowAdapter(environment.client,'codrax-test',
                        reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                        already_started_errors=(WorkflowAlreadyStartedError,))
                    workflow_id=await transport.start(task)
                    assert await transport.start(task)==workflow_id
                    result=await asyncio.wait_for(environment.client.get_workflow_handle(workflow_id).result(),60)
                    assert result['status']=='completed' and repository.load(task.task_id).status=='completed'
                    assert len(executions)==len(set(executions))==6
                    assert refilled.is_set()
                    assert len(repository.committed_units(task.task_id))==6
                    await Replayer(workflows=[CodraxAnalysisWorkflow]).replay_workflow(
                        await environment.client.get_workflow_handle(workflow_id).fetch_history())
                    slow_stopped.clear()
                    cancelled_task=repository.create_idempotent('cancel-in-flight',request)
                    cancelled_unit=WorkUnit(cancelled_task.task_id,1,'cancel-in-flight','plan/1','analyze',(request,))
                    coordinator.register_plan(cancelled_task,(cancelled_unit,))
                    cancelled_workflow=await transport.start(cancelled_task)
                    async def wait_started():
                        while not slow_started.is_set():await asyncio.sleep(.05)
                    await asyncio.wait_for(wait_started(),10)
                    cancelled_task=repository.request_cancel(cancelled_task.task_id,repository.load(cancelled_task.task_id).revision)
                    await transport.signal_cancel(cancelled_task,'test cancellation')
                    cancelled_result=await asyncio.wait_for(environment.client.get_workflow_handle(cancelled_workflow).result(),30)
                    assert cancelled_result['status']=='cancelled'
                    assert slow_stopped.is_set() and repository.load_unit_commit(cancelled_unit.unit_id) is None
                    await Replayer(workflows=[CodraxAnalysisWorkflow]).replay_workflow(
                        await environment.client.get_workflow_handle(cancelled_workflow).fetch_history())
    asyncio.run(verify())
