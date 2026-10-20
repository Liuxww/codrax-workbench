"""Owned model processes under the same durable worker and resource contracts."""
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
from threading import Event,Lock

from .contracts import StopReceipt,encode
from .deepening import DeepeningTasks
from .deepening_source import DeepeningSource
from .process_executor import ProcessWorkExecutor
from .repository import StaleLease


class DeepeningExecutor:
    def __init__(self,repository,objects,plan_ref,engine_root,python,owner_factory,*,timeout_seconds=1200):
        self.tasks=DeepeningTasks(repository,objects);self.objects=objects;self.python=str(python)
        self.sources=DeepeningSource(repository,objects,plan_ref,engine_root)
        self.guard=Lock();self.states={};self.timeout=timeout_seconds
        self.process=ProcessWorkExecutor(Path(engine_root)/'model-launches',owner_factory,self._command,
            timeout_seconds=timeout_seconds,release_storage=self.sources.release_storage)

    def _state(self,lease):
        with self.guard:return self.states.setdefault(lease.grant_ref,(Event(),Event(),Event()))

    def _command(self,unit,lease,descriptor,token):
        request=self.sources.request(lease)
        raw=encode(request).encode()
        if len(raw)>1024*1024:raise ValueError('frame request exceeds 1 MiB')
        frame=self.objects.put(BytesIO(raw),schema_version='codrax-frame-request/1',access_domain=unit.input_refs[0].access_domain)
        import json
        envelope=json.loads(Path(descriptor).read_text(encoding='utf8'));envelope['frame_request_ref']=asdict(frame)
        from ..report_recovery import atomic_text
        atomic_text(descriptor,encode(envelope))
        return [self.python,'-m','perfsage.runtime.deepening_child',str(self.objects.root),str(descriptor),token,str(self.timeout)]

    def execute(self,unit,lease):
        cancelled,done,prepared=self._state(lease)
        try:
            if cancelled.is_set():raise StaleLease('deepening cancelled before preparation')
            def invoke(source,selection,current):
                prepared.set()
                if cancelled.is_set():raise StaleLease('deepening cancelled after preparation')
                from .source_materialization import read_descriptor
                from .contracts import ObjectRef
                request=read_descriptor(self.objects,unit.input_refs[0],access_domain=unit.input_refs[0].access_domain)
                profile=ObjectRef(**request['model_profile_ref'])
                def record(outcome):
                    self.tasks.repository.record_model_outcome(current,unit.budget_slice_ref,selection['observation_id'],profile,outcome)
                try:refs=self.process.execute(unit,current)
                except TimeoutError:
                    record('long-timeout' if self.timeout>=1200 else 'failed');raise
                except StaleLease:raise
                except Exception:
                    record('failed');raise
                if len(refs)!=1:raise ValueError('deepening requires one result')
                outcome=read_descriptor(self.objects,refs[0],access_domain=profile.access_domain,max_bytes=8*1024*1024)
                record(('long-timeout' if outcome['timeout_seconds']>=1200 else 'failed') if outcome['status']=='timeout' else 'completed')
                return refs[0]
            return (self.tasks.execute(unit,lease,self.sources.prepare,invoke),)
        finally:prepared.set();done.set()

    def cancel(self,lease):
        cancelled,done,prepared=self._state(lease);cancelled.set()
        # A host IO preparation must also stop before its files/resources release.
        if not prepared.wait(10):return StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,False,False,False)
        self.process.cancel(lease)
        if not done.wait(10):return StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,False,False,False)
        return self.process.cancel(lease)
