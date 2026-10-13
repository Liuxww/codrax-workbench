import random
from perfsage.analysis.network import _intersections,_union


def reference(left,right):
    return _union([(max(a,c),min(b,d)) for a,b in left for c,d in right if min(b,d)>max(a,c)])


def test_sweep_intersections_equal_cartesian_with_nesting_ties_and_empty_spans():
    rng=random.Random(286)
    for _ in range(200):
        left=[(rng.randrange(100),rng.randrange(100)) for _ in range(30)]
        right=[(rng.randrange(100),rng.randrange(100)) for _ in range(25)]
        assert _intersections(left,right)==reference(left,right)
    assert _intersections([(0,10)],[(10,20)])==[]
    assert _intersections([(0,10),(10,20)],[(5,15)])==[[5,15]]


def test_intersection_retains_integer_precision_and_inputs():
    base=10**18
    left=[(base+10,base+20),(base,base+30)]*10
    right=[(base+15,base+40)]*10
    before=left[:],right[:]
    assert _intersections(left,right)==[[base+15,base+30]]
    assert (left,right)==before


def test_non_replayable_iterables_keep_existing_iteration_contract():
    left=[(0,10),(20,30)]
    assert _intersections(left,iter([(5,25)]))==[[5,10]]
    assert _intersections(iter(left),[(5,25)])==[[5,10],[20,25]]
