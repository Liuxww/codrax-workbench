"""Immutable prefix reservations; source validation and model execution are separate."""
from dataclasses import asdict
from io import BytesIO
from .contracts import content_digest,encode
from .case_results import CommittedCaseResults
from .population_snapshot import PopulationSnapshots
from .source_materialization import read_descriptor
from .repository import Conflict


class InvestigationPlans:
    def __init__(self,repository,objects):self.repository=repository;self.objects=objects

    def freeze(self,task_id,request_revision,ratio):
        from ..vnext.codrax_runner import validate_config,CODRAX_ELIGIBILITY_VERSION
        ratio=float(validate_config(dict(enabled=False,max_delegation_ratio=ratio))['max_delegation_ratio'])
        policy=dict(version='ordered-prefix-reservation/1',ratio=ratio,eligibility_version=CODRAX_ELIGIBILITY_VERSION,
            readiness='requires_source_validation',replacement='none')
        digest=content_digest(policy)
        population=PopulationSnapshots(self.repository,self.objects).freeze(task_id,request_revision)
        cached=self.repository.investigation_plan(task_id,request_revision,digest)
        domain=population.access_domain
        if cached is not None:
            value=read_descriptor(self.objects,cached,access_domain=domain,max_bytes=8*1024*1024)
            if (value.get('schema')!='codrax-investigation-plan/1' or value.get('task_id')!=task_id
                    or value.get('request_revision')!=request_revision or value.get('policy')!=policy
                    or value.get('population_ref')!=asdict(population)):
                raise ValueError('frozen investigation identity differs')
            return cached
        measured=read_descriptor(self.objects,population,access_domain=domain,max_bytes=8*1024*1024)
        from .contracts import ObjectRef
        request=read_descriptor(self.objects,ObjectRef(**measured['request_ref']),access_domain=domain)
        configuration=request.get('configuration',{})
        if any((configuration.get(name) or {}).get('enabled') for name in ('codrax','llm')):
            raise Conflict('selection requires a deterministic pass without prior model delegation')
        if ratio!=(configuration.get('codrax') or {}).get('max_delegation_ratio',.1):
            raise Conflict('selection ratio differs from the frozen request')
        from ..analysis.diagnostic_counters import reduce,delegation_quota,delegation_order
        from ..vnext.delegation_history import DelegationHistory
        history=DelegationHistory();parts=[];rules=None;position=0
        for part in CommittedCaseResults(self.repository,self.objects).candidates(task_id):
            if part['status']!='complete':raise Conflict('candidate facts are unavailable; cannot freeze selection')
            facts=part['candidates']
            candidate_ref=ObjectRef(**part['candidate_ref'])
            if candidate_ref.schema_version!='codrax-case-candidates/1' or candidate_ref.access_domain!=domain:
                raise PermissionError('candidate selection domain or schema differs')
            if facts['policy_version']!=CODRAX_ELIGIBILITY_VERSION:raise Conflict('candidate policy version differs')
            if rules is None:rules=facts['policy']
            elif rules!=facts['policy']:raise Conflict('candidate policies differ between cases')
            if position>=len(measured['populations']):raise Conflict('candidate population differs')
            measure=measured['populations'][position];position+=1
            if (part['unit_id'],part['batch_id'])!=(measure['unit_id'],measure['batch_id']):raise Conflict('candidate order differs from population')
            count=measure['population']['target_jank'];prior=history.snapshot()
            quota=delegation_quota(reduce([[prior['population'],count]])[0],ratio,prior['admitted'])
            eligible=delegation_order([row for row in facts['records'] if row['audit']['eligible']])
            selected=eligible[:quota]
            parts.append(dict(unit_id=part['unit_id'],batch_id=part['batch_id'],candidate_ref=asdict(candidate_ref),
                quota=quota,selected=[dict(observation_id=row['observation_id'],source_id=row['source_id']) for row in selected]))
            history.record(dict(total_target_jank=count,admitted=len(selected)))
        if position!=len(measured['populations']):raise Conflict('candidate facts omit measured cases')
        value=dict(schema='codrax-investigation-plan/1',task_id=task_id,request_revision=request_revision,
            population_ref=asdict(population),policy=policy,eligibility_policy=rules,
            parts=parts,reserved=history.snapshot()['admitted'])
        raw=encode(value).encode()
        if len(raw)>8*1024*1024:raise ValueError('investigation plan exceeds 8 MiB')
        ref=self.objects.put(BytesIO(raw),schema_version=value['schema'],access_domain=domain)
        selected=[(row['observation_id'],row['source_id']) for part in parts for row in part['selected']]
        return self.repository.save_investigation_plan(task_id,request_revision,population,digest,ref,selected=selected)
