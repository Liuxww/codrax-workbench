"""Temporal transport; database commits decide success, Temporal advances work."""
from dataclasses import asdict


class TemporalWorkflowAdapter:
    def __init__(self,client,task_queue,*,reuse_policy,already_started_errors=(),
                 workflow_name='CodraxAnalysisWorkflow'):
        self.client=client;self.task_queue=task_queue;self.reuse_policy=reuse_policy
        self.already_started_errors=already_started_errors;self.workflow_name=workflow_name

    @classmethod
    async def connect(cls,address,task_queue,*,namespace='default'):
        from temporalio.client import Client
        from temporalio.common import WorkflowIDReusePolicy
        from temporalio.exceptions import WorkflowAlreadyStartedError
        client=await Client.connect(address,namespace=namespace)
        return cls(client,task_queue,reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            already_started_errors=(WorkflowAlreadyStartedError,))

    async def start(self,task):
        identity='codrax-'+task.task_id
        descriptor=dict(task_id=task.task_id,request_revision=task.request_revision,
                        request_ref=asdict(task.request_ref))
        try:
            await self.client.start_workflow(self.workflow_name,descriptor,id=identity,
                task_queue=self.task_queue,id_reuse_policy=self.reuse_policy)
        except self.already_started_errors:
            # Duplicate delivery reuses the database task and stable workflow ID.
            pass
        return identity

    async def signal_cancel(self,task,reason):
        handle=self.client.get_workflow_handle('codrax-'+task.task_id)
        await handle.signal('cancel',dict(revision=task.cancel_revision,reason=reason))
