"""Node business adapter to the existing native-backed analysis task facade."""
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import re
import sys

from .artifacts import LocalArtifactStore,_filesystem_path
from .contracts import ObjectRef,encode


def execute(unit,objects,engine_root,*,execution_workers,execution_namespace=None,assembly_ref=None,unit_descriptor_digest=None):
    if type(execution_workers) is not int or not 1<=execution_workers<=64:
        raise ValueError('invalid deployment execution worker grant')
    if unit['stage']=='result-assembly':
        from .result_assembly import assemble
        if assembly_ref is None:raise ValueError('result assembly needs committed input references')
        return assemble(unit,objects,engine_root,execution_namespace,ObjectRef(**assembly_ref),execution_workers,unit_descriptor_digest)
    if unit['stage'] not in ('engine-analysis','trace-analysis') or len(unit['input_refs'])!=1:
        raise ValueError('analysis child needs one frozen engine-task reference')
    ref=ObjectRef(**unit['input_refs'][0])
    if ref.schema_version in ('codrax-trace-unit/1','codrax-trace-unit/2','codrax-trace-unit/3') and unit['stage']=='trace-analysis':
        from .source_materialization import read_descriptor,materialize
        if not isinstance(execution_namespace,str) or not re.fullmatch(r'[a-f0-9]{24}',execution_namespace):
            raise ValueError('trace acquisition requires an executor-owned namespace')
        workspace=_filesystem_path(Path(engine_root).resolve()/'node-units'/execution_namespace)
        from .node_workspace import verify_workspace
        verify_workspace(workspace,unit,execution_namespace)
        # Separate grants never share mutable engine checkpoints or local inputs.
        descriptor=read_descriptor(objects,ref,access_domain=ref.access_domain)
        metadata_ref=None
        if ref.schema_version=='codrax-trace-unit/3':
            if set(descriptor)!={'configuration','inputs','metadata_ref'}:raise ValueError('trace unit requires prepared metadata reference')
            metadata_ref=ObjectRef(**descriptor.pop('metadata_ref'))
        source=materialize(objects,descriptor,workspace/'inputs',access_domain=ref.access_domain,
            require_bindings=ref.schema_version!='codrax-trace-unit/1')
        acquisition_metadata=None
        if metadata_ref is not None:
            from .prepared_inputs import acquire
            acquisition_metadata=acquire(objects,metadata_ref,source,workspace/'prepared',access_domain=ref.access_domain)
        from ..vnext import tasks
        result=tasks.submit_trace_task(workspace,'unit-'+execution_namespace,list(source.targets),
            baseline=list(source.baselines) or None,configuration=source.configuration,source_bindings=source.source_bindings,
            acquisition_metadata=acquisition_metadata)
        request=dict(run_id=result['run_id'],resume=False)
    elif ref.schema_version=='codrax-engine-task/1' and unit['stage']=='engine-analysis':
        request,workspace=_existing_request(objects,ref,engine_root)
    else:raise ValueError('unsupported engine request schema')
    from ..vnext import tasks
    result=tasks.execute_task(workspace,request['run_id'],resume=request['resume'],defer_retention=True,
        execution_workers=execution_workers)
    return _deliver_result(objects,ref,workspace,request,result,execution_workers)


def _existing_request(objects,ref,engine_root):
    objects.verify(ref)
    with objects.open(ref,access_domain=ref.access_domain) as stream:raw=stream.read(65537)
    if len(raw)>65536:raise ValueError('engine request descriptor exceeds 64 KiB')
    request=json.loads(raw)
    if set(request)!= {'workspace','run_id','resume'} or type(request['resume']) is not bool:
        raise ValueError('invalid engine request descriptor')
    relative=Path(request['workspace'])
    if relative.is_absolute() or '..' in relative.parts:raise ValueError('engine workspace must be a controlled relative path')
    root=Path(engine_root).resolve();workspace=(root/relative).resolve()
    workspace.relative_to(root)
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',request['run_id']):raise ValueError('invalid frozen run identity')
    return request,workspace


def _deliver_result(objects,ref,workspace,request,result,execution_workers):
    from ..vnext import tasks
    if result['status'] not in ('completed','partial'):raise RuntimeError('engine analysis did not complete')
    result=tasks.task_status(workspace,request['run_id'])
    return deliver_assets(objects,ref,workspace,request['run_id'],result['status'],result.get('artifacts',{}),execution_workers)


def deliver_assets(objects,ref,workspace,run_id,status,artifacts,execution_workers):
    members=[];analysis_path=None
    for name,value in sorted(artifacts.items()):
        if Path(value).is_symlink():raise ValueError('engine artifact is a link')
        path=_filesystem_path(value);path.relative_to(_filesystem_path(workspace))
        with path.open('rb') as stream:
            artifact=objects.put(stream,schema_version='codrax-engine-artifact/1',access_domain=ref.access_domain)
        members.append(dict(name=name,ref=asdict(artifact),visibility='internal' if name=='analysis.json' else 'report'))
        if name=='analysis.json':analysis_path=path
    if not members:raise ValueError('engine produced no result artifacts')
    case_receipts=[]
    if analysis_path is not None:
        from ..vnext.case_checkpoint import read_checkpoint_header
        directory=analysis_path.parent/'case-checkpoints'
        # A planned case execution is one engine batch. Do not reorder a
        # larger legacy multi-batch task by its hashed checkpoint filenames.
        paths=list(directory.glob('*.json'))
        if len(paths)==1:
            path=paths[0]
            from .source_materialization import validate_local_path
            validate_local_path(path)
            header=read_checkpoint_header(path)
            if header['schema']!='case-checkpoint/1':raise ValueError('unsupported derived case receipt')
            with path.open('rb') as stream:
                saved=objects.put(stream,schema_version='codrax-case-receipt/1',access_domain=ref.access_domain)
            case_receipts.append(dict(ref=asdict(saved),batch_id=header['batch_id'],fingerprint=header['fingerprint'],visibility='internal'))
    resolved=None
    if analysis_path is not None:
        with (analysis_path.parent/'import.json').open('r',encoding='utf8') as stream:configuration=json.load(stream)['config']
        raw=encode(configuration).encode()
        if len(raw)>65536:raise ValueError('resolved configuration exceeds descriptor limit')
        resolved=objects.put(BytesIO(raw),schema_version='codrax-resolved-configuration/1',access_domain=ref.access_domain)
    receipt=encode(dict(schema='codrax-engine-result-set/1',status=status,run_id=run_id,
        execution_workers=execution_workers,members=members,case_receipts=case_receipts,
        resolved_configuration=asdict(resolved) if resolved else None))
    if len(receipt.encode('utf8'))>65536:raise ValueError('result manifest exceeds 64 KiB')
    return objects.put(BytesIO(receipt.encode('utf8')),schema_version='codrax-engine-result-set/1',access_domain=ref.access_domain)


def main(argv=None):
    object_root,engine_root,descriptor,token=(sys.argv[1:] if argv is None else argv)
    gate=json.loads(sys.stdin.buffer.readline(4097))
    if gate!={'gate':token}:raise ValueError('executor launch gate rejected')
    raw=Path(descriptor).read_bytes()
    if len(raw)>65536:raise ValueError('work unit descriptor exceeds 64 KiB')
    envelope=json.loads(raw)
    if set(envelope) not in ({'unit','execution_workers'},{'unit','execution_workers','assembly_ref','unit_descriptor_digest'}):raise ValueError('invalid executor envelope')
    artifact=execute(envelope['unit'],LocalArtifactStore(object_root),engine_root,
        execution_workers=envelope['execution_workers'],execution_namespace=Path(descriptor).parent.name,
        assembly_ref=envelope.get('assembly_ref'),unit_descriptor_digest=envelope.get('unit_descriptor_digest'))
    from ..report_recovery import atomic_text
    atomic_text(Path(descriptor).parent/'completion.json',encode([asdict(artifact)]))


if __name__=='__main__':main()
