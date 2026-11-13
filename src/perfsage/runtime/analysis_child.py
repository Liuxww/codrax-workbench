"""Node business adapter to the existing native-backed analysis task facade."""
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import re
import sys

from .artifacts import LocalArtifactStore,_filesystem_path
from .contracts import ObjectRef,encode


def _export_model_projections(item,payload,saved,entry,objects,domain):
    for name,key,schema in (('model_population','population','codrax-native-population/1'),
                           ('candidate_facts','candidates','codrax-native-candidates/1')):
        projection=payload.get(name)
        if projection is None:continue
        if name=='model_population':
            from ..vnext.case_population import validate
        else:
            from ..vnext.codrax_runner import validate_candidate_facts as validate
        projection=validate(projection)
        record=dict(receipt_ref=asdict(saved),batch_id=entry['unit_identity'],
            fingerprint=entry['analysis_fingerprint'],**{key:projection})
        raw_projection=encode(record).encode('utf-8')
        limit=1024*1024 if key=='population' else 8*1024*1024
        if len(raw_projection)>limit:raise ValueError('native model projection exceeds descriptor limit')
        sidecar=objects.put(BytesIO(raw_projection),schema_version=schema,access_domain=domain)
        item['population_ref' if key=='population' else 'candidates_ref']=asdict(sidecar)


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
        execution_workers=execution_workers,capture_case_receipt=unit['stage']=='trace-analysis')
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
        order=analysis_path.parent/'case-receipts.json'
        paths=list(directory.glob('*.json'))
        entries=None
        if order.is_file():
            from .source_materialization import validate_local_path
            validate_local_path(order)
            with order.open('rb') as stream:raw=stream.read(8*1024*1024+1)
            if len(raw)>8*1024*1024:raise ValueError('receipt order exceeds bounded size')
            index=json.loads(raw)
            if index.get('schema')=='native-analysis-unit-order/1':
                if set(index)!={'schema','analysis_fingerprint','implementation','receipts'}:
                    raise ValueError('invalid native receipt order fields')
                if not isinstance(index['receipts'],list) or not 1<=len(index['receipts'])<=4096:
                    raise ValueError('invalid native receipt population')
                seen=set()
                completed_databases={}
                for entry in index['receipts']:
                    if isinstance(entry,dict) and entry.get('schema')=='completed-frame-result-reference/1':
                        if entry.get('analysis_fingerprint')!=index['analysis_fingerprint'] or entry.get('implementation')!=index['implementation']:
                            raise ValueError('completed result differs from frozen order')
                        path=_filesystem_path(entry['path'])
                        from ..vnext.completed_frames import database_path
                        expected=database_path(analysis_path.parent,entry)
                        if path.resolve() not in (expected.resolve(),
                                (analysis_path.parent/'completed-frames.sqlite').resolve()):
                            raise ValueError('completed frame database outside result workspace')
                        validate_local_path(path)
                        if entry['unit_identity'] in seen:raise ValueError('duplicate completed result')
                        seen.add(entry['unit_identity'])
                        saved=completed_databases.get(str(path))
                        if saved is None:
                            with path.open('rb') as stream:
                                saved=objects.put(stream,schema_version='codrax-completed-frames/1',access_domain=ref.access_domain)
                            completed_databases[str(path)]=saved
                        metadata={k:v for k,v in entry.items() if k!='path'}
                        metadata.update(sha256=saved.checksum,bytes=path.stat().st_size)
                        item=dict(ref=asdict(saved),batch_id=entry['unit_identity'],
                            fingerprint=entry['analysis_fingerprint'],visibility='internal',native_reference=metadata)
                        case_receipts.append(item)
                        continue
                    if (not isinstance(entry,dict) or entry.get('schema')!='native-analysis-unit-reference/1' or
                            entry.get('analysis_fingerprint')!=index['analysis_fingerprint'] or
                            entry.get('implementation')!=index['implementation']):
                        raise ValueError('native receipt differs from frozen order')
                    path=_filesystem_path(entry['path'])
                    from perfsage.runtime_storage import artifact_directory
                    path.relative_to(artifact_directory(analysis_path.parent,'native-unit-checkpoints'))
                    validate_local_path(path)
                    if entry['unit_identity'] in seen:raise ValueError('duplicate native unit receipt')
                    seen.add(entry['unit_identity'])
                    if path.stat().st_size!=entry['bytes']:raise ValueError('native receipt size differs')
                    with path.open('rb') as stream:
                        saved=objects.put(stream,schema_version='codrax-native-unit-outcome/1',access_domain=ref.access_domain)
                    if saved.checksum!=entry['sha256']:raise ValueError('native receipt checksum differs')
                    metadata={key:value for key,value in entry.items() if key!='path'}
                    item=dict(ref=asdict(saved),batch_id=entry['unit_identity'],
                        fingerprint=entry['analysis_fingerprint'],visibility='internal',native_reference=metadata)
                    # Model scheduling consumes native-provided summaries.
                    # Extract only the derived receipt, never re-query Trace
                    # facts or infer candidates from published root labels.
                    from ..vnext.result_store import ResultReader
                    parent_path=objects.local_read_path(saved,access_domain=ref.access_domain)
                    header=ResultReader(parent_path).read(('receipt',)).get('receipt') or {}
                    if not isinstance(header,dict):
                        raise ValueError('native projection parent receipt is not an object')
                    if header:
                        if (header.get('unit_identity')!=entry['unit_identity'] or
                                header.get('analysis_fingerprint')!=entry['analysis_fingerprint'] or
                                header.get('source_identities')!=entry['source_identities']):
                            raise ValueError('native projection parent identity differs')
                        payload=header.get('payload') or {}
                        if not isinstance(payload,dict):
                            raise ValueError('native projection parent payload is not an object')
                        _export_model_projections(item,payload,saved,entry,objects,ref.access_domain)
                    case_receipts.append(item)
                # Native outcomes carry their own result/continuation receipt;
                # never reinterpret them as the legacy case-checkpoint codec.
                paths=[];entries=None
            else:
                entries=index.get('receipts')
            if index.get('schema') not in ('case-receipt-order/1','native-analysis-unit-order/1'):
                raise ValueError('invalid engine receipt order')
            if index.get('schema')=='case-receipt-order/1' and set(index)!={'schema','fingerprint','receipts'}:
                raise ValueError('invalid engine receipt order')
            if entries is not None and (not isinstance(entries,list) or not 1<=len(entries)<=4096):raise ValueError('invalid receipt population')
            names=[]
            for entry in entries or []:
                if (not isinstance(entry,dict) or set(entry)!={'filename','batch_id'} or not isinstance(entry['filename'],str)
                        or not re.fullmatch(r'[A-Za-z0-9_-]+\.json',entry['filename'])):
                    raise ValueError('unsafe receipt filename')
                names.append(entry['filename'])
            if len(set(names))!=len(names):raise ValueError('duplicate receipt in engine order')
            if entries is not None:paths=[directory/name for name in names]
        elif len(paths)!=1:paths=[] # Historical tasks have no authoritative multi-shard order.
        for ordinal,path in enumerate(paths):
            from .source_materialization import validate_local_path
            validate_local_path(path)
            header=read_checkpoint_header(path)
            if header['schema']!='case-checkpoint/1':raise ValueError('unsupported derived case receipt')
            if entries is not None and (header['fingerprint']!=index['fingerprint'] or header['batch_id']!=entries[ordinal]['batch_id']):
                raise ValueError('receipt differs from engine order')
            with path.open('rb') as stream:
                saved=objects.put(stream,schema_version='codrax-case-receipt/1',access_domain=ref.access_domain)
            entry=dict(ref=asdict(saved),batch_id=header['batch_id'],fingerprint=header['fingerprint'],visibility='internal')
            if header.get('model_population') is not None:
                record=dict(receipt_ref=asdict(saved),batch_id=header['batch_id'],fingerprint=header['fingerprint'],
                    population=header['model_population'])
                population=objects.put(BytesIO(encode(record).encode()),schema_version='codrax-case-population/1',access_domain=ref.access_domain)
                entry['population_ref']=asdict(population)
            if header.get('candidate_facts') is not None:
                record=dict(receipt_ref=asdict(saved),batch_id=header['batch_id'],fingerprint=header['fingerprint'],
                    candidates=header['candidate_facts'])
                raw=encode(record).encode()
                if len(raw)>8*1024*1024:raise ValueError('candidate facts exceed bounded size')
                candidates=objects.put(BytesIO(raw),schema_version='codrax-case-candidates/1',access_domain=ref.access_domain)
                entry['candidates_ref']=asdict(candidates)
            case_receipts.append(entry)
    resolved=None
    if analysis_path is not None:
        with (analysis_path.parent/'import.json').open('r',encoding='utf8') as stream:configuration=json.load(stream)['config']
        raw=encode(configuration).encode()
        if len(raw)>65536:raise ValueError('resolved configuration exceeds descriptor limit')
        resolved=objects.put(BytesIO(raw),schema_version='codrax-resolved-configuration/1',access_domain=ref.access_domain)
    value=dict(schema='codrax-engine-result-set/1',status=status,run_id=run_id,
        execution_workers=execution_workers,members=members,case_receipts=case_receipts,
        resolved_configuration=asdict(resolved) if resolved else None)
    if len(case_receipts)>1:
        raw=encode(case_receipts).encode()
        if len(raw)>8*1024*1024:raise ValueError('receipt index exceeds bounded size')
        index_ref=objects.put(BytesIO(raw),schema_version='codrax-case-receipt-index/1',access_domain=ref.access_domain)
        value.update(case_receipts=[],case_receipts_ref=asdict(index_ref))
    receipt=encode(value)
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
