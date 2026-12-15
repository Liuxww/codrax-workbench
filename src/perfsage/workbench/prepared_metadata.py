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
    known={};unknown=set();with_files=set()
    for source in sources:
        identity=from_source(source)
        root=directory(source.get('data_directory'))
        if not identity or not identity.get('test_case_name') or not identity.get('test_case_execution_id'):
            unknown.add((source.get('selection_id'),source.get('side'),root,source.get('source_id')))
            continue
        key=(source.get('selection_id'),source.get('side'),root,
             identity['test_case_name'],identity['test_case_execution_id'])
        known.setdefault(key,set()).add(source.get('source_id'))
        if source.get('operation_files'):with_files.add(key)
    missing=[];covered=0;by_side={}
    for (selection,side,root,case,execution),identities in known.items():
        counts=by_side.setdefault(side,dict(executions=0,with_operation_files=0,with_operation_catalog=0))
        counts['executions']+=1
        if (selection,side,root,case,execution) in with_files:counts['with_operation_files']+=1
        records=catalog.get((side,root,case,execution),set())
        if None in records or records.intersection(identities):
            covered+=1;counts['with_operation_catalog']+=1
        else:
            item=dict(side=side,test_case_name=case,test_case_execution_id=execution)
            if selection is not None:item['selection_id']=selection
            missing.append(item)
    status=('complete' if known and not missing and not unknown else
            'partial' if covered else 'unavailable' if known else 'unknown')
    return dict(status=status,known_case_executions=len(known),
                with_operation_catalog=covered,missing_case_executions=missing,
                unidentified_sources=len(unknown),frame_alignment='not_checked',by_side=by_side)


def _annotate_operation_coverage(metadata,sources):
    metadata=dict(metadata);scopes=metadata.get('scopes',[])
    coverage=operation_execution_coverage(sources,scopes)
    metadata['operation_execution_coverage']=coverage
    metadata['comparison_capabilities']=dict(metadata.get('comparison_capabilities') or {},
        formal_version_data=bool(sources) and coverage['unidentified_sources']==0,
        known_case_executions=coverage['known_case_executions'],
        operation_case_executions=coverage['with_operation_catalog'])
    catalog=(metadata.get('status') or {}).get('scope_catalog',{})
    refreshed={'operation_list_unavailable','operation_execution_coverage_incomplete','case_identity_unavailable',
               'operation_declared_stepinfo'}
    warnings=[row for row in metadata.get('warnings',[]) if row.get('code') not in refreshed]
    if not scopes:
        reasons={'stepinfo_identity_mismatch':'StepInfo 与用例、执行、版本侧或采集文件不匹配。',
                 'stepinfo_read_failed':'无法读取已登记的 StepInfo，或文件指纹已变化。',
                 'invalid_stepinfo_record':'StepInfo 时间区间或时钟域无效。',
                 'external_adapter_required':'未安装 scope_catalog.py，现有文件也不是带明确执行身份和时间域的 JSON 操作序列。'}
        messages=list(dict.fromkeys(reasons[row['reason']] for row in catalog.get('sources',())
                                    if row.get('reason') in reasons))
        if not messages and catalog.get('status')=='failed':messages.append('操作序列解析失败。')
        if not messages and not catalog.get('operation_files'):messages.append('没有匹配的操作文件。')
        warnings.append(dict(code='operation_list_unavailable',
            message=''.join(messages)+'未获取有效操作列表，不生成操作级对比。'))
    elif coverage['missing_case_executions']:
        warnings.append(dict(code='operation_execution_coverage_incomplete',
            message='部分用例执行缺少适用操作列表，相关帧的操作归属无法确认；仍可继续帧级分析。',
            missing_case_executions=coverage['missing_case_executions']))
    if coverage['unidentified_sources']:
        warnings.append(dict(code='case_identity_unavailable',message='部分数据缺少用例_执行id目录身份，仅进行帧级分析，不按正式版本测试数据处理。'))
    if any(row.get('catalog_origin')=='declared_stepinfo/1' for row in scopes):
        warnings.append(dict(code='operation_declared_stepinfo',
            message=f"已从 StepInfo JSON 读取操作声明，目录覆盖 {coverage['with_operation_catalog']}/{coverage['known_case_executions']} 次执行。"
                    '实际动作和窗口需由 Trace 核实，构造区间不能证明真实业务操作。'))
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


def _registered_steps(entries):
    return {row['path']:row['sha256'] for row in entries
            if row['kind']=='operations' and row.get('root_id') and row.get('sha256')
            and row['path'].lower().endswith('_stepinfo.txt')}


def prepare(store,dataset,request,manifest,cancelled,progress=None, *, workers=None):
    """No Trace reading: invoke existing auxiliary adapters before publication."""
    entries=manifest['entries']
    if not request.get('version_groups') and not any(row.get('root_id') for row in entries):
        with PreparationStage('auxiliary_preparation',dataset_id=dataset['id'],cache='not_applicable_local_upload'):pass
        return manifest
    from ..vnext.local_tools import collect,directory_scopes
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
           for name in ('scope_catalog.py',)}
    # Only registered shared StepInfo assets can opt into the data-only format.
    # A configured adapter retains precedence, including its explicit errors.
    stepinfo_digests=_registered_steps(entries) if not tools['scope_catalog.py'] else {}
    identity=request_digest(dict(auxiliary=[(row['asset_id'],row['sha256']) for row in entries
        if row['kind'] in ('operations','io_map')],
        contexts=sorted({(source['side'],source['data_directory'],source.get('test_case_name') or '',
                         source.get('test_case_execution_id') or '') for source in sources}),tools=tools,
        scope_contract='declared-stepinfo/1' if stepinfo_digests else 'execution-bound-stepinfo/1',
        inode_mode='deferred-paths/1'))
    old=manifest.get('prepared_metadata')
    if old and old.get('identity')==identity:
        # Validate derived map presence; missing artifacts are regenerated.
        if all(Path(row['path']).is_file()
               for row in old.get('maps',[])):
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
        local=collect(root,sources,'frame_duration',tool_dir,workers=workers,on_progress=operation_progress,
                      stepinfo_digests=stepinfo_digests)
        if cancelled():raise WorkbenchError('cancelled',409)
        diagnostic.update(operations=len(local['scopes']))
    with PreparationStage('scope_catalog',dataset_id=dataset['id'],operations=len(local['scopes'])) as diagnostic:
        local['scopes']=directory_scopes(local['scopes'],sources)
        diagnostic.update(operations=len(local['scopes']))
    # Keep original capture-owned inputs. Parsing belongs to final name extraction.
    maps=list({(source['data_directory'],path):dict(
        data_directory=source['data_directory'],path=path,deferred=True)
        for source in sources for path in source.get('io_map_files',[])}.values())
    if progress:progress('inode_registration',directories=len({row['data_directory'] for row in maps}))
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
    """Attach capture-owned input references without parsing their contents."""
    context=dict(context)
    context['io_map_deferred']=True
    rows=by_directory.get(context.get('data_directory'))
    if rows:
        if isinstance(rows,str):rows=[dict(path=rows)]
        context.update(io_map_files=[row['path'] for row in rows],io_map_deferred=True)
        context.pop('io_map_prepared',None)
        context.pop('io_map_file',None)
    return context


def attach(manifest,metadata,grouped,aliases,identities,capture_names=None,selections=None):
    by_directory={}
    for row in metadata['maps']:
        by_directory.setdefault(row['data_directory'],[]).append(row)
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
    scopes=[];coverage=[];registered_digests={}
    missing_catalog_steps={}
    datasets=[]
    with store.db() as db:
        for dataset_id in request['dataset_ids']:
            row=db.execute('SELECT manifest FROM datasets WHERE id=?',(dataset_id,)).fetchone()
            manifest=json.loads(row[0]) if row and row[0] else {}
            metadata=manifest.get('prepared_metadata') or {}
            catalog=metadata.get('status',{}).get('scope_catalog',{})
            # Legacy shared datasets may predate declared StepInfo support.
            # Hand only registered hashes to admission, never rewrite the dataset.
            if metadata.get('source_kind')=='shared' and (catalog.get('status')=='not_installed'
                    or any(s['status']=='not_installed' for s in catalog.get('sources',()))):
                missing_catalog_steps.update(_registered_steps(manifest['entries']))
            for entry in manifest.get('entries',[]):
                if entry.get('kind') in ('trace','operations','io_map','metrics') and entry.get('sha256'):
                    registered_digests.setdefault(str(Path(entry['path']).absolute()),entry['sha256'])
            for mapping in metadata.get('maps',[]):
                if mapping.get('sha256'):registered_digests.setdefault(str(Path(mapping['path']).absolute()),mapping['sha256'])
            datasets.append((dataset_id,metadata))
    verified=set()
    for dataset_id,metadata in datasets:
        for mapping in metadata.get('maps',[]):
            if mapping.get('deferred'):continue
            identity=mapping['path']
            if identity not in verified:
                if not Path(mapping['path']).is_file():
                    raise WorkbenchError('prepared_metadata_changed',409,message='辅助数据文件不存在，请重新准备数据。')
                verified.add(identity)
        role=(request.get('dataset_roles') or {}).get(dataset_id)
        scopes.extend(dict(value,side=role or value['side']) for value in metadata.get('scopes',[]))
        catalog=metadata.get('status',{}).get('scope_catalog',{})
        statuses={(value['side'],str(Path(value['data_directory']).absolute())):value['status']
                  for value in catalog.get('sources',[])}
        for value in metadata.get('coverage',[]):
            status=statuses.get((value['side'],str(Path(value['data_directory']).absolute())),
                                catalog.get('status','succeeded'))
            coverage.append(dict(value,side=role or value['side'],status=status))
        LOG.warning('stage=operation_prepared dataset_id=%s scopes=%d coverage=%d catalog_status=%s',
                    dataset_id,len(metadata.get('scopes',[])),len(metadata.get('coverage',[])),catalog.get('status','unavailable'))
    if not coverage:
        return None
    prepared=dict(scopes=scopes,coverage=coverage,registered_digests=registered_digests)
    if missing_catalog_steps:
        prepared['stepinfo_digests']=missing_catalog_steps
    return prepared
