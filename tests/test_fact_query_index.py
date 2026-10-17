"""Immutable-generation reuse and ordered exact evidence lookup contracts."""
from copy import deepcopy
import pickle
import random

import pytest























def test_large_nested_numpy_intersections_match_bruteforce():
    from perfsage.interval_ops import interval_pairs, _sweep_pairs
    rng=random.Random(62)
    functions=[(0,100000)]+[(i,i+1) for i in range(1,5000)]
    windows=[(rng.randrange(3000,5000),rng.randrange(5000,6000)) for _ in range(20)]
    expected=interval_pairs(functions,windows,'python')
    assert interval_pairs(functions,windows,'numpy')==expected
    assert _sweep_pairs([(0,10),(10,20),(0,10)],[(10,20),(0,10),(10,11)])==[
        (0,1),(1,0),(1,2),(2,1)]
















