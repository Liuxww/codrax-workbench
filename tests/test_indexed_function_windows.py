import random
import pytest
from perfsage.fact_query_index import FactQueryIndex
from perfsage import trace_pipeline_vnext as pipeline


def test_indexed_function_plans_equal_interval_pairs_for_nested_unordered_inputs():
    rng=random.Random(672)
    rows=[dict(start_ns=0,end_ns=100000)]
    for i in range(1000):
        start=rng.randrange(100000)
        rows.append(dict(start_ns=start,end_ns=start+rng.randrange(500)))
    rng.shuffle(rows)
    windows=[(i*950,i*950+500) for i in range(100)]+[(0,0),(0,500),(0,500)]
    expected=pipeline._plan_function_windows(rows,windows,'numpy')
    index=FactQueryIndex()
    actual=pipeline._plan_function_windows(rows,windows,'numpy',fact_index=index,tid='7')
    assert actual==expected
    assert pipeline._plan_function_windows(rows,windows,'python',fact_index=index,tid='7')==expected


def test_repeated_plans_reuse_index_without_rebuilding_interval_pairs(monkeypatch):
    rows=[dict(start_ns=i*10,end_ns=i*10+20) for i in range(1000)]
    index=FactQueryIndex()
    first=pipeline._plan_function_windows(rows,[(20,50)],'numpy',fact_index=index,tid='7')
    entry=index._spans[('function_windows','7')]
    monkeypatch.setattr(pipeline,'interval_pairs',lambda *a:pytest.fail('rebuilt full function interval pairs'))
    assert pipeline._plan_function_windows(rows,[(20,50)],'numpy',fact_index=index,tid='7')==first
    assert index._spans[('function_windows','7')] is entry
    with pytest.raises(ValueError,match='end precedes start'):
        pipeline._plan_function_windows(rows,[(50,20)],'numpy',fact_index=index,tid='7')
