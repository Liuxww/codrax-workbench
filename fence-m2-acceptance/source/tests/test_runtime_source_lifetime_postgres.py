"""Managed-source metadata contracts against an explicitly provisioned PG DB."""
from dataclasses import asdict
from io import BytesIO
import inspect
import os
import pytest

pytest.importorskip('psycopg')
if not os.environ.get('PERFSAGE_TEST_POSTGRES_DSN'):
    pytest.skip('requires explicit PostgreSQL test database',allow_module_level=True)

from test_runtime_postgres import repository
import test_runtime_source_lifetime as contracts
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import WorkUnit,ResourceDemand,StopReceipt,encode
from perfsage.runtime.source_lifetime import ManagedSources


@pytest.mark.parametrize('scenario',[value for name,value in vars(contracts).items() if name.startswith('test_') and callable(value)],
    ids=lambda value:value.__name__)
def test_same_lifetime_contract_on_postgres(repository,scenario,tmp_path,monkeypatch):
    def setup(path):
        objects=LocalArtifactStore(path/'objects')
        return objects,repository,ManagedSources(repository,objects)
    monkeypatch.setattr(contracts,'setup',setup)
    arguments=dict(tmp_path=tmp_path)
    if 'monkeypatch' in inspect.signature(scenario).parameters:arguments['monkeypatch']=monkeypatch
    scenario(**arguments)


def test_unit_pin_requires_committed_result_and_stopped_grant(repository,tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects');lifecycle=ManagedSources(repository,objects)
    raw=lifecycle.create(BytesIO(b'synthetic input'),access_domain='project',owner='prepare:unit')
    request=objects.put(BytesIO(encode(dict(input_owner='prepare:unit')).encode()),schema_version='request/1',access_domain='project')
    task=repository.create_idempotent('unit-lifetime',request)
    descriptor=objects.put(BytesIO(encode(dict(configuration={},inputs=[dict(source_id='source-one',side='target',name='t.ftrace',ref=asdict(raw))])).encode()),
        schema_version='codrax-trace-unit/2',access_domain='project')
    unit=WorkUnit(task.task_id,1,'unit','plan/1','trace-analysis',(descriptor,))
    repository.register_unit(unit);repository.seal_plan(task.task_id,1,(unit.unit_id,))
    lifecycle.bind_plan(task,(unit,));repository.register_node('node',ResourceDemand())
    lease=repository.claim(unit.unit_id,'owner','node',ResourceDemand(),ttl=60)
    result=objects.put(BytesIO(b'derived result'),schema_version='result/1',access_domain='project')
    repository.commit_unit_if_current(lease,1,(result,))
    assert lifecycle.collect()==0 and objects.local_read_path(raw,access_domain='project').exists()
    repository.record_stop(lease,StopReceipt(unit.unit_id,'owner',lease.fence_epoch,True,True,True))
    assert lifecycle.collect()==1 and objects.local_read_path(result,access_domain='project').read_bytes()==b'derived result'
