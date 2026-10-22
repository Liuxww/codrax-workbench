import math
import random
import statistics

import pytest

from perfsage.analysis.resource_sample_statistics import medians


def test_native_even_odd_empty_zero_and_difference_of_medians():
    rows=[(0,0,0),(0,0,4),(0,0,100),(0,1,2),(0,1,8),
          (1,0,0),(1,0,0)]
    result=medians(rows,3)
    assert result[0]==(4,5,-1,3,2)
    assert result[1][0]==0 and result[1][3:]==(2,0)
    assert math.isnan(result[1][1]) and math.isnan(result[1][2])
    assert all(math.isnan(value) for value in result[2][:3])


def test_native_grouped_medians_match_independent_oracle():
    randomizer=random.Random(31)
    rows=[(randomizer.randrange(8),randomizer.randrange(2),randomizer.randrange(1000000)) for _ in range(4001)]
    result=medians(rows,8)
    for group in range(8):
        target=[v for g,s,v in rows if g==group and s==0]
        baseline=[v for g,s,v in rows if g==group and s==1]
        tm=statistics.median(target);bm=statistics.median(baseline)
        assert result[group]==(tm,bm,tm-bm,len(target),len(baseline))
    randomizer.shuffle(rows)
    assert medians(rows,8)==result


@pytest.mark.parametrize('row',[(0,2,1),(1,0,1),(.5,0,1),(0,0,float('nan'))])
def test_native_rejects_invalid_compact_records(row):
    with pytest.raises(ValueError):medians([row],1)
