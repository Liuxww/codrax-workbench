from dataclasses import asdict
from io import BytesIO
from pathlib import Path
import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import encode
from perfsage.runtime.prepared_inputs import acquire
from perfsage.runtime.source_materialization import materialize


def fixture(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects')
    source=objects.put(BytesIO(b'trace'),schema_version='codrax-trace-source/1',access_domain='project')
    inputs=materialize(objects,dict(configuration={},inputs=[dict(side='target',name='trace.ftrace',source_id='source-one',ref=asdict(source))]),
        tmp_path/'inputs',access_domain='project',require_bindings=True)
    inode=objects.put(BytesIO(b'[]'),schema_version='codrax-inode-map/1',access_domain='project')
    metadata=dict(contexts={'source-one':dict(data_directory='/logical/Test_001',case_directory='/logical/Test_001')},
        prepared_local_tools=dict(scopes=[],coverage=[dict(side='target',data_directory='/logical/Test_001')]),
        maps=[dict(source_ids=['source-one'],ref=asdict(inode))])
    return objects,inputs,metadata


def reference(objects,metadata):
    return objects.put(BytesIO(encode(metadata).encode()),schema_version='codrax-prepared-inputs/1',access_domain='project')


def test_metadata_reuses_catalog_and_streams_map_without_mutating_configuration(tmp_path):
    objects,inputs,metadata=fixture(tmp_path)
    result=acquire(objects,reference(objects,metadata),inputs,tmp_path/'prepared',access_domain='project')
    context=result['source_contexts'][inputs.targets[0]]
    assert context['data_directory']=='/logical/Test_001'
    assert context['operation_files']==[] and context['io_map_prepared'] is True
    assert Path(context['io_map_file']).read_bytes()==b'[]'
    assert inputs.configuration=={}


def test_empty_maps_keep_explicit_inventory_without_converter(tmp_path,monkeypatch):
    from perfsage.vnext import io_converter
    objects,inputs,metadata=fixture(tmp_path);metadata['maps']=[]
    result=acquire(objects,reference(objects,metadata),inputs,tmp_path/'prepared',access_domain='project')
    source=dict(result['source_contexts'][inputs.targets[0]],path=inputs.targets[0])
    assert source['io_map_files']==[] and 'io_map_file' not in source
    monkeypatch.setattr(io_converter,'_execute',lambda *a,**k:pytest.fail('node invoked inode adapter'))
    config=io_converter.prepared_directory_config(None,[source],enable=True)
    maps=io_converter.DirectoryMaps(tmp_path/'analysis',[source],config,cancelled=lambda:False)
    reply=maps.resolve(dict(records=[dict(conversion_id='io',data_directory=source['data_directory'],
        raw_identity=dict(dev='8:0',ino=42))]))['io']
    assert reply['status']=='unresolved'
    assert maps.errors=={} and result['prepared_local_tools']==metadata['prepared_local_tools']


def test_partial_node_maps_do_not_cover_unassigned_source(tmp_path):
    objects,_,metadata=fixture(tmp_path)
    trace=objects.put(BytesIO(b'trace-two'),schema_version='codrax-trace-source/1',access_domain='project')
    inputs=materialize(objects,dict(configuration={},inputs=[
        dict(side='target',name='one.ftrace',source_id='source-one',ref=asdict(trace)),
        dict(side='baseline',name='two.ftrace',source_id='source-two',ref=asdict(trace))]),
        tmp_path/'two-inputs',access_domain='project',require_bindings=True)
    metadata['contexts']['source-two']=dict(data_directory='/logical/Test_002',case_directory='/logical/Test_002')
    metadata['prepared_local_tools']['coverage'].append(dict(side='baseline',data_directory='/logical/Test_002'))
    result=acquire(objects,reference(objects,metadata),inputs,tmp_path/'prepared',access_domain='project')
    assert result['source_contexts'][inputs.targets[0]]['io_map_prepared'] is True
    missing=result['source_contexts'][inputs.baselines[0]]
    assert missing['io_map_files']==[] and not missing.get('io_map_file')


@pytest.mark.parametrize('problem',['missing_context','failed_coverage','foreign_scope','duplicate_map','case_mismatch'])
def test_invalid_metadata_does_not_reach_engine(tmp_path,problem):
    objects,inputs,metadata=fixture(tmp_path)
    if problem=='missing_context':metadata['contexts']={}
    elif problem=='failed_coverage':metadata['prepared_local_tools']['coverage'][0]['status']='failed'
    elif problem=='foreign_scope':metadata['prepared_local_tools']['scopes']=[dict(side='baseline',data_directory='/foreign')]
    elif problem=='duplicate_map':metadata['maps']*=2
    else:metadata['contexts']['source-one']['test_case_name']='WrongCase'
    with pytest.raises(ValueError):acquire(objects,reference(objects,metadata),inputs,tmp_path/'prepared',access_domain='project')
    assert not (tmp_path/'prepared').exists()
