from dataclasses import asdict
from io import BytesIO
import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.contracts import ObjectRef,content_digest,encode
from perfsage.runtime.investigation_plan import InvestigationPlans
from perfsage.runtime.repository import Conflict
from perfsage.runtime.source_materialization import read_descriptor
from test_runtime_population_snapshot import repository,prepared


def test_plan_authority_is_immutable_policy_bound_and_cancel_fenced(repository):
    task,commits,population=prepared(repository)
    repository.save_population_snapshot(task.task_id,1,commits,population)
    ref=ObjectRef('plan','3'*64,'codrax-investigation-plan/1','project');policy=content_digest({'ratio':.1})
    assert repository.save_investigation_plan(task.task_id,1,population,policy,ref)==ref
    assert repository.investigation_plan(task.task_id,1,policy)==ref
    with pytest.raises(Conflict):repository.investigation_plan(task.task_id,1,content_digest({'ratio':.3}))
    foreign=ObjectRef(ref.object_id,ref.checksum,ref.schema_version,'foreign')
    with pytest.raises(PermissionError):repository.save_investigation_plan(task.task_id,1,population,policy,foreign)
    repository.request_cancel(task.task_id,task.revision)
    with pytest.raises(Conflict):repository.save_investigation_plan(task.task_id,1,population,policy,ref)


def test_frozen_prefix_selection_uses_native_order_and_never_exceeds_quota(tmp_path,monkeypatch):
    import perfsage.runtime.investigation_plan as module
    from perfsage.vnext.codrax_runner import CODRAX_ELIGIBILITY_VERSION
    objects=LocalArtifactStore(tmp_path/'objects')
    request=objects.put(BytesIO(encode(dict(configuration={'codrax':{'enabled':False,'max_delegation_ratio':.1}})).encode()),
        schema_version='codrax-analysis-plan/2',access_domain='project')
    populations=[dict(unit_id='u%d'%n,batch_id='b%d'%n,population={'target_jank':count}) for n,count in enumerate((11,9))]
    snapshot=objects.put(BytesIO(encode(dict(request_ref=asdict(request),populations=populations)).encode()),
        schema_version='codrax-population-snapshot/1',access_domain='project')
    class Population:
        def __init__(self,*args):pass
        def freeze(self,*args):return snapshot
    class Cases:
        def __init__(self,*args):pass
        def candidates(self,*args):
            for n in range(2):
                yield dict(status='complete',unit_id='u%d'%n,batch_id='b%d'%n,
                    candidate_ref=asdict(ObjectRef('candidate%d'%n,'0'*64,'codrax-case-candidates/1','project')),
                    candidates=dict(policy_version=CODRAX_ELIGIBILITY_VERSION,policy={'max_deterministic_explained_ratio':.3},
                        records=[dict(observation_id='f%d-%d'%(n,i),source_id='source',count=count,
                            start_ns=0,end_ns=100,audit={'eligible':True}) for i,count in enumerate((1,10,3))]))
    class Repository:
        saved=None
        def investigation_plan(self,*args):return self.saved
        def save_investigation_plan(self,*args,**kwargs):self.saved=args[-1];return self.saved
    monkeypatch.setattr(module,'PopulationSnapshots',Population);monkeypatch.setattr(module,'CommittedCaseResults',Cases)
    plans=InvestigationPlans(Repository(),objects);ref=plans.freeze('task',1,.1)
    value=read_descriptor(objects,ref,access_domain='project')
    assert [part['quota'] for part in value['parts']]==[2,0]
    assert [row['observation_id'] for row in value['parts'][0]['selected']]==['f0-1','f0-2']
    assert value['reserved']==2 and value['policy']['replacement']=='none'
    assert plans.freeze('task',1,.1)==ref
