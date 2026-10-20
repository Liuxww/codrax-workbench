"""Acquire dataset-prepared scopes and inode maps without rerunning adapters."""
import hashlib
from pathlib import Path

from .contracts import ObjectRef
from .source_materialization import read_descriptor,validate_local_path


CONTEXT_FIELDS={'data_directory','case_directory','capture_name','business_identity_required',
    'test_case_name','test_case_execution_id','prepared_source_id'}


def validate_prepared(metadata,bindings,*,access_domain):
    if not isinstance(metadata,dict) or set(metadata)!={'contexts','prepared_local_tools','maps'}:
        raise ValueError('invalid prepared inputs descriptor')
    if not bindings:raise ValueError('prepared inputs require registered source identities')
    by_id={row['source_id']:(path,row) for path,row in bindings.items()}
    contexts=metadata['contexts']
    if not isinstance(contexts,dict) or set(contexts)!=set(by_id):raise ValueError('prepared contexts must cover exact sources')
    projected={}
    for source_id,context in contexts.items():
        if (not isinstance(context,dict) or not set(context)<=CONTEXT_FIELDS
                or not isinstance(context.get('data_directory'),str) or not context['data_directory']):
            raise ValueError('invalid prepared source context')
        if 'business_identity_required' in context and type(context['business_identity_required']) is not bool:
            raise ValueError('business identity flag must be boolean')
        for key in set(context)-{'business_identity_required'}:
            if not isinstance(context[key],str) or not context[key]:raise ValueError('prepared identity fields must be strings')
        path,_=by_id[source_id]
        if context.get('case_directory'):
            from ..vnext.case_identity import from_trace_path
            identity=from_trace_path(str(context['case_directory']).replace('\\','/')+'/hitrace/input.sys')
            if context.get('business_identity_required') and not identity:
                raise ValueError('formal input lacks case execution identity')
            if identity and any(context.get(key,identity[key])!=identity[key] for key in ('test_case_name','test_case_execution_id')):
                raise ValueError('prepared case identity differs from its directory')
        # Empty lists explicitly prevent another scan of original directories.
        projected[path]=dict(context,prepared_source_id=context.get('prepared_source_id',source_id),operation_files=[],io_map_files=[])
    prepared=metadata['prepared_local_tools']
    if not isinstance(prepared,dict) or set(prepared)!={'scopes','coverage'}:
        raise ValueError('invalid prepared scope catalog')
    allowed={(row['side'],contexts[row['source_id']]['data_directory']) for row in bindings.values()}
    if not isinstance(prepared['coverage'],list) or not isinstance(prepared['scopes'],list):raise ValueError('scope catalog must contain arrays')
    coverage=set()
    for row in prepared['coverage']:
        if not isinstance(row,dict) or set(row)-{'side','data_directory','status'}:raise ValueError('invalid prepared coverage')
        key=(row.get('side'),row.get('data_directory'))
        if key not in allowed or row.get('status','succeeded')!='succeeded':raise ValueError('prepared scope coverage is not successful')
        coverage.add(key)
    if coverage!=allowed:raise ValueError('prepared scope coverage is incomplete')
    from ..vnext.local_tools import _scope_rows
    aliases={(binding['side'],projected[path]['data_directory'],projected[path]['prepared_source_id'])
        for path,binding in bindings.items()}
    for row in prepared['scopes']:
        if not isinstance(row,dict) or (row.get('side'),row.get('data_directory')) not in allowed:
            raise ValueError('scope outside selected input directories')
        if row.get('source_id') and (row['side'],row['data_directory'],row['source_id']) not in aliases:
            raise ValueError('scope source identity differs from prepared source')
        # Validate through the existing adapter contract, without renaming or
        # renumbering the prepared operations returned to the engine.
        _scope_rows([dict(row,execution_id=row.get('test_case_execution_id'))],row)
    maps=metadata['maps']
    if not isinstance(maps,list):raise ValueError('inode maps must be an array')
    assigned=set();validated=[]
    for row in maps:
        if not isinstance(row,dict) or set(row)!={'source_ids','ref'} or not isinstance(row['source_ids'],list) or not row['source_ids']:
            raise ValueError('invalid inode map reference')
        identities=row['source_ids']
        if any(identity not in by_id or identity in assigned for identity in identities) or len(set(identities))!=len(identities):
            raise ValueError('inode map source identity is ambiguous')
        assigned.update(identities);map_ref=ObjectRef(**row['ref'])
        if map_ref.schema_version!='codrax-inode-map/1' or map_ref.access_domain!=access_domain:
            raise PermissionError('inode map schema or access domain mismatch')
        validated.append((identities,map_ref))
    return projected,prepared,validated


def acquire(objects,ref,sources,root,*,access_domain):
    if ref.schema_version!='codrax-prepared-inputs/1' or ref.access_domain!=access_domain:
        raise PermissionError('prepared inputs schema or access domain mismatch')
    metadata=read_descriptor(objects,ref,access_domain=access_domain,max_bytes=1024*1024)
    projected,prepared,validated=validate_prepared(metadata,sources.source_bindings,access_domain=access_domain)
    by_id={row['source_id']:(path,row) for path,row in sources.source_bindings.items()}
    root=Path(root)
    validate_local_path(root)
    root.mkdir(parents=True,exist_ok=False)
    for index,(identities,map_ref) in enumerate(validated):
        path=root/('inode-%d.json'%index);digest=hashlib.sha256()
        with objects.open(map_ref,access_domain=access_domain) as source,path.open('xb') as output:
            for block in iter(lambda:source.read(1024*1024),b''):digest.update(block);output.write(block)
        if digest.hexdigest()!=map_ref.checksum:raise ValueError('inode map checksum mismatch')
        for identity in identities:
            projected[by_id[identity][0]].update(io_map_file=str(path.resolve()),io_map_prepared=True)
    return dict(source_contexts=projected,prepared_local_tools=prepared)
