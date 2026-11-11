"""Dataset-owned auxiliary facts, independent of parser/analysis versions."""
import json
import os
import logging
from pathlib import Path
from .contracts import WorkbenchError, request_digest
from .input_progress import PreparationStage
from ..vnext.artifact_io import write_json

LOG=logging.getLogger(__name__)


def contexts(entries):
    """Resolve downloaded version auxiliaries through their frozen context key."""
    groups={}
    for row in entries:
        if row.get('context_key'):groups.setdefault(row['context_key'],[]).append(row)
    result={}
    for key,rows in groups.items():
        operations=[row['path'] for row in rows if row['kind']=='operations']
        maps=[row['path'] for row in rows if row['kind']=='io_map']
        if not operations and not maps:continue
        directory=os.path.commonpath([str(Path(path).parent) for path in (operations or maps)])
        if not operations:
            # Flat managed uploads are not a shared business scope. Separate
            # missing-catalog contexts so target/baseline inode maps never mix.
            directory=str(Path(directory)/('scope-'+request_digest(key)[:16]))
        context=dict(data_directory=directory,operation_files=operations,io_map_files=maps)
        if len(maps)==1:context['io_map_file']=maps[0]
        result[key]=context
    return result


def version_contexts(entries,groups,root):
    """Keep frozen version scopes even when neither auxiliary file exists."""
    from .storage import encode
    from .version_path_downloads import logical_path
    result=contexts(entries)
    for group in groups:
        for item in group['items']:
            if item['kind']!='trace':continue
            prefix=item.get('path_prefix','')
            key=encode([group['selection_id'],logical_path(prefix) if prefix else ''])
            result.setdefault(key,dict(data_directory=str(Path(root)/('scope-'+request_digest(key)[:16])),
                                       operation_files=[],io_map_files=[]))
    return result


def source_identities(request):
    """Key by selection group, never by analysis role: two groups may share an item id."""
    from .version_units import execution_identity
    return {(group['selection_id'],item['id']):execution_identity(item) for group in request.get('version_groups',[])
            for item in group['items'] if item['kind']=='trace'}


def qualify_sources(sources,identities):
    from ..vnext.case_identity import from_trace_path
    for source in sources:
        source['business_identity_required']=True
        identity=identities.get((source.get('selection_id'),source['source_id'])) or from_trace_path(source['path'],allow_parent=True)
        if identity:source.update(identity)


def _check_metadata_cancel(cancelled):
    if cancelled():raise WorkbenchError('cancelled',409)


def operation_execution_coverage(sources,scopes):
    """Describe adapter-list presence, never Trace clock/frame comparability.

    The catalog has already passed directory_scopes admission. Group repeated
    source records within an observed case/execution; other groups and unknown
    identities cannot fill a missing catalog. Work is linear in metadata size.
    """
    from ..vnext.case_identity import from_source
    directories={}
    def directory(value):
        if not value:return ''
        key=str(value)
        if key not in directories:directories[key]=os.path.normcase(str(Path(key).resolve()))
        return directories[key]
    catalog={}
    for row in scopes:
        if not row.get('operation_name'):continue
        key=(row.get('side'),directory(row.get('data_directory')),
             str(row.get('test_case_name') or '').strip(),
             str(row.get('test_case_execution_id') or row.get('execution_id') or '').strip())
        catalog.setdefault(key,set()).add(row.get('source_id'))
    known={};unknown=set()
    for source in sources:
        identity=from_source(source)
        root=directory(source.get('data_directory'))
        if not identity or not identity.get('test_case_name') or not identity.get('test_case_execution_id'):
            unknown.add((source.get('selection_id'),source.get('side'),root,source.get('source_id')))
            continue
        key=(source.get('selection_id'),source.get('side'),root,
             identity['test_case_name'],identity['test_case_execution_id'])
        known.setdefault(key,set()).add(source.get('source_id'))
    missing=[];covered=0
    for (selection,side,root,case,execution),identities in known.items():
        records=catalog.get((side,root,case,execution),set())
        if None in records or records.intersection(identities):covered+=1
        else:
            item=dict(side=side,test_case_name=case,test_case_execution_id=execution)
            if selection is not None:item['selection_id']=selection
            missing.append(item)
    status=('complete' if known and not missing and not unknown else
            'partial' if covered else 'unavailable' if known else 'unknown')
    return dict(status=status,known_case_executions=len(known),
                with_operation_catalog=covered,missing_case_executions=missing,
                unidentified_sources=len(unknown),frame_alignment='not_checked')


def _annotate_operation_coverage(metadata,sources):
    metadata=dict(metadata);scopes=metadata.get('scopes',[])
    coverage=operation_execution_coverage(sources,scopes)
    metadata['operation_execution_coverage']=coverage
    metadata['comparison_capabilities']=dict(metadata.get('comparison_capabilities') or {},
        formal_version_data=bool(sources) and coverage['unidentified_sources']==0,
        known_case_executions=coverage['known_case_executions'],
        operation_case_executions=coverage['with_operation_catalog'])
    refreshed={'operation_list_unavailable','operation_execution_coverage_incomplete','case_identity_unavailable'}
    warnings=[row for row in metadata.get('warnings',[]) if row.get('code') not in refreshed]
    if not scopes:warnings.append(dict(code='operation_list_unavailable',message='未获取有效操作列表，不生成操作级对比。'))
    elif coverage['missing_case_executions']:
        warnings.append(dict(code='operation_execution_coverage_incomplete',
            message='部分用例执行缺少适用操作列表，相关帧的操作归属无法确认；仍可继续帧级分析。',
            missing_case_executions=coverage['missing_case_executions']))
    if coverage['unidentified_sources']:
        warnings.append(dict(code='case_identity_unavailable',message='部分数据缺少用例_执行id目录身份，仅进行帧级分析，不按正式版本测试数据处理。'))
    metadata['warnings']=warnings
    return metadata


def _annotate_inode_coverage(metadata,sources):
    metadata=dict(metadata)
    mapped={row['data_directory'] for row in metadata.get('maps',[])}
    missing=sorted({(source['side'],source['data_directory']) for source in sources
                    if source['data_directory'] not in mapped})
    warnings=[row for row in metadata.get('warnings',[]) if row.get('code')!='inode_mapping_unavailable']
    if missing:
        warnings.append(dict(code='inode_mapping_unavailable',
            message='部分数据缺少 inode 映射，仍可继续分析；无法解析的文件保留原始 dev/inode 身份。',
            sources=[dict(side=side,data_directory=directory) for side,directory in missing]))
    metadata['warnings']=warnings
    return metadata


def prepare(store,dataset,request,manifest,cancelled,progress=None, *, workers=None):
    """No Trace reading: invoke existing auxiliary adapters before publication."""
    entries=manifest['entries']
    if not request.get('version_groups') and not any(row.get('root_id') for row in entries):
        with PreparationStage('auxiliary_preparation',dataset_id=dataset['id'],cache='not_applicable_local_upload'):pass
        return manifest
    from ..vnext.local_tools import collect,io_converter_config,directory_scopes
    from ..vnext.io_converter import _execute,_validate_directory_map,MAP_REQUEST_SCHEMA
    with store.db() as db:
        provider=db.execute("SELECT value FROM settings WHERE key='version-provider'").fetchone()
    settings=json.loads(provider[0]) if provider else {}
    tool_dir=str(Path(settings['script']).parent) if settings.get('transport')=='local' else None
    grouped=version_contexts(entries,request.get('version_groups',[]),
                             store.project_dir(dataset['project_id'])/'metadata'/dataset['id'])
    # version_completed keys are [selection_id, candidate id]: both are needed for the
    # source identity, which must not be the analysis role.
    completed={asset:json.loads(key) for key,asset in request.get('version_completed',{}).items()}
    aliases={asset:parts[1] for asset,parts in completed.items()}
    selections={asset:parts[0] for asset,parts in completed.items()}
    sources=[]
    for row in entries:
        if row['kind']!='trace':continue
        context=grouped.get(row.get('context_key'),row.get('prepared_context')) or dict(
            data_directory=str(Path(row['path']).parent),operation_files=[],io_map_files=[])
        sources.append(dict(source_id=aliases.get(row['asset_id'],row['asset_id']),selection_id=selections.get(row['asset_id']),side=row['side'],path=row['path'],**context))
    # Version metadata preparation has not downloaded raw Trace yet. Its
    # catalog paths only describe scope; collect never opens these files.
    if not sources and request.get('version_groups'):
        from .storage import encode
        from .version_path_downloads import logical_path
        for group in request['version_groups']:
            for item in group['items']:
                if item['kind']!='trace':continue
                prefix=item.get('path_prefix','')
                key=encode([group['selection_id'],logical_path(prefix) if prefix else ''])
                context=grouped.get(key)
                if context:sources.append(dict(source_id=item['id'],selection_id=group['selection_id'],side=group['side'],
                    path=item.get('file_path') or item['name'],**context))
    io_config=io_converter_config(tool_dir)
    identities=source_identities(request)
    from .version_units import capture_name
    capture_names={(group['selection_id'],item['id']):capture_name(item) for group in request.get('version_groups',[])
                   for item in group['items'] if item['kind']=='trace'}
    qualify_sources(sources,identities)
    # Retry must feed the original inode inputs to the adapter, never its
    # previous normalized result (which may have a different input schema).
    for source in sources:
        source.pop('io_map_prepared',None)
        if len(source.get('io_map_files',[]))==1:
            source['io_map_file']=source['io_map_files'][0]
        else:source.pop('io_map_file',None)
    scripts=Path(tool_dir) if tool_dir else Path(__file__).resolve().parents[3]/'local_tools'
    from ..vnext.importer import digest as file_digest
    tools={name:file_digest(scripts/name) if (scripts/name).is_file() else None
           for name in ('scope_catalog.py','io_file_map.py')}
    identity=request_digest(dict(auxiliary=[(row['asset_id'],row['sha256']) for row in entries
        if row['kind'] in ('operations','io_map')],
        contexts=sorted({(source['side'],source['data_directory'],source.get('test_case_name') or '',
                         source.get('test_case_execution_id') or '') for source in sources}),tools=tools))
    old=manifest.get('prepared_metadata')
    if old and old.get('identity')==identity:
        # Validate derived map presence; missing artifacts are regenerated.
        if all(Path(path).is_file() and file_digest(path)==digest
               for path,digest in {(row['path'],row.get('sha256')) for row in old.get('maps',[])}):
                with PreparationStage('auxiliary_preparation',dataset_id=dataset['id'],cache='hit',sources=len(sources)):
                    metadata=_annotate_inode_coverage(_annotate_operation_coverage(old,sources),sources)
                    return attach(manifest,metadata,grouped,aliases,identities,capture_names,selections)
    if cancelled():raise WorkbenchError('cancelled',409)
    # A compact project-owned location also works with Windows MAX_PATH.
    root=store.project_dir(dataset['project_id'])/'metadata'/request_digest([dataset['id'],identity])[:32]
    if progress:progress('operation_sequence',operations=0)
    with PreparationStage('operation_sequence',dataset_id=dataset['id'],workers=max(1,int(workers or 1)),sources=len(sources),cache='miss') as diagnostic:
        def operation_progress(finished,total):
            diagnostic.update(finished=finished,total=total)
            _check_metadata_cancel(cancelled)
        local=collect(root,sources,'frame_duration',tool_dir,workers=workers,on_progress=operation_progress)
        if cancelled():raise WorkbenchError('cancelled',409)
        diagnostic.update(operations=len(local['scopes']))
    with PreparationStage('scope_catalog',dataset_id=dataset['id'],operations=len(local['scopes'])) as diagnostic:
        local['scopes']=directory_scopes(local['scopes'],sources)
        diagnostic.update(operations=len(local['scopes']))
    maps=[]
    if progress:progress('inode_mapping',directories=0)
    unique={}
    for source in sources:
        key=tuple(sorted(source.get('io_map_files') or [])) or (source['data_directory'],)
        unique.setdefault(key,{})[source['data_directory']]=source
    def convert(item):
        position,(_,directories)=item
        directory,source=next(iter(directories.items()))
        if cancelled():raise WorkbenchError('cancelled',409)
        files=source.get('io_map_files',[])
        if not files:return None
        if io_config is None:raise WorkbenchError('inode_preparation_failed',message='inode 映射工具未安装，请检查内部工具。')
        query=dict(schema=MAP_REQUEST_SCHEMA,data_directory=directory,
                   semantic_version=io_config['semantic_version'],io_map_files=files)
        if source.get('io_map_file'):query['io_map_file']=source['io_map_file']
        try:
            result=_execute(root/str(position),query,io_config,validator=_validate_directory_map,
                            cancel_check=cancelled)
        except Exception as exc:
            _check_metadata_cancel(cancelled)
            if isinstance(exc, TimeoutError):
                LOG.warning('stage=inode_mapping dataset_id=%s %s',dataset['id'],exc)
            raise WorkbenchError('inode_preparation_failed',message='inode 映射生成失败，请检查内部工具后重新准备数据。') from exc
        path=root/('inode-%d.json'%position);write_json(path,result['records'])
        digest=file_digest(path)
        return [dict(data_directory=directory,path=str(path),sha256=digest) for directory in sorted(directories)]
    from concurrent.futures import ThreadPoolExecutor
    from ..query_runtime import bounded_results
    jobs=list(enumerate(sorted(unique.items())))
    capacity=max(1,int(workers or 1))
    with PreparationStage('inode_mapping',dataset_id=dataset['id'],workers=capacity,directories=len(jobs)) as diagnostic:
        if capacity>1 and len(jobs)>1:
            with ThreadPoolExecutor(max_workers=min(capacity,len(jobs))) as pool:
                for position,row in enumerate(bounded_results(pool,convert,jobs,capacity,lambda:_check_metadata_cancel(cancelled)),1):
                    if row is not None:maps.extend(row)
                    diagnostic.update(finished=position,maps=len(maps))
        else:
            for position,row in enumerate(map(convert,jobs),1):
                if row is not None:maps.extend(row)
                diagnostic.update(finished=position,maps=len(maps))
    metadata=dict(schema='perfsage-prepared-metadata/1',identity=identity,
                  directories=list(dict.fromkeys((old or {}).get('directories',[])+[str(root)])),
                  scopes=local['scopes'],status=local['status'],maps=maps,
                  coverage=[dict(side=side,data_directory=directory) for side,directory in
                            sorted({(source['side'],source['data_directory']) for source in sources})],
                  comparison_capabilities=dict(case_sources=sum(bool(source.get('test_case_name')) for source in sources),
                    sources=len(sources),operations=len(local['scopes']),
                    formal_version_data=False),
                  source_kind='version' if request.get('version_groups') else 'shared')
    metadata=_annotate_inode_coverage(_annotate_operation_coverage(metadata,sources),sources)
    if cancelled():raise WorkbenchError('cancelled',409)
    write_json(root/'metadata.json',metadata)
    if progress:progress('auxiliary_ready',operations=len(local['scopes']),inode_directories=len(maps))
    return attach(manifest,metadata,grouped,aliases,identities,capture_names,selections)


def attach_prepared_map(context,by_directory):
    """Attach an already normalized map without invoking its adapter again."""
    context=dict(context)
    if context.get('data_directory') in by_directory:
        context.update(io_map_file=by_directory[context['data_directory']],io_map_prepared=True)
    return context


def attach(manifest,metadata,grouped,aliases,identities,capture_names=None,selections=None):
    by_directory={row['data_directory']:row['path'] for row in metadata['maps']}
    for row in manifest['entries']:
        if row['kind']!='trace':continue
        context=grouped.get(row.get('context_key'),row.get('prepared_context')) or dict(
            data_directory=str(Path(row['path']).parent),operation_files=[],io_map_files=[])
        if context:
            context=dict(context)
            context['prepared_source_id']=aliases.get(row['asset_id'],row['asset_id'])
            selection=(selections or {}).get(row['asset_id'])
            name=(capture_names or {}).get((selection,context['prepared_source_id']))
            if name:context['capture_name']=name
            descriptors=[dict(context,path=row['path'],side=row['side'],selection_id=selection,source_id=context['prepared_source_id'])]
            qualify_sources(descriptors,identities)
            context.update({key:descriptors[0][key] for key in ('business_identity_required','case_directory') if key in descriptors[0]})
            row['prepared_context']=attach_prepared_map(context,by_directory)
    return dict(manifest,prepared_metadata=metadata)


def for_analysis(store,request):
    """Project task-local roles without mutating reusable preparation facts."""
    scopes=[];coverage=[]
    from ..vnext.importer import digest as file_digest
    datasets=[]
    with store.db() as db:
        for dataset_id in request['dataset_ids']:
            row=db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            metadata=(json.loads(row[0]).get('prepared_metadata') or {}) if row and row[0] else {}
            datasets.append((dataset_id,metadata))
    verified=set()
    for dataset_id,metadata in datasets:
        for mapping in metadata.get('maps',[]):
            identity=(mapping['path'],mapping['sha256'])
            if identity not in verified:
                if not Path(mapping['path']).is_file() or file_digest(mapping['path'])!=mapping['sha256']:
                    raise WorkbenchError('prepared_metadata_changed',409,message='辅助数据已变更或被清理，请重新准备数据。')
                verified.add(identity)
        role=(request.get('dataset_roles') or {}).get(dataset_id)
        scopes.extend(dict(value,side=role or value['side']) for value in metadata.get('scopes',[]))
        catalog=metadata.get('status',{}).get('scope_catalog',{})
        statuses={(value['side'],str(Path(value['data_directory']).resolve())):value['status']
                  for value in catalog.get('sources',[])}
        for value in metadata.get('coverage',[]):
            status=statuses.get((value['side'],str(Path(value['data_directory']).resolve())),
                                catalog.get('status','succeeded'))
            coverage.append(dict(value,side=role or value['side'],status=status))
        LOG.warning('stage=operation_prepared dataset_id=%s scopes=%d coverage=%d catalog_status=%s',
                    dataset_id,len(metadata.get('scopes',[])),len(metadata.get('coverage',[])),catalog.get('status','unavailable'))
    return dict(scopes=scopes,coverage=coverage) if coverage else None
