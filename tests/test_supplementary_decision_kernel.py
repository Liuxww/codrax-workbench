"""Native and explicit compatibility decisions preserve identical selections."""
import random

import pytest

from perfsage.analysis import supplementary_decision as decision
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_select_phase_work') or not supports('perfsage_select_sparse_blocker_work'):
        pytest.skip('new supplementary decision library not loaded')


def test_real_native_route_never_calls_python_decision_oracle(monkeypatch):
    def forbidden(*args):raise AssertionError('native request fell back to Python decision')
    monkeypatch.setattr(decision,'_reference_phase_work',forbidden)
    monkeypatch.setattr(decision,'_reference_sparse_blocker',forbidden)
    assert decision.select_phase_work([(9_000_000,3,3_000_000,3,0)],3,1_000_000)==0
    assert decision.select_phase_work([],3,1_000_000)==-1
    assert decision.select_sparse_blocker([],80_000_000,80_000_000,80_000_000,0,0,1_000_000,
                                         False,False,True)==(True,-1)


def test_seeded_population_weighting_and_ties_match_reference():
    rng=random.Random(642)
    for _ in range(300):
        rows=[(rng.randrange(20)*1_000_000,rng.randrange(8),rng.randrange(80)*1_000_000,
               rng.randrange(80),rank) for rank in range(rng.randrange(10))]
        frames=rng.randrange(0,30);minimum=rng.randrange(5)*1_000_000
        assert decision.select_phase_work(rows,frames,minimum)==decision._reference_phase_work(rows,frames,minimum)
    rows=[(10_000_000,3,0,0,1),(10_000_000,3,0,0,2)]
    assert decision.select_phase_work(rows,3,1_000_000)==1


def test_seeded_sparse_gates_points_and_exact_boundaries_match_reference():
    rng=random.Random(951)
    for _ in range(300):
        rows=[(rng.randrange(2),rng.randrange(100)*10_000,rng.randrange(8),rank,rng.randrange(2))
              for rank in range(rng.randrange(10))]
        scalars=(80_000_000,rng.randrange(60,81)*1_000_000,rng.randrange(75,85)*1_000_000,
                 rng.randrange(7)*1_000_000,rng.randrange(45)*1_000_000,1_000_000,
                 bool(rng.randrange(2)),bool(rng.randrange(2)),bool(rng.randrange(2)))
        assert decision.select_sparse_blocker(rows,*scalars)==decision._reference_sparse_blocker(rows,*scalars)
    for running in (7_999_999,8_000_000,8_000_001):
        rows=[(1,running,1,0,1)]
        assert decision.select_sparse_blocker(rows,80_000_000,80_000_000,80_000_000,0,0,
            1_000_000,False,False,True)[0] is (running<8_000_000)


def test_invalid_encoded_measurements_are_rejected():
    with pytest.raises(ValueError):decision.select_phase_work([(-1,1,0,0,0)],3,1)
    with pytest.raises(ValueError):decision.select_phase_work([(1,1,0,0)],3,1)
    with pytest.raises(ValueError):decision.select_phase_work([(1,1,0,0,2**53)],3,1)
