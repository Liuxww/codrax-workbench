from dataclasses import asdict
from io import BytesIO
import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.source_materialization import materialize


def request(objects,*,name='record_trace_20260929102121.sys',domain='project'):
    ref=objects.put(BytesIO(b'immutable input'),schema_version='codrax-trace-source/1',access_domain=domain)
    return dict(configuration={'workers':8},inputs=[dict(side='target',name=name,ref=asdict(ref))])


def test_copy_preserves_source_and_never_adopts_existing_grant(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects');value=request(objects)
    result=materialize(objects,value,tmp_path/'grant'/'inputs',access_domain='project')
    assert result.configuration=={'workers':8}
    assert not result.baselines
    assert __import__('pathlib').Path(result.targets[0]).read_bytes()==b'immutable input'
    with pytest.raises(FileExistsError):materialize(objects,value,tmp_path/'grant'/'inputs',access_domain='project')


@pytest.mark.parametrize('name',['../escape.sys','x\\escape.sys','CON.sys','x:trace','x.'])
def test_invalid_member_fails_before_materialization(tmp_path,name):
    objects=LocalArtifactStore(tmp_path/'objects')
    with pytest.raises(ValueError):materialize(objects,request(objects,name=name),tmp_path/'inputs',access_domain='project')
    assert not (tmp_path/'inputs').exists()


def test_foreign_domain_rejected_before_copy(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects')
    with pytest.raises(PermissionError):materialize(objects,request(objects,domain='foreign'),tmp_path/'inputs',access_domain='project')
    assert not (tmp_path/'inputs').exists()


def test_changed_input_materializes_with_registered_identity(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects');value=request(objects)
    from perfsage.runtime.contracts import ObjectRef
    objects._path(ObjectRef(**value['inputs'][0]['ref'])).write_bytes(b'corrupt')
    result=materialize(objects,value,tmp_path/'inputs',access_domain='project')
    assert __import__('pathlib').Path(result.targets[0]).read_bytes()==b'corrupt'
