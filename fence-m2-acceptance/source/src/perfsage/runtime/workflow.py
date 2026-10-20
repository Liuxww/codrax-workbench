"""Reliable delivery and worker execution over the database commit authority."""
from threading import Event,Thread
from contextvars import copy_context
import json
import uuid

from .repository import StaleLease
from .contracts import ObjectRef


class WorkNotReady(RuntimeError):pass


class OutboxDispatcher:
    def __init__(self,repository,workflow,*,event_sink=None):
        self.repository=repository;self.workflow=workflow;self.event_sink=event_sink

    async def deliver_pending(self,limit=100):
        delivered=0
        actions=None if self.event_sink is not None else ('start','cancel')
        for intent in self.repository.pending_intents(limit,actions=actions):
            task=self.repository.load(intent['task_id'])
            action=intent['action']
            if action=='start':await self.workflow.start(task)
            elif action=='cancel':await self.workflow.signal_cancel(task,'requested')
            elif self.event_sink is not None:await self.event_sink.publish(intent)
            else:continue
            # A lost acknowledgement repeats the same durable identity.
            self.repository.acknowledge_intent(intent['message_id']);delivered+=1
        return delivered


class WorkerActivity:
    """Retries reuse a committed unit; lost ownership stops the owned executor."""
    def __init__(self,repository,executor,node_id,demand_for,*,access_domains,publication,ttl=60,managed_sources=None):
        self.repository=repository;self.executor=executor;self.node_id=node_id
        self.demand_for=demand_for;self.access_domains=frozenset(access_domains);self.ttl=ttl
        self.publication=publication
        self.managed_sources=managed_sources
        if ttl<=0:raise ValueError('worker lease TTL must be positive')

    def execute(self,unit_id,*,monitor=None):
        if monitor is not None:monitor()
        unit=self.repository.load_unit(unit_id);task=self.repository.load(unit.task_id)
        if task.request_ref.access_domain not in self.access_domains:
            raise PermissionError('worker cannot read this access domain')
        committed=self.repository.load_unit_commit(unit_id)
        if committed is not None:return committed
        lease=self.repository.claim(unit_id,'worker-'+uuid.uuid4().hex,self.node_id,
            self.demand_for(unit),ttl=self.ttl)
        if lease is None:raise WorkNotReady('unit dependencies, resource grant or owner are not ready')
        stopped=Event();lost=Event()
        def renew():
            while not stopped.wait(min(5,self.ttl/3)):
                try:
                    if monitor is not None:monitor()
                    self.repository.renew(lease,ttl=self.ttl)
                except Exception:
                    lost.set()
                    try:self.executor.cancel(lease)
                    except Exception:self.repository.quarantine_node(self.node_id)
                    return
        context=copy_context()
        heartbeat=Thread(target=lambda:context.run(renew),name='unit-lease-'+unit_id[-8:],daemon=True)
        heartbeat.start()
        try:
            artifacts=self.executor.execute(unit,lease)
            if monitor is not None:monitor()
            if lost.is_set():raise StaleLease('worker lost lease while executing')
            return self.publication.commit(lease,unit.request_revision,artifacts)
        finally:
            stopped.set();heartbeat.join()
            # The executor owns native/tool children and resident caches. Only
            # its stop receipt can release the corresponding resource axes.
            try:
                receipt=self.executor.cancel(lease)
                self.repository.record_stop(lease,receipt)
            except Exception:
                self.repository.quarantine_node(self.node_id)
                raise
            if self.managed_sources is not None:
                try:self.managed_sources.collect()
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception('managed input collection deferred after %s',unit_id)


class PublicationService:
    def __init__(self,repository,artifact_store):
        self.repository=repository;self.artifact_store=artifact_store

    def commit(self,lease,request_revision,artifacts):
        # Object IO and verification precede the short ownership transaction.
        artifacts=tuple(artifacts)
        if not artifacts:raise ValueError('publication requires artifacts')
        for ref in artifacts:
            self.artifact_store.verify(ref)
            if ref.schema_version=='codrax-engine-result-set/1':self._verify_result_set(ref)
        return self.repository.commit_unit_if_current(lease,request_revision,artifacts)

    def _verify_result_set(self,ref):
        with self.artifact_store.open(ref,access_domain=ref.access_domain) as stream:raw=stream.read(65537)
        if len(raw)>65536:raise ValueError('result manifest exceeds 64 KiB')
        value=json.loads(raw)
        if value.get('schema')!='codrax-engine-result-set/1' or value.get('status') not in ('completed','partial'):
            raise ValueError('invalid engine result manifest')
        members=value.get('members')
        if not isinstance(members,list) or not 1<=len(members)<=3:raise ValueError('invalid result members')
        names=set()
        for member in members:
            name=member.get('name')
            if name not in ('report.html','analysis.json','result.json') or name in names:
                raise ValueError('invalid or duplicate result member')
            names.add(name)
            expected='internal' if name=='analysis.json' else 'report'
            if member.get('visibility')!=expected:raise ValueError('invalid result member visibility')
            child=ObjectRef(**member['ref'])
            if child.access_domain!=ref.access_domain or child.schema_version!='codrax-engine-artifact/1':
                raise PermissionError('invalid result member domain or schema')
            self.artifact_store.verify(child)
        if 'report.html' not in names or not names.intersection(('analysis.json','result.json')):
            raise ValueError('result manifest lacks report or analytical result')
        from .case_results import validate_case_receipts
        validate_case_receipts(self.artifact_store,value,ref.access_domain)
        if value.get('resolved_configuration') is not None:
            from .source_materialization import read_descriptor
            config=ObjectRef(**value['resolved_configuration'])
            if config.schema_version!='codrax-resolved-configuration/1':raise ValueError('invalid resolved configuration schema')
            if not isinstance(read_descriptor(self.artifact_store,config,access_domain=ref.access_domain),dict):
                raise ValueError('invalid resolved configuration object')

    def finalize_if_current(self,task_id,request_revision):
        return self.repository.finalize_if_current(task_id,request_revision)
