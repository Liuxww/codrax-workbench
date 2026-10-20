"""Freeze committed measurement metadata, not investigation policy or raw facts."""
from dataclasses import asdict
from io import BytesIO
from .case_results import CommittedCaseResults
from .contracts import content_digest,encode
from .repository import Conflict


class PopulationSnapshots:
    def __init__(self,repository,objects):self.repository=repository;self.objects=objects

    def freeze(self,task_id,request_revision):
        task,saved=self.repository.population_snapshot(task_id,request_revision)
        if saved is not None:
            from .source_materialization import read_descriptor
            value=read_descriptor(self.objects,saved,access_domain=task.request_ref.access_domain,max_bytes=8*1024*1024)
            if (saved.schema_version!='codrax-population-snapshot/1' or value.get('schema')!=saved.schema_version
                    or value.get('task_id')!=task_id or value.get('request_revision')!=request_revision
                    or value.get('request_ref')!=asdict(task.request_ref)):
                raise ValueError('frozen population identity differs from request')
            return saved
        task,results=self.repository.result_snapshot(task_id)
        if task.request_revision!=request_revision or task.cancel_revision is not None:
            raise Conflict('population request is no longer current')
        commits=[]
        for unit,commit in results:
            if unit.stage!='trace-analysis':continue
            if commit is None:raise Conflict('population requires all Trace commits')
            commits.append((unit.unit_id,commit.commit_id,commit.content_digest))
        if not commits:raise Conflict('population requires Trace measurements')
        parts=list(CommittedCaseResults(self.repository,self.objects).populations(task_id))
        if not parts or any(part['status']!='complete' for part in parts):
            raise Conflict('population is unmeasured or historical data was not recorded')
        from ..analysis.diagnostic_counters import reduce
        total=reduce([[part['population']['target_jank'] for part in parts]])[0]
        value=dict(schema='codrax-population-snapshot/1',task_id=task_id,request_revision=request_revision,
            request_ref=asdict(task.request_ref),source_digest=content_digest(commits),commits=commits,
            populations=parts,total_target_jank=total)
        raw=encode(value).encode()
        if len(raw)>8*1024*1024:raise ValueError('population snapshot exceeds 8 MiB')
        ref=self.objects.put(BytesIO(raw),schema_version=value['schema'],access_domain=task.request_ref.access_domain)
        return self.repository.save_population_snapshot(task_id,request_revision,commits,ref)
