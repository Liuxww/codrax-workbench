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


@pytest.mark.parametrize('native',[False,True])
def test_timeline_range_reuses_prior_index_without_regrouping(monkeypatch,native):
    rows=[(float(i%19),i) for i in range(300)]
    if native:
        rows=[(int(stamp),value) for stamp,value in rows]
        if fact_point_kernel.build(rows,lambda r:r[0]) is None:pytest.skip('native unavailable')
        # Emulate an older library supporting only the prior-value ABI.
        monkeypatch.setattr(fact_point_kernel.LastPointIndex,'positions',lambda *args:None)
    else:
        monkeypatch.setattr(fact_point_kernel,'build',lambda *args:None)
    index=FactQueryIndex()
    for start,end in [(0,19),(5,6),(7.5,10),(3,3),(20,25)]:
        assert index.timeline_rows('priority',rows,start,end)==[r for r in rows if start<=r[0]<end]
        assert index.timeline_prior('priority',rows,end)==next((r for r in reversed(rows) if r[0]<=end),None)
    assert not index._points
