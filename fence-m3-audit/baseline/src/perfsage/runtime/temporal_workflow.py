"""Deterministic Temporal workflow; all IO and authority checks are activities."""
import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy


@workflow.defn(name='CodraxAnalysisWorkflow')
class CodraxAnalysisWorkflow:
    def __init__(self):
        self.cancel_notice=None

    @workflow.signal(name='cancel')
    def cancel(self,notice:dict):
        # This is a wake-up hint. The database cancel revision is authoritative.
        self.cancel_notice=notice

    @workflow.run
    async def run(self,request:dict) -> dict:
        task_id=request['task_id']
        handles={}
        failed=None
        metadata=dict(start_to_close_timeout=timedelta(seconds=30),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1),maximum_interval=timedelta(seconds=30)))
        while True:
            inspected_notice=self.cancel_notice
            snapshot=await workflow.execute_activity('codrax.runtime.inspect',task_id,**metadata)
            # Consume only completed activities, never wait for a whole page.
            completed=[identity for identity,handle in handles.items() if handle.done()]
            if completed:
                results=await asyncio.gather(*(handles.pop(identity) for identity in completed),return_exceptions=True)
                failed=failed or next((value for value in results if isinstance(value,BaseException)),None)
            if self.cancel_notice is inspected_notice:self.cancel_notice=None
            if snapshot['status'] in ('completed','cancelled','failed'):
                await self._stop(handles)
                return dict(task_id=task_id,status=snapshot['status'],result_ref=snapshot.get('result_ref'))
            if snapshot['cancel_requested']:
                await self._stop(handles)
                await workflow.execute_activity('codrax.runtime.finish_cancel',task_id,**metadata)
                continue
            if failed is not None:
                await self._stop(handles)
                # Cancellation may have won while stopping sibling activities.
                current=await workflow.execute_activity('codrax.runtime.inspect',task_id,**metadata)
                if current['cancel_requested']:continue
                await workflow.execute_activity('codrax.runtime.fail',
                    dict(task_id=task_id,request_revision=request['request_revision']),**metadata)
                raise failed
            if snapshot['plan_sealed'] and snapshot['remaining']==0:
                if handles:
                    await workflow.wait_condition(lambda:any(handle.done() for handle in handles.values()) or self.cancel_notice is not None)
                    continue
                await workflow.execute_activity('codrax.runtime.finalize',
                    dict(task_id=task_id,request_revision=request['request_revision']),**metadata)
                continue
            continuing=workflow.info().is_continue_as_new_suggested()
            if continuing and not handles:workflow.continue_as_new(request)
            if not continuing:
                for unit_id in snapshot['ready_units']:
                    if len(handles)>=snapshot['dispatch_limit']:break
                    if unit_id in handles:continue
                    handles[unit_id]=workflow.start_activity('codrax.runtime.execute',unit_id,
                    start_to_close_timeout=timedelta(seconds=snapshot['unit_timeout_seconds']),
                    heartbeat_timeout=timedelta(seconds=30),
                    cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
                    retry_policy=RetryPolicy(initial_interval=timedelta(seconds=1),
                        maximum_interval=timedelta(seconds=30),non_retryable_error_types=['InvalidWork']))
            if handles:
                await workflow.wait_condition(lambda:self.cancel_notice is not None
                    or any(handle.done() for handle in handles.values()))
            else:
                await workflow.sleep(timedelta(seconds=1))

    async def _stop(self,handles):
        for handle in handles.values():handle.cancel()
        if handles:await asyncio.gather(*handles.values(),return_exceptions=True)
        handles.clear()
