from dataclasses import asdict
from io import BytesIO
import pytest

from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,StopReceipt,WorkUnit,content_digest,encode
from perfsage.runtime.deepening import DeepeningTasks
from perfsage.runtime.deepening_source import DeepeningSource
from perfsage.vnext.result_store import write_result
from test_runtime_investigation_consumption import repository

TRACE=b'worker-42 (42) [000] .... 0.010000000: print: C|42|synthetic original|1\n'


def fixture(repository,tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects')
    def put(value,schema):return objects.put(BytesIO(encode(value).encode()),schema_version=schema,access_domain='project')
    source=objects.put(BytesIO(TRACE),schema_version='codrax-trace-source/1',access_domain='project')
    request=put({'inputs':[dict(source_id='source-fixture',side='target',name='capture.ftrace',ref=asdict(source))],
        'configuration':{}},'codrax-trace-unit/3')
    task=repository.create_idempotent('parent',request)
    unit=WorkUnit(task.task_id,1,'trace','plan/1','trace-analysis',(request,))
    repository.register_unit(unit);repository.seal_plan(task.task_id,1,(unit.unit_id,));repository.register_node('node',ResourceDemand(2))
    path=tmp_path/'analysis.json'
    write_result(path,dict(findings=[dict(observation_id='frame',source_id='source-fixture',side='target',metric_kind='jank',
        metric_id='doFrame 1',count=1,start_ns=1000000,end_ns=50000000,thread_id=42,hypotheses=[])]))
    with path.open('rb') as stream:analysis=objects.put(stream,schema_version='codrax-engine-artifact/1',access_domain='project')
    manifest=put(dict(members=[dict(name='analysis.json',visibility='internal',ref=asdict(analysis))]),'codrax-engine-result-set/1')
    lease=repository.claim(unit.unit_id,'parent','node',ResourceDemand())
    commit=repository.commit_unit_if_current(lease,1,(manifest,))
    repository.record_stop(lease,StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True))
    population=put(dict(populations=[dict(population=dict(target_sources=[['source-fixture',source.checksum]]))]),'codrax-population-snapshot/1')
    repository.save_population_snapshot(task.task_id,1,[(unit.unit_id,commit.commit_id,commit.content_digest)],population)
    candidate=put({},'codrax-case-candidates/1');policy={'ratio':.1}
    plan=put(dict(task_id=task.task_id,request_revision=1,policy=policy,population_ref=asdict(population),parts=[
        dict(unit_id=unit.unit_id,candidate_ref=asdict(candidate),selected=[dict(observation_id='frame',source_id='source-fixture')])]),'codrax-investigation-plan/1')
    repository.save_investigation_plan(task.task_id,1,population,content_digest(policy),plan,selected=[('frame','source-fixture')])
    task,units=DeepeningTasks(repository,objects).register(plan,put({},'codrax-model-profile/1'))
    lease=repository.claim(units[0].unit_id,'child','node',ResourceDemand())
    return objects,source,plan,lease,units[0]


def test_only_selected_source_copied_and_full_preanalysis_handed_to_request(repository,tmp_path,monkeypatch):
    objects,source,plan,lease,unit=fixture(repository,tmp_path)
    prepare=DeepeningSource(repository,objects,plan,tmp_path/'node')
    from perfsage.vnext.result_store import ResultReader
    monkeypatch.setattr(ResultReader,'read',lambda *args,**kwargs:pytest.fail('whole result hydrated'))
    def invoke(ref,selection,current):
        from pathlib import Path
        request=prepare.request(current)
        assert request['observation_id']=='frame' and request['frame']['thread_id']==42
        assert Path(request['trace']['path']).read_bytes()==TRACE
        assert request['preanalysis'] is not None
        return objects.put(BytesIO(b'{}'),schema_version='codrax-investigation-result/1',access_domain='project')
    result=DeepeningTasks(repository,objects).execute(unit,lease,prepare.prepare,invoke)
    assert result.schema_version=='codrax-investigation-result/1'
    assert prepare.release_storage(lease)
    objects.verify(source) # original CAS source survives private cleanup


def test_missing_source_does_not_consume_investigation(repository,tmp_path):
    objects,source,plan,lease,unit=fixture(repository,tmp_path)
    prepare=DeepeningSource(repository,objects,plan,tmp_path/'node')
    objects.local_read_path(source,access_domain='project').unlink()
    with pytest.raises(FileNotFoundError):
        DeepeningTasks(repository,objects).execute(unit,lease,prepare.prepare,lambda *args:pytest.fail('invoked'))
    assert repository.investigation_result(lease,plan,'frame') is None
    assert prepare.release_storage(lease)
