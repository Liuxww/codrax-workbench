"""SDK activities compose the durable worker; only small references cross RPC."""
from dataclasses import asdict
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from temporalio import activity
from temporalio.exceptions import ApplicationError,CancelledError

from .repository import Conflict
from .workflow import WorkNotReady


class RuntimeActivities:
    def __init__(self,repository,coordinator,worker,*,workers,unit_timeout_seconds):
        if type(workers) is not int or workers<1:raise ValueError('deployment workers must be positive')
        if type(unit_timeout_seconds) is not int or unit_timeout_seconds<1:
            raise ValueError('unit timeout must be positive')
        self.repository=repository;self.coordinator=coordinator;self.worker=worker
        self.workers=workers;self.unit_timeout_seconds=unit_timeout_seconds

    @activity.defn(name='codrax.runtime.inspect')
    def inspect(self,task_id:str) -> dict:
        return self.repository.execution_snapshot(task_id,self.workers,self.unit_timeout_seconds)

    @activity.defn(name='codrax.runtime.execute')
    def execute(self,unit_id:str) -> dict:
        def monitor():
            activity.heartbeat(dict(unit_id=unit_id))
            if activity.is_cancelled() or activity.is_worker_shutdown():
                raise CancelledError('activity stop requested')
        try:return asdict(self.worker.execute(unit_id,monitor=monitor))
        except WorkNotReady as exc:raise ApplicationError(str(exc),type='CapacityOrDependencyPending') from exc
        except (KeyError,ValueError,PermissionError) as exc:
            raise ApplicationError(str(exc),type='InvalidWork',non_retryable=True) from exc

    @activity.defn(name='codrax.runtime.finalize')
    def finalize(self,request:dict) -> dict:
        try:return asdict(self.coordinator.finalize(request['task_id'],request['request_revision']))
        except Conflict as exc:raise ApplicationError(str(exc),type='CommitPending') from exc

    @activity.defn(name='codrax.runtime.finish_cancel')
    def finish_cancel(self,task_id:str) -> dict:
        try:return asdict(self.repository.finish_cancel_if_stopped(task_id))
        except Conflict as exc:raise ApplicationError(str(exc),type='StopProofPending') from exc

    @activity.defn(name='codrax.runtime.fail')
    def fail(self,request:dict) -> dict:
        try:return asdict(self.repository.fail_if_stopped(request['task_id'],request['request_revision']))
        except Conflict as exc:raise ApplicationError(str(exc),type='StopProofPending') from exc

    def registered(self):
        return [self.inspect,self.execute,self.finalize,self.finish_cancel,self.fail]


async def run_worker(client,task_queue,activities):
    """Explicit composition, sharing the deployment worker allowance."""
    from temporalio.worker import Worker
    from .temporal_workflow import CodraxAnalysisWorkflow
    from .cluster_monitor import NodeHeartbeat
    with NodeHeartbeat(activities.repository,activities.worker.node_id), ThreadPoolExecutor(max_workers=activities.workers+1,thread_name_prefix='codrax-runtime') as pool:
        async with Worker(client,task_queue=task_queue,workflows=[CodraxAnalysisWorkflow],
            activities=activities.registered(),activity_executor=pool,
            max_concurrent_activities=activities.workers,
            graceful_shutdown_timeout=timedelta(seconds=30)):
            import asyncio
            await asyncio.Future()
