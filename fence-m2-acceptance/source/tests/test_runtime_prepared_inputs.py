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
