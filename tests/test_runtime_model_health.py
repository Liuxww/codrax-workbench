import pytest
from perfsage.runtime.contracts import StopReceipt
from perfsage.runtime.investigation_consumption import InvestigationConsumption,InvestigationUncertain
from perfsage.runtime.repository import ModelCircuitOpen
from test_runtime_investigation_consumption import prepared,repository


def test_shared_timeout_breaker_deduplicates_outcomes_and_preserves_unstarted_reservation(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path,('f0','f1','f2','f3'))
    consumer=InvestigationConsumption(repository,objects,plan);profile=put({},'codrax-model-profile/1')
    for index in range(3):
        _,lease=child(str(index));identity='f'+str(index)
        def invoke(*args):
            repository.record_model_outcome(lease,plan,identity,profile,'long-timeout')
            repository.record_model_outcome(lease,plan,identity,profile,'long-timeout')
            raise TimeoutError('synthetic long timeout')
        with pytest.raises(InvestigationUncertain):consumer.execute(lease,identity,lambda *args:source,invoke,profile=profile)
        repository.record_stop(lease,StopReceipt(lease.unit_id,lease.owner_id,lease.fence_epoch,True,True,True))
    _,lease=child('next')
    with pytest.raises(ModelCircuitOpen):consumer.execute(lease,'f3',lambda *args:source,lambda *args:pytest.fail('invoked'),profile=profile)
    assert repository.investigation_result(lease,plan,'f3') is None
    with repository.database.transaction() as db:
        row=db.execute('SELECT * FROM runtime_model_health').fetchone()
    assert (row['finished'],row['timeouts'],row['opened'])==(3,3,1)


def test_completed_outcome_cannot_be_reclassified(repository,tmp_path):
    objects,source,plan,child,put=prepared(repository,tmp_path);_,lease=child('child')
    profile=put({},'codrax-model-profile/1')
    repository.begin_investigation(lease,plan,'frame','source',profile=profile)
    repository.record_model_outcome(lease,plan,'frame',profile,'completed')
    from perfsage.runtime.repository import Conflict
    with pytest.raises(Conflict):repository.record_model_outcome(lease,plan,'frame',profile,'long-timeout')
