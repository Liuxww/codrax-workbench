"""Independent deepening DAG admission and exact frozen-observation dispatch."""
from dataclasses import asdict
from io import BytesIO

from .contracts import ObjectRef,WorkUnit,content_digest,encode
from .coordinator import ExecutionCoordinator
from .investigation_consumption import InvestigationConsumption
from .source_materialization import read_descriptor


class DeepeningTasks:
    def __init__(self,repository,objects):
        self.repository=repository;self.objects=objects

    def register(self,plan_ref,profile_ref):
        consumer=InvestigationConsumption(self.repository,self.objects,plan_ref)
        if profile_ref.schema_version!='codrax-model-profile/1' or profile_ref.access_domain!=plan_ref.access_domain:
            raise PermissionError('model profile schema or domain differs')
        # Profiles are server-authorized immutable capabilities, never user commands.
        read_descriptor(self.objects,profile_ref,access_domain=plan_ref.access_domain)
        if not consumer.selected:raise ValueError('frozen plan has no reserved observations')
        request=dict(plan_ref=asdict(plan_ref),model_profile_ref=asdict(profile_ref))
        ref=self.objects.put(BytesIO(encode(request).encode()),schema_version='codrax-deepening-task/1',
            access_domain=plan_ref.access_domain)
        task=self.repository.create_idempotent('deepening-'+content_digest(request),ref)
        units=[]
        for ordinal,(identity,(part,row)) in enumerate(consumer.selected.items()):
            value=dict(plan_ref=asdict(plan_ref),model_profile_ref=asdict(profile_ref),
                candidate_ref=part['candidate_ref'],observation_id=identity,source_id=row['source_id'])
            raw=encode(value).encode()
            if len(raw)>65536:raise ValueError('deepening descriptor exceeds 64 KiB')
            descriptor=self.objects.put(BytesIO(raw),schema_version='codrax-deepening-unit/1',access_domain=ref.access_domain)
            units.append(WorkUnit(task.task_id,task.request_revision,'observation-'+content_digest(identity),
                'frozen-deepening/1','frame-deepening',(descriptor,),semantic_ordinal=ordinal,budget_slice_ref=plan_ref))
        ExecutionCoordinator(self.repository,None).register_plan(task,units)
        return task,tuple(units)

    def execute(self,unit,lease,prepare,invoke):
        if unit.stage!='frame-deepening' or unit.unit_id!=lease.unit_id or len(unit.input_refs)!=1:
            raise PermissionError('not a deepening execution unit')
        registered=self.repository.load_unit(unit.unit_id)
        if registered!=unit:raise PermissionError('deepening unit differs from registered plan')
        ref=unit.input_refs[0]
        if ref.schema_version!='codrax-deepening-unit/1':raise ValueError('invalid deepening unit schema')
        value=read_descriptor(self.objects,ref,access_domain=ref.access_domain)
        if set(value)!={'plan_ref','model_profile_ref','candidate_ref','observation_id','source_id'}:
            raise ValueError('invalid deepening descriptor')
        plan=ObjectRef(**value['plan_ref'])
        if plan!=unit.budget_slice_ref:raise PermissionError('unit budget differs from frozen plan')
        task=self.repository.load(unit.task_id)
        request=read_descriptor(self.objects,task.request_ref,access_domain=ref.access_domain)
        if request!=dict(plan_ref=value['plan_ref'],model_profile_ref=value['model_profile_ref']):
            raise PermissionError('execution profile differs from independent request')
        consumer=InvestigationConsumption(self.repository,self.objects,plan)
        part,row=consumer.selected.get(value['observation_id'],(None,None))
        if part is None or row['source_id']!=value['source_id'] or part['candidate_ref']!=value['candidate_ref']:
            raise PermissionError('unit observation differs from frozen selection')
        return consumer.execute(lease,value['observation_id'],prepare,invoke,profile=ObjectRef(**value['model_profile_ref']))
