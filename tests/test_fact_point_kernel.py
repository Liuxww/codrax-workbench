import random
import pytest
from perfsage.fact_query_index import FactQueryIndex
from perfsage import fact_point_kernel


def test_native_last_point_preserves_input_order_not_timestamp_order(monkeypatch):
    rng=random.Random(291)
    rows=[(rng.randrange(-100,1000),i) for i in range(1000)]
    if fact_point_kernel.build(rows,lambda r:r[0]) is None:pytest.skip('new native kernel not installed')
    index=FactQueryIndex()
    for bound in list(range(-150,1100,7))+[0.5,500.25,2**63]:
        expected=next((r for r in reversed(rows) if r[0]<=bound),None)
        assert index.last_point('priority',rows,bound,timestamp=lambda r:r[0])==expected
    replacement=[(-200,999)]*200
    assert index.last_point('priority',replacement,0,timestamp=lambda r:r[0])==replacement[-1]


def test_last_point_preserves_nonintegral_timestamp_fallback():
    assert fact_point_kernel.build([(1.5,2)]*200,lambda r:r[0]) is None
