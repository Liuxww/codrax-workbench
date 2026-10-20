from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from io import BytesIO
from threading import Event
import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ResourceDemand,StopReceipt,WorkUnit,encode,content_digest
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.runtime.investigation_consumption import InvestigationConsumption,InvestigationUncertain


@pytest.fixture
def repository(tmp_path):return DurableTaskRepository(SQLiteDatabase(tmp_path/'consume.sqlite')).initialize()


def prepared(repository,tmp_path,observations=('frame',)):
    objects=LocalArtifactStore(tmp_path/'objects')
    def put(value,schema):return objects.put(BytesIO(encode(value).encode()),schema_version=schema,access_domain='project')
    source=objects.put(BytesIO(b'synthetic trace'),schema_version='codrax-trace-source/1',access_domain='project')
    request=put({'configuration':{}},'codrax-analysis-plan/2');parent=repository.create_idempotent('parent',request)
    unit=WorkUnit(parent.task_id,1,'trace','plan/1','trace-analysis',(request,))
    repository.register_unit(unit);repository.seal_plan(parent.task_id,1,(unit.unit_id,))
    repository.register_node('node',ResourceDemand(4))
    lease=repository.claim(unit.unit_id,'parent-owner','node',ResourceDemand())
    commit=repository.commit_unit_if_current(lease,1,(request,))
    repository.record_stop(lease,StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True))
    population=put({'populations':[{'population':{'target_sources':[['source',source.checksum]]}}]},'codrax-population-snapshot/1')
    repository.save_population_snapshot(parent.task_id,1,[(unit.unit_id,commit.commit_id,commit.content_digest)],population)
    policy={'ratio':.1};candidate=put({},'codrax-case-candidates/1')
    plan=put(dict(task_id=parent.task_id,request_revision=1,policy=policy,population_ref=asdict(population),
        parts=[dict(candidate_ref=asdict(candidate),selected=[dict(observation_id=identity,source_id='source') for identity in observations])]),'codrax-investigation-plan/1')
    repository.save_investigation_plan(parent.task_id,1,population,content_digest(policy),plan,selected=[(identity,'source') for identity in observations])
    child_request=put({'model':'synthetic'},'codrax-deepening-task/1')
    def child(key):
        task=repository.create_idempotent(key,child_request)
        work=WorkUnit(task.task_id,1,'frame','plan/1','frame-deepening',(candidate,),budget_slice_ref=plan)
        repository.register_unit(work);repository.seal_plan(task.task_id,1,(work.unit_id,))
        return task,repository.claim(work.unit_id,key,'node',ResourceDemand())
    return objects,source,plan,child,put


def test_completion_replay_does_not_prepare_or_invoke_twice(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path);task,lease=child('child')
    consumer=InvestigationConsumption(repository,objects,plan);calls=[]
    def prepare(*args):calls.append('prepare');return source
    def invoke(*args):calls.append('invoke');return put({'status':'unknown'},'codrax-investigation-result/1')
    result=consumer.execute(lease,'frame',prepare,invoke)
    assert consumer.execute(lease,'frame',prepare,invoke)==result and calls==['prepare','invoke']


def test_lost_acknowledgement_never_reinvokes(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path);task,lease=child('child')
    consumer=InvestigationConsumption(repository,objects,plan);calls=[]
    def invoke(*args):calls.append(1);raise RuntimeError('acknowledgement lost')
    with pytest.raises(InvestigationUncertain):consumer.execute(lease,'frame',lambda *args:source,invoke)
    with pytest.raises(InvestigationUncertain):consumer.execute(lease,'frame',lambda *args:source,invoke)
    assert calls==[1]


def test_concurrent_consumers_cannot_run_same_reserved_frame(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path);_,first=child('first');_,second=child('second')
    consumer=InvestigationConsumption(repository,objects,plan);entered=Event();resume=Event();calls=[]
    def invoke(*args):
        calls.append(1);entered.set();assert resume.wait(10)
        return put({'status':'unknown'},'codrax-investigation-result/1')
    with ThreadPoolExecutor(max_workers=2) as pool:
        future=pool.submit(consumer.execute,first,'frame',lambda *args:source,invoke)
        assert entered.wait(10)
        with pytest.raises(InvestigationUncertain):consumer.execute(second,'frame',lambda *args:source,invoke)
        resume.set();result=future.result(10)
    assert consumer.execute(second,'frame',lambda *args:source,invoke)==result and calls==[1]


def test_cancel_during_invocation_fences_result(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path);task,lease=child('child')
    consumer=InvestigationConsumption(repository,objects,plan)
    def invoke(*args):
        repository.request_cancel(task.task_id,task.revision)
        return put({'status':'unknown'},'codrax-investigation-result/1')
    with pytest.raises(InvestigationUncertain):consumer.execute(lease,'frame',lambda *args:source,invoke)
    with repository.database.transaction() as db:
        row=db.execute('SELECT state,result_ref FROM runtime_investigation_item').fetchone()
    assert row['state']=='running' and row['result_ref'] is None


def test_wrong_source_does_not_consume_reservation(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path);_,lease=child('child')
    consumer=InvestigationConsumption(repository,objects,plan)
    wrong=objects.put(BytesIO(b'other trace'),schema_version='codrax-trace-source/1',access_domain='project')
    with pytest.raises(PermissionError):consumer.execute(lease,'frame',lambda *args:wrong,lambda *args:pytest.fail('invoked'))
    assert repository.investigation_result(lease,plan,'frame') is None


def test_expired_lease_cannot_start_preparation(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path);_,lease=child('child')
    consumer=InvestigationConsumption(repository,objects,plan)
    repository.clock=lambda:lease.expires_at+1
    from perfsage.runtime.repository import StaleLease
    with pytest.raises(StaleLease):consumer.execute(lease,'frame',lambda *args:pytest.fail('prepared'),lambda *args:pytest.fail('invoked'))
