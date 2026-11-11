"""At-most-once invocation gate; preparation/execution are trusted narrow ports."""
from .contracts import ObjectRef,content_digest
from .source_materialization import read_descriptor
from .repository import Conflict,StaleLease


class InvestigationUncertain(ValueError):pass


class InvestigationConsumption:
    def __init__(self,repository,objects,plan_ref):
        self.repository=repository;self.objects=objects;self.plan_ref=plan_ref
        if plan_ref.schema_version!='codrax-investigation-plan/1':raise ValueError('invalid consumption plan schema')
        self.plan=read_descriptor(objects,plan_ref,access_domain=plan_ref.access_domain,max_bytes=8*1024*1024)
        registered=repository.investigation_plan(self.plan['task_id'],self.plan['request_revision'],content_digest(self.plan['policy']))
        if registered!=plan_ref:raise PermissionError('consumption plan is not registered')
        self.selected={}
        for part in self.plan['parts']:
            for row in part['selected']:
                if row['observation_id'] in self.selected:raise ValueError('duplicate frozen observation')
                self.selected[row['observation_id']]=(part,row)
        population=read_descriptor(objects,ObjectRef(**self.plan['population_ref']),access_domain=plan_ref.access_domain,max_bytes=8*1024*1024)
        self.sources={identity:sha for part in population['populations'] for identity,sha in part['population']['target_sources']}

    def execute(self,lease,observation_id,prepare,invoke,*,profile=None):
        if observation_id not in self.selected:raise PermissionError('observation was not frozen')
        try:cached=self.repository.investigation_result(lease,self.plan_ref,observation_id)
        except StaleLease:raise
        except Conflict as exc:raise InvestigationUncertain(str(exc)) from exc
        if cached is not None:self.objects.verify(cached);return cached
        part,row=self.selected[observation_id]
        selection=dict(row,candidate_ref=part['candidate_ref'])
        source=prepare(selection,lease)
        if (not isinstance(source,ObjectRef) or source.schema_version not in ('codrax-trace-source/1','codrax-trace-source/2')
                or source.access_domain!=self.plan_ref.access_domain or source.checksum!=self.sources.get(row['source_id'])):
            raise PermissionError('prepared source differs from frozen observation')
        self.objects.verify(source) # Trace inputs require availability; result objects retain checksums.
        try:cached=self.repository.begin_investigation(lease,self.plan_ref,observation_id,row['source_id'],profile=profile)
        except StaleLease:raise
        except Conflict as exc:raise InvestigationUncertain(str(exc)) from exc
        if cached is not None:self.objects.verify(cached);return cached
        try:
            result=invoke(source,selection,lease)
            if (not isinstance(result,ObjectRef) or result.schema_version!='codrax-investigation-result/1'
                    or result.access_domain!=self.plan_ref.access_domain):raise ValueError('invalid investigation result reference')
            self.objects.verify(result)
            return self.repository.finish_investigation(lease,self.plan_ref,observation_id,result)
        except Exception as exc:
            # The tool may have executed even when its acknowledgement was lost.
            # Never release/reassign this reservation or silently execute twice.
            raise InvestigationUncertain('investigation may have executed; reconciliation required') from exc
