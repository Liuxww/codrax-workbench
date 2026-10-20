"""Acquire one selected source and its committed preanalysis, never rescan inputs."""
from dataclasses import asdict

from .contracts import ObjectRef
from .investigation_consumption import InvestigationConsumption
from .node_workspace import NodeWorkspaceStore
from .source_materialization import materialize,read_descriptor


class DeepeningSource:
    def __init__(self,repository,objects,plan_ref,engine_root):
        self.repository=repository;self.objects=objects
        self.consumer=InvestigationConsumption(repository,objects,plan_ref)
        self.workspaces=NodeWorkspaceStore(engine_root)

    def prepare(self,selection,lease):
        identity=selection['observation_id']
        part,row=self.consumer.selected[identity]
        if row['source_id']!=selection['source_id'] or part['candidate_ref']!=selection['candidate_ref']:
            raise PermissionError('source request differs from frozen selection')
        # Parent inputs and analytical output are already bound to a committed unit.
        parent=self.repository.load_unit(part['unit_id'])
        commit=self.repository.load_unit_commit(parent.unit_id)
        if commit is None or len(commit.artifacts)!=1:raise ValueError('source parent is not committed')
        domain=self.consumer.plan_ref.access_domain
        request=read_descriptor(self.objects,parent.input_refs[0],access_domain=domain)
        sources=[source for source in request['inputs'] if source['source_id']==row['source_id'] and source['side']=='target']
        if len(sources)!=1:raise ValueError('selected source is not a unique parent target')
        source=sources[0];ref=ObjectRef(**source['ref'])
        if ref.checksum!=self.consumer.sources[row['source_id']]:raise PermissionError('source differs from measured bytes')
        manifest=read_descriptor(self.objects,commit.artifacts[0],access_domain=domain)
        members=[member for member in manifest['members'] if member['name']=='analysis.json' and member['visibility']=='internal']
        if len(members)!=1:raise ValueError('committed preanalysis is unavailable')
        analysis=ObjectRef(**members[0]['ref'])
        if analysis.schema_version!='codrax-engine-artifact/1' or analysis.access_domain!=domain:
            raise PermissionError('invalid committed preanalysis reference')
        from ..vnext.result_store import ResultReader
        # The publishing commit already verified the full immutable artifact.
        # Select one indexed finding rather than hydrate/hash the entire result again.
        reader=ResultReader(self.objects.local_read_path(analysis,access_domain=domain))
        findings=list(reader.iter_findings((identity,)))
        if len(findings)!=1 or findings[0].get('source_id')!=row['source_id'] or findings[0].get('side')!='target':
            raise ValueError('selected preanalysis is missing or belongs to another source')
        unit=self.repository.load_unit(lease.unit_id)
        # Recheck the consumption authority before creating grant-owned bytes.
        self.repository.investigation_result(lease,self.consumer.plan_ref,identity)
        workspace=self.workspaces.reserve(unit,lease)
        owned=materialize(self.objects,dict(configuration={},inputs=[source]),workspace/'inputs',
            access_domain=domain,require_bindings=True)
        from ..vnext.codrax_runner import _request
        value=_request(findings[0],dict(path=owned.targets[0],sha256=ref.checksum))
        from ..report_recovery import atomic_text
        from .contracts import encode
        atomic_text(workspace/'frame-request.json',encode(value))
        return ref

    def request(self,lease):
        from .node_workspace import namespace,verify_workspace
        import json
        unit=self.repository.load_unit(lease.unit_id)
        workspace=self.workspaces.root/namespace(lease.grant_ref)
        verify_workspace(workspace,asdict(unit),namespace(lease.grant_ref))
        with (workspace/'frame-request.json').open('r',encoding='utf8') as stream:return json.load(stream)

    def release_storage(self,lease):
        # Caller must first prove its whole owned process tree has stopped.
        from .node_workspace import namespace
        key=namespace(lease.grant_ref)
        if not (self.workspaces.records/(key+'.json')).exists() and not (self.workspaces.root/key).exists():return True
        return self.workspaces.release(lease)
