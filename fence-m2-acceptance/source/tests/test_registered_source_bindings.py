import pytest
from perfsage.vnext.source_bindings import apply_bindings,validate_bindings
from perfsage.runtime.source_materialization import materialize
from perfsage.runtime.artifacts import LocalArtifactStore
from dataclasses import asdict
from io import BytesIO


def test_changed_content_does_not_partially_update_identity():
    sources=[dict(path='one',source_id='old-one',side='target',sha256='a'*64),
             dict(path='two',source_id='old-two',side='target',sha256='b'*64)]
    bindings={name:dict(source_id='source-'+name,side='target',sha256='a'*64) for name in ('one','two')}
    with pytest.raises(ValueError):apply_bindings(sources,bindings)
    assert [source['source_id'] for source in sources]==['old-one','old-two']


def test_same_bytes_distinct_observations_remain_distinct_across_nodes(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects')
    ref=objects.put(BytesIO(b'same captured bytes'),schema_version='codrax-trace-source/1',access_domain='project')
    request=dict(configuration={'workers':8},inputs=[dict(side='target',name='first.ftrace',ref=asdict(ref),source_id='source-first'),
        dict(side='baseline',name='first.ftrace',ref=asdict(ref),source_id='source-second')])
    nodes=[materialize(objects,request,tmp_path/node/'inputs',access_domain='project',require_bindings=True) for node in ('node-one','node-two')]
    assert nodes[0].targets!=nodes[1].targets
    assert list(nodes[0].source_bindings.values())==list(nodes[1].source_bindings.values())
    assert len({row['source_id'] for row in nodes[0].source_bindings.values()})==2
    assert nodes[0].configuration==request['configuration']


def test_duplicate_registration_rejected():
    with pytest.raises(ValueError,match='duplicate'):
        validate_bindings({name:dict(source_id='source-same',sha256='a'*64,side='target') for name in ('one','two')},['one','two'])
