import random
import pytest
from perfsage.analysis.diagnostic_counters import reduce


def test_native_integer_and_mixed_float_reduction_preserves_order():
    random.seed(17)
    groups=[[random.randint(-10**50,10**50) for _ in range(50)] for _ in range(12)]
    groups.extend([[2**150,1,-2**150],[-4,2.25,2],[1e16,1.0,-1e16],[True,2],[]])
    expected=[]
    for group in groups:
        value=0
        for item in group:value+=item
        expected.append(value)
    assert reduce(groups)==expected
    assert [type(value) for value in reduce(groups)]==[type(value) for value in expected]




def test_native_reducer_rejects_non_numeric_columns():
    with pytest.raises(TypeError):reduce([['unknown']])


