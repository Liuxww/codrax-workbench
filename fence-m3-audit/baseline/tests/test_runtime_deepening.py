from dataclasses import replace
import pytest

from perfsage.runtime.contracts import ResourceDemand
from perfsage.runtime.deepening import DeepeningTasks
from test_runtime_investigation_consumption import prepared,repository


def test_registered_independent_dag_executes_and_reuses_without_touching_parent(repository,tmp_path):
    objects,source,plan,_,put=prepared(repository,tmp_path)
    profile=put({'model':'synthetic'},'codrax-model-profile/1')
    service=DeepeningTasks(repository,objects)
    task,units=service.register(plan,profile)
    duplicate,again=service.register(plan,profile)
    assert duplicate.task_id==task.task_id and units==again and len(units)==1
    assert units[0].stage=='frame-deepening' and not units[0].dependencies
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    calls=[]
    def invoke(*args):calls.append(1);return put({'status':'unknown'},'codrax-investigation-result/1')
    result=service.execute(units[0],lease,lambda *args:source,invoke)
    assert service.execute(units[0],lease,lambda *args:pytest.fail('prepared twice'),invoke)==result
    assert calls==[1]


def test_changed_unit_cannot_consume_another_observation(repository,tmp_path):
    objects,source,plan,_,put=prepared(repository,tmp_path)
    service=DeepeningTasks(repository,objects)
    _,units=service.register(plan,put({},'codrax-model-profile/1'))
    lease=repository.claim(units[0].unit_id,'owner','node',ResourceDemand())
    with pytest.raises(PermissionError):
        service.execute(replace(units[0],semantic_ordinal=99),lease,
            lambda *args:pytest.fail('prepared'),lambda *args:pytest.fail('invoked'))


def test_cross_domain_profile_is_rejected(repository,tmp_path):
    objects,source,plan,_,put=prepared(repository,tmp_path)
    profile=put({},'codrax-model-profile/1')
    with pytest.raises(PermissionError):DeepeningTasks(repository,objects).register(plan,replace(profile,access_domain='other'))
