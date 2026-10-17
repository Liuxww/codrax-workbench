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
    case=root/'music_1'
    for folder in ('hitrace','stepinfo','inode'):(case/folder).mkdir(parents=True)
    (case/'hitrace'/'one.ftrace').write_bytes(TRACE)
    (case/'stepinfo'/'actions.json').write_text(json.dumps([dict(test_case_name='music',
        execution_id='1',operation_name='scroll',start_us=1000000,end_us=1020000)]))
    (case/'inode'/'map.json').write_text(json.dumps({'8:1':{'42':'/data/music'}}))
    return admit(store,[dict(root_id='root',relative_path='.')])


def test_shared_prepares_once_and_analysis_reuses_both_adapters(environment,monkeypatch):
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    dataset=shared(store,root);phases=[]
    manifest=prepare_dataset(store,dataset,progress=lambda stage,**kw:phases.append(stage))
    assert phases.index('operation_sequence')<phases.index('inode_mapping')<phases.index('auxiliary_ready')
    metadata=manifest['prepared_metadata'];assert len(metadata['scopes'])==1
    assert prepare_dataset(store,dataset)==manifest
    assert (tools/'scope_catalog.calls').read_text()=='1'
    assert (tools/'io_file_map.calls').read_text()=='1'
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
    records,status=io_converter._directory_map_records(root.parent/'analysis',
        io_converter._request(observations,[source]),local_tools.io_converter_config(tools))
    assert next(iter(records.values()))['status']=='mapped'


def test_missing_operation_adapter_degrades_to_case_without_inventing_operations(environment):
    store,root=environment;dataset=shared(store,root)
    tools=install_tools(store,root.parent/'tools');(tools/'scope_catalog.py').unlink()
    result=prepare_dataset(store,dataset)['prepared_metadata']
    assert result['scopes']==[]
    assert result['comparison_capabilities']['case_sources']==1
    assert result['comparison_capabilities']['operations']==0
    assert result['warnings'][0]['code']=='operation_list_unavailable'
    with store.db() as db:assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]=='ready'


def test_partial_catalog_warns_for_later_execution_before_analysis_and_survives_reuse(environment):
    store,root=environment;tools=install_tools(store,root.parent/'tools')
    later=root/'music_2'
    for folder in ('hitrace','stepinfo','inode'):(later/folder).mkdir(parents=True)
    (later/'hitrace'/'two.ftrace').write_bytes(TRACE)
    (later/'stepinfo'/'actions.json').write_text('[]')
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


def test_corrupt_derived_map_is_detected_and_reprepared(environment):
    store,root=environment;tools=install_tools(store,root.parent/'tools');dataset=shared(store,root)
    manifest=prepare_dataset(store,dataset)
    Path(manifest['prepared_metadata']['maps'][0]['path']).write_text('{}')
    from perfsage.workbench.prepared_metadata import for_analysis
    with pytest.raises(WorkbenchError) as error:
        for_analysis(store,dict(dataset_ids=[dataset]))
    assert error.value.code=='prepared_metadata_changed'
    prepare_dataset(store,dataset)
    assert (tools/'io_file_map.calls').read_text()=='2'
    assert for_analysis(store,dict(dataset_ids=[dataset]))['scopes']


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


def test_analysis_hashes_shared_maps_once_outside_catalog_connection(environment,monkeypatch):
    from contextlib import contextmanager
    from perfsage import trace_pipeline_vnext
    from perfsage.workbench.prepared_metadata import for_analysis
    store,root=environment;install_tools(store,root.parent/'tools');dataset=shared(store,root)
    prepare_dataset(store,dataset)
    original_db=store.db;original_digest=trace_pipeline_vnext.file_digest
    active=[];calls=[]
    @contextmanager
    def tracked_db(*args,**kwargs):
        with original_db(*args,**kwargs) as connection:
            active.append(True)
            try:yield connection
            finally:active.pop()
    def digest(path):
        assert not active
        calls.append(path)
        return original_digest(path)
    monkeypatch.setattr(store,'db',tracked_db)
    monkeypatch.setattr(trace_pipeline_vnext,'file_digest',digest)
    request=dict(dataset_ids=[dataset,dataset])
    assert len(for_analysis(store,request)['scopes'])==2
    assert len(calls)==1
    for_analysis(store,request)
    assert len(calls)==2  # No stale digest survives a subsequent submission.


def test_cancel_prevents_auxiliary_publication(environment):
    store,root=environment;install_tools(store,root.parent/'tools');dataset=shared(store,root)
    with pytest.raises(WorkbenchError,match='cancelled'):prepare_dataset(store,dataset,cancelled=lambda:True)
    with store.db() as db:assert db.execute('SELECT status FROM datasets WHERE id=?',(dataset,)).fetchone()[0]!='ready'


def test_catalog_cannot_create_case_identity_for_non_test_capture(environment):
    store,root=environment;install_tools(store,root.parent/'tools')
    case=root/'capture'
    for folder in ('hitrace','stepinfo'):(case/folder).mkdir(parents=True)
    (case/'hitrace'/'one.ftrace').write_bytes(TRACE)
    (case/'stepinfo'/'actions.json').write_text(json.dumps([dict(test_case_name='invented',
        execution_id='1',operation_name='scroll',start_us=1000000,end_us=1020000)]))
    dataset=admit(store,[dict(root_id='root',relative_path='.')])
    result=prepare_dataset(store,dataset)
    assert not result['prepared_metadata']['scopes']
    assert not result['prepared_metadata']['comparison_capabilities']['formal_version_data']
    source=next(row for row in result['entries'] if row['kind']=='trace')
    from perfsage.vnext.local_tools import apply_scopes
    from perfsage.vnext.case_batches import source_batches
    descriptor=dict(source_id='s',path=source['path'],side='target',**source['prepared_context'])
    fake=dict(side='target',data_directory=descriptor['data_directory'],test_case_name='invented',
        test_case_execution_id='1',operation_name='scroll',start_us=1000000,end_us=1020000)
    assert source_batches([descriptor],[fake])[0]['ownership']=='unassigned'
    observations=[dict(source_id='s',start_ns=1000000001,end_ns=1020000000,scope={})]
    assert apply_scopes(observations,[descriptor],[fake])[0]['scope']=={}


def test_case_identity_survives_without_an_operation_list(environment):
    store,root=environment
    folder=root/'music_123'/'hitrace';folder.mkdir(parents=True);(folder/'a.ftrace').write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='.')])
    result=prepare_dataset(store,dataset)
    metadata=result['prepared_metadata']
    assert metadata['comparison_capabilities']['case_sources']==1
    assert metadata['comparison_capabilities']['operations']==0
    from perfsage.vnext.local_tools import apply_scopes
    entry=next(row for row in result['entries'] if row['kind']=='trace')
    source=dict(source_id='s',path=entry['path'],side='target',**entry['prepared_context'])
    observation=dict(source_id='s',start_ns=1000000001,end_ns=1020000000,scope={})
    scope=apply_scopes([observation],[source],[])[0]['scope']
    assert scope==dict(test_case_name='music',test_case_execution_id='123')
