"""Native quota and incremental history preserve the existing ordered policy."""
import math
import random
import pytest
from perfsage.analysis.diagnostic_counters import delegation_quota
from perfsage.vnext.delegation_history import DelegationHistory


def test_quota_matches_python_oracle_without_integer_narrowing():
    values=[0,1,9,10,11,111,400,2**53,1e100,1e307,-1.5]
    randomizer=random.Random(71)
    values.extend(randomizer.uniform(0,1000000) for _ in range(100))
    for value in values:
        for ratio in (0,.1,.3,1):
            for prior in (0,1,37,10**100,-10**100):
                assert delegation_quota(value,ratio,prior)==max(0,math.ceil(value*ratio)-int(prior))


@pytest.mark.parametrize('population,ratio,admitted,error',[
    (float('nan'),.1,'bad',ValueError),(float('inf'),.1,'bad',OverflowError),
    (float('inf'),0,0,ValueError),(1,.1,'bad',ValueError)])
def test_quota_rejects_nonfinite_and_preserves_ceil_before_prior_conversion(population,ratio,admitted,error):
    with pytest.raises(error):delegation_quota(population,ratio,admitted)


def test_incremental_prior_matches_all_original_prefixes_and_resume():
    rows=[dict(total_target_jank=10,admitted=1),dict(total_target_jank=9,submitted=1,cache_hits=1),
        dict(total_target_jank=10**80,admitted=10**60),dict(total_target_jank=.25,admitted=.5)]
    history=DelegationHistory()
    for index,row in enumerate(rows):
        assert history.snapshot()==dict(population=sum(item.get('total_target_jank',0) for item in rows[:index]),
            admitted=sum(item.get('admitted',item.get('submitted',0)+item.get('cache_hits',0)) for item in rows[:index]))
        history.record(row)
        resumed=DelegationHistory()
        for saved in rows[:index+1]:resumed.record(saved)
        assert resumed.snapshot()==history.snapshot()


def test_history_does_not_retain_mutable_receipt_metadata():
    row=dict(total_target_jank=10,admitted=1)
    history=DelegationHistory();history.record(row);row['admitted']=100
    assert history.snapshot()==dict(population=10,admitted=1)
