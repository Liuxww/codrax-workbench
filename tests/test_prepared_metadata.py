"""Auxiliary preparation uses real subprocess adapters but synthetic data only."""
import json
from pathlib import Path
import pytest
from test_workbench_inputs import environment,admit,TRACE
from perfsage.workbench.inputs import prepare_dataset
from perfsage.workbench.storage import encode
from perfsage.workbench.contracts import WorkbenchError


def install_tools(store,directory):
    directory.mkdir()
    common="import sys,json\nfrom pathlib import Path\nr=json.loads(Path(sys.argv[2]).read_text());o=Path(sys.argv[4])\n"
    counter="p=Path(__file__).with_suffix('.calls');p.write_text(str(int(p.read_text())+1) if p.exists() else '1')\n"
    (directory/'scope_catalog.py').write_text(common+counter+
        "rows=[]\nfor f in r['operation_files']:rows.extend(json.loads(Path(f).read_text()))\no.write_text(json.dumps(rows))\n")
    (directory/'io_file_map.py').write_text(common+counter+
        "o.write_text(Path(r['io_map_file']).read_text())\n")
    with store.db(write=True) as db:
        db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                   ('version-provider',encode(dict(transport='local',script=str(directory/'version_source.py')))))
    return directory


def shared(store,root):
    from test_sys_trace import write_sys
    case=root/'music_1'
    for folder in ('hitrace','casesteptime','inode'):(case/folder).mkdir(parents=True)
    write_sys(case/'hitrace'/'one.sys')
    (case/'casesteptime'/'case_stepinfo.txt').write_text(json.dumps([dict(test_case_name='music',
        execution_id='1',operation_name='scroll',start_us=1000000,end_us=1020000)]))
    (case/'inode'/'map.json').write_text(json.dumps({'8:1':{'42':'/data/music'}}))
    return admit(store,[dict(root_id='root',relative_path='.')])


def test_explicit_stepinfo_data_prepared_once_and_bound_to_capture(environment,tmp_path):
    from perfsage.workbench.prepared_metadata import for_analysis
    from perfsage.vnext.local_tools import collect
    store,root=environment
    dataset=shared(store,root)
    path=root/'music_1'/'casesteptime'/'case_stepinfo.txt'
    record=dict(json.loads(path.read_bytes())[0],time_domain='trace',name='one.sys')
    path.write_text(json.dumps(record))
    (path.parent/'scope_catalog.py').write_text('raise RuntimeError("never execute input code")')
    manifest=prepare_dataset(store,dataset)
    metadata=manifest['prepared_metadata']
    assert metadata['operation_execution_coverage']['with_operation_catalog']==1
    assert metadata['operation_execution_coverage']['by_side']=={
        'target':dict(executions=1,with_operation_files=1,with_operation_catalog=1)}
    assert metadata['operation_execution_coverage']['frame_alignment']=='not_checked'
    assert metadata['warnings'][0]['code']=='operation_declared_stepinfo'
    assert prepare_dataset(store,dataset)==manifest
    prepared=for_analysis(store,dict(dataset_ids=[dataset],dataset_roles={dataset:'baseline'}))
    entry=next(row for row in manifest['entries'] if row['kind']=='trace')
    source=dict(source_id='mapped',side='baseline',path=entry['path'],**entry['prepared_context'])
    result=collect(tmp_path/'run',[source],'frame_duration',prepared=prepared)
    scope,=result['scopes']
    assert (scope['catalog_origin'],scope['side'],scope['source_id'])==('declared_stepinfo/1','baseline','mapped')
    assert (scope['start_us'],scope['end_us'])==(1000000,1020000)
    assert result['status']['scope_catalog']['reused_directories']==1


def test_unavailable_legacy_catalog_recovers_only_registered_shared_steps(environment,tmp_path):
    from perfsage.workbench.prepared_metadata import for_analysis
    from perfsage.vnext.local_tools import collect
    store,root=environment
    dataset=shared(store,root)
    path=root/'music_1'/'casesteptime'/'case_stepinfo.txt'
    record=dict(json.loads(path.read_bytes())[0],time_domain='trace',name='one.sys')
    path.write_text(json.dumps(record))
    manifest=prepare_dataset(store,dataset)
    metadata=manifest['prepared_metadata']
    metadata.update(scopes=[],status=dict(scope_catalog=dict(status='not_installed')))
    with store.db(write=True) as db:
        db.execute('UPDATE datasets SET manifest=? WHERE id=?',(encode(manifest),dataset))
    prepared=for_analysis(store,dict(dataset_ids=[dataset],dataset_roles={dataset:'baseline'}))
    entry=next(row for row in manifest['entries'] if row['kind']=='trace')
    source=dict(source_id='current',side='baseline',path=entry['path'],**entry['prepared_context'])
    def read_steps(directory):
        return collect(tmp_path/directory,[source],'frame_duration',tool_dir=tmp_path/'tools',prepared=prepared)
    scope,=read_steps('new')['scopes']
    assert (scope['catalog_origin'],scope['side'],scope['source_id'])==('declared_stepinfo/1','baseline','current')
    path.write_text(json.dumps(dict(record,start_us=1)))
    changed=read_steps('changed')
    assert not changed['scopes'] and changed['status']['scope_catalog']['status']=='failed'
    (tmp_path/'tools').mkdir()
    (tmp_path/'tools'/'scope_catalog.py').write_text('raise SystemExit(9)')
    path.write_text(json.dumps(record))
    failed=read_steps('adapter')
    assert not failed['scopes'] and failed['status']['scope_catalog']['status']=='failed'


def test_shared_prepares_once_and_analysis_reuses_both_adapters(environment,monkeypatch):
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    dataset=shared(store,root);phases=[]
    manifest=prepare_dataset(store,dataset,progress=lambda stage,**kw:phases.append(stage))
    assert phases.index('operation_sequence')<phases.index('inode_registration')<phases.index('auxiliary_ready')
    metadata=manifest['prepared_metadata'];assert len(metadata['scopes'])==1
    assert prepare_dataset(store,dataset)==manifest
    assert (tools/'scope_catalog.calls').read_text()=='1'
    assert not (tools/'io_file_map.calls').exists()
    from perfsage.workbench.prepared_metadata import for_analysis
    prepared=for_analysis(store,dict(dataset_ids=[dataset],dataset_roles={dataset:'baseline'}))
    assert prepared['scopes'][0]['side']=='baseline'
    assert metadata['scopes'][0]['side']=='target'
    entry=next(row for row in manifest['entries'] if row['kind']=='trace')
    source=dict(source_id='s',path=entry['path'],side='baseline',**entry['prepared_context'])
    from perfsage.vnext import local_tools,io_converter
    monkeypatch.setattr(local_tools,'_collect_scope_job',lambda *a:pytest.fail('repeated scope invocation'))
    facts=local_tools.collect(root.parent/'analysis',[source],'frame_duration',tools,prepared=prepared)
    assert facts['scopes']==prepared['scopes']
    scoped=dict(scopes=[dict(prepared['scopes'][0],source_id=entry['asset_id'])],coverage=prepared['coverage'])
    mapped=local_tools.collect(root.parent/'analysis-specific',[source],'frame_duration',tools,prepared=scoped)
    assert mapped['scopes'][0]['source_id']=='s'
    assert scoped['scopes'][0]['source_id']==entry['asset_id']
    from perfsage.vnext.engine import create_run
    from perfsage.vnext.configuration import load_configuration
    configuration=load_configuration()
    configuration.update(prepared_local_tools=dict(scopes=[dict(scoped['scopes'][0],side='target')],
        coverage=[dict(row,side='target') for row in scoped['coverage']]),
        source_contexts={str(Path(entry['path']).resolve()):entry['prepared_context']})
    run=create_run([entry['path']],root.parent/'engine',workers=1,tool_dir=tools,
        analysis_config=configuration)
    imported=json.loads((run/'import.json').read_text(encoding='utf-8'))
    assert imported['local_scopes'][0]['source_id']==imported['sources'][0]['source_id']
    monkeypatch.setattr(io_converter,'_execute',lambda *a,**kw:pytest.fail('repeated inode invocation'))
    observations=[dict(source_id='s',observation_id='o',result={'kernel_wait_context':
        {'io_requests':[{'dev':'8:1','ino':42}]}})]
    from perfsage.vnext.inode_paths import InodePaths
    paths=InodePaths([source],lambda:False)
    paths.collect(io_converter._request(observations,[source])['records'])
    paths.load()
    assert paths.lookup('s','8:1',42)=='/data/music'



def test_missing_operation_adapter_degrades_to_case_without_inventing_operations(environment):
    store,root=environment;dataset=shared(store,root)
    tools=install_tools(store,root.parent/'tools');(tools/'scope_catalog.py').unlink()
    result=prepare_dataset(store,dataset)['prepared_metadata']
    assert result['scopes']==[]
    assert result['comparison_capabilities']['case_sources']==1
    assert result['comparison_capabilities']['operations']==0
    assert result['warnings'][0]['code']=='operation_list_unavailable'
    with store.db() as db:assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='ready'


def test_missing_inode_preserves_operations_and_skips_converter_on_reuse(environment,monkeypatch):
    from perfsage.vnext import io_converter
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    dataset=shared(store,root)
    (root/'music_1'/'inode'/'map.json').unlink()
    monkeypatch.setattr(io_converter,'_execute',lambda *a,**k:pytest.fail('absent inode invoked converter'))
    manifest=prepare_dataset(store,dataset)
    metadata=manifest['prepared_metadata']
    assert len(metadata['scopes'])==1 and metadata['maps']==[]
    assert [row['code'] for row in metadata['warnings']]==['inode_mapping_unavailable']
    context=next(row['prepared_context'] for row in manifest['entries'] if row['kind']=='trace')
    assert context['io_map_files']==[] and not context.get('io_map_prepared')
    assert prepare_dataset(store,dataset)==manifest
    assert not (tools/'io_file_map.calls').exists()


def test_partial_catalog_warns_for_later_execution_before_analysis_and_survives_reuse(environment):
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    later=root/'music_2'
    for folder in ('hitrace','casesteptime','inode'):(later/folder).mkdir(parents=True)
    (later/'hitrace'/'two.sys').write_bytes(TRACE)
    (later/'casesteptime'/'case_stepinfo.txt').write_text('[]')
    (later/'inode'/'map.json').write_text(json.dumps({'8:1':{'42':'/data/music'}}))
    dataset=shared(store,root)
    prepared=prepare_dataset(store,dataset)
    metadata=prepared['prepared_metadata'];coverage=metadata['operation_execution_coverage']
    assert coverage['status']=='partial'
    assert coverage['known_case_executions']==2 and coverage['with_operation_catalog']==1
    assert coverage['unidentified_sources']==0 and coverage['frame_alignment']=='not_checked'
    warning=next(row for row in metadata['warnings'] if row['code']=='operation_execution_coverage_incomplete')
    assert warning['missing_case_executions']==[dict(side='target',test_case_name='music',test_case_execution_id='2')]
    calls=(tools/'scope_catalog.calls').read_text()
    assert prepare_dataset(store,dataset)==prepared
    assert (tools/'scope_catalog.calls').read_text()==calls
    with store.db() as db:assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='ready'


def test_catalog_presence_deduplicates_sources_and_keeps_unknown_identity_explicit(tmp_path):
    from copy import deepcopy
    from perfsage.workbench.prepared_metadata import _annotate_operation_coverage
    directory=str(tmp_path/'operations')
    source=dict(source_id='one',selection_id='target-1',side='target',data_directory=directory,
                test_case_name='music',test_case_execution_id='1',path=str(tmp_path/'music_1'/'hitrace'/'one.ftrace'))
    sources=[source,dict(source),dict(source,source_id='two'),dict(source,source_id='later',test_case_execution_id='2',
        path=str(tmp_path/'music_2'/'hitrace'/'two.ftrace')),
        dict(source_id='unknown',side='target',data_directory=directory,path=str(tmp_path/'plain'/'hitrace'/'trace.ftrace'))]
    scope=dict(source_id='one',side='target',data_directory=directory,test_case_name='music',
               test_case_execution_id='1',operation_name='scroll',start_us=1000000,end_us=1100000)
    old=dict(scopes=[scope],comparison_capabilities=dict(sources=5,operations=1),warnings=[])
    before=deepcopy(old)
    result=_annotate_operation_coverage(old,sources)
    assert old==before
    coverage=result['operation_execution_coverage']
    assert coverage['known_case_executions']==2 and coverage['with_operation_catalog']==1
    assert coverage['unidentified_sources']==1
    assert result['comparison_capabilities']['formal_version_data'] is False
    assert {row['code'] for row in result['warnings']}=={'operation_execution_coverage_incomplete','case_identity_unavailable'}
    assert _annotate_operation_coverage(result,sources)==result


def test_original_inode_reuse_does_not_check_content_changes(environment):
    store,root=environment;tools=install_tools(store,root.parent/'tools');dataset=shared(store,root)
    manifest=prepare_dataset(store,dataset)
    Path(manifest['prepared_metadata']['maps'][0]['path']).write_text('{}')
    assert prepare_dataset(store,dataset)==manifest
    assert not (tools/'io_file_map.calls').exists()


def test_version_source_identity_is_scoped_to_the_selection_group(environment):
    """Two groups may return the same candidate id; the role cannot be the identity."""
    from perfsage.workbench.prepared_metadata import source_identities
    item=dict(id='shared-candidate',kind='trace',name='one.ftrace',revision='r',labels={})
    request=dict(version_groups=[
        dict(selection_id='target-1',side='target',items=[dict(item)]),
        dict(selection_id='target-2',side='target',items=[dict(item)]),
    ])
    identities=source_identities(request)
    assert set(identities)=={('target-1','shared-candidate'),('target-2','shared-candidate')}
    assert len(identities)==2




def test_cancel_prevents_auxiliary_publication(environment):
    store,root=environment;install_tools(store,root.parent/'tools');dataset=shared(store,root)
    with pytest.raises(WorkbenchError,match='cancelled'):prepare_dataset(store,dataset,cancelled=lambda:True)
    with store.db() as db:assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]!='ready'
